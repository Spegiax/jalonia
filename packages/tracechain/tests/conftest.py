"""Fixtures for the tests that need the PostgreSQL named by TRACECHAIN_TEST_DSN (S01-3).

Deny by default: a missing DSN or an unreachable database fails the test, it never
skips. The DSN carries a password, so it never reaches a message or a test report:
failures use ``pytrace=False`` and are raised ``from None``, which drops the driver
error and its text. ``pg_dsn`` hands out a ``RedactedDsn``, never the raw string,
because pytest prints the arguments of any failing test or fixture.
"""

import base64
import bisect
import functools
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import unicodedata
from array import array
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, NoReturn, final

import psycopg
import pytest
from jalonia.tracechain import (
    ACTIONS,
    ATTRS_KEYS,
    GENESIS_PREV_HASH,
    HASHED_FIELDS,
    STATUSES,
    CanonicalFormError,
    Journal,
    compute_entry_hash,
    schema_sql,
)
from psycopg import sql
from psycopg.abc import Params, Query
from psycopg.conninfo import make_conninfo

DSN_VARIABLE = "TRACECHAIN_TEST_DSN"
# Set by the CI to the major version of its matrix entry; unset in a local run, where
# the server version is not checked (ci/postgres-versions review.md).
PG_MAJOR_VARIABLE = "TRACECHAIN_TEST_PG_MAJOR"
DB_FIXTURES = frozenset(
    {
        "pg_dsn",
        "pg_conn",
        "pg_admin",
        "pg_server_version",
        "apply_schema",
        "pg_tracechain",
        "pg_writer",
        "pg_reader",
        "chain_check",
        "chain_check_on",
        "writer_journal",
        "tamper",
    }
)
CONNECT_TIMEOUT_SECONDS = 5
REDACTED = f"<{DSN_VARIABLE} redacted>"

PgConnection = psycopg.Connection[tuple[object, ...]]


@final
class RedactedDsn:
    """The test DSN behind a value whose ``repr`` and ``str`` never show it.

    The string lives only in a closure, not in an attribute, so no repr of this object,
    of its ``__dict__`` or of its slots can print it. ``reveal()`` is called in one
    place: the connection in ``pg_conn``.
    """

    __slots__ = ("_reveal",)
    _reveal: Callable[[], str]

    def __init__(self, value: str) -> None:
        object.__setattr__(self, "_reveal", lambda: value)

    def __setattr__(self, name: str, value: object) -> NoReturn:
        raise AttributeError(f"{type(self).__name__} is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        raise AttributeError(f"{type(self).__name__} is immutable")

    def __repr__(self) -> str:
        return REDACTED

    def __str__(self) -> str:
        return REDACTED

    def __reduce__(self) -> NoReturn:
        raise TypeError(f"{type(self).__name__} cannot be pickled")

    def reveal(self) -> str:
        """The raw DSN. For the connection only: never log, print or assert on it."""
        return self._reveal()


def _db_marker_error(item: pytest.Function) -> str | None:
    used = sorted(DB_FIXTURES.intersection(item.fixturenames))
    if used and item.get_closest_marker("db") is None:
        return f"{item.nodeid} uses {', '.join(used)} without the 'db' marker"
    return None


@pytest.hookimpl(wrapper=True)
def pytest_pycollect_makeitem(
    collector: pytest.Module | pytest.Class, name: str, obj: object
) -> Generator[None, object, object]:
    """Collection guard: a test that needs the database must be marked ``db``.

    Without the marker it would run in the macOS job, which has no database. The error
    is raised while the module is collected, so pytest reports a collection error.
    """
    result = yield
    candidates = result if isinstance(result, list) else [result]
    errors = [
        message
        for item in candidates
        if isinstance(item, pytest.Function)
        and (message := _db_marker_error(item)) is not None
    ]
    if errors:
        raise pytest.UsageError("; ".join(errors))
    return result


@pytest.fixture
def pg_dsn(request: pytest.FixtureRequest) -> RedactedDsn:
    """The test DSN, redacted in any repr or str. Never revealed to a test body."""
    # Second guard, for a fixture requested at run time with request.getfixturevalue.
    if request.node.get_closest_marker("db") is None:
        pytest.fail(
            f"{request.node.nodeid} needs the database without the 'db' marker",
            pytrace=False,
        )
    dsn = os.environ.get(DSN_VARIABLE, "")
    if not dsn.strip():
        pytest.fail(f"{DSN_VARIABLE} is not set: the 'db' tests need it", pytrace=False)
    return RedactedDsn(dsn)


@pytest.fixture
def pg_conn(
    pg_dsn: RedactedDsn,
) -> Generator[PgConnection]:
    """An open connection to the test database, closed after the test."""
    conn = connect(pg_dsn, f"the test database named by {DSN_VARIABLE}")
    try:
        yield conn
    finally:
        conn.close()


def connect(dsn: RedactedDsn, what: str, *, autocommit: bool = False) -> PgConnection:
    """Connect with ``dsn``; a failure names ``what`` and the error type only."""
    try:
        return psycopg.connect(
            dsn.reveal(), connect_timeout=CONNECT_TIMEOUT_SECONDS, autocommit=autocommit
        )
    except Exception as error:
        # Any exception, not only psycopg.Error: a DSN holding a byte that is not UTF-8
        # raises UnicodeEncodeError. from None: the message may repeat parts of the
        # DSN, so only the exception type name is kept.
        raise pytest.fail.Exception(
            f"cannot connect to {what} ({type(error).__name__})", pytrace=False
        ) from None


# Storage fixtures (s03). Roles are cluster-wide: every test starts from, and leaves, a
# cluster with no schema tracechain and no role whose name starts with tracechain_.
# A test that needs an extra role names it with that prefix, so it is dropped too.
ROLE_PREFIX = "tracechain_"
# The reset drops the schema tracechain and every tracechain_* role of the cluster: it
# runs only on a database of this name, the one of deploy/docker-compose.yml and CI.
TEST_DATABASE = "tracechain_test"
WRITER_LOGIN = "tracechain_test_writer_login"
READER_LOGIN = "tracechain_test_reader_login"


def _apply_schema(conn: PgConnection) -> None:
    """Run ``schema_sql()`` on an autocommit connection, as ``psql`` would run the file.

    The script holds its own BEGIN and COMMIT. On an error the transaction it opened is
    rolled back, so the connection stays usable, and the error is raised again.
    """
    if not conn.autocommit:
        raise ValueError("apply_schema needs an autocommit connection")
    try:
        # bytes: the text is not a literal string for the type checker; no parameter is
        # passed, so psycopg sends the whole script as one simple query.
        conn.execute(schema_sql().encode("utf-8"))
    except psycopg.Error:
        conn.execute("ROLLBACK")
        raise


def reset_cluster(conn: PgConnection) -> None:
    """Drop the schema tracechain and every role whose name starts with tracechain_.

    Deny by default: on any database other than ``TEST_DATABASE`` the test fails and
    nothing is dropped, so a DSN naming a real database is never wiped.
    """
    database = conn.execute("SELECT pg_catalog.current_database()").fetchone()
    if database != (TEST_DATABASE,):
        pytest.fail(
            f"{DSN_VARIABLE} must name the database {TEST_DATABASE}: the db tests drop"
            " the schema tracechain and every tracechain_* role of the cluster",
            pytrace=False,
        )
    conn.execute("DROP SCHEMA IF EXISTS tracechain CASCADE")
    rows = conn.execute(
        "SELECT rolname FROM pg_catalog.pg_roles"
        " WHERE starts_with(rolname, %s) ORDER BY rolname",
        (ROLE_PREFIX,),
    ).fetchall()
    for (name,) in rows:
        role = sql.Identifier(str(name))
        conn.execute(sql.SQL("DROP OWNED BY {}").format(role))
        conn.execute(sql.SQL("DROP ROLE {}").format(role))


def create_login(conn: PgConnection, name: str, member_of: str) -> str:
    """Create a login role member of ``member_of``; return its random password.

    Only the SCRAM verifier, computed by libpq, is sent to the server: the password is
    never in a statement, so never in the server log or pg_stat_activity.
    """
    password = secrets.token_urlsafe(32)
    verifier = conn.pgconn.encrypt_password(
        password.encode("utf-8"), name.encode("utf-8"), b"scram-sha-256"
    )
    conn.execute(
        sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE {}").format(
            sql.Identifier(name),
            sql.Literal(verifier.decode("ascii")),
            sql.Identifier(member_of),
        )
    )
    return password


def login_dsn(base: RedactedDsn, user: str, password: str) -> RedactedDsn:
    """The test DSN with another user and password, wrapped in ``RedactedDsn``."""
    try:
        return RedactedDsn(make_conninfo(base.reveal(), user=user, password=password))
    except Exception as error:
        raise pytest.fail.Exception(
            f"cannot build the DSN of {user} ({type(error).__name__})", pytrace=False
        ) from None


def expected_pg_major() -> int | None:
    """The major version the CI expects, None when the variable is not set.

    Deny by default: a variable that is set but not a two-digit major fails.
    """
    value = os.environ.get(PG_MAJOR_VARIABLE)
    if value is None:
        return None
    if not re.fullmatch(r"[1-9][0-9]", value):
        raise pytest.fail.Exception(
            f"{PG_MAJOR_VARIABLE} must be a two-digit major version", pytrace=False
        )
    return int(value)


def check_server_version(version: int) -> int:
    """``version`` (server_version_num), refused when it differs from the CI major."""
    expected = expected_pg_major()
    if expected is not None and version // 10000 != expected:
        raise pytest.fail.Exception(
            f"the test server is PostgreSQL {version // 10000},"
            f" {PG_MAJOR_VARIABLE} says {expected}",
            pytrace=False,
        )
    return version


@pytest.fixture
def pg_version_check() -> Callable[[int], int]:
    """``check_server_version``, for the tests of the check itself (no database)."""
    return check_server_version


@pytest.fixture
def pg_server_version(pg_admin: PgConnection) -> int:
    """server_version_num of the test server, equal to the CI major when it is set.

    Every version-dependent skip reads the version here, so a skip below 17 is only
    possible on the server the CI matrix entry names.
    """
    row = pg_admin.execute(
        "SELECT pg_catalog.current_setting('server_version_num')::integer"
    ).fetchone()
    if row is None or type(row[0]) is not int:
        raise pytest.fail.Exception(
            "server_version_num is not an integer", pytrace=False
        )
    return check_server_version(row[0])


@pytest.fixture
def pg_admin(pg_dsn: RedactedDsn) -> Generator[PgConnection]:
    """Autocommit superuser connection to a clean cluster, reset again after the test.

    The reset after the test uses a new connection, so it also works when the test
    restarted the server (TC-29) or left this session unusable.

    Clean: no schema tracechain, no tracechain_* role. The schema is not applied: tests
    of the script's refusals prepare the state first. The DSN of TRACECHAIN_TEST_DSN
    must be a superuser (the script needs one, D103) on the database tracechain_test
    (``reset_cluster``); otherwise the test fails before anything is dropped.
    """
    conn = connect(
        pg_dsn, f"the test database named by {DSN_VARIABLE}", autocommit=True
    )
    try:
        is_superuser = conn.execute("SELECT current_setting('is_superuser')").fetchone()
        if is_superuser != ("on",):
            pytest.fail(f"{DSN_VARIABLE} must name a superuser", pytrace=False)
        reset_cluster(conn)
        yield conn
    finally:
        # Ends the session of the test: its transaction, locks and settings go with it.
        conn.close()
    cleanup = connect(
        pg_dsn, f"the test database named by {DSN_VARIABLE}", autocommit=True
    )
    try:
        reset_cluster(cleanup)
    finally:
        cleanup.close()


@pytest.fixture
def apply_schema() -> Callable[[PgConnection], None]:
    """Run ``schema_sql()`` on an autocommit connection (see ``_apply_schema``)."""
    return _apply_schema


@dataclass(frozen=True)
class TracechainDsns:
    """DSNs of the login roles of a database where ``schema_sql()`` was applied.

    ``superuser`` is the test DSN; ``writer`` and ``reader`` are login roles members of
    ``tracechain_writer`` and ``tracechain_reader``, with random passwords. A child
    process gets the raw string through ``reveal()`` in the parent (``RedactedDsn``
    cannot be pickled, on purpose).
    """

    superuser: RedactedDsn
    writer: RedactedDsn
    reader: RedactedDsn
    writer_login: str
    reader_login: str


@pytest.fixture
def pg_tracechain(pg_dsn: RedactedDsn, pg_admin: PgConnection) -> TracechainDsns:
    """Schema applied to a clean cluster, with one writer and one reader login role."""
    _apply_schema(pg_admin)
    writer_password = create_login(pg_admin, WRITER_LOGIN, "tracechain_writer")
    reader_password = create_login(pg_admin, READER_LOGIN, "tracechain_reader")
    return TracechainDsns(
        superuser=pg_dsn,
        writer=login_dsn(pg_dsn, WRITER_LOGIN, writer_password),
        reader=login_dsn(pg_dsn, READER_LOGIN, reader_password),
        writer_login=WRITER_LOGIN,
        reader_login=READER_LOGIN,
    )


@pytest.fixture
def pg_writer(pg_tracechain: TracechainDsns) -> Generator[PgConnection]:
    """Autocommit connection as the writer login role, closed after the test."""
    conn = connect(
        pg_tracechain.writer, "the database as the test writer", autocommit=True
    )
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def pg_reader(pg_tracechain: TracechainDsns) -> Generator[PgConnection]:
    """Autocommit connection as the reader login role, closed after the test."""
    conn = connect(
        pg_tracechain.reader, "the database as the test reader", autocommit=True
    )
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def writer_journal(pg_tracechain: TracechainDsns) -> Journal:
    """A ``Journal`` on the DSN of the writer login role."""
    return Journal(pg_tracechain.writer.reveal())


_CHAIN_COLUMNS = (*HASHED_FIELDS, "entry_hash")
_CHAIN_QUERY = (
    "SELECT format_version, seq, ts, trace_id, span_id, parent_span_id, actor, action,"
    " status, error_code, duration_ms, attrs, prev_hash, entry_hash"
    " FROM ONLY tracechain.tracechain_entries ORDER BY seq"
)


def _chain_failure(seq: object, reason: str) -> NoReturn:
    pytest.fail(f"chain check failed at seq {seq}: {reason}", pytrace=False)


def check_chain(conn: PgConnection) -> int:
    """Check the whole log as read by ``conn``; return the number of entries.

    ``seq`` must run 1 to n with no gap, the first ``prev_hash`` must be the genesis
    value and each later one the ``entry_hash`` of the entry before, and each
    ``entry_hash`` must equal the hash recomputed with ``compute_entry_hash``. Any
    other state fails the test. Test helper for s03; ``verify`` (s04) replaces it.
    """
    rows = conn.execute(_CHAIN_QUERY).fetchall()
    previous_hash = GENESIS_PREV_HASH
    for position, row in enumerate(rows, start=1):
        record = dict(zip(_CHAIN_COLUMNS, row, strict=True))
        seq = record["seq"]
        if type(seq) is not int or seq != position:
            _chain_failure(seq, f"expected seq {position}")
        if record["prev_hash"] != previous_hash:
            _chain_failure(seq, "prev_hash is not the previous entry_hash")
        fields = {name: record[name] for name in HASHED_FIELDS}
        try:
            recomputed = compute_entry_hash(fields)
        except CanonicalFormError as error:
            reason = f"fields cannot be hashed (rule {error.rule})"
        else:
            reason = ""
        if reason:
            _chain_failure(seq, reason)
        if record["entry_hash"] != recomputed:
            _chain_failure(seq, "entry_hash differs from the recomputed hash")
        previous_hash = str(record["entry_hash"])
    return len(rows)


@pytest.fixture
def chain_check(pg_admin: PgConnection) -> Callable[[], int]:
    """``check_chain`` over the superuser connection of ``pg_admin``."""
    return lambda: check_chain(pg_admin)


@pytest.fixture
def chain_check_on() -> Callable[[PgConnection], int]:
    """``check_chain`` over a connection of the test, for after a server restart."""
    return check_chain


# Command fixtures (s04, ST3).
COMMAND_DSN_VARIABLE = "TRACECHAIN_DSN"
COMMAND_TIMEOUT_SECONDS = 120
# The three triggers that refuse UPDATE, DELETE and TRUNCATE (s03, D88).
PROTECTION_TRIGGERS = (
    "tracechain_entries_no_update",
    "tracechain_entries_no_delete",
    "tracechain_entries_no_truncate",
)
_ENTRIES_TABLE = sql.SQL("tracechain.tracechain_entries")

RunVerify = Callable[[RedactedDsn | str | None], subprocess.CompletedProcess[str]]
Tamper = Callable[[Query, Params], int]


def _command_path() -> Path:
    """The installed ``tracechain`` command next to ``sys.executable``, or a failure."""
    command = Path(sys.executable).parent / "tracechain"
    if not command.is_file() or not os.access(command, os.X_OK):
        pytest.fail(
            "the tracechain command is not installed next to the interpreter"
            " (run uv sync)",
            pytrace=False,
        )
    return command


@pytest.fixture
def run_verify() -> RunVerify:
    """Run ``tracechain verify`` as a separate process; return the completed process.

    The environment holds only ``TRACECHAIN_DSN`` (left out when ``dsn`` is ``None``),
    ``PATH`` and ``HOME``, so no ``PG*`` variable of the test run reaches libpq. The
    DSN is passed in the environment, never on the command line (D106). A run longer
    than 120 s fails the test.
    """
    command = _command_path()

    def run(dsn: RedactedDsn | str | None) -> subprocess.CompletedProcess[str]:
        environment = {
            name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ
        }
        if dsn is not None:
            environment[COMMAND_DSN_VARIABLE] = (
                dsn.reveal() if isinstance(dsn, RedactedDsn) else dsn
            )
        try:
            # S603: the command is the installed tracechain script with a fixed
            # argument; the DSN goes through the environment only.
            return subprocess.run(  # noqa: S603
                [str(command), "verify"],
                env=environment,
                capture_output=True,
                text=True,
                timeout=COMMAND_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            pytest.fail(
                f"tracechain verify ran longer than {COMMAND_TIMEOUT_SECONDS} s",
                pytrace=False,
            )

    return run


# Output of the command (review.md R5, V7): one JSON object on one line.
JsonLine = Callable[[str, dict[str, object] | None], dict[str, object]]
_JSON_LINE_SEPARATORS = (",", ":")


class _Pairs(list[tuple[str, object]]):
    """The members of a JSON object in their order, duplicates kept."""


def _reject_constant(name: str) -> NoReturn:
    pytest.fail(f"the output holds the JSON constant {name}", pytrace=False)


def json_line_of(text: str, expected: dict[str, object] | None) -> dict[str, object]:
    """The JSON object of a command output; fails unless it has the V1 form.

    ``text`` must be exactly one line ending with a newline, printable ASCII only (so
    no raw control or non-ASCII character), holding one JSON object written in the
    compact form (no space between tokens), with distinct keys and values that are
    text, integers (never booleans) or ``null``. With ``expected``, the keys must come
    in its order and every value must be equal and of the same type (``1`` and
    ``True`` differ). Format failures use fixed messages: the output is not repeated.
    """
    if type(text) is not str:
        pytest.fail("the output is not text", pytrace=False)
    if not text.endswith("\n") or text.count("\n") != 1:
        pytest.fail("the output is not exactly one line", pytrace=False)
    line = text.removesuffix("\n")
    if any(not " " <= char <= "~" for char in line):
        pytest.fail("the output holds a non-printable ASCII character", pytrace=False)
    value: object = None
    try:
        value = json.loads(
            line, object_pairs_hook=_Pairs, parse_constant=_reject_constant
        )
    except json.JSONDecodeError:
        value = None
    # Failed after the except block: the decoding error is not chained to it.
    if value is None:
        pytest.fail("the output is not valid JSON", pytrace=False)
    if type(value) is not _Pairs:
        pytest.fail("the output is not one JSON object", pytrace=False)
    keys = [key for key, _ in value]
    if len(set(keys)) != len(keys):
        pytest.fail("the output repeats a key", pytrace=False)
    for _, item in value:
        if item is not None and type(item) not in (str, int):
            pytest.fail("the output holds a value of another type", pytrace=False)
    fields = dict(value)
    compact = json.dumps(fields, ensure_ascii=True, separators=_JSON_LINE_SEPARATORS)
    if compact != line:
        pytest.fail("the output is not in the compact form", pytrace=False)
    if expected is not None:
        assert [(key, type(item).__name__, item) for key, item in value] == [
            (key, type(item).__name__, item) for key, item in expected.items()
        ]
    return fields


@pytest.fixture
def json_line() -> JsonLine:
    """``json_line_of``, for the tests that read the output of the command."""
    return json_line_of


def trigger_modes(conn: PgConnection) -> dict[str, str]:
    """``tgenabled`` of each non-internal trigger of the entries table, by name."""
    rows = conn.execute(
        "SELECT t.tgname, t.tgenabled FROM pg_catalog.pg_trigger AS t"
        " WHERE t.tgrelid = 'tracechain.tracechain_entries'::pg_catalog.regclass"
        " AND NOT t.tgisinternal"
    ).fetchall()
    return {str(name): str(mode) for name, mode in rows}


@pytest.fixture
def tamper(pg_admin: PgConnection) -> Tamper:
    """Change stored entries as superuser, the protections restored afterwards.

    ``tamper(query, params)`` runs in one transaction: ``DISABLE TRIGGER`` on the three
    protection triggers, ``query`` with ``params``, ``ENABLE ALWAYS TRIGGER`` on the
    three. Then the three must be in mode ``A`` again, or the test fails: without the
    restore, ``verify`` would stop at ``PROTECTION_MISSING`` and never read the chain.
    Returns the row count of ``query``. A statement that changes no row fails the test
    and the transaction is rolled back, so a tamper that tampers nothing never passes.
    """

    def run(query: Query, params: Params) -> int:
        with pg_admin.transaction():
            for name in PROTECTION_TRIGGERS:
                pg_admin.execute(
                    sql.SQL("ALTER TABLE {} DISABLE TRIGGER {}").format(
                        _ENTRIES_TABLE, sql.Identifier(name)
                    )
                )
            changed = pg_admin.execute(query, params).rowcount
            if changed == 0:
                pytest.fail("the tamper statement changed no row", pytrace=False)
            for name in PROTECTION_TRIGGERS:
                pg_admin.execute(
                    sql.SQL("ALTER TABLE {} ENABLE ALWAYS TRIGGER {}").format(
                        _ENTRIES_TABLE, sql.Identifier(name)
                    )
                )
        modes = trigger_modes(pg_admin)
        if {name: modes.get(name) for name in PROTECTION_TRIGGERS} != dict.fromkeys(
            PROTECTION_TRIGGERS, "A"
        ):
            pytest.fail("the protection triggers were not restored", pytrace=False)
        return changed

    return run


VERIFY_DURATION_PROPERTY = "verify_100000_duration_s"


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """Print the duration of ``verify`` over 100,000 entries recorded by TC-32.

    Read from the ``user_properties`` of the call reports, passed or failed. Only the
    test id and the number are printed.
    """
    lines = [
        f"{report.nodeid}: {value} s"
        for outcome in ("passed", "failed")
        for report in terminalreporter.stats.get(outcome, [])
        if getattr(report, "when", None) == "call"
        for name, value in getattr(report, "user_properties", [])
        if name == VERIFY_DURATION_PROPERTY
    ]
    if lines:
        terminalreporter.section("TC-32 verify duration at 100,000 entries")
        for line in lines:
            terminalreporter.write_line(line)


# Leak search (s06, TC-34; D04, D73). A needle is the fictional prompt held by a test
# agent, one of its values or a normalised form of them; a haystack is one stored value
# or one part of the output of verify. The search reports where a needle is found and
# how (kind and length), never the matched text, so a failure message cannot repeat
# the content it detected (rule 2, E03).
LEAK_MIN_FRAGMENT = 4
LEAK_SCHEMA = "tracechain"
LEAK_ENTRIES_TABLE = "tracechain_entries"
LEAK_ENTRIES_COLUMNS = (*HASHED_FIELDS, "entry_hash")
# Relation kinds of pg_class: tables are read, indexes and sequences hold nothing a
# caller wrote and are skipped on purpose; any other kind fails the search.
LEAK_READ_KINDS = frozenset({"r", "p"})
LEAK_SKIPPED_KINDS = frozenset({"i", "S"})
# Column types read as text. Any other type (bytea, which casts to \x hex) fails.
LEAK_COLUMN_TYPES = frozenset({"text", "integer", "bigint", "smallint", "jsonb"})
# Every 16-hex window of every digest is looked up in every value (truncated hash,
# Q-6 widened after review).
LEAK_HEX_WINDOW = 16
# Fixed words that may appear in any stored value or in the output of verify. A needle
# 4-gram found here would be a false hit, so it fails the precondition instead.
LEAK_BASE_VOCABULARY = (
    *sorted(ACTIONS),
    *sorted(STATUSES),
    *sorted(ATTRS_KEYS),
    "sha256:",
    "result",
    "entries",
    "last_seq",
    "last_entry_hash",
    "anomaly",
    "error",
    "null",
    "true",
    "false",
)

# Kinds of relations that can hold data written by someone; outside the schema
# tracechain, one of them in a schema other than the system ones fails the search.
LEAK_DATA_KINDS = frozenset({"r", "p", "v", "m", "f"})
LEAK_SYSTEM_SCHEMAS = frozenset({"pg_catalog", "information_schema", "pg_toast"})

LeakFragments = Literal["all", "none"]
_LEAK_HEX_RUN = re.compile(r"[0-9a-fA-F]+", re.ASCII)
_LEAK_BASE64_RUN = re.compile(r"[A-Za-z0-9+/_-]+", re.ASCII)
_LEAK_URLSAFE = str.maketrans("-_", "+/")


def _accent_free(text: str) -> str:
    """``text`` in NFKD form with the combining marks removed (Q-1)."""
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", text)
        if not unicodedata.combining(char)
    )


def _leak_forms(value: str) -> list[str]:
    """``value`` and its normalised forms: casefolded, accent-free, no whitespace, and
    for an email its local part and domain apart."""
    bases = [value, _accent_free(value)]
    if "@" in value:
        for base in list(bases):
            bases.extend(base.split("@"))
    forms: list[str] = []
    for base in bases:
        for form in (base, "".join(base.split())):
            forms.extend((form, form.casefold()))
    return list(dict.fromkeys(form for form in forms if form))


def _substrings(text: str) -> set[str]:
    """Every substring of ``text`` of ``LEAK_MIN_FRAGMENT`` characters or more."""
    return {
        text[start:end]
        for start in range(len(text))
        for end in range(start + LEAK_MIN_FRAGMENT, len(text) + 1)
    }


def _md5(data: bytes) -> bytes:
    return hashlib.md5(data, usedforsecurity=False).digest()


def _sha1(data: bytes) -> bytes:
    return hashlib.sha1(data, usedforsecurity=False).digest()


def _sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


# The digests looked up, by hit kind. Only these three (Victor, 2026-12-25).
LEAK_DIGESTS: tuple[tuple[str, Callable[[bytes], bytes]], ...] = (
    ("sha256", _sha256),
    ("sha1", _sha1),
    ("md5", _md5),
)


@final
class _DigestNeedles:
    """The digests of one algorithm: whole hex (any case), the base64 text without
    padding (standard; URL-safe is translated first), and every 16-hex window, kept
    as a sorted array of 64-bit integers looked up by bisection."""

    __slots__ = ("_b64", "_b64_length", "_hex", "_hex_length", "_windows")

    def __init__(self, digests: Sequence[bytes]) -> None:
        size = len(digests[0])
        self._hex_length = 2 * size
        self._b64_length = -(-4 * size // 3)
        self._hex = frozenset(digest.hex() for digest in digests)
        self._b64 = frozenset(
            base64.b64encode(digest).decode("ascii")[: self._b64_length]
            for digest in digests
        )
        mask = (1 << (4 * LEAK_HEX_WINDOW)) - 1
        windows: list[int] = []
        for digest in digests:
            number = int.from_bytes(digest, "big")
            windows.extend(
                (number >> shift) & mask
                for shift in range(0, 4 * (self._hex_length - LEAK_HEX_WINDOW) + 1, 4)
            )
        windows.sort()
        self._windows = array("Q", windows)

    @property
    def count(self) -> int:
        return len(self._hex)

    def _has_window(self, window: str) -> bool:
        value = int(window, 16)
        index = bisect.bisect_left(self._windows, value)
        return index < len(self._windows) and self._windows[index] == value

    def longest(self, hex_runs: Sequence[str], b64_runs: Sequence[str]) -> int:
        """Length of the longest token found: the whole hex digest, its base64 text,
        or 16 for a 16-hex window; 0 if none."""
        found = 0
        for run in hex_runs:
            folded = run.lower()
            for start in range(len(folded) - self._hex_length + 1):
                if folded[start : start + self._hex_length] in self._hex:
                    return self._hex_length
            if found < LEAK_HEX_WINDOW:
                for start in range(len(folded) - LEAK_HEX_WINDOW + 1):
                    if self._has_window(folded[start : start + LEAK_HEX_WINDOW]):
                        found = LEAK_HEX_WINDOW
                        break
        for run in b64_runs:
            standard = run.translate(_LEAK_URLSAFE)
            for start in range(len(standard) - self._b64_length + 1):
                if standard[start : start + self._b64_length] in self._b64:
                    found = max(found, self._b64_length)
                    break
        return found


def _decoded_runs(text: str) -> list[tuple[str, str]]:
    """(kind, text) of every hex run of ``text`` decoded at both nibble alignments and
    of every base64 run (standard or URL-safe, padded or not) decoded at its four
    alignments, as UTF-8 with replacement. A run too short to hold 4 bytes is left
    out. Decoding the haystack finds the encoding of a needle at any offset and of
    any length, which encoding the needles could not (base64 depends on alignment)."""
    decoded: list[tuple[str, str]] = []
    for run in _LEAK_HEX_RUN.findall(text):
        for offset in (0, 1):
            chunk = run[offset:]
            chunk = chunk[: len(chunk) // 2 * 2]
            if len(chunk) >= 2 * LEAK_MIN_FRAGMENT:
                data = bytes.fromhex(chunk)
                decoded.append(("hex", data.decode("utf-8", errors="replace")))
    for run in _LEAK_BASE64_RUN.findall(text):
        standard = run.translate(_LEAK_URLSAFE)
        for offset in range(4):
            chunk = standard[offset:]
            rest = len(chunk) % 4
            if rest == 1:
                chunk = chunk[:-1]
            elif rest:
                chunk += "=" * (4 - rest)
            if len(chunk) < 2 * LEAK_MIN_FRAGMENT:
                continue
            # The chunk holds only base64 characters and its length is a multiple of
            # 4, so decoding cannot fail; if it ever did, the error would propagate.
            data = base64.b64decode(chunk)
            decoded.append(("base64", data.decode("utf-8", errors="replace")))
    return decoded


@final
class LeakNeedles:
    """What the leak search looks for, built once from the values of a prompt.

    - fragments: every substring of 4 characters or more of every casefolded form;
    - hex and base64 of the clear value: the hex and base64 runs of a haystack are
      decoded and searched for fragments (kinds ``hex`` and ``base64``), so the
      UTF-8 bytes of any substring of 4 characters or more of a form, encoded in hex
      (any case) or base64 (standard or URL-safe, padded or not), are found;
    - SHA-256, SHA-1 and MD5 of the UTF-8 bytes of every substring of 4 characters or
      more of every form, looked up as hex (any case, with or without a prefix such
      as ``sha256:``), as base64 (standard or URL-safe, padded or not), and as any
      16-hex window of a digest (kinds ``sha256``, ``sha1``, ``md5``).

    ``repr`` never shows a needle: pytest may print it when a test fails.
    """

    __slots__ = ("_digests", "_forms", "_grams", "_wholes")

    def __init__(self, values: Mapping[str, str], vocabulary: Iterable[str]) -> None:
        if not values or any(
            type(value) is not str or len(value) < LEAK_MIN_FRAGMENT
            for value in values.values()
        ):
            pytest.fail(
                "every leak needle must be a text of 4 characters or more",
                pytrace=False,
            )
        forms = [form for value in values.values() for form in _leak_forms(value)]
        folded = list(dict.fromkeys(form.casefold() for form in forms))
        grams = {
            form[start : start + LEAK_MIN_FRAGMENT]
            for form in folded
            for start in range(len(form) - LEAK_MIN_FRAGMENT + 1)
        }
        self._forms = tuple(folded)
        self._grams = frozenset(grams)
        self._wholes = tuple(
            dict.fromkeys(
                form.casefold()
                for value in values.values()
                for form in (value, _accent_free(value))
            )
        )
        originals = [*LEAK_BASE_VOCABULARY, *vocabulary]
        words = [word.casefold() for word in originals]
        if any(gram in word for gram in grams for word in words):
            pytest.fail(
                "leak search precondition: a needle 4-gram occurs in the fixed"
                " vocabulary, change the prompt",
                pytrace=False,
            )
        # Also the encoded needles: a vocabulary word that decodes (hex or base64, as
        # written: base64 is case-sensitive) to a needle fragment would be a false hit.
        if any(self.longest_encoded(word, "all") for word in originals):
            pytest.fail(
                "leak search precondition: a vocabulary word decodes (hex or base64)"
                " to a needle fragment, change the prompt",
                pytrace=False,
            )
        hashed: set[bytes] = set()
        for form in forms:
            hashed.update(text.encode("utf-8") for text in _substrings(form))
        self._digests = tuple(
            (kind, _DigestNeedles([algorithm(data) for data in hashed]))
            for kind, algorithm in LEAK_DIGESTS
        )

    def __repr__(self) -> str:
        return "LeakNeedles(<redacted>)"

    @property
    def digest_count(self) -> int:
        return sum(digests.count for _, digests in self._digests)

    def has_fragment(self, text: str) -> bool:
        """Whether ``text`` holds a needle 4-gram, case ignored."""
        folded = text.casefold()
        return any(
            folded[start : start + LEAK_MIN_FRAGMENT] in self._grams
            for start in range(len(folded) - LEAK_MIN_FRAGMENT + 1)
        )

    def holds_needle(self, text: str) -> bool:
        """Whether any search (fragment, decoded hex or base64, digest) hits it."""
        return bool(
            self.longest_fragment(text, "all")[0]
            or self.longest_encoded(text, "all")
            or self.longest_digests(text)
        )

    def longest_fragment(self, text: str, fragments: LeakFragments) -> tuple[int, bool]:
        """Length of the longest needle fragment in ``text``, and whether a whole value
        is in it. ``none`` searches no fragment (a value checked equal to a hash)."""
        if fragments == "none":
            return 0, False
        folded = text.casefold()
        longest = 0
        for start in range(len(folded) - LEAK_MIN_FRAGMENT + 1):
            gram = folded[start : start + LEAK_MIN_FRAGMENT]
            if gram not in self._grams:
                continue
            end = start + LEAK_MIN_FRAGMENT
            while end < len(folded) and any(
                folded[start : end + 1] in form for form in self._forms
            ):
                end += 1
            longest = max(longest, end - start)
        whole = longest > 0 and any(value in folded for value in self._wholes)
        return longest, whole

    def longest_encoded(self, text: str, fragments: LeakFragments) -> dict[str, int]:
        """By kind (``hex``, ``base64``), the longest needle fragment, in characters,
        in the decoded runs of ``text``. ``none`` searches nothing (fragment search)."""
        found: dict[str, int] = {}
        if fragments == "none":
            return found
        for kind, decoded in _decoded_runs(text):
            length, _ = self.longest_fragment(decoded, "all")
            if length > found.get(kind, 0):
                found[kind] = length
        return found

    def longest_digests(self, text: str) -> dict[str, int]:
        """By kind (``sha256``, ``sha1``, ``md5``), the length of the longest digest
        token of a needle in ``text``."""
        hex_runs = _LEAK_HEX_RUN.findall(text)
        b64_runs = _LEAK_BASE64_RUN.findall(text)
        found: dict[str, int] = {}
        for kind, digests in self._digests:
            length = digests.longest(hex_runs, b64_runs)
            if length:
                found[kind] = length
        return found


@dataclass(frozen=True)
class LeakHaystack:
    """One place searched: ``where`` (table or ``verify``), ``column``, ``row``.

    ``fragments`` says whether fragments are searched (``all``, or ``none`` for a
    value checked equal to a recomputed hash, which also skips the decoded hex and
    base64); digest tokens, 16-hex windows included, are always searched. ``repr``
    leaves the text out.
    """

    where: str
    column: str
    row: str
    text: str = field(repr=False)
    fragments: LeakFragments = "all"


@dataclass(frozen=True)
class LeakHit:
    """A needle found: where, and the kind (``value``, ``fragment``, ``hex``,
    ``base64``, ``sha256``, ``sha1``, ``md5``) and length of the longest match (in
    clear characters for a fragment, in encoded characters for a digest). Never the
    matched text."""

    where: str
    column: str
    row: str
    kind: str
    length: int

    @property
    def label(self) -> str:
        return f"{self.where}.{self.column}[{self.row}] {self.kind} {self.length}"


def leak_search(
    needles: LeakNeedles, haystacks: Iterable[LeakHaystack]
) -> tuple[LeakHit, ...]:
    """Every hit of ``needles`` in ``haystacks``, at most one per haystack and kind."""
    hits: list[LeakHit] = []
    for stack in haystacks:
        if type(stack.text) is not str:
            pytest.fail("a leak haystack is not text", pytrace=False)
        place = (stack.where, stack.column, stack.row)
        length, whole = needles.longest_fragment(stack.text, stack.fragments)
        if length:
            hits.append(LeakHit(*place, "value" if whole else "fragment", length))
        for kind, encoded in needles.longest_encoded(
            stack.text, stack.fragments
        ).items():
            hits.append(LeakHit(*place, kind, encoded))
        for kind, digest in needles.longest_digests(stack.text).items():
            hits.append(LeakHit(*place, kind, digest))
    return tuple(hits)


def check_leak_catalogue(
    relations: Sequence[tuple[str, str]],
    columns: Mapping[str, Sequence[tuple[str, str]]],
) -> list[str]:
    """The tables to read, from the relations (name, kind) of the schema and the
    columns (name, type) of each table. Deny by default: no table, a relation of an
    unknown kind, a table without columns or a column of another type fails."""
    tables: list[str] = []
    for name, kind in relations:
        if kind in LEAK_SKIPPED_KINDS:
            continue
        if kind not in LEAK_READ_KINDS:
            pytest.fail(
                f"leak search: relation {name} of kind {kind} is not searched",
                pytrace=False,
            )
        tables.append(name)
    if not tables:
        pytest.fail("leak search: no table in the schema", pytrace=False)
    for name in tables:
        table_columns = columns.get(name, ())
        if not table_columns:
            pytest.fail(f"leak search: table {name} has no column", pytrace=False)
        for column, column_type in table_columns:
            if column_type not in LEAK_COLUMN_TYPES:
                pytest.fail(
                    f"leak search: column {name}.{column} of type {column_type}"
                    " is not searched",
                    pytrace=False,
                )
    return tables


_LEAK_RELATIONS = (
    "SELECT c.oid::bigint, c.relname::text, c.relkind::text"
    " FROM pg_catalog.pg_class AS c"
    " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
    " WHERE n.nspname = %s ORDER BY c.relname"
)
_LEAK_COLUMNS = (
    "SELECT a.attname::text, pg_catalog.format_type(a.atttypid, a.atttypmod)"
    " FROM pg_catalog.pg_attribute AS a"
    " WHERE a.attrelid = %s::bigint::pg_catalog.oid AND a.attnum > 0"
    " AND NOT a.attisdropped ORDER BY a.attnum"
)


@dataclass(frozen=True)
class LeakScan:
    """Result of ``leak_scan_of``: the hits, and what was read, so a test can check
    that the read was not blind. ``values`` maps (table, column) to (row, text) pairs;
    ``repr`` leaves the values out."""

    hits: tuple[LeakHit, ...]
    columns: dict[str, tuple[str, ...]]
    values: dict[tuple[str, str], tuple[tuple[str, str | None], ...]] = field(
        repr=False
    )


def _checked_entry_hashes(
    conn: PgConnection, columns: tuple[str, ...]
) -> tuple[set[str], set[str], str | None]:
    """Rows (``seq``) whose ``entry_hash`` equals the hash recomputed over the 13 other
    fields, rows whose ``prev_hash`` is the genesis value at ``seq`` 1 or the
    ``entry_hash`` of the row before, and the last ``entry_hash``. Only these values
    are exempt from the fragment search; nothing is exempt if the table differs."""
    if columns != LEAK_ENTRIES_COLUMNS:
        return set(), set(), None
    rows = conn.execute(_CHAIN_QUERY).fetchall()
    hash_rows: set[str] = set()
    link_rows: set[str] = set()
    previous: object = None
    last: str | None = None
    for row in rows:
        record = dict(zip(_CHAIN_COLUMNS, row, strict=True))
        seq = str(record["seq"])
        try:
            recomputed = compute_entry_hash({n: record[n] for n in HASHED_FIELDS})
        except CanonicalFormError:
            # A row that cannot be hashed is not checked: it loses the exemption.
            recomputed = None
        if recomputed is not None and record["entry_hash"] == recomputed:
            hash_rows.add(seq)
        expected_prev = GENESIS_PREV_HASH if record["seq"] == 1 else previous
        if expected_prev is not None and record["prev_hash"] == expected_prev:
            link_rows.add(seq)
        previous = record["entry_hash"]
        checked = seq in hash_rows and type(record["entry_hash"]) is str
        last = str(record["entry_hash"]) if checked else None
    return hash_rows, link_rows, last


def _leak_fragments_mode(
    column: str, row: str, exempt: tuple[set[str], set[str]]
) -> LeakFragments:
    hash_rows, link_rows = exempt
    if column == "entry_hash" and row in hash_rows:
        return "none"
    if column == "prev_hash" and row in link_rows:
        return "none"
    return "all"


def check_leak_outside(relations: Iterable[tuple[str, str, str]]) -> None:
    """Deny by default beyond the schema: a relation (schema, name, kind) that can
    hold data, in a schema other than tracechain and the system ones, fails."""
    for schema, name, kind in relations:
        if kind in LEAK_DATA_KINDS and schema not in {
            *LEAK_SYSTEM_SCHEMAS,
            LEAK_SCHEMA,
        }:
            pytest.fail(
                f"leak search: relation {schema}.{name} of kind {kind} is outside"
                " the schema tracechain",
                pytrace=False,
            )


_LEAK_ALL_RELATIONS = (
    "SELECT n.nspname::text, c.relname::text, c.relkind::text"
    " FROM pg_catalog.pg_class AS c"
    " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
    " ORDER BY n.nspname, c.relname"
)


def leak_db_haystacks(
    conn: PgConnection,
) -> tuple[list[LeakHaystack], LeakScan, str | None]:
    """Read every column of every row of every table of the schema, from the catalogue.

    Returns the haystacks, a ``LeakScan`` without hits, and the last ``entry_hash``
    checked equal to its recomputed hash (``None`` otherwise).
    """
    check_leak_outside(
        (str(schema), str(name), str(kind))
        for schema, name, kind in conn.execute(_LEAK_ALL_RELATIONS).fetchall()
    )
    relation_rows = conn.execute(_LEAK_RELATIONS, (LEAK_SCHEMA,)).fetchall()
    relations = [(str(name), str(kind)) for _, name, kind in relation_rows]
    oids = {str(name): oid for oid, name, _ in relation_rows}
    columns: dict[str, list[tuple[str, str]]] = {}
    for name, kind in relations:
        if kind in LEAK_READ_KINDS:
            rows = conn.execute(_LEAK_COLUMNS, (oids[name],)).fetchall()
            columns[name] = [
                (str(column), str(column_type)) for column, column_type in rows
            ]
    tables = check_leak_catalogue(relations, columns)
    haystacks: list[LeakHaystack] = []
    read_columns: dict[str, tuple[str, ...]] = {}
    values: dict[tuple[str, str], tuple[tuple[str, str | None], ...]] = {}
    last_hash: str | None = None
    for table in tables:
        names = tuple(column for column, _ in columns[table])
        read_columns[table] = names
        hash_rows, link_rows, last = (
            _checked_entry_hashes(conn, names)
            if table == LEAK_ENTRIES_TABLE
            else (set(), set(), None)
        )
        if table == LEAK_ENTRIES_TABLE:
            last_hash = last
        order = sql.Identifier("seq") if "seq" in names else sql.SQL("ctid")
        for column in names:
            query = sql.SQL(
                "SELECT {order}::text, {column}::text FROM ONLY {table}"
                " ORDER BY {order}"
            ).format(
                order=order,
                column=sql.Identifier(column),
                table=sql.Identifier(LEAK_SCHEMA, table),
            )
            read = tuple(
                (str(row), None if text is None else str(text))
                for row, text in conn.execute(query).fetchall()
            )
            values[(table, column)] = read
            for row, text in read:
                if text is None:
                    continue
                haystacks.append(
                    LeakHaystack(
                        where=f"{LEAK_SCHEMA}.{table}",
                        column=column,
                        row=row,
                        text=text,
                        fragments=_leak_fragments_mode(
                            column, row, (hash_rows, link_rows)
                        ),
                    )
                )
    scan = LeakScan(hits=(), columns=read_columns, values=values)
    return haystacks, scan, last_hash


class _LeakPairs(list[tuple[str, object]]):
    """The members of a JSON object in their order, duplicates kept."""


def leak_verify_haystacks(
    completed: subprocess.CompletedProcess[str], last_entry_hash: str | None
) -> list[LeakHaystack]:
    """The stdout and stderr of a run of verify, line by line.

    A line holding a JSON object is split into its keys and values (duplicates kept,
    escapes decoded); any other line is searched whole. ``last_entry_hash`` is exempt
    from the fragment search only when it equals ``last_entry_hash``, the stored hash
    checked equal to its recomputed value.
    """
    haystacks: list[LeakHaystack] = []
    for stream, text in (("stdout", completed.stdout), ("stderr", completed.stderr)):
        if type(text) is not str:
            pytest.fail("the output of verify is not text", pytrace=False)
        for number, line in enumerate(text.splitlines(), start=1):
            row = str(number)
            pairs: object = None
            try:
                pairs = json.loads(line, object_pairs_hook=_LeakPairs)
            except ValueError:
                pairs = None
            if type(pairs) is not _LeakPairs:
                haystacks.append(LeakHaystack("verify", stream, row, line))
                continue
            for key, value in pairs:
                haystacks.append(LeakHaystack("verify", f"{stream}:key", row, key))
                if value is None:
                    continue
                item = (
                    value
                    if type(value) is str
                    else json.dumps(value, ensure_ascii=False)
                )
                exempt = (
                    key == "last_entry_hash"
                    and last_entry_hash is not None
                    and value == last_entry_hash
                )
                haystacks.append(
                    LeakHaystack(
                        "verify",
                        f"{stream}:{key}",
                        row,
                        item,
                        fragments="none" if exempt else "all",
                    )
                )
    return haystacks


def leak_scan_of(
    conn: PgConnection,
    needles: LeakNeedles,
    completed: subprocess.CompletedProcess[str],
) -> LeakScan:
    """Search ``needles`` in the whole schema ``tracechain`` read by ``conn`` (a
    superuser) and in the output of verify ``completed``. The one search of TC-34 and
    of its negative controls."""
    haystacks, read, last_hash = leak_db_haystacks(conn)
    haystacks.extend(leak_verify_haystacks(completed, last_hash))
    return LeakScan(
        hits=leak_search(needles, haystacks), columns=read.columns, values=read.values
    )


@dataclass(frozen=True)
class LeakParts:
    """The parts of the leak search, for its unit tests (no database)."""

    haystack: type[LeakHaystack]
    search: Callable[[LeakNeedles, Iterable[LeakHaystack]], tuple[LeakHit, ...]]
    check_catalogue: Callable[
        [Sequence[tuple[str, str]], Mapping[str, Sequence[tuple[str, str]]]],
        list[str],
    ]
    verify_haystacks: Callable[
        [subprocess.CompletedProcess[str], str | None], list[LeakHaystack]
    ]
    check_outside: Callable[[Iterable[tuple[str, str, str]]], None]


@functools.lru_cache(maxsize=8)
def _cached_needles(
    values: tuple[tuple[str, str], ...], vocabulary: tuple[str, ...]
) -> LeakNeedles:
    return LeakNeedles(dict(values), vocabulary)


def leak_needles_of(
    values: Mapping[str, str], vocabulary: Iterable[str]
) -> LeakNeedles:
    """``LeakNeedles(values, vocabulary)``, built once per run for the same input (a
    failed precondition is not cached, so it fails every time)."""
    return _cached_needles(tuple(values.items()), tuple(vocabulary))


@pytest.fixture
def leak_needles() -> Callable[[Mapping[str, str], Iterable[str]], LeakNeedles]:
    """``leak_needles_of(values, vocabulary)``: the needles of a prompt."""
    return leak_needles_of


@pytest.fixture
def leak_scan() -> Callable[
    [PgConnection, LeakNeedles, subprocess.CompletedProcess[str]], LeakScan
]:
    """``leak_scan_of(conn, needles, completed)``: the search of TC-34."""
    return leak_scan_of


@pytest.fixture
def leak_parts() -> LeakParts:
    """The parts of the leak search, for ``test_leak_search.py``."""
    return LeakParts(
        haystack=LeakHaystack,
        search=leak_search,
        check_catalogue=check_leak_catalogue,
        verify_haystacks=leak_verify_haystacks,
        check_outside=check_leak_outside,
    )
