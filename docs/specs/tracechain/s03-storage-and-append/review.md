# tracechain V1 - s03 Storage and append - choices made by the orchestration (D95)

One line per point: what was chosen, why, how to undo.

| # | Chosen | Why | How to undo |
| --- | --- | --- | --- |
| R1 | The first commit of the branch also marks `ci/docs-only-skip` as Done (#6) in `docs/specs/README.md`, with s02 | PR #6 is merged into `develop`; the status was stale | Revert the line in that commit |
| R2 | No `CHECK` constraint on the format of the columns | Validity is decided by `build_entry` on append and by `verify` (s04); a second rule set in SQL could drift from format 1 | Add the constraints to `schema_v1.sql` |
| R3 | Statement-level triggers, set `ENABLE ALWAYS` | A row-level trigger does not fire on an UPDATE or DELETE that matches no row; `ENABLE ALWAYS` keeps them active under `session_replication_role = replica` | Row-level triggers, plain `ENABLE` |
| R4 | Isolation forced to `READ COMMITTED`, `synchronous_commit = on` and `search_path = pg_catalog, pg_temp` in each append transaction, over any setting of the administrator | A database default of `REPEATABLE READ` would read a stale last entry; `synchronous_commit = off` could lose acknowledged entries on a crash | Remove the `SET` statements |
| R5 | `lock_timeout` 10 s and `connect_timeout` 10 s by default, keyword arguments of `Journal` | An append never waits forever; a blocked lock raises `JournalError` | Change the defaults or remove the arguments |
| R6 | Caller fields validated by a first `build_entry` before any database access | An invalid input never opens a connection or takes the lock | Validate only inside the transaction |
| R7 | A malformed last row is reported as `JournalError`, not `EntryValidationError` | It is a database state, not a caller error | Let the `EntryValidationError` through |
| R8 | Time source as a private module function, replaced in TC-30 | No test parameter in the public API | Add a `clock` argument to `Journal` |
| R9 | TC-29 restarts the database through a command in `TRACECHAIN_TEST_PG_RESTART`, run without a shell; missing variable fails the test | Same deny-by-default rule as `TRACECHAIN_TEST_DSN`; CI and local runs differ only by the command | Remove the variable and the test step |
| R10 | Fixed custom SQLSTATEs: `TC001` raised by the append-only triggers, `TC002` raised by every refusal of `schema_v1.sql` (class `TC` is implementation-defined) | Tests assert each refusal by its own code, apart from `42501` | Change the codes in the script and in `test_schema.py` |
| R11 | The script also refuses to run when `tracechain_reader` is a member of `tracechain_writer` | Such a membership gives the reader INSERT (TC-10) | Remove the check from the `$checks$` block |
| R12 | The structure check also requires a permanent ordinary table (no view, no `UNLOGGED`), no identity or generated column, non-deferrable keys, and exactly the two key constraints (no other `PRIMARY KEY` or `UNIQUE`) | An `UNLOGGED` table loses entries on a crash; a view or a deferrable key weakens the barrier against forks | Remove those conditions from the `$structure$` block |
| R13 | The script raises `TC002` when it is not run by a superuser and when `tracechain.tracechain_refuse_change` is owned by another role | Explicit reason instead of a later `CREATE ROLE` or "must be owner" error | Remove the two checks |
| R14 | On every run the script revokes all privileges of `PUBLIC`, the writer and the reader on the schema and the table before granting, and revokes `EXECUTE` on the trigger function from `PUBLIC` | A replay removes extra grants (column-level included), not only restores missing ones | Remove the `REVOKE` lines |
| R15 | DB fixtures `pg_admin`, `apply_schema`, `pg_tracechain`, `pg_writer`, `pg_reader`: before and after each test, `pg_admin` drops the schema `tracechain` and every role whose name starts with `tracechain_`; `TRACECHAIN_TEST_DSN` must name a superuser for them | Roles are cluster-wide; tests stay isolated and leave the cluster clean | Narrow the cleanup to named roles |
| R16 | Test login roles get a password from `secrets`, sent only as the SCRAM verifier computed by libpq (`encrypt_password`) | The password never appears in a statement, the server log or `pg_stat_activity` | Send `PASSWORD` with the plain value |
| R17 | `apply_schema` is a fixture and the role names are repeated as constants in `test_schema.py` | With `--import-mode=importlib`, test files cannot import `conftest` | Add the tests folder to `pythonpath` and import |

