# tracechain V1 - s04 Verify - progress

Plan: `plan.md` (approved by Victor on 2026-12-24). Branch: `feature/tracechain-s04-verify`.
Task start (UTC): 2026-12-24T21:19:03Z.

| Subtask | Level | Status | Commit |
| --- | --- | --- | --- |
| ST1 - Streamed chain check | Critical | Done | - |
| ST2 - Protection check | Critical | Done | - |
| ST3 - Command, output, exit codes | Critical | Not started | - |
| ST4 - Tampering tests | Critical | Not started | - |
| ST5 - s03 scenarios with verify, TC-32 | Critical | Not started | - |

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
