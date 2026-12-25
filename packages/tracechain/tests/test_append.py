"""s03 ST2: ``Journal.append`` (contract B5; decisions D101, D104, D105).

Every test runs against the real PostgreSQL. A refused append is always checked twice:
by the exception it raises and by the row count, which must not change. The chain is
checked by the ``chain_check`` fixture, which recomputes every hash and link.
"""

import pickle
import secrets
import socket
import subprocess
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any, NoReturn, Protocol

import jalonia.tracechain as tracechain
import jalonia.tracechain._journal as journal_module
import psycopg
import pytest
from jalonia.tracechain import (
    GENESIS_PREV_HASH,
    AppendOutcomeUnknownError,
    Entry,
    EntryValidationError,
    Journal,
    JournalError,
    build_entry,
)
from jalonia.tracechain._canonical import MAX_SAFE_INTEGER
from jalonia.tracechain._journal import LOCK_KEY
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

PgConnection = psycopg.Connection[tuple[object, ...]]
ChainCheck = Callable[[], int]
Completed = subprocess.CompletedProcess[str]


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
    def writer_login(self) -> str: ...


RunVerify = Callable[[Dsn | str | None], Completed]
JsonLine = Callable[[str, dict[str, object] | None], dict[str, object]]


pytestmark = pytest.mark.db

COLUMNS = (
    "format_version",
    "seq",
    "ts",
    "trace_id",
    "span_id",
    "parent_span_id",
    "actor",
    "action",
    "status",
    "error_code",
    "duration_ms",
    "attrs",
    "prev_hash",
    "entry_hash",
)
SELECT_ROWS = (
    "SELECT format_version, seq, ts, trace_id, span_id, parent_span_id, actor, action,"
    " status, error_code, duration_ms, attrs, prev_hash, entry_hash"
    " FROM tracechain.tracechain_entries ORDER BY seq"
)
INSERT_ENTRY = (
    "INSERT INTO tracechain.tracechain_entries"
    " (format_version, seq, ts, trace_id, span_id, parent_span_id, actor, action,"
    " status, error_code, duration_ms, attrs, prev_hash, entry_hash)"
    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)
VALID: dict[str, Any] = {
    "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
    "span_id": "00f067aa0ba902b7",
    "parent_span_id": None,
    "actor": "agent:support",
    "action": "llm.call",
    "status": "ok",
}
OTHER_HASH = "sha256:" + "ab" * 32
CONNECT_TIMEOUT_SECONDS = 5
DECOY_SCHEMA = "tracechain_test_decoy"


# Helpers.


def append(journal: Journal, **overrides: Any) -> Entry:
    return journal.append(**{**VALID, **overrides})


def count(conn: PgConnection) -> int:
    row = conn.execute("SELECT count(*) FROM tracechain.tracechain_entries").fetchone()
    assert row is not None
    return int(str(row[0]))


def open_conn(dsn: Dsn, *, autocommit: bool) -> PgConnection:
    """Connect with ``dsn``; a failure names the error type only (never the DSN)."""
    try:
        return psycopg.connect(
            dsn.reveal(), connect_timeout=CONNECT_TIMEOUT_SECONDS, autocommit=autocommit
        )
    except Exception as error:
        message = f"cannot connect to the test database ({type(error).__name__})"
    pytest.fail(message, pytrace=False)


def insert_entry(
    conn: PgConnection,
    seq: int,
    prev_hash: str,
    table: str = "tracechain.tracechain_entries",
) -> Entry:
    entry = build_entry(
        format_version=1,
        seq=seq,
        ts="2026-12-24T10:48:55.123Z",
        trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
        span_id="00f067aa0ba902b7",
        parent_span_id=None,
        actor="agent:support",
        action="llm.call",
        status="ok",
        error_code=None,
        duration_ms=7,
        attrs={},
        prev_hash=prev_hash,
    )
    values: list[object] = [getattr(entry, column) for column in COLUMNS]
    values[COLUMNS.index("attrs")] = Jsonb(dict(entry.attrs))
    conn.execute(
        INSERT_ENTRY.replace("tracechain.tracechain_entries", table).encode(), values
    )
    return entry


def set_role_default(conn: PgConnection, role: str, name: str, *values: str) -> None:
    """``ALTER ROLE role SET name = values``; several values make a list."""
    conn.execute(
        sql.SQL("ALTER ROLE {} SET {} = {}").format(
            sql.Identifier(role),
            sql.Identifier(name),
            sql.SQL(", ").join(sql.Literal(value) for value in values),
        )
    )


def tamper(conn: PgConnection, assignment: str) -> None:
    """Change row seq 1 as superuser, the UPDATE trigger disabled then re-enabled."""
    conn.execute(
        "ALTER TABLE tracechain.tracechain_entries"
        " DISABLE TRIGGER tracechain_entries_no_update"
    )
    try:
        conn.execute(
            sql.SQL("UPDATE tracechain.tracechain_entries SET {} WHERE seq = 1").format(
                sql.SQL(assignment)  # type: ignore[arg-type]
            )
        )
    finally:
        conn.execute(
            "ALTER TABLE tracechain.tracechain_entries"
            " ENABLE ALWAYS TRIGGER tracechain_entries_no_update"
        )


def closed_port() -> int:
    """A local TCP port with nothing listening (bound then released)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def waiting_advisory_locks(conn: PgConnection) -> int:
    """Number of backends waiting for the advisory lock of ``append``."""
    row = conn.execute(
        "SELECT count(*) FROM pg_catalog.pg_locks"
        " WHERE locktype = 'advisory' AND NOT granted"
        " AND classid = %s AND objid = %s AND objsubid = 1",
        ((LOCK_KEY >> 32) & 0xFFFFFFFF, LOCK_KEY & 0xFFFFFFFF),
    ).fetchone()
    assert row is not None
    return int(str(row[0]))


class AppendThread(threading.Thread):
    """Runs one append in a thread and keeps its result or its exception."""

    def __init__(self, journal: Journal) -> None:
        super().__init__(daemon=True)
        self.journal = journal
        self.result: Entry | None = None
        self.error: BaseException | None = None
        self.elapsed = 0.0

    def run(self) -> None:
        start = time.monotonic()
        try:
            self.result = append(self.journal)
        except BaseException as error:  # kept for the test to assert on
            self.error = error
        self.elapsed = time.monotonic() - start


def wait_for(condition: Callable[[], bool], timeout: float, what: str) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.02)
    pytest.fail(f"timed out waiting for {what}", pytrace=False)


def fail(message: str) -> NoReturn:
    pytest.fail(message, pytrace=False)


def assert_no_chained_error(error: BaseException) -> None:
    assert error.__cause__ is None
    assert error.__context__ is None
    assert error.__suppress_context__ is False


# TC-07: first entry, round trip of the 14 columns.


def test_tc07_first_entry_matches_the_row_read_back(
    pg_admin: PgConnection, writer_journal: Journal, chain_check: ChainCheck
) -> None:
    entry = append(
        writer_journal,
        parent_span_id="b7ad6b7169203331",
        status="error",
        error_code="UPSTREAM_TIMEOUT",
        duration_ms=1234,
        attrs={"count": 1, "step": True, "tool": "a-b"},
    )

    assert entry.format_version == 1
    assert entry.seq == 1
    assert entry.prev_hash == GENESIS_PREV_HASH
    (row,) = pg_admin.execute(SELECT_ROWS).fetchall()
    stored = dict(zip(COLUMNS, row, strict=True))
    expected = {column: getattr(entry, column) for column in COLUMNS}
    expected["attrs"] = dict(entry.attrs)
    assert stored == expected
    attrs = stored["attrs"]
    assert type(attrs) is dict
    assert [(key, type(value)) for key, value in sorted(attrs.items())] == [
        ("count", int),
        ("step", bool),
        ("tool", str),
    ]
    assert chain_check() == 1


def test_second_entry_links_to_the_first(
    writer_journal: Journal, chain_check: ChainCheck
) -> None:
    first = append(writer_journal)
    second = append(writer_journal, action="response.sent")

    assert (second.seq, second.prev_hash) == (2, first.entry_hash)
    assert chain_check() == 2


def test_attrs_none_is_stored_as_an_empty_object(
    pg_admin: PgConnection, writer_journal: Journal, chain_check: ChainCheck
) -> None:
    entry = writer_journal.append(**VALID)

    assert dict(entry.attrs) == {}
    row = pg_admin.execute(
        "SELECT attrs, jsonb_typeof(attrs) FROM tracechain.tracechain_entries"
    ).fetchone()
    assert row == ({}, "object")
    assert chain_check() == 1


# TC-11: refused appends and unavailable databases write nothing.

# One case per family: TC-03 (canonical types), TC-04 (fields), TC-05 (attrs keys and
# text values), TC-06 (error_code against status).
REFUSED_INPUTS = {
    "tc03-decimal": ({"attrs": {"count": 1.5}}, "attrs.count", "type"),
    "tc03-list": ({"attrs": {"tool": ["a"]}}, "attrs.tool", "type"),
    "tc03-out-of-range": (
        {"attrs": {"count": MAX_SAFE_INTEGER + 1}},
        "attrs.count",
        "range",
    ),
    "tc03-non-ascii-key": ({"attrs": {"t\u00f6ol": 1}}, "attrs", "key_not_allowed"),
    "tc04-action": ({"action": "llm.called"}, "action", "not_allowed"),
    "tc04-status": ({"status": "maybe"}, "status", "not_allowed"),
    "tc04-actor": ({"actor": "agent"}, "actor", "format"),
    "tc04-trace-id": (
        {"trace_id": "4BF92F3577B34DA6A3CE929D0E0E4736"},
        "trace_id",
        "format",
    ),
    "tc04-span-id": ({"span_id": "00f067aa0ba902"}, "span_id", "format"),
    "tc05-key": ({"attrs": {"user": "x"}}, "attrs", "key_not_allowed"),
    "tc05-space": ({"attrs": {"tool": "a b"}}, "attrs.tool", "format"),
    "tc05-uppercase": ({"attrs": {"tool": "Search"}}, "attrs.tool", "format"),
    "tc05-accent": ({"attrs": {"tool": "r\u00e9sum\u00e9"}}, "attrs.tool", "format"),
    "tc05-too-long": ({"attrs": {"tool": "a" * 65}}, "attrs.tool", "format"),
    "tc06-missing": ({"status": "error"}, "error_code", "required"),
    "tc06-forbidden": ({"error_code": "SOME_ERROR"}, "error_code", "forbidden"),
    "attrs-not-a-dict": ({"attrs": [("tool", "a")]}, "attrs", "type"),
}


@pytest.mark.parametrize("case", REFUSED_INPUTS)
def test_tc11_refused_append_opens_no_connection_and_writes_nothing(
    pg_admin: PgConnection,
    writer_journal: Journal,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    append(writer_journal)
    overrides, field, rule = REFUSED_INPUTS[case]
    connects: list[object] = []

    def spy(*args: object, **kwargs: object) -> NoReturn:
        connects.append(args)
        fail("append opened a connection for an invalid input")

    monkeypatch.setattr(journal_module.psycopg, "connect", spy)

    with pytest.raises(EntryValidationError) as info:
        append(writer_journal, **overrides)

    monkeypatch.undo()
    assert (info.value.field, info.value.rule) == (field, rule)
    assert connects == []
    assert count(pg_admin) == 1


def test_tc11_validation_comes_before_the_connection(
    pg_tracechain: TracechainDsns,
) -> None:
    # A closed port would raise JournalError if append connected before validating.
    conninfo = make_conninfo(
        pg_tracechain.writer.reveal(), host="127.0.0.1", port=closed_port()
    )
    with pytest.raises(EntryValidationError):
        append(Journal(conninfo, connect_timeout_s=2), status="maybe")


def sentinel_journals(base: Dsn, sentinel: str) -> dict[str, Journal]:
    """Journals whose conninfo holds ``sentinel`` as password; each append fails."""
    raw = base.reveal()
    return {
        "closed-port": Journal(
            make_conninfo(raw, host="127.0.0.1", port=closed_port(), password=sentinel),
            connect_timeout_s=2,
        ),
        "wrong-password": Journal(make_conninfo(raw, password=sentinel)),
        # libpq refuses to parse it; the parser error may quote the string.
        "malformed": Journal(f"host='unterminated password={sentinel}"),
    }


@pytest.mark.parametrize("case", ["closed-port", "wrong-password", "malformed"])
def test_tc11_unavailable_database_raises_without_leaking_the_conninfo(
    pg_admin: PgConnection, pg_tracechain: TracechainDsns, case: str
) -> None:
    sentinel = "sentinel-pw-" + secrets.token_hex(8)
    journal = sentinel_journals(pg_tracechain.writer, sentinel)[case]

    with pytest.raises(JournalError) as info:
        append(journal)

    error = info.value
    assert type(error) is JournalError
    assert error.step == "connect"
    assert_no_chained_error(error)
    texts = [
        str(error),
        repr(error),
        repr(error.args),
        "".join(traceback.format_exception(error)),
        repr(journal),
        repr(error.__reduce__()),
    ]
    for text in texts:
        assert sentinel not in text
    assert count(pg_admin) == 0


def test_tc11_reader_conninfo_is_refused_and_writes_nothing(
    pg_admin: PgConnection, pg_tracechain: TracechainDsns
) -> None:
    with pytest.raises(JournalError) as info:
        append(Journal(pg_tracechain.reader.reveal()))

    assert type(info.value) is JournalError
    assert (info.value.step, info.value.detail) == ("insert", "InsufficientPrivilege")
    assert_no_chained_error(info.value)
    assert count(pg_admin) == 0


def test_journal_hides_its_conninfo(pg_tracechain: TracechainDsns) -> None:
    sentinel = "sentinel-pw-" + secrets.token_hex(8)
    journal = Journal(make_conninfo(pg_tracechain.writer.reveal(), password=sentinel))

    assert sentinel not in repr(journal)
    assert sentinel not in str(journal)
    assert not hasattr(journal, "__dict__")
    with pytest.raises(TypeError):
        pickle.dumps(journal)
    with pytest.raises(AttributeError):
        journal._lock_timeout_ms = 1  # type: ignore[misc]


# TC-30: the clock goes backwards; order comes from seq, never from ts.


def test_tc30_clock_going_backwards(
    pg_tracechain: TracechainDsns,
    writer_journal: Journal,
    chain_check: ChainCheck,
    run_verify: RunVerify,
    json_line: JsonLine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    moments: Iterator[datetime] = iter(
        [
            datetime(2026, 12, 24, 12, 0, 0, 500_000, tzinfo=UTC),
            datetime(2026, 12, 24, 11, 59, 0, 0, tzinfo=UTC),
        ]
    )
    monkeypatch.setattr(journal_module, "_now", lambda: next(moments))

    first = append(writer_journal)
    second = append(writer_journal)

    assert (first.seq, first.ts) == (1, "2026-12-24T12:00:00.500Z")
    assert (second.seq, second.ts) == (2, "2026-12-24T11:59:00.000Z")
    assert second.prev_hash == first.entry_hash
    assert chain_check() == 2
    # s04: the command, run as the reader, also finds the chain valid (R7: check_chain
    # stays as the independent oracle).
    completed = run_verify(pg_tracechain.reader)
    json_line(
        completed.stdout,
        {
            "result": "ok",
            "entries": 2,
            "last_seq": 2,
            "last_entry_hash": second.entry_hash,
        },
    )
    assert completed.stderr == ""
    assert completed.returncode == 0


# Tampering and extreme states of the database (D82).

MALFORMED_LAST_ROWS = {
    "not-a-hash": ("entry_hash = 'not-a-hash'", "field prev_hash, rule format"),
    "uppercase-hex": (
        "entry_hash = 'sha256:' || repeat('AB', 32)",
        "field prev_hash, rule format",
    ),
    "trailing-newline": (
        "entry_hash = entry_hash || E'\\n'",
        "field prev_hash, rule format",
    ),
    "genesis-as-hash": (
        "entry_hash = 'sha256:' || repeat('0', 64)",
        "field prev_hash, rule genesis",
    ),
    "seq-zero": ("seq = 0", "field prev_hash, rule genesis"),
    "seq-negative": ("seq = -5", "field seq, rule range"),
}


@pytest.mark.parametrize("case", MALFORMED_LAST_ROWS)
def test_malformed_last_entry_raises_and_writes_nothing(
    pg_admin: PgConnection, writer_journal: Journal, case: str
) -> None:
    append(writer_journal)
    assignment, reason = MALFORMED_LAST_ROWS[case]
    tamper(pg_admin, assignment)
    before = pg_admin.execute(SELECT_ROWS).fetchall()

    with pytest.raises(JournalError) as info:
        append(writer_journal)

    assert type(info.value) is JournalError
    assert info.value.step == "build"
    assert reason in info.value.detail
    assert_no_chained_error(info.value)
    assert pg_admin.execute(SELECT_ROWS).fetchall() == before


def test_last_seq_at_the_maximum_raises_and_writes_nothing(
    pg_admin: PgConnection, writer_journal: Journal
) -> None:
    insert_entry(pg_admin, MAX_SAFE_INTEGER, OTHER_HASH)

    with pytest.raises(JournalError) as info:
        append(writer_journal)

    assert info.value.step == "build"
    assert "field seq, rule range" in info.value.detail
    assert count(pg_admin) == 1


def test_last_seq_below_the_maximum_is_accepted(
    pg_admin: PgConnection, writer_journal: Journal
) -> None:
    insert_entry(pg_admin, MAX_SAFE_INTEGER - 1, OTHER_HASH)

    entry = append(writer_journal)

    assert entry.seq == MAX_SAFE_INTEGER
    assert count(pg_admin) == 2


@pytest.fixture
def decoy_schema(pg_admin: PgConnection) -> Iterator[str]:
    """A schema holding a decoy table and a decoy lock function, usable by the writer.

    The decoy ``pg_advisory_xact_lock`` records each call and takes no lock; the decoy
    ``tracechain_entries`` holds one row with seq 41. Dropped after the test.
    """
    schema = sql.Identifier(DECOY_SCHEMA)
    statements = [
        sql.SQL("CREATE SCHEMA {}").format(schema),
        sql.SQL(
            "CREATE TABLE {}.tracechain_entries"
            " (LIKE tracechain.tracechain_entries INCLUDING ALL)"
        ).format(schema),
        sql.SQL("CREATE TABLE {}.calls (called_at timestamptz NOT NULL)").format(
            schema
        ),
        sql.SQL(
            "CREATE FUNCTION {}.pg_advisory_xact_lock(key bigint) RETURNS void"
            " LANGUAGE sql AS $$ INSERT INTO {}.calls VALUES (pg_catalog.now()) $$"
        ).format(schema, schema),
        sql.SQL("GRANT USAGE ON SCHEMA {} TO tracechain_writer").format(schema),
        sql.SQL("GRANT ALL ON ALL TABLES IN SCHEMA {} TO tracechain_writer").format(
            schema
        ),
    ]
    try:
        for statement in statements:
            pg_admin.execute(statement)
        insert_decoy_entry(pg_admin, 41)
        yield DECOY_SCHEMA
    finally:
        pg_admin.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(schema))


def insert_decoy_entry(conn: PgConnection, seq: int) -> None:
    conn.execute(
        sql.SQL(
            "INSERT INTO {}.tracechain_entries"
            " SELECT 1, %s, 't', 't', 's', NULL, 'a', 'a', 'ok', NULL, NULL, '{{}}',"
            " %s, %s"
        ).format(sql.Identifier(DECOY_SCHEMA)),
        (seq, OTHER_HASH, "sha256:" + "cd" * 32),
    )


def test_decoy_table_and_function_earlier_in_search_path_are_not_used(
    pg_admin: PgConnection,
    pg_tracechain: TracechainDsns,
    decoy_schema: str,
    chain_check: ChainCheck,
) -> None:
    # pg_catalog named after the decoy schema, so unqualified names reach the decoys.
    set_role_default(
        pg_admin,
        pg_tracechain.writer_login,
        "search_path",
        decoy_schema,
        "pg_catalog",
        "public",
    )
    journal = Journal(pg_tracechain.writer.reveal())
    with open_conn(pg_tracechain.writer, autocommit=True) as probe:
        # The decoys are reachable from a writer session: the test is not vacuous.
        assert probe.execute("SELECT max(seq) FROM tracechain_entries").fetchone() == (
            41,
        )
        probe.execute("SELECT pg_advisory_xact_lock(1)")
        assert probe.execute("SELECT count(*) FROM calls").fetchone() == (1,)
        probe.execute("DELETE FROM calls")

    entry = append(journal)

    assert entry.seq == 1
    assert chain_check() == 1
    calls = pg_admin.execute(
        sql.SQL("SELECT count(*) FROM {}.calls").format(sql.Identifier(decoy_schema))
    ).fetchone()
    decoy_rows = pg_admin.execute(
        sql.SQL("SELECT seq FROM {}.tracechain_entries").format(
            sql.Identifier(decoy_schema)
        )
    ).fetchall()
    assert calls == (0,)
    assert decoy_rows == [(41,)]


@pytest.mark.parametrize("isolation", ["repeatable read", "serializable"])
def test_stronger_default_isolation_still_chains(
    pg_admin: PgConnection,
    pg_tracechain: TracechainDsns,
    chain_check: ChainCheck,
    isolation: str,
) -> None:
    set_role_default(
        pg_admin, pg_tracechain.writer_login, "default_transaction_isolation", isolation
    )
    journal = Journal(pg_tracechain.writer.reveal())

    first = append(journal)
    second = append(journal)

    assert (first.seq, second.seq, second.prev_hash) == (1, 2, first.entry_hash)
    assert chain_check() == 2


@pytest.mark.parametrize("isolation", [None, "repeatable read", "serializable"])
def test_append_waits_for_the_lock_and_reads_the_holder_commit(
    pg_admin: PgConnection,
    pg_tracechain: TracechainDsns,
    chain_check: ChainCheck,
    isolation: str | None,
) -> None:
    """The read of the last entry sees what the previous lock holder committed.

    Another session takes the advisory lock and inserts seq 1 without committing; the
    append must wait on the lock, then read seq 1. A lock missing, a read in the same
    statement as the lock, or a snapshot taken before the lock (REPEATABLE READ) would
    read an empty log and collide on seq 1.
    """
    if isolation is not None:
        set_role_default(
            pg_admin,
            pg_tracechain.writer_login,
            "default_transaction_isolation",
            isolation,
        )
    holder = open_conn(pg_tracechain.superuser, autocommit=False)
    worker: AppendThread | None = None
    try:
        holder.execute("SELECT pg_catalog.pg_advisory_xact_lock(%s)", (LOCK_KEY,))
        first = insert_entry(holder, 1, GENESIS_PREV_HASH)
        worker = AppendThread(Journal(pg_tracechain.writer.reveal()))
        worker.start()
        wait_for(
            lambda: waiting_advisory_locks(pg_admin) == 1,
            5.0,
            "the append to wait on the advisory lock",
        )
        holder.commit()
        worker.join(10.0)
    finally:
        holder.close()
        if worker is not None:
            worker.join(10.0)

    assert not worker.is_alive()
    assert worker.error is None, repr(worker.error)
    assert worker.result is not None
    assert (worker.result.seq, worker.result.prev_hash) == (2, first.entry_hash)
    assert chain_check() == 2


def test_lock_timeout_raises_and_writes_nothing(
    pg_admin: PgConnection, pg_tracechain: TracechainDsns
) -> None:
    holder = open_conn(pg_tracechain.superuser, autocommit=False)
    worker = AppendThread(Journal(pg_tracechain.writer.reveal(), lock_timeout_ms=300))
    try:
        holder.execute("SELECT pg_catalog.pg_advisory_xact_lock(%s)", (LOCK_KEY,))
        worker.start()
        worker.join(5.0)
        still_waiting = worker.is_alive()
    finally:
        holder.rollback()
        holder.close()
        worker.join(10.0)

    assert not still_waiting, "append waited past its lock_timeout"
    error = worker.error
    assert isinstance(error, JournalError)
    assert type(error) is JournalError
    assert (error.step, error.detail) == ("lock", "LockNotAvailable")
    assert_no_chained_error(error)
    assert 0.25 <= worker.elapsed < 5.0
    assert count(pg_admin) == 0


PROBE_STATEMENTS = [
    "CREATE TABLE tracechain.test_probe (search_path text, lock_timeout text,"
    " synchronous_commit text, isolation text)",
    "GRANT INSERT ON tracechain.test_probe TO tracechain_writer",
    # No SET clause: the function must see the settings of the append transaction.
    "CREATE FUNCTION tracechain.test_probe_record() RETURNS trigger LANGUAGE plpgsql"
    " AS $$ BEGIN INSERT INTO tracechain.test_probe VALUES ("
    " pg_catalog.current_setting('search_path'),"
    " (SELECT s.setting FROM pg_catalog.pg_settings AS s"
    "  WHERE s.name OPERATOR(pg_catalog.=) 'lock_timeout'),"
    " pg_catalog.current_setting('synchronous_commit'),"
    " pg_catalog.current_setting('transaction_isolation'));"
    " RETURN NEW; END $$",
    "CREATE TRIGGER test_probe BEFORE INSERT ON tracechain.tracechain_entries"
    " FOR EACH ROW EXECUTE FUNCTION tracechain.test_probe_record()",
]


def test_append_overrides_hostile_role_settings(
    pg_admin: PgConnection, pg_tracechain: TracechainDsns, chain_check: ChainCheck
) -> None:
    for statement in PROBE_STATEMENTS:
        pg_admin.execute(statement.encode())
    role = pg_tracechain.writer_login
    set_role_default(pg_admin, role, "synchronous_commit", "off")
    set_role_default(pg_admin, role, "lock_timeout", "0")
    set_role_default(pg_admin, role, "default_transaction_isolation", "repeatable read")
    set_role_default(pg_admin, role, "search_path", "public")
    journal = Journal(pg_tracechain.writer.reveal(), lock_timeout_ms=2500)
    with open_conn(pg_tracechain.writer, autocommit=True) as probe:
        # The role defaults are in force in a plain writer session.
        assert probe.execute("SHOW synchronous_commit").fetchone() == ("off",)

    append(journal)

    probes = pg_admin.execute("SELECT * FROM tracechain.test_probe").fetchall()
    assert probes == [("pg_catalog, pg_temp", "2500", "on", "read committed")]
    assert chain_check() == 1


def test_commit_failure_raises_append_outcome_unknown(
    pg_admin: PgConnection, writer_journal: Journal
) -> None:
    # A deferred constraint trigger fails at COMMIT, after the INSERT succeeded.
    for statement in [
        "CREATE FUNCTION tracechain.test_fail_at_commit() RETURNS trigger"
        " LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'test failure at commit'"
        " USING ERRCODE = 'TC999'; END $$",
        "CREATE CONSTRAINT TRIGGER test_fail_at_commit"
        " AFTER INSERT ON tracechain.tracechain_entries"
        " DEFERRABLE INITIALLY DEFERRED FOR EACH ROW"
        " EXECUTE FUNCTION tracechain.test_fail_at_commit()",
    ]:
        pg_admin.execute(statement.encode())

    with pytest.raises(AppendOutcomeUnknownError) as info:
        append(writer_journal)

    assert isinstance(info.value, JournalError)
    assert info.value.step == "commit"
    assert_no_chained_error(info.value)
    assert count(pg_admin) == 0


# Security review I1: an INSERT that writes no row is a failure, never a success.

DROPPED_INSERTS = {
    "rule-do-instead-nothing": [
        "CREATE RULE test_insert_nothing AS ON INSERT TO tracechain.tracechain_entries"
        " DO INSTEAD NOTHING"
    ],
    "trigger-returning-null": [
        "CREATE FUNCTION tracechain.test_drop_row() RETURNS trigger LANGUAGE plpgsql"
        " AS $$ BEGIN RETURN NULL; END $$",
        "CREATE TRIGGER test_drop_row BEFORE INSERT ON tracechain.tracechain_entries"
        " FOR EACH ROW EXECUTE FUNCTION tracechain.test_drop_row()",
    ],
}


@pytest.mark.parametrize("case", DROPPED_INSERTS)
def test_insert_that_writes_no_row_raises_and_writes_nothing(
    pg_admin: PgConnection, writer_journal: Journal, case: str
) -> None:
    append(writer_journal)
    for statement in DROPPED_INSERTS[case]:
        pg_admin.execute(statement.encode())
    before = pg_admin.execute(SELECT_ROWS).fetchall()

    with pytest.raises(JournalError) as info:
        append(writer_journal)

    assert type(info.value) is JournalError
    assert (info.value.step, info.value.detail) == ("insert", "row not written")
    assert_no_chained_error(info.value)
    assert pg_admin.execute(SELECT_ROWS).fetchall() == before
    assert count(pg_admin) == 1


# Security review I2: the last entry is read from the table only, never a child table.


def test_last_entry_is_read_from_the_table_only(
    pg_admin: PgConnection, writer_journal: Journal, chain_check: ChainCheck
) -> None:
    # A child table holding seq 41; its rows are part of a read of the parent table.
    pg_admin.execute(
        "CREATE TABLE tracechain.test_child () INHERITS (tracechain.tracechain_entries)"
    )
    insert_entry(pg_admin, 41, OTHER_HASH, table="tracechain.test_child")
    # The child row is visible through the parent: the test is not vacuous.
    assert count(pg_admin) == 1

    entry = append(writer_journal)

    assert (entry.seq, entry.prev_hash) == (1, GENESIS_PREV_HASH)
    assert chain_check() == 1


# Security review M3: synchronous_commit is raised to on, never lowered.

SYNCHRONOUS_COMMIT = {
    "off": "on",
    "local": "on",
    "remote_write": "on",
    "on": "on",
    "remote_apply": "remote_apply",
}


@pytest.mark.parametrize("role_value", SYNCHRONOUS_COMMIT)
def test_synchronous_commit_is_raised_to_on_and_remote_apply_is_kept(
    pg_admin: PgConnection,
    pg_tracechain: TracechainDsns,
    chain_check: ChainCheck,
    role_value: str,
) -> None:
    # Without synchronous standbys, remote_apply is accepted and commits as on does.
    for statement in PROBE_STATEMENTS:
        pg_admin.execute(statement.encode())
    role = pg_tracechain.writer_login
    set_role_default(pg_admin, role, "synchronous_commit", role_value)
    with open_conn(pg_tracechain.writer, autocommit=True) as probe:
        assert probe.execute("SHOW synchronous_commit").fetchone() == (role_value,)
    journal = Journal(pg_tracechain.writer.reveal(), lock_timeout_ms=2500)

    append(journal)

    probes = pg_admin.execute(
        "SELECT synchronous_commit FROM tracechain.test_probe"
    ).fetchall()
    assert probes == [(SYNCHRONOUS_COMMIT[role_value],)]
    assert chain_check() == 1


# Journal arguments.

BAD_TIMEOUTS = [0, -1, True, False, 1.5, "10", None, 2**31]


@pytest.mark.parametrize("name", ["connect_timeout_s", "lock_timeout_ms"])
@pytest.mark.parametrize("value", BAD_TIMEOUTS, ids=repr)
def test_journal_refuses_bad_timeouts(name: str, value: object) -> None:
    with pytest.raises(ValueError, match=name):
        Journal("host=localhost", **{name: value})  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["connect_timeout_s", "lock_timeout_ms"])
@pytest.mark.parametrize("value", [1, 2**31 - 1])
def test_journal_accepts_timeout_bounds(name: str, value: int) -> None:
    Journal("host=localhost", **{name: value})  # type: ignore[arg-type]


@pytest.mark.parametrize("value", [b"host=localhost", None, 1])
def test_journal_refuses_a_conninfo_that_is_not_text(value: object) -> None:
    with pytest.raises(TypeError):
        Journal(value)  # type: ignore[arg-type]


def test_public_names() -> None:
    for name in ("Journal", "JournalError", "AppendOutcomeUnknownError"):
        assert name in tracechain.__all__
        assert getattr(tracechain, name) is getattr(journal_module, name)
    assert issubclass(AppendOutcomeUnknownError, JournalError)
    assert -(2**63) <= LOCK_KEY < 2**63
