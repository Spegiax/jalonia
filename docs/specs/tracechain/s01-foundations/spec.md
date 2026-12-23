# tracechain V1 - s01 Foundations

Contract: `../contract-v1.md` (tracechain V1). This spec covers only the part listed below; the contract prevails.

## Goal

A repository where every later spec can be built, checked and reviewed: uv workspace, quality tools, CI on two platforms, a PostgreSQL for tests, a dependency audit and a licence check.

## Prerequisites (done by Victor before s01 starts)

The initial commit, from the project export, already holds `CLAUDE.md`, `docs/specs/`, `docs/technical-decisions.md`, `docs/deferred.md` (the V2 list), `.claude/ERRORS.md` (empty) and `.claude/agents/`. The repository exists on GitHub with `main` and `develop`. s01 does not recreate these files.

## Scope

### Included

1. uv workspace at the repository root, with the empty package `packages/tracechain/` (distribution name `jalonia-tracechain`, D68), source in `src/jalonia/tracechain/` with no `jalonia/__init__.py` (namespace package, D90). The other bricks get their package when their phase starts (D72).
2. Pinned versions (D80): Python in `.python-version` and `requires-python`, uv in `[tool.uv] required-version`, PostgreSQL image. `uv.lock` committed. Rule for choosing them: the latest stable release that has had at least one patch release and is supported by every tool used (uv, ruff, mypy, pytest, psycopg wheels). The plan states the versions found and how they were checked.
3. ruff (lint and format), mypy in strict mode (D84), pytest with two markers: `slow` and `db` (needs PostgreSQL).
4. psycopg 3 (D86): `psycopg` as the runtime dependency of `jalonia-tracechain`, `psycopg[binary]` in the development group so that tests need no system libpq.
5. `deploy/docker-compose.yml` with PostgreSQL, without the tracechain roles (s03 creates them); `.env.example` with `TRACECHAIN_TEST_DSN` and `POSTGRES_PASSWORD`, placeholder values only.
6. GitHub Actions workflow on every PR to `develop` and every push to `develop`: lint, format check, type check, fast tests, slow tests, dependency audit, licence check.
7. Licence check script with no new dependency (standard library only), run in CI over every installed distribution, runtime and development.
8. Minimal README: what the project is, "Personal project. All rights reserved. Work in progress, not production-ready." (D09).

### Excluded

Any tracechain code (s02 to s04), the database schema and roles (s03), Jaeger, Caddy, the other bricks, branch protection and other GitHub settings (Victor), Dependabot or any automatic update tool.

## Expected behaviour

### Workspace and tools

- `uv sync --locked` then every command of CLAUDE.md runs without error on the empty package. A lock out of date with `pyproject.toml` fails.
- `from jalonia import tracechain` works after `uv sync`, and mypy strict resolves the namespace package.
- `uv run pytest -m slow` finds at least one test (a trivial one in s01), so that the slow job never passes on "no tests collected". Pytest exit code 5 is a failure, never turned into a success.

### PostgreSQL for tests

- Same PostgreSQL major and minor version in docker compose and in CI, image pinned by tag and digest.
- docker compose publishes the port on `127.0.0.1` only and reads the password from `.env` (`${POSTGRES_PASSWORD:?...}`): it refuses to start without it.
- In CI, the database password is a literal throwaway value written in the workflow, with a comment stating that it protects only an ephemeral database reachable from the job. This is the only accepted exception to CLAUDE.md rule 7, and the value never appears in an error message.
- Tests marked `db` read `TRACECHAIN_TEST_DSN`. If it is missing or the database is unreachable, they **fail**; they are never skipped. The DSN never appears in an error message or a test report.
- Linux job: all tests, `db` included. macOS job: every test except `db` (no service containers on macOS runners). TC-01 and TC-27 (s02) need no database and therefore run on both.

### CI

- Third-party actions pinned by commit SHA, with the version in a comment.
- Workflow `permissions: contents: read`; a job that needs more says why in a comment.
- Trigger `pull_request`, never `pull_request_target`. A timeout on every job.
- Lint, format check, type check, tests, audit and licence check each report their own result: one failure does not hide another.
- uv pinned in the setup action, same version as `required-version`.

### Dependency audit

- `pip-audit`, at a pinned version and installed with all its dependencies from a hash-pinned requirements file (Victor, 2026-12-23), over the dependencies exported from `uv.lock`. A known vulnerability fails the job. `uv audit` is not used while it is a uv preview feature (stable tools only).

### Licence check

- Reads the metadata of every installed distribution: `License-Expression` (PEP 639) first, then `License`, then the `License ::` classifiers.
- Fails on any GPL or AGPL licence. Allows LGPL (D86).
- Deny by default: a distribution with no readable licence, or with a licence outside the allowed list, fails the check. Exceptions are listed in one file, each with the distribution name, version, licence found by hand and reason. No exception is added without Victor's approval.
- Prints, for each distribution, its name, version and licence, then the verdict.

## Test cases

| ID | Test case |
| --- | --- |
| TC-22 | Automated test of the licence check over fake distribution metadata: GPL and AGPL (in `License-Expression`, `License` and classifiers) fail; LGPL, MIT, Apache-2.0 and BSD pass; a missing licence fails; an unknown licence fails unless it is in the exceptions file. Then the real check passes in CI over the real environment |
| S01-1 | A trivial test runs and passes on Linux and macOS in CI; a trivial `slow` test runs in the slow job |
| S01-2 | On a throwaway branch: a deliberate ruff error, format error, mypy error and failing test each make their own CI step fail |
| S01-3 | A `db` test connects to the CI PostgreSQL through `TRACECHAIN_TEST_DSN` with psycopg and runs `SELECT 1`; with the variable unset, the test fails (does not skip) |
| S01-4 | `from jalonia import tracechain` works and `uv run mypy --strict -p jalonia.tracechain` passes |
| S01-5 | docker compose refuses to start without `POSTGRES_PASSWORD` and publishes the port on `127.0.0.1` only (checked with `docker compose config`) |

## Done when

- CI is green on the s01 PR, on Linux and macOS.
- The failed runs of the S01-2 throwaway branch are linked in the s01 PR; the branch is then deleted and its draft PR closed without merge.
- TC-22, S01-1 and S01-3 to S01-5 pass, each one linked to its test in the PR.
- A search of the diff finds no em dash and no real secret.

## Decided questions

| ID | Question | Decision |
| --- | --- | --- |
| S01-Q2 | Licence check tool | Standard-library script, deny by default: no new dependency (D64) |
| S01-Q4 | Exact versions (D80) | Not a functional choice: rule of Included 2, applied by the plan |
| S01-Q5 | Test password in CI | Literal throwaway value in the workflow, sole exception to rule 7 |
| S01-Q3 | psycopg from s01 | Yes: `psycopg` at runtime (D86), `psycopg[binary]` in the development group, so that no system libpq is needed |
| S01-Q6 | Dependency audit | `pip-audit` pinned with its dependencies in a hash-pinned requirements file (changed from `uvx` on 2026-12-23, security review IMP-1); `uv audit` stays out while it is a preview feature |
| S01-Q1 | PostgreSQL on macOS runners (no Docker there) | `db` tests on Linux only in CI; the rest on Linux and macOS. Locally, on an Intel Mac, `db` tests run against the docker compose PostgreSQL |

## Open questions

None.
