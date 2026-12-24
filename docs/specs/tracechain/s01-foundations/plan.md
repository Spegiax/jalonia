# tracechain V1 - s01 Foundations - plan

Spec: `docs/specs/tracechain/s01-foundations/spec.md`. Contract: `docs/specs/tracechain/contract-v1.md` (prevails).
Task start (UTC, D76): 2026-12-23T21:14:05Z.
Branch: `feature/tracechain-s01-foundations`, from `develop`. PR to `develop`, no merge.

Status: approved by Victor on 2026-12-23, with the decisions below. Progress: `progress.md` in this folder.

## Context

The repository holds only documentation and agents. s01 produces what every later spec needs to be built, checked and reviewed: uv workspace with the empty `jalonia-tracechain` package, ruff, mypy strict, pytest with `slow` and `db` markers, psycopg 3, a PostgreSQL for tests (docker compose locally, service container in CI), a CI on Linux and macOS, a dependency audit and a licence check. No tracechain code (s02 to s04).

## Prerequisites

- **uv is not installed on Victor's Mac** (`uv: command not found`). Victor installs uv 0.13.17 before ST1, for example with `curl -LsSf https://astral.sh/uv/0.13.17/install.sh | sh`. The orchestration does not install software on the machine.
- Docker is present (Docker 29.9.2, Compose v5.6.1, Intel Mac x86_64).

## Versions (spec Included 2, D80)

Rule: latest stable release that has had at least one patch release and is supported by every tool used. Checked on 2026-12-23 through the PyPI JSON API (`/pypi/<name>/json`: versions, upload dates, `Programming Language :: Python` classifiers, wheel filenames), endoflife.date (Python and PostgreSQL release lines), the Docker Hub tags API (digest) and the GitHub API (`releases/latest`, `git/ref/tags/<tag>`).

| Item | Pinned | How it was chosen |
| --- | --- | --- |
| Python | 3.14.11 (`.python-version`), `requires-python = "==3.14.*"` | 3.15 (3.15.3) is newer and declared by uv 0.13.17, ruff 0.17.8 (`py315` in its schema), mypy 2.5.0 (classifier and cp315 wheels), pytest 9.2.0 and psycopg 3.3.11; psycopg-binary 3.3.11 ships cp315 wheels for manylinux x86_64, macOS x86_64 and macOS arm64. But `uv_build` declares Python up to 3.14 only (0.13.17 and 0.14.0, PyPI classifiers), and it runs in the project's interpreter, so 3.15 fails the rule. pip-audit does not constrain the choice: it runs in its own interpreter (`--python 3.14.11`). 3.14 is declared by every tool; psycopg-binary 3.3.11 ships cp314 wheels for the three platforms |
| uv_build | `>=0.13.17,<0.14` | Same release line as uv (D94) |
| uv | 0.13.17 (`[tool.uv] required-version = "==0.13.17"`, same in `setup-uv`) | 0.14.0 (2026-12-17) has no patch release yet; 0.13.17 is the latest patch of 0.13 |
| PostgreSQL | `postgres:18.7-trixie@sha256:5bf055c7e002b432aea71501b03b09c53097f68e4456a87529efb48637fae579` | 19.0 (2026-11-19) has no patch release yet; 18.7 is the latest patch of 18. Same reference in compose and CI |
| pip-audit | 2.10.1 and its 27 dependencies, hash-pinned in `.github/requirements/pip-audit.txt` (from `pip-audit.in`), installed with `--require-hashes` in a throwaway environment on Python 3.14.11 | Latest release, supports 3.14. Hash pinning decided by Victor on 2026-12-23 (security review IMP-1) |
| actions/checkout | `3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1` | Latest release; tag points directly to this commit |
| astral-sh/setup-uv | `36300bab3f61b84e19f32b6bd26b7897f3c7e951  # v10.4.2` | Latest release; tag points directly to this commit |
| Runners | `ubuntu-26.04`, `macos-26` (arm64) | Latest GA labels in actions/runner-images |
| Python tools | Lower bounds in `pyproject.toml`, exact versions in `uv.lock`: ruff 0.17.8, mypy 2.5.0, pytest 9.2.0, psycopg 3.3.11 | Latest at lock time |

If a version moves between plan approval and ST1, ST1 keeps the versions above; changing them goes back to Victor.

## Dependencies (D64: Victor's approval)

| Dependency | Kind | Status |
| --- | --- | --- |
| `psycopg` | runtime of `jalonia-tracechain` | Named by the spec (D86) |
| `psycopg[binary]`, `ruff`, `mypy`, `pytest` | development group | Named by the spec |
| `pip-audit` | CI tool, hash-pinned in `.github/requirements/pip-audit.txt`, not in the project lock | Named by the spec |
| `uv_build` (`>=0.13.17,<0.14`) | build backend of `jalonia-tracechain` | New, approved by Victor (D94). A package needs a build backend; `uv_build` comes from the uv project already used, is stable, supports namespace packages (`module-name = "jalonia.tracechain"`) and adds no other tool. Licence MIT OR Apache-2.0 |

Transitive dependencies come from the lock; the licence check (ST4) covers all of them. A transitive dependency whose licence is outside the allowed list stops ST4 and goes to Victor.

## Decisions (approved by Victor on 2026-12-23)

V-1 to V-5 approved as written below; V-2 and V-4 are recorded as D93, `uv_build` as D94.

- **V-1 Licence of our own package.** The licence check is deny by default, and `jalonia-tracechain` has no licence (D09, all rights reserved). Approved: no licence field in its metadata (D09 unchanged), and one entry in the exceptions file: `jalonia-tracechain`, `0.0.0`, "none, all rights reserved (D09)", "workspace package of this repository". The exception is tied to the version, so a version change forces a new review.
- **V-2 Allowed licence list.** Approved: `MIT`, `BSD-2-Clause`, `BSD-3-Clause`, `Apache-2.0`, `ISC`, `PSF-2.0`, `MPL-2.0`, `LGPL-2.1-only`, `LGPL-2.1-or-later`, `LGPL-3.0-only`, `LGPL-3.0-or-later`. The spec names MIT, Apache-2.0, BSD and LGPL. `PSF-2.0` (typing_extensions) and `MPL-2.0` (pathspec, a mypy dependency) are added because the expected environment holds them; both are permissive or file-level copyleft, not GPL. Without them, they would go to the exceptions file instead.
- **V-3 Security review.** Approved: yes, security-reviewer runs before the PR (see below).
- **V-4 Licence rules (ST4).** Approved, all on the strict side (deny by default):
  - a. An SPDX `OR` that contains GPL or AGPL fails (`MIT OR GPL-3.0-only` fails), although SPDX would allow choosing MIT. Reading of "fails on any GPL or AGPL licence".
  - b. Several licence classifiers: all must be allowed.
  - c. A `License-Expression` that is present but not recognised (for example `LicenseRef-...`) fails, unless an exception covers it; it never falls back to `License` or the classifiers (PEP 639 makes it authoritative). Only an absent expression falls back to the next source. Changed by Victor on 2026-12-23 (security review MIN-1, D93): a `License` free text that is present but not recognised fails, with no fallback to the classifiers; only an exceptions entry can cover it, never for GPL or AGPL; the GPL search runs on every classifier, whatever its spelling.
  - d. An exception entry never lifts a GPL or AGPL failure; it only covers missing or unknown licences.
- **V-5 Location of `.env.example`.** Approved: `deploy/.env.example` rather than the root: compose run as CLAUDE.md says (`-f deploy/docker-compose.yml`) reads `.env` from `deploy/` only (checked), so a root `.env` would not be read.
- **To know (no decision needed):** Python stays on 3.14 because `uv_build` does not declare 3.15 (see Versions; checked again at Victor's request). The audit tool and all its dependencies are hash-pinned (IMP-1, Victor, 2026-12-23).

## Layout

```
pyproject.toml                  workspace root, [project] with package = false: workspace, dev group, ruff, mypy, pytest settings
.python-version                 3.14.11
uv.lock
README.md
packages/tracechain/pyproject.toml
packages/tracechain/src/jalonia/tracechain/__init__.py   (no packages/tracechain/src/jalonia/__init__.py, D90)
packages/tracechain/src/jalonia/tracechain/py.typed
packages/tracechain/tests/                              package tests (s01: import, slow, db)
deploy/docker-compose.yml
deploy/.env.example             compose reads .env from deploy/ (checked: with -f deploy/docker-compose.yml, a root .env is ignored)
scripts/check_licences.py
scripts/licence-exceptions.toml
tests/                          repository tests (licence check, pins)
.github/workflows/ci.yml
```

`.gitignore` already ignores `.env` at every level, so `deploy/.env` is covered.

## Subtasks

### ST1 - Workspace, package, tool settings, README (Simple, impl-simple)

- Root `pyproject.toml`: has a `[project]` table (`name = "jalonia-workspace"`, `version = "0.0.0"`, `requires-python = "==3.14.*"`, `dependencies = ["jalonia-tracechain"]`) and `[tool.uv] package = false`, so the root itself is never built or installed while its dependencies are synced; `required-version = "==0.13.17"`; `[tool.uv.workspace] members = ["packages/*"]`; root depends on `jalonia-tracechain` through `[tool.uv.sources] jalonia-tracechain = { workspace = true }` so `uv sync` installs it; `[dependency-groups] dev = ["ruff>=0.17.8", "mypy>=2.5.0", "pytest>=9.2.0", "psycopg[binary]>=3.3.11"]`.
- `packages/tracechain/pyproject.toml`: name `jalonia-tracechain`, version `0.0.0`, `requires-python = "==3.14.*"`, dependency `psycopg>=3.3.11`, build backend `uv_build` with `module-name = "jalonia.tracechain"`. No licence field (V-1).
- `__init__.py` with a one-line docstring only, `py.typed`.
- ruff: `target-version = "py314"`, rules `E F W I B UP S SIM PT RUF`, `S101` ignored under `tests/` only. Format: ruff defaults.
- mypy: `strict = true`, `python_version = "3.14"`, `warn_unreachable = true`, `mypy_path = "packages/tracechain/src"`, `explicit_package_bases = true` (namespace package resolution).
- pytest: `testpaths = ["packages", "tests"]`, `pythonpath = ["scripts"]`, `addopts = "--strict-markers --strict-config -ra --import-mode=importlib"` (two test folders without `__init__.py`; test file names also kept unique), `xfail_strict = true`, markers `slow` and `db`. Never `--showlocals` or `-l`. No option or hook that turns exit code 5 into success.
- Tests: `test_import.py` (`from jalonia import tracechain`; `jalonia` is a namespace package: `jalonia.__file__ is None`); `test_slow_smoke.py` (one trivial test marked `slow`).
- `uv lock`, then `uv sync --locked`.
- `README.md`: what the project is (two sentences from CLAUDE.md), then "Personal project. All rights reserved. Work in progress, not production-ready." (D09). No French README in s01: documentation is s05.
- Proves: S01-4, S01-1 (local part).
- How a bug would show: `uv sync --locked` or one of the CLAUDE.md commands fails; a missing `slow` test makes the slow job exit 5 (failure); a stray `jalonia/__init__.py` fails `test_jalonia_is_a_namespace_package`. Silent-pass risk: pytest settings that skip or deselect tests; guarded by `--strict-markers`, `--strict-config` and exit code 5 kept as a failure.

### ST2 - docker compose PostgreSQL and .env.example (Simple, impl-simple)

- `deploy/docker-compose.yml`: one service `postgres`, image as pinned above, `POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD in deploy/.env}`, `POSTGRES_DB: tracechain_test`, port `127.0.0.1:5432:5432`, `pg_isready` healthcheck, no volume (test data only), no tracechain role (s03).
- `deploy/.env.example`: `POSTGRES_PASSWORD=change-me` and `TRACECHAIN_TEST_DSN=postgresql://postgres:change-me@127.0.0.1:5432/tracechain_test`, each with a comment; placeholders only. Comment: pytest reads `TRACECHAIN_TEST_DSN` from the environment (no dotenv dependency), for example `set -a; . deploy/.env; set +a`.
- Proves: S01-5 (by hand here, automated in CI by ST5).
- How a bug would show: the `compose-config` CI job fails (password not required, or a host IP other than 127.0.0.1); `tests/test_pins.py` fails if the image reference differs from CI or has no digest.

### ST3 - Test database fixture and its failure modes (Critical, impl-critique)

Critical because it handles a connection string that carries a password (rule 7) and sets the deny-by-default behaviour every later `db` test inherits.

- `packages/tracechain/tests/conftest.py`: fixture `pg_dsn` reads `TRACECHAIN_TEST_DSN`; missing or empty calls `pytest.fail(..., pytrace=False)` with a message naming the variable, never skips. Fixture `pg_conn` opens a psycopg connection with a short `connect_timeout`; any exception (not only `psycopg.Error`: a non-UTF-8 byte raises `UnicodeEncodeError`, found by code-reviewer B1 and security-reviewer IMP-2) becomes `pytest.fail("cannot connect to the test database named by TRACECHAIN_TEST_DSN (<exception type>)", pytrace=False)` raised with `from None`, so neither the DSN nor the driver message reaches the report. `pg_dsn` returns a `RedactedDsn` whose `repr` and `str` are `<TRACECHAIN_TEST_DSN redacted>` and whose value comes only from `reveal()`, called by `pg_conn` alone, so a failing test or fixture that takes `pg_dsn` never prints it.
- The raw DSN is never handed to a test body for assertions: `pg_dsn` is used by `pg_conn` and by later fixtures only, and no test asserts on its value (assertion rewriting would print it).
- Collection guard: a test that uses `pg_dsn` or `pg_conn` without the `db` marker is a collection error, so a database test cannot slip into the macOS job unmarked.
- `test_db_connect.py` (marked `db`): `SELECT 1` returns 1.
- `test_db_fixture_failures.py` (not marked `db`, runs on both platforms, uses the built-in `pytester` plugin in a subprocess): the inner run loads the real `conftest.py` (copied into the pytester folder), never a rewrite of the fixtures; `TRACECHAIN_TEST_DSN` is removed from the subprocess environment (it is set in `tests-linux`). With the variable unset (or empty, or blank), the inner `db` test ends as exactly errors == 1, passed == 0, skipped == 0, failed == 0, exit code non-zero (a fixture failure is a setup error; "1 error" accepted by Victor on 2026-12-23); with a DSN pointing to `127.0.0.1:1` and a sentinel password `sentinel-not-a-secret`, same exact outcome, and neither the sentinel nor the DSN appears in the output. Malformed DSNs carrying the sentinel (unterminated quoted value, missing "=", invalid percent-encoding, non-numeric port; Victor, 2026-12-23): same exact outcome, and neither the sentinel, nor the DSN, nor any fragment of it longer than `host` appears in the output, also under `-vv -l --tb=long`.
- Proves: S01-3.
- How a bug would show: a `db` test that skips, passes without a database, or prints the DSN is caught by `test_db_fixture_failures.py`, whose inner runs assert exact outcomes and search the output for the sentinel, the DSN and any fragment of it; each guard was checked by mutation. Silent-pass risk: a fixture that skips instead of failing, or a test missing the `db` marker; both are tested.

### ST4 - Licence check (Standard, impl-standard; then reviewed and fixed by impl-critique)

Written by impl-standard (c3558a9), at the level the CLAUDE.md table then gave the licence check. Reviewed afterwards by impl-critique at Victor's request: 6 defects found and fixed (42413d2), then the D93 OR rule (7ad8a0c). On 2026-12-23 Victor moved the licence check to Critical in CLAUDE.md and added the rule that a subtask whose bug could let a check, a test or a protection pass silently is Critical.

- `scripts/check_licences.py`, standard library only, typed for mypy strict. `main()` iterates `importlib.metadata.distributions()`; the core takes an iterable of distributions and the exceptions, so tests feed fake ones.
- Per distribution: name, version, licence. Licence sources in order: `License-Expression` (PEP 639), then `License`, then `License ::` classifiers, with the V-4 c rule as changed on 2026-12-23: a present expression is authoritative; a present `License` free text must be recognised (ASCII only, fixed table) or the distribution fails, with no fallback; only with neither do the classifiers decide. The GPL search also covers "GNU Public License", "General Public License" not preceded by Lesser or Library, run-together forms such as "GNUGPLv3", and lookalike letters mapped by a fixed table after NFKD normalisation.
- GPL detection runs on every source first, whatever the order:
  - SPDX identifiers `GPL-*` and `AGPL-*`, including on the left of `WITH` (`GPL-2.0-only WITH Classpath-exception-2.0` fails as GPL);
  - free text in `License`: the words `GPL`, `GPLv2`, `GPLv3`, `AGPL`, "GNU General Public License", "GNU Affero General Public License", "GNU GPL", case-insensitive, word-bounded so that `LGPL` and "GNU Lesser General Public License" do not match;
  - classifiers "GNU General Public License" and "GNU Affero General Public License" (any version suffix).
  A GPL or AGPL hit fails the distribution, even inside `OR` (V-4 a) and even if another source is permissive; no exception lifts it (V-4 d).
- Then the licence must be allowed (V-2):
  - SPDX operators in upper case only (`AND`, `OR`, `WITH`; Victor, 2026-12-23, m4): `mit or apache-2.0` fails.
  - SPDX expressions: every identifier must be allowed, under `AND` and under `OR` alike (D93, Victor, 2026-12-23: an unknown identifier fails even inside `OR`, so `MIT OR LicenseRef-x` fails); parentheses supported; any other `WITH` or unknown identifier fails the expression.
  - Added by the critical review of ST4 (2026-12-23), all on the deny side: text is NFKC-normalised and invisible format characters are removed before the GPL search; SPDX identifiers and recognised free text are ASCII only (no lookalikes); the GPL search covers any classifier starting with "license", case-insensitive; a distribution name that is not a valid PEP 508 name fails and is never printed at the start of a line (no CI log command injection); the exceptions file refuses an entry with a GPL or AGPL licence or an invalid name.
  - `License` free text: recognised only through a fixed table of exact strings (case-insensitive, trimmed), for example `MIT`, `MIT License`, `Apache 2.0`, `Apache-2.0`, `Apache License 2.0`, `BSD-3-Clause`, `BSD 3-Clause`, `ISC`, `LGPL-3.0-only`; anything else is unrecognised.
  - Classifiers table: `OSI Approved :: MIT License` to MIT; `OSI Approved :: BSD License` to BSD-3-Clause; `OSI Approved :: Apache Software License` to Apache-2.0; `OSI Approved :: ISC License (ISCL)` to ISC; `OSI Approved :: Python Software Foundation License` to PSF-2.0; `OSI Approved :: Mozilla Public License 2.0 (MPL 2.0)` to MPL-2.0; `OSI Approved :: GNU Lesser General Public License v2 or later (LGPLv2+)` to LGPL-2.1-or-later; `OSI Approved :: GNU Lesser General Public License v3 (LGPLv3)` to LGPL-3.0-only; `OSI Approved :: GNU Lesser General Public License v3 or later (LGPLv3+)` to LGPL-3.0-or-later. Any other classifier is unknown. Several classifiers: all must be allowed (V-4 b).
  - No readable licence, or a licence outside the allowed list: fails, unless the exceptions file has an entry with the same normalised name and the exact version.
- `scripts/licence-exceptions.toml` (read with `tomllib`): entries `name`, `version`, `licence`, `reason`; a missing or unknown key, or a duplicate, is an error. Content: the V-1 entry only.
- Output: one line per distribution (name, version, licence, verdict), then the overall verdict. Exit 0 pass, 1 at least one failure, 2 unreadable exceptions file.
- `tests/test_check_licences.py` with fake `PathDistribution`s over `tmp_path` dist-info folders: GPL and AGPL in each of the three sources fail; free-text `GPL`, `GPLv3`, `GNU GPL v3` in `License` fail, even with an MIT classifier; `GPL-2.0-only WITH Classpath-exception-2.0` fails as GPL; `MIT OR GPL-3.0-only` fails; a GPL distribution listed in the exceptions file still fails; an unknown `License-Expression` with an MIT classifier fails; `LGPL` free text is not taken for GPL; LGPL-3.0-only, MIT, Apache-2.0, BSD-3-Clause pass (each source); missing licence fails; unknown licence fails, then passes with an exception entry, then fails again when the version differs; malformed exceptions file exits 2.
- Proves: TC-22 (unit part; the real run is in ST5).
- Added on 2026-12-24 (I2, Victor): `License` free text also recognises 8 exact LGPL strings that give the version and "only" or "or later" (`LGPLv2.1`, `LGPLv2.1+`, `LGPLv3`, `LGPLv3+`, and "GNU Lesser General Public License" v2.1, v2.1 or later, v3, v3 or later); "LGPL", "GNU LGPL" and the name without a version stay unrecognised. GPL lookalikes of these strings still fail as GPL.
- How a bug would show: `tests/test_check_licences.py` feeds fake distributions for every rule (GPL in each source, lookalikes, collapsed forms, unknown identifiers, exceptions); each rule was checked by mutation. Silent-pass risk, the main one of s01: a GPL or unknown licence reported as PASS. Mitigated by deny by default (anything unrecognised fails) and by exceptions that never lift GPL or AGPL.

### ST5 - CI workflow and pin checks (Standard, impl-standard; reviewed at the Critical level by impl-critique, 2026-12-24)

On 2026-12-24 Victor applied the CLAUDE.md level rule to s01: a bug in the workflow or in `tests/test_pins.py` could let a check pass silently, so impl-critique reviewed ST5 and commit b1c8239, and wrote the later changes to them (single macOS job, workflow-weakening checks).

`.github/workflows/ci.yml`:

- `on: pull_request: branches: [develop]` and `push: branches: [develop]`; never `pull_request_target`. Top-level `permissions: contents: read`; no job asks for more. `timeout-minutes` on every job (10, slow jobs 30).
- Every job: `actions/checkout` (pinned, `persist-credentials: false`), `astral-sh/setup-uv` (pinned, `version: "0.13.17"`, cache disabled), `uv sync --locked`. Python comes from `.python-version` through uv.
- Separate jobs, so one failure does not hide another: `lint` (`uv run ruff check .`), `format` (`uv run ruff format --check .`), `typecheck` (`uv run mypy --strict -p jalonia.tracechain`, then `uv run mypy --strict scripts` in a step with `if: ${{ !cancelled() }}`), `tests-linux` (`uv run pytest -m "not slow"`, PostgreSQL service), `slow-linux` (`uv run pytest -m slow`, PostgreSQL service), `audit`, `licences` (Linux), `compose-config`, and one `macos` job (Victor, 2026-12-24: a single macOS runner) whose steps run `uv sync --locked --all-groups`, then `uv run pytest -m "not slow and not db"`, `uv run pytest -m "slow and not db"` and `uv run python scripts/check_licences.py`, each check step with `if: ${{ !cancelled() }}` (platform markers change the installed set, so the licence check runs on both platforms). Every job other than `macos` runs on the literal `ubuntu-26.04`, and `tests/test_pins.py` checks the exact shape of the `macos` job.
- PostgreSQL service: same image reference as compose, `pg_isready` health options, `POSTGRES_PASSWORD: ci-throwaway-password` with the comment "Literal throwaway value: protects only an ephemeral database reachable from this job. Sole exception to rule 7 (S01-Q5)." `TRACECHAIN_TEST_DSN` built from it. Known: GitHub prints step `env` in the log header; this is the accepted exception, not an error message or a test report.
- `audit`: `uv export --locked --all-groups --no-emit-workspace --format requirements-txt -o "$RUNNER_TEMP/requirements.txt"`, then pip-audit installed from `.github/requirements/pip-audit.txt` with `uv pip install --require-hashes --no-deps --only-binary :all:` in a throwaway venv, run with `--strict --disable-pip --require-hashes` over the project requirements and over its own requirements file. A known vulnerability, a dependency that cannot be audited, or a wrong or missing hash, fails. Update: change the version in `pip-audit.in`, regenerate with the command in the header of `pip-audit.txt`, review the diff, commit both files.
- `licences`: `uv sync --locked --all-groups`, then `uv run python scripts/check_licences.py`.
- `compose-config` (Linux): `docker compose -f deploy/docker-compose.yml config` without `POSTGRES_PASSWORD` must fail (the step asserts the non-zero exit); with a dummy value, the output must hold `host_ip: 127.0.0.1` for the published port and no other host IP.
- No `|| true`, no `continue-on-error`, nothing that turns a failure or pytest exit code 5 into success.
- `tests/test_pins.py` (plain text parsing, no YAML dependency): every `uses:` is a 40-hex SHA followed by a version comment; the uv version in `setup-uv` equals `required-version`; the PostgreSQL image reference in compose equals the one in the workflow and carries a digest. Added on 2026-12-23 (security review MIN-4, Victor): triggers exactly pull_request and push on develop, no `pull_request_target`, `workflow_dispatch` or `workflow_run`; a single top-level `permissions: contents: read`; `persist-credentials: false` on every checkout and `enable-cache: false` on every setup-uv; no `continue-on-error`, `|| true` or `|| :`; `timeout-minutes` on every job; every requirement of `.github/requirements/pip-audit.txt` pinned with `==` and a sha256 hash. Each check has negative tests on broken copies.
- Added on 2026-12-24 (Critical review of ST5, impl-critique): every `image:` line in the workflow and compose has the exact form `image: <ref>`; `persist-credentials`, `enable-cache` and the uv `version` are read only as direct children of `with:`; only `shell: bash` is accepted and `defaults:` is refused; `uses:` names come from an exact allow-list (`actions/checkout`, `astral-sh/setup-uv`), so a new action means editing the test (D64); every job starts with checkout, setup-uv, then exactly `uv sync --locked` (optionally `--all-groups`) with no other key, and every multi-line script declares `shell: bash`; a job defined twice is refused; every file under `.github/workflows` is checked. The audit export is followed by checks that it holds `psycopg` and `pytest`, since pip-audit passes on an empty file.
- Proves: S01-1 (CI part), S01-5 (automated), TC-22 (real run), the CI rules of the spec.
- How a bug would show: `tests/test_pins.py` fails when a pin, a trigger, a permission, an input, a timeout, a required check or a hash is missing or weakened, each property with negative tests on broken copies; the S01-2 throwaway runs show each check failing in its own step. Silent-pass risk: a job or step that cannot fail, or a pin test that matches nothing; test_pins.py fails on a missing match rather than passing.

## Order

ST1 first. Then ST2, ST3, ST4 (independent). ST5 last (it runs all of them). After each subtask: lint, format check, type check, fast tests, and from ST4 on also `uv run mypy --strict scripts` (same check as CI), then one commit (Conventional Commits, one line, English; no co-author line, no AI or tool attribution, in commits, PRs, comments or files).

## S01-2 throwaway branch (orchestration, after ST5)

Branch `feature/tracechain-s01-ci-proof` from the s01 branch, pushed, draft PR to `develop`. Two commits, so the stale lock does not mask the other errors:

1. A ruff lint error, a format error, a mypy error in `jalonia.tracechain` and a failing fast test, lock valid. Expected: `lint`, `format`, `typecheck`, `tests-linux` each fail in their own job, and the first `macos` step fails while the other `macos` steps still run; the other jobs stay green.
2. Errors reverted, `uv.lock` left out of date with `pyproject.toml`. Expected: every job fails at `uv sync --locked` (proves "a lock out of date fails").

Run links go into the s01 PR; then the draft PR is closed without merge and the branch deleted.

## Test case mapping

| Test case | Subtask | Test |
| --- | --- | --- |
| TC-22 | ST4, ST5 | `tests/test_check_licences.py`; CI job `licences` over the real environment |
| S01-1 | ST1, ST5 | `packages/tracechain/tests/test_import.py` and `test_slow_smoke.py`, green in `tests-linux`, `slow-linux` and the `macos` job |
| S01-2 | Orchestration | Failed runs of the throwaway branch, linked in the PR |
| S01-3 | ST3 | `test_db_connect.py` (CI `tests-linux`), `test_db_fixture_failures.py` |
| S01-4 | ST1 | `test_import.py`; CI job `typecheck` |
| S01-5 | ST2, ST5 | CI job `compose-config`; `tests/test_pins.py` for the image |

## Security review: yes (approved, V-3)

Reason: s01 sets the supply chain (dependencies, lock, action pinning, audit, licence check), the CI permissions and the one accepted secret exception, the Docker port binding and the handling of the test DSN. These are trust boundaries for every later spec.

## Before the PR

Slow tests, audit and licence check (in CI and locally where possible); `git diff develop... ` searched for U+2014 and for secrets (only the CI throwaway password and the `change-me` placeholders are expected); code-reviewer; security-reviewer. Then `docs/specs/README.md` (s01: In review) and `progress.md` updated, PR opened with start and end times, Victor's time line, test mapping, reviewer verdicts, and `docs/deferred.md` additions (none expected).

## Plan review

plan-reviewer verdict: VALIDÉ AVEC RÉSERVES. Reserves taken into this version: GPL free-text and `WITH` detection, exceptions never lift GPL, classifier table (ST4); real conftest and DSN removed in the pytester test, no `--showlocals`, no assertion on the DSN (ST3); root `[project]` with `package = false`, `--import-mode=importlib` (ST1); `mypy --strict scripts` run locally from ST4 on. Choices the review flagged for Victor (V-4 a to d, V-5) were approved by him.

## Verification

- Locally: `uv sync --locked`; the five commands of CLAUDE.md; `TRACECHAIN_TEST_DSN` unset then `uv run pytest -m db` fails; `docker compose -f deploy/docker-compose.yml up -d postgres` with `deploy/.env`, then `uv run pytest -m db` passes; `docker compose ... config` without the password fails.
- In CI: every job green on the s01 PR, Linux and macOS; the S01-2 runs red where expected.
