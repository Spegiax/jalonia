"""TC-32: ``verify`` over 100,000 entries in constant memory (s04, ST5; plan, R8, R9).

The log is filled with ``COPY`` as superuser, the hashes computed with
``compute_entry_hash`` (``Journal`` opens one connection per append: minutes for
100,000). The chain is measured at 10,000 entries, extended to 100,000 with the same
chain, and measured again. Two memory measures, each compared between the two sizes:

(a) ``verify()`` in-process with the reader login under ``tracemalloc``: Python
    allocations, peak at 100,000 below 1.5 times the peak at 10,000 and below 32 MiB;
(b) the ``tracechain verify`` command in a subprocess, its peak RSS read with
    ``os.wait4``: catches a client-side cursor, whose whole result libpq holds in C
    memory that ``tracemalloc`` does not see. Peak at 100,000 below 1.5 times the peak
    at 10,000.

The duration of the command at 100,000 goes to the test report (``record_property``)
and to a line of the terminal summary (hook in conftest.py). All values are fictional.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import tracemalloc
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

import pytest
from jalonia.tracechain import GENESIS_PREV_HASH, HASHED_FIELDS, compute_entry_hash
from jalonia.tracechain._verify import Valid, verify
from psycopg import Connection

PgConnection = Connection[tuple[object, ...]]
ChainCheck = Callable[[], int]
RecordProperty = Callable[[str, object], None]

pytestmark = [pytest.mark.db, pytest.mark.slow]


class Dsn(Protocol):
    def reveal(self) -> str: ...


class TracechainDsns(Protocol):
    """What this file reads from the ``pg_tracechain`` fixture of conftest.py."""

    @property
    def reader(self) -> Dsn: ...


SMALL = 10_000
LARGE = 100_000
MAX_RATIO = 1.5
MAX_TRACED_PEAK_BYTES = 32 * 1024 * 1024
COMMAND_TIMEOUT_S = 120.0
POLL_INTERVAL_S = 0.01
DURATION_PROPERTY = "verify_100000_duration_s"

COLUMNS = (*HASHED_FIELDS, "entry_hash")
COPY_ROWS = (
    "COPY tracechain.tracechain_entries (format_version, seq, ts, trace_id, span_id,"
    " parent_span_id, actor, action, status, error_code, duration_ms, attrs,"
    " prev_hash, entry_hash) FROM STDIN"
)
BASE_TIME = datetime(2026, 12, 24, 12, 0, 0, tzinfo=UTC)


# Filling the log.


def entry_fields(seq: int, prev_hash: str) -> dict[str, object]:
    """The 13 hashed fields of a fictional entry; every tenth one is an error."""
    moment = BASE_TIME + timedelta(milliseconds=seq)
    millis = moment.microsecond // 1000
    failed = seq % 10 == 0
    return {
        "format_version": 1,
        "seq": seq,
        "ts": moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{millis:03d}Z",
        "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
        "span_id": f"{seq:016x}",
        "parent_span_id": f"{seq - 1:016x}" if seq > 1 else None,
        "actor": "agent:support",
        "action": "tool.requested",
        "status": "error" if failed else "ok",
        "error_code": "TOOL_TIMEOUT" if failed else None,
        "duration_ms": seq % 5000,
        "attrs": {"step": seq},
        "prev_hash": prev_hash,
    }


class ChainWriter:
    """Rows of a valid chain from ``seq`` ``first``, streamed: none is kept."""

    def __init__(self, first: int, count: int, prev_hash: str) -> None:
        self.first = first
        self.count = count
        self.last_hash = prev_hash

    def rows(self) -> Iterator[tuple[object, ...]]:
        for seq in range(self.first, self.first + self.count):
            fields = entry_fields(seq, self.last_hash)
            entry_hash = compute_entry_hash(fields)
            values = [fields[name] for name in HASHED_FIELDS]
            values[HASHED_FIELDS.index("attrs")] = json.dumps(fields["attrs"])
            yield (*values, entry_hash)
            self.last_hash = entry_hash


def fill(conn: PgConnection, first: int, count: int, prev_hash: str) -> str:
    """Append ``count`` entries from ``first`` with ``COPY``; return the last hash."""
    writer = ChainWriter(first, count, prev_hash)
    with conn.transaction(), conn.cursor() as cur, cur.copy(COPY_ROWS) as copy:
        for row in writer.rows():
            copy.write_row(row)
    stored = conn.execute(
        "SELECT count(*), max(seq) FROM tracechain.tracechain_entries"
    ).fetchone()
    assert stored == (first + count - 1, first + count - 1)
    return writer.last_hash


# Measures.


def traced_verify_peak(dsn: Dsn, expected: Valid) -> int:
    """Peak of the Python allocations made by ``verify()``, in bytes."""
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        result = verify(dsn.reveal())
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert result == expected
    return peak


def _command_path() -> Path:
    command = Path(sys.executable).parent / "tracechain"
    if not command.is_file() or not os.access(command, os.X_OK):
        pytest.fail(
            "the tracechain command is not installed next to the interpreter"
            " (run uv sync)",
            pytrace=False,
        )
    return command


def max_rss_bytes(ru_maxrss: int) -> int:
    """``ru_maxrss`` in bytes: kibibytes on Linux, bytes on macOS, else a failure."""
    if sys.platform.startswith("linux"):
        return ru_maxrss * 1024
    if sys.platform == "darwin":
        return ru_maxrss
    pytest.fail(
        f"unit of ru_maxrss unknown on {sys.platform}: TC-32 (b) cannot be measured",
        pytrace=False,
    )


class CommandRun:
    """Outcome of one ``tracechain verify`` run: code, output, peak RSS, duration."""

    def __init__(
        self, returncode: int, stdout: str, stderr: str, rss: int, duration: float
    ) -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.rss = rss
        self.duration = duration


def run_command(dsn: Dsn) -> CommandRun:
    """Run ``tracechain verify`` and reap it with ``os.wait4`` for its peak RSS.

    Same environment as the ``run_verify`` fixture: ``TRACECHAIN_DSN``, ``PATH`` and
    ``HOME`` only. Output goes to temporary files, so no pipe can fill up and block
    the child. A run longer than 120 s is killed and fails the test.
    """
    command = _command_path()
    environment = {
        name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ
    }
    environment["TRACECHAIN_DSN"] = dsn.reveal()
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        started = time.monotonic()
        # S603: the installed tracechain script with a fixed argument; the DSN goes
        # through the environment only.
        process = subprocess.Popen(  # noqa: S603
            [str(command), "verify"], env=environment, stdout=out, stderr=err
        )
        deadline = started + COMMAND_TIMEOUT_S
        while True:
            pid, status, usage = os.wait4(process.pid, os.WNOHANG)
            if pid != 0:
                break
            if time.monotonic() > deadline:
                process.kill()
                os.wait4(process.pid, 0)
                process.returncode = -9
                pytest.fail(
                    f"tracechain verify ran longer than {COMMAND_TIMEOUT_S:.0f} s",
                    pytrace=False,
                )
            time.sleep(POLL_INTERVAL_S)
        duration = time.monotonic() - started
        returncode = os.waitstatus_to_exitcode(status)
        # Reaped here, not by Popen: tell it, so it does not wait again.
        process.returncode = returncode
        out.seek(0)
        err.seek(0)
        stdout = out.read().decode("utf-8", errors="replace")
        stderr = err.read().decode("utf-8", errors="replace")
    return CommandRun(
        returncode, stdout, stderr, max_rss_bytes(usage.ru_maxrss), duration
    )


def assert_command_ok(run: CommandRun, count: int, last_hash: str) -> None:
    assert run.stdout == (
        f"OK entries={count} last_seq={count} last_entry_hash={last_hash}\n"
    )
    assert run.stderr == ""
    assert run.returncode == 0


def test_tc32_verify_100000_entries_in_constant_memory(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    chain_check: ChainCheck,
    record_property: RecordProperty,
) -> None:
    reader = pg_tracechain.reader

    small_hash = fill(pg_admin, 1, SMALL, GENESIS_PREV_HASH)
    assert chain_check() == SMALL
    small_expected = Valid(SMALL, SMALL, small_hash)
    # Warm-up: first connection and first use of the type adapters stay out of the
    # measure at 10,000, so both measures see the same steady state.
    assert verify(reader.reveal()) == small_expected
    small_peak = traced_verify_peak(reader, small_expected)
    small_run = run_command(reader)
    assert_command_ok(small_run, SMALL, small_hash)

    large_hash = fill(pg_admin, SMALL + 1, LARGE - SMALL, small_hash)
    assert chain_check() == LARGE
    large_expected = Valid(LARGE, LARGE, large_hash)
    large_peak = traced_verify_peak(reader, large_expected)
    large_run = run_command(reader)

    record_property(DURATION_PROPERTY, round(large_run.duration, 3))
    record_property("verify_traced_peak_10000_bytes", small_peak)
    record_property("verify_traced_peak_100000_bytes", large_peak)
    record_property("verify_command_rss_10000_bytes", small_run.rss)
    record_property("verify_command_rss_100000_bytes", large_run.rss)
    print(
        f"TC-32: command at {LARGE} entries in {large_run.duration:.2f} s"
        f" (at {SMALL}: {small_run.duration:.2f} s); traced peak {small_peak} B ->"
        f" {large_peak} B; command peak RSS {small_run.rss} B -> {large_run.rss} B"
    )

    assert_command_ok(large_run, LARGE, large_hash)
    # (a) Python allocations of verify() do not grow with the log.
    assert large_peak < MAX_RATIO * small_peak, (
        f"(a) traced peak grew: {small_peak} B at {SMALL}, {large_peak} B at {LARGE}"
    )
    assert large_peak < MAX_TRACED_PEAK_BYTES, f"(a) traced peak {large_peak} B"
    # (b) the whole process, libpq included, does not grow with the log.
    assert large_run.rss < MAX_RATIO * small_run.rss, (
        f"(b) peak RSS grew: {small_run.rss} B at {SMALL}, {large_run.rss} B at {LARGE}"
    )
