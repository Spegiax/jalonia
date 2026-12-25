"""s03 ST1: the storage script, its roles, privileges and triggers (B6, D102, D103).

Every refusal is asserted by its SQLSTATE, never by "an exception was raised":
``42501`` for a missing privilege, ``TC001`` for the append-only triggers, ``TC002``
for a refusal of the script itself. A script refusal must leave the catalogue exactly
as it was, which ``catalogue`` reads in full.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol

import jalonia.tracechain as tracechain
import psycopg
import pytest
from jalonia.tracechain import GENESIS_PREV_HASH, build_entry, schema_sql
from psycopg import sql
from psycopg.types.json import Jsonb

PgConnection = psycopg.Connection[tuple[object, ...]]
ApplySchema = Callable[[PgConnection], None]


class TracechainDsns(Protocol):
    """What this file reads from the ``pg_tracechain`` fixture of conftest.py."""

    @property
    def writer(self) -> object: ...
    @property
    def reader(self) -> object: ...
    @property
    def writer_login(self) -> str: ...
    @property
    def reader_login(self) -> str: ...


pytestmark = pytest.mark.db

PRIVILEGE_SQLSTATE = "42501"
APPEND_ONLY_SQLSTATE = "TC001"
SCRIPT_REFUSED_SQLSTATE = "TC002"

TABLE = "tracechain.tracechain_entries"
GROUP_ROLES = ("tracechain_owner", "tracechain_writer", "tracechain_reader")
OWNER, WRITER, READER = GROUP_ROLES
# conftest.py drops every role whose name starts with tracechain_, before and after
# each test, and names its login roles as below.
ROLE_PREFIX = "tracechain_"
WRITER_LOGIN = "tracechain_test_writer_login"
READER_LOGIN = "tracechain_test_reader_login"
INTRUDER = "tracechain_test_intruder"
MIDDLE = "tracechain_test_middle"

# The seven table privileges of PostgreSQL 16; 17 adds MAINTAIN, which grants
# VACUUM, ANALYZE, REINDEX and LOCK TABLE. The CI runs 16, 17 and 18 (D80).
TABLE_PRIVILEGES = (
    "SELECT",
    "INSERT",
    "UPDATE",
    "DELETE",
    "TRUNCATE",
    "REFERENCES",
    "TRIGGER",
)
MAINTAIN = "MAINTAIN"
MAINTAIN_VERSION_NUM = 170000
EXPECTED_TABLE_PRIVILEGES = {
    OWNER: set(TABLE_PRIVILEGES),
    WRITER: {"INSERT", "SELECT"},
    READER: {"SELECT"},
    WRITER_LOGIN: {"INSERT", "SELECT"},
    READER_LOGIN: {"SELECT"},
    "public": set(),
}
# tgtype bits: 1 row level, 2 before, 4 insert, 8 delete, 16 update, 32 truncate.
EXPECTED_TRIGGERS = {
    ("tracechain_entries_no_update", "A", 2 | 16),
    ("tracechain_entries_no_delete", "A", 2 | 8),
    ("tracechain_entries_no_truncate", "A", 2 | 32),
}

COLUMNS = (
    "format_version",
    "seq",
    "ts",
    "trace_id",
    "span_id",
    "parent_span_id",
    "actor",
    "action",
    "status",
    "error_code",
    "duration_ms",
    "attrs",
    "prev_hash",
    "entry_hash",
)
INSERT_ENTRY = (
    "INSERT INTO tracechain.tracechain_entries"
    " (format_version, seq, ts, trace_id, span_id, parent_span_id, actor, action,"
    " status, error_code, duration_ms, attrs, prev_hash, entry_hash)"
    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)

# Statements that change or remove rows; each must be refused. seq 1 exists.
CHANGES = {
    "update": "UPDATE tracechain.tracechain_entries SET actor = 'agent:other'"
    " WHERE seq = 1",
    "delete": "DELETE FROM tracechain.tracechain_entries WHERE seq = 1",
    "truncate": "TRUNCATE tracechain.tracechain_entries",
}
CHANGE_OPERATION = {"update": "UPDATE", "delete": "DELETE", "truncate": "TRUNCATE"}


# Helpers.


def insert_entry(conn: PgConnection, seq: int = 1) -> None:
    """Insert a fictional entry built by ``build_entry`` (the hash is not chained)."""
    entry = build_entry(
        format_version=1,
        seq=seq,
        ts="2026-12-24T10:48:55.123Z",
        trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
        span_id="00f067aa0ba902b7",
        parent_span_id=None,
        actor="agent:support",
        action="llm.call",
        status="ok",
        error_code=None,
        duration_ms=42,
        attrs={"tool": "search", "step": 2},
        prev_hash=GENESIS_PREV_HASH if seq == 1 else "sha256:" + "ab" * 32,
    )
    values = [getattr(entry, column) for column in COLUMNS]
    values[COLUMNS.index("attrs")] = Jsonb(dict(entry.attrs))
    conn.execute(INSERT_ENTRY, values)


def rows(conn: PgConnection) -> list[tuple[object, ...]]:
    return conn.execute(
        "SELECT * FROM tracechain.tracechain_entries ORDER BY seq"
    ).fetchall()


def refused(
    conn: PgConnection, query: str, params: tuple[object, ...] | None = None
) -> psycopg.Error:
    """Run ``query``, which must fail; return the error for its SQLSTATE."""
    with pytest.raises(psycopg.Error) as info:
        conn.execute(query.encode("utf-8"), params)
    return info.value


def assert_trigger_refusal(error: psycopg.Error, operation: str) -> None:
    assert error.sqlstate == APPEND_ONLY_SQLSTATE
    assert error.diag.message_primary == (
        f"tracechain.tracechain_entries is append-only: {operation} refused"
    )


@contextmanager
def as_role(conn: PgConnection, role: str) -> Iterator[None]:
    conn.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role)))
    try:
        yield
    finally:
        conn.execute("RESET ROLE")


def run(conn: PgConnection, statements: list[str]) -> None:
    for statement in statements:
        conn.execute(statement.encode("utf-8"))


def catalogue(conn: PgConnection) -> dict[str, list[tuple[object, ...]]]:
    """Everything the script creates or checks, read from the catalogue, by name.

    Used to prove that a refused script changed nothing and that a replay is
    idempotent. No OID: a replaced trigger keeps its name, not always its OID.
    """
    roles_filter = (ROLE_PREFIX,)
    queries = {
        "roles": (
            "SELECT rolname, rolsuper, rolcanlogin, rolbypassrls, rolinherit,"
            " rolcreaterole, rolcreatedb, rolreplication"
            " FROM pg_catalog.pg_roles"
            " WHERE starts_with(rolname, %s) ORDER BY rolname",
            roles_filter,
        ),
        "memberships": (
            "SELECT r.rolname, m.rolname, a.admin_option, a.inherit_option,"
            " a.set_option"
            " FROM pg_catalog.pg_auth_members AS a"
            " JOIN pg_catalog.pg_roles AS r ON r.oid = a.roleid"
            " JOIN pg_catalog.pg_roles AS m ON m.oid = a.member"
            " WHERE starts_with(r.rolname, %s) OR starts_with(m.rolname, %s)"
            " ORDER BY 1, 2",
            roles_filter * 2,
        ),
        "schema": (
            "SELECT n.nspname, pg_catalog.pg_get_userbyid(n.nspowner), n.nspacl::text"
            " FROM pg_catalog.pg_namespace AS n WHERE n.nspname = 'tracechain'",
            None,
        ),
        "relations": (
            "SELECT c.relname, c.relkind, c.relpersistence,"
            " pg_catalog.pg_get_userbyid(c.relowner), c.relacl::text,"
            " c.relrowsecurity, c.relforcerowsecurity"
            " FROM pg_catalog.pg_class AS c"
            " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'tracechain' ORDER BY c.relname",
            None,
        ),
        "columns": (
            "SELECT c.relname, a.attnum, a.attname,"
            " pg_catalog.format_type(a.atttypid, a.atttypmod), a.attnotnull,"
            " a.attidentity, a.attgenerated, a.attacl::text"
            " FROM pg_catalog.pg_attribute AS a"
            " JOIN pg_catalog.pg_class AS c ON c.oid = a.attrelid"
            " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'tracechain' AND a.attnum > 0 AND NOT a.attisdropped"
            " ORDER BY 1, 2",
            None,
        ),
        "constraints": (
            "SELECT con.conname, pg_catalog.pg_get_constraintdef(con.oid)"
            " FROM pg_catalog.pg_constraint AS con"
            " JOIN pg_catalog.pg_namespace AS n ON n.oid = con.connamespace"
            " WHERE n.nspname = 'tracechain' ORDER BY 1, 2",
            None,
        ),
        "triggers": (
            "SELECT t.tgname, t.tgenabled, t.tgtype,"
            " pg_catalog.pg_get_triggerdef(t.oid)"
            " FROM pg_catalog.pg_trigger AS t"
            " JOIN pg_catalog.pg_class AS c ON c.oid = t.tgrelid"
            " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'tracechain' ORDER BY 1",
            None,
        ),
        "rules": (
            "SELECT c.relname, w.rulename, pg_catalog.pg_get_ruledef(w.oid)"
            " FROM pg_catalog.pg_rewrite AS w"
            " JOIN pg_catalog.pg_class AS c ON c.oid = w.ev_class"
            " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'tracechain' ORDER BY 1, 2",
            None,
        ),
        "inherits": (
            "SELECT i.inhrelid::regclass::text, i.inhparent::regclass::text"
            " FROM pg_catalog.pg_inherits AS i"
            " JOIN pg_catalog.pg_class AS c ON c.oid = i.inhrelid"
            " JOIN pg_catalog.pg_class AS p ON p.oid = i.inhparent"
            " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
            " JOIN pg_catalog.pg_namespace AS pn ON pn.oid = p.relnamespace"
            " WHERE n.nspname = 'tracechain' OR pn.nspname = 'tracechain'"
            " ORDER BY 1, 2",
            None,
        ),
        "functions": (
            "SELECT p.proname, pg_catalog.pg_get_userbyid(p.proowner), p.prosecdef,"
            " p.proconfig, p.proacl::text, p.prosrc"
            " FROM pg_catalog.pg_proc AS p"
            " JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace"
            " WHERE n.nspname = 'tracechain' ORDER BY 1",
            None,
        ),
    }
    state = {
        name: conn.execute(query, params).fetchall()
        for name, (query, params) in queries.items()
    }
    has_table = conn.execute(
        "SELECT pg_catalog.to_regclass('tracechain.tracechain_entries') IS NOT NULL"
        " AND (SELECT relkind FROM pg_catalog.pg_class"
        " WHERE oid = pg_catalog.to_regclass('tracechain.tracechain_entries')) = 'r'"
    ).fetchone()
    state["rows"] = rows(conn) if has_table == (True,) else []
    return state


def assert_script_refused(
    apply_schema: ApplySchema, conn: PgConnection, reason: str
) -> None:
    """The script raises TC002 naming ``reason`` and leaves the catalogue unchanged."""
    before = catalogue(conn)
    with pytest.raises(psycopg.Error) as info:
        apply_schema(conn)
    assert info.value.sqlstate == SCRIPT_REFUSED_SQLSTATE
    message = info.value.diag.message_primary or ""
    assert message.startswith("tracechain schema refused: ")
    assert reason in message
    assert catalogue(conn) == before


def server_version_num(conn: PgConnection) -> int:
    row = conn.execute(
        "SELECT pg_catalog.current_setting('server_version_num')::integer"
    ).fetchone()
    assert row is not None
    version = row[0]
    assert isinstance(version, int)
    assert not isinstance(version, bool)
    return version


def has_maintain(conn: PgConnection) -> bool:
    """MAINTAIN exists from PostgreSQL 17 on; on 16 it is not a privilege at all."""
    return server_version_num(conn) >= MAINTAIN_VERSION_NUM


def server_table_privileges(conn: PgConnection) -> tuple[str, ...]:
    """Every table privilege of the server under test."""
    return (*TABLE_PRIVILEGES, MAINTAIN) if has_maintain(conn) else TABLE_PRIVILEGES


def table_privileges(conn: PgConnection, role: str) -> set[str]:
    return {
        privilege
        for privilege in server_table_privileges(conn)
        if conn.execute(
            "SELECT pg_catalog.has_table_privilege(%s, %s, %s)",
            (role, TABLE, privilege),
        ).fetchone()
        == (True,)
    }


def scalar(conn: PgConnection, query: str, params: tuple[object, ...]) -> object:
    row = conn.execute(query.encode("utf-8"), params).fetchone()
    assert row is not None
    return row[0]


def assert_catalogue_facts(conn: PgConnection) -> None:
    """The protections of B6, read from the catalogue (what s04 will check too)."""
    owner_of = {
        "schema": "SELECT pg_catalog.pg_get_userbyid(nspowner)"
        " FROM pg_catalog.pg_namespace WHERE nspname = %s",
        "table": "SELECT pg_catalog.pg_get_userbyid(relowner)"
        " FROM pg_catalog.pg_class WHERE oid = pg_catalog.to_regclass(%s)",
    }
    assert scalar(conn, owner_of["schema"], ("tracechain",)) == OWNER
    assert scalar(conn, owner_of["table"], (TABLE,)) == OWNER
    assert (
        scalar(
            conn,
            "SELECT relkind::text || relpersistence::text FROM pg_catalog.pg_class"
            " WHERE oid = pg_catalog.to_regclass(%s)",
            (TABLE,),
        )
        == "rp"
    )

    for role, expected in EXPECTED_TABLE_PRIVILEGES.items():
        if role == OWNER:
            expected = set(server_table_privileges(conn))
        assert table_privileges(conn, role) == expected, role
        for privilege in ("SELECT", "INSERT", "UPDATE", "REFERENCES"):
            has_column = scalar(
                conn,
                "SELECT pg_catalog.has_any_column_privilege(%s, %s, %s)",
                (role, TABLE, privilege),
            )
            assert has_column is (privilege in expected), (role, privilege)
        for privilege, expected_schema in (
            ("USAGE", role != "public"),
            ("CREATE", role == OWNER),
        ):
            has_schema = scalar(
                conn,
                "SELECT pg_catalog.has_schema_privilege(%s, 'tracechain', %s)",
                (role, privilege),
            )
            assert has_schema is expected_schema, (role, privilege)

    triggers = conn.execute(
        "SELECT t.tgname, t.tgenabled, t.tgtype::integer, p.proname,"
        " pg_catalog.pg_get_userbyid(p.proowner), p.prosecdef, p.proconfig"
        " FROM pg_catalog.pg_trigger AS t"
        " JOIN pg_catalog.pg_proc AS p ON p.oid = t.tgfoid"
        " WHERE t.tgrelid = pg_catalog.to_regclass(%s)",
        (TABLE,),
    ).fetchall()
    assert {(name, enabled, kind) for name, enabled, kind, *_ in triggers} == (
        EXPECTED_TRIGGERS
    )
    for *_, function, function_owner, security_definer, config in triggers:
        assert function == "tracechain_refuse_change"
        assert function_owner == OWNER
        assert security_definer is False
        assert config == ["search_path=pg_catalog, pg_temp"]
    assert (
        scalar(
            conn,
            "SELECT pg_catalog.has_function_privilege('public',"
            " 'tracechain.tracechain_refuse_change()', 'EXECUTE')",
            (),
        )
        is False
    )

    for name in GROUP_ROLES:
        attributes = conn.execute(
            "SELECT rolsuper, rolbypassrls, rolcanlogin FROM pg_catalog.pg_roles"
            " WHERE rolname = %s",
            (name,),
        ).fetchone()
        assert attributes == (False, False, False), name
    for member, group in ((WRITER, OWNER), (READER, OWNER), (READER, WRITER)):
        assert (
            scalar(
                conn, "SELECT pg_catalog.pg_has_role(%s, %s, 'MEMBER')", (member, group)
            )
            is False
        )


# The fixtures themselves.


def test_login_roles_are_plain_members(
    pg_tracechain: TracechainDsns, pg_writer: PgConnection, pg_reader: PgConnection
) -> None:
    assert (pg_tracechain.writer_login, pg_tracechain.reader_login) == (
        WRITER_LOGIN,
        READER_LOGIN,
    )
    for conn, login, group in (
        (pg_writer, WRITER_LOGIN, WRITER),
        (pg_reader, READER_LOGIN, READER),
    ):
        user, is_superuser = conn.execute(
            "SELECT current_user, current_setting('is_superuser')"
        ).fetchone() or (None, None)
        assert (user, is_superuser) == (login, "off")
        assert scalar(conn, "SELECT pg_catalog.pg_has_role(%s, 'USAGE')", (group,))
    for dsn in (pg_tracechain.writer, pg_tracechain.reader):
        assert "redacted" in repr(dsn)
        assert "redacted" in str(dsn)


# TC-09 and TC-10: privileges, then the triggers proven apart from the privileges.


@pytest.mark.parametrize("change", CHANGES)
def test_tc09_writer_cannot_change_rows(
    pg_admin: PgConnection, pg_writer: PgConnection, change: str
) -> None:
    insert_entry(pg_writer)
    before = rows(pg_admin)

    error = refused(pg_writer, CHANGES[change])

    assert error.sqlstate == PRIVILEGE_SQLSTATE
    assert rows(pg_admin) == before
    assert len(before) == 1


def test_tc09_writer_cannot_upsert(
    pg_admin: PgConnection, pg_writer: PgConnection
) -> None:
    insert_entry(pg_writer)
    before = rows(pg_admin)

    error = refused(
        pg_writer,
        "INSERT INTO tracechain.tracechain_entries SELECT * FROM"
        " tracechain.tracechain_entries ON CONFLICT (seq) DO UPDATE"
        " SET actor = 'agent:other'",
    )

    assert error.sqlstate == PRIVILEGE_SQLSTATE
    assert rows(pg_admin) == before


def test_tc09_writer_can_insert_and_read(
    pg_admin: PgConnection, pg_writer: PgConnection
) -> None:
    insert_entry(pg_writer)
    assert len(rows(pg_writer)) == 1
    assert rows(pg_writer) == rows(pg_admin)


@pytest.mark.parametrize("change", CHANGES)
def test_tc10_reader_cannot_change_rows(
    pg_admin: PgConnection,
    pg_writer: PgConnection,
    pg_reader: PgConnection,
    change: str,
) -> None:
    insert_entry(pg_writer)
    before = rows(pg_admin)

    error = refused(pg_reader, CHANGES[change])

    assert error.sqlstate == PRIVILEGE_SQLSTATE
    assert rows(pg_admin) == before


def test_tc10_reader_cannot_insert(
    pg_admin: PgConnection, pg_reader: PgConnection
) -> None:
    with pytest.raises(psycopg.Error) as info:
        insert_entry(pg_reader)

    assert info.value.sqlstate == PRIVILEGE_SQLSTATE
    assert rows(pg_admin) == []


def test_tc10_reader_can_read(
    pg_admin: PgConnection, pg_writer: PgConnection, pg_reader: PgConnection
) -> None:
    insert_entry(pg_writer)
    assert rows(pg_reader) == rows(pg_admin)
    assert len(rows(pg_reader)) == 1


# Owner changes: the owner holds every privilege on its table, so only the triggers
# can refuse it. MERGE and ON CONFLICT DO UPDATE fire the statement triggers too.
OWNER_CHANGES = {
    **{name: (query, CHANGE_OPERATION[name]) for name, query in CHANGES.items()},
    "upsert": (
        "INSERT INTO tracechain.tracechain_entries SELECT * FROM"
        " tracechain.tracechain_entries ON CONFLICT (seq) DO UPDATE"
        " SET actor = 'agent:other'",
        "UPDATE",
    ),
    "merge-update": (
        "MERGE INTO tracechain.tracechain_entries AS t USING (SELECT 1 AS seq) AS s"
        " ON t.seq = s.seq WHEN MATCHED THEN UPDATE SET actor = 'agent:other'",
        "UPDATE",
    ),
    "merge-delete": (
        "MERGE INTO tracechain.tracechain_entries AS t USING (SELECT 1 AS seq) AS s"
        " ON t.seq = s.seq WHEN MATCHED THEN DELETE",
        "DELETE",
    ),
}


@pytest.mark.parametrize("change", OWNER_CHANGES)
def test_tc09_owner_is_refused_by_the_triggers(
    pg_admin: PgConnection, pg_writer: PgConnection, change: str
) -> None:
    insert_entry(pg_writer)
    before = rows(pg_admin)
    query, operation = OWNER_CHANGES[change]
    assert table_privileges(pg_admin, OWNER) == set(server_table_privileges(pg_admin))

    with as_role(pg_admin, OWNER):
        error = refused(pg_admin, query)

    assert_trigger_refusal(error, operation)
    assert rows(pg_admin) == before


@pytest.mark.parametrize("change", CHANGES)
def test_superuser_is_refused_by_the_triggers(
    pg_admin: PgConnection, pg_writer: PgConnection, change: str
) -> None:
    # D102: the triggers test no role; a superuser must disable them to change rows.
    insert_entry(pg_writer)
    before = rows(pg_admin)

    error = refused(pg_admin, CHANGES[change])

    assert_trigger_refusal(error, CHANGE_OPERATION[change])
    assert rows(pg_admin) == before


ZERO_ROW_CHANGES = {
    "update": (
        "UPDATE tracechain.tracechain_entries SET actor = actor WHERE false",
        "UPDATE",
    ),
    "delete": ("DELETE FROM tracechain.tracechain_entries WHERE false", "DELETE"),
    "truncate": ("TRUNCATE tracechain.tracechain_entries", "TRUNCATE"),
}


@pytest.mark.parametrize("filled", [False, True], ids=["empty", "one-row"])
@pytest.mark.parametrize("role", [OWNER, "superuser"])
@pytest.mark.parametrize("change", ZERO_ROW_CHANGES)
def test_statement_level_triggers_refuse_changes_matching_no_row(
    pg_admin: PgConnection,
    pg_writer: PgConnection,
    change: str,
    role: str,
    filled: bool,
) -> None:
    if filled:
        insert_entry(pg_writer)
    before = rows(pg_admin)
    query, operation = ZERO_ROW_CHANGES[change]

    if role == OWNER:
        with as_role(pg_admin, OWNER):
            error = refused(pg_admin, query)
    else:
        error = refused(pg_admin, query)

    assert_trigger_refusal(error, operation)
    assert rows(pg_admin) == before


@pytest.mark.parametrize("change", CHANGES)
def test_replica_mode_does_not_skip_the_triggers(
    pg_admin: PgConnection, pg_writer: PgConnection, change: str
) -> None:
    insert_entry(pg_writer)
    before = rows(pg_admin)
    pg_admin.execute("SET session_replication_role = replica")

    error = refused(pg_admin, CHANGES[change])

    assert_trigger_refusal(error, CHANGE_OPERATION[change])
    assert rows(pg_admin) == before


def test_replica_mode_skips_a_trigger_left_in_plain_enable_mode(
    pg_admin: PgConnection, pg_writer: PgConnection
) -> None:
    # Control for the test above: replica mode is in effect and does skip a trigger
    # in mode O, so the refusal above comes from ENABLE ALWAYS.
    insert_entry(pg_writer)
    pg_admin.execute(
        f"ALTER TABLE {TABLE} ENABLE TRIGGER tracechain_entries_no_update".encode()
    )
    pg_admin.execute("SET session_replication_role = replica")

    pg_admin.execute(CHANGES["update"].encode())

    assert rows(pg_admin)[0][COLUMNS.index("actor")] == "agent:other"


# Catalogue facts and replay.


def test_catalogue_facts_after_first_application(
    pg_admin: PgConnection, apply_schema: ApplySchema
) -> None:
    apply_schema(pg_admin)
    # Login roles are created as the fixture does, for the inherited privileges.
    pg_admin.execute(
        sql.SQL("CREATE ROLE {} LOGIN IN ROLE {}").format(
            sql.Identifier(WRITER_LOGIN), sql.Identifier(WRITER)
        )
    )
    pg_admin.execute(
        sql.SQL("CREATE ROLE {} LOGIN IN ROLE {}").format(
            sql.Identifier(READER_LOGIN), sql.Identifier(READER)
        )
    )
    assert_catalogue_facts(pg_admin)


def test_replay_is_idempotent(
    pg_admin: PgConnection,
    apply_schema: ApplySchema,
    pg_tracechain: TracechainDsns,
    pg_writer: PgConnection,
) -> None:
    insert_entry(pg_writer)
    reference = catalogue(pg_admin)
    assert len(reference["rows"]) == 1

    for _ in range(2):
        apply_schema(pg_admin)
        assert catalogue(pg_admin) == reference
        assert_catalogue_facts(pg_admin)


TAMPERING = {
    "writer-insert-revoked": [f"REVOKE INSERT ON {TABLE} FROM {WRITER}"],
    "writer-update-granted": [f"GRANT UPDATE, DELETE, TRUNCATE ON {TABLE} TO {WRITER}"],
    "writer-column-update-granted": [f"GRANT UPDATE (actor) ON {TABLE} TO {WRITER}"],
    "writer-trigger-granted": [f"GRANT TRIGGER ON {TABLE} TO {WRITER}"],
    "writer-maintain-granted": [f"GRANT MAINTAIN, TRIGGER ON {TABLE} TO {WRITER}"],
    "reader-insert-granted": [f"GRANT INSERT ON {TABLE} TO {READER}"],
    "reader-select-revoked": [
        "REVOKE SELECT ON tracechain.tracechain_entries FROM tracechain_reader"
    ],
    "public-select-granted": [f"GRANT SELECT ON {TABLE} TO PUBLIC"],
    "writer-schema-create-granted": [f"GRANT CREATE ON SCHEMA tracechain TO {WRITER}"],
    "reader-schema-usage-revoked": [f"REVOKE USAGE ON SCHEMA tracechain FROM {READER}"],
    "trigger-disabled": [
        f"ALTER TABLE {TABLE} DISABLE TRIGGER tracechain_entries_no_update"
    ],
    "all-triggers-disabled": [f"ALTER TABLE {TABLE} DISABLE TRIGGER ALL"],
    "trigger-plain-enable": [
        f"ALTER TABLE {TABLE} ENABLE TRIGGER tracechain_entries_no_delete"
    ],
    "trigger-replica-only": [
        f"ALTER TABLE {TABLE} ENABLE REPLICA TRIGGER tracechain_entries_no_truncate"
    ],
    "trigger-dropped": [f"DROP TRIGGER tracechain_entries_no_delete ON {TABLE}"],
    "trigger-made-row-level": [
        "CREATE OR REPLACE TRIGGER tracechain_entries_no_update BEFORE UPDATE ON"
        f" {TABLE} FOR EACH ROW EXECUTE FUNCTION tracechain.tracechain_refuse_change()"
    ],
    "function-emptied": [
        "CREATE OR REPLACE FUNCTION tracechain.tracechain_refuse_change()"
        " RETURNS trigger LANGUAGE plpgsql"
        " SET search_path = pg_catalog, pg_temp AS $$ BEGIN RETURN NULL; END $$"
    ],
}


# Tamperings that only exist from PostgreSQL 17 on: skipped with a reason below 17.
NEEDS_MAINTAIN = frozenset({"writer-maintain-granted"})
assert set(TAMPERING) >= NEEDS_MAINTAIN


@pytest.mark.parametrize("tampering", TAMPERING)
def test_replay_restores_privileges_and_triggers(
    pg_admin: PgConnection,
    apply_schema: ApplySchema,
    pg_tracechain: TracechainDsns,
    pg_writer: PgConnection,
    tampering: str,
    pg_server_version: int,
) -> None:
    if tampering in NEEDS_MAINTAIN and pg_server_version < MAINTAIN_VERSION_NUM:
        pytest.skip(
            f"{tampering}: MAINTAIN exists from PostgreSQL 17 on,"
            f" server_version_num {pg_server_version}"
        )
    insert_entry(pg_writer)
    reference = catalogue(pg_admin)
    run(pg_admin, TAMPERING[tampering])
    assert catalogue(pg_admin) != reference

    apply_schema(pg_admin)

    assert catalogue(pg_admin) == reference
    assert_catalogue_facts(pg_admin)
    insert_entry(pg_writer, seq=2)
    for change, operation in CHANGE_OPERATION.items():
        assert_trigger_refusal(refused(pg_admin, CHANGES[change]), operation)
    assert len(rows(pg_admin)) == 2


def test_replay_after_revoke_and_disable_restores_both(
    pg_admin: PgConnection,
    apply_schema: ApplySchema,
    pg_tracechain: TracechainDsns,
    pg_writer: PgConnection,
) -> None:
    # The two tamperings of the plan together, checked by behaviour, then by tgenabled.
    run(
        pg_admin,
        [
            f"REVOKE INSERT ON {TABLE} FROM {WRITER}",
            f"ALTER TABLE {TABLE} DISABLE TRIGGER tracechain_entries_no_update",
        ],
    )
    with pytest.raises(psycopg.Error) as info:
        insert_entry(pg_writer)
    assert info.value.sqlstate == PRIVILEGE_SQLSTATE

    apply_schema(pg_admin)

    insert_entry(pg_writer)
    assert_trigger_refusal(refused(pg_admin, CHANGES["update"]), "UPDATE")
    enabled = pg_admin.execute(
        "SELECT tgname, tgenabled FROM pg_catalog.pg_trigger"
        " WHERE tgrelid = pg_catalog.to_regclass(%s) ORDER BY tgname",
        (TABLE,),
    ).fetchall()
    assert enabled == [
        ("tracechain_entries_no_delete", "A"),
        ("tracechain_entries_no_truncate", "A"),
        ("tracechain_entries_no_update", "A"),
    ]


# Refusals of the script: TC002, nothing changed.


def test_script_refused_when_not_run_by_a_superuser(
    pg_admin: PgConnection, apply_schema: ApplySchema, pg_writer: PgConnection
) -> None:
    before = catalogue(pg_admin)
    with pytest.raises(psycopg.Error) as info:
        apply_schema(pg_writer)
    assert info.value.sqlstate == SCRIPT_REFUSED_SQLSTATE
    assert "must be run by a superuser" in (info.value.diag.message_primary or "")
    assert catalogue(pg_admin) == before


@pytest.mark.parametrize("applied", [False, True], ids=["clean", "applied"])
@pytest.mark.parametrize(
    "attribute",
    ["SUPERUSER", "BYPASSRLS", "LOGIN", "CREATEROLE", "CREATEDB", "REPLICATION"],
)
@pytest.mark.parametrize("role", GROUP_ROLES)
def test_script_refused_when_a_role_has_a_forbidden_attribute(
    pg_admin: PgConnection,
    apply_schema: ApplySchema,
    role: str,
    attribute: str,
    applied: bool,
) -> None:
    name = sql.Identifier(role)
    if applied:
        apply_schema(pg_admin)
        pg_admin.execute(sql.SQL("ALTER ROLE {} {}").format(name, sql.SQL(attribute)))
    else:
        pg_admin.execute(sql.SQL("CREATE ROLE {} {}").format(name, sql.SQL(attribute)))

    assert_script_refused(
        apply_schema,
        pg_admin,
        f"role {role} exists with SUPERUSER, BYPASSRLS, LOGIN, CREATEROLE, CREATEDB"
        " or REPLICATION",
    )


MEMBERSHIPS = {
    "direct": ["GRANT {group} TO {member}"],
    "direct-no-inherit-no-set": [
        "GRANT {group} TO {member} WITH INHERIT FALSE, SET FALSE"
    ],
    "indirect": [
        f"CREATE ROLE {MIDDLE} NOLOGIN",
        f"GRANT {{group}} TO {MIDDLE}",
        f"GRANT {MIDDLE} TO {{member}}",
    ],
}


@pytest.mark.parametrize("kind", MEMBERSHIPS)
@pytest.mark.parametrize(
    ("member", "group"), [(WRITER, OWNER), (READER, OWNER), (READER, WRITER)]
)
def test_script_refused_when_a_role_is_member_of_a_stronger_one(
    pg_admin: PgConnection,
    apply_schema: ApplySchema,
    member: str,
    group: str,
    kind: str,
) -> None:
    apply_schema(pg_admin)
    run(
        pg_admin,
        [line.format(group=group, member=member) for line in MEMBERSHIPS[kind]],
    )

    assert_script_refused(
        apply_schema, pg_admin, f"role {member} is a member of {group}"
    )


def test_script_refused_when_a_new_schema_is_owned_by_another_role(
    pg_admin: PgConnection,
    apply_schema: ApplySchema,
) -> None:
    run(
        pg_admin,
        [
            f"CREATE ROLE {INTRUDER} NOLOGIN",
            f"CREATE SCHEMA tracechain AUTHORIZATION {INTRUDER}",
        ],
    )
    assert_script_refused(
        apply_schema, pg_admin, "schema tracechain is owned by another role"
    )


OWNERSHIP_CHANGES = {
    "schema": (
        f"ALTER SCHEMA tracechain OWNER TO {INTRUDER}",
        "schema tracechain is owned by another role",
    ),
    "table": (
        f"ALTER TABLE {TABLE} OWNER TO {INTRUDER}",
        "relation tracechain.tracechain_entries is owned by another role",
    ),
    "function": (
        f"ALTER FUNCTION tracechain.tracechain_refuse_change() OWNER TO {INTRUDER}",
        "function tracechain.tracechain_refuse_change is owned by another role",
    ),
}


@pytest.mark.parametrize("target", OWNERSHIP_CHANGES)
def test_script_refused_when_an_object_is_owned_by_another_role(
    pg_admin: PgConnection, apply_schema: ApplySchema, target: str
) -> None:
    apply_schema(pg_admin)
    statement, reason = OWNERSHIP_CHANGES[target]
    run(pg_admin, [f"CREATE ROLE {INTRUDER} NOLOGIN", statement])

    assert_script_refused(apply_schema, pg_admin, reason)


COLUMNS_DIFFER = "columns differ from format 1"
KEYS_DIFFER = "needs exactly a primary key on seq and a unique constraint on entry_hash"
NOT_A_TABLE = "is not a permanent ordinary table"
DROP_PKEY = f"ALTER TABLE {TABLE} DROP CONSTRAINT tracechain_entries_pkey"
DROP_UNIQUE = f"ALTER TABLE {TABLE} DROP CONSTRAINT tracechain_entries_entry_hash_key"
REORDERED_COLUMNS = (
    "ts text NOT NULL, seq bigint NOT NULL PRIMARY KEY, format_version integer"
    " NOT NULL, trace_id text NOT NULL, span_id text NOT NULL, parent_span_id text,"
    " actor text NOT NULL, action text NOT NULL, status text NOT NULL,"
    " error_code text, duration_ms bigint, attrs jsonb NOT NULL,"
    " prev_hash text NOT NULL, entry_hash text NOT NULL UNIQUE"
)
VIEW_COLUMNS = (
    "SELECT 1::integer AS format_version, 1::bigint AS seq, ''::text AS ts,"
    " ''::text AS trace_id, ''::text AS span_id, NULL::text AS parent_span_id,"
    " ''::text AS actor, ''::text AS action, ''::text AS status,"
    " NULL::text AS error_code, NULL::bigint AS duration_ms, '{}'::jsonb AS attrs,"
    " ''::text AS prev_hash, ''::text AS entry_hash"
)
STRUCTURES = {
    "no-unique-entry-hash": ([DROP_UNIQUE], KEYS_DIFFER),
    "deferrable-unique-entry-hash": (
        [DROP_UNIQUE, f"ALTER TABLE {TABLE} ADD UNIQUE (entry_hash) DEFERRABLE"],
        KEYS_DIFFER,
    ),
    "unique-on-two-columns": (
        [DROP_UNIQUE, f"ALTER TABLE {TABLE} ADD UNIQUE (entry_hash, seq)"],
        KEYS_DIFFER,
    ),
    "no-primary-key": ([DROP_PKEY], KEYS_DIFFER),
    "primary-key-on-entry-hash": (
        [DROP_PKEY, f"ALTER TABLE {TABLE} ADD PRIMARY KEY (entry_hash)"],
        KEYS_DIFFER,
    ),
    "extra-unique-on-ts": ([f"ALTER TABLE {TABLE} ADD UNIQUE (ts)"], KEYS_DIFFER),
    "nullable-seq": (
        [DROP_PKEY, f"ALTER TABLE {TABLE} ALTER COLUMN seq DROP NOT NULL"],
        COLUMNS_DIFFER,
    ),
    "nullable-actor": (
        [f"ALTER TABLE {TABLE} ALTER COLUMN actor DROP NOT NULL"],
        COLUMNS_DIFFER,
    ),
    "not-null-error-code": (
        [f"ALTER TABLE {TABLE} ALTER COLUMN error_code SET NOT NULL"],
        COLUMNS_DIFFER,
    ),
    "attrs-as-json": (
        [f"ALTER TABLE {TABLE} ALTER COLUMN attrs TYPE json"],
        COLUMNS_DIFFER,
    ),
    "seq-as-integer": (
        [f"ALTER TABLE {TABLE} ALTER COLUMN seq TYPE integer"],
        COLUMNS_DIFFER,
    ),
    "ts-as-varchar": (
        [f"ALTER TABLE {TABLE} ALTER COLUMN ts TYPE varchar(30)"],
        COLUMNS_DIFFER,
    ),
    "missing-column": (
        [f"ALTER TABLE {TABLE} DROP COLUMN duration_ms"],
        COLUMNS_DIFFER,
    ),
    "extra-column": ([f"ALTER TABLE {TABLE} ADD COLUMN note text"], COLUMNS_DIFFER),
    "renamed-column": (
        [f"ALTER TABLE {TABLE} RENAME COLUMN actor TO agent"],
        COLUMNS_DIFFER,
    ),
    "reordered-columns": (
        [
            f"DROP TABLE {TABLE}",
            f"CREATE TABLE {TABLE} ({REORDERED_COLUMNS})",
            f"ALTER TABLE {TABLE} OWNER TO {OWNER}",
        ],
        COLUMNS_DIFFER,
    ),
    "identity-seq": (
        [f"ALTER TABLE {TABLE} ALTER COLUMN seq ADD GENERATED ALWAYS AS IDENTITY"],
        COLUMNS_DIFFER,
    ),
    "unlogged-table": ([f"ALTER TABLE {TABLE} SET UNLOGGED"], NOT_A_TABLE),
    "view-instead-of-table": (
        [
            f"DROP TABLE {TABLE}",
            f"CREATE VIEW {TABLE} AS {VIEW_COLUMNS}",
            f"ALTER VIEW {TABLE} OWNER TO {OWNER}",
        ],
        NOT_A_TABLE,
    ),
}


@pytest.mark.parametrize("structure", STRUCTURES)
def test_script_refused_when_the_table_structure_differs(
    pg_admin: PgConnection, apply_schema: ApplySchema, structure: str
) -> None:
    apply_schema(pg_admin)
    statements, reason = STRUCTURES[structure]
    run(pg_admin, statements)

    assert_script_refused(
        apply_schema, pg_admin, f"tracechain.tracechain_entries {reason}"
    )


def test_script_refusal_keeps_existing_rows(
    pg_admin: PgConnection,
    apply_schema: ApplySchema,
    pg_tracechain: TracechainDsns,
    pg_writer: PgConnection,
) -> None:
    insert_entry(pg_writer)
    run(pg_admin, [DROP_UNIQUE])

    assert_script_refused(apply_schema, pg_admin, KEYS_DIFFER)
    assert len(rows(pg_admin)) == 1


# Security review I3: the three roles are members of no role.

SUPERUSER_GROUP = "tracechain_test_superuser_group"
OTHER_GROUPS = {
    "pg-write-all-data": ([], "pg_write_all_data"),
    "superuser-role": (
        [f"CREATE ROLE {SUPERUSER_GROUP} SUPERUSER NOLOGIN"],
        SUPERUSER_GROUP,
    ),
    "plain-role": ([f"CREATE ROLE {INTRUDER} NOLOGIN"], INTRUDER),
}


@pytest.mark.parametrize("applied", [False, True], ids=["clean", "applied"])
@pytest.mark.parametrize("group", OTHER_GROUPS)
@pytest.mark.parametrize("role", GROUP_ROLES)
def test_script_refused_when_a_role_is_member_of_another_role(
    pg_admin: PgConnection,
    apply_schema: ApplySchema,
    role: str,
    group: str,
    applied: bool,
) -> None:
    if applied:
        apply_schema(pg_admin)
    else:
        pg_admin.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(role)))
    statements, group_role = OTHER_GROUPS[group]
    run(pg_admin, [*statements, f"GRANT {group_role} TO {role}"])

    assert_script_refused(
        apply_schema, pg_admin, f"role {role} is a member of another role"
    )


# Security review I2: what the script would leave in place is refused, not kept.

OTHER_ROLES = (
    "a role other than tracechain_owner, tracechain_writer and tracechain_reader"
)
HAS_A_RULE = "tracechain.tracechain_entries has a rule"
HAS_A_TRIGGER = "tracechain.tracechain_entries has a trigger other than the three"
HAS_RLS = "tracechain.tracechain_entries has row level security enabled or forced"
HAS_INHERITANCE = "tracechain.tracechain_entries has a parent or a child table"
TABLE_GRANT = f"tracechain.tracechain_entries grants a privilege to {OTHER_ROLES}"
SCHEMA_GRANT = f"schema tracechain grants a privilege to {OTHER_ROLES}"
DROP_ROW_FUNCTION = (
    "CREATE FUNCTION tracechain.test_drop_row() RETURNS trigger LANGUAGE plpgsql"
    " AS $$ BEGIN RETURN NULL; END $$"
)
DROP_ROW_TRIGGER = (
    f"CREATE TRIGGER test_drop_row BEFORE INSERT ON {TABLE}"
    " FOR EACH ROW EXECUTE FUNCTION tracechain.test_drop_row()"
)
CREATE_INTRUDER = f"CREATE ROLE {INTRUDER} NOLOGIN"
LEFT_IN_PLACE = {
    "rule-insert-instead-nothing": (
        [f"CREATE RULE test_insert_nothing AS ON INSERT TO {TABLE} DO INSTEAD NOTHING"],
        HAS_A_RULE,
    ),
    "rule-update-also-notify": (
        [
            f"CREATE RULE test_notify AS ON UPDATE TO {TABLE}"
            " DO ALSO NOTIFY test_channel"
        ],
        HAS_A_RULE,
    ),
    "trigger-before-insert-returning-null": (
        [DROP_ROW_FUNCTION, DROP_ROW_TRIGGER],
        HAS_A_TRIGGER,
    ),
    "trigger-extra-disabled": (
        [
            DROP_ROW_FUNCTION,
            DROP_ROW_TRIGGER,
            f"ALTER TABLE {TABLE} DISABLE TRIGGER test_drop_row",
        ],
        HAS_A_TRIGGER,
    ),
    "constraint-trigger": (
        [
            DROP_ROW_FUNCTION,
            f"CREATE CONSTRAINT TRIGGER test_drop_row AFTER INSERT ON {TABLE}"
            " DEFERRABLE INITIALLY DEFERRED FOR EACH ROW"
            " EXECUTE FUNCTION tracechain.test_drop_row()",
        ],
        HAS_A_TRIGGER,
    ),
    "rls-enabled": ([f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY"], HAS_RLS),
    "rls-forced-only": ([f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY"], HAS_RLS),
    "parent-table": (
        [
            "CREATE TABLE tracechain.test_parent ()",
            f"ALTER TABLE {TABLE} INHERIT tracechain.test_parent",
        ],
        HAS_INHERITANCE,
    ),
    "child-table": (
        [f"CREATE TABLE tracechain.test_child () INHERITS ({TABLE})"],
        HAS_INHERITANCE,
    ),
    "table-select-to-other-role": (
        [CREATE_INTRUDER, f"GRANT SELECT ON {TABLE} TO {INTRUDER}"],
        TABLE_GRANT,
    ),
    "table-trigger-to-other-role": (
        [CREATE_INTRUDER, f"GRANT TRIGGER ON {TABLE} TO {INTRUDER}"],
        TABLE_GRANT,
    ),
    "table-select-to-a-login-member": (
        [f"GRANT SELECT ON {TABLE} TO {WRITER_LOGIN}"],
        TABLE_GRANT,
    ),
    "column-select-to-other-role": (
        [CREATE_INTRUDER, f"GRANT SELECT (actor) ON {TABLE} TO {INTRUDER}"],
        TABLE_GRANT,
    ),
    "schema-usage-to-other-role": (
        [CREATE_INTRUDER, f"GRANT USAGE ON SCHEMA tracechain TO {INTRUDER}"],
        SCHEMA_GRANT,
    ),
    "schema-create-to-other-role": (
        [CREATE_INTRUDER, f"GRANT CREATE ON SCHEMA tracechain TO {INTRUDER}"],
        SCHEMA_GRANT,
    ),
}


@pytest.mark.parametrize("case", LEFT_IN_PLACE)
def test_script_refused_when_the_table_has_what_the_script_would_keep(
    pg_admin: PgConnection,
    apply_schema: ApplySchema,
    pg_tracechain: TracechainDsns,
    pg_writer: PgConnection,
    case: str,
) -> None:
    insert_entry(pg_writer)
    statements, reason = LEFT_IN_PLACE[case]
    run(pg_admin, statements)

    assert_script_refused(apply_schema, pg_admin, reason)
    assert len(rows(pg_admin)) == 1


def test_replay_accepts_the_internal_triggers_of_a_foreign_key(
    pg_admin: PgConnection,
    apply_schema: ApplySchema,
    pg_tracechain: TracechainDsns,
    pg_writer: PgConnection,
) -> None:
    # A foreign key of another table adds internal triggers to the referenced table;
    # they cannot drop rows of the log and the script must not refuse them.
    insert_entry(pg_writer)
    pg_admin.execute(
        f"CREATE TABLE tracechain.test_reference (seq bigint REFERENCES {TABLE} (seq))"
    )
    internal = scalar(
        pg_admin,
        "SELECT count(*) FROM pg_catalog.pg_trigger"
        " WHERE tgrelid = pg_catalog.to_regclass(%s) AND tgisinternal",
        (TABLE,),
    )
    assert internal != 0
    before = catalogue(pg_admin)

    apply_schema(pg_admin)

    assert catalogue(pg_admin) == before
    assert_catalogue_facts_but_internal_triggers(pg_admin)


def assert_catalogue_facts_but_internal_triggers(conn: PgConnection) -> None:
    """The three triggers of the script are present, enabled always, and nothing else
    that is not internal."""
    triggers = conn.execute(
        "SELECT tgname, tgenabled, tgtype::integer FROM pg_catalog.pg_trigger"
        " WHERE tgrelid = pg_catalog.to_regclass(%s) AND NOT tgisinternal",
        (TABLE,),
    ).fetchall()
    assert set(triggers) == EXPECTED_TRIGGERS


# The packaged script.


def test_schema_sql_returns_the_packaged_file() -> None:
    packaged = Path(tracechain.__file__).parent / "sql" / "schema_v1.sql"
    source = (
        Path(__file__).parents[1]
        / "src"
        / "jalonia"
        / "tracechain"
        / "sql"
        / "schema_v1.sql"
    )
    text = schema_sql()
    assert text == packaged.read_text(encoding="utf-8")
    assert text == source.read_text(encoding="utf-8")
    statements = [
        line
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("--")
    ]
    # One transaction: BEGIN first, COMMIT last, nothing outside.
    assert statements[0] == "BEGIN;"
    assert statements[-1] == "COMMIT;"
    assert text.count("\nBEGIN;\n") == 1
    assert text.count("\nCOMMIT;\n") == 1
    assert "\u2014" not in text
