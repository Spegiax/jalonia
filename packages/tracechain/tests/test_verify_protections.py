"""Protection check of ``verify()`` on the real PostgreSQL (s04, ST2; B7, D88, D108).

Each case removes one protection on an intact chain of 10 entries (proved by
``check_chain`` in the same test), then asserts the in-process result of ``verify()``
run with the reader login (D107): ``PROTECTION_MISSING``, no ``seq``, the protection
named at the start of ``expected`` and what was found in ``found``. Roles created here
carry the ``tracechain_`` prefix, so the cleanup of conftest.py drops them. All values
are fictional.
"""

from collections.abc import Callable
from typing import Protocol

import pytest
from jalonia.tracechain import Journal
from jalonia.tracechain import _verify as verify_module
from jalonia.tracechain._verify import (
    Anomaly,
    Valid,
    VerifyError,
    expected_function_body,
    verify,
)
from psycopg import Connection, sql

PgConnection = Connection[tuple[object, ...]]
ChainCheck = Callable[[], int]

TABLE = "tracechain.tracechain_entries"
FUNCTION = "tracechain.tracechain_refuse_change()"
UPDATE_TRIGGER = "tracechain_entries_no_update"
# Name, event, tgtype of the same trigger re-created AFTER (BEFORE bit 2 removed).
TRIGGERS = (
    (UPDATE_TRIGGER, "UPDATE", 16),
    ("tracechain_entries_no_delete", "DELETE", 8),
    ("tracechain_entries_no_truncate", "TRUNCATE", 32),
)
OTHER_FUNCTION = (
    "CREATE FUNCTION tracechain.tracechain_test_other() RETURNS trigger"
    " LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp"
    " AS $body$ BEGIN RETURN NULL; END $body$"
)


class Dsn(Protocol):
    def reveal(self) -> str: ...


class TracechainDsns(Protocol):
    """What this file reads from the ``pg_tracechain`` fixture of conftest.py."""

    @property
    def reader(self) -> Dsn: ...


def append_entries(journal: Journal, n: int) -> None:
    for index in range(1, n + 1):
        journal.append(
            trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
            span_id=f"{index:016x}",
            parent_span_id=None,
            actor="agent:support",
            action="tool.requested",
            status="ok",
            attrs={"step": index},
        )


def recreate(name: str, definition: str) -> list[str]:
    """Replace a trigger with ``definition``, then set it ENABLE ALWAYS again."""
    return [
        f"CREATE OR REPLACE TRIGGER {name} {definition}",
        f"ALTER TABLE {TABLE} ENABLE ALWAYS TRIGGER {name}",
    ]


def trigger_cases() -> list[tuple[str, list[str], str, str]]:
    cases: list[tuple[str, list[str], str, str]] = []
    for name, event, after_type in TRIGGERS:
        protection = f"trigger {name}"
        cases += [
            (
                f"{name}-disabled",
                [f"ALTER TABLE {TABLE} DISABLE TRIGGER {name}"],
                protection,
                "mode D",
            ),
            (
                f"{name}-enable-origin",
                [f"ALTER TABLE {TABLE} ENABLE TRIGGER {name}"],
                protection,
                "mode O",
            ),
            (
                f"{name}-enable-replica",
                [f"ALTER TABLE {TABLE} ENABLE REPLICA TRIGGER {name}"],
                protection,
                "mode R",
            ),
            (
                f"{name}-dropped",
                [f"DROP TRIGGER {name} ON {TABLE}"],
                protection,
                "missing",
            ),
            (
                f"{name}-after",
                recreate(
                    name,
                    f"AFTER {event} ON {TABLE} FOR EACH STATEMENT"
                    f" EXECUTE FUNCTION {FUNCTION}",
                ),
                protection,
                f"tgtype {after_type},",
            ),
        ]
    update = f"trigger {UPDATE_TRIGGER}"
    cases += [
        (
            "update-for-each-row",
            recreate(
                UPDATE_TRIGGER,
                f"BEFORE UPDATE ON {TABLE} FOR EACH ROW EXECUTE FUNCTION {FUNCTION}",
            ),
            update,
            "tgtype 19",
        ),
        (
            "update-of-error-code",
            recreate(
                UPDATE_TRIGGER,
                f"BEFORE UPDATE OF error_code ON {TABLE} FOR EACH STATEMENT"
                f" EXECUTE FUNCTION {FUNCTION}",
            ),
            update,
            "columns 1,",
        ),
        (
            "update-when-false",
            recreate(
                UPDATE_TRIGGER,
                f"BEFORE UPDATE ON {TABLE} FOR EACH STATEMENT WHEN (false)"
                f" EXECUTE FUNCTION {FUNCTION}",
            ),
            update,
            "WHEN yes",
        ),
        (
            "update-other-function",
            [
                OTHER_FUNCTION,
                *recreate(
                    UPDATE_TRIGGER,
                    f"BEFORE UPDATE ON {TABLE} FOR EACH STATEMENT"
                    " EXECUTE FUNCTION tracechain.tracechain_test_other()",
                ),
            ],
            update,
            "function other tracechain.tracechain_test_other()",
        ),
        (
            "update-with-argument",
            recreate(
                UPDATE_TRIGGER,
                f"BEFORE UPDATE ON {TABLE} FOR EACH STATEMENT"
                " EXECUTE FUNCTION tracechain.tracechain_refuse_change('x')",
            ),
            update,
            "arguments 1",
        ),
    ]
    return cases


WRITER = "privileges of tracechain_writer"
FUNCTION_PROTECTION = f"function {FUNCTION}"

OTHER_CASES: list[tuple[str, list[str], str, str]] = [
    ("table-dropped", [f"DROP TABLE {TABLE}"], f"table {TABLE}", "missing"),
    (
        "table-unlogged",
        [f"ALTER TABLE {TABLE} SET UNLOGGED"],
        f"table {TABLE}",
        "relpersistence u",
    ),
    *(
        (
            f"writer-{privilege.lower()}",
            [f"GRANT {privilege} ON {TABLE} TO tracechain_writer"],
            WRITER,
            privilege,
        )
        for privilege in ("UPDATE", "DELETE", "TRUNCATE", "TRIGGER", "REFERENCES")
    ),
    (
        "writer-update-column",
        [f"GRANT UPDATE (status) ON {TABLE} TO tracechain_writer"],
        WRITER,
        "UPDATE",
    ),
    (
        "writer-references-column",
        [f"GRANT REFERENCES (seq) ON {TABLE} TO tracechain_writer"],
        WRITER,
        "REFERENCES",
    ),
    (
        "writer-select-on-columns-only",
        [
            "REVOKE SELECT ON tracechain.tracechain_entries FROM tracechain_writer",
            f"GRANT SELECT (seq) ON {TABLE} TO tracechain_writer",
        ],
        WRITER,
        "SELECT (columns only)",
    ),
    (
        "writer-member-of-pg-write-all-data",
        ["GRANT pg_write_all_data TO tracechain_writer"],
        WRITER,
        "UPDATE",
    ),
    (
        "writer-dropped",
        ["DROP OWNED BY tracechain_writer", "DROP ROLE tracechain_writer"],
        "role tracechain_writer",
        "missing",
    ),
    (
        "owner-dropped",
        [
            "REASSIGN OWNED BY tracechain_owner TO CURRENT_USER",
            "DROP OWNED BY tracechain_owner",
            "DROP ROLE tracechain_owner",
        ],
        "role tracechain_owner",
        "missing",
    ),
    (
        "function-dropped",
        [f"DROP FUNCTION {FUNCTION} CASCADE"],
        f"{FUNCTION_PROTECTION}: exists",
        "missing",
    ),
    (
        "function-empty-body",
        [
            f"CREATE OR REPLACE FUNCTION {FUNCTION} RETURNS trigger LANGUAGE plpgsql"
            " SECURITY INVOKER SET search_path = pg_catalog, pg_temp"
            " AS $body$ BEGIN RETURN NULL; END $body$"
        ],
        FUNCTION_PROTECTION,
        "body other",
    ),
    (
        "function-owner-changed",
        [
            "CREATE ROLE tracechain_test_other_owner NOLOGIN",
            f"ALTER FUNCTION {FUNCTION} OWNER TO tracechain_test_other_owner",
        ],
        FUNCTION_PROTECTION,
        "owner tracechain_test_other_owner",
    ),
    (
        "function-security-definer",
        [f"ALTER FUNCTION {FUNCTION} SECURITY DEFINER"],
        FUNCTION_PROTECTION,
        "SECURITY DEFINER",
    ),
    (
        "function-search-path-reset",
        [f"ALTER FUNCTION {FUNCTION} RESET search_path"],
        FUNCTION_PROTECTION,
        "config none",
    ),
    (
        "rls-enabled",
        [f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY"],
        f"row level security on {TABLE}",
        "enabled, not forced",
    ),
    (
        "rls-forced",
        [f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY"],
        f"row level security on {TABLE}",
        "disabled, forced",
    ),
    (
        "writer-member-of-superuser-without-inherit",
        [
            "CREATE ROLE tracechain_test_super SUPERUSER NOLOGIN",
            "GRANT tracechain_test_super TO tracechain_writer WITH INHERIT FALSE",
        ],
        "memberships of tracechain_writer",
        "tracechain_test_super",
    ),
    (
        "rule-on-insert-do-instead",
        [
            "CREATE RULE tracechain_test_divert AS ON INSERT TO"
            f" {TABLE} DO INSTEAD NOTHING"
        ],
        f"rules on {TABLE}",
        "tracechain_test_divert",
    ),
    (
        "before-insert-row-trigger",
        [
            OTHER_FUNCTION,
            f"CREATE TRIGGER tracechain_test_rewrite BEFORE INSERT ON {TABLE}"
            " FOR EACH ROW EXECUTE FUNCTION tracechain.tracechain_test_other()",
        ],
        f"other triggers on {TABLE}",
        "tracechain_test_rewrite",
    ),
]

# Grants that the reader login also receives (through tracechain_reader or PUBLIC):
# the protections are checked before the session role (B7), so they are reported.
READER = "privileges of tracechain_reader"
OTHER_CASES += [
    (
        "reader-insert",
        [f"GRANT INSERT ON {TABLE} TO tracechain_reader"],
        READER,
        "INSERT",
    ),
    (
        "reader-insert-column",
        [f"GRANT INSERT (seq) ON {TABLE} TO tracechain_reader"],
        READER,
        "INSERT",
    ),
    ("public-update", [f"GRANT UPDATE ON {TABLE} TO PUBLIC"], WRITER, "UPDATE"),
    (
        "public-insert-column",
        [f"GRANT INSERT (seq) ON {TABLE} TO PUBLIC"],
        READER,
        "INSERT",
    ),
    (
        "reader-dropped",
        ["DROP OWNED BY tracechain_reader", "DROP ROLE tracechain_reader"],
        "role tracechain_reader",
        "missing",
    ),
]

# Security review A: a parent table, a partitioned parent or a child table. Tables are
# created in the schema tracechain, which the cleanup of conftest.py drops.
PARENT = "tracechain.tracechain_test_parent"
OTHER_CASES += [
    (
        "schema-dropped",
        ["DROP SCHEMA tracechain CASCADE"],
        f"table {TABLE}: permanent ordinary table, not a partition",
        "missing",
    ),
    (
        "inherits-from-parent-with-update-granted",
        [
            f"CREATE TABLE {PARENT} (LIKE {TABLE})",
            f"ALTER TABLE {TABLE} INHERIT {PARENT}",
            f"GRANT UPDATE ON {PARENT} TO tracechain_writer",
        ],
        f"table {TABLE}: no parent or child table",
        "parents 1, children 0",
    ),
    (
        # PostgreSQL accepts it: the partitioned parent made by LIKE has no unique
        # constraint, and a partition may have more constraints than its parent.
        "attached-as-partition",
        [
            f"CREATE TABLE {PARENT} (LIKE {TABLE}) PARTITION BY RANGE (seq)",
            f"ALTER TABLE {PARENT} ATTACH PARTITION {TABLE}"
            " FOR VALUES FROM (MINVALUE) TO (MAXVALUE)",
            f"GRANT UPDATE ON {PARENT} TO tracechain_writer",
        ],
        f"table {TABLE}: permanent ordinary table, not a partition",
        "partition yes",
    ),
    (
        "child-table",
        [f"CREATE TABLE tracechain.tracechain_test_child () INHERITS ({TABLE})"],
        f"table {TABLE}: no parent or child table",
        "parents 0, children 1",
    ),
]

# Security review B: attributes of the three roles, members of the owner, functions
# owned by the owner.
OTHER_CASES += [
    *(
        (
            f"{role.removeprefix('tracechain_')}-{attribute.lower()}",
            [f"ALTER ROLE {role} {attribute}"],
            f"attributes of {role}",
            attribute,
        )
        for role, attribute in (
            ("tracechain_owner", "LOGIN"),
            ("tracechain_writer", "SUPERUSER"),
            ("tracechain_reader", "BYPASSRLS"),
            ("tracechain_writer", "CREATEROLE"),
            ("tracechain_reader", "CREATEDB"),
            ("tracechain_owner", "REPLICATION"),
        )
    ),
    (
        "owner-granted-to-a-login",
        [
            "CREATE ROLE tracechain_test_owner_login LOGIN",
            "GRANT tracechain_owner TO tracechain_test_owner_login",
        ],
        "members of tracechain_owner",
        "1 member(s)",
    ),
    (
        "security-definer-function-owned-by-owner",
        [
            "CREATE FUNCTION tracechain.tracechain_test_definer() RETURNS integer"
            " LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp"
            " AS $body$ SELECT 1 $body$",
            "ALTER FUNCTION tracechain.tracechain_test_definer()"
            " OWNER TO tracechain_owner",
        ],
        "functions owned by tracechain_owner",
        "tracechain.tracechain_test_definer()",
    ),
    (
        # In another schema: DROP OWNED BY tracechain_owner in the cleanup drops it.
        "procedure-in-public-owned-by-owner",
        [
            "CREATE PROCEDURE public.tracechain_test_procedure() LANGUAGE sql"
            " AS $body$ SELECT 1 $body$",
            "ALTER PROCEDURE public.tracechain_test_procedure()"
            " OWNER TO tracechain_owner",
        ],
        "functions owned by tracechain_owner",
        "public.tracechain_test_procedure()",
    ),
]

# Second security pass: owners of the table and of the schema (as step 1 of
# schema_v1.sql), given to a login member of the writer; the role found is not named.
# A relation that LOCK refuses, or a view, in place of the table.
OWNER_LOGIN = "tracechain_test_owner_login"
OTHER_CASES += [
    (
        "table-owned-by-a-writer-login",
        [
            f"CREATE ROLE {OWNER_LOGIN} LOGIN IN ROLE tracechain_writer",
            f"ALTER TABLE {TABLE} OWNER TO {OWNER_LOGIN}",
        ],
        f"owner of table {TABLE}: tracechain_owner",
        "another role",
    ),
    (
        "schema-owned-by-a-writer-login",
        [
            f"CREATE ROLE {OWNER_LOGIN} LOGIN IN ROLE tracechain_writer",
            f"ALTER SCHEMA tracechain OWNER TO {OWNER_LOGIN}",
        ],
        "owner of schema tracechain: tracechain_owner",
        "another role",
    ),
    (
        "table-replaced-by-a-sequence",
        [f"DROP TABLE {TABLE}", f"CREATE SEQUENCE {TABLE}"],
        f"table {TABLE}: permanent ordinary table, not a partition",
        "not a table or view",
    ),
    (
        "table-replaced-by-an-index",
        [
            f"DROP TABLE {TABLE}",
            "CREATE TABLE tracechain.tracechain_test_other (seq bigint)",
            "CREATE INDEX tracechain_entries ON tracechain.tracechain_test_other (seq)",
        ],
        f"table {TABLE}: permanent ordinary table, not a partition",
        "not a table or view",
    ),
    (
        "table-replaced-by-a-view",
        [
            f"DROP TABLE {TABLE}",
            f"CREATE VIEW {TABLE} AS SELECT 1 AS seq",
            f"GRANT SELECT ON {TABLE} TO tracechain_reader",
        ],
        f"table {TABLE}: permanent ordinary table, not a partition",
        "relkind v",
    ),
]

# Security review F. A trigger function in LANGUAGE sql cannot be created
# (PostgreSQL: SQL functions cannot return type trigger), so the language is changed
# in pg_proc directly, as a superuser can.
OTHER_CASES += [
    (
        "function-language-changed",
        [
            "UPDATE pg_catalog.pg_proc SET prolang = (SELECT l.oid FROM"
            " pg_catalog.pg_language AS l WHERE l.lanname = 'sql')"
            " WHERE oid = 'tracechain.tracechain_refuse_change()'"
            "::pg_catalog.regprocedure"
        ],
        FUNCTION_PROTECTION,
        "language sql",
    ),
    (
        "function-extra-setting",
        [f"ALTER FUNCTION {FUNCTION} SET work_mem = '64kB'"],
        FUNCTION_PROTECTION,
        "config other (2 settings)",
    ),
    (
        "reader-member-of-another-role",
        [
            "CREATE ROLE tracechain_test_group NOLOGIN",
            "GRANT tracechain_test_group TO tracechain_reader",
        ],
        "memberships of tracechain_reader",
        "tracechain_test_group",
    ),
    (
        "owner-member-of-another-role",
        [
            "CREATE ROLE tracechain_test_group NOLOGIN",
            "GRANT tracechain_test_group TO tracechain_owner",
        ],
        "memberships of tracechain_owner",
        "tracechain_test_group",
    ),
    (
        "reader-select-revoked",
        ["REVOKE SELECT ON tracechain.tracechain_entries FROM tracechain_reader"],
        READER,
        "none",
    ),
]

CASES = trigger_cases() + OTHER_CASES


def server_version(conn: PgConnection) -> int:
    row = conn.execute("SELECT pg_catalog.current_setting('server_version_num')")
    value = row.fetchone()
    assert value is not None
    return int(str(value[0]))


def apply_all(conn: PgConnection, statements: list[str]) -> None:
    for statement in statements:
        conn.execute(statement)


def assert_missing(result: object, protection: str, found: str) -> None:
    assert isinstance(result, Anomaly)
    assert result.type == "PROTECTION_MISSING"
    assert result.seq is None
    assert result.expected.startswith(f"{protection}")
    assert found in result.found
    assert result.expected.isascii()
    assert result.found.isascii()
    assert result.found.isprintable()


@pytest.mark.db
def test_intact_schema_is_valid(
    pg_tracechain: TracechainDsns, writer_journal: Journal, chain_check: ChainCheck
) -> None:
    append_entries(writer_journal, 10)
    assert chain_check() == 10
    result = verify(pg_tracechain.reader.reveal())
    assert isinstance(result, Valid)
    assert result.count == 10


@pytest.mark.db
@pytest.mark.parametrize(
    ("statements", "protection", "found"),
    [pytest.param(*case[1:], id=case[0]) for case in CASES],
)
def test_tc33_missing_protection_is_reported(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    chain_check: ChainCheck,
    statements: list[str],
    protection: str,
    found: str,
) -> None:
    append_entries(writer_journal, 10)
    assert chain_check() == 10
    apply_all(pg_admin, statements)
    assert_missing(verify(pg_tracechain.reader.reveal()), protection, found)


@pytest.mark.db
def test_tc33_writer_maintain_is_reported(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    chain_check: ChainCheck,
) -> None:
    if server_version(pg_admin) < 170000:
        pytest.skip("MAINTAIN exists from PostgreSQL 17")
    append_entries(writer_journal, 10)
    assert chain_check() == 10
    pg_admin.execute(f"GRANT MAINTAIN ON {TABLE} TO tracechain_writer")
    assert_missing(verify(pg_tracechain.reader.reveal()), WRITER, "MAINTAIN")


@pytest.mark.db
def test_tc33_writer_member_of_pg_maintain_is_reported(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    chain_check: ChainCheck,
) -> None:
    if server_version(pg_admin) < 170000:
        pytest.skip("pg_maintain exists from PostgreSQL 17")
    append_entries(writer_journal, 10)
    assert chain_check() == 10
    pg_admin.execute("GRANT pg_maintain TO tracechain_writer")
    result = verify(pg_tracechain.reader.reveal())
    # The privilege check (item 4) comes before the memberships (item 7).
    assert_missing(result, WRITER, "MAINTAIN")
    assert isinstance(result, Anomaly)
    assert result.found == "INSERT, MAINTAIN, SELECT"


@pytest.mark.db
def test_dropped_table_is_a_missing_protection(
    pg_tracechain: TracechainDsns, pg_admin: PgConnection
) -> None:
    # The lock of verify meets a missing table (UndefinedTable): exit 1, not 2.
    pg_admin.execute(f"DROP TABLE {TABLE}")
    assert verify(pg_tracechain.reader.reveal()) == Anomaly(
        "PROTECTION_MISSING",
        None,
        f"table {TABLE}: permanent ordinary table, not a partition",
        "missing",
    )


@pytest.mark.db
def test_catalogue_names_are_escaped_to_printable_ascii(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
) -> None:
    append_entries(writer_journal, 2)
    name = "tracechain_test_\x1b[2J_\u00e9"
    pg_admin.execute(
        sql.SQL("CREATE RULE {} AS ON INSERT TO {} DO INSTEAD NOTHING").format(
            sql.Identifier(name), sql.SQL(TABLE)
        )
    )
    result = verify(pg_tracechain.reader.reveal())
    assert_missing(result, f"rules on {TABLE}", "tracechain_test_\\x1b[2J_\\xe9")
    assert isinstance(result, Anomaly)
    assert "\x1b" not in result.found


@pytest.mark.db
def test_first_missing_protection_in_the_fixed_order(
    pg_tracechain: TracechainDsns, pg_admin: PgConnection
) -> None:
    apply_all(
        pg_admin,
        [
            f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY",
            f"ALTER TABLE {TABLE} DISABLE TRIGGER tracechain_entries_no_truncate",
            f"GRANT DELETE ON {TABLE} TO tracechain_writer",
        ],
    )
    result = verify(pg_tracechain.reader.reveal())
    assert_missing(result, "trigger tracechain_entries_no_truncate", "mode D")


@pytest.mark.db
def test_expected_body_is_the_installed_body(
    pg_tracechain: TracechainDsns, pg_admin: PgConnection
) -> None:
    body = expected_function_body()
    assert body.strip()
    assert "TC001" in body
    row = pg_admin.execute(
        "SELECT p.prosrc FROM pg_catalog.pg_proc AS p"
        " WHERE p.oid = 'tracechain.tracechain_refuse_change()'"
        "::pg_catalog.regprocedure"
    ).fetchone()
    assert row == (body,)


@pytest.mark.db
@pytest.mark.parametrize(
    "script",
    [
        pytest.param("", id="no-function"),
        pytest.param(
            "CREATE OR REPLACE FUNCTION tracechain.tracechain_refuse_change()"
            " RETURNS trigger AS $function$   $function$;",
            id="empty-body",
        ),
    ],
)
def test_body_not_found_in_schema_sql_is_an_error(
    pg_tracechain: TracechainDsns,
    monkeypatch: pytest.MonkeyPatch,
    script: str,
) -> None:
    monkeypatch.setattr(verify_module, "schema_sql", lambda: script)
    with pytest.raises(VerifyError) as caught:
        verify(pg_tracechain.reader.reveal())
    assert caught.value.step == "protections"
    assert caught.value.detail == "function body not found in schema_sql()"
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
