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
    at 10,000. The command is spawned by ``rss_launcher.py``, itself started by the
    test: on Linux ``ru_maxrss`` keeps the peak of the image a process had before
    ``execve``, so a command spawned by the test process would carry the memory of
    the test process, which grows with the rows it wrote.

The duration of the command at 100,000 goes to the test report (``record_property``)
and to a line of the terminal summary (hook in conftest.py). All values are fictional.
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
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
JsonLine = Callable[[str, dict[str, object] | None], dict[str, object]]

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
LAUNCHER = Path(__file__).with_name("rss_launcher.py")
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


def parse_launcher_result(raw: bytes) -> tuple[int, int, float]:
    """Wait status, raw ``ru_maxrss`` and duration from the line of the launcher.

    Anything but one ASCII line of three well-formed values in range fails the test.
    """
    try:
        text = raw.decode("ascii")
        fields = text.split(" ")
        if not text.endswith("\n") or text.count("\n") != 1 or len(fields) != 3:
            raise ValueError
        status = int(fields[0])
        ru_maxrss = int(fields[1])
        duration = float(fields[2])
    except ValueError:
        pytest.fail(
            f"the RSS launcher wrote a malformed result ({len(raw)} bytes)",
            pytrace=False,
        )
    if ru_maxrss <= 0 or not 0.0 <= duration <= COMMAND_TIMEOUT_S:
        pytest.fail(
            f"the RSS launcher wrote values out of range: ru_maxrss {ru_maxrss},"
            f" duration {duration!r}",
            pytrace=False,
        )
    return status, ru_maxrss, duration


def launch(argv: list[str], environment: dict[str, str]) -> CommandRun:
    """Run ``argv`` through ``rss_launcher.py``: code, output, peak RSS, duration.

    The launcher is a fresh interpreter (``-I -S``) that spawns the command and reaps
    it with ``os.wait4``; the test process never is the parent of the command, so its
    own memory stays out of ``ru_maxrss`` (module docstring, review.md R9). Output
    goes to temporary files, so no pipe can fill up and block the command. A run
    longer than 120 s is killed with its process group and fails the test; so does a
    launcher that fails or writes no well-formed result.
    """
    if not LAUNCHER.is_file():
        pytest.fail(f"the RSS launcher {LAUNCHER.name} is missing", pytrace=False)
    with (
        tempfile.TemporaryDirectory() as workdir,
        tempfile.TemporaryFile() as out,
        tempfile.TemporaryFile() as err,
    ):
        result_path = Path(workdir) / "result"
        # S603: the interpreter of the tests, the launcher of this folder, a path of
        # a fresh temporary folder and a command chosen by this file; a DSN goes
        # through the environment only.
        launcher = subprocess.Popen(  # noqa: S603
            [sys.executable, "-I", "-S", str(LAUNCHER), str(result_path), *argv],
            env=environment,
            stdout=out,
            stderr=err,
            start_new_session=True,
        )
        try:
            launcher_code = launcher.wait(timeout=COMMAND_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            os.killpg(launcher.pid, signal.SIGKILL)
            launcher.wait()
            pytest.fail(
                f"the command ran longer than {COMMAND_TIMEOUT_S:.0f} s",
                pytrace=False,
            )
        if launcher_code != 0:
            pytest.fail(
                f"the RSS launcher exited {launcher_code}: no measure", pytrace=False
            )
        if not result_path.is_file():
            pytest.fail("the RSS launcher wrote no result", pytrace=False)
        status, ru_maxrss, duration = parse_launcher_result(result_path.read_bytes())
        out.seek(0)
        err.seek(0)
        stdout = out.read().decode("utf-8", errors="replace")
        stderr = err.read().decode("utf-8", errors="replace")
    return CommandRun(
        os.waitstatus_to_exitcode(status),
        stdout,
        stderr,
        max_rss_bytes(ru_maxrss),
        duration,
    )


def run_command(dsn: Dsn) -> CommandRun:
    """Run ``tracechain verify`` through the launcher for its peak RSS.

    Same environment as the ``run_verify`` fixture: ``TRACECHAIN_DSN``, ``PATH`` and
    ``HOME`` only.
    """
    command = _command_path()
    environment = {
        name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ
    }
    environment["TRACECHAIN_DSN"] = dsn.reveal()
    return launch([str(command), "verify"], environment)


def assert_command_ok(
    json_line: JsonLine, run: CommandRun, count: int, last_hash: str
) -> None:
    json_line(
        run.stdout,
        {
            "result": "ok",
            "entries": count,
            "last_seq": count,
            "last_entry_hash": last_hash,
        },
    )
    assert run.stderr == ""
    assert run.returncode == 0


def test_tc32_verify_100000_entries_in_constant_memory(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    chain_check: ChainCheck,
    record_property: RecordProperty,
    json_line: JsonLine,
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
    assert_command_ok(json_line, small_run, SMALL, small_hash)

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

    assert_command_ok(json_line, large_run, LARGE, large_hash)
    # (a) Python allocations of verify() do not grow with the log.
    assert large_peak < MAX_RATIO * small_peak, (
        f"(a) traced peak grew: {small_peak} B at {SMALL}, {large_peak} B at {LARGE}"
    )
    assert large_peak < MAX_TRACED_PEAK_BYTES, f"(a) traced peak {large_peak} B"
    # (b) the whole process, libpq included, does not grow with the log.
    assert large_run.rss < MAX_RATIO * small_run.rss, (
        f"(b) peak RSS grew: {small_run.rss} B at {SMALL}, {large_run.rss} B at {LARGE}"
    )


# The launcher itself (review.md R9).

PARENT_BALLAST_BYTES = 256 * 1024 * 1024
MAX_SMALL_COMMAND_RSS_BYTES = 64 * 1024 * 1024


def test_launcher_measure_leaves_out_the_memory_of_the_test_process() -> None:
    """The CI failure of TC-32 (b): a command spawned by a large process.

    The test process holds 256 MiB written page by page, then measures a bare
    interpreter through the launcher: the figure stays far below the ballast. Spawned
    from the test process itself, the Linux figure would include the ballast.
    """
    ballast = b"\x01" * PARENT_BALLAST_BYTES
    run = launch([sys.executable, "-I", "-S", "-c", "pass"], {})
    assert ballast[-1] == 1
    assert (run.returncode, run.stdout, run.stderr) == (0, "", "")
    assert 0 < run.rss < MAX_SMALL_COMMAND_RSS_BYTES, f"peak RSS {run.rss} B"


def test_launcher_reports_the_exit_code_of_the_command() -> None:
    run = launch([sys.executable, "-I", "-S", "-c", "raise SystemExit(3)"], {})
    assert (run.returncode, run.stdout, run.stderr) == (3, "", "")


def test_launcher_without_a_command_writes_no_result(tmp_path: Path) -> None:
    result_path = tmp_path / "result"
    # S603: the interpreter of the tests and the launcher of this folder.
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-I", "-S", str(LAUNCHER), str(result_path)],
        capture_output=True,
        check=False,
        env={},
    )
    assert done.returncode == 2
    assert done.stderr == b"usage: rss_launcher.py RESULT COMMAND [ARG...]\n"
    assert not result_path.exists()


def test_launcher_never_overwrites_a_result(tmp_path: Path) -> None:
    result_path = tmp_path / "result"
    result_path.write_bytes(b"0 1 0.5\n")
    # S603: the interpreter of the tests and the launcher of this folder.
    done = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-I",
            "-S",
            str(LAUNCHER),
            str(result_path),
            sys.executable,
            "-I",
            "-S",
            "-c",
            "pass",
        ],
        capture_output=True,
        check=False,
        env={},
    )
    assert done.returncode != 0
    assert b"FileExistsError" in done.stderr
    assert result_path.read_bytes() == b"0 1 0.5\n"


def test_launcher_result_well_formed_is_read() -> None:
    assert parse_launcher_result(b"768 4096 3.25\n") == (768, 4096, 3.25)


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"\n",
        b"0 4096 3.25",
        b"0 4096\n",
        b"0 4096 3.25 1\n",
        b"0  4096 3.25\n",
        b"0 4096 3.25\n0 4096 3.25\n",
        b"zero 4096 3.25\n",
        b"0 4096.0 3.25\n",
        b"0 4096 soon\n",
        b"0 4096 3.25\xff\n",
        b"0 0 3.25\n",
        b"0 -4096 3.25\n",
        b"0 4096 -0.5\n",
        b"0 4096 nan\n",
        b"0 4096 inf\n",
        b"0 4096 121.0\n",
    ],
)
def test_launcher_result_malformed_or_out_of_range_fails(raw: bytes) -> None:
    with pytest.raises(pytest.fail.Exception, match="the RSS launcher wrote"):
        parse_launcher_result(raw)
