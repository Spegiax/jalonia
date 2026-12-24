"""The ``tracechain`` command (contract B7; decisions D106, D107).

``tracechain verify`` takes no option in V1. It reads the connection string from the
environment variable ``TRACECHAIN_DSN`` only (D106), runs ``verify``, prints one line.

| Result | Stream | Line | Exit code |
| --- | --- | --- | --- |
| Valid log | stdout | ``OK entries=<n> last_seq=<seq> last_entry_hash=<hash>`` | 0 |
| Empty log | stdout | ``OK entries=0`` | 0 |
| Anomaly | stdout | ``ANOMALY type=<type> seq=<seq or -> expected=<e> found=<f>`` | 1 |
| Execution error | stderr | ``ERROR <step>: <reason>`` | 2 |

Exit code 0 means a valid log and nothing else (rule 3): a usage error, a missing
variable, any ``VerifyError`` and any exception not foreseen exit 2. No line ever holds
the connection string, a driver message or an argument given on the command line: an
argument may hold a password typed by mistake, so a usage error prints a fixed message
and never repeats what was given. Every line is reduced to printable ASCII, so nothing
printed can drive a terminal.

Output is flushed before the exit code is returned: a line that cannot be written
(closed pipe, full disk) exits 2, never 0 or 1, and so does a missing ``sys.stdout``
or ``sys.stderr``.

There is no ``-h`` or ``--help``: with them ``tracechain verify --help`` would exit 0
without checking anything.
"""

import argparse
import contextlib
import os
import sys
from typing import NoReturn

from jalonia.tracechain._verify import Anomaly, Valid, VerifyError, verify

__all__ = [
    "DSN_VARIABLE",
    "EXIT_ANOMALY",
    "EXIT_ERROR",
    "EXIT_VALID",
    "main",
]

DSN_VARIABLE = "TRACECHAIN_DSN"
EXIT_VALID = 0
EXIT_ANOMALY = 1
EXIT_ERROR = 2

_PROGRAM = "tracechain"
_USAGE = "usage: tracechain verify"


class _UsageError(Exception):
    """Raised by the parser instead of printing what was given and exiting."""


class _Parser(argparse.ArgumentParser):
    """``ArgumentParser`` whose errors never print the arguments nor exit."""

    def error(self, message: str) -> NoReturn:
        # The message of argparse repeats the arguments (unknown option, invalid
        # choice): it is dropped, only the fixed usage is printed by main.
        raise _UsageError


def _parser() -> _Parser:
    parser = _Parser(
        prog=_PROGRAM,
        add_help=False,
        allow_abbrev=False,
        exit_on_error=False,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("verify", add_help=False, allow_abbrev=False)
    return parser


def _printable(text: str) -> str:
    """``text`` with every character outside printable ASCII escaped."""
    return "".join(
        char if " " <= char <= "~" else char.encode("unicode_escape").decode("ascii")
        for char in text
    )


def _valid_line(result: Valid) -> str | None:
    """The OK line, or ``None`` when the result is not self-consistent."""
    count, last_seq, last_hash = result.count, result.last_seq, result.last_hash
    if type(count) is not int or count < 0:
        return None
    if count == 0:
        if last_seq is not None or last_hash is not None:
            return None
        return "OK entries=0"
    if type(last_seq) is not int or type(last_hash) is not str:
        return None
    return f"OK entries={count} last_seq={last_seq} last_entry_hash={last_hash}"


def _anomaly_line(result: Anomaly) -> str:
    seq = "-" if result.seq is None else str(result.seq)
    return (
        f"ANOMALY type={result.type} seq={seq}"
        f" expected={result.expected} found={result.found}"
    )


def _error(step: str, reason: str) -> int:
    print(_printable(f"ERROR {step}: {reason}"), file=sys.stderr)
    return EXIT_ERROR


def _run(argv: list[str] | None) -> int:
    try:
        arguments = _parser().parse_args(argv)
    except _UsageError, argparse.ArgumentError:
        arguments = None
    if arguments is None or arguments.command != "verify":
        return _error("arguments", _USAGE)

    conninfo = os.environ.get(DSN_VARIABLE)
    if conninfo is None:
        return _error("environment", f"{DSN_VARIABLE} is not set")
    if not conninfo.strip():
        return _error("environment", f"{DSN_VARIABLE} is empty")

    failure: tuple[str, str] | None = None
    try:
        result = verify(conninfo)
    except VerifyError as error:
        # step and detail never hold the conninfo nor the driver text (_verify.py).
        failure = (error.step, error.detail)
    # Printed after the except block, as in _verify.py.
    if failure is not None:
        return _error(*failure)

    if isinstance(result, Anomaly):
        print(_printable(_anomaly_line(result)))
        return EXIT_ANOMALY
    # Anything that is not an Anomaly must be a self-consistent Valid; an object of
    # another type fails on its attributes and ends in the last resort of main.
    line = _valid_line(result)
    if line is None:
        return _error("result", "inconsistent valid result")
    print(_printable(line))
    return EXIT_VALID


def _discard(stream: object) -> None:
    """Point the file descriptor of ``stream`` to ``os.devnull``, if it has one.

    After a failed write or flush, what is left in the buffer of the stream would be
    flushed again when the interpreter exits, fail again, and turn the exit code into
    120. Writing it to ``os.devnull`` instead lets the exit code stay 2.
    """
    with contextlib.suppress(Exception):
        fileno = getattr(stream, "fileno", None)
        if callable(fileno):
            descriptor = fileno()
            if type(descriptor) is int:
                null = os.open(os.devnull, os.O_WRONLY)
                try:
                    os.dup2(null, descriptor)
                finally:
                    os.close(null)


def main(argv: list[str] | None = None) -> int:
    """Entry point of the ``tracechain`` command; returns the exit code.

    ``argv`` defaults to ``sys.argv[1:]``. The console script passes the returned code
    to ``sys.exit``. Without ``sys.stdout`` or ``sys.stderr`` (``None``, as under
    ``pythonw``), nothing can be reported: exit 2. Both streams are flushed before the
    code is returned; a failed write or flush exits 2, whatever the result.
    """
    if sys.stdout is None or sys.stderr is None:
        return EXIT_ERROR
    unexpected = "Exception"
    try:
        code = _run(argv)
        sys.stdout.flush()
        sys.stderr.flush()
        return code
    except Exception as error:
        # Last resort (rule 3): never 0. Only the type name is kept, the message may
        # repeat the conninfo.
        unexpected = type(error).__name__
    # A stdout that still cannot be flushed holds a line that did not reach it.
    try:
        sys.stdout.flush()
    except Exception:
        _discard(sys.stdout)
    # A failure to print the error must not turn into a traceback, whose exit code 1
    # would read as an anomaly.
    try:
        _error("unexpected", unexpected)
        sys.stderr.flush()
    except Exception:
        _discard(sys.stderr)
    return EXIT_ERROR
