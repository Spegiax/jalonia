# tracechain V1 - s03 Storage and append - progress

Plan: `plan.md` (approved by Victor on 2026-12-24). Branch: `feature/tracechain-s03-storage-and-append`.
Task start (UTC): 2026-12-24T14:11:54Z.

| Subtask | Level | Status | Commit |
| --- | --- | --- | --- |
| ST1 - Schema, roles, triggers | Critical | Done | - |
| ST2 - Journal.append | Critical | Done | - |
| ST3 - Concurrency and kill tests | Critical | Not started | - |
| ST4 - Restart test and CI restart command | Standard | Not started | - |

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
