# CI - database jobs on PostgreSQL 16, 17 and 18 - plan

Task start (UTC, D76): 2026-12-25T08:55:21Z.
Branch: `chore/ci-postgres-versions`, from `develop`. PR to `develop`, no merge.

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

`tests/test_pins.py`, `image_problems`, deny by default:

- `image: ${{ matrix.image }}` is accepted only as the image of the `postgres` service, right under `services:`, in a job whose matrix is exactly `include:` with the entries `pg: 16`, `pg: 17`, `pg: 18` in this order, each image `postgres:<major>.<minor>-<suite>@sha256:<64 hex>` on its own major version.
- The pg 18 image equals the compose image; every job holding an image lists the same matrix.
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
| TC-P6 | The six database jobs pass on their version | the CI run of this PR |

Mutations by hand, then reverted: acceptance made unconditional when `${{ matrix.image }}` is present (53 tests fail); job check ignored (29 fail); identical lists not checked (2 fail); key dodges not checked in `image_problems` (6 fail).

## Subtasks

| # | Subtask | Level | How a bug would show |
| --- | --- | --- | --- |
| 1 | `ci.yml` matrix, `tests/test_pins.py` (`image_problems`, `key_dodges`, broken copies), compose comment | Critical | An unpinned or wrong image would pass the pin check silently: caught by TC-P3, TC-P4 and the mutations |
| 2 | This plan, `docs/specs/README.md` | Simple | Wrong text: caught by code-reviewer |

Security review: proposed No (a CI change already covered by the pin tests, no new trust boundary, no new action or dependency); decided by Victor at the PR.

## Known limits

- Three times as many database jobs: six instead of two, on Linux only.
- The 16 and 17 references are written in the test (TC-P2) as well as in `ci.yml`: a version bump changes both, on purpose.
- The checks read the workflow as text (D64, no YAML parser): a YAML form they do not understand is refused, so a valid but unusual spelling also fails.
