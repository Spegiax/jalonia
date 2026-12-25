# tracechain V1 - s05 Example and documentation - choices made by the orchestration (D95)

One line per point: what was chosen, why, how to undo.

| # | Chosen | Why | How to undo |
| --- | --- | --- | --- |
| R1 | Branch created from `feature/tracechain-s04-verify`, PR stacked on it (base `feature/tracechain-s04-verify`) | Victor asked to stack the PRs to the end of V1 while PR #8 is not merged | Retarget the PR to `develop` once #8 is merged |
| R2 | The example reads one variable, `TRACECHAIN_EXAMPLE_DSN`, the connection string of a superuser on a throwaway database | The schema script (D103), the demo login roles and the trigger bypass of `tamper.py` all need a superuser; one variable keeps the quick start short | Three variables (writer, reader, superuser) and a separate setup step |
| R3 | The scripts refuse any database whose name is not `tracechain_test` | `tamper.py` forges a row: it must never run on a journal that matters (deny by default) | Remove the name check, or make the name configurable |
| R4 | Demo login roles `tracechain_example_writer` and `tracechain_example_reader` dropped and re-created at each run with a new random password, sent as a SCRAM verifier | No secret stored anywhere, no password in a statement or the server log (rule 7); the `tracechain_` prefix keeps the test cleanup valid | Keep the roles between runs and ask for their passwords |
| R5 | The scripts exit with the exit code of `tracechain verify` (0, 1), or 2 for their own errors | The script shows `verify`, it does not judge it; the test checks the expected codes | Exit 0 when the demo behaved as expected |
| R6 | `tamper.py` changes the last `tool.executed` entry in error to `status = 'ok'`, `error_code = NULL` | A plausible forgery (hiding a failure) that stays valid against B1, so only the hash catches it | Change another field or another row |
| R7 | `mypy --strict examples` added to the CI `typecheck` job | The examples are code shown to readers; same standard as `scripts/` | Remove the step |
| R8 | One README, at the repository root; no `packages/tracechain/README.md` | Publication on PyPI is not in V1; one README to keep up to date | Add a package README when publishing |
| R9 | Security review: yes | The example holds a superuser connection string, creates logins with passwords and disables the triggers; the threat model states the security limits of V1 | - |
| R10 | `examples` added to pytest `pythonpath` (root `pyproject.toml`) | `test_example.py` imports `_demo` in-process for the refusal and unexpected-error tests | Import by file path in the test |
| R11 | Demo login strings built from the effective parameters of the superuser connection (host, hostaddr, port, dbname); no `PG*` variable passed to `verify` | libpq reads `PG*`: without this, `verify` could read another database than the one written (plan review reserve 2) | Build from the original string only |
| R12 | `examples` added to `mypy_path` (root `pyproject.toml`) | `mypy --strict examples` cannot resolve `import _demo` without it | Remove it and pass `MYPYPATH=examples` in the CI step |
| R13 | ST3 and ST4 committed together (4fcee69), and before ST1 (899d4c2): the README described `examples/` one commit before they existed | Written in parallel by two agents; no history rewrite (no force push) | - |
| R14 | A second PostgreSQL container (`jalonia-s05-pg`, 127.0.0.1:5433) used for the local runs of this branch | Another session ran its slow tests on the same cluster at the same time, and TC-21 failed once on its 100,000 entries; roles are cluster-wide, so a second database is not enough | `docker rm -f jalonia-s05-pg` |
| R15 | After D109, the scripts' own lines (`seq=...`, `tampered ...`, `ERROR <step>: <reason>`) stay text; only the lines of `verify` are JSON, passed through unchanged | Human-facing demo lines; nothing reads them; the test checks the JSON objects of `verify` exactly | Print the scripts' lines as JSON objects too |
| R16 | After #8 was squash-merged, `origin/develop` merged into this branch (no rebase, no force push), s04 marked Done (#8) in `docs/specs/README.md`, PR retargeted to `develop` | The branch held the s04 commits; a merge keeps the pushed history | - |

## To review with Victor

Points decided by the orchestration while Victor was away (2026-12-25, from 00:24 Paris time), to be reviewed together.

| # | Point | What was done | What to decide |
| --- | --- | --- | --- |
| V1 | No stop at plan review: the plan was reviewed by plan-reviewer and its reserves applied without Victor | Plan and review in `plan.md` | Read the plan and confirm, or ask for changes in the PR |
| V2 | Security review decided by the orchestration (yes, R9); usually decided by Victor case by case | security-reviewer ran | Confirm |
| V3 | D72 said the threat model and the compliance document hold the tracechain part and "the rest copied from the vision"; the s05 spec excludes other bricks' documentation | Only the tracechain sections written, with a pointer to the vision for the long-term model | Keep, or copy the vision tables into `docs/` (they are in French and cover the five bricks) |
| V4 | The CI workflow runs only on pull requests to `develop`: this stacked PR gets no CI run, so the Status column of TC-21 comes from a local run | Local run recorded in the PR; CI runs once the PR targets `develop` | Accept, or add `feature/**` to the `pull_request` branches of the workflow |
| V5 | GDPR: a pseudonym in `actor` (`user:U-0042`) stays personal data for the organisation that holds the key (GDPR art. 4(5), recital 26; CJEU C-413/23 P, 4 September 2025). D73 says "no personal data in the log" | The compliance document states that the log holds no direct identifier but can hold pseudonyms, which are personal data for whoever can re-identify them | Amend D73 wording ("no direct identifier; pseudonyms only, personal data for the controller"), or restrict `actor` types in a format 2 |
| V6 | The scripts run only on a database named `tracechain_test` (R3): a functional choice on who can run the example and where | Applied | Keep, or make the name configurable |
| V7 | (V9 of s04 and D109 now settle the output format.) The README keeps "All rights reserved" of the current README (D09) | Kept as is | Confirm the status and licence line |
| V8 | TC-21 cannot pass in CI while the PR targets `feature/tracechain-s04-verify` (V4): the "Done when" of the spec and the Status column stay pending until the PR targets `develop` | Local run recorded | Retarget after #8 is merged and check the CI run |
| V9 | D102 says a superuser can bypass the triggers only by disabling or dropping them, "which verify detects": true only at the time `verify` runs (disable, tamper, re-enable leaves no trace), and `ALTER TABLE ... ALTER COLUMN TYPE ... USING` rewrites rows without the UPDATE trigger (changed values still break the hash) | The threat model states the restriction | Proposed new text: "Les triggers refusent UPDATE, DELETE et TRUNCATE pour tous les rôles, superutilisateur compris ; un superutilisateur ou le propriétaire peut les contourner (désactivation, suppression, réécriture de table) ; verify détecte un trigger absent ou désactivé au moment où il tourne, et une valeur modifiée par la chaîne de hash" |
| V10 | The Type check line of CLAUDE.md lists `-p jalonia.tracechain` only; CI also checks `scripts` and now `examples` | CLAUDE.md not edited (no agent edits it) | Update the line to the three commands |
| V11 | The README states the versions tested (Python 3.14, PostgreSQL 18); D80 allows Python 3.12 and PostgreSQL 16, neither run in CI (s04 V8; `requires-python` is `==3.14.*`) | Written as such | Align D80 with what is tested, or add versions to the CI matrix |
| V12 | Code review M6 and TC-23: the legal references of `docs/compliance.md` (Regulation (EU) 2026/1744 and its dates, AI Act art. 12, 19, 26(6), 113, CJEU C-413/23 P point 86) were checked on EUR-Lex by the writing agent; the reviewers could not check them | Links in the document | Open the links during the TC-23 review |
| V13 | Demo login roles expire one hour after each run (`VALID UNTIL`, security review M1) and the example passes the TLS settings of the superuser connection to `verify` (security review I1) | Applied and tested | Confirm |

