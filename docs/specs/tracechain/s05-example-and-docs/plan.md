# tracechain V1 - s05 Example and documentation - plan

Spec: `docs/specs/tracechain/s05-example-and-docs/spec.md`. Contract: `docs/specs/tracechain/contract-v1.md` (prevails), sections B8 and B9.
Task start (UTC, D76): 2026-12-24T23:24:30Z.
Branch: `feature/tracechain-s05-example-and-docs`, from `feature/tracechain-s04-verify` (PR #8, not merged). PR to `feature/tracechain-s04-verify` (stacked), no merge.

Status: written while Victor was away (2026-12-24, from 00:24 Paris time). Victor asked to stack the PRs to the end of V1 and to record the decisions to review with him: there is no stop at plan review this time. The plan is reviewed by plan-reviewer, its recommendations are taken, and every choice is recorded in `review.md`, section "To review with Victor", recalled in the PR description.

## Context

s02 to s04 delivered the entry model, the storage, `Journal.append` and `tracechain verify`. s05 shows V1 working end to end (B8) and states what it proves and what it does not (B9, D77). It carries TC-21 (automated, in CI) and TC-23 (manual: Victor reviews the documents).

Inputs from s04 (`s04-verify/plan.md`, "Notes for s05", and `s04-verify/review.md` V1 to V9):

- Threat model: the protection check holds at the time it runs ("disable, tamper, re-enable" leaves no trace); `ALTER TABLE ... ALTER COLUMN TYPE ... USING` rewrites rows without firing the UPDATE trigger; a privilege given to `PUBLIC` that adds nothing to the writer or the reader (`GRANT SELECT TO PUBLIC`) is not reported; a superuser can rename the schema after the snapshot and present another table (class B9); `verify` does not check the B1, B3, B4 rules (V6); `verify` trusts the server (V5).
- README: `sslmode=verify-full` and `channel_binding=require` for `verify` (V5); the `PROTECTION_MISSING` line format, which is not strictly `key=value` (V7); `TRACECHAIN_DSN`, the output lines and the exit codes.
- `examples/tamper.py` reuses the bypass-and-restore order of the `tamper` fixture: without the restore, `verify` reports `PROTECTION_MISSING` instead of pointing to the row.

## Dependencies

None added. Examples: `psycopg` (already a runtime dependency, D86), `jalonia.tracechain`, standard library (`os`, `secrets`, `subprocess`, `sys`, `pathlib`). Tests: pytest, `subprocess` (already there).

## Scope reminders

- No change to `jalonia.tracechain` (code, SQL script, entry model). If a subtask finds it needs one, it stops and the orchestration records it as a blocker.
- Only the tracechain sections of the threat model and of the compliance document (spec: other bricks' documentation excluded). D72 said "the rest copied from the vision": the s05 spec prevails (it excludes other bricks); see review.md.
- No video, GIF or article (spec, excluded).

## Layout

```
examples/_demo.py                                   ST1: shared helpers of the two scripts (DSN, refusals, login roles, verify run)
examples/fake_agent.py                              ST1: B8, 5 steps then verify
examples/tamper.py                                  ST1: B8, one row changed as superuser then verify
packages/tracechain/tests/test_example.py           ST1: TC-21 and the refusals of the scripts
pyproject.toml                                      ST1: `examples` added to pytest `pythonpath`, so the test imports `_demo` in-process
.github/workflows/ci.yml                            ST1: mypy --strict over examples/ (plan review reserve 5: ST2 merged into ST1)
README.md                                           ST3: repository README, tracechain V1 section, B9 limit in the first screen
docs/threat-model.md                                ST4: tracechain section
docs/compliance.md                                  ST4: tracechain section
docs/fr/README.md, docs/fr/threat-model.md, docs/fr/compliance.md    ST5: French translation
docs/specs/README.md, progress.md, review.md        orchestration
```

## Design of the example (B8)

Output of `verify` changed to one JSON object per line on 2026-12-25 by Victor's decision (D109, made in s04): the lines of `verify` quoted below in the old text form are now `{"result":"ok",...}`, `{"result":"anomaly",...}` and `{"result":"error",...}`; the scripts pass them through unchanged and their own lines stay text (review.md R15).

### Environment and refusals

- One environment variable, `TRACECHAIN_EXAMPLE_DSN`: the connection string of a **superuser** on a **throwaway** database. The scripts need a superuser: the schema script needs one (D103), the demo login roles are created by it, and `tamper.py` disables the triggers, which only the owner or a superuser can do.
- Deny by default, before anything is changed: the variable missing or made only of spaces, a connection failure, a session that is not a superuser, or a database whose name is not `tracechain_test` (the database of `deploy/docker-compose.yml` and of the CI) stops the script with exit 2. The name check protects a real journal: `tamper.py` forges a row, so it must never run on a database that matters.
- Errors are one line on stderr, `ERROR <step>: <reason>`, like `tracechain verify`: the step and the exception type only, never the connection string nor the driver text (rule 7). Raised after the `except` block, as in `_journal.py`.
- Last-resort handler (plan review reserve 1, as s04 R23): the `main` of each script catches every `Exception` not foreseen and prints `ERROR unexpected: <type>`, exit 2, even if writing to stderr fails; never a Python traceback (it could show a connection string or a demo password, and its exit code 1 would read as an anomaly). The `verify` subprocess has a timeout of 120 s; past it, exit 2.
- Effective connection (reserve 2): libpq also reads `PG*` variables (`PGHOST`, `PGPORT`, `PGDATABASE`...). The demo login strings are built from the parameters the superuser connection really used (`conn.info.host`, `hostaddr`, `port`, `dbname`), plus `user` and `password`, over the original string; the `verify` subprocess gets no `PG*` variable. So `verify` always reads the database the script wrote or tampered.
- Testable split (reserve 4): `admin_connection()` connects, then calls `check_admin(conn)`, a separate function that reads `is_superuser` and `current_database()` and refuses; the test calls `check_admin` with a stub connection.

### Demo login roles

- `fake_agent.py` applies `schema_sql()` (replayable, D103), then (re)creates two login roles: `tracechain_example_writer`, member of `tracechain_writer`, and `tracechain_example_reader`, member of `tracechain_reader`. Each run drops the role if it exists and creates it again with a new random password (`secrets.token_urlsafe(32)`), sent as a SCRAM verifier computed by libpq (as `conftest.create_login`), so the password is never in a statement, the server log or `pg_stat_activity`. The passwords live in the memory of the script only; the login connection strings are built with `psycopg.conninfo.make_conninfo` over the superuser string.
- `tamper.py` re-creates only the reader login, the same way, to run `verify`.
- The `tracechain_example_` prefix keeps the test cleanup (`reset_cluster` drops every `tracechain_*` role) valid.

### `fake_agent.py`

- One trace: `trace_id` = `secrets.token_hex(16)`, each step a new `span_id` = `secrets.token_hex(8)`, `parent_span_id` null for step 1 and the `span_id` of the step before for the others. `actor` `agent:support`. Fictional values only (rule 1).

| Step | action | status | error_code | attrs |
| --- | --- | --- | --- | --- |
| 1 | `request.received` | `ok` | - | `step: 1` |
| 2 | `tool.requested` | `ok` | - | `step: 2`, `tool: crm.lookup` |
| 3 | `tool.allowed` | `ok` | - | `step: 3`, `tool: crm.lookup` |
| 4 | `tool.executed` | `error` | `TOOL_TIMEOUT` | `step: 4`, `tool: crm.lookup` |
| 5 | `response.sent` | `ok` | - | `step: 5` |

  `duration_ms` fixed small values. Appended with `Journal(<writer login>)`. Each written entry is printed as `seq=<n> action=<action> status=<status>`: integers and closed-list values only (rule 2).
- Then runs the installed `tracechain verify` command (next to `sys.executable`, as `conftest.run_verify`) in a subprocess whose environment holds only `TRACECHAIN_DSN` (reader login), `PATH` and `HOME`, prints its stdout and stderr lines, and exits with its exit code (0 expected).
- Run twice, it appends a second trace (seq 6 to 10): the journal is append-only, nothing is reset.

### `tamper.py`

- As superuser, in one transaction: `DISABLE TRIGGER` on the three protection triggers; `UPDATE` of the last entry with `action = 'tool.executed'` and `status = 'error'`, setting `status = 'ok'` and `error_code = NULL` (the story: an administrator hides a failed tool execution; the row stays valid against B1); exactly one row must change, else rollback and exit 2 ("run fake_agent.py first"); `ENABLE ALWAYS TRIGGER` on the three; commit. Then the three triggers must be in mode `A`, else exit 2.
- Prints `tampered seq=<n>: status error -> ok`, then runs `verify` as the reader login (same helper as `fake_agent.py`), prints its lines and exits with its exit code (1 expected, `ANOMALY type=HASH_MISMATCH seq=<n>`).

### Exit codes of the scripts

The exit code of `tracechain verify` (0 valid, 1 anomaly), or 2 for an error of the script or of `verify`. Documented in the README.

## Subtasks

Level critique (with plan review reserves 5 and 6): the CLAUDE.md table puts examples at Standard. Here the scripts hold a superuser connection string, create login roles with passwords and disable the protection triggers: a bug leaks a secret (rule 7), tampers a database that matters, or leaves the triggers disabled. They touch a trust boundary, so ST1 is Critical, and its test is Critical too (a TC-21 test that tampers nothing passes silently). The CI step is merged into ST1: a mypy step that does not run lets a check pass silently. The documents are not code, but the threat model and the first screen of the README state what V1 proves: a wrong line promises more than V1 proves (D77), which is the goal of this spec. ST3 and ST4 are raised to Critical. The translation is raised to Standard: a translation that drops a limit promises more in French.

| ST | What | Level | How a bug would show |
| --- | --- | --- | --- |
| ST1 | `examples/_demo.py`, `fake_agent.py`, `tamper.py`; `test_example.py` (TC-21 and the refusals); `pythonpath`; CI step `uv run mypy --strict examples` | Critical (raised from Standard) | TC-21 fails if the 5 entries, their links, the error step or the verify results differ; the canary checks fail if a password reaches an output; the mutation checks below |
| ST3 | `README.md` | Critical (raised from Standard) | Code review compares the README with the code (command names, variables, output lines, exit codes) and with B9; TC-23 by Victor |
| ST4 | Tracechain sections of `docs/threat-model.md` and `docs/compliance.md` | Critical (raised from Simple) | Security review and code review compare each claim with the code, the tests and the decisions; TC-23 by Victor |
| ST5 | French translation in `docs/fr/` | Standard (raised from Simple) | Code review checks that every section and every limit of the English text is in the French one |

ST2 is merged into ST1 (no ST2). Order: ST1, then ST3, ST4 (ST4 uses the README vocabulary), ST5 last. After each subtask: lint, format check, type check (`-p jalonia.tracechain`, `scripts`, `examples`), fast tests, commit (one Conventional Commit line, no co-author). Slow tests before the PR.

Known errors (`.claude/ERRORS.md`, reserve 10): E01, `rtk proxy` for any `git diff`, `cat` or `curl` output sent to a file or another tool (review diffs); E02, insertions in test files anchored on the first decorator or a blank line, never on the `def` line of a decorated function.

Out of this PR (reserve 11): setting the V1 tag on `main` and any change of `version` in `pyproject.toml` stay with Victor (irreversible step); the PR only makes the tag possible.

### ST1 details

- `examples/` has no `__init__.py`; `fake_agent.py` and `tamper.py` import `_demo` from their own folder (Python puts the folder of the script first in `sys.path`). Run from the repository root: `uv run python examples/fake_agent.py`.
- `_demo.py`: `admin_connection()` (reads the variable, connects with `connect_timeout` 10 s and autocommit, checks superuser and database name), `recreate_login(conn, name, member_of) -> str` (conninfo), `run_verify(conninfo) -> int` (prints the command lines, returns its code), `fail(step, reason) -> NoReturn` (stderr line, exit 2). Typed for `mypy --strict`.
- `test_example.py` (marker `db`, uses `pg_admin`, so the cluster is clean before and after): runs both scripts with `sys.executable` as subprocesses, environment `TRACECHAIN_EXAMPLE_DSN` (the test DSN), `PATH`, `HOME` only, timeout 120 s.
  - TC-21 (`test_tc21_fake_agent_then_tamper`): `fake_agent.py` exits 0; its last line is `OK entries=5 last_seq=5 last_entry_hash=<h>` with `<h>` the `entry_hash` of `seq` 5 read as superuser; the table holds 5 rows of one `trace_id`, actions in the order above, `parent_span_id` null for `seq` 1 and equal to the `span_id` of the row before for the others, exactly one row with `status` `error` (`seq` 4, `error_code` not null); `chain_check()` returns 5. Then `tamper.py` exits 1; stdout holds `tampered seq=4: status error -> ok` and exactly `ANOMALY type=HASH_MISMATCH seq=4 expected=<recomputed> found=<stored>`, both computed in the test from the row read as superuser; row 4 has `status` `ok` in the table (the tamper changed it); the three triggers are in mode `A`.
  - `test_fake_agent_twice_appends_a_second_trace`: second run exits 0, `entries=10`, two distinct `trace_id`.
  - Refusals, each exit 2 and a line `ERROR <step>: ...` on stderr, nothing written: variable missing; variable of spaces only; a non-superuser string (the reader login of `pg_tracechain`); `tamper.py` on an empty journal (schema applied, no entry: "no entry to tamper"), after which the three triggers are still in mode `A` and the table is unchanged (reserve 3). The database name check is tested in-process on `_demo` with a stub connection that reports another name (no second database is created).
  - Unexpected error (reserve 1): an exception injected in-process (`main` with a stubbed step raising `RuntimeError`) gives `ERROR unexpected: RuntimeError`, exit 2, no traceback, no connection string.
  - Effective connection (reserve 2): with `PGDATABASE` and `PGHOST` set to other values in the environment of the scripts, TC-21 still holds: `verify` reads the database written (or the script refuses with exit 2).
  - Canary: in every run above, neither stdout nor stderr contains the password of the test DSN nor the DSN itself; a run with a DSN holding a canary password and an unreachable port prints neither.

### ST3 details (README)

The first screen, before any command: what tracechain V1 is (one paragraph), what it proves (a row altered in the database is detected by `tracechain verify`), what it does **not** detect (B9: deletion of the last entries; a complete rewrite of the chain by someone who recomputes every hash, such as a database administrator), and the hand-kept reference point (note the `last_entry_hash` printed by `verify` outside the database). Then: status (V1, work in progress, all rights reserved), quick start with the example (Docker PostgreSQL, `uv sync`, the two scripts and their expected output), use in a project (schema script as superuser with `psql -v ON_ERROR_STOP=1`, login roles members of `tracechain_writer` and `tracechain_reader` created apart, `Journal(conninfo).append(...)` with the fields and their rules, the errors raised), `tracechain verify` (`TRACECHAIN_DSN` only, D106; reader role only, D107; output lines; the `PROTECTION_MISSING` line is not strictly `key=value`; exit codes 0, 1, 2; `sslmode=verify-full` and `channel_binding=require` recommended), versions tested (Python 3.14, PostgreSQL 18 in CI; D80 allows Python 3.12 and PostgreSQL 16, which CI does not run, s04 V8), development commands (the table of CLAUDE.md), links to the threat model, the compliance document and `docs/fr/`. No literal password anywhere (reserve 7): connection strings show a placeholder, and `.pgpass` or `service=` are recommended (D106). The status line keeps "all rights reserved" of the current README (D09).

### ST4 details

- `docs/threat-model.md`: an introduction (each brick may be compromised; the other bricks' sections come with those bricks, the long-term model is in the vision), then "tracechain V1": assets (integrity of the stored entries; no content, no personal data by design), roles and trust boundaries (writer, reader, owner, superuser, network, host), and a table per attacker: what they can do, what `verify` detects (with the TC that proves it), what it does not detect. The B9 limit stated in full. The limits found in s04 (the five notes above, V5, V6), and those of the contract: a writer can append false but well-formed entries (no signature, D58, D63) or stop writing (no failure mode, D35); `AppendOutcomeUnknownError` can lead to an action recorded twice (D104); the library cannot tell that an identifier is personal data (B4). Recommendations for a deployer, without new code: keep the `last_entry_hash` outside the database, run `verify` with a dedicated reader login over TLS, keep the database administrator apart from the people whose actions are logged.
- Wording (reserve 8): the protection check holds at the time `verify` runs; D102 ("which verify detects") is not repeated without that restriction, nor the s03 line "the database does not decide validity, verify does" (s04 V6). A new wording of D102 is proposed in review.md.
- `docs/compliance.md`: what tracechain V1 brings and what stays with the organisation, for the EU AI Act (Regulation (EU) 2024/1689: logging capability of high-risk systems, art. 12; deployers keep the logs at least six months, art. 26(6); dates after the Digital Omnibus on AI, Regulation (EU) 2026/1744, published in the Official Journal on 24 July 2026: 2 December 2027 for Annex III systems, 2 August 2028 for Annex I) and the GDPR (minimisation, art. 5; security, art. 32; data protection by design, art. 25; a pseudonym in `actor` stays personal data for the organisation that holds the key, art. 4(5) and recital 26, CJEU C-413/23 P of 4 September 2025; storage limitation and V1 without purge, D89). States that it is a summary, not legal advice. Each legal reference is checked on the official source (EUR-Lex, curia) when written and linked; a claim that cannot be checked is left out (reserve 9).

### ST5 details

`docs/fr/README.md`, `docs/fr/threat-model.md`, `docs/fr/compliance.md`: same sections in the same order, brick names in English (D25), commands and identifiers unchanged, links to the English files.

## Test mapping

| TC | Test | File |
| --- | --- | --- |
| TC-21 | `test_tc21_fake_agent_then_tamper` (and `test_fake_agent_twice_appends_a_second_trace`, refusal and canary tests) | `packages/tracechain/tests/test_example.py` |
| TC-23 (manual) | Victor reviews `README.md`, the tracechain sections of `docs/threat-model.md` and `docs/compliance.md`, B9 limit included | - |

TC-21 runs in the `tests-linux` job (marker `db`, not `slow`) once the PR targets `develop`: the CI workflow runs only on pull requests to `develop` (see review.md).

## Mutation checks planned (recorded in `progress.md`)

- ST1: `tamper.py` without the `ENABLE ALWAYS` restore: TC-21 fails (`PROTECTION_MISSING` instead of `HASH_MISMATCH`, or the trigger-mode check of the script exits 2).
- ST1: `fake_agent.py` with `parent_span_id` always null: TC-21 fails on the links.
- ST1: the database name check removed: the in-process name test fails.
- ST1: an error line that prints the exception text: the canary test fails.
- ST1: the last-resort handler removed: the unexpected-error test fails (traceback, exit 1).
- ST1: demo strings built from the original string only: the `PG*` test fails.
- ST1 (CI step): a deliberate type error in `examples/_demo.py`: `uv run mypy --strict examples` fails.

## Security review

Proposed: yes. Why: the example holds a superuser connection string, creates login roles with passwords and disables the triggers; the threat model is the statement of the security limits of V1. Victor decides case by case; decided by the orchestration while he is away (review.md).

## Plan review

plan-reviewer verdict: VALIDÉ AVEC RÉSERVES. All twelve reserves taken into this version: last-resort handler and verify timeout (1); demo strings from the effective connection (2); triggers and table unchanged after a refusal (3); `pythonpath` and `check_admin` split (4); ST2 merged into ST1 (5); ST3 Critical, ST5 Standard (6); no literal password, tested versions (7); D102 wording (8); legal references checked on official sources (9); E01, E02 (10); tag and version left to Victor (11); points for Victor in review.md (12).
