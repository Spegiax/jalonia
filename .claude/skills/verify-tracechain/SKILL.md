---
name: verify-tracechain
description: End-to-end verification of the tracechain brick, run locally on fictional data only. Use it after any change to packages/tracechain/, examples/ or the tracechain specs, and before opening a pull request that touches tracechain. It runs lint, types and tests, replays the fake agent trace step by step, proves the tampering detections and the SECURITY.md invariants that concern tracechain, and ends with a pass or fail report per point with the exact command to rerun.
---

# verify-tracechain

Reproducible verification of tracechain, on the developer's machine, against a throwaway PostgreSQL, with fictional data only. It changes no code and writes no test. It reports; it never decides that a failure is acceptable.

References: `CLAUDE.md` (commands, rules), `docs/SECURITY.md` (invariants), `docs/threat-model.md` (tracechain V1 section), `docs/specs/tracechain/contract-v1.md` (test cases TC-01 to TC-33).

## Rules for the whole run

1. **A failure is never hidden or worked around.** No `|| true`, no `-k` or `--deselect` to drop a failing test, no `--lf` rerun reported as the result, no `xfail` or `skip` added, no retry until green, no edit of a test or of the code to make it pass. A test that fails, errors, is skipped or is not collected counts as FAIL.
2. **Every step runs, even after a failure**, so that the report is complete. A step that cannot run (no Docker, no database, missing file) is reported as NOT RUN with its reason, never as PASS.
3. **Fictional data only.** Only the scripts and tests of the repository write to the database. Never point any variable below at a database that holds real data: the db tests drop the `tracechain` schema and every `tracechain_*` role of the cluster.
4. **No secret in the report.** Never print a connection string, a password or the content of `deploy/.env`. Commands in the report use the variable names, not their values.
5. Record the exact command and its exit code for every point.

## Step 0. Prerequisites

Run from the repository root:

```sh
docker compose -f deploy/docker-compose.yml up -d postgres
set -a; . deploy/.env; set +a
uv sync --locked --all-groups
```

`deploy/.env` is a copy of `deploy/.env.example` with a local password (never committed). It sets `TRACECHAIN_TEST_DSN` and `TRACECHAIN_TEST_PG_RESTART`. The example scripts also need:

```sh
export TRACECHAIN_EXAMPLE_DSN="host=127.0.0.1 port=5432 dbname=tracechain_test user=postgres"
```

with the password in `~/.pgpass` (mode `0600`), as the README explains.

Then check which test files exist, because specs s04 and s05 may not be merged in the branch under test:

```sh
ls packages/tracechain/tests/ examples/
```

Expected for the full V1: `test_verify_chain.py`, `test_verify_cli.py`, `test_verify_large.py`, `test_verify_protections.py`, `test_verify_rows.py` (s04) and `test_example.py`, `examples/fake_agent.py`, `examples/tamper.py` (s05). A missing file makes every point that needs it NOT PRESENT in the report.

## Step 1. Lint, format and types

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy --strict -p jalonia.tracechain
uv run mypy --strict scripts
uv run mypy --strict examples
```

Each command is one point. Exit code 0 is PASS, anything else is FAIL. `mypy --strict examples` is NOT PRESENT if `examples/` does not exist.

## Step 2. Tests

```sh
uv run pytest -m "not slow"
uv run pytest -m slow
uv run python scripts/check_licences.py
```

The slow run covers concurrency, killed writers, a PostgreSQL restart and 100,000 entries (TC-08, TC-28, TC-29, TC-31, TC-32). It needs `TRACECHAIN_TEST_PG_RESTART`; without it TC-29 fails, by design. The dependency audit runs in the `audit` job of `.github/workflows/ci.yml` (pip-audit installed with `--require-hashes`); report it from the CI run of the branch, or as NOT RUN.

Report the pytest summary line (passed, failed, errors, skipped). Any skipped db test is a FAIL: the fixtures never skip on purpose.

## Step 3. End-to-end scenario: the trail of a fictional agent

Goal: rebuild step by step what a fictional agent did, and find where the run diverged.

1. Write the trace (5 steps, step 4 fails):

   ```sh
   uv run python examples/fake_agent.py
   ```

   Expected: five `seq=` lines (`request.received`, `tool.requested`, `tool.allowed`, `tool.executed` with `status=error`, `response.sent`), then one JSON line from `verify` with `"result":"ok"`. Note `last_seq` and `last_entry_hash`.

2. Rebuild the trail with one read-only query, in `seq` order, never in `ts` order (inside the throwaway container; nothing is written):

   ```sh
   docker compose -f deploy/docker-compose.yml exec -T postgres psql -U postgres -d tracechain_test -c "SELECT seq, trace_id, span_id, parent_span_id, actor, action, status, error_code FROM tracechain.tracechain_entries ORDER BY seq"
   ```

   Check by reading the output: each step's `parent_span_id` is the `span_id` of the step before it (the first is null); every row has the same `trace_id`; the first row whose `status` is not `ok` is where the run diverged (expected: `tool.executed`, `status = error`, with its `error_code`). There is no `tracechain replay` in V1 (contract V1, excluded scope): this query is the replay.

3. Tamper, then let `verify` find the change:

   ```sh
   uv run python examples/tamper.py
   ```

   Expected: `verify` exits 1 and its JSON line names the anomaly type and the `seq` of the forged `tool.executed` row. The point PASSES only if the named `seq` is the row that `tamper.py` changed.

The automated version of this scenario is TC-21 (`test_example.py`); report both.

## Step 4. Tampering detection

Each line is one point of the report. The test names are in the files listed in Step 0; run a single case with `uv run pytest <file> -k <name>` only to rerun it, never to replace the full run of Step 2.

| Change to the log | Expected | Test case | File |
| --- | --- | --- | --- |
| A field of one entry modified | `HASH_MISMATCH` at that `seq` | TC-13, TC-24 (every column, first and last entry) | `test_verify_chain.py` |
| An entry modified with its own hash recomputed | `BROKEN_LINK` at the next `seq` | TC-14 | `test_verify_chain.py` |
| An entry deleted in the middle, or the first one | `SEQ_GAP` | TC-15, TC-25 | `test_verify_chain.py` |
| Two entries swapped (reordering) | Detected | TC-25 | `test_verify_chain.py` |
| An entry inserted in the middle | `BROKEN_LINK` | TC-16 | `test_verify_chain.py` |
| An entry duplicated at the end | Detected | TC-25 | `test_verify_chain.py` |
| Unknown `format_version` | `UNKNOWN_FORMAT` | TC-17 | `test_verify_chain.py`, `test_verify_cli.py` |
| Trigger disabled or dropped, UPDATE granted to the writer | `PROTECTION_MISSING`, exit 1 | TC-33 | `test_verify_protections.py`, `test_verify_cli.py` |
| The last 10 entries deleted | **Not detected**, `verify` returns 0: documents the D77 limit, must stay green | TC-20 | `test_verify_chain.py` |

Report TC-20 as "PASS (documented limit)", never as a detection.

## Step 5. Extreme cases

| Case | Test case | File |
| --- | --- | --- |
| Empty log: valid, 0 entries | TC-18 | `test_verify_chain.py`, `test_verify_cli.py` |
| Very large volume: `verify` over 100,000 entries, constant memory, duration reported | TC-32 | `test_verify_large.py` (slow) |
| Concurrent writes: 1,000 appends from 4 processes, no gap | TC-08 | `test_append_concurrency.py` (slow) |
| 8 writers killed at random: no gap, no fork | TC-31 | `test_append_concurrency.py` (slow) |
| Process killed in the middle of an append | TC-28 | `test_append_concurrency.py` (slow) |
| PostgreSQL restarted between two appends | TC-29 | `test_append_restart.py` (slow) |
| Clock going backwards between two appends | TC-30 | `test_append.py` |
| Timestamping authority unavailable | **NOT TESTABLE IN V1**: there is no RFC 3161 timestamping (D36 deferred to V2) | - |

## Step 6. SECURITY.md invariants that concern tracechain

| Invariant (`docs/SECURITY.md`) | Proof in V1 | Missing |
| --- | --- | --- |
| No prompt, response or personal value stored, not even as a hash | Format 1 refuses free text on append: TC-03 to TC-06 and TC-26 (`test_entry_validation.py`, `test_canonical.py`), TC-11 (`test_append.py`: nothing written on refusal) | No test yet appends the fictional agent's trace and then scans every stored column, and the output of `verify`, for a fictional prompt, its fragments and its SHA-256. Approved by Victor on 2026-12-25 as a new contract test case (TC-34), to be built in its own PR; until it exists, report it as NOT PRESENT. A direct INSERT by the writer role bypasses format 1 and `verify` does not check it (`docs/deferred.md`) |
| No prompt content in the OpenTelemetry exports | **NOT TESTABLE IN V1**: there is no OpenTelemetry integration (contract V1, excluded scope; D12) | The whole OpenTelemetry integration and its export test |
| Tamper-evident log | Step 4 | Detection of a deleted tail and of a full rewrite needs signatures (D63) and anchoring (D36), both V2 |
| Synchronous verification before sensitive actions | **NOT APPLICABLE IN V1** (D35 deferred to V2) | Verification API, reconciliation, failure mode |
| Destructive action held, approval sent to the user | **NOT APPLICABLE** to tracechain (tool-kit and token-broker, D34, D39) | - |

A row marked NOT TESTABLE or NOT APPLICABLE is never counted as PASS.

## Step 7. Final report

Write the report in French (CLAUDE.md: reports to Victor in French). One table, one row per point of Steps 1 to 6, in this order:

| Point | Statut | Commande exacte à relancer | Détail |
| --- | --- | --- | --- |

Allowed values of Statut: `PASS`, `FAIL`, `NOT RUN` (with the reason), `NOT PRESENT` (the test file is not in this branch), `NOT TESTABLE IN V1`, `NOT APPLICABLE`. Detail gives the exit code, the pytest summary line or the anomaly line of `verify`, never a secret.

Then three short lists:

1. **Échecs**: every FAIL and NOT RUN, with its command. If the list is empty, say so in one line.
2. **Tests manquants**: every gap listed in Steps 5 and 6, and every NOT PRESENT file. Do not write these tests in this skill.
3. **Verdict**: "tracechain vérifiée" only if no point is FAIL, NOT RUN or NOT PRESENT. Otherwise "tracechain non vérifiée", with the number of points in each status.
