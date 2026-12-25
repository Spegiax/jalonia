# Jalonia - CLAUDE.md

Jalonia is a personal security project for AI deployment: 5 independent bricks (tracechain, pseudonymizer, egress-guard, tool-guard, token-broker) and 2 libraries (tool-kit, entry-kit), published under the `jalonia-` prefix. Python, uv, PostgreSQL as the only mandatory third-party service. One repository; each brick is a package in `packages/<brick>/`, installable alone, under the `jalonia` namespace (`from jalonia import tracechain`, D90).

Victor validates every plan and merges every PR. When in doubt, stop and ask Victor. Never decide a functional choice.

## Principle documents

Read `docs/PRODUCT.md`, `docs/DESIGN.md` and `docs/SECURITY.md` before any design or implementation work: plan, spec, code, test or review. They describe the long-term target; the current phase and the contract of the version prevail for what is built now (D61).

If a plan, a spec, a decision or a request contradicts one of them, stop and report the contradiction to Victor, quoting both texts. Never work around it, never pick one side silently, and never edit a principle document to remove the contradiction without Victor's approval.

## Current phase

tracechain V1 only (D56, D58). Contract: `docs/specs/tracechain/contract-v1.md`, split into five specs `s01` to `s05` in the same folder. Status of every spec: `docs/specs/README.md`. Every other idea goes to `docs/deferred.md`, with no design work until V1 is released.

## Non-negotiable rules

1. **Fictional data only.** No real data, and no data, name, process or need of any employer or client, anywhere in the repository or its history.
2. **Record actions, never content.** No prompt, response or personal value in any log entry. No personal data even as a hash (D73).
3. **Deny by default.** Invalid input raises an explicit error. Nothing is filtered or fixed silently. A failed check blocks. Never report success when a step failed or could not run.
4. **Every brick may be compromised.** No brick trusts another on its word.
5. **AI provider independent.** No brick depends on a specific AI provider.
6. **Tests cover the extreme and tampering cases**, in addition to the nominal cases, for every brick (D82).
7. **No secret** in the repository, tests, examples, logs or error messages. Connection strings never appear in an error. `.env` is never committed; `.env.example` holds no real value.
8. **Never use the em dash character**, in code, docs, commit messages or reports.

## Dependencies and licences

- As few dependencies as possible (D64). Adding a dependency, runtime or development, requires Victor's approval.
- No GPL or AGPL dependency. LGPL is accepted for a library used without modification (D86).
- `uv.lock` is committed. Third-party GitHub Actions are pinned by commit SHA; workflows use minimal `permissions`.

## Commands

| Purpose | Command |
| --- | --- |
| Lint | `uv run ruff check .` |
| Format check | `uv run ruff format --check .` |
| Type check | `uv run mypy --strict -p jalonia.tracechain` |
| Tests (fast) | `uv run pytest -m "not slow"` |
| Tests (slow: concurrency, kills, restarts, 100,000 entries) | `uv run pytest -m slow` |
| Dependency audit | pip-audit installed with `--require-hashes` from `.github/requirements/pip-audit.txt`, run over the requirements exported from `uv.lock` (see the `audit` job of `.github/workflows/ci.yml`). Stable tools only: no uv preview feature |
| Licence check | `uv run python scripts/check_licences.py` |
| Test database | `docker compose -f deploy/docker-compose.yml up -d postgres`; tests read `TRACECHAIN_TEST_DSN` |

Tests that prove an integrity or security property run against the real PostgreSQL, never a mock.

## Paths

| What | Path |
| --- | --- |
| Contract of a version | `docs/specs/<brick>/contract-v<N>.md` (prevails over the specs) |
| Spec | `docs/specs/<brick>/sNN-<name>/spec.md` |
| Plan | `docs/specs/<brick>/sNN-<name>/plan.md` |
| Progress file (to resume automatically) | `docs/specs/<brick>/sNN-<name>/progress.md` |
| Choices made by the orchestration (D95) | `docs/specs/<brick>/sNN-<name>/review.md` |
| Status of all specs | `docs/specs/README.md` |
| Decision log (replaces ADRs) | `docs/technical-decisions.md` |
| Product, design and security principles (read first) | `docs/PRODUCT.md`, `docs/DESIGN.md`, `docs/SECURITY.md` |
| Architecture | `docs/DESIGN.md` |
| Threat model, what each brick implements | `docs/threat-model.md` (long-term model: `docs/SECURITY.md`) |
| Compliance | `docs/compliance.md` |
| Deferred ideas (V2 list) | `docs/deferred.md` |
| Known errors | `.claude/ERRORS.md` (starts empty; no agent edits it, the orchestration does after Victor's approval) |
| Sub-agents | `.claude/agents/` |
| Verification skills (one per brick with code, plus integration) | `.claude/skills/verify-<brick>/SKILL.md`, `.claude/skills/verify-integration/SKILL.md` |
| French documentation | `docs/fr/` |

## Languages

- Code, identifiers, comments, README, specs and `docs/`: English.
- `docs/fr/`: French translation of the documentation.
- Exception (D99): `docs/technical-decisions.md` stays in French.
- Commit messages: English, Conventional Commits, one line (D83).
- Reports from agents to Victor: French.

## Branches and PRs

- Base branch: `develop`. One branch per task: `feature/<brick>-<task>`, created from `develop`.
- PRs target `develop`. Never push to `main` or `develop`, never merge, never `push --force`. `main` only receives releases, merged by Victor.
- No co-author line, no AI or tool attribution, in commits, PRs, comments or files.

## Workflow

1. The main session (architect) reads the contract and the spec, and writes `plan.md`: subtasks, level of each, test of each test case of the spec, and a line "Security review: yes/no" with its reason. Use as a reminder, not a rule: dependencies, CI, Docker, SQL, roles, trust boundaries.
   The orchestration may edit a spec only to apply a decision Victor has made, citing it in the commit and the PR. Any other change to a spec or a contract is proposed to Victor first.
2. **plan-reviewer** reviews the plan. The architect then presents plan and review to Victor and waits for his approval, including the security review decision, which Victor makes case by case.
3. Each subtask goes to the implementer of its level (below). Sub-agents never commit.
4. After each subtask, the orchestration runs lint, format check, type check and fast tests, then commits.
5. Before the PR: slow tests, dependency audit, licence check, then **code-reviewer**, and **security-reviewer** if the validated plan says so.
6. The orchestration updates `docs/specs/README.md` and `progress.md`, then opens the PR to `develop`. No automatic merge.

Stops for Victor (D95): only at plan review (step 2) and at the PR (step 6). Stop earlier only for: a functional choice, a dependency not in the validated plan, a change of scope, a non-negotiable rule at stake, an irreversible step, or a blocker. Every other choice is made by the orchestration, which picks the reversible option and records it in `docs/specs/<brick>/sNN-<name>/review.md` (one line per point: what was chosen, why, how to undo). The PR description links `review.md`.

## Levels

| Level | Agent | In this project |
| --- | --- | --- |
| Critical | impl-critique | Canonical form and hashing; validation of entries; append with lock; SQL schema, roles and triggers; `verify` core; tampering, concurrency and crash tests; licence check; anything touching a trust boundary |
| Standard | impl-standard | CLI wrapper of `verify` (arguments, output); examples; GitHub Actions workflows |
| Simple | impl-simple | `pyproject.toml` and uv workspace; ruff, pytest and mypy settings; docker compose PostgreSQL without roles; `.env.example`; documentation skeletons |

Rule: a subtask whose bug could let a check, a test or a protection pass silently is Critical, whatever the table says. Every plan states, for each subtask, how a bug in it would show.

When unsure, take the higher level.

## What every PR states

- Orchestration time: the orchestration records the UTC time when it starts the task and when it opens the PR (`date -u`), and writes both times and the duration (D76).
- Victor's time: an empty line "Victor's time:" that he fills in.
- Each test case of the spec and the test that proves it, in a table with a Status column filled from the CI run, with the link to that run.
- The verdict of code-reviewer, and of security-reviewer when it ran.
- Anything added to `docs/deferred.md`.
- The points of `review.md`, with a link to it.
