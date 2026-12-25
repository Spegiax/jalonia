# CI - database jobs on PostgreSQL 16, 17 and 18 - plan

Task start (UTC, D76): 2026-12-25T08:55:21Z.
Branch: `chore/ci-postgres-versions`, from `develop`. PR to `develop`, no merge.

Status: Victor's decision of 2026-12-25 (s04 review, V8); this plan was not reviewed separately (no plan-reviewer round). Choices made by the orchestration: `review.md` in this folder (D95).

## Source of the task

No spec. D80 sets "PostgreSQL 16 or later" for tracechain V1, but the CI tested only 18, the compose image. At the s04 review (point V8), Victor decided on 2026-12-25 to run the database jobs of the CI on PostgreSQL 16, 17 and 18 (option A), so the lowest supported version and the one in between are tested too.

## Design

`tests-linux` and `slow-linux` of `.github/workflows/ci.yml` become a matrix with `fail-fast: false`, so a failure on one version never cancels the others. Readable job names: `tests-linux (pg 16)` and so on. One image per entry, pinned by tag and index digest (digests checked by registry query on 2026-12-25):

| pg | Reference |
| --- | --- |
| 16 | `postgres:16.16-trixie@sha256:8c56a5f8982cf54400049fdfa1887ac6c3894f9a3c2e1c96646a69a7b9751084` |
| 17 | `postgres:17.12-trixie@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57` |
| 18 | `postgres:18.7-trixie@sha256:5bf055c7e002b432aea71501b03b09c53097f68e4456a87529efb48637fae579` (unchanged, equal to `deploy/docker-compose.yml`) |

The service reads `image: ${{ matrix.image }}`. Timeouts, the service settings and `TRACECHAIN_TEST_PG_RESTART` are unchanged: each matrix job has its own service container, which TC-29 restarts. The compose file is unchanged except its comment, which now names the pg 18 entry of the matrix.

`packages/tracechain/tests/test_schema.py`: `MAINTAIN` exists from PostgreSQL 17 on. The tests read `server_version_num` and check or grant `MAINTAIN` only from 170000; below, the tampering `writer-maintain-granted` is skipped with its reason, and the new `writer-trigger-granted` keeps the TRIGGER case on 16. `schema_v1.sql` and `_journal.py` use nothing newer than PostgreSQL 16 (`CREATE OR REPLACE TRIGGER` 14, `MERGE` in the tests 15, `GRANT ... WITH INHERIT FALSE, SET FALSE` in the tests 16) and are unchanged.

`tests/test_pins.py`, `image_problems`, deny by default:

- `image: ${{ matrix.image }}` is accepted only as the image of the `postgres` service, right under `services:`, in a job whose matrix is exactly `include:` with the entries `pg: 16`, `pg: 17`, `pg: 18` in this order, each image `postgres:<major>.<minor>-<suite>@sha256:<64 hex>` on its own major version.
- The pg 18 image equals the compose image; every job holding an image lists the same matrix.
- After the sync, each database job has exactly one step, its pytest run, with `run` and `env` only and the expected values; `TRACECHAIN_TEST_PG_MAJOR: ${{ matrix.pg }}` is in its env.
- The keys of each database job are exactly `name`, `strategy`, `runs-on`, `timeout-minutes`, `services`, `steps`, in this order, so a job-level `if:` (`${{ matrix.pg == 18 }}`) cannot skip a version.
- Any other expression, a literal service image, a second image, an image key outside a job, or a matrix in another form is refused.
- `key_dodges` refuses the YAML forms that could carry an image key the line regexes do not see: a double-quoted key with an escape, an explicit `?` key, an anchor, an alias, a merge key, and a job `container`. It runs on the workflow and on the compose file.

## Test cases

| TC | Case | Test |
| --- | --- | --- |
| TC-P1 | `ci.yml` passes the image check | `tests/test_pins.py::test_ci_uses_the_compose_postgresql_image` |
| TC-P2 | Both jobs list exactly the three decided references, 18 equal to compose | `tests/test_pins.py::test_ci_runs_the_decided_postgresql_images` |
| TC-P3 | Tag without digest, short or wrong digest, version missing, extra version, versions reordered, major mismatch, lists differing between jobs, 18 different from compose, another expression or a literal service image, matrix in another form, service image elsewhere, second image, image outside a job | `tests/test_pins.py::test_a_wrong_postgresql_matrix_is_reported` (44 broken copies of `ci.yml`) |
| TC-P4 | An image key spelled to dodge the regexes, in the workflow or in compose | `tests/test_pins.py::test_an_image_key_in_a_form_not_read_is_reported` (9 copies), `test_a_compose_image_key_in_a_form_not_read_is_reported` (3 copies), `test_the_real_workflow_and_compose_have_no_unread_form` |
| TC-P5 | Every other workflow property still holds | existing `tests/test_pins.py` tests; one broken copy moved (slow-linux on macOS) because the job no longer starts with `runs-on` |
| TC-P7 | A database job with a job-level `if:`, another key or keys in another order is reported | `tests/test_pins.py::test_a_database_job_with_another_key_is_reported` (7 copies) |
| TC-P8 | A wrong compose image, or a workflow image that diverges from it, is reported from a copy of `ci.yml` (replaces the minimal workflows of s01, refused only for having no jobs block) | `tests/test_pins.py::test_a_diverging_or_undigested_image_is_reported` (7 cases) |
| TC-P9 | The table privileges follow the server version: `MAINTAIN` from 17 on, skipped with a reason below | `packages/tracechain/tests/test_schema.py` (`server_table_privileges`, `NEEDS_MAINTAIN`); run on 18 locally, on 16 and 17 by the CI run of this PR |
| TC-P10 | After checkout, setup-uv and the sync, each database job runs exactly its pytest step (keys `run` and `env` only, exact marker, DSN built from the job's own service password, `TRACECHAIN_TEST_PG_MAJOR`, and the restart command in slow-linux): a step `if:`, `continue-on-error`, another marker, `-k`, an extra env, an extra or removed step is reported | `tests/test_pins.py::test_a_database_job_that_skips_or_narrows_its_tests_is_reported` (17 copies), `test_a_removed_pytest_step_is_reported` (2 copies) |
| TC-P11 | The server under test is the major version of the matrix entry: `TRACECHAIN_TEST_PG_MAJOR` set by the CI, checked by the `pg_server_version` fixture that every version-dependent skip reads (`MAINTAIN` in `test_schema.py` and `test_verify_protections.py`); unset locally, the db test is skipped with its reason; a set but malformed variable fails | `packages/tracechain/tests/test_pg_version.py` (1 db test, 13 tests without database) |
| TC-P6 | The six database jobs pass on their version | the CI run of this PR |

Mutations by hand, then reverted: acceptance made unconditional when `${{ matrix.image }}` is present (53 tests fail); job check ignored (29 fail); identical lists not checked (2 fail); key dodges not checked in `image_problems` (6 fail); job keys not checked (the 7 copies of TC-P7 fail). Steps after the sync not checked (the 19 copies of TC-P10 fail). Each copy of TC-P3, TC-P4 and TC-P8 asserts a part of its refusal message.

## Subtasks

| # | Subtask | Level | How a bug would show |
| --- | --- | --- | --- |
| 1 | `ci.yml` matrix, `tests/test_pins.py` (`image_problems`, `key_dodges`, broken copies), compose comment | Critical | An unpinned or wrong image would pass the pin check silently: caught by TC-P3, TC-P4 and the mutations |
| 2 | This plan, `docs/specs/README.md` | Simple | Wrong text: caught by code-reviewer |

Security review: yes. Proposed No at first; Victor pointed on 2026-12-25 to the workflow rule (CLAUDE.md: CI and Docker are reminders for a security review), so it runs.

## Known limits

- Three times as many database jobs: six instead of two, on Linux only.
- The 16 and 17 references are written in the test (TC-P2) as well as in `ci.yml`: a version bump changes both, on purpose.
- The checks read the workflow as text (D64, no YAML parser): a YAML form they do not understand is refused, so a valid but unusual spelling also fails.
