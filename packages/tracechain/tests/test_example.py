"""The example scripts of B8, ``examples/fake_agent.py`` and ``examples/tamper.py``.

TC-21 runs both scripts as separate processes against the real PostgreSQL, as a reader
of the README would. The refusals run the scripts too; the database name check and the
last-resort handler are tested in-process on ``_demo`` (``examples`` is on the pytest
``pythonpath``). The password of every DSN used must never appear in stdout or stderr.
All values are fictional.
"""

import io
import itertools
import os
import secrets
import socket
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Protocol

import _demo
import fake_agent
import pytest
import tamper as tamper_script
from jalonia.tracechain import HASHED_FIELDS, Journal, compute_entry_hash
from psycopg import Connection
from psycopg.conninfo import conninfo_to_dict, make_conninfo

PgConnection = Connection[tuple[object, ...]]
ChainCheck = Callable[[], int]
Completed = subprocess.CompletedProcess[str]

EXAMPLES = Path(__file__).resolve().parents[3] / "examples"
SCRIPTS = ("fake_agent.py", "tamper.py")
SCRIPT_TIMEOUT_SECONDS = 120
TRIGGERS = (
    "tracechain_entries_no_update",
    "tracechain_entries_no_delete",
    "tracechain_entries_no_truncate",
)
ACTIONS = (
    "request.received",
    "tool.requested",
    "tool.allowed",
    "tool.executed",
    "response.sent",
)
ROW_COLUMNS = (*HASHED_FIELDS, "entry_hash")
ROWS_QUERY = (
    "SELECT format_version, seq, ts, trace_id, span_id, parent_span_id, actor, action,"
    " status, error_code, duration_ms, attrs, prev_hash, entry_hash"
    " FROM ONLY tracechain.tracechain_entries ORDER BY seq"
)


class Dsn(Protocol):
    def reveal(self) -> str: ...


class TracechainDsns(Protocol):
    """What this file reads from the ``pg_tracechain`` fixture of conftest.py."""

    @property
    def superuser(self) -> Dsn: ...
    @property
    def reader(self) -> Dsn: ...


# Helpers.


def password_of(dsn: str) -> str:
    """The password of ``dsn``. Failures never show it: no bare assert on its value."""
    password = conninfo_to_dict(dsn).get("password")
    # Shorter, a password could appear in an output by chance and the check would
    # mean nothing.
    if not isinstance(password, str) or len(password) < 8:
        pytest.fail("the DSN has no password of 8 characters or more", pytrace=False)
    return password


def assert_secrets_absent(completed: Completed, dsn: str) -> None:
    # A bare assert would print stdout or stderr, which would then hold the secret.
    password = password_of(dsn)
    leaked = any(
        secret in output
        for secret in (password, dsn)
        for output in (completed.stdout, completed.stderr)
    )
    assert not leaked, "the DSN or its password appears in the output of the script"


def run_script(
    script: str, dsn: str | None, extra_env: dict[str, str] | None = None
) -> Completed:
    """Run ``examples/<script>`` as a reader would; check that ``dsn`` never leaks.

    The environment holds only ``TRACECHAIN_EXAMPLE_DSN`` (left out when ``dsn`` is
    ``None``), ``PATH``, ``HOME`` and ``extra_env``.
    """
    environment = {
        name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ
    }
    if dsn is not None:
        environment[_demo.DSN_VARIABLE] = dsn
    environment.update(extra_env or {})
    try:
        # S603: the interpreter of the test run with a fixed script path; the DSN goes
        # through the environment only.
        completed = subprocess.run(  # noqa: S603
            [sys.executable, str(EXAMPLES / script)],
            env=environment,
            capture_output=True,
            text=True,
            timeout=SCRIPT_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(
            f"{script} ran longer than {SCRIPT_TIMEOUT_SECONDS} s", pytrace=False
        )
    if dsn is not None and dsn.strip():
        assert_secrets_absent(completed, dsn)
    return completed


def assert_refused(completed: Completed, step: str) -> str:
    """Exit 2, nothing on stdout, one ``ERROR <step>: `` line on stderr; its reason."""
    assert completed.returncode == 2
    assert completed.stdout == ""
    lines = completed.stderr.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith(f"ERROR {step}: ")
    return lines[0].removeprefix(f"ERROR {step}: ")


def read_rows(conn: PgConnection) -> list[dict[str, object]]:
    return [
        dict(zip(ROW_COLUMNS, row, strict=True))
        for row in conn.execute(ROWS_QUERY).fetchall()
    ]


def recomputed_hash(row: dict[str, object]) -> str:
    return compute_entry_hash({name: row[name] for name in HASHED_FIELDS})


def trigger_modes(conn: PgConnection) -> dict[str, str]:
    rows = conn.execute(
        "SELECT t.tgname, t.tgenabled FROM pg_catalog.pg_trigger AS t"
        " WHERE t.tgrelid = 'tracechain.tracechain_entries'::pg_catalog.regclass"
        " AND NOT t.tgisinternal"
    ).fetchall()
    return {str(name): str(mode) for name, mode in rows}


def assert_triggers_always(conn: PgConnection) -> None:
    modes = trigger_modes(conn)
    assert {name: modes.get(name) for name in TRIGGERS} == dict.fromkeys(TRIGGERS, "A")


def schema_exists(conn: PgConnection) -> bool:
    row = conn.execute(
        "SELECT count(*) FROM pg_catalog.pg_namespace WHERE nspname = 'tracechain'"
    ).fetchone()
    return row != (0,)


def example_roles(conn: PgConnection) -> list[str]:
    rows = conn.execute(
        "SELECT rolname FROM pg_catalog.pg_roles"
        " WHERE starts_with(rolname, 'tracechain_example_') ORDER BY rolname"
    ).fetchall()
    return [str(name) for (name,) in rows]


def closed_port() -> int:
    """A local TCP port with nothing listening (bound then released)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def assert_one_trace(rows: list[dict[str, object]], first_seq: int = 1) -> None:
    """The 5 rows of B8: one trace, linked by parent_span_id, step 4 in error."""
    assert [row["seq"] for row in rows] == list(range(first_seq, first_seq + 5))
    assert len({row["trace_id"] for row in rows}) == 1
    assert [row["action"] for row in rows] == list(ACTIONS)
    assert rows[0]["parent_span_id"] is None
    for previous, row in itertools.pairwise(rows):
        assert row["parent_span_id"] == previous["span_id"]
    assert len({row["span_id"] for row in rows}) == 5
    errors = [row for row in rows if row["status"] == "error"]
    assert [row["seq"] for row in errors] == [first_seq + 3]
    assert errors[0]["error_code"] is not None
    assert [row["status"] for row in rows] == ["ok", "ok", "ok", "error", "ok"]
    assert all(row["actor"] == "agent:support" for row in rows)


def assert_tc21(
    pg_admin: PgConnection,
    chain_check: ChainCheck,
    dsn: str,
    extra_env: dict[str, str] | None = None,
) -> None:
    """``fake_agent.py`` exits 0 with the OK line, then ``tamper.py`` exits 1, seq 4."""
    agent = run_script("fake_agent.py", dsn, extra_env)
    assert agent.returncode == 0, agent.stderr
    assert agent.stderr == ""
    rows = read_rows(pg_admin)
    assert_one_trace(rows)
    assert chain_check() == 5
    lines = agent.stdout.splitlines()
    assert lines[:5] == [
        f"seq={index} action={action} status={'error' if index == 4 else 'ok'}"
        for index, action in enumerate(ACTIONS, start=1)
    ]
    assert lines[5:] == [
        f"OK entries=5 last_seq=5 last_entry_hash={rows[4]['entry_hash']}"
    ]
    hash_before = rows[3]["entry_hash"]

    tampered = run_script("tamper.py", dsn, extra_env)
    assert tampered.returncode == 1, tampered.stderr
    assert tampered.stderr == ""
    row = read_rows(pg_admin)[3]
    assert row["status"] == "ok"
    assert row["error_code"] is None
    assert row["entry_hash"] == hash_before
    expected = recomputed_hash(row)
    assert expected != hash_before
    assert tampered.stdout.splitlines() == [
        "tampered seq=4: status error -> ok",
        f"ANOMALY type=HASH_MISMATCH seq=4 expected={expected} found={hash_before}",
    ]
    assert_triggers_always(pg_admin)


# TC-21 and the runs of the scripts against the real PostgreSQL.


@pytest.mark.db
def test_tc21_fake_agent_then_tamper(
    pg_dsn: Dsn, pg_admin: PgConnection, chain_check: ChainCheck
) -> None:
    assert_tc21(pg_admin, chain_check, pg_dsn.reveal())


@pytest.mark.db
@pytest.mark.parametrize("variant", ["wrong_pg_variables", "dsn_from_pg_variables"])
def test_tc21_holds_with_pg_variables(
    pg_dsn: Dsn, pg_admin: PgConnection, chain_check: ChainCheck, variant: str
) -> None:
    """libpq reads ``PG*``: ``verify`` must read the database the scripts used.

    ``wrong_pg_variables``: the DSN is complete, ``PGHOST`` and ``PGDATABASE`` name
    something else. ``dsn_from_pg_variables``: host, port and database are left out of
    the DSN and given by ``PG*`` only, which the ``verify`` process never gets.
    """
    dsn = pg_dsn.reveal()
    if variant == "wrong_pg_variables":
        extra = {"PGHOST": "/nonexistent-tracechain-socket", "PGDATABASE": "postgres"}
        assert_tc21(pg_admin, chain_check, dsn, extra)
        return
    parameters = conninfo_to_dict(dsn)
    names = {"host": "PGHOST", "port": "PGPORT", "dbname": "PGDATABASE"}
    if parameters.get("dbname") != _demo.DATABASE or "hostaddr" in parameters:
        pytest.fail(
            "the test DSN must name its database and no hostaddr", pytrace=False
        )
    extra = {
        variable: str(parameters.pop(name))
        for name, variable in names.items()
        if name in parameters
    }
    stripped = make_conninfo("", **parameters)
    assert_tc21(pg_admin, chain_check, stripped, extra)


@pytest.mark.db
def test_fake_agent_twice_appends_a_second_trace(
    pg_dsn: Dsn, pg_admin: PgConnection, chain_check: ChainCheck
) -> None:
    dsn = pg_dsn.reveal()
    first = run_script("fake_agent.py", dsn)
    assert first.returncode == 0, first.stderr
    second = run_script("fake_agent.py", dsn)
    assert second.returncode == 0, second.stderr
    assert second.stderr == ""
    rows = read_rows(pg_admin)
    assert second.stdout.splitlines()[:5] == [
        f"seq={index + 5} action={action} status={'error' if index == 4 else 'ok'}"
        for index, action in enumerate(ACTIONS, start=1)
    ]
    assert second.stdout.splitlines()[5:] == [
        f"OK entries=10 last_seq=10 last_entry_hash={rows[9]['entry_hash']}"
    ]
    assert chain_check() == 10
    assert_one_trace(rows[:5])
    assert_one_trace(rows[5:], first_seq=6)
    assert len({row["trace_id"] for row in rows}) == 2


# Refusals: exit 2, one error line, nothing written.


@pytest.mark.db
@pytest.mark.parametrize("script", SCRIPTS)
@pytest.mark.parametrize(
    ("value", "reason"), [(None, "is not set"), (" \t ", "is empty")]
)
def test_refuses_a_missing_or_blank_variable(
    pg_admin: PgConnection, script: str, value: str | None, reason: str
) -> None:
    completed = run_script(script, value)
    assert assert_refused(completed, "environment") == (
        f"{_demo.DSN_VARIABLE} {reason}"
    )
    assert not schema_exists(pg_admin)
    assert example_roles(pg_admin) == []


@pytest.mark.db
@pytest.mark.parametrize("script", SCRIPTS)
def test_refuses_a_session_that_is_not_a_superuser(
    pg_tracechain: TracechainDsns, pg_admin: PgConnection, script: str
) -> None:
    completed = run_script(script, pg_tracechain.reader.reveal())
    assert assert_refused(completed, "check") == (
        f"{_demo.DSN_VARIABLE} must name a superuser"
    )
    assert read_rows(pg_admin) == []
    assert example_roles(pg_admin) == []
    assert_triggers_always(pg_admin)


@pytest.mark.db
@pytest.mark.parametrize("entries", [0, 1])
def test_tamper_refuses_a_journal_without_a_failed_tool_execution(
    pg_dsn: Dsn,
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    entries: int,
) -> None:
    """Empty, or with one ``tool.executed`` entry in ``ok``: nothing to tamper.

    The transaction is rolled back: the triggers stay in mode ``A`` and the table is
    unchanged.
    """
    if entries:
        writer_journal.append(
            trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
            span_id="00f067aa0ba902b7",
            parent_span_id=None,
            actor="agent:support",
            action="tool.executed",
            status="ok",
            attrs={"step": 1},
        )
    before = read_rows(pg_admin)
    completed = run_script("tamper.py", pg_dsn.reveal())
    assert assert_refused(completed, "tamper") == (
        "no entry to tamper (run examples/fake_agent.py first)"
    )
    assert read_rows(pg_admin) == before
    assert len(before) == entries
    assert_triggers_always(pg_admin)
    assert example_roles(pg_admin) == []


@pytest.mark.parametrize("script", SCRIPTS)
def test_unreachable_database_prints_neither_password_nor_dsn(script: str) -> None:
    canary = "canary" + secrets.token_hex(16)
    dsn = make_conninfo(
        host="127.0.0.1",
        port=str(closed_port()),
        dbname=_demo.DATABASE,
        user="tracechain_example_nobody",
        password=canary,
    )
    # run_script fails the test if the canary or the DSN appears in an output.
    completed = run_script(script, dsn)
    assert assert_refused(completed, "connect") == "OperationalError"


# In-process checks on _demo.


class StubCursor:
    def __init__(self, row: tuple[object, ...] | None) -> None:
        self.row = row

    def fetchone(self) -> tuple[object, ...] | None:
        return self.row


class StubConnection:
    """Answers the one query of ``check_admin`` with a fixed row."""

    def __init__(self, row: tuple[object, ...] | None) -> None:
        self.row = row

    def execute(self, query: object) -> StubCursor:
        return StubCursor(self.row)


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        (
            ("on", "tracechain_prod"),
            f"{_demo.DSN_VARIABLE} must name the database tracechain_test:"
            " the example changes the journal and forges a row",
        ),
        (
            ("on", "Tracechain_test"),
            f"{_demo.DSN_VARIABLE} must name the database tracechain_test:"
            " the example changes the journal and forges a row",
        ),
        (("off", "tracechain_test"), f"{_demo.DSN_VARIABLE} must name a superuser"),
        ((True, "tracechain_test"), f"{_demo.DSN_VARIABLE} must name a superuser"),
        (None, "the session could not be read"),
        (("on",), "the session could not be read"),
    ],
)
def test_check_admin_refuses(
    row: tuple[object, ...] | None, reason: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        _demo.check_admin(StubConnection(row))
    assert exit_info.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"ERROR check: {reason}\n"


def test_check_admin_accepts_a_superuser_on_the_test_database(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _demo.check_admin(StubConnection(("on", "tracechain_test")))
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("module", [fake_agent, tamper_script])
def test_unexpected_error_prints_its_type_only(
    module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    canary = "canary" + secrets.token_hex(16)

    def broken() -> object:
        raise RuntimeError(f"postgresql://postgres:{canary}@127.0.0.1/tracechain_test")

    monkeypatch.setattr(_demo, "admin_connection", broken)
    assert module.main() == 2
    captured = capsys.readouterr()
    assert canary not in captured.out + captured.err
    assert captured.out == ""
    assert captured.err == "ERROR unexpected: RuntimeError\n"


class BrokenStream(io.StringIO):
    def write(self, text: str) -> int:
        raise OSError("stream closed")


def test_unexpected_error_with_a_broken_stderr_still_exits_2(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken() -> object:
        raise RuntimeError("fictional failure")

    monkeypatch.setattr(_demo, "admin_connection", broken)
    monkeypatch.setattr(sys, "stderr", BrokenStream())
    assert fake_agent.main() == 2
