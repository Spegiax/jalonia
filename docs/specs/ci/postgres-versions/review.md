# CI - database jobs on PostgreSQL 16, 17 and 18 - choices made by the orchestration (D95)

One line per point: what was chosen, why, how to undo.

| # | Chosen | Why | How to undo |
| --- | --- | --- | --- |
| R1 | Minor versions 16.16 and 17.12, digests checked by registry query on 2026-12-25 | Latest minor of each major on that day; 18.7 stays equal to the compose image | Change both references in `ci.yml` and in `test_ci_runs_the_decided_postgresql_images` |
| R2 | Suite `trixie` for 16 and 17 | Same Debian suite as the compose image (18.7-trixie), so the three versions differ only by PostgreSQL | Pick another tag; `_DIGEST` accepts any lower-case suite |
| R3 | Job names `tests-linux (pg N)` and `slow-linux (pg N)` | One readable check per version on the PR | Change the `name:` lines; the job ids stay |
| R4 | Unusual YAML forms are refused (`key_dodges`: escaped quoted key, explicit `?` key, anchor, alias, merge key, job `container`) | The check reads the workflow as text (D64): a form it does not understand could hide an image | Remove the pattern from `_KEY_DODGES` |
| R5 | A literal service image is refused, even pinned and equal to compose | Victor's decision: every database job runs on 16, 17 and 18; a literal image would bring back one version silently | Accept `_IMAGE` matches equal to compose in `_job_image_problems` |
| R6 | The keys of a database job are fixed (`name`, `strategy`, `runs-on`, `timeout-minutes`, `services`, `steps`) | A job-level `if:` could skip versions while the matrix still lists them | Drop the check on `_DATABASE_JOB_KEYS` |
| R7 | `MAINTAIN` is checked and granted only from `server_version_num` 170000; the case that needs it is skipped with its reason below | `MAINTAIN` does not exist on PostgreSQL 16, where `has_table_privilege(..., 'MAINTAIN')` raises an error | Put `MAINTAIN` back in `TABLE_PRIVILEGES` (then 16 fails) |
| R8 | The `<17` path of R7 was not run locally, only on 18 (no image download); it runs in the CI on 16 | Local database is 18.7 only | Run the fast tests against a PostgreSQL 16 container |
| R9 | No `progress.md` for this task | No spec; the task fits in one PR and its status is in `docs/specs/README.md` | Add `progress.md` in this folder |
| R10 | The steps after the sync of `tests-linux` and `slow-linux` are fixed (one pytest step, `run` and `env` only, exact values); the DSN password is read from the job's own `POSTGRES_PASSWORD`, not written in `test_pins.py` | A step `if:` or a narrowed marker could skip a version or tests while every check passed (security review of PR 10); the throwaway password stays in `ci.yml` only (S01-Q5) | Drop `_database_step_problems` from `_job_image_problems` |
| R11 | `TRACECHAIN_TEST_PG_MAJOR` is checked only when set: the CI sets it to `${{ matrix.pg }}` and the server must match; a local run without it has no check, and its db test is skipped with the reason | A local server of any supported version stays usable; in the CI a wrong image or a mixed-up service cannot pass as another version, and a MAINTAIN skip is only possible on a server below 17 that is the version the matrix names | Remove the variable from `ci.yml` and the `check_server_version` call from `pg_server_version` |
