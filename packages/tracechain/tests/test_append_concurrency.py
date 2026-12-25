"""s03 ST3: concurrent appends and killed writers (TC-08, TC-28, TC-31; D101, D105).

Every test runs against the real PostgreSQL, with child processes started by the
``spawn`` method. Neither a ``Journal`` (s03 R20) nor a ``RedactedDsn`` can be pickled:
the parent reveals the writer DSN only to put it in the arguments of a child process
(sent through a pipe, never on a command line), and each child builds its own
``Journal``. Each child sets its own ``application_name`` in its conninfo, so the parent
can find the child's backend in ``pg_stat_activity`` and ``pg_locks``. Child code is in
top-level functions, imported again by the child from this module: the ``spawn_context``
fixture puts the root folder of the repository first in ``sys.path`` for that (s03 R26).

No child ever prints or reports an exception message or the DSN: only the exception type
and its step and detail or its field and rule, which never hold the conninfo (R21).
Every child is killed and joined in a ``finally`` block, so a failure leaks no process.
"""

import multiprocessing
import os
import queue
import random
import signal
import subprocess
import sys
import time
import warnings
from collections.abc import Callable
from ctypes import c_longlong
from dataclasses import dataclass
from multiprocessing.context import SpawnContext, SpawnProcess
from multiprocessing.queues import Queue
from multiprocessing.synchronize import Barrier
from typing import LiteralString, Protocol

import psycopg
import pytest
from jalonia.tracechain import EntryValidationError, Journal, JournalError
from jalonia.tracechain._journal import LOCK_KEY
from psycopg.conninfo import make_conninfo

PgConnection = psycopg.Connection[tuple[object, ...]]
ChainCheck = Callable[[], int]
Completed = subprocess.CompletedProcess[str]


class Dsn(Protocol):
    def reveal(self) -> str: ...


class TracechainDsns(Protocol):
    """What this file reads from the ``pg_tracechain`` fixture of conftest.py."""

    @property
    def writer(self) -> Dsn: ...
    @property
    def reader(self) -> Dsn: ...


RunVerify = Callable[[Dsn | str | None], Completed]
JsonLine = Callable[[str, dict[str, object] | None], dict[str, object]]


pytestmark = [pytest.mark.db, pytest.mark.slow]

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
APP_PREFIX = "tracechain-test-"
"""Prefix of the ``application_name`` of every child, also used by the final cleanup."""

# pg_locks shows an advisory lock on a bigint key as two oids: the high and the low 32
# bits, with objsubid 1 (objsubid 2 is the form with two int4 keys).
LOCK_CLASSID = (LOCK_KEY >> 32) & 0xFFFFFFFF
LOCK_OBJID = LOCK_KEY & 0xFFFFFFFF
HOLDER_QUERY = (
    "SELECT l.pid, a.application_name, a.wait_event"
    " FROM pg_catalog.pg_locks AS l"
    " JOIN pg_catalog.pg_stat_activity AS a ON a.pid = l.pid"
    " WHERE l.locktype = 'advisory' AND l.granted AND l.objsubid = 1"
    " AND l.classid = %s::pg_catalog.oid AND l.objid = %s::pg_catalog.oid"
    " AND l.database = (SELECT d.oid FROM pg_catalog.pg_database AS d"
    " WHERE d.datname = pg_catalog.current_database())"
)
BACKEND_ALIVE = "SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE pid = %s"
COUNT_ROWS = "SELECT count(*) FROM tracechain.tracechain_entries"

CHILD_JOIN_TIMEOUT_S = 30.0
POLL_INTERVAL_S = 0.01


# Child processes. Top-level functions: the spawn method imports them by name.


def _child_journal(dsn: str, app_name: str) -> Journal:
    return Journal(make_conninfo(dsn, application_name=app_name))


def _failure_text(error: Exception) -> str:
    """The type of ``error``, with the step and detail of a ``JournalError`` or the
    field and rule of an ``EntryValidationError``: none of them holds a value or the
    conninfo (s03 R21, s02)."""
    if isinstance(error, JournalError):
        return f"{type(error).__name__} at step {error.step} ({error.detail})"
    if isinstance(error, EntryValidationError):
        return f"{type(error).__name__} (field {error.field}, rule {error.rule})"
    return type(error).__name__


def _span_id(writer: int, number: int) -> str:
    return f"{writer:08x}{number:08x}"


def tc08_child(
    dsn: str,
    app_name: str,
    writer: int,
    appends: int,
    barrier: Barrier,
    results: Queue[tuple[str, str, object]],
) -> None:
    """Wait on ``barrier``, append ``appends`` entries, report their ``seq`` values."""
    try:
        journal = _child_journal(dsn, app_name)
        barrier.wait(timeout=60)
        seqs = [
            journal.append(
                trace_id=TRACE_ID,
                span_id=_span_id(writer, number),
                parent_span_id=None,
                actor=f"agent:{app_name}",
                action="llm.call",
                status="ok",
                attrs={"step": number},
            ).seq
            for number in range(1, appends + 1)
        ]
    except Exception as error:
        results.put(("error", app_name, _failure_text(error)))
        return
    results.put(("ok", app_name, seqs))


def tc28_child(dsn: str, app_name: str) -> None:
    """One append, paused inside its transaction by the test trigger; killed there."""
    try:
        _child_journal(dsn, app_name).append(
            trace_id=TRACE_ID,
            span_id=_span_id(0, 1),
            parent_span_id=None,
            actor=f"agent:{app_name}",
            action="llm.call",
            status="ok",
        )
    except Exception as error:
        print(f"{app_name}: {_failure_text(error)}", file=sys.stderr)
        sys.exit(3)


def tc31_child(
    dsn: str,
    app_name: str,
    writer: int,
    in_flight: c_longlong,
    stop: c_longlong,
) -> None:
    """Append in a loop until ``stop`` is set; ``in_flight`` is the number in progress.

    Both values are lock-free (``RawValue``): a child killed by ``SIGKILL`` never leaves
    a lock taken that the parent would wait for. ``in_flight`` is set before each append
    starts and keeps its value until the next one: while this child's backend holds the
    advisory lock, ``in_flight`` is the number of that append, stored in ``attrs.step``.
    """
    try:
        journal = _child_journal(dsn, app_name)
        number = 0
        while not stop.value:
            number += 1
            in_flight.value = number
            journal.append(
                trace_id=TRACE_ID,
                span_id=_span_id(writer, number),
                parent_span_id=None,
                actor=f"agent:{app_name}",
                action="llm.call",
                status="ok",
                attrs={"step": number},
            )
    except Exception as error:
        print(f"{app_name}: {_failure_text(error)}", file=sys.stderr)
        sys.exit(3)


# Parent helpers.


@pytest.fixture
def spawn_context(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> SpawnContext:
    """The ``spawn`` context, with the repository root first in ``sys.path``.

    With ``--import-mode=importlib`` this module is named after its path from the root
    (``packages.tracechain.tests...``, namespace packages); a spawned child receives the
    parent's ``sys.path`` and imports the module under that name.
    """
    monkeypatch.syspath_prepend(str(request.config.rootpath))
    return multiprocessing.get_context("spawn")


def start_child(
    ctx: SpawnContext,
    target: Callable[..., None],
    dsn: Dsn,
    app_name: str,
    *args: object,
) -> SpawnProcess:
    """Start ``target(raw dsn, app_name, *args)`` in a spawned daemon process.

    The raw DSN goes only into the arguments of the child, which the spawn method sends
    through a pipe: it is never on a command line, and this function takes the redacted
    value, so no traceback of the parent shows it.
    """
    process = ctx.Process(
        target=target, args=(dsn.reveal(), app_name, *args), name=app_name, daemon=True
    )
    process.start()
    return process


def reap(processes: list[SpawnProcess]) -> None:
    """Kill and join every process still running (``finally`` blocks)."""
    pending = list(processes)
    for process in pending:
        if process.pid is not None and process.exitcode is None:
            process.kill()
    for process in pending:
        if process.pid is not None:
            process.join(timeout=CHILD_JOIN_TIMEOUT_S)


def terminate_test_backends(conn: PgConnection) -> None:
    """End every backend left by a child of this file, so the cleanup cannot wait."""
    conn.execute(
        "SELECT pg_catalog.pg_terminate_backend(pid) FROM pg_catalog.pg_stat_activity"
        " WHERE starts_with(application_name, %s)",
        (APP_PREFIX,),
    )


def scalar(
    conn: PgConnection, query: LiteralString, params: tuple[object, ...] = ()
) -> int:
    row = conn.execute(query, params).fetchone()
    assert row is not None
    return int(str(row[0]))


@dataclass(frozen=True)
class Holder:
    """The backend holding the advisory lock of the journal."""

    pid: int
    app_name: str
    wait_event: str | None


def lock_holder(conn: PgConnection) -> Holder | None:
    rows = conn.execute(HOLDER_QUERY, (LOCK_CLASSID, LOCK_OBJID)).fetchall()
    assert len(rows) <= 1, "the advisory lock is exclusive: one holder at most"
    if not rows:
        return None
    pid, app_name, wait_event = rows[0]
    assert type(pid) is int
    return Holder(pid, str(app_name), None if wait_event is None else str(wait_event))


def wait_backend_gone(conn: PgConnection, pid: int, timeout_s: float) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if scalar(conn, BACKEND_ALIVE, (pid,)) == 0:
            return True
        time.sleep(POLL_INTERVAL_S)
    return scalar(conn, BACKEND_ALIVE, (pid,)) == 0


# TC-08.

TC08_WRITERS = 4
TC08_APPENDS_EACH = 250
TC08_DEADLINE_S = 180


def assert_verify_ok(
    json_line: JsonLine, completed: Completed, conn: PgConnection, expected_entries: int
) -> None:
    """The command found a valid log of ``expected_entries``, ending at the last row.

    The last ``entry_hash`` is read as superuser, so the line is compared in full.
    """
    row = conn.execute(
        "SELECT entry_hash FROM tracechain.tracechain_entries WHERE seq = %s",
        (expected_entries,),
    ).fetchone()
    assert row is not None
    json_line(
        completed.stdout,
        {
            "result": "ok",
            "entries": expected_entries,
            "last_seq": expected_entries,
            "last_entry_hash": row[0],
        },
    )
    assert completed.stderr == ""
    assert completed.returncode == 0


def collect_reports(
    results: Queue[tuple[str, str, object]],
    processes: list[SpawnProcess],
    deadline_s: float,
) -> list[tuple[str, str, object]]:
    """One report per process; fails early if a process ends without its report."""
    reports: list[tuple[str, str, object]] = []
    deadline = time.monotonic() + deadline_s
    while len(reports) < len(processes):
        assert time.monotonic() < deadline, "children did not report in time"
        try:
            reports.append(results.get(timeout=1))
        except queue.Empty:
            ended = [p.name for p in processes if p.exitcode not in (None, 0)]
            assert ended == [], f"children ended without a report: {ended}"
    return reports


def test_tc08_parallel_appends_have_no_gap_and_no_duplicate(
    spawn_context: SpawnContext,
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    chain_check: ChainCheck,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    barrier = spawn_context.Barrier(TC08_WRITERS)
    results: Queue[tuple[str, str, object]] = spawn_context.Queue()
    processes: list[SpawnProcess] = []
    started = time.monotonic()
    try:
        for writer in range(1, TC08_WRITERS + 1):
            processes.append(
                start_child(
                    spawn_context,
                    tc08_child,
                    pg_tracechain.writer,
                    f"{APP_PREFIX}tc08-{writer}",
                    writer,
                    TC08_APPENDS_EACH,
                    barrier,
                    results,
                )
            )
        # Read every result before joining: a child cannot end while its queue has
        # unread data.
        reports = collect_reports(results, processes, TC08_DEADLINE_S)
        for process in processes:
            process.join(timeout=CHILD_JOIN_TIMEOUT_S)
    finally:
        reap(processes)
        terminate_test_backends(pg_admin)
    print(
        f"TC-08: {TC08_WRITERS * TC08_APPENDS_EACH} appends in"
        f" {time.monotonic() - started:.1f} s"
    )

    failures = [f"{name}: {detail}" for kind, name, detail in reports if kind != "ok"]
    assert failures == []
    assert [process.exitcode for process in processes] == [0] * TC08_WRITERS
    per_writer: dict[str, list[int]] = {}
    for _, name, seqs in reports:
        assert isinstance(seqs, list)
        per_writer[name] = [int(seq) for seq in seqs]
    for name, seqs in per_writer.items():
        assert len(seqs) == TC08_APPENDS_EACH, name
        assert seqs == sorted(seqs), f"{name}: seq not increasing"
    all_seqs = sorted(seq for seqs in per_writer.values() for seq in seqs)
    total = TC08_WRITERS * TC08_APPENDS_EACH
    assert all_seqs == list(range(1, total + 1)), "gap or duplicate in seq"
    # The writers really ran at the same time: in seq order, the writer changes far
    # more often than the TC08_WRITERS - 1 times of a serial run.
    owner = {seq: name for name, seqs in per_writer.items() for seq in seqs}
    switches = sum(1 for seq in range(2, total + 1) if owner[seq] != owner[seq - 1])
    assert switches >= 10 * TC08_WRITERS, f"appends barely interleaved ({switches})"
    assert scalar(pg_admin, COUNT_ROWS) == total
    assert chain_check() == total
    # s04: the command, run as the reader, also finds the chain valid (R7).
    assert_verify_ok(json_line, run_verify(pg_tracechain.reader), pg_admin, total)


# TC-28.

TC28_PAUSE_S = 4
TC28_BEFORE = 3
TC28_APP = f"{APP_PREFIX}tc28"
TC28_TRIGGER = [
    "CREATE FUNCTION tracechain.test_pause_insert() RETURNS trigger LANGUAGE plpgsql"
    " SET search_path = pg_catalog, pg_temp"
    f" AS $$ BEGIN PERFORM pg_catalog.pg_sleep({TC28_PAUSE_S}); RETURN NEW; END $$",
    "CREATE TRIGGER test_pause_insert BEFORE INSERT ON tracechain.tracechain_entries"
    " FOR EACH ROW EXECUTE FUNCTION tracechain.test_pause_insert()",
]
TC28_DROP_TRIGGER = [
    "DROP TRIGGER test_pause_insert ON tracechain.tracechain_entries",
    "DROP FUNCTION tracechain.test_pause_insert()",
]


def test_tc28_writer_killed_inside_an_append_writes_nothing(
    spawn_context: SpawnContext,
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    chain_check: ChainCheck,
    run_verify: RunVerify,
    json_line: JsonLine,
    record_property: Callable[[str, object], None],
) -> None:
    """The child is killed while its backend holds the lock and sleeps in the trigger.

    PostgreSQL notices the dead client only when it next reads from it, after the
    bounded pause: the backend then rolls the transaction back and ends by itself.
    ``pg_terminate_backend`` is only a fallback, reported by a warning: without the
    natural end, the test would prove a termination, not the death of the client.
    """
    for number in range(1, TC28_BEFORE + 1):
        entry = writer_journal.append(
            trace_id=TRACE_ID,
            span_id=_span_id(1, number),
            parent_span_id=None,
            actor="agent:support",
            action="llm.call",
            status="ok",
        )
        assert entry.seq == number
    for statement in TC28_TRIGGER:
        pg_admin.execute(statement.encode("utf-8"))

    processes: list[SpawnProcess] = []
    path = "not reached"
    try:
        child = start_child(spawn_context, tc28_child, pg_tracechain.writer, TC28_APP)
        processes.append(child)
        # Wait until the child's backend holds the advisory lock and sleeps in the
        # trigger: the append is inside its transaction, after the lock, before COMMIT.
        holder: Holder | None = None
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and child.exitcode is None:
            found = lock_holder(pg_admin)
            if (
                found is not None
                and found.app_name == TC28_APP
                and found.wait_event == "PgSleep"
            ):
                holder = found
                break
            time.sleep(POLL_INTERVAL_S)
        assert holder is not None, (
            f"the child never held the lock in the trigger (exit code {child.exitcode})"
        )

        assert child.pid is not None
        os.kill(child.pid, signal.SIGKILL)
        child.join(timeout=CHILD_JOIN_TIMEOUT_S)
        assert child.exitcode == -signal.SIGKILL

        if wait_backend_gone(pg_admin, holder.pid, TC28_PAUSE_S + 30):
            path = "ended by itself"
        else:
            pg_admin.execute(
                "SELECT pg_catalog.pg_terminate_backend(%s)", (holder.pid,)
            )
            assert wait_backend_gone(pg_admin, holder.pid, 30), "backend still alive"
            path = "terminated by pg_terminate_backend (fallback)"
            warnings.warn(f"TC-28: orphan backend {path}", stacklevel=1)
    finally:
        print(f"TC-28: orphan backend {path}")
        record_property("tc28_orphan_backend", path)
        reap(processes)
        terminate_test_backends(pg_admin)

    assert scalar(pg_admin, COUNT_ROWS) == TC28_BEFORE
    assert (
        scalar(
            pg_admin,
            "SELECT count(*) FROM tracechain.tracechain_entries WHERE actor = %s",
            (f"agent:{TC28_APP}",),
        )
        == 0
    )
    # DROP TRIGGER needs a lock that waits for the orphan backend: it is dropped only
    # once that backend has ended.
    for statement in TC28_DROP_TRIGGER:
        pg_admin.execute(statement.encode("utf-8"))
    entry = writer_journal.append(
        trace_id=TRACE_ID,
        span_id=_span_id(1, TC28_BEFORE + 1),
        parent_span_id=None,
        actor="agent:support",
        action="llm.call",
        status="ok",
    )
    assert entry.seq == TC28_BEFORE + 1
    assert chain_check() == TC28_BEFORE + 1
    # s04: the command, run as the reader, also finds the chain valid (R7).
    assert_verify_ok(
        json_line, run_verify(pg_tracechain.reader), pg_admin, TC28_BEFORE + 1
    )


# TC-31.

TC31_WRITERS = 8
TC31_TARGET_APPENDS = 600
TC31_DEADLINE_S = 150
# Pause between two kills: long enough for a replacement to start (spawn, imports,
# first connection) and for the survivors to append, so the target is reached.
TC31_PAUSE_MIN_S = 0.05
TC31_PAUSE_MAX_S = 0.25
TC31_HOLDER_BIAS = 0.5
"""Chance that a kill targets the child holding the lock, when one does; otherwise the
victim is drawn among all children. Without it, about one kill in eight would hit the
holder, and the required kill inside an append would depend on luck."""


@dataclass
class Tc31Child:
    process: SpawnProcess
    app_name: str
    in_flight: c_longlong


def killed_inside_append(
    conn: PgConnection,
    app_name: str,
    seen: Holder | None,
    before: int,
    after: int,
) -> bool:
    """Whether a kill provably landed inside append number ``before`` of ``app_name``.

    ``seen`` is the lock holder read while the victim was frozen, between the two reads
    of its in-flight number. True only if the victim's backend held the lock, the
    number did not move, the backend has ended and that entry is not in the table.
    """
    if seen is None or seen.app_name != app_name or before != after:
        return False
    if not wait_backend_gone(conn, seen.pid, 10):
        return False
    present = scalar(
        conn,
        "SELECT count(*) FROM tracechain.tracechain_entries"
        " WHERE actor = %s AND attrs ->> 'step' = %s",
        (f"agent:{app_name}", str(before)),
    )
    return present == 0


def test_tc31_writers_killed_at_random_leave_no_gap_and_no_fork(
    spawn_context: SpawnContext,
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    chain_check: ChainCheck,
    run_verify: RunVerify,
    json_line: JsonLine,
    record_property: Callable[[str, object], None],
) -> None:
    """8 writers in a loop, killed at random by ``SIGKILL`` and replaced.

    A kill counts as inside an append only if all of these hold: the victim was frozen
    by ``SIGSTOP``; then ``pg_locks`` joined to ``pg_stat_activity`` showed the victim's
    backend (its own ``application_name``) holding the advisory lock, with the same
    in-flight number read before and after; and, once that backend had ended, the
    entry of that number (``actor`` and ``attrs.step``) was not in the table.

    Race window: the lock can be released between the read of ``pg_locks`` and the
    signal, because ``SIGSTOP`` is delivered asynchronously and a ``COMMIT`` already
    sent is still run by the backend. Such an append commits: its entry is present and
    the kill is not counted. A child that moves to its next append between the reads
    changes its in-flight number and is not counted either. So every race can only make
    the count lower, never higher by mistake. At least one such kill is required, so
    the test cannot pass without reaching the critical section.
    """
    seed = random.SystemRandom().randrange(2**32)
    print(f"TC-31: seed {seed}")
    record_property("tc31_seed", seed)
    # Schedule of the kills (victims and pauses), not cryptography. Timing still varies
    # from run to run; the seed is printed and recorded with the result.
    rng = random.Random(seed)  # noqa: S311
    stop = spawn_context.RawValue(c_longlong, 0)
    children: dict[str, Tc31Child] = {}
    every_process: list[SpawnProcess] = []
    next_writer = 0
    kills = 0
    inside = 0

    def spawn_writer() -> None:
        nonlocal next_writer
        next_writer += 1
        app_name = f"{APP_PREFIX}tc31-{next_writer:03d}"
        in_flight = spawn_context.RawValue(c_longlong, 0)
        process = start_child(
            spawn_context,
            tc31_child,
            pg_tracechain.writer,
            app_name,
            next_writer,
            in_flight,
            stop,
        )
        every_process.append(process)
        children[app_name] = Tc31Child(process, app_name, in_flight)

    started = time.monotonic()
    try:
        for _ in range(TC31_WRITERS):
            spawn_writer()
        while scalar(pg_admin, COUNT_ROWS) < TC31_TARGET_APPENDS:
            assert time.monotonic() - started < TC31_DEADLINE_S, (
                f"seed {seed}: target not reached in time"
            )
            dead = [
                f"{c.app_name} (exit code {c.process.exitcode})"
                for c in children.values()
                if c.process.exitcode is not None
            ]
            assert dead == [], f"seed {seed}: writers failed on their own: {dead}"
            time.sleep(rng.uniform(TC31_PAUSE_MIN_S, TC31_PAUSE_MAX_S))

            holder = lock_holder(pg_admin)
            names = sorted(children)
            if (
                holder is not None
                and holder.app_name in children
                and rng.random() < TC31_HOLDER_BIAS
            ):
                victim = children[holder.app_name]
            else:
                victim = children[rng.choice(names)]

            pid = victim.process.pid
            assert pid is not None
            os.kill(pid, signal.SIGSTOP)
            try:
                before = int(victim.in_flight.value)
                seen = lock_holder(pg_admin)
                after = int(victim.in_flight.value)
            finally:
                os.kill(pid, signal.SIGKILL)
            victim.process.join(timeout=CHILD_JOIN_TIMEOUT_S)
            assert victim.process.exitcode == -signal.SIGKILL, f"seed {seed}"
            kills += 1
            del children[victim.app_name]

            if killed_inside_append(pg_admin, victim.app_name, seen, before, after):
                inside += 1
            spawn_writer()

        stop.value = 1
        for child in children.values():
            child.process.join(timeout=CHILD_JOIN_TIMEOUT_S)
        exit_codes = {c.app_name: c.process.exitcode for c in children.values()}
    finally:
        reap(every_process)
        terminate_test_backends(pg_admin)

    duration = time.monotonic() - started
    print(
        f"TC-31: seed {seed}, {kills} kills, {inside} inside an append,"
        f" {next_writer} writers started, {duration:.1f} s"
    )
    record_property("tc31_kills", kills)
    record_property("tc31_kills_inside_append", inside)
    assert set(exit_codes.values()) == {0}, f"seed {seed}: {exit_codes}"
    assert inside >= 1, f"seed {seed}: no kill inside an append ({kills} kills)"

    total = scalar(pg_admin, COUNT_ROWS)
    assert total >= TC31_TARGET_APPENDS
    assert chain_check() == total
    # s04: the command, run as the reader, also finds the chain valid (R7).
    assert_verify_ok(json_line, run_verify(pg_tracechain.reader), pg_admin, total)
    # Per writer, the numbers written run 1 to m with no hole: nothing acknowledged
    # was lost, and no append was written twice.
    rows = pg_admin.execute(
        "SELECT actor, (attrs ->> 'step')::int FROM tracechain.tracechain_entries"
    ).fetchall()
    numbers: dict[str, list[int]] = {}
    for actor, number in rows:
        assert type(number) is int
        numbers.setdefault(str(actor), []).append(number)
    for actor, values in numbers.items():
        assert sorted(values) == list(range(1, len(values) + 1)), f"{actor}: {values}"
