-- tracechain storage, format 1 (contract B6; decisions D102, D103, D105).
--
-- Run by a superuser, in one transaction, with psql stopping on the first error:
--   psql -v ON_ERROR_STOP=1 -f schema_v1.sql
-- Without ON_ERROR_STOP, psql goes on after an error, the COMMIT becomes a rollback
-- and psql still exits 0: a failure reported as success.
--
-- Replayable: every object is created only if missing, the trigger function and the
-- triggers are replaced, the triggers are set ENABLE ALWAYS again and the privileges
-- are revoked and granted again, so a replay restores them.
--
-- Deny by default: the script raises SQLSTATE TC002 and changes nothing if it is not
-- run by a superuser, if the schema, the table or the trigger function exists with
-- another owner, if one of the three roles exists with SUPERUSER, BYPASSRLS, LOGIN,
-- CREATEROLE, CREATEDB or REPLICATION or is a member of any role, if the existing
-- table does not have exactly the structure below, or if it has a rule, a trigger
-- other than the three below, row level security, a parent or a child table, or if
-- the table, one of its columns or the schema grants a privilege to a role other than
-- the three (privileges of PUBLIC are revoked below, not refused).
--
-- The triggers raise SQLSTATE TC001 for UPDATE, DELETE and TRUNCATE, for every role,
-- superuser included (D102). No password and no login role here (D103): login
-- accounts are created apart and made members of tracechain_writer or
-- tracechain_reader.

BEGIN;

SET LOCAL search_path = pg_catalog, pg_temp;

-- 1. Checks on the existing state, before any change.
DO $checks$
DECLARE
    role_name text;
    found_owner text;
BEGIN
    IF pg_catalog.current_setting('is_superuser') <> 'on' THEN
        RAISE EXCEPTION 'tracechain schema refused: the script must be run by a superuser'
            USING ERRCODE = 'TC002';
    END IF;

    FOREACH role_name IN ARRAY ARRAY['tracechain_owner', 'tracechain_writer', 'tracechain_reader'] LOOP
        IF EXISTS (
            SELECT 1 FROM pg_catalog.pg_roles AS r
            WHERE r.rolname = role_name
                AND (r.rolsuper OR r.rolbypassrls OR r.rolcanlogin
                    OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication)
        ) THEN
            RAISE EXCEPTION 'tracechain schema refused: role % exists with SUPERUSER, BYPASSRLS, LOGIN, CREATEROLE, CREATEDB or REPLICATION', role_name
                USING ERRCODE = 'TC002';
        END IF;
    END LOOP;

    -- pg_has_role with MEMBER follows direct and indirect membership, INHERIT or not.
    FOREACH role_name IN ARRAY ARRAY['tracechain_writer', 'tracechain_reader'] LOOP
        IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles AS r WHERE r.rolname = role_name)
            AND EXISTS (SELECT 1 FROM pg_catalog.pg_roles AS r WHERE r.rolname = 'tracechain_owner')
            AND pg_catalog.pg_has_role(role_name, 'tracechain_owner', 'MEMBER')
        THEN
            RAISE EXCEPTION 'tracechain schema refused: role % is a member of tracechain_owner', role_name
                USING ERRCODE = 'TC002';
        END IF;
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles AS r WHERE r.rolname = 'tracechain_reader')
        AND EXISTS (SELECT 1 FROM pg_catalog.pg_roles AS r WHERE r.rolname = 'tracechain_writer')
        AND pg_catalog.pg_has_role('tracechain_reader', 'tracechain_writer', 'MEMBER')
    THEN
        RAISE EXCEPTION 'tracechain schema refused: role tracechain_reader is a member of tracechain_writer'
            USING ERRCODE = 'TC002';
    END IF;

    -- The three roles are members of no role at all: a membership of a predefined
    -- role (pg_write_all_data) or of a superuser role would add privileges that the
    -- grants below do not show. Checked after the cases above, which name the role.
    FOREACH role_name IN ARRAY ARRAY['tracechain_owner', 'tracechain_writer', 'tracechain_reader'] LOOP
        IF EXISTS (
            SELECT 1
            FROM pg_catalog.pg_auth_members AS a
            JOIN pg_catalog.pg_roles AS r ON r.oid = a.member
            WHERE r.rolname = role_name
        ) THEN
            RAISE EXCEPTION 'tracechain schema refused: role % is a member of another role', role_name
                USING ERRCODE = 'TC002';
        END IF;
    END LOOP;

    SELECT r.rolname INTO found_owner
    FROM pg_catalog.pg_namespace AS n
    JOIN pg_catalog.pg_roles AS r ON r.oid = n.nspowner
    WHERE n.nspname = 'tracechain';
    IF FOUND AND found_owner <> 'tracechain_owner' THEN
        RAISE EXCEPTION 'tracechain schema refused: schema tracechain is owned by another role'
            USING ERRCODE = 'TC002';
    END IF;

    SELECT r.rolname INTO found_owner
    FROM pg_catalog.pg_class AS c
    JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
    JOIN pg_catalog.pg_roles AS r ON r.oid = c.relowner
    WHERE n.nspname = 'tracechain' AND c.relname = 'tracechain_entries';
    IF FOUND AND found_owner <> 'tracechain_owner' THEN
        RAISE EXCEPTION 'tracechain schema refused: relation tracechain.tracechain_entries is owned by another role'
            USING ERRCODE = 'TC002';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_catalog.pg_proc AS p
        JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace
        JOIN pg_catalog.pg_roles AS r ON r.oid = p.proowner
        WHERE n.nspname = 'tracechain' AND p.proname = 'tracechain_refuse_change'
            AND r.rolname <> 'tracechain_owner'
    ) THEN
        RAISE EXCEPTION 'tracechain schema refused: function tracechain.tracechain_refuse_change is owned by another role'
            USING ERRCODE = 'TC002';
    END IF;
END
$checks$;

-- 2. Roles, without login and without password (D103).
DO $roles$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'tracechain_owner') THEN
        CREATE ROLE tracechain_owner NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'tracechain_writer') THEN
        CREATE ROLE tracechain_writer NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'tracechain_reader') THEN
        CREATE ROLE tracechain_reader NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
END
$roles$;

-- 3. Schema, owned by tracechain_owner (D105). Everything after is done as the owner.
CREATE SCHEMA IF NOT EXISTS tracechain AUTHORIZATION tracechain_owner;

SET LOCAL ROLE tracechain_owner;

CREATE TABLE IF NOT EXISTS tracechain.tracechain_entries (
    format_version integer NOT NULL,
    seq bigint NOT NULL,
    ts text NOT NULL,
    trace_id text NOT NULL,
    span_id text NOT NULL,
    parent_span_id text NULL,
    actor text NOT NULL,
    action text NOT NULL,
    status text NOT NULL,
    error_code text NULL,
    duration_ms bigint NULL,
    attrs jsonb NOT NULL,
    prev_hash text NOT NULL,
    entry_hash text NOT NULL,
    CONSTRAINT tracechain_entries_pkey PRIMARY KEY (seq),
    CONSTRAINT tracechain_entries_entry_hash_key UNIQUE (entry_hash)
);

-- 4. Structure check. CREATE TABLE IF NOT EXISTS alone would accept an existing table
-- without these protections and report success. Also refused, because the script would
-- leave them in place: a rule, a trigger other than the three of step 5, row level
-- security, inheritance, and a privilege granted to a role other than the three.
DO $structure$
DECLARE
    table_oid oid;
    expected text[] := ARRAY[
        'format_version integer NOT NULL',
        'seq bigint NOT NULL',
        'ts text NOT NULL',
        'trace_id text NOT NULL',
        'span_id text NOT NULL',
        'parent_span_id text NULL',
        'actor text NOT NULL',
        'action text NOT NULL',
        'status text NOT NULL',
        'error_code text NULL',
        'duration_ms bigint NULL',
        'attrs jsonb NOT NULL',
        'prev_hash text NOT NULL',
        'entry_hash text NOT NULL'
    ];
    found_columns text[];
    keys text[];
BEGIN
    SELECT c.oid INTO table_oid
    FROM pg_catalog.pg_class AS c
    JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
    WHERE n.nspname = 'tracechain' AND c.relname = 'tracechain_entries'
        AND c.relkind = 'r' AND c.relpersistence = 'p';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'tracechain schema refused: tracechain.tracechain_entries is not a permanent ordinary table'
            USING ERRCODE = 'TC002';
    END IF;

    SELECT pg_catalog.array_agg(
        pg_catalog.concat_ws(' ',
            a.attname::text,
            pg_catalog.format_type(a.atttypid, a.atttypmod),
            CASE WHEN a.attnotnull THEN 'NOT NULL' ELSE 'NULL' END,
            CASE WHEN a.attidentity <> '' THEN 'IDENTITY' END,
            CASE WHEN a.attgenerated <> '' THEN 'GENERATED' END)
        ORDER BY a.attnum)
    INTO found_columns
    FROM pg_catalog.pg_attribute AS a
    WHERE a.attrelid = table_oid AND a.attnum > 0 AND NOT a.attisdropped;
    IF found_columns IS DISTINCT FROM expected THEN
        RAISE EXCEPTION 'tracechain schema refused: tracechain.tracechain_entries columns differ from format 1'
            USING ERRCODE = 'TC002';
    END IF;

    SELECT pg_catalog.array_agg(k.description ORDER BY k.description) INTO keys
    FROM (
        SELECT pg_catalog.concat_ws(' ',
            con.contype::text,
            (SELECT pg_catalog.string_agg(a.attname::text, ',' ORDER BY u.ord)
             FROM pg_catalog.unnest(con.conkey) WITH ORDINALITY AS u(attnum, ord)
             JOIN pg_catalog.pg_attribute AS a
                 ON a.attrelid = con.conrelid AND a.attnum = u.attnum),
            CASE WHEN con.condeferrable THEN 'DEFERRABLE' END) AS description
        FROM pg_catalog.pg_constraint AS con
        WHERE con.conrelid = table_oid AND con.contype IN ('p', 'u')
    ) AS k;
    IF keys IS DISTINCT FROM ARRAY['p seq', 'u entry_hash'] THEN
        RAISE EXCEPTION 'tracechain schema refused: tracechain.tracechain_entries needs exactly a primary key on seq and a unique constraint on entry_hash'
            USING ERRCODE = 'TC002';
    END IF;

    -- A rule (DO INSTEAD NOTHING on INSERT, for instance) rewrites the statements.
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_rewrite AS w WHERE w.ev_class = table_oid) THEN
        RAISE EXCEPTION 'tracechain schema refused: tracechain.tracechain_entries has a rule'
            USING ERRCODE = 'TC002';
    END IF;

    -- Internal triggers (foreign keys of other tables) are left out; any other trigger,
    -- enabled or not, could drop or change rows. The three of step 5 are replaced.
    IF EXISTS (
        SELECT 1 FROM pg_catalog.pg_trigger AS t
        WHERE t.tgrelid = table_oid AND NOT t.tgisinternal
            AND t.tgname NOT IN ('tracechain_entries_no_update',
                'tracechain_entries_no_delete', 'tracechain_entries_no_truncate')
    ) THEN
        RAISE EXCEPTION 'tracechain schema refused: tracechain.tracechain_entries has a trigger other than the three of the script'
            USING ERRCODE = 'TC002';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_catalog.pg_class AS c
        WHERE c.oid = table_oid AND (c.relrowsecurity OR c.relforcerowsecurity)
    ) THEN
        RAISE EXCEPTION 'tracechain schema refused: tracechain.tracechain_entries has row level security enabled or forced'
            USING ERRCODE = 'TC002';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_catalog.pg_inherits AS i
        WHERE i.inhrelid = table_oid OR i.inhparent = table_oid
    ) THEN
        RAISE EXCEPTION 'tracechain schema refused: tracechain.tracechain_entries has a parent or a child table'
            USING ERRCODE = 'TC002';
    END IF;

    -- Grantee 0 is PUBLIC: its privileges are revoked in step 6, so they are not refused.
    IF EXISTS (
        SELECT 1
        FROM pg_catalog.pg_class AS c,
            LATERAL pg_catalog.aclexplode(c.relacl) AS x
        WHERE c.oid = table_oid AND x.grantee <> 0
            AND x.grantee NOT IN (SELECT r.oid FROM pg_catalog.pg_roles AS r
                WHERE r.rolname IN ('tracechain_owner', 'tracechain_writer', 'tracechain_reader'))
    ) OR EXISTS (
        SELECT 1
        FROM pg_catalog.pg_attribute AS a,
            LATERAL pg_catalog.aclexplode(a.attacl) AS x
        WHERE a.attrelid = table_oid AND a.attnum > 0 AND x.grantee <> 0
            AND x.grantee NOT IN (SELECT r.oid FROM pg_catalog.pg_roles AS r
                WHERE r.rolname IN ('tracechain_owner', 'tracechain_writer', 'tracechain_reader'))
    ) THEN
        RAISE EXCEPTION 'tracechain schema refused: tracechain.tracechain_entries grants a privilege to a role other than tracechain_owner, tracechain_writer and tracechain_reader'
            USING ERRCODE = 'TC002';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_catalog.pg_namespace AS n,
            LATERAL pg_catalog.aclexplode(n.nspacl) AS x
        WHERE n.nspname = 'tracechain' AND x.grantee <> 0
            AND x.grantee NOT IN (SELECT r.oid FROM pg_catalog.pg_roles AS r
                WHERE r.rolname IN ('tracechain_owner', 'tracechain_writer', 'tracechain_reader'))
    ) THEN
        RAISE EXCEPTION 'tracechain schema refused: schema tracechain grants a privilege to a role other than tracechain_owner, tracechain_writer and tracechain_reader'
            USING ERRCODE = 'TC002';
    END IF;
END
$structure$;

-- 5. Trigger function and triggers (D102): refuse every role, superuser included.
CREATE OR REPLACE FUNCTION tracechain.tracechain_refuse_change()
    RETURNS trigger
    LANGUAGE plpgsql
    SECURITY INVOKER
    SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    RAISE EXCEPTION 'tracechain.tracechain_entries is append-only: % refused', TG_OP
        USING ERRCODE = 'TC001';
END
$function$;

REVOKE ALL ON FUNCTION tracechain.tracechain_refuse_change() FROM PUBLIC;

-- Statement level, so an UPDATE or DELETE that matches no row is refused too.
CREATE OR REPLACE TRIGGER tracechain_entries_no_update
    BEFORE UPDATE ON tracechain.tracechain_entries
    FOR EACH STATEMENT EXECUTE FUNCTION tracechain.tracechain_refuse_change();
CREATE OR REPLACE TRIGGER tracechain_entries_no_delete
    BEFORE DELETE ON tracechain.tracechain_entries
    FOR EACH STATEMENT EXECUTE FUNCTION tracechain.tracechain_refuse_change();
CREATE OR REPLACE TRIGGER tracechain_entries_no_truncate
    BEFORE TRUNCATE ON tracechain.tracechain_entries
    FOR EACH STATEMENT EXECUTE FUNCTION tracechain.tracechain_refuse_change();

-- CREATE OR REPLACE TRIGGER sets the mode to ENABLE (O), which
-- session_replication_role = replica skips: set ENABLE ALWAYS (A) every time.
ALTER TABLE tracechain.tracechain_entries ENABLE ALWAYS TRIGGER tracechain_entries_no_update;
ALTER TABLE tracechain.tracechain_entries ENABLE ALWAYS TRIGGER tracechain_entries_no_delete;
ALTER TABLE tracechain.tracechain_entries ENABLE ALWAYS TRIGGER tracechain_entries_no_truncate;

-- 6. Privileges, revoked then granted again, so a replay restores them exactly.
REVOKE ALL ON SCHEMA tracechain FROM PUBLIC, tracechain_writer, tracechain_reader;
REVOKE ALL ON TABLE tracechain.tracechain_entries FROM PUBLIC, tracechain_writer, tracechain_reader;
GRANT USAGE ON SCHEMA tracechain TO tracechain_writer, tracechain_reader;
GRANT INSERT, SELECT ON TABLE tracechain.tracechain_entries TO tracechain_writer;
GRANT SELECT ON TABLE tracechain.tracechain_entries TO tracechain_reader;

COMMIT;
