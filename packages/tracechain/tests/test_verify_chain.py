"""``verify`` against the real PostgreSQL (s04, ST1 and ST4; contract B7, D107).

The ST1 tests assert the result of ``verify()`` run in-process with the reader login
(D107). The ST4 tampering tests (TC-13 to TC-16, TC-20, TC-24, TC-25) build 100 entries
with ``Journal``, tamper as superuser with ``tamper``, read the rows before and after to
prove the stored state changed, then run the ``tracechain verify`` command with the
reader login. All values are fictional.
"""

import json
import secrets
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from typing import NamedTuple, Protocol

import psycopg
import pytest
from jalonia.tracechain import HASHED_FIELDS, Entry, Journal, compute_entry_hash
from jalonia.tracechain import _verify as verify_module
from jalonia.tracechain._verify import (
    CONNECTION_PARAMETERS,
    Anomaly,
    Valid,
    VerifyError,
    verify,
)
from psycopg import Connection, sql
from psycopg.abc import Params, Query
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb

PgConnection = Connection[tuple[object, ...]]
ChainCheck = Callable[[], int]
Completed = subprocess.CompletedProcess[str]
Tamper = Callable[[Query, Params], int]

TABLE = "tracechain.tracechain_entries"
NO_ROLE_LOGIN = "tracechain_test_norole_login"
TRIGGERS = (
    "tracechain_entries_no_update",
    "tracechain_entries_no_delete",
    "tracechain_entries_no_truncate",
)


class Dsn(Protocol):
    def reveal(self) -> str: ...


class TracechainDsns(Protocol):
    """What this file reads from the ``pg_tracechain`` fixture of conftest.py."""

    @property
    def superuser(self) -> Dsn: ...
    @property
    def writer(self) -> Dsn: ...
    @property
    def reader(self) -> Dsn: ...
    @property
    def reader_login(self) -> str: ...


RunVerify = Callable[[Dsn | str | None], Completed]
JsonLine = Callable[[str, dict[str, object] | None], dict[str, object]]


# Helpers.


def append_entries(
    journal: Journal, n: int, *, filled: frozenset[int] = frozenset()
) -> list[Entry]:
    """Append ``n`` entries; those whose seq is in ``filled`` set the nullable ones."""
    return [
        journal.append(
            trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
            span_id=f"{index:016x}",
            parent_span_id=f"{index - 1:016x}" if index in filled else None,
            actor="agent:support",
            action="tool.requested",
            status="error" if index in filled else "ok",
            error_code="TOOL_TIMEOUT" if index in filled else None,
            duration_ms=1200 if index in filled else None,
            attrs={"step": index},
        )
        for index in range(1, n + 1)
    ]


def trigger_modes(conn: PgConnection) -> dict[str, str]:
    rows = conn.execute(
        "SELECT t.tgname, t.tgenabled FROM pg_catalog.pg_trigger AS t"
        " WHERE t.tgrelid = 'tracechain.tracechain_entries'::pg_catalog.regclass"
        " AND NOT t.tgisinternal"
    ).fetchall()
    return {str(name): str(mode) for name, mode in rows}


def stored(conn: PgConnection, column: str, seq: int) -> object:
    row = conn.execute(
        sql.SQL("SELECT {} FROM tracechain.tracechain_entries WHERE seq = %s").format(
            sql.Identifier(column)
        ),
        (seq,),
    ).fetchone()
    assert row is not None
    return row[0]


def closed_port() -> int:
    """A local TCP port with nothing listening (bound then released)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def create_login_without_role(conn: PgConnection, name: str) -> str:
    """Create a login role member of no role; return its random password.

    As ``create_login`` of conftest.py: only the SCRAM verifier reaches the server.
    """
    password = secrets.token_urlsafe(32)
    verifier = conn.pgconn.encrypt_password(
        password.encode("utf-8"), name.encode("utf-8"), b"scram-sha-256"
    )
    conn.execute(
        sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
            sql.Identifier(name), sql.Literal(verifier.decode("ascii"))
        )
    )
    return password


def verify_error(dsn: str) -> VerifyError:
    with pytest.raises(VerifyError) as caught:
        verify(dsn)
    error = caught.value
    assert error.__cause__ is None
    assert error.__context__ is None
    return error


# Valid logs.


@pytest.mark.db
def test_tc12_intact_log_of_100_entries_gives_last_seq_and_hash(
    pg_tracechain: TracechainDsns, writer_journal: Journal, chain_check: ChainCheck
) -> None:
    entries = append_entries(writer_journal, 100)
    assert chain_check() == 100
    assert verify(pg_tracechain.reader.reveal()) == Valid(
        100, 100, entries[-1].entry_hash
    )


@pytest.mark.db
def test_tc18_empty_log_is_valid(pg_tracechain: TracechainDsns) -> None:
    assert verify(pg_tracechain.reader.reveal()) == Valid(0, None, None)


@pytest.mark.db
def test_session_defaults_of_the_reader_are_overridden(
    pg_tracechain: TracechainDsns, pg_admin: PgConnection, writer_journal: Journal
) -> None:
    # Role defaults are applied at connection; verify forces its own settings.
    entries = append_entries(writer_journal, 3)
    login = sql.Identifier(pg_tracechain.reader_login)
    for statement in (
        sql.SQL("ALTER ROLE {} SET search_path = public"),
        sql.SQL("ALTER ROLE {} SET lock_timeout = 0"),
        sql.SQL("ALTER ROLE {} SET statement_timeout = '5min'"),
        sql.SQL("ALTER ROLE {} SET default_transaction_isolation = 'serializable'"),
        sql.SQL("ALTER ROLE {} SET default_transaction_read_only = off"),
    ):
        pg_admin.execute(statement.format(login))
    assert verify(pg_tracechain.reader.reveal()) == Valid(3, 3, entries[-1].entry_hash)


# Anomalies.


@pytest.mark.db
def test_tc17_unknown_format_version(
    pg_tracechain: TracechainDsns, pg_admin: PgConnection, writer_journal: Journal
) -> None:
    append_entries(writer_journal, 100)
    assert stored(pg_admin, "format_version", 50) == 1
    # As superuser, the UPDATE trigger disabled then set back to ENABLE ALWAYS, in one
    # transaction, so verify reaches the chain.
    with pg_admin.transaction():
        pg_admin.execute(f"ALTER TABLE {TABLE} DISABLE TRIGGER {TRIGGERS[0]}")
        pg_admin.execute(
            "UPDATE tracechain.tracechain_entries SET format_version = 2"
            " WHERE seq = %s",
            (50,),
        )
        pg_admin.execute(f"ALTER TABLE {TABLE} ENABLE ALWAYS TRIGGER {TRIGGERS[0]}")
    assert stored(pg_admin, "format_version", 50) == 2
    assert trigger_modes(pg_admin) == dict.fromkeys(TRIGGERS, "A")
    assert verify(pg_tracechain.reader.reveal()) == Anomaly(
        "UNKNOWN_FORMAT", 50, "1", "2"
    )


# Session role refused (D107).


@pytest.mark.db
def test_superuser_session_is_refused(pg_tracechain: TracechainDsns) -> None:
    error = verify_error(pg_tracechain.superuser.reveal())
    assert error.step == "role_check"
    assert error.detail == "the session role is not a read-only role (superuser)"


@pytest.mark.db
def test_writer_session_is_refused(
    pg_tracechain: TracechainDsns, writer_journal: Journal
) -> None:
    append_entries(writer_journal, 2)
    error = verify_error(pg_tracechain.writer.reveal())
    assert error.step == "role_check"
    assert error.detail == "the session role is not a read-only role (has INSERT)"


@pytest.mark.db
def test_reader_with_a_column_privilege_is_refused(
    pg_tracechain: TracechainDsns, pg_admin: PgConnection
) -> None:
    pg_admin.execute(
        sql.SQL("GRANT UPDATE (status) ON {} TO {}").format(
            sql.SQL(TABLE), sql.Identifier(pg_tracechain.reader_login)
        )
    )
    error = verify_error(pg_tracechain.reader.reveal())
    assert error.step == "role_check"
    assert error.detail == "the session role is not a read-only role (has UPDATE)"


@pytest.mark.db
def test_privilege_through_public_is_a_missing_protection(
    pg_tracechain: TracechainDsns, pg_admin: PgConnection
) -> None:
    # B7: the protections are checked before the session role (D107).
    pg_admin.execute(f"GRANT TRUNCATE ON {TABLE} TO PUBLIC")
    assert verify(pg_tracechain.reader.reveal()) == Anomaly(
        "PROTECTION_MISSING",
        None,
        "privileges of tracechain_writer: INSERT, SELECT",
        "INSERT, SELECT, TRUNCATE",
    )


@pytest.mark.db
def test_superuser_session_reports_a_missing_protection(
    pg_tracechain: TracechainDsns, pg_admin: PgConnection
) -> None:
    pg_admin.execute(f"ALTER TABLE {TABLE} DISABLE TRIGGER {TRIGGERS[1]}")
    result = verify(pg_tracechain.superuser.reveal())
    assert isinstance(result, Anomaly)
    assert result.type == "PROTECTION_MISSING"
    assert result.expected.startswith(f"trigger {TRIGGERS[1]}: ")
    assert result.found.endswith("mode D")


@pytest.mark.db
def test_login_member_of_no_role_is_refused(
    pg_tracechain: TracechainDsns, pg_admin: PgConnection
) -> None:
    password = create_login_without_role(pg_admin, NO_ROLE_LOGIN)
    dsn = make_conninfo(
        pg_tracechain.superuser.reveal(), user=NO_ROLE_LOGIN, password=password
    )
    error = verify_error(dsn)
    # No USAGE on the schema tracechain: the lookup of the trigger function by
    # to_regprocedure in the protection check is refused (exit 2).
    assert (error.step, error.detail) == ("protections", "InsufficientPrivilege")
    assert password not in str(error)


MEMBER_LOGIN = "tracechain_test_member_login"


@pytest.mark.parametrize(
    ("statements", "detail"),
    [
        pytest.param(
            ["GRANT tracechain_writer TO {login} WITH INHERIT FALSE, SET TRUE"],
            "member of a role that has INSERT",
            id="writer-set-without-inherit",
        ),
        pytest.param(
            ["GRANT pg_write_all_data TO {login} WITH INHERIT FALSE, SET FALSE"],
            "member of a role that has INSERT, UPDATE, DELETE",
            id="pg-write-all-data-without-inherit-or-set",
        ),
        pytest.param(
            [
                "CREATE ROLE tracechain_test_super SUPERUSER NOLOGIN",
                "GRANT tracechain_test_super TO {login} WITH INHERIT FALSE, SET TRUE",
            ],
            "member of a superuser role",
            id="superuser-role-set-without-inherit",
        ),
    ],
)
@pytest.mark.db
def test_reader_login_member_of_a_writing_role_is_refused(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    statements: list[str],
    detail: str,
) -> None:
    # D107: a privilege the session user can reach by SET ROLE, or that its own
    # privilege functions do not count (INHERIT FALSE), still makes it a writing role.
    password = create_login_without_role(pg_admin, MEMBER_LOGIN)
    login = sql.Identifier(MEMBER_LOGIN)
    pg_admin.execute(sql.SQL("GRANT tracechain_reader TO {}").format(login))
    for statement in statements:
        pg_admin.execute(sql.SQL(statement).format(login=login))  # type: ignore[arg-type]
    dsn = make_conninfo(
        pg_tracechain.superuser.reveal(), user=MEMBER_LOGIN, password=password
    )
    error = verify_error(dsn)
    assert (error.step, error.detail) == (
        "role_check",
        f"the session role is not a read-only role ({detail})",
    )
    assert password not in str(error)


@pytest.mark.db
def test_connection_parameters_prevail_over_the_conninfo(
    pg_tracechain: TracechainDsns,
    writer_journal: Journal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entries = append_entries(writer_journal, 2)
    real_connect = verify_module.psycopg.connect
    seen: list[dict[str, object]] = []

    def recording_connect(conninfo: str, **kwargs: object) -> object:
        options = conninfo_to_dict(conninfo)
        # Only the keys under test are kept: the password never reaches an assert.
        seen.append({key: options.get(key) for key in CONNECTION_KEYS})
        return real_connect(conninfo, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(verify_module.psycopg, "connect", recording_connect)
    dsn = make_conninfo(
        pg_tracechain.reader.reveal(),
        keepalives=0,
        keepalives_idle=1000,
        tcp_user_timeout=0,
        connect_timeout=100,
    )
    assert verify(dsn) == Valid(2, 2, entries[-1].entry_hash)
    assert seen == [
        {
            "connect_timeout": "10",
            "keepalives": "1",
            "keepalives_idle": "30",
            "keepalives_interval": "10",
            "keepalives_count": "3",
            "tcp_user_timeout": "60000",
        }
    ]
    assert {key: str(value) for key, value in CONNECTION_PARAMETERS.items()} == seen[0]


CONNECTION_KEYS = (
    "connect_timeout",
    "keepalives",
    "keepalives_idle",
    "keepalives_interval",
    "keepalives_count",
    "tcp_user_timeout",
)


def lock_waiters(conn: PgConnection) -> int:
    row = conn.execute(
        "SELECT pg_catalog.count(*) FROM pg_catalog.pg_locks AS l"
        " WHERE l.relation = 'tracechain.tracechain_entries'::pg_catalog.regclass"
        " AND NOT l.granted"
    ).fetchone()
    assert row is not None
    return int(str(row[0]))


@pytest.mark.db
def test_snapshot_starts_after_the_lock(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
) -> None:
    # Another session holds ACCESS EXCLUSIVE and inserts entry 11. verify waits for
    # the lock; the other session commits; verify must see entry 11. A snapshot taken
    # before the lock (or no lock) would give 10 entries.
    entries = append_entries(writer_journal, 10)
    holder = psycopg.connect(pg_tracechain.superuser.reveal(), autocommit=False)
    outcome: list[object] = []
    try:
        holder.execute(f"LOCK TABLE {TABLE} IN ACCESS EXCLUSIVE MODE")
        stored_row = holder.execute(ROWS_AT_QUERY, (10,)).fetchone()
        assert stored_row is not None
        row = dict(zip(COLUMNS, stored_row, strict=True))
        fields = {name: row[name] for name in HASHED_FIELDS}
        fields.update(seq=11, span_id=f"{11:016x}", prev_hash=entries[-1].entry_hash)
        new_hash = compute_entry_hash(fields)
        values = [fields[name] for name in HASHED_FIELDS]
        values[HASHED_FIELDS.index("attrs")] = Jsonb(fields["attrs"])
        holder.execute(INSERT_QUERY, (*values, new_hash))

        def run() -> None:
            try:
                outcome.append(verify(pg_tracechain.reader.reveal()))
            except VerifyError as error:
                outcome.append(error)

        thread = threading.Thread(target=run)
        thread.start()
        deadline = time.monotonic() + 5.0
        while lock_waiters(pg_admin) == 0:
            if time.monotonic() > deadline:
                pytest.fail("verify never waited for the table lock", pytrace=False)
            time.sleep(0.01)
        holder.commit()
        thread.join(timeout=30.0)
        assert not thread.is_alive()
    finally:
        holder.close()
    assert outcome == [Valid(11, 11, new_hash)]


# Execution errors.


def test_unreachable_server_is_a_connect_error() -> None:
    canary = secrets.token_urlsafe(16)
    dsn = (
        f"host=127.0.0.1 port={closed_port()} dbname=tracechain_test"
        f" user=tracechain_test_nobody password={canary}"
    )
    error = verify_error(dsn)
    assert error.step == "connect"
    assert canary not in str(error)
    assert canary not in repr(error)


def test_conninfo_must_be_a_str() -> None:
    with pytest.raises(TypeError, match="conninfo must be a str"):
        verify(b"host=127.0.0.1")  # type: ignore[arg-type]


# Tampering through the command (ST4): TC-13 to TC-16, TC-20, TC-24, TC-25.
#
# Each test builds 100 entries with Journal (the writer), tampers as superuser with
# the ``tamper`` fixture (triggers bypassed then restored to ENABLE ALWAYS), reads the
# rows as superuser before and after to prove the stored state changed, then runs the
# ``tracechain verify`` command with the reader login.

Row = dict[str, object]
TamperCase = Callable[[PgConnection, Tamper, list[Row]], dict[str, object]]

COLUMNS = (*HASHED_FIELDS, "entry_hash")
# Text fields of an entry that verify must never print. seq, format_version and
# duration_ms are integers: seq is printed by design, and a short run of digits can
# occur inside a printed hex hash. prev_hash and entry_hash are printed by design.
TEXT_COLUMNS = (
    "ts",
    "trace_id",
    "span_id",
    "parent_span_id",
    "actor",
    "action",
    "status",
    "error_code",
)
_COLUMN_LIST = sql.SQL(", ").join(sql.Identifier(name) for name in COLUMNS)
ROWS_AT_QUERY = sql.SQL(
    "SELECT {} FROM ONLY tracechain.tracechain_entries WHERE seq = %s"
).format(_COLUMN_LIST)
ALL_ROWS_QUERY = sql.SQL(
    "SELECT {} FROM ONLY tracechain.tracechain_entries ORDER BY seq"
).format(_COLUMN_LIST)
INSERT_QUERY = sql.SQL(
    "INSERT INTO tracechain.tracechain_entries ({}) VALUES ({})"
).format(_COLUMN_LIST, sql.SQL(", ").join(sql.Placeholder() for _ in COLUMNS))
TARGET_SEQ = 50
MOVED_SEQ = 1000


def all_rows(conn: PgConnection) -> list[Row]:
    return [
        dict(zip(COLUMNS, row, strict=True))
        for row in conn.execute(ALL_ROWS_QUERY).fetchall()
    ]


def rows_at(conn: PgConnection, seq: int) -> list[Row]:
    return [
        dict(zip(COLUMNS, row, strict=True))
        for row in conn.execute(ROWS_AT_QUERY, (seq,)).fetchall()
    ]


def one_row(conn: PgConnection, seq: int) -> Row:
    rows = rows_at(conn, seq)
    if len(rows) != 1:
        pytest.fail(f"expected one row at seq {seq}, found {len(rows)}", pytrace=False)
    return rows[0]


def hash_of(row: Row) -> str:
    return compute_entry_hash({name: row[name] for name in HASHED_FIELDS})


def entry_values(row: Row) -> tuple[object, ...]:
    return tuple(Jsonb(row[name]) if name == "attrs" else row[name] for name in COLUMNS)


def build_log(
    journal: Journal, conn: PgConnection, *, filled: frozenset[int] = frozenset()
) -> list[Row]:
    """Write 100 entries with ``journal``; return the stored rows, read as superuser."""
    entries = append_entries(journal, 100, filled=filled)
    rows = all_rows(conn)
    assert [row["seq"] for row in rows] == list(range(1, 101))
    assert [row["entry_hash"] for row in rows] == [e.entry_hash for e in entries]
    return rows


def field_values(rows: list[Row]) -> set[str]:
    """Every text value of ``rows`` that verify must never print (rule 2)."""
    values: set[str] = set()
    for row in rows:
        for column in TEXT_COLUMNS:
            value = row[column]
            if value is None:
                continue
            if type(value) is not str:
                pytest.fail(f"{column} is not text", pytrace=False)
            values.add(value)
        attrs = row["attrs"]
        if type(attrs) is not dict:
            pytest.fail("attrs is not an object", pytrace=False)
        values.add(json.dumps(attrs))
        values.add(json.dumps(attrs, separators=(",", ":")))
        for key, item in attrs.items():
            values.add(str(key))
            if type(item) is str:
                values.add(item)
    return values


def assert_no_field_value(output: str, rows: list[Row]) -> None:
    """No field value in the text values of ``output``, its JSON escapes decoded.

    ``output`` has been checked by ``json_line`` before. The keys and the values of
    ``result`` and ``type`` are fixed words compared in full by each test (``ok`` is
    also the status of most entries), so they are left out; every other text value
    (``expected``, ``found``, ``last_entry_hash``) is checked decoded, which also
    covers a value that the JSON escaping would have written differently.
    """
    decoded = json.loads(output)
    texts = [
        value
        for key, value in decoded.items()
        if key not in ("result", "type") and type(value) is str
    ]
    # A fixed message: the value itself is not repeated in the report.
    if any(value in text for value in field_values(rows) for text in texts):
        pytest.fail("the output holds a field value of an entry", pytrace=False)


def anomaly(
    anomaly_type: str, seq: int | None, expected: str, found: str
) -> dict[str, object]:
    """The fields of an anomaly line, in their order (review.md R5, V7)."""
    return {
        "result": "anomaly",
        "type": anomaly_type,
        "seq": seq,
        "expected": expected,
        "found": found,
    }


def assert_anomaly_line(
    json_line: JsonLine, completed: Completed, anomaly_type: str, seq: int
) -> None:
    """Exit 1, nothing on stderr, one anomaly line of ``anomaly_type`` at ``seq``."""
    fields = json_line(completed.stdout, None)
    assert list(fields) == ["result", "type", "seq", "expected", "found"]
    assert [
        (key, type(fields[key]), fields[key]) for key in ("result", "type", "seq")
    ] == [
        ("result", str, "anomaly"),
        ("type", str, anomaly_type),
        ("seq", int, seq),
    ]
    assert type(fields["expected"]) is str
    assert type(fields["found"]) is str
    assert completed.stderr == ""
    assert completed.returncode == 1


@pytest.mark.db
def test_tc13_modified_entry_is_hash_mismatch(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    tamper: Tamper,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    before = build_log(writer_journal, pg_admin)
    target = before[TARGET_SEQ - 1]
    assert target["status"] == "ok"
    changed = tamper(
        "UPDATE tracechain.tracechain_entries SET status = %s WHERE seq = %s",
        ("denied", TARGET_SEQ),
    )
    assert changed == 1
    after = one_row(pg_admin, TARGET_SEQ)
    assert after == {**target, "status": "denied"}
    completed = run_verify(pg_tracechain.reader)
    json_line(
        completed.stdout,
        anomaly("HASH_MISMATCH", 50, hash_of(after), str(target["entry_hash"])),
    )
    assert_anomaly_line(json_line, completed, "HASH_MISMATCH", 50)
    assert_no_field_value(completed.stdout, [*before, *all_rows(pg_admin)])


@pytest.mark.db
def test_tc14_modified_entry_with_recomputed_hash_is_broken_link(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    tamper: Tamper,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    before = build_log(writer_journal, pg_admin)
    target = before[TARGET_SEQ - 1]
    forged: Row = {**target, "status": "denied"}
    forged["entry_hash"] = hash_of(forged)
    assert forged["entry_hash"] != target["entry_hash"]
    changed = tamper(
        "UPDATE tracechain.tracechain_entries SET status = %s, entry_hash = %s"
        " WHERE seq = %s",
        ("denied", forged["entry_hash"], TARGET_SEQ),
    )
    assert changed == 1
    assert one_row(pg_admin, TARGET_SEQ) == forged
    completed = run_verify(pg_tracechain.reader)
    json_line(
        completed.stdout,
        anomaly(
            "BROKEN_LINK", 51, str(forged["entry_hash"]), str(target["entry_hash"])
        ),
    )
    assert_anomaly_line(json_line, completed, "BROKEN_LINK", 51)
    assert_no_field_value(completed.stdout, [*before, *all_rows(pg_admin)])


@pytest.mark.db
def test_tc15_deleted_entry_is_seq_gap(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    tamper: Tamper,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    before = build_log(writer_journal, pg_admin)
    changed = tamper(
        "DELETE FROM tracechain.tracechain_entries WHERE seq = %s", (TARGET_SEQ,)
    )
    assert changed == 1
    assert all_rows(pg_admin) == [*before[: TARGET_SEQ - 1], *before[TARGET_SEQ:]]
    completed = run_verify(pg_tracechain.reader)
    json_line(completed.stdout, anomaly("SEQ_GAP", 51, "50", "51"))
    assert_anomaly_line(json_line, completed, "SEQ_GAP", 51)
    assert_no_field_value(completed.stdout, before)


@pytest.mark.db
def test_tc16_inserted_entry_is_broken_link(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    tamper: Tamper,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    before = build_log(writer_journal, pg_admin)
    # seq 50 to 100 moved up by one through a negative intermediate seq, so the
    # primary key holds after each statement.
    assert (
        tamper(
            "UPDATE tracechain.tracechain_entries SET seq = -seq WHERE seq >= %s",
            (TARGET_SEQ,),
        )
        == 51
    )
    assert (
        tamper(
            "UPDATE tracechain.tracechain_entries SET seq = -seq + 1 WHERE seq <= %s",
            (-TARGET_SEQ,),
        )
        == 51
    )
    shifted = [
        {**row, "seq": seq}
        for seq, row in enumerate(before[TARGET_SEQ - 1 :], start=TARGET_SEQ + 1)
    ]
    assert all_rows(pg_admin) == [*before[: TARGET_SEQ - 1], *shifted]
    # A new entry at 50, linked to 49 and with its own hash recomputed.
    previous = before[TARGET_SEQ - 2]
    inserted: Row = {
        **previous,
        "seq": TARGET_SEQ,
        "span_id": "00000000000000aa",
        "attrs": {"step": 500},
        "prev_hash": previous["entry_hash"],
    }
    inserted["entry_hash"] = hash_of(inserted)
    assert tamper(INSERT_QUERY, entry_values(inserted)) == 1
    after = all_rows(pg_admin)
    assert after == [*before[: TARGET_SEQ - 1], inserted, *shifted]
    completed = run_verify(pg_tracechain.reader)
    json_line(
        completed.stdout,
        anomaly(
            "BROKEN_LINK",
            51,
            str(inserted["entry_hash"]),
            str(previous["entry_hash"]),
        ),
    )
    assert_anomaly_line(json_line, completed, "BROKEN_LINK", 51)
    assert_no_field_value(completed.stdout, [*before, *after])


@pytest.mark.db
def test_tc20_deleting_the_last_entries_is_not_detected(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    chain_check: ChainCheck,
    tamper: Tamper,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    # Documents the limit of B9: a truncated tail leaves a valid chain. Stays green.
    before = build_log(writer_journal, pg_admin)
    changed = tamper("DELETE FROM tracechain.tracechain_entries WHERE seq > %s", (90,))
    assert changed == 10
    assert all_rows(pg_admin) == before[:90]
    assert chain_check() == 90
    completed = run_verify(pg_tracechain.reader)
    json_line(
        completed.stdout,
        {
            "result": "ok",
            "entries": 90,
            "last_seq": 90,
            "last_entry_hash": before[89]["entry_hash"],
        },
    )
    assert completed.stderr == ""
    assert completed.returncode == 0
    assert_no_field_value(completed.stdout, before)


@pytest.mark.parametrize("seq", [1, 100], ids=["first", "last"])
@pytest.mark.db
def test_tc24_first_and_last_entry_modified(
    seq: int,
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    tamper: Tamper,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    before = build_log(writer_journal, pg_admin)
    target = before[seq - 1]
    assert target["status"] == "ok"
    changed = tamper(
        "UPDATE tracechain.tracechain_entries SET status = %s WHERE seq = %s",
        ("denied", seq),
    )
    assert changed == 1
    after = one_row(pg_admin, seq)
    assert after == {**target, "status": "denied"}
    completed = run_verify(pg_tracechain.reader)
    json_line(
        completed.stdout,
        anomaly("HASH_MISMATCH", seq, hash_of(after), str(target["entry_hash"])),
    )
    assert_anomaly_line(json_line, completed, "HASH_MISMATCH", seq)
    assert_no_field_value(completed.stdout, [*before, *all_rows(pg_admin)])


class ColumnCase(NamedTuple):
    """One column of entry 50 changed to ``value``, and the anomaly expected."""

    name: str
    column: str
    value: object
    # True: entry 50 is written with its nullable fields set (value to null cases).
    filled: bool
    seq: int
    anomaly_type: str


TC24_COLUMN_CASES = (
    ColumnCase("format_version", "format_version", 2, False, 50, "UNKNOWN_FORMAT"),
    ColumnCase("seq", "seq", MOVED_SEQ, False, 51, "SEQ_GAP"),
    ColumnCase("ts", "ts", "2026-06-01T08:30:00.000Z", False, 50, "HASH_MISMATCH"),
    ColumnCase(
        "trace_id",
        "trace_id",
        "0af7651916cd43dd8448eb211c80319c",
        False,
        50,
        "HASH_MISMATCH",
    ),
    ColumnCase("span_id", "span_id", "00000000000000bb", False, 50, "HASH_MISMATCH"),
    ColumnCase(
        "parent_span_id-null-to-value",
        "parent_span_id",
        "0000000000000031",
        False,
        50,
        "HASH_MISMATCH",
    ),
    ColumnCase(
        "parent_span_id-value-to-null",
        "parent_span_id",
        None,
        True,
        50,
        "HASH_MISMATCH",
    ),
    ColumnCase("actor", "actor", "agent:intruder", False, 50, "HASH_MISMATCH"),
    ColumnCase("action", "action", "tool.executed", False, 50, "HASH_MISMATCH"),
    ColumnCase("status", "status", "denied", False, 50, "HASH_MISMATCH"),
    ColumnCase(
        "error_code-null-to-value",
        "error_code",
        "POLICY_BLOCK",
        False,
        50,
        "HASH_MISMATCH",
    ),
    ColumnCase(
        "error_code-value-to-null", "error_code", None, True, 50, "HASH_MISMATCH"
    ),
    ColumnCase(
        "duration_ms-null-to-value", "duration_ms", 999, False, 50, "HASH_MISMATCH"
    ),
    ColumnCase(
        "duration_ms-value-to-null", "duration_ms", None, True, 50, "HASH_MISMATCH"
    ),
    ColumnCase("attrs", "attrs", {"step": 999}, False, 50, "HASH_MISMATCH"),
    ColumnCase(
        "prev_hash", "prev_hash", "sha256:" + "a" * 64, False, 50, "BROKEN_LINK"
    ),
    ColumnCase(
        "entry_hash", "entry_hash", "sha256:" + "b" * 64, False, 50, "HASH_MISMATCH"
    ),
)


@pytest.mark.parametrize(
    "case", [pytest.param(case, id=case.name) for case in TC24_COLUMN_CASES]
)
@pytest.mark.db
def test_tc24_each_column_modified(
    case: ColumnCase,
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    tamper: Tamper,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    filled = frozenset({TARGET_SEQ}) if case.filled else frozenset()
    before = build_log(writer_journal, pg_admin, filled=filled)
    target = before[TARGET_SEQ - 1]
    if case.filled:
        assert target[case.column] is not None
    assert target[case.column] != case.value
    value = Jsonb(case.value) if case.column == "attrs" else case.value
    changed = tamper(
        sql.SQL(
            "UPDATE tracechain.tracechain_entries SET {} = %s WHERE seq = %s"
        ).format(sql.Identifier(case.column)),
        (value, TARGET_SEQ),
    )
    assert changed == 1
    if case.column == "seq":
        assert rows_at(pg_admin, TARGET_SEQ) == []
        after = one_row(pg_admin, MOVED_SEQ)
    else:
        after = one_row(pg_admin, TARGET_SEQ)
    assert after == {**target, case.column: case.value}
    completed = run_verify(pg_tracechain.reader)
    assert_anomaly_line(json_line, completed, case.anomaly_type, case.seq)
    assert_no_field_value(completed.stdout, [*before, *all_rows(pg_admin)])


@pytest.mark.db
def test_tc24_cases_cover_every_column(
    pg_tracechain: TracechainDsns, pg_admin: PgConnection
) -> None:
    # A column added to the table fails this test until it has a case.
    rows = pg_admin.execute(
        "SELECT a.attname, a.attnotnull FROM pg_catalog.pg_attribute AS a"
        " WHERE a.attrelid = 'tracechain.tracechain_entries'::pg_catalog.regclass"
        " AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum"
    ).fetchall()
    columns = [str(name) for name, _ in rows]
    assert len(columns) == 14
    assert {case.column for case in TC24_COLUMN_CASES} == set(columns)
    nullable = [str(name) for name, not_null in rows if not not_null]
    assert nullable
    for column in nullable:
        cases = [case for case in TC24_COLUMN_CASES if case.column == column]
        assert any(case.filled and case.value is None for case in cases), column
        assert any(not case.filled and case.value is not None for case in cases), column


def swap_40_and_60(
    conn: PgConnection, tamper: Tamper, before: list[Row]
) -> dict[str, object]:
    # Contents swapped, seq kept: the two rows exchange their seq through a negative
    # intermediate value (entry_hash and seq are unique).
    assert (
        tamper(
            "UPDATE tracechain.tracechain_entries SET seq = -seq WHERE seq IN (%s, %s)",
            (40, 60),
        )
        == 2
    )
    assert (
        tamper(
            "UPDATE tracechain.tracechain_entries SET seq = %s + seq"
            " WHERE seq IN (%s, %s)",
            (100, -40, -60),
        )
        == 2
    )
    expected = list(before)
    expected[39] = {**before[59], "seq": 40}
    expected[59] = {**before[39], "seq": 60}
    assert all_rows(conn) == expected
    return anomaly(
        "BROKEN_LINK", 40, str(before[38]["entry_hash"]), str(before[58]["entry_hash"])
    )


def delete_first(
    conn: PgConnection, tamper: Tamper, before: list[Row]
) -> dict[str, object]:
    assert tamper("DELETE FROM tracechain.tracechain_entries WHERE seq = %s", (1,)) == 1
    assert all_rows(conn) == before[1:]
    return anomaly("SEQ_GAP", 2, "1", "2")


def duplicate_last_at_next_seq(
    conn: PgConnection, tamper: Tamper, before: list[Row]
) -> dict[str, object]:
    # The other fields copied, entry_hash recomputed for seq 101 (unique key holds).
    copy: Row = {**before[99], "seq": 101}
    copy["entry_hash"] = hash_of(copy)
    assert tamper(INSERT_QUERY, entry_values(copy)) == 1
    assert all_rows(conn) == [*before, copy]
    return anomaly(
        "BROKEN_LINK",
        101,
        str(before[99]["entry_hash"]),
        str(before[98]["entry_hash"]),
    )


def exact_copy_of_last_without_keys(
    conn: PgConnection, tamper: Tamper, before: list[Row]
) -> dict[str, object]:
    # The primary key and the unique constraint dropped as superuser. They are not
    # protections checked by verify (structure, deferred): verify still reads the chain.
    for constraint in (
        "tracechain_entries_pkey",
        "tracechain_entries_entry_hash_key",
    ):
        conn.execute(
            sql.SQL(
                "ALTER TABLE tracechain.tracechain_entries DROP CONSTRAINT {}"
            ).format(sql.Identifier(constraint))
        )
    keys = conn.execute(
        "SELECT count(*) FROM pg_catalog.pg_constraint AS c"
        " WHERE c.conrelid = 'tracechain.tracechain_entries'::pg_catalog.regclass"
        " AND c.contype IN ('p', 'u')"
    ).fetchone()
    assert keys == (0,)
    assert (
        tamper(
            sql.SQL(
                "INSERT INTO tracechain.tracechain_entries ({0})"
                " SELECT {0} FROM ONLY tracechain.tracechain_entries WHERE seq = %s"
            ).format(_COLUMN_LIST),
            (100,),
        )
        == 1
    )
    assert rows_at(conn, 100) == [before[99], before[99]]
    assert all_rows(conn) == [*before, before[99]]
    return anomaly("SEQ_GAP", 100, "101", "100")


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(swap_40_and_60, id="swap-40-60"),
        pytest.param(delete_first, id="delete-first"),
        pytest.param(duplicate_last_at_next_seq, id="duplicate-last-next-seq"),
        pytest.param(exact_copy_of_last_without_keys, id="exact-copy-last-no-keys"),
    ],
)
@pytest.mark.db
def test_tc25_swap_delete_first_duplicate_last(
    case: TamperCase,
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    tamper: Tamper,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    before = build_log(writer_journal, pg_admin)
    expected = case(pg_admin, tamper, before)
    completed = run_verify(pg_tracechain.reader)
    json_line(completed.stdout, expected)
    assert completed.stderr == ""
    assert completed.returncode == 1
    assert_no_field_value(completed.stdout, [*before, *all_rows(pg_admin)])
