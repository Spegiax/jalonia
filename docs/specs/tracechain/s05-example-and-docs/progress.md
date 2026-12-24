# tracechain V1 - s05 Example and documentation - progress

Plan: `plan.md` (reviewed by plan-reviewer, reserves applied; not approved by Victor, see `review.md` V1). Branch: `feature/tracechain-s05-example-and-docs`, stacked on `feature/tracechain-s04-verify`.
Task start (UTC): 2026-12-24T23:24:30Z.

| Subtask | Level | Status | Commit |
| --- | --- | --- | --- |
| ST1 - Example scripts, TC-21, CI type check | Critical | Done (not committed) | - |
| ST3 - README | Critical | To do | - |
| ST4 - Threat model and compliance, tracechain sections | Critical | To do | - |
| ST5 - French translation | Standard | To do | - |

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
