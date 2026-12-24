"""Core of ``tracechain verify`` (contract B7; decisions D88, D106, D107, D108).

Private module: the contract has no verification API (D35), so nothing here is
re-exported from ``jalonia.tracechain``. The command (``_cli.py``) is the only public
interface.

``verify(conninfo)`` runs in one connection and one transaction:

1. ``SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY`` as the first
   statement, then, by ``set_config`` with ``is_local``,
   ``search_path = pg_catalog, pg_temp`` and ``lock_timeout``; the four values are read
   back and checked. The chain and the catalogue queries see one snapshot, and the
   session cannot write;
2. session role check (D107): neither the session user nor the current user is a
   superuser, and on ``tracechain.tracechain_entries`` the current user has ``SELECT``
   and none of the other table privileges, column-level grants and grants received
   through role membership or ``PUBLIC`` included;
3. protection check (D88, D108), ``_check_protections``;
4. chain check: every entry read in ``seq`` order through a server-side cursor, in
   batches of ``FETCH_SIZE`` rows, and checked by ``check_rows``. Only the previous
   ``seq``, the previous ``entry_hash`` and the count are kept, so memory does not grow
   with the log.

Results. ``Valid`` for an intact log (an empty log is valid), ``Anomaly`` for the first
anomaly found. Only integers and hashes are ever put in an ``Anomaly``, never a field
value of an entry (rule 2): a found ``prev_hash`` or ``entry_hash`` that is not of the
form ``sha256:`` + 64 lowercase hexadecimal digits is given as ``not a hash (length
<n>)``, so a name or a terminal escape sequence written in a tampered row is never
shown.

Errors. Any failure to run the check (connection, settings, session role, driver error)
raises ``VerifyError`` naming the step and the exception type or the reason, never the
conninfo nor the driver text, which can repeat parts of it. The error is raised after
the ``except`` block has ended, so ``__cause__`` and ``__context__`` are both ``None``.
The connection is always closed without commit.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

import psycopg
from jalonia.tracechain._canonical import CanonicalFormError
from jalonia.tracechain._entry import (
    FORMAT_VERSION,
    GENESIS_PREV_HASH,
    HASHED_FIELDS,
    compute_entry_hash,
)

__all__ = [
    "CHAIN_COLUMNS",
    "CONNECT_TIMEOUT_S",
    "FETCH_SIZE",
    "LOCK_TIMEOUT_MS",
    "Anomaly",
    "AnomalyType",
    "Valid",
    "VerifyError",
    "VerifyResult",
    "check_rows",
    "verify",
]

CONNECT_TIMEOUT_S = 10
"""``connect_timeout`` of the connection, in seconds."""

LOCK_TIMEOUT_MS = 10_000
"""``lock_timeout`` of the transaction, in milliseconds."""

FETCH_SIZE = 1000
"""Rows fetched from the server-side cursor at a time."""

CHAIN_COLUMNS: tuple[str, ...] = (*HASHED_FIELDS, "entry_hash")
"""The 14 columns of a row given to ``check_rows``, in this order."""

AnomalyType = Literal[
    "PROTECTION_MISSING",
    "UNKNOWN_FORMAT",
    "SEQ_GAP",
    "BROKEN_LINK",
    "HASH_MISMATCH",
]
"""The five anomaly types of B7."""

_HASH = re.compile(r"sha256:[0-9a-f]{64}", re.ASCII)

_CURSOR_NAME = "tracechain_verify_chain"

# First statement of the transaction: psycopg sends BEGIN just before it.
_SET_TRANSACTION = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
# set_config with is_local true is SET LOCAL, with the value as a query parameter.
_CONFIGURE = (
    "SELECT pg_catalog.set_config('search_path', 'pg_catalog, pg_temp', true),"
    " pg_catalog.set_config('lock_timeout', %s, true)"
)
# Read back in a separate statement; pg_settings gives lock_timeout in milliseconds.
_READ_SETTINGS = (
    "SELECT pg_catalog.current_setting('search_path'),"
    " (SELECT s.setting FROM pg_catalog.pg_settings AS s"
    " WHERE s.name = 'lock_timeout'),"
    " pg_catalog.current_setting('transaction_isolation'),"
    " pg_catalog.current_setting('transaction_read_only')"
)

# Session role (D107). SESSION_USER and CURRENT_USER are both checked: a role default
# such as ALTER ROLE ... SET role can make them differ.
_READ_SESSION = (
    "SELECT pg_catalog.current_setting('is_superuser'),"
    " (SELECT r.rolsuper FROM pg_catalog.pg_roles AS r"
    " WHERE r.rolname = SESSION_USER),"
    " (SELECT r.rolsuper FROM pg_catalog.pg_roles AS r"
    " WHERE r.rolname = CURRENT_USER),"
    " pg_catalog.current_setting('server_version_num'),"
    " pg_catalog.to_regclass('tracechain.tracechain_entries') IS NOT NULL"
)
# Privileges of the current user, membership and PUBLIC included.
# has_any_column_privilege is true for a table-level grant or a grant on any column; it
# is used for the four privileges that exist on columns. SELECT is required at table
# level.
_PRIVILEGES = (
    "SELECT pg_catalog.has_table_privilege('tracechain.tracechain_entries', 'SELECT'),"
    " pg_catalog.has_any_column_privilege('tracechain.tracechain_entries', 'INSERT'),"
    " pg_catalog.has_any_column_privilege('tracechain.tracechain_entries', 'UPDATE'),"
    " pg_catalog.has_any_column_privilege("
    "'tracechain.tracechain_entries', 'REFERENCES'),"
    " pg_catalog.has_table_privilege('tracechain.tracechain_entries', 'DELETE'),"
    " pg_catalog.has_table_privilege('tracechain.tracechain_entries', 'TRUNCATE'),"
    " pg_catalog.has_table_privilege('tracechain.tracechain_entries', 'TRIGGER')"
)
_FORBIDDEN_PRIVILEGES = (
    "INSERT",
    "UPDATE",
    "REFERENCES",
    "DELETE",
    "TRUNCATE",
    "TRIGGER",
)
# MAINTAIN exists from PostgreSQL 17; on 16 has_table_privilege refuses the name.
_MAINTAIN_FROM_VERSION = 170000
_PRIVILEGE_MAINTAIN = (
    "SELECT pg_catalog.has_table_privilege('tracechain.tracechain_entries', 'MAINTAIN')"
)

_CHAIN_QUERY = (
    "SELECT format_version, seq, ts, trace_id, span_id, parent_span_id, actor, action,"
    " status, error_code, duration_ms, attrs, prev_hash, entry_hash"
    " FROM ONLY tracechain.tracechain_entries ORDER BY seq"
)

_Connection = psycopg.Connection[tuple[object, ...]]
_Cursor = psycopg.Cursor[tuple[object, ...]]


class VerifyError(Exception):
    """``verify`` could not run to its end (exit code 2 of B7).

    ``step`` names the step that failed (``connect``, ``configure``, ``role_check``,
    ``protections``, ``read_chain``); ``detail`` gives the exception type or the
    reason. Neither ever holds the conninfo, the driver text or a field value.
    """

    step: str
    detail: str

    def __init__(self, step: str, detail: str) -> None:
        super().__init__(f"verify failed: step {step}, {detail}")
        self.step = step
        self.detail = detail

    def __reduce__(self) -> tuple[type[VerifyError], tuple[str, str]]:
        return (type(self), (self.step, self.detail))


@dataclass(frozen=True, slots=True)
class Valid:
    """The log is intact. ``last_seq`` and ``last_hash`` are ``None`` when empty."""

    count: int
    last_seq: int | None
    last_hash: str | None


@dataclass(frozen=True, slots=True)
class Anomaly:
    """The first anomaly found (B7).

    ``seq`` is the ``seq`` of the row, ``None`` when it is not an integer or for an
    anomaly that is not about a row. ``expected`` and ``found`` hold integers, hashes
    or a fixed description, never a field value of an entry.
    """

    type: AnomalyType
    seq: int | None
    expected: str
    found: str


type VerifyResult = Valid | Anomaly


@dataclass(frozen=True, slots=True)
class _Failure:
    """What the transaction recorded about a failure: no exception, no driver text."""

    step: str
    detail: str


def _int_text(value: object) -> str:
    """An exact ``int`` as text; anything else (``True`` included) described by type."""
    if type(value) is int:
        return str(value)
    return f"not an integer (type {type(value).__name__})"


def _hash_text(value: object) -> str:
    """A well-formed hash as is; anything else described, never printed."""
    if type(value) is str:
        if _HASH.fullmatch(value) is not None:
            return value
        return f"not a hash (length {len(value)})"
    return f"not a hash (type {type(value).__name__})"


def check_rows(rows: Iterable[Sequence[object]]) -> Valid | Anomaly:
    """Check a chain given as rows of the 14 ``CHAIN_COLUMNS``, in ``seq`` order.

    Each row is checked in the order of B7 and the first anomaly is returned:

    1. ``format_version`` is exactly the ``int`` 1, else ``UNKNOWN_FORMAT``;
    2. ``seq`` is exactly an ``int`` equal to the previous ``seq`` + 1 (1 for the
       first), else ``SEQ_GAP``;
    3. ``prev_hash`` equals the previous ``entry_hash`` (``GENESIS_PREV_HASH`` for the
       first), else ``BROKEN_LINK``;
    4. ``compute_entry_hash`` over the 13 hashed fields equals the stored
       ``entry_hash``, else ``HASH_MISMATCH``; a row that cannot be hashed is a
       ``HASH_MISMATCH`` whose expected value is ``not computable (rule <rule>)``.

    Type checks are exact, so ``True`` is never taken for 1. Only the previous ``seq``,
    the previous ``entry_hash`` and the count are kept. A row that does not have 14
    columns raises ``VerifyError`` (step ``read_chain``): it is not a row of the log.
    """
    count = 0
    previous_seq = 0
    previous_hash = GENESIS_PREV_HASH
    for row in rows:
        if len(row) != len(CHAIN_COLUMNS):
            raise VerifyError(
                "read_chain", f"row has {len(row)} columns, expected 14"
            ) from None
        format_version = row[0]
        seq = row[1]
        prev_hash = row[12]
        entry_hash = row[13]
        row_seq = seq if type(seq) is int else None

        if type(format_version) is not int or format_version != FORMAT_VERSION:
            return Anomaly(
                "UNKNOWN_FORMAT",
                row_seq,
                str(FORMAT_VERSION),
                _int_text(format_version),
            )
        expected_seq = previous_seq + 1
        if type(seq) is not int or seq != expected_seq:
            return Anomaly("SEQ_GAP", row_seq, str(expected_seq), _int_text(seq))
        if type(prev_hash) is not str or prev_hash != previous_hash:
            return Anomaly("BROKEN_LINK", seq, previous_hash, _hash_text(prev_hash))
        fields = dict(zip(HASHED_FIELDS, row[:13], strict=True))
        try:
            recomputed = compute_entry_hash(fields)
        except CanonicalFormError as error:
            rule = error.rule
        else:
            rule = ""
        if rule:
            return Anomaly(
                "HASH_MISMATCH",
                seq,
                f"not computable (rule {rule})",
                _hash_text(entry_hash),
            )
        if type(entry_hash) is not str or entry_hash != recomputed:
            return Anomaly("HASH_MISMATCH", seq, recomputed, _hash_text(entry_hash))

        count += 1
        previous_seq = seq
        previous_hash = entry_hash
    if count == 0:
        return Valid(0, None, None)
    return Valid(count, previous_seq, previous_hash)


def _check_session_role(conn: _Connection) -> str | None:
    """Return why the session role is refused (D107), or ``None`` if it is accepted.

    When the table does not exist no privilege can be held on it: the privilege part is
    skipped and the missing table is left to the protection check.
    """
    session = conn.execute(_READ_SESSION).fetchone()
    if session is None or len(session) != 5:
        return "session role not readable"
    is_superuser, session_super, current_super, version, table_exists = session
    if (
        is_superuser != "off"
        or session_super is not False
        or current_super is not False
    ):
        return "the session role is not a read-only role (superuser)"
    if type(version) is not str or not version.isascii() or not version.isdigit():
        return "server version not readable"
    if table_exists is not True:
        return None if table_exists is False else "table existence not readable"

    privileges = conn.execute(_PRIVILEGES).fetchone()
    if privileges is None or len(privileges) != 1 + len(_FORBIDDEN_PRIVILEGES):
        return "privileges not readable"
    held = list(privileges)
    names = ["SELECT", *_FORBIDDEN_PRIVILEGES]
    if int(version) >= _MAINTAIN_FROM_VERSION:
        maintain = conn.execute(_PRIVILEGE_MAINTAIN).fetchone()
        if maintain is None or len(maintain) != 1:
            return "privileges not readable"
        held.append(maintain[0])
        names.append("MAINTAIN")
    if any(type(value) is not bool for value in held):
        return "privileges not readable"
    if held[0] is not True:
        return "the session role is not a read-only role (no SELECT)"
    extra = [name for name, value in zip(names[1:], held[1:], strict=True) if value]
    if extra:
        return f"the session role is not a read-only role (has {', '.join(extra)})"
    return None


def _check_protections(cur: _Cursor) -> Anomaly | None:
    """Check the protections of the log through the catalogue (B7, D88, D108).

    Returns the first missing protection as a ``PROTECTION_MISSING`` anomaly, or
    ``None`` when every protection is in place. The checks themselves are added by
    subtask ST2 of s04 (plan of s04, "Protection check"); until then this function
    checks nothing and returns ``None``.
    """
    return None


def _run(conninfo: str) -> Valid | Anomaly | _Failure:
    """Run the whole check. Never raises an ``Exception``: failures are returned."""
    step = "connect"
    conn: _Connection | None = None
    try:
        conn = psycopg.connect(
            conninfo, connect_timeout=CONNECT_TIMEOUT_S, autocommit=False
        )

        step = "configure"
        conn.execute(_SET_TRANSACTION)
        conn.execute(_CONFIGURE, (str(LOCK_TIMEOUT_MS),))
        settings = conn.execute(_READ_SETTINGS).fetchone()
        if settings != (
            "pg_catalog, pg_temp",
            str(LOCK_TIMEOUT_MS),
            "repeatable read",
            "on",
        ):
            return _Failure(step, "session settings not applied")

        step = "role_check"
        refusal = _check_session_role(conn)
        if refusal is not None:
            return _Failure(step, refusal)

        step = "protections"
        with conn.cursor() as cur:
            missing = _check_protections(cur)
        if missing is not None:
            return missing

        step = "read_chain"
        with conn.cursor(name=_CURSOR_NAME, scrollable=False, withhold=False) as chain:
            chain.itersize = FETCH_SIZE
            chain.execute(_CHAIN_QUERY)
            return check_rows(chain)
    except VerifyError as error:
        return _Failure(error.step, error.detail)
    except Exception as error:
        # Only the type name is kept: the driver text may repeat the conninfo.
        return _Failure(step, type(error).__name__)
    finally:
        if conn is not None:
            conn.close()


def verify(conninfo: str) -> Valid | Anomaly:
    """Verify the log in the database named by ``conninfo`` (contract B7).

    ``conninfo`` is a libpq connection string or URI, of a login that is a member of
    ``tracechain_reader`` (D107). Returns ``Valid`` or the first ``Anomaly``; raises
    ``VerifyError`` if the check could not run to its end, ``TypeError`` if
    ``conninfo`` is not an exact ``str``.
    """
    if type(conninfo) is not str:
        raise TypeError("conninfo must be a str") from None
    outcome = _run(conninfo)
    if isinstance(outcome, _Failure):
        # Raised here, outside any except block: no __cause__, no __context__.
        raise VerifyError(outcome.step, outcome.detail)
    return outcome
