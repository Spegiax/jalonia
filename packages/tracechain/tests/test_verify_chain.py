"""In-process ``verify()`` against the real PostgreSQL (s04, ST1; contract B7, D107).

Each test asserts the result of ``verify()`` run with the reader login (D107); the exit
codes of the command are tested with the command itself. All values are fictional.
"""

import secrets
import socket
from collections.abc import Callable
from typing import Protocol

import pytest
from jalonia.tracechain import Entry, Journal
from jalonia.tracechain._verify import Anomaly, Valid, VerifyError, verify
from psycopg import Connection, sql
from psycopg.conninfo import make_conninfo

PgConnection = Connection[tuple[object, ...]]
ChainCheck = Callable[[], int]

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


# Helpers.


def append_entries(journal: Journal, n: int) -> list[Entry]:
    return [
        journal.append(
            trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
            span_id=f"{index:016x}",
            parent_span_id=None,
            actor="agent:support",
            action="tool.requested",
            status="ok",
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
