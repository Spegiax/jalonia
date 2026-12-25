# tracechain V1 - s05 Example and documentation - progress

Plan: `plan.md` (reviewed by plan-reviewer, reserves applied; not approved by Victor, see `review.md` V1). Branch: `feature/tracechain-s05-example-and-docs`, stacked on `feature/tracechain-s04-verify`.
Task start (UTC): 2026-12-24T23:24:30Z. PR opened (UTC): 2026-12-25T00:09:19Z.

| Subtask | Level | Status | Commit |
| --- | --- | --- | --- |
| ST1 - Example scripts, TC-21, CI type check | Critical | Done | 899d4c2 |
| ST3 - README | Critical | Done (one commit with ST4, review.md R13) | 4fcee69 |
| ST4 - Threat model and compliance, tracechain sections | Critical | Done | 4fcee69 |
| ST5 - French translation | Standard | Done | 9408dc3 |
| Review fixes (code review B1, I1, I2, M4, M5; security review I1 to I3, M1 to M4) | Critical | Done | 921c6e0, edb5c45 |
| Merge of the TC-32 CI fix of s04 (57b21a6) | - | Done | 9151491 |
| Adaptation to the JSON output of `tracechain verify` (D109, merge 4f6f9c8): TC-21 and example tests, README, threat model | Critical | Done | - |

## Mutation checks

One line per mutation: subtask, mutation made by hand, test that failed.

- ST1: `tamper.py` without the `ENABLE ALWAYS` restore: `test_tc21_fake_agent_then_tamper` and both `test_tc21_holds_with_pg_variables` failed.
- ST1: `fake_agent.py` with `parent_span_id` always null: `test_tc21_fake_agent_then_tamper`, both `test_tc21_holds_with_pg_variables` and `test_fake_agent_twice_appends_a_second_trace` failed.
- ST1: the database name check removed: `test_check_admin_refuses` (other name, other case) failed.
- ST1: the connect error line prints the exception text: `test_unreachable_database_prints_neither_password_nor_dsn` failed (on the line format: libpq does not repeat the password, so the canary itself was not printed).
- ST1: the last-resort line prints the exception text: `test_unexpected_error_prints_its_type_only` failed on the canary.
- ST1: the last-resort handler removed: `test_unexpected_error_prints_its_type_only` and `test_unexpected_error_with_a_broken_stderr_still_exits_2` failed.
- ST1: demo strings built from the original string only: `test_tc21_holds_with_pg_variables[dsn_from_pg_variables]` failed.
- ST1 (CI step): a deliberate type error in `examples/_demo.py`: `uv run mypy --strict examples` failed (exit 1).
- Review fix, security I1: TLS parameters of `get_parameters()` dropped from the demo strings: `test_login_conninfo_keeps_tls_and_auth_settings` (2 cases) failed.
- Review fix, security I3: `run_verify` printing `str(error)`: `test_run_verify_failure_prints_neither_password_nor_dsn[oserror-OSError]` failed. Exit code check {0, 1, 2} removed: `test_run_verify_refuses_an_unexpected_exit_code` (3 cases) failed. `_NoExpiry` check removed: `test_recreate_login_failure_prints_no_password[no_expiry]` and `[expiry_not_text]` failed.
- Review fix, code I1: `_discard` replaced by `pass`: `test_closed_output_pipe_exits_2` (8 cases) failed; flush inside the guard removed: 4 cases failed; flush on `SystemExit` removed: `[fails-stdout]` failed.
- Review fix, security M4: `KeyboardInterrupt` clause removed: `test_keyboard_interrupt_exits_2` and `test_closed_output_pipe_exits_2[interrupted-*]` failed.
- Review fix, security M1: `VALID UNTIL` removed: `test_demo_logins_expire_within_one_hour` failed.
- D109 adaptation: `assert_tc21` comparing the ok line of `verify` to the old `OK entries=5 last_seq=5 last_entry_hash=<h>` format: `test_tc21_fake_agent_then_tamper` failed.

## Reviews

- plan-reviewer: VALIDÉ AVEC RÉSERVES, 12 reserves applied (`plan.md`, Plan review).
- code-reviewer: BLOQUANT (B1: traceback local variables limit from the s02 plan missing in the README and the threat model); B1, I1, I2, M2, M4, M5 fixed; I3 done with this file; M1 recorded (review.md R13); M3 fixed (tests); M6 left to Victor (TC-23).
- security-reviewer: SÛR POUR PR; I1, I2, I3, M1 to M4 fixed.

## Local runs

Second PostgreSQL container on 127.0.0.1:5433 (review.md R14). Results in the PR.
