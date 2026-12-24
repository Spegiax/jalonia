# tracechain V1 - s01 Foundations - progress

Plan: `plan.md` (approved by Victor on 2026-12-23). Branch: `feature/tracechain-s01-foundations`.
Task start (UTC): 2026-12-23T21:14:05Z.

| Subtask | Level | Status | Commit |
| --- | --- | --- | --- |
| ST1 - Workspace, package, tool settings, README | Simple | Done | cdd5c48 |
| ST2 - docker compose PostgreSQL and .env.example | Simple | Done | 7291561; every env file ignored except `.env.example` b1c8239 |
| ST3 - Test database fixture and its failure modes | Critical | Done | 22dedfc; exact outcomes c1149e9, 4717f37; malformed DSNs 467a09b; DSN leak fix B1 24e21ae; fragment detector 2173d42 |
| ST4 - Licence check | Standard, then Critical review and fixes | Done | c3558a9; review fixes 42413d2; D93 OR rule 7ad8a0c; free-text rule 7bf12c0; upper-case SPDX operators b1c8239; collapsed GPL forms 82258f5, ff2faa0; LGPL free-text table 71acd9f |
| ST5 - CI workflow and pin checks | Standard, then Critical review and changes | Done | 16218d3; hash-pinned pip-audit 7452fce; workflow security properties b1c8239; Critical review fixes ba434b0; single macOS job 3a09bc8; weakening checks 2b5bede; UV_LOCKED bfb7de8 |
| S01-2 throwaway branch, first attempt (orchestration) | - | Superseded. Branch `feature/tracechain-s01-ci-proof`, draft PR #1. Run 51447290458: lint, format, typecheck, tests-linux and tests-macos each failed at their own step; slow-macos and licences (macos-26) never ran (no runner acquired). Run 51450189982: every Linux job failed at `uv sync --locked`; the macOS jobs never ran (no runner acquired) | runs 51447290458, 51450189982 |
| S01-2 throwaway branch, redone from scratch with the single macOS job (orchestration) | - | Done. Branch `feature/tracechain-s01-ci-proof-2`, draft PR #2. Run 51463740565 (commit fcc46f5: deliberate errors, valid lock; workflow of 3a09bc8, without UV_LOCKED): lint, format, typecheck and tests-linux each failed in their own job; slow-linux, audit, licences and compose-config passed; in macos the fast-test step failed and the slow-test and licence steps still ran and passed. Run 51465446664 (commit 38e03c5: stale lock; workflow of bfb7de8, with UV_LOCKED): every job failed at `uv sync --locked`, macos included, and every later macos step failed. Run 51464790605 (stale lock, workflow without UV_LOCKED) was cancelled as superseded | runs 51463740565, 51465446664 |
| Before the PR: slow tests, audit, licence check (local: pass); code-reviewer and security-reviewer, last round on d2896b5..2b5bede: ready for PR, safe for PR, no blocking finding; after it, ff2faa0 (comment asked by both reviewers) and bfb7de8 (UV_LOCKED, decided by Victor), not re-reviewed | - | Done | - |

Statuses: To do, In progress, Done.
