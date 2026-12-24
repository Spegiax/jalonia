"""Core of ``tracechain verify`` (contract B7; decisions D88, D106, D107, D108).

Private module: the contract has no verification API (D35), so nothing here is
re-exported from ``jalonia.tracechain``. The command (``_cli.py``) is the only public
interface.

``verify(conninfo)`` runs in one connection and one transaction:

1. ``SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY`` as the first
   statement, then ``SET LOCAL`` of ``search_path = pg_catalog, pg_temp``,
   ``lock_timeout`` and ``statement_timeout``, then
   ``LOCK TABLE tracechain.tracechain_entries IN ACCESS SHARE MODE``. None of these
   statements takes the snapshot, so the snapshot starts after the lock is granted:
   a transaction holding a conflicting lock (``DROP TABLE``, most ``ALTER TABLE``
   forms) has ended, and the table cannot be dropped or rewritten during the run. A
   missing table or schema, or a relation LOCK refuses (a sequence, an index), at the
   lock is a ``PROTECTION_MISSING`` for the table. A
   role without any privilege on the table cannot take the lock: it is rolled back to
   a savepoint, the protections are still checked, and step 3 refuses the role, so the
   chain is never read without the lock. The settings and ``server_version_num`` are
   then read back in one query, the first that takes the snapshot. The chain and the
   catalogue queries see one snapshot, and the session cannot write;
2. protection check (D88, D108), ``_check_protections``, first as B7 says: a missing
   protection is reported whatever the session role;
3. session role check (D107), after the protections and before the chain: neither
   the session user nor the current user is a superuser; on
   ``tracechain.tracechain_entries`` the current user has ``SELECT`` and none of the
   other table privileges, column-level grants and grants received through role
   membership or ``PUBLIC`` included; and no role the session user is a member of
   (``pg_has_role`` with ``MEMBER``: with or without ``INHERIT`` or ``SET``) is a
   superuser or holds a privilege other than ``SELECT`` on the table;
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

Connection. ``connect_timeout``, TCP keepalives and ``tcp_user_timeout`` are passed as
connection parameters, so a server that stops answering ends the run with an error
instead of a wait without end.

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
from jalonia.tracechain._schema import schema_sql
from psycopg.conninfo import make_conninfo

__all__ = [
    "CHAIN_COLUMNS",
    "CONNECTION_PARAMETERS",
    "CONNECT_TIMEOUT_S",
    "FETCH_SIZE",
    "LOCK_TIMEOUT_MS",
    "STATEMENT_TIMEOUT_MS",
    "Anomaly",
    "AnomalyType",
    "Valid",
    "VerifyError",
    "VerifyResult",
    "check_rows",
    "expected_function_body",
    "verify",
]

CONNECT_TIMEOUT_S = 10
"""``connect_timeout`` of the connection, in seconds."""

LOCK_TIMEOUT_MS = 10_000
"""``lock_timeout`` of the transaction, in milliseconds."""

STATEMENT_TIMEOUT_MS = 60_000
"""``statement_timeout`` of the transaction, in milliseconds."""

CONNECTION_PARAMETERS: dict[str, int] = {
    "connect_timeout": CONNECT_TIMEOUT_S,
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
    "tcp_user_timeout": 60_000,
}
"""libpq parameters given to ``psycopg.connect``; they prevail over the conninfo."""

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
# SET LOCAL, LOCK TABLE and SET TRANSACTION take no snapshot (a SELECT would): the
# snapshot of the transaction starts after the lock. The values are fixed literals,
# equal to LOCK_TIMEOUT_MS and STATEMENT_TIMEOUT_MS; the read back checks them.
_SET_LOCAL = (
    "SET LOCAL search_path = pg_catalog, pg_temp",
    "SET LOCAL lock_timeout = 10000",
    "SET LOCAL statement_timeout = 60000",
)
_LOCK = "LOCK TABLE tracechain.tracechain_entries IN ACCESS SHARE MODE"
# Neither takes a snapshot either. Used only when the lock is refused for lack of
# privilege, so the protection check can still run.
_SAVEPOINT = "SAVEPOINT tracechain_verify_lock"
_ROLLBACK_TO_SAVEPOINT = "ROLLBACK TO SAVEPOINT tracechain_verify_lock"
# Read back after the lock; pg_settings gives both timeouts in milliseconds.
_READ_SETTINGS = (
    "SELECT pg_catalog.current_setting('search_path'),"
    " (SELECT s.setting FROM pg_catalog.pg_settings AS s"
    " WHERE s.name = 'lock_timeout'),"
    " (SELECT s.setting FROM pg_catalog.pg_settings AS s"
    " WHERE s.name = 'statement_timeout'),"
    " pg_catalog.current_setting('transaction_isolation'),"
    " pg_catalog.current_setting('transaction_read_only'),"
    " pg_catalog.current_setting('server_version_num')"
)

# Session role (D107). SESSION_USER and CURRENT_USER are both checked: a role default
# such as ALTER ROLE ... SET role can make them differ.
_READ_SESSION = (
    "SELECT pg_catalog.current_setting('is_superuser'),"
    " (SELECT r.rolsuper FROM pg_catalog.pg_roles AS r"
    " WHERE r.rolname = SESSION_USER),"
    " (SELECT r.rolsuper FROM pg_catalog.pg_roles AS r"
    " WHERE r.rolname = CURRENT_USER)"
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
# Every role the session user is a member of (pg_has_role MEMBER: direct or indirect,
# with or without INHERIT or SET), the session user included: whether it is a
# superuser and whether it holds a privilege other than SELECT on the table.
_MEMBER_ROLES_COLUMNS = (
    "SELECT r.rolsuper,"
    " pg_catalog.has_any_column_privilege(r.oid, 'tracechain.tracechain_entries',"
    " 'INSERT'),"
    " pg_catalog.has_any_column_privilege(r.oid, 'tracechain.tracechain_entries',"
    " 'UPDATE'),"
    " pg_catalog.has_any_column_privilege(r.oid, 'tracechain.tracechain_entries',"
    " 'REFERENCES'),"
    " pg_catalog.has_table_privilege(r.oid, 'tracechain.tracechain_entries',"
    " 'DELETE'),"
    " pg_catalog.has_table_privilege(r.oid, 'tracechain.tracechain_entries',"
    " 'TRUNCATE'),"
    " pg_catalog.has_table_privilege(r.oid, 'tracechain.tracechain_entries',"
    " 'TRIGGER')"
)
_MEMBER_ROLES_FROM = (
    " FROM pg_catalog.pg_roles AS r"
    " WHERE pg_catalog.pg_has_role(SESSION_USER, r.oid, 'MEMBER')"
)
_MEMBER_ROLES = _MEMBER_ROLES_COLUMNS + _MEMBER_ROLES_FROM
_MEMBER_ROLES_WITH_MAINTAIN = (
    _MEMBER_ROLES_COLUMNS
    + ", pg_catalog.has_table_privilege(r.oid, 'tracechain.tracechain_entries',"
    " 'MAINTAIN')" + _MEMBER_ROLES_FROM
)

# Protection check (D88, D108). Every query is pg_catalog-qualified and takes its
# values as parameters; nothing is created, the session is read-only.
_TABLE = "tracechain.tracechain_entries"
_TABLE_PROTECTION = f"table {_TABLE}"
_OWNER = "tracechain_owner"
_ROLES = ("tracechain_owner", "tracechain_writer", "tracechain_reader")
_REFUSE_FUNCTION = "tracechain.tracechain_refuse_change()"
_FUNCTION_CONFIG = ("search_path=pg_catalog, pg_temp",)
# tgtype: TRIGGER_TYPE_BEFORE (2) + UPDATE (16), DELETE (8) or TRUNCATE (32); row
# level (1) not set, so FOR EACH STATEMENT.
_TRIGGERS = (
    ("tracechain_entries_no_update", 18),
    ("tracechain_entries_no_delete", 10),
    ("tracechain_entries_no_truncate", 34),
)
_TABLE_PRIVILEGES = (
    "DELETE",
    "INSERT",
    "MAINTAIN",
    "REFERENCES",
    "SELECT",
    "TRIGGER",
    "TRUNCATE",
    "UPDATE",
)
# The four privileges that can be granted on columns.
_COLUMN_PRIVILEGES = frozenset({"INSERT", "REFERENCES", "SELECT", "UPDATE"})
_ROLE_PRIVILEGES = (
    ("tracechain_writer", ("INSERT", "SELECT")),
    ("tracechain_reader", ("SELECT",)),
)
# The function body between the dollar quotes, as PostgreSQL stores it in prosrc.
_FUNCTION_BODY = re.compile(
    r"CREATE OR REPLACE FUNCTION tracechain\.tracechain_refuse_change\(\)"
    r"[^$]*?AS \$function\$(.*?)\$function\$;",
    re.DOTALL,
)
_TABLE_QUERY = (
    "SELECT c.oid, c.relkind::pg_catalog.text, c.relpersistence::pg_catalog.text,"
    " c.relispartition"
    " FROM pg_catalog.pg_class AS c"
    " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
    " WHERE n.nspname = 'tracechain' AND c.relname = 'tracechain_entries'"
)
# As step 4 of schema_v1.sql: a parent table (statements on it reach the rows of the
# table without its statement-level triggers) or a child table.
_INHERITS_QUERY = (
    "SELECT"
    " pg_catalog.count(*) FILTER (WHERE i.inhrelid = %s::pg_catalog.oid)"
    "::pg_catalog.int8,"
    " pg_catalog.count(*) FILTER (WHERE i.inhparent = %s::pg_catalog.oid)"
    "::pg_catalog.int8"
    " FROM pg_catalog.pg_inherits AS i"
    " WHERE i.inhrelid = %s::pg_catalog.oid OR i.inhparent = %s::pg_catalog.oid"
)
_ROLE_EXISTS = (
    "SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_roles AS r"
    " WHERE r.rolname = %s::pg_catalog.name)"
)
# As step 1 of schema_v1.sql.
_ROLE_ATTRIBUTES = (
    "SUPERUSER",
    "BYPASSRLS",
    "LOGIN",
    "CREATEROLE",
    "CREATEDB",
    "REPLICATION",
)
_ROLE_ATTRIBUTES_QUERY = (
    "SELECT r.rolsuper, r.rolbypassrls, r.rolcanlogin, r.rolcreaterole,"
    " r.rolcreatedb, r.rolreplication"
    " FROM pg_catalog.pg_roles AS r WHERE r.rolname = %s::pg_catalog.name"
)
# Owners of the table and of its schema, compared with tracechain_owner.
_OWNERSHIP_QUERY = (
    "SELECT c.relowner = o.oid, n.nspowner = o.oid"
    " FROM pg_catalog.pg_class AS c"
    " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
    " JOIN pg_catalog.pg_roles AS o ON o.rolname = %s::pg_catalog.name"
    " WHERE c.oid = %s::pg_catalog.oid"
)
# Members of tracechain_owner: a member can act as the owner of the schema, the table
# and the trigger function.
_OWNER_MEMBERS_QUERY = (
    "SELECT pg_catalog.count(*)::pg_catalog.int8 FROM pg_catalog.pg_auth_members AS a"
    " JOIN pg_catalog.pg_roles AS g ON g.oid = a.roleid"
    " WHERE g.rolname = %s::pg_catalog.name"
)
# Functions and procedures of any schema owned by tracechain_owner, except the trigger
# function: a SECURITY DEFINER one runs with the rights of the owner.
_OWNER_FUNCTIONS_QUERY = (
    "SELECT p.oid::pg_catalog.regprocedure::pg_catalog.text"
    " FROM pg_catalog.pg_proc AS p"
    " JOIN pg_catalog.pg_roles AS o ON o.oid = p.proowner"
    " WHERE o.rolname = %s::pg_catalog.name AND p.oid <> %s::pg_catalog.oid"
    " ORDER BY 1"
)
# to_regprocedure gives NULL for a missing function, where ::regprocedure raises.
_FUNCTION_OID = (
    "SELECT pg_catalog.to_regprocedure("
    "'tracechain.tracechain_refuse_change()')::pg_catalog.oid"
)
_TRIGGER_QUERY = (
    "SELECT t.tgtype::pg_catalog.int4,"
    " pg_catalog.cardinality(t.tgattr::pg_catalog.int2[]),"
    " t.tgqual IS NULL, t.tgisinternal, t.tgnargs::pg_catalog.int4,"
    " t.tgfoid::pg_catalog.int8,"
    " t.tgfoid::pg_catalog.regprocedure::pg_catalog.text,"
    " t.tgenabled::pg_catalog.text"
    " FROM pg_catalog.pg_trigger AS t"
    " WHERE t.tgrelid = %s::pg_catalog.oid AND t.tgname = %s::pg_catalog.name"
)
# has_table_privilege: granted on the table; has_any_column_privilege: on the table or
# on at least one column. Both count memberships with INHERIT and PUBLIC.
_PRIVILEGE_TABLE = (
    "SELECT pg_catalog.has_table_privilege(%s::pg_catalog.name, %s::pg_catalog.oid,"
    " %s::pg_catalog.text), false"
)
_PRIVILEGE_COLUMNS = (
    "SELECT pg_catalog.has_table_privilege(%s::pg_catalog.name, %s::pg_catalog.oid,"
    " %s::pg_catalog.text),"
    " pg_catalog.has_any_column_privilege(%s::pg_catalog.name, %s::pg_catalog.oid,"
    " %s::pg_catalog.text)"
)
_FUNCTION_QUERY = (
    "SELECT o.rolname::pg_catalog.text, l.lanname::pg_catalog.text, p.prosecdef,"
    " p.proconfig::pg_catalog.text[], p.prosrc"
    " FROM pg_catalog.pg_proc AS p"
    " JOIN pg_catalog.pg_roles AS o ON o.oid = p.proowner"
    " JOIN pg_catalog.pg_language AS l ON l.oid = p.prolang"
    " WHERE p.oid = %s::pg_catalog.oid"
)
_RLS_QUERY = (
    "SELECT c.relrowsecurity, c.relforcerowsecurity FROM pg_catalog.pg_class AS c"
    " WHERE c.oid = %s::pg_catalog.oid"
)
_MEMBERSHIPS_QUERY = (
    "SELECT g.rolname::pg_catalog.text FROM pg_catalog.pg_auth_members AS a"
    " JOIN pg_catalog.pg_roles AS m ON m.oid = a.member"
    " JOIN pg_catalog.pg_roles AS g ON g.oid = a.roleid"
    " WHERE m.rolname = %s::pg_catalog.name ORDER BY 1"
)
_RULES_QUERY = (
    "SELECT w.rulename::pg_catalog.text FROM pg_catalog.pg_rewrite AS w"
    " WHERE w.ev_class = %s::pg_catalog.oid ORDER BY 1"
)
_OTHER_TRIGGERS_QUERY = (
    "SELECT t.tgname::pg_catalog.text FROM pg_catalog.pg_trigger AS t"
    " WHERE t.tgrelid = %s::pg_catalog.oid AND NOT t.tgisinternal"
    " AND t.tgname NOT IN ('tracechain_entries_no_update',"
    " 'tracechain_entries_no_delete', 'tracechain_entries_no_truncate')"
    " ORDER BY 1"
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

    ``step`` names the step that failed (``connect``, ``configure``, ``protections``,
    ``role_check``, ``read_chain``, in the order they run); ``detail`` gives the
    exception type or the reason. Neither ever holds the conninfo, the driver text or
    a field value.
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


def _check_session_role(conn: _Connection, version: int) -> str | None:
    """Return why the session role is refused (D107), or ``None`` if it is accepted.

    Run after the protection check, so the table exists (and the lock taken by
    ``_run`` keeps it). ``version`` is ``server_version_num``: ``MAINTAIN`` is checked
    from PostgreSQL 17. Refused: a superuser session or current user; a current user
    without table-level ``SELECT`` or with any other table privilege; a role the
    session user is a member of (``MEMBER``, so with or without ``INHERIT`` or
    ``SET``) that is a superuser or holds a privilege other than ``SELECT``. Role
    names are never put in the reason: a login name can name a person.
    """
    session = conn.execute(_READ_SESSION).fetchone()
    if session is None or len(session) != 3:
        return "session role not readable"
    is_superuser, session_super, current_super = session
    if (
        is_superuser != "off"
        or session_super is not False
        or current_super is not False
    ):
        return "the session role is not a read-only role (superuser)"

    with_maintain = version >= _MAINTAIN_FROM_VERSION
    privileges = conn.execute(_PRIVILEGES).fetchone()
    if privileges is None or len(privileges) != 1 + len(_FORBIDDEN_PRIVILEGES):
        return "privileges not readable"
    held = list(privileges)
    names = ["SELECT", *_FORBIDDEN_PRIVILEGES]
    if with_maintain:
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

    members = conn.execute(
        _MEMBER_ROLES_WITH_MAINTAIN if with_maintain else _MEMBER_ROLES
    ).fetchall()
    # The session user is always a member of itself: no row means a broken answer.
    if not members or any(len(row) != len(names) for row in members):
        return "memberships not readable"
    if any(type(value) is not bool for row in members for value in row):
        return "memberships not readable"
    if any(row[0] for row in members):
        return "the session role is not a read-only role (member of a superuser role)"
    held_by_members = [
        name
        for index, name in enumerate(names[1:], start=1)
        if any(row[index] for row in members)
    ]
    if held_by_members:
        return (
            "the session role is not a read-only role (member of a role that has"
            f" {', '.join(held_by_members)})"
        )
    return None


def _printable(name: object) -> str:
    """A catalogue name escaped to printable ASCII, as ``unicode_escape`` does."""
    if type(name) is not str:
        return f"not a name (type {type(name).__name__})"
    return name.encode("unicode_escape").decode("ascii")


def _names(values: Sequence[object]) -> str:
    """Catalogue names, escaped, joined; ``none`` when there are none."""
    if not values:
        return "none"
    return ", ".join(_printable(value) for value in values)


def _missing(protection: str, expected: str, found: str) -> Anomaly:
    """A ``PROTECTION_MISSING`` anomaly; ``expected`` starts with the protection."""
    return Anomaly("PROTECTION_MISSING", None, f"{protection}: {expected}", found)


def _unreadable(what: str) -> VerifyError:
    return VerifyError("protections", f"{what} not readable")


def _fetch_one(
    cur: _Cursor, query: str, params: Sequence[object], size: int, what: str
) -> tuple[object, ...] | None:
    """The only row of ``query`` (``None`` when there is none), of ``size`` columns."""
    cur.execute(query, params)
    rows = cur.fetchall()
    if len(rows) > 1 or any(len(row) != size for row in rows):
        raise _unreadable(what)
    return rows[0] if rows else None


def _fetch_names(
    cur: _Cursor, query: str, params: Sequence[object], what: str
) -> list[str]:
    """The single text column of every row of ``query``."""
    cur.execute(query, params)
    names: list[str] = []
    for row in cur.fetchall():
        if len(row) != 1 or type(row[0]) is not str:
            raise _unreadable(what)
        names.append(row[0])
    return names


def _bool(value: object, what: str) -> bool:
    if type(value) is not bool:
        raise _unreadable(what)
    return value


def expected_function_body() -> str:
    """The body of ``tracechain.tracechain_refuse_change()`` in ``schema_sql()``.

    Read at run time from the script shipped with the package, so the expected body
    and the installed one cannot drift. Raises ``VerifyError`` (step ``protections``)
    when the script does not hold exactly one non-empty body for the function.
    """
    bodies = _FUNCTION_BODY.findall(schema_sql())
    if len(bodies) != 1 or type(bodies[0]) is not str or not bodies[0].strip():
        raise VerifyError("protections", "function body not found in schema_sql()")
    return bodies[0]


_TABLE_EXPECTED = "permanent ordinary table, not a partition"


def _table_missing() -> Anomaly:
    return _missing(_TABLE_PROTECTION, _TABLE_EXPECTED, "missing")


def _check_table(cur: _Cursor) -> int | Anomaly:
    row = _fetch_one(cur, _TABLE_QUERY, (), 4, "table")
    if row is None:
        return _table_missing()
    table_oid, relkind, relpersistence, partition = row
    if type(table_oid) is not int:
        raise _unreadable("table")
    is_partition = _bool(partition, "table")
    if relkind != "r" or relpersistence != "p" or is_partition:
        return _missing(
            _TABLE_PROTECTION,
            _TABLE_EXPECTED,
            f"relkind {_printable(relkind)},"
            f" relpersistence {_printable(relpersistence)},"
            f" partition {'yes' if is_partition else 'no'}",
        )
    params = (table_oid,) * 4
    row = _fetch_one(cur, _INHERITS_QUERY, params, 2, "inheritance")
    if row is None:
        raise _unreadable("inheritance")
    parents, children = row
    if type(parents) is not int or type(children) is not int:
        raise _unreadable("inheritance")
    if parents or children:
        return _missing(
            _TABLE_PROTECTION,
            "no parent or child table",
            f"parents {parents}, children {children}",
        )
    return table_oid


def _check_role_attributes(cur: _Cursor) -> Anomaly | None:
    """None of the three roles has an attribute refused by step 1 of schema_v1.sql."""
    for role in _ROLES:
        row = _fetch_one(
            cur, _ROLE_ATTRIBUTES_QUERY, (role,), len(_ROLE_ATTRIBUTES), "roles"
        )
        if row is None:
            raise _unreadable("roles")
        held = [
            name
            for name, value in zip(_ROLE_ATTRIBUTES, row, strict=True)
            if _bool(value, "roles")
        ]
        if held:
            return _missing(
                f"attributes of {role}",
                "none of " + ", ".join(_ROLE_ATTRIBUTES),
                _names(held),
            )
    return None


def _check_ownership(cur: _Cursor, table_oid: int) -> Anomaly | None:
    """The table and the schema ``tracechain`` are owned by ``tracechain_owner``.

    As step 1 of schema_v1.sql. The role found is never named: it can be a login.
    """
    row = _fetch_one(cur, _OWNERSHIP_QUERY, (_OWNER, table_oid), 2, "ownership")
    if row is None:
        raise _unreadable("ownership")
    for protection, owned in (
        (f"owner of {_TABLE_PROTECTION}", row[0]),
        ("owner of schema tracechain", row[1]),
    ):
        if not _bool(owned, "ownership"):
            return _missing(protection, _OWNER, "another role")
    return None


def _check_owner(cur: _Cursor, function_oid: int) -> Anomaly | None:
    """``tracechain_owner`` has no member and owns no other function or procedure.

    The members are counted, never named: a login name can name a person.
    """
    row = _fetch_one(cur, _OWNER_MEMBERS_QUERY, (_OWNER,), 1, "owner members")
    count = row[0] if row is not None else None
    if type(count) is not int:
        raise _unreadable("owner members")
    if count:
        return _missing(f"members of {_OWNER}", "none", f"{count} member(s)")
    functions = _fetch_names(
        cur, _OWNER_FUNCTIONS_QUERY, (_OWNER, function_oid), "owner functions"
    )
    if functions:
        return _missing(
            f"functions owned by {_OWNER}",
            f"only {_REFUSE_FUNCTION}",
            _names(functions),
        )
    return None


def _trigger_state(row: tuple[object, ...], function_oid: int) -> tuple[int, str]:
    """(tgtype, the rest of the definition) of a ``_TRIGGER_QUERY`` row, as text."""
    tgtype, columns, no_when, internal, nargs, foid, fname, mode = row
    if (
        type(tgtype) is not int
        or type(columns) is not int
        or type(nargs) is not int
        or type(foid) is not int
    ):
        raise _unreadable("trigger")
    function = (
        _REFUSE_FUNCTION if foid == function_oid else f"other {_printable(fname)}"
    )
    rest = (
        f"columns {columns}, WHEN {'no' if _bool(no_when, 'trigger') else 'yes'},"
        f" internal {'yes' if _bool(internal, 'trigger') else 'no'},"
        f" arguments {nargs}, function {function}, mode {_printable(mode)}"
    )
    return tgtype, rest


def _check_triggers(cur: _Cursor, table_oid: int, function_oid: int) -> Anomaly | None:
    expected_rest = (
        f"columns 0, WHEN no, internal no, arguments 0, function {_REFUSE_FUNCTION},"
        " mode A"
    )
    for name, tgtype in _TRIGGERS:
        protection = f"trigger {name}"
        expected = f"tgtype {tgtype}, {expected_rest}"
        row = _fetch_one(cur, _TRIGGER_QUERY, (table_oid, name), 8, "trigger")
        if row is None:
            return _missing(protection, expected, "missing")
        found_type, found_rest = _trigger_state(row, function_oid)
        if found_type != tgtype or found_rest != expected_rest:
            return _missing(protection, expected, f"tgtype {found_type}, {found_rest}")
    return None


def _check_privileges(
    cur: _Cursor, table_oid: int, with_maintain: bool
) -> Anomaly | None:
    for role, required in _ROLE_PRIVILEGES:
        held: list[str] = []
        missing_required = False
        for privilege in _TABLE_PRIVILEGES:
            if privilege == "MAINTAIN" and not with_maintain:
                continue
            params = (role, table_oid, privilege)
            if privilege in _COLUMN_PRIVILEGES:
                row = _fetch_one(
                    cur, _PRIVILEGE_COLUMNS, params + params, 2, "privileges"
                )
            else:
                row = _fetch_one(cur, _PRIVILEGE_TABLE, params, 2, "privileges")
            if row is None:
                raise _unreadable("privileges")
            on_table = _bool(row[0], "privileges")
            on_any_column = _bool(row[1], "privileges")
            if privilege in required:
                if not on_table:
                    missing_required = True
                if on_table:
                    held.append(privilege)
                elif on_any_column:
                    held.append(f"{privilege} (columns only)")
            elif on_table or on_any_column:
                held.append(privilege)
        if missing_required or held != sorted(required):
            return _missing(
                f"privileges of {role}", ", ".join(sorted(required)), _names(held)
            )
    return None


def _check_function(cur: _Cursor, function_oid: int, body: str) -> Anomaly | None:
    row = _fetch_one(cur, _FUNCTION_QUERY, (function_oid,), 5, "function")
    if row is None:
        raise _unreadable("function")
    owner, language, security_definer, config, source = row
    if type(source) is not str:
        raise _unreadable("function")
    if config is None:
        config_text = "config none"
    elif type(config) is list and all(type(item) is str for item in config):
        config_text = (
            f"config {_FUNCTION_CONFIG[0]}"
            if config == list(_FUNCTION_CONFIG)
            else f"config other ({len(config)} settings)"
        )
    else:
        raise _unreadable("function")
    found = (
        f"owner {_printable(owner)}, language {_printable(language)},"
        f" SECURITY {'DEFINER' if _bool(security_definer, 'function') else 'INVOKER'},"
        f" {config_text},"
        f" body {'of schema_v1.sql' if source == body else 'other'}"
    )
    expected = (
        f"owner {_OWNER}, language plpgsql, SECURITY INVOKER,"
        f" config {_FUNCTION_CONFIG[0]}, body of schema_v1.sql"
    )
    if found != expected:
        return _missing(f"function {_REFUSE_FUNCTION}", expected, found)
    return None


def _check_protections(cur: _Cursor, version: int) -> Anomaly | None:
    """Check the protections of the log through the catalogue (B7, D88, D108).

    Returns the first missing protection as a ``PROTECTION_MISSING`` anomaly (``seq``
    ``None``, ``expected`` starting with the name of the protection), or ``None`` when
    every protection is in place. ``version`` is ``server_version_num``, read once by
    ``_run``. Fixed order (plan of s04, "Protection check"):

    1. the table is a permanent ordinary table, not a partition, with no parent and
       no child table (``pg_inherits``, as step 4 of ``schema_v1.sql``);
    2. the roles ``tracechain_owner``, ``tracechain_writer``, ``tracechain_reader``
       exist, none has ``SUPERUSER``, ``BYPASSRLS``, ``LOGIN``, ``CREATEROLE``,
       ``CREATEDB`` or ``REPLICATION`` (as step 1 of ``schema_v1.sql``), the table and
       the schema ``tracechain`` are owned by ``tracechain_owner``, and the
       function ``tracechain.tracechain_refuse_change()`` exists (before any privilege
       function or ``regprocedure``, which would raise);
    3. each of the three triggers has exactly its definition: ``tgtype``, no column
       list, no ``WHEN``, not internal, no argument, the function above, mode ``A``;
    4. ``tracechain_writer`` holds exactly ``INSERT`` and ``SELECT``,
       ``tracechain_reader`` exactly ``SELECT`` (table level), among the eight table
       privileges (``MAINTAIN`` from PostgreSQL 17), column grants, memberships and
       ``PUBLIC`` included;
    5. the function: owner ``tracechain_owner``, ``plpgsql``, ``SECURITY INVOKER``,
       ``search_path=pg_catalog, pg_temp``, body equal to the one of ``schema_sql()``;
    6. row level security neither enabled nor forced;
    7. the three roles are members of no role; ``tracechain_owner`` has no member and
       owns no function or procedure, in any schema, other than the trigger function;
    8. no rule on the table and no non-internal trigger other than the three.

    Catalogue names are escaped to printable ASCII; the function body and its settings
    are never printed, nor the names of the members of ``tracechain_owner``. Raises
    ``VerifyError`` when the expected body cannot be read from ``schema_sql()`` or the
    catalogue answers in an unexpected form.
    """
    body = expected_function_body()

    table = _check_table(cur)
    if isinstance(table, Anomaly):
        return table
    table_oid = table

    for role in _ROLES:
        row = _fetch_one(cur, _ROLE_EXISTS, (role,), 1, "roles")
        if row is None or not _bool(row[0], "roles"):
            return _missing(f"role {role}", "exists", "missing")
    missing = _check_role_attributes(cur)
    if missing is not None:
        return missing
    missing = _check_ownership(cur, table_oid)
    if missing is not None:
        return missing

    row = _fetch_one(cur, _FUNCTION_OID, (), 1, "function")
    if row is None:
        raise _unreadable("function")
    if row[0] is None:
        return _missing(f"function {_REFUSE_FUNCTION}", "exists", "missing")
    function_oid = row[0]
    if type(function_oid) is not int:
        raise _unreadable("function")

    missing = _check_triggers(cur, table_oid, function_oid)
    if missing is not None:
        return missing

    missing = _check_privileges(cur, table_oid, version >= _MAINTAIN_FROM_VERSION)
    if missing is not None:
        return missing

    missing = _check_function(cur, function_oid, body)
    if missing is not None:
        return missing

    row = _fetch_one(cur, _RLS_QUERY, (table_oid,), 2, "row level security")
    if row is None:
        raise _unreadable("row level security")
    enabled = _bool(row[0], "row level security")
    forced = _bool(row[1], "row level security")
    if enabled or forced:
        return _missing(
            f"row level security on {_TABLE}",
            "disabled, not forced",
            f"{'enabled' if enabled else 'disabled'},"
            f" {'forced' if forced else 'not forced'}",
        )

    for role in _ROLES:
        groups = _fetch_names(cur, _MEMBERSHIPS_QUERY, (role,), "memberships")
        if groups:
            return _missing(f"memberships of {role}", "none", _names(groups))
    missing = _check_owner(cur, function_oid)
    if missing is not None:
        return missing

    rules = _fetch_names(cur, _RULES_QUERY, (table_oid,), "rules")
    if rules:
        return _missing(f"rules on {_TABLE}", "none", _names(rules))

    others = _fetch_names(cur, _OTHER_TRIGGERS_QUERY, (table_oid,), "triggers")
    if others:
        return _missing(f"other triggers on {_TABLE}", "none", _names(others))
    return None


def _server_version(value: object) -> int | None:
    """``server_version_num`` as an ``int``, or ``None`` if it is not ASCII digits."""
    if type(value) is not str or not value.isascii() or not value.isdigit():
        return None
    return int(value)


def _run(conninfo: str) -> Valid | Anomaly | _Failure:
    """Run the whole check. Never raises an ``Exception``: failures are returned."""
    step = "connect"
    conn: _Connection | None = None
    try:
        # make_conninfo: the parameters prevail over the same keys of the conninfo.
        conn = psycopg.connect(
            make_conninfo(conninfo, **CONNECTION_PARAMETERS), autocommit=False
        )

        step = "configure"
        conn.execute(_SET_TRANSACTION)
        for statement in _SET_LOCAL:
            conn.execute(statement)

        # The lock is the first part of the protection check. None of the statements
        # above takes the snapshot: it starts with the read back below, after the lock.
        # A role without any privilege on the table cannot take the lock: the
        # protections are still checked (a dropped group role is a missing protection),
        # and the session role check refuses such a role before the chain is read.
        step = "protections"
        conn.execute(_SAVEPOINT)
        missing_table: Anomaly | None = None
        try:
            conn.execute(_LOCK)
        except psycopg.errors.UndefinedTable, psycopg.errors.InvalidSchemaName:
            missing_table = _table_missing()
            locked = False
        except psycopg.errors.WrongObjectType:
            # The name is a sequence, an index or another relation LOCK refuses.
            missing_table = _missing(
                _TABLE_PROTECTION, _TABLE_EXPECTED, "not a table or view"
            )
            locked = False
        except psycopg.errors.InsufficientPrivilege:
            locked = False
        else:
            locked = True
        if missing_table is not None:
            return missing_table
        if not locked:
            conn.execute(_ROLLBACK_TO_SAVEPOINT)

        step = "configure"
        settings = conn.execute(_READ_SETTINGS).fetchone()
        if settings is None or len(settings) != 6:
            return _Failure(step, "session settings not applied")
        if settings[:5] != (
            "pg_catalog, pg_temp",
            str(LOCK_TIMEOUT_MS),
            str(STATEMENT_TIMEOUT_MS),
            "repeatable read",
            "on",
        ):
            return _Failure(step, "session settings not applied")
        version = _server_version(settings[5])
        if version is None:
            return _Failure(step, "server version not readable")

        # B7: the protections are checked first; the session role check (D107) comes
        # after them and before the chain is read.
        step = "protections"
        with conn.cursor() as cur:
            missing = _check_protections(cur, version)
        if missing is not None:
            return missing

        step = "role_check"
        refusal = _check_session_role(conn, version)
        if refusal is not None:
            return _Failure(step, refusal)

        step = "read_chain"
        if not locked:
            # Not reachable: a role that cannot lock the table has no SELECT on it.
            return _Failure(step, "table not locked")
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
