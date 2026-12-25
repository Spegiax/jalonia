---
name: verify-integration
description: Verification of the Jalonia bricks working together, run locally on fictional data only, in particular that a brick simulated as compromised cannot contaminate the others. Use it after any change to a brick that interacts with another, and before opening a pull request that touches more than one brick. Today only tracechain has code, so the skill reports what is missing instead of running a cross-brick test.
---

# verify-integration

Reproducible verification that the existing bricks work together and that one compromised brick does not spread to the others (`docs/SECURITY.md`, "Impact of a compromised brick and what limits the spread"). It changes no code and writes no test.

## Rules for the whole run

The rules of `verify-tracechain` apply: a failure is never hidden or worked around, every step runs, fictional data only, no secret in the report, a step that cannot run is NOT RUN and never PASS.

## Step 0. Which bricks exist

```sh
ls packages/
```

A brick exists when `packages/<brick>/` holds a package with tests. Run `verify-<brick>` for each one first: an integration check on a brick that fails its own verification is NOT RUN.

## Step 1. Is a cross-brick test possible

A test of "a compromised brick cannot contaminate the others" needs at least two bricks that exchange something, and the mechanism that stops the spread. With the bricks of `docs/SECURITY.md`:

| Scenario (`docs/SECURITY.md`) | Bricks needed | Mechanism needed | Source |
| --- | --- | --- | --- |
| pseudonymizer stops masking; egress-guard blocks the call and logs it | pseudonymizer, egress-guard, tracechain | Shared key-validated detectors | Vision §18 (demo 2b.5) |
| tool-guard lies about the user or skips the approval; token-broker refuses | tool-guard, token-broker, identity source | token-broker checks identity and approval itself | Vision §21 (lot 4.4) |
| token-broker key stolen; the tool refuses the forged token | token-broker, tool-kit, tool-guard, tracechain | Synchronous check by the tool | D35 (V2), vision §22 scenario 2 |
| A brick writes an entry for an action of another brick; tracechain refuses it | tracechain and any other brick | Per-brick signatures, "who writes what" | D63 (V2) |
| tool-executed without tool-allowed and token-issued; alert | tool-kit, tool-guard, token-broker, tracechain | Reconciliation | Vision §16 (lot 1.8), V2 |

If no row has all its bricks and its mechanism in the repository, the cross-brick test cannot run. Today only `packages/tracechain/` exists, and signatures, synchronous verification and reconciliation are excluded from tracechain V1 (contract V1, excluded scope; D35, D58, D63).

## Step 2. What can still be checked with one brick

Each check is one point of the report.

| Check | Command | Expected |
| --- | --- | --- |
| tracechain installs and imports alone, with no other brick and without the workspace dev group (D28, D90) | `uv run --no-dev --package jalonia-tracechain python -c "from jalonia import tracechain"` | Exit 0. Installed alone, tracechain depends on `psycopg` without its `binary` extra, so the import needs the libpq library of the system. Without it the import fails: report FAIL with that reason, never PASS |
| tracechain depends on no other Jalonia package | Read the `dependencies` of `packages/tracechain/pyproject.toml` | No `jalonia-` dependency |
| A compromised writer cannot change or delete past entries | `uv run pytest packages/tracechain/tests/test_schema.py` (TC-09, TC-10) | PASS |
| A compromised database administrator who changes a past row is caught by `verify` | `verify-tracechain` Step 4 | PASS |

These checks show that tracechain stands alone. They do not prove anything about the spread between bricks: say so in the report.

## Step 3. Final report

Write the report in French (CLAUDE.md). One table:

| Point | Statut | Commande exacte à relancer | Détail |
| --- | --- | --- | --- |

with one row per check of Step 2, and one row per scenario of Step 1 with the status `NOT RUN` and the reason "briques ou mécanismes absents".

Then a list **Ce qui manque pour le test de contamination**, built from Step 1. As of the current phase:

1. A second brick with code: pseudonymizer and egress-guard come next in the build order (D31), with no spec yet.
2. Per-brick signatures of trace entries and the "who writes what" check (D63, V2).
3. Synchronous verification by the tool before a sensitive action, and the failure mode (D35, V2).
4. Automatic reconciliation of `tool.executed`, `tool.allowed` and `token.issued` (vision §16, V2).
5. A compose file that starts several bricks on separate networks (vision §22, lot I.1).
6. Validation of the countermeasures of the threat model (P03) and of the key design (P01).

Verdict: "intégration non vérifiable" as long as Step 1 has no runnable scenario. Never "intégration vérifiée" on the strength of Step 2 alone.
