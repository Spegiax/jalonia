# tracechain V1 - s03 Storage and append - choices made by the orchestration (D95)

One line per point: what was chosen, why, how to undo.

| # | Chosen | Why | How to undo |
| --- | --- | --- | --- |
| R1 | The first commit of the branch also marks `ci/docs-only-skip` as Done (#6) in `docs/specs/README.md`, with s02 | PR #6 is merged into `develop`; the status was stale | Revert the line in that commit |
| R2 | No `CHECK` constraint on the format of the columns | Validity is decided by `build_entry` on append and by `verify` (s04); a second rule set in SQL could drift from format 1 | Add the constraints to `schema_v1.sql` |
| R3 | Statement-level triggers, set `ENABLE ALWAYS` | A row-level trigger does not fire on an UPDATE or DELETE that matches no row; `ENABLE ALWAYS` keeps them active under `session_replication_role = replica` | Row-level triggers, plain `ENABLE` |
| R4 | Isolation forced to `READ COMMITTED`, `synchronous_commit = on` and `search_path = pg_catalog, pg_temp` in each append transaction, over any setting of the administrator | A database default of `REPEATABLE READ` would read a stale last entry; `synchronous_commit = off` could lose acknowledged entries on a crash | Remove the two `SET` statements |
| R5 | `lock_timeout` 10 s and `connect_timeout` 10 s by default, keyword arguments of `Journal` | An append never waits forever; a blocked lock raises `JournalError` | Change the defaults or remove the arguments |
| R6 | Caller fields validated by a first `build_entry` before any database access | An invalid input never opens a connection or takes the lock | Validate only inside the transaction |
| R7 | A malformed last row is reported as `JournalError`, not `EntryValidationError` | It is a database state, not a caller error | Let the `EntryValidationError` through |
| R8 | Time source as a private module function, replaced in TC-30 | No test parameter in the public API | Add a `clock` argument to `Journal` |
| R9 | TC-29 restarts the database through a command in `TRACECHAIN_TEST_PG_RESTART`, run without a shell; missing variable fails the test | Same deny-by-default rule as `TRACECHAIN_TEST_DSN`; CI and local runs differ only by the command | Remove the variable and the test step |
