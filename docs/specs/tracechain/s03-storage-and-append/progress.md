# tracechain V1 - s03 Storage and append - progress

Plan: `plan.md` (approved by Victor on 2026-12-24). Branch: `feature/tracechain-s03-storage-and-append`.
Task start (UTC): 2026-12-24T14:11:54Z. PR opened (UTC): 2026-12-24T17:56:26Z.

| Subtask | Level | Status | Commit |
| --- | --- | --- | --- |
| ST1 - Schema, roles, triggers | Critical | Done | 8beffa0 |
| ST2 - Journal.append | Critical | Done | 212c663 |
| ST3 - Concurrency and kill tests | Critical | Done | 6fe87db |
| ST4 - Restart test and CI restart command | Standard | Done | 7a5a1c3 |
| Review fixes (security review I1 to I3, M1, M3; code review B1) | Critical | Done | - |

## Mutation checks

One line per mutation: subtask, mutation made by hand, test that failed.

- ST1, `UPDATE` added to the writer's `GRANT`: `test_tc09_writer_cannot_change_rows[update]`, `test_tc09_writer_cannot_upsert` and `test_replay_restores_privileges_and_triggers[*]` fail.
- ST1, trigger `tracechain_entries_no_delete` removed from the script: `test_tc09_owner_is_refused_by_the_triggers[delete]`, `test_superuser_is_refused_by_the_triggers[delete]` and `test_replica_mode_does_not_skip_the_triggers[delete]` fail.
- ST1, plain `ENABLE TRIGGER` instead of `ENABLE ALWAYS TRIGGER`: `test_replica_mode_does_not_skip_the_triggers[update|delete|truncate]` and the catalogue checks of `test_replay_restores_privileges_and_triggers` fail.
- ST1, the `ENABLE ALWAYS` lines after `CREATE OR REPLACE TRIGGER` removed: `test_replica_mode_does_not_skip_the_triggers[update|delete|truncate]` fails.
- ST1, structure check (`DO $structure$` block) removed: `test_script_refused_when_the_table_structure_differs[*]` fails.
- ST1, row-level instead of statement-level `UPDATE` and `DELETE` triggers: `test_statement_level_triggers_refuse_changes_matching_no_row[update|delete-*]` fails.
- ST1, `REVOKE ALL` before the grants removed: `test_replay_restores_privileges_and_triggers[writer-update-granted]` (and five other extra-grant cases) fails.
- ST1, membership check on `tracechain_owner` disabled: `test_script_refused_when_a_role_is_member_of_a_stronger_one[*-tracechain_owner-*]` fails.
- ST2, advisory lock statement removed: `test_append_waits_for_the_lock_and_reads_the_holder_commit[None|repeatable read|serializable]` and `test_lock_timeout_raises_and_writes_nothing` fail.
- ST2, `REPEATABLE READ` instead of `READ COMMITTED`: every append fails at step `configure` (read-back check); with the check also changed to accept it, `test_append_waits_for_the_lock_and_reads_the_holder_commit[*]` (stale read, `UniqueViolation`) and `test_append_overrides_hostile_role_settings` fail.
- ST2, lock and read in one statement (CTE): `test_append_waits_for_the_lock_and_reads_the_holder_commit[*]` (stale read, `UniqueViolation`) and `test_lock_timeout_raises_and_writes_nothing` fail. ST3 TC-08 covers it again under real concurrency.
- ST2, `lock_timeout` setting and its check removed: `test_lock_timeout_raises_and_writes_nothing` (append waited past the timeout) and `test_append_overrides_hostile_role_settings` fail.
- ST2, `synchronous_commit` setting and its check removed: `test_append_overrides_hostile_role_settings` fails.
- ST2, `search_path` setting and its check removed: `test_append_overrides_hostile_role_settings` fails. `pg_catalog.` qualification of the lock function removed alone: no test fails, by design (the local `search_path` puts `pg_catalog` first, a second layer); both removed: `test_decoy_table_and_function_earlier_in_search_path_are_not_used` and `test_append_overrides_hostile_role_settings` fail.
- ST2, `JournalError` raised inside the `except` block (with and without `from None`): the three `test_tc11_unavailable_database_raises_without_leaking_the_conninfo[*]`, `test_tc11_reader_conninfo_is_refused_and_writes_nothing`, `test_lock_timeout_raises_and_writes_nothing` and `test_commit_failure_raises_append_outcome_unknown` fail (`__context__` set).
- ST2, `attrs=None` not mapped to `{}`: `test_attrs_none_is_stored_as_an_empty_object` and every test appending without `attrs` fail.
- ST2, failure at `COMMIT` raised as plain `JournalError`: `test_commit_failure_raises_append_outcome_unknown` fails.
- ST3, advisory lock statement removed: `test_tc08_parallel_appends_have_no_gap_and_no_duplicate` (children report `JournalError` at step `insert`, `UniqueViolation`: the primary key refuses the fork), `test_tc28_writer_killed_inside_an_append_writes_nothing` (the child never holds the lock in the trigger and its append commits) and `test_tc31_writers_killed_at_random_leave_no_gap_and_no_fork` (writers fail on their own with `UniqueViolation`) fail.
- ST3, lock and read in one statement (`WITH ... MATERIALIZED` lock, then the last row read in the same statement): `test_tc08_*` and `test_tc31_*` fail (`JournalError` at step `insert`, `UniqueViolation`, stale read); `test_tc28_*` passes, by design (one writer).
- ST3, `autocommit=True` in `psycopg.connect` (each statement commits alone, so the lock ends with its statement and the `INSERT` commits even if the client dies): every append fails at step `configure` (read-back of the local settings); with the read-back check also disabled, the three ST3 tests fail (TC-28: the child never holds the lock in the trigger and exits 0, its row committed; TC-08 and TC-31: `UniqueViolation`).
- ST4, restart command replaced by a no-op (`TRACECHAIN_TEST_PG_RESTART=true`): `test_tc29_appends_continue_after_a_database_restart` fails on the unchanged `pg_postmaster_start_time()`.
- ST4, `TRACECHAIN_TEST_PG_RESTART` unset: `test_tc29_*` ends in a setup error ("is not set"), not a skip; same with a blank value.
- Review fix I1, `rowcount` check after the `INSERT` removed: `test_insert_that_writes_no_row_raises_and_writes_nothing[rule-do-instead-nothing|trigger-returning-null]` fail (the append reports success, no row written).
- Review fix I2, `ONLY` removed from the last-row query of `_journal.py`: `test_last_entry_is_read_from_the_table_only` fails (seq 42 read from the child table); `ONLY` removed from the chain query of `conftest.py`: the same test fails in `check_chain` (seq 41 of the child).
- Review fix I2, rule check (`pg_rewrite`) disabled: `test_script_refused_when_the_table_has_what_the_script_would_keep[rule-insert-instead-nothing|rule-update-also-notify]` fail.
- Review fix I2, extra-trigger check disabled: `test_script_refused_when_the_table_has_what_the_script_would_keep[trigger-before-insert-returning-null|trigger-extra-disabled|constraint-trigger]` fail; `NOT t.tgisinternal` removed: `test_replay_accepts_the_internal_triggers_of_a_foreign_key` fails.
- Review fix I2, row level security check disabled: `[rls-enabled]` and `[rls-forced-only]` fail; `relforcerowsecurity` removed alone: `[rls-forced-only]` fails.
- Review fix I2, inheritance check disabled: `[parent-table]` and `[child-table]` fail.
- Review fix I2, table ACL check disabled: `[table-select-to-other-role]`, `[table-trigger-to-other-role]` and `[table-select-to-a-login-member]` fail; column ACL check disabled: `[column-select-to-other-role]` fails; schema ACL check disabled: `[schema-usage-to-other-role]` and `[schema-create-to-other-role]` fail.
- Review fix I3, membership check (`pg_auth_members`) disabled: the 18 `test_script_refused_when_a_role_is_member_of_another_role[*]` fail; `CREATEROLE`, `CREATEDB` and `REPLICATION` removed from the attribute check: the 18 new cases of `test_script_refused_when_a_role_has_a_forbidden_attribute[*-CREATEROLE|CREATEDB|REPLICATION-*]` fail.
- Review fix M1, database name check of `reset_cluster` disabled: `test_reset_refuses_a_database_other_than_tracechain_test` fails (the inner test passes, the reset ran).
- Review fix M3, `synchronous_commit` forced to `on` again: `test_synchronous_commit_is_raised_to_on_and_remote_apply_is_kept[remote_apply]` fails (`on` recorded); read-back accepting `on` only: the same case fails at step `configure`.

## Review

- code-reviewer: BLOQUANT, for B1 only (Commit column of this file not filled). Fixed: commits filled above. Minor left as is: `test_append.py` is marked `db` as a whole, so its few DB-free tests do not run on macOS (`review.md` R41).
- security-reviewer: SÛR POUR PR. I1 (INSERT writing no row reported as success), I2 (rules, extra triggers, row level security, inheritance and extra ACL entries kept by a replay; last row read without `ONLY`), I3 (group roles members of other roles, or with `CREATEROLE`, `CREATEDB`, `REPLICATION`), M1 (reset of the cluster on any database) and M3 (`synchronous_commit = remote_apply` lowered to `on`) fixed, with tests and mutation checks above. M2 and M4 recorded in the s05 notes of `plan.md`.
