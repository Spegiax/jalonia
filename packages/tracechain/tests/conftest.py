"""Fixtures for the tests that need the PostgreSQL named by TRACECHAIN_TEST_DSN (S01-3).

Deny by default: a missing DSN or an unreachable database fails the test, it never
skips. The DSN carries a password, so it never reaches a message or a test report:
failures use ``pytrace=False`` and are raised ``from None``, which drops the driver
error and its text. ``pg_dsn`` hands out a ``RedactedDsn``, never the raw string,
because pytest prints the arguments of any failing test or fixture.
"""

import json
import os
import re
import secrets
import subprocess
import sys
from collections.abc import Callable, Generator
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn, final

import psycopg
import pytest
from jalonia.tracechain import (
    GENESIS_PREV_HASH,
    HASHED_FIELDS,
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
