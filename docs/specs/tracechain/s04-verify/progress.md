# tracechain V1 - s04 Verify - progress

Plan: `plan.md` (approved by Victor on 2026-12-24). Branch: `feature/tracechain-s04-verify`.
Task start (UTC): 2026-12-24T21:19:03Z. PR opened (UTC): 2026-12-24T23:22:55Z.

| Subtask | Level | Status | Commit |
| --- | --- | --- | --- |
| ST1 - Streamed chain check | Critical | Done | 0db8428 |
| ST2 - Protection check | Critical | Done | ae49b44 |
| ST3 - Command, output, exit codes | Critical | Done | 3aec5ed |
| ST4 - Tampering tests | Critical | Done | 6ca7f3f |
| ST5 - s03 scenarios with verify, TC-32 | Critical | Done; the two TC-32 mutations were not run at the ST5 commit (review.md V1), they were run with the review fixes (below) | a255b16 |
| Review fixes (security review A to F and second pass, code review G) | Critical | Done | 505112e, 5ce22cc |
| CI fix: TC-32 (b) measured through `tests/rss_launcher.py` (review.md R9) | Critical | Done | - |
| JSON output of `tracechain verify` (Victor's decision of 2026-12-25, review.md V7, R5; D109) | Critical | Done | - |

## Mutation checks

One line per mutation: subtask, mutation made by hand, test that failed.

- ST1: check order swapped (`HASH_MISMATCH` before `BROKEN_LINK`): `test_row_breaking_two_rules_reports_the_first_in_b7_order[BROKEN_LINK-HASH_MISMATCH]` and the 7 cases of `test_found_prev_hash_not_of_the_hash_form` failed (`test_verify_rows.py`). TC-14 and TC-16 are written in ST4.
- ST1: `seq` check removed: `test_first_row_with_seq_2_is_seq_gap`, `test_seq_true_is_seq_gap`, `test_seq_not_an_int_is_seq_gap_without_seq`, `test_seq_jump_in_the_middle_is_seq_gap`, `test_same_seq_twice_is_seq_gap`, `test_each_rule_broken_alone[SEQ_GAP]` and two cases of `test_row_breaking_two_rules_reports_the_first_in_b7_order` failed. TC-15 is written in ST4.
- ST1: hash format filter removed: `test_escape_sequence_in_prev_hash_is_never_printed`, `test_escape_sequence_in_entry_hash_is_never_printed` and 5 cases of `test_found_prev_hash_not_of_the_hash_form` failed.
- ST1: `fetchall` and client-side cursor mutations wait for TC-32 (ST5).
- ST2: `tgenabled` accepting `O`: `test_tc33_missing_protection_is_reported[<trigger>-enable-origin]` failed for the three triggers.
- ST2: `tgattr` check removed: `test_tc33_missing_protection_is_reported[update-of-error-code]` failed.
- ST2: `tgqual` check removed: `test_tc33_missing_protection_is_reported[update-when-false]` failed.
- ST2: column privilege check removed (`has_any_column_privilege` result ignored): `test_tc33_missing_protection_is_reported[writer-update-column]`, `[writer-references-column]`, `[reader-insert-column]` and `[public-insert-column]` failed (cases moved into the TC-33 test once the protections are checked before the session role).
- ST2: function body check removed: `test_tc33_missing_protection_is_reported[function-empty-body]` failed.
- ST3: anomaly mapped to exit 0: `test_tc17_unknown_format_version_exits_1`, `test_tc33_disabled_trigger_exits_1`, `test_result_maps_to_exit_code[hash-mismatch]`, `[protection-missing]`, `[seq-gap]` and `test_printed_lines_are_printable_ascii` failed (`test_verify_cli.py`). TC-13 is written in ST4.
- ST3: generic `except` of `main` removed: `test_unexpected_exception_exits_2_with_its_type_only` (4 cases) and `test_object_of_another_type_exits_2` failed.
- ST3: both guards of the parser removed (`error` override and `exit_on_error=False`), so argparse prints its own message: the 11 cases of `test_usage_errors_exit_2_without_the_arguments` and `test_usage_error_in_process_never_calls_verify` failed. Either guard alone keeps them green (each is enough).
- ST4: `tamper` without the `ENABLE ALWAYS` restore: the 28 tampering tests of `test_verify_chain.py` (TC-13 to TC-16, TC-20, both cases of `test_tc24_first_and_last_entry_modified`, the 17 cases of `test_tc24_each_column_modified`, the 4 cases of `test_tc25_swap_delete_first_duplicate_last`) failed on the fixture check "the protection triggers were not restored". With that check also removed, the same 28 failed with `ANOMALY type=PROTECTION_MISSING ... mode D` on stdout instead of the expected line. `test_tc24_cases_cover_every_column` tampers nothing and stayed green.
- ST4: check order swapped in `check_rows` (`HASH_MISMATCH` before `BROKEN_LINK`): `test_tc16_inserted_entry_is_broken_link`, `test_tc24_each_column_modified[prev_hash]` and `test_tc25_swap_delete_first_duplicate_last[swap-40-60]` failed. TC-14 stays green, as expected: entry 51 is unchanged, so its own hash still matches and only its link is broken, whatever the order. In TC-16 and the swap, the row at the reported seq has a seq other than the one it was hashed with, so both checks fail and the order decides.
- ST4: `seq` check removed: `test_tc15_deleted_entry_is_seq_gap`, `test_tc24_each_column_modified[seq]`, `test_tc25_swap_delete_first_duplicate_last[delete-first]` and `[exact-copy-last-no-keys]` failed.
- ST5: `fetchall` and client-side cursor mutations not run at the ST5 commit: running the tests against the mutated `_verify.py` was blocked by the permission system of the session (review.md V1). Run with the review fixes, see the last lines.
- Review A: `pg_inherits` check removed (`if parents or children` never true): `test_tc33_missing_protection_is_reported[inherits-from-parent-with-update-granted]` and `[child-table]` failed (`verify` returned `Valid`). `relispartition` check removed: `[attached-as-partition]` failed (the `pg_inherits` check then reports `parents 1, children 0` instead of `partition yes`).
- Review B: role attributes check removed: `test_tc33_missing_protection_is_reported[owner-login]`, `[writer-superuser]`, `[reader-bypassrls]`, `[writer-createrole]`, `[reader-createdb]` and `[owner-replication]` failed. Members of `tracechain_owner` check removed: `[owner-granted-to-a-login]` failed. Functions owned by `tracechain_owner` check removed: `[security-definer-function-owned-by-owner]` and `[procedure-in-public-owned-by-owner]` failed.
- Review C: a `SELECT 1` added before the lock (snapshot taken before it): `test_snapshot_starts_after_the_lock` failed (10 entries seen instead of 11).
- Review D: privilege part of the member roles check removed: `test_reader_login_member_of_a_writing_role_is_refused[writer-set-without-inherit]` and `[pg-write-all-data-without-inherit-or-set]` failed; superuser part removed: `[superuser-role-set-without-inherit]` failed.
- ST5 (run with the review fixes): rows read by `fetchall`: `test_tc32_verify_100000_entries_in_constant_memory` failed on (a), traced peak 10,801,698 B at 10,000 and 110,990,908 B at 100,000. Client-side cursor iterated row by row: the same test failed on (b), peak RSS 43,945,984 B at 10,000 and 91,406,336 B at 100,000 ((a) passed, as the plan expects).
- Second security pass: ownership check removed (owner of the table and of the schema never compared): `test_tc33_missing_protection_is_reported[table-owned-by-a-writer-login]` and `[schema-owned-by-a-writer-login]` failed (`verify` returned `Valid`). `WrongObjectType` handler of the lock removed: `[table-replaced-by-a-sequence]` and `[table-replaced-by-an-index]` failed with `VerifyError` step `protections`, `WrongObjectType` (exit 2 instead of 1).
- CI fix (run on macOS with the launcher of R9, 2026-12-25): client-side cursor iterated row by row: `test_tc32_verify_100000_entries_in_constant_memory` failed on (b), peak RSS 43,982,848 B at 10,000 and 91,529,216 B at 100,000. Not run on Linux (no Linux run, see TC-32 measures).
- JSON output (2026-12-25): `ensure_ascii=False` in `_line` of `_cli.py`: `test_escape_sequence_and_non_ascii_name_are_escaped`, `test_escape_sequence_in_an_error_reason_is_escaped` and both cases of `test_output_bytes_are_printable_ascii` failed (raw ESC and non-ASCII characters in the line). `test_catalogue_name_with_escape_and_non_ascii_is_printed_escaped` stayed green, as expected: `_verify.py` escapes the name first (R12), the JSON escaping is the second layer. `_cli.py` restored from a copy (checked identical).
- Every mutation was made on a copy and `_verify.py` was restored from it after each run (checked identical).

## TC-32 measures

One local run on macOS (Docker PostgreSQL), 2026-12-24: command over 100,000 entries in 3.69 s (0.64 s at 10,000); traced peak of `verify()` 1,923,208 B at 10,000 and 1,927,438 B at 100,000; peak RSS of the command 41,844,736 B at 10,000 and 43,020,288 B at 100,000. The CI (Linux) duration goes in the PR.

CI run of PR #8 (Linux), measure (b) spawned by the test process: failed, peak RSS 93,310,976 B at 10,000 and 251,187,200 B at 100,000, while (a) passed. Cause: on Linux `ru_maxrss` keeps the peak of the memory image a process had before `execve`, here the copy of the test process, which grows with the rows it wrote. Since then (b) spawns the command through `tests/rss_launcher.py` (review.md R9).

Local run on macOS with the launcher, 2026-12-25: command over 100,000 entries in 3.12 s (0.59 s at 10,000); traced peak 1,926,008 B at 10,000 and 1,931,289 B at 100,000; peak RSS of the command 43,335,680 B at 10,000 and 43,016,192 B at 100,000 (ratio 0.99; with the client-side cursor mutation 2.08). On macOS the figures match those spawned by the test process: the kernel there does not keep the peak across `execve`.

Linux: the slow test was not run on Linux locally (no Linux image with Python 3.14 on this machine; getting one is a download). The kernel behaviour was checked in a Linux container (kernel 7.0.14-linuxkit, perl of the local PostgreSQL image, no network): a 300 MiB parent spawning `true` read a child `ru_maxrss` of 309,688 kB, while a fresh launcher spawned by that parent read 2,624 kB for its own child. `test_launcher_measure_leaves_out_the_memory_of_the_test_process` holds that case for the CI: 256 MiB in the test process, a bare interpreter measured through the launcher must stay below 64 MiB.
