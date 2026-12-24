"""Helpers shared by ``fake_agent.py`` and ``tamper.py`` (contract B8).

The two scripts read one variable, ``TRACECHAIN_EXAMPLE_DSN``: the connection string of
a superuser on a throwaway database named ``tracechain_test``. Deny by default: a
missing variable, a connection failure, a session that is not a superuser or another
database stops the script with exit code 2 before anything is changed. ``tamper.py``
forges a row, so it must never run on a journal that matters.

Errors are one line on stderr, ``ERROR <step>: <reason>``, as ``tracechain verify``
prints them. The reason never holds the connection string nor the driver text, which
can repeat parts of it: only the exception type name is kept (rule 7).

Exit codes of the scripts: the exit code of ``tracechain verify`` (0 valid, 1 anomaly),
or 2 for an error of the script or of ``verify``.
"""

import contextlib
import os
import secrets
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

__all__ = [
    "DATABASE",
    "DSN_VARIABLE",
    "EXIT_ERROR",
    "PROTECTION_TRIGGERS",
    "READER_LOGIN",
    "VERIFY_TIMEOUT_SECONDS",
    "WRITER_LOGIN",
    "AdminConnection",
    "admin_connection",
    "check_admin",
    "fail",
    "guarded",
    "recreate_login",
    "run_verify",
]

DSN_VARIABLE = "TRACECHAIN_EXAMPLE_DSN"
# The database of deploy/docker-compose.yml and of the CI: the only one the scripts use.
DATABASE = "tracechain_test"
# The tracechain_ prefix keeps the cleanup of the tests (every tracechain_* role) valid.
WRITER_LOGIN = "tracechain_example_writer"
READER_LOGIN = "tracechain_example_reader"
# The three triggers that refuse UPDATE, DELETE and TRUNCATE (D88).
PROTECTION_TRIGGERS = (
    "tracechain_entries_no_update",
    "tracechain_entries_no_delete",
    "tracechain_entries_no_truncate",
)
CONNECT_TIMEOUT_SECONDS = 10
VERIFY_TIMEOUT_SECONDS = 120
EXIT_ERROR = 2
_VERIFY_EXIT_CODES = frozenset({0, 1, 2})
_COMMAND_DSN_VARIABLE = "TRACECHAIN_DSN"

AdminConnection = psycopg.Connection[tuple[object, ...]]


def fail(step: str, reason: str) -> NoReturn:
    """Print ``ERROR <step>: <reason>`` on stderr and exit with code 2."""
    print(f"ERROR {step}: {reason}", file=sys.stderr)
    raise SystemExit(EXIT_ERROR)


def guarded(run: Callable[[], int]) -> int:
    """Run ``run`` and return its exit code; any unforeseen exception exits 2.

    Last resort (rule 3): a traceback could show a connection string or a demo
    password, and its exit code 1 would read as an anomaly. Only the exception type
    name is printed. Both streams are flushed before the code is returned; a failed
    write or flush exits 2, and a failure to print the error is swallowed.
    """
    unexpected = "Exception"
    try:
        code = run()
        sys.stdout.flush()
        sys.stderr.flush()
        return code
    except Exception as error:
        unexpected = type(error).__name__
    with contextlib.suppress(Exception):
        sys.stdout.flush()
    with contextlib.suppress(Exception):
        print(f"ERROR unexpected: {unexpected}", file=sys.stderr)
        sys.stderr.flush()
    return EXIT_ERROR


def _example_dsn() -> str:
    """The value of ``TRACECHAIN_EXAMPLE_DSN``, or exit 2 if missing or blank."""
    dsn = os.environ.get(DSN_VARIABLE)
    if dsn is None:
        fail("environment", f"{DSN_VARIABLE} is not set")
    if not dsn.strip():
        fail("environment", f"{DSN_VARIABLE} is empty")
    return dsn


def check_admin(conn: AdminConnection) -> None:
    """Exit 2 unless the session is a superuser on the database ``tracechain_test``."""
    failure: str | None = None
    try:
        row = conn.execute(
            "SELECT pg_catalog.current_setting('is_superuser'),"
            " pg_catalog.current_database()"
        ).fetchone()
    except Exception as error:
        failure = type(error).__name__
        row = None
    # Reported after the except block: no exception context reaches the exit.
    if failure is not None:
        fail("check", failure)
    if row is None or len(row) != 2:
        fail("check", "the session could not be read")
    is_superuser, database = row
    if is_superuser != "on":
        fail("check", f"{DSN_VARIABLE} must name a superuser")
    if database != DATABASE:
        fail(
            "check",
            f"{DSN_VARIABLE} must name the database {DATABASE}:"
            " the example changes the journal and forges a row",
        )


def admin_connection() -> AdminConnection:
    """Autocommit superuser connection to ``tracechain_test``, or exit 2."""
    dsn = _example_dsn()
    failure: str | None = None
    conn: AdminConnection | None = None
    try:
        conn = psycopg.connect(
            dsn, connect_timeout=CONNECT_TIMEOUT_SECONDS, autocommit=True
        )
    except Exception as error:
        # Any exception: a DSN holding a byte that is not UTF-8 raises
        # UnicodeEncodeError. The driver text may repeat the DSN: type name only.
        failure = type(error).__name__
    if failure is not None or conn is None:
        fail("connect", failure or "no connection")
    try:
        check_admin(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def _login_conninfo(conn: AdminConnection, user: str, password: str) -> str:
    """The example DSN with the parameters this connection really used.

    libpq also reads ``PG*`` variables: the host, address, port and database the
    superuser session used are written over the original string, so the login reaches
    the database the script wrote, whatever the environment of ``verify``.
    """
    info = conn.info
    effective: dict[str, str] = {
        "host": info.host,
        "port": str(info.port),
        "dbname": info.dbname,
    }
    hostaddr = info.hostaddr
    if hostaddr:
        effective["hostaddr"] = hostaddr
    failure: str | None = None
    try:
        return make_conninfo(_example_dsn(), **effective, user=user, password=password)
    except Exception as error:
        failure = type(error).__name__
    fail("login", failure or "connection string not built")


def recreate_login(conn: AdminConnection, name: str, member_of: str) -> str:
    """Drop the login role ``name`` if it exists, create it again; return its DSN.

    The new password is random and lives in the memory of the script only. Only the
    SCRAM verifier, computed by libpq, is sent: the password is never in a statement,
    the server log or ``pg_stat_activity``.
    """
    password = secrets.token_urlsafe(32)
    role = sql.Identifier(name)
    failure: str | None = None
    try:
        verifier = conn.pgconn.encrypt_password(
            password.encode("utf-8"), name.encode("utf-8"), b"scram-sha-256"
        )
        with conn.transaction():
            exists = conn.execute(
                "SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = %s", (name,)
            ).fetchone()
            if exists is not None:
                conn.execute(sql.SQL("DROP OWNED BY {}").format(role))
                conn.execute(sql.SQL("DROP ROLE {}").format(role))
            conn.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE {}").format(
                    role,
                    sql.Literal(verifier.decode("ascii")),
                    sql.Identifier(member_of),
                )
            )
    except Exception as error:
        failure = type(error).__name__
    if failure is not None:
        fail("login", failure)
    return _login_conninfo(conn, name, password)


def _command_path() -> Path:
    """The installed ``tracechain`` command next to the interpreter, or exit 2."""
    command = Path(sys.executable).parent / "tracechain"
    if not command.is_file() or not os.access(command, os.X_OK):
        fail("verify", "the tracechain command is not installed (run uv sync)")
    return command


def run_verify(conninfo: str) -> int:
    """Run ``tracechain verify`` with ``conninfo``; print its lines, return its code.

    The environment of the command holds only ``TRACECHAIN_DSN``, ``PATH`` and
    ``HOME``: no ``PG*`` variable reaches libpq. The DSN goes through the environment,
    never the command line (D106). Past 120 s, or with an exit code that is not 0, 1
    or 2, the script exits 2.
    """
    command = _command_path()
    environment = {
        name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ
    }
    environment[_COMMAND_DSN_VARIABLE] = conninfo
    failure: str | None = None
    completed: subprocess.CompletedProcess[str] | None = None
    try:
        # S603: the installed tracechain command with a fixed argument; the DSN goes
        # through the environment only.
        completed = subprocess.run(  # noqa: S603
            [str(command), "verify"],
            env=environment,
            capture_output=True,
            text=True,
            timeout=VERIFY_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        failure = f"tracechain verify ran longer than {VERIFY_TIMEOUT_SECONDS} s"
    except Exception as error:
        failure = type(error).__name__
    if failure is not None or completed is None:
        fail("verify", failure or "no result")
    sys.stdout.write(completed.stdout)
    sys.stderr.write(completed.stderr)
    if completed.returncode not in _VERIFY_EXIT_CODES:
        fail("verify", "tracechain verify ended with an unexpected exit code")
    return completed.returncode
