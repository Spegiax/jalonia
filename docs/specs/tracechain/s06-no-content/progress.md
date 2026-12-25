# tracechain V1 - s06 No content in the trace - progress

Plan: `plan.md` (reviewed by plan-reviewer, 13 reserves applied, approved by Victor on 2026-12-25). Branch: `feature/tracechain-s06-no-content`.
Task start (UTC): 2026-12-25T17:25:38Z.

| Subtask | Level | Status | Commit |
| --- | --- | --- | --- |
| ST1 - Contract, D111, CLAUDE.md line (Q-7) | Simple | Done | 176e905, d37167e |
| ST2 - Leak search and unit tests | Critical | Done | 83ceb90 |
| ST3a - Agent, TC-34, negative controls | Critical | Done | 83ceb90 |
| ST3b - Refused attempts | Critical | Done | 83ceb90 |
| ST4 - Threat model and compliance, EN and FR | Simple | Done | ef863ed, 07df941 |
| Review fixes (code review 1 to 7, security review 1, 4 to 7) | Critical | Done | 91d5d36 |
| MD5, SHA-1, hex and base64 of the clear value (D112) | Critical | Done | 9f4b5eb |
| Review fixes of 9f4b5eb (silent skip removed, 4 alignments tested, URL-safe case, precondition message) | Critical | Done | ce1fa3c |

## Mutation checks

One line per mutation: mutation made by hand on the search, tests that failed. All restored (checked with `cmp`).

- Case-sensitive search: `[actor-name-upper]`, `[error-code-iban]` and 4 unit tests failed.
- Column `attrs` removed from the catalogue read: TC-34 (14-column check) and the 4 `attrs` controls failed.
- Only the first row read: TC-34 and the 8 controls failed.
- `verify` stdout not searched: the 6 unit controls on stdout and `test_last_entry_hash_is_exempt_only_when_checked` failed.
- Exemption extended to every column (before the review fixes): 7 controls failed, `attrs-iban-digits`, `duration-iban-digits` and `trace-id-iban-digits` among them; after the fixes: 10 tests failed, the 2 `exempts_only_verified_hashes` cases and `reads_a_table_added_to_the_schema` included.
- SHA-256 of whole values only: `test_sha256_of_every_substring_form_is_found[four-gram]` failed.
- MD5 removed: 9 tests failed, control `trace-id-email-md5` among them.
- Base64 decoding of the clear value removed: 7 tests failed, control `actor-name-base64` among them.
- Base64 alignments `range(4)` reduced to `range(2)`: `[base64-misaligned-2]` and `[base64-misaligned-3]` failed.
- `entry_hash` exemption granted without the recompute check: `test_tc34_search_exempts_only_verified_hashes[entry-hash]` failed.

## Local runs (macOS, PostgreSQL 18.7, own container on port 5435, E05)

- Fast suite: 1845 passed after D112 (1812 before), 2 skipped (Linux-only and PG version check), 28 deselected.
- Slow suite: 28 passed (TC-29 with `TRACECHAIN_TEST_PG_RESTART` pointed at the container).
- Licence check: passed, 15 distributions. Dependency audit (pip-audit, hashed install, as the CI job): no known vulnerability.
- TC-34 alone: about 3.3 s, of which about 3 s build the needles, once per session.
