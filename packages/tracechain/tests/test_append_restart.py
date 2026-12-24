"""s03 ST4: PostgreSQL restarted between two appends (TC-29).

Runs against the real PostgreSQL, restarted by the command held in
``TRACECHAIN_TEST_PG_RESTART`` (s03 R9): split with ``shlex``, run without a shell from
the root of the repository. A missing or blank variable fails the test, it never skips.
The restart is proved by ``pg_postmaster_start_time()``: a command that restarts nothing
fails the test. The output of the command is discarded, since it may hold secrets.
"""

import os
import shlex
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import psycopg
import pytest
from jalonia.tracechain import Journal

PgConnection = psycopg.Connection[tuple[object, ...]]


class Dsn(Protocol):
    def reveal(self) -> str: ...


class TracechainDsns(Protocol):
    """What this file reads from the ``pg_tracechain`` fixture of conftest.py."""

    @property
    def superuser(self) -> Dsn: ...


pytestmark = [pytest.mark.db, pytest.mark.slow]

RESTART_VARIABLE = "TRACECHAIN_TEST_PG_RESTART"
RESTART_TIMEOUT_S = 120.0
READY_TIMEOUT_S = 60.0
CONNECT_TIMEOUT_S = 5
POLL_INTERVAL_S = 0.2
APPENDS_PER_SIDE = 3
TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
START_TIME = "SELECT pg_catalog.pg_postmaster_start_time()"


@pytest.fixture
def restart_command() -> list[str]:
    """The arguments of the restart command named by ``TRACECHAIN_TEST_PG_RESTART``."""
    value = os.environ.get(RESTART_VARIABLE, "")
    if not value.strip():
        pytest.fail(f"{RESTART_VARIABLE} is not set: TC-29 needs it", pytrace=False)
    try:
        return shlex.split(value)
    except ValueError as error:
        pytest.fail(
            f"{RESTART_VARIABLE} is not a valid command line ({error})", pytrace=False
        )


def run_restart(command: list[str], cwd: Path) -> None:
    """Run ``command`` without a shell; anything but exit code 0 fails the test."""
    # S603: the command comes from the environment of whoever runs the tests (R9), who
    # can already run any code here; it is run without a shell.
    try:
        completed = subprocess.run(  # noqa: S603
            command,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=RESTART_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        pytest.fail(
            f"the command of {RESTART_VARIABLE} did not run to its end"
            f" ({type(error).__name__})",
            pytrace=False,
        )
    if completed.returncode != 0:
        pytest.fail(
            f"the command of {RESTART_VARIABLE} failed with exit code"
            f" {completed.returncode} (output not shown)",
            pytrace=False,
        )


def connect_when_ready(dsn: Dsn) -> PgConnection:
    """A new autocommit connection, retried until the server accepts it or time is up.

    Only the type name of the last failure is kept: the driver text and its traceback
    can repeat the DSN.
    """
    deadline = time.monotonic() + READY_TIMEOUT_S
    while True:
        try:
            return psycopg.connect(
                dsn.reveal(), connect_timeout=CONNECT_TIMEOUT_S, autocommit=True
            )
        except Exception as error:
            last_failure = type(error).__name__
        if time.monotonic() >= deadline:
            pytest.fail(
                f"the database did not accept a connection within {READY_TIMEOUT_S:g} s"
                f" of the restart ({last_failure})",
                pytrace=False,
            )
        time.sleep(POLL_INTERVAL_S)


def postmaster_start_time(conn: PgConnection) -> object:
    row = conn.execute(START_TIME).fetchone()
    assert row is not None
    return row[0]


def append_some(journal: Journal, first: int) -> list[int]:
    """Append ``APPENDS_PER_SIDE`` entries numbered from ``first``; return their seq."""
    return [
        journal.append(
            trace_id=TRACE_ID,
            span_id=f"{number:016x}",
            parent_span_id=None,
            actor="agent:restart-test",
            action="llm.call",
            status="ok",
            attrs={"step": number},
        ).seq
        for number in range(first, first + APPENDS_PER_SIDE)
    ]


def test_tc29_appends_continue_after_a_database_restart(
    restart_command: list[str],
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    chain_check_on: Callable[[PgConnection], int],
    request: pytest.FixtureRequest,
) -> None:
    before = append_some(writer_journal, 1)
    started_before = postmaster_start_time(pg_admin)

    run_restart(restart_command, request.config.rootpath)

    # pg_admin died with the server: everything after the restart uses a new session.
    with connect_when_ready(pg_tracechain.superuser) as conn:
        assert postmaster_start_time(conn) != started_before, (
            "the server did not restart"
        )
        after = append_some(writer_journal, 1 + APPENDS_PER_SIDE)

        assert before + after == list(range(1, 2 * APPENDS_PER_SIDE + 1))
        assert chain_check_on(conn) == 2 * APPENDS_PER_SIDE
