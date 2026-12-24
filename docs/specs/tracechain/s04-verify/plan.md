# tracechain V1 - s04 Verify - plan

Spec: `docs/specs/tracechain/s04-verify/spec.md`. Contract: `docs/specs/tracechain/contract-v1.md` (prevails), section B7.
Task start (UTC, D76): 2026-12-24T21:19:03Z.
Branch: `feature/tracechain-s04-verify`, from `develop`. PR to `develop`, no merge.

Status: plan in review. Choices made by the orchestration: `review.md` in this folder (D95).

## Context

s02 delivered the entry model (`compute_entry_hash`, `HASHED_FIELDS`, `FORMAT_VERSION`, `GENESIS_PREV_HASH`). s03 delivered the storage (`tracechain.tracechain_entries`, three roles, three `ENABLE ALWAYS` statement-level triggers, D102, D103, D105) and `Journal.append`; its chains are checked by the test helper `check_chain`. s04 adds the `tracechain verify` command (B7): protection check through the catalogue (D88), then a streamed check of the chain, first anomaly printed, exit codes 0, 1, 2. s04 carries the V1 end criterion (D58): TC-13 to TC-16.

## Dependencies

None added. Runtime: `psycopg` (already there, D86), `argparse`, `os`, `sys` (standard library). Tests: pytest, `subprocess`, `tracemalloc`, `shutil` (standard library).

## Scope reminders

- The contract excludes a "verification API" (D35). The core of `verify` stays in a private module and is not re-exported from `jalonia.tracechain`; the only public interface is the command. Tests import the private module where they need to.
- No change to `schema_v1.sql`, to `Journal` or to the entry model. If a subtask finds it needs one, it stops and the orchestration asks Victor.

## Layout

```
packages/tracechain/src/jalonia/tracechain/_verify.py      ST1, ST2: protection check, streamed chain check, result types
packages/tracechain/src/jalonia/tracechain/_cli.py         ST3: `tracechain verify`, output, exit codes
packages/tracechain/src/jalonia/tracechain/__main__.py     ST3: `python -m jalonia.tracechain` calls the same main
packages/tracechain/pyproject.toml                         ST3: [project.scripts] tracechain = "jalonia.tracechain._cli:main"
packages/tracechain/tests/conftest.py                      ST3: fixtures `run_verify` (subprocess) and `tamper` (superuser, triggers bypassed then restored)
packages/tracechain/tests/test_verify_rows.py              ST1: pure checks over in-memory rows (no db marker, runs on macOS too)
packages/tracechain/tests/test_verify_chain.py             ST1, ST4: TC-12, TC-17, TC-18, TC-13 to TC-16, TC-20, TC-24, TC-25
packages/tracechain/tests/test_verify_protections.py       ST2: TC-33 and the protections of Q-3
packages/tracechain/tests/test_verify_cli.py               ST3: output, TC-19, exit codes, no secret in output
packages/tracechain/tests/test_verify_large.py             ST5: TC-32 (slow)
packages/tracechain/tests/test_append*.py                  ST5: TC-08, TC-28, TC-30, TC-31 also run `verify`
```

All tests that need PostgreSQL carry the `db` marker (D92); TC-32 also carries `slow`.

## Design of `verify`

### Connection and session (Q-1, Q-2)

- The connection string comes from the environment variable `TRACECHAIN_DSN`, never from the command line (an argument is visible to every user of the machine in the process list; rule 7). Missing or empty: exit 2. libpq features reached through the string (`service=`, `.pgpass`) work as usual.
- One connection, one transaction: `REPEATABLE READ`, `READ ONLY`, `search_path = pg_catalog, pg_temp`, `lock_timeout` 10 s, `connect_timeout` 10 s (as R5 of s03). The protection check and the chain read see the same snapshot: an append committed during the run is either fully seen or not at all.
- Session role check before anything else (Q-2): the session must not be a superuser and must have, on `tracechain.tracechain_entries`, `SELECT` and none of the seven other table privileges. Otherwise exit 2, "the session role is not a read-only role". So `verify` reads with the reader role, as B7 says, and a writer or administrator account is refused explicitly.

### Protection check (B7, D88, Q-3)

Run first, in a fixed order; the first missing protection is reported as `PROTECTION_MISSING` with what was expected and what was found, and the chain is not read. Every catalogue query is schema-qualified (`pg_catalog.`) and names the table by `tracechain.tracechain_entries`.

Contract items (always in scope):

1. The table exists as a permanent ordinary table (otherwise nothing else can be checked).
2. Each of the three triggers `tracechain_entries_no_update`, `_no_delete`, `_no_truncate` exists, is `BEFORE`, `FOR EACH STATEMENT`, on its event only, and calls `tracechain.tracechain_refuse_change()`; its `tgenabled` is `A`. `D`, `O` and `R` are reported (`O` and `R` are skipped under `session_replication_role`, s03 note).
3. `tracechain_writer` has, among the eight table privileges (`SELECT`, `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `REFERENCES`, `TRIGGER`, `MAINTAIN`), exactly `INSERT` and `SELECT`; `tracechain_reader` exactly `SELECT`. Checked with `has_table_privilege`, which counts privileges inherited through role membership and `PUBLIC`, and with `has_any_column_privilege` for `UPDATE` (a column-level `GRANT UPDATE (status)` passes a table-level check).

Extensions proposed in Q-3 (each closes a way around items 2 and 3, found in the s03 notes):

4. The trigger function `tracechain.tracechain_refuse_change()` is owned by `tracechain_owner`, is `plpgsql`, `SECURITY INVOKER`, has `search_path = pg_catalog, pg_temp`, and its body is the body of `schema_v1.sql` (a `CREATE OR REPLACE FUNCTION` with an empty body leaves the triggers present and enabled). The expected body is read from `schema_sql()` at run time, not copied, so the two cannot drift; a test proves the extraction finds it.
5. Row level security is neither enabled nor forced on the table: a policy can hide rows from the reader, so `verify` would check a chain other than the stored one.
6. The three group roles are members of no role (`pg_auth_members`): a membership with `SET` but no `INHERIT` (for instance of a superuser role) is not visible to `has_table_privilege` and lets the writer become that role. `schema_v1.sql` already refuses this state.

Left out of s04, added to `docs/deferred.md` (Q-3): rules on the table, other triggers, parent or child tables, privileges of roles other than the three, ownership of the schema and the table, event triggers, the memberships of the login accounts. Why: none of them changes or hides a stored row without also breaking item 2, 3, 5 or the hash chain, which `verify` then reports; `verify` reads `FROM ONLY`, so a child table is never read.

### Chain check (B7)

- Reads `SELECT <14 columns> FROM ONLY tracechain.tracechain_entries ORDER BY seq` through a server-side (named) cursor, in batches of 1,000 rows. Only the previous `seq`, the previous `entry_hash` and the count are kept: memory does not grow with the log (TC-32).
- For each row, in this order: `format_version` = 1, else `UNKNOWN_FORMAT`; `seq` = previous + 1 (1 for the first), else `SEQ_GAP`; `prev_hash` = previous `entry_hash` (genesis value for the first), else `BROKEN_LINK`; `compute_entry_hash` over the 13 hashed fields = stored `entry_hash`, else `HASH_MISMATCH`. A row that cannot be hashed (for instance `attrs` holding a JSON list or a decimal, written by an administrator) is a `HASH_MISMATCH`, expected value `not computable (rule <rule>)`.
- The row check is a pure function over an iterator of rows (`check_rows`), so its order and its edge cases are tested without a database, on Linux and macOS.
- Expected and found values for each type: `UNKNOWN_FORMAT` 1 / found version; `SEQ_GAP` expected seq / found seq; `BROKEN_LINK` previous `entry_hash` / stored `prev_hash`; `HASH_MISMATCH` recomputed / stored `entry_hash`. Only integers and hashes are ever printed, never a field value of an entry (rule 2).

### Output and exit codes

- Valid: `OK entries=<n> last_seq=<seq> last_entry_hash=<hash>` on stdout, exit 0; empty log: `OK entries=0`, exit 0.
- Anomaly: `ANOMALY type=<type> seq=<seq or -> expected=<...> found=<...>` on stdout, exit 1.
- Execution error (missing variable, connection, privileges, role check, timeout, unexpected driver error): `ERROR <step>: <reason>` on stderr, exit 2. Like `JournalError`, the message names the step and the exception type, never the connection string or the driver text, and is printed after the `except` block. Usage errors of `argparse` also exit 2.
- Any exception not foreseen exits 2, never 0 (rule 3): `main` catches `Exception` last and maps it to 2 with its type only.

## Subtasks

Level critique: the CLAUDE.md table puts the command wrapper at Standard. Here the wrapper decides the exit code, and a bug in it (an anomaly mapped to 0, an exception swallowed) lets a broken log pass as valid: by the rule "a bug that could let a check pass silently is Critical", ST3 is Critical. The test-only subtasks are Critical for the same reason: a tampering test that tampers nothing, or a memory test that cannot fail, passes silently. No subtask is Standard or Simple except the `pyproject.toml` line, kept inside ST3 because it is one line and is proved by ST3's subprocess tests.

| ST | What | Level | How a bug would show |
| --- | --- | --- | --- |
| ST1 | `_verify.py`: session setup, role check, streamed chain check, `check_rows`, result types | Critical | `test_verify_rows.py` cases on check order fail; TC-12, TC-17, TC-18 fail; mutation checks below |
| ST2 | `_verify.py`: protection check, items 1 to 3 and those of Q-3 | Critical | One TC-33 case per protection, each removed alone on an intact chain, must give `PROTECTION_MISSING` naming it; intact schema must give 0 |
| ST3 | `_cli.py`, `__main__.py`, `[project.scripts]`, output, exit codes; fixtures `run_verify` and `tamper` | Critical (raised from Standard, see above) | Exit-code table tested through the installed `tracechain` command in a subprocess; secret canary never in stdout or stderr |
| ST4 | Tampering tests TC-13 to TC-16, TC-20, TC-24, TC-25 | Critical | Each test also asserts that the tamper changed the stored row (before/after read as superuser), so a no-op tamper fails; mutation checks below |
| ST5 | `verify` added to TC-08, TC-28, TC-30, TC-31; TC-32 over 100,000 entries with duration in the report | Critical | TC-32 compares peaks at 10,000 and 100,000 entries; a mutation that loads all rows must make it fail |

Order: ST1, ST2, ST3, then ST4 and ST5 (both need `run_verify`). After each subtask: lint, format check, type check, fast tests, commit (one Conventional Commit line, no co-author). Slow tests before the ST5 commit.

### ST1 details

- `verify(conninfo: str) -> VerifyResult` (private) where `VerifyResult` is `Valid(count, last_seq, last_hash)` or `Anomaly(type, seq, expected, found)`; execution errors raise `VerifyError(step, detail)`, built like `JournalError` (no conninfo, no driver text, `__cause__` and `__context__` `None`).
- Settings set with `set_config(..., true)` and read back, as in `Journal`; isolation and read-only set with `SET TRANSACTION` first and read back.
- Tests without database: empty iterator; first row with `seq` 2; `seq` 1 with a wrong `prev_hash`; a row breaking two rules reports the first in the B7 order (four pairs); unhashable `attrs`; booleans where integers are expected (`True` is an `int`: `seq=True` must be `SEQ_GAP`, not accepted as 1).

### ST2 details

- Each protection is one query returning what was found; the Python side compares with what is expected and builds the message. No `DO` block, no function created in the database (read-only session).
- Tests: intact schema gives 0; one case per protection, each on an intact chain of 10 entries: `DISABLE TRIGGER`, `ENABLE TRIGGER` (`O`), `ENABLE REPLICA TRIGGER` (`R`), `DROP TRIGGER` (each of the three), trigger re-created `AFTER` or `FOR EACH ROW`, trigger calling another function, `GRANT UPDATE` / `DELETE` / `TRUNCATE` / `TRIGGER` / `MAINTAIN` / `REFERENCES` to the writer, `GRANT UPDATE (status)` to the writer, `GRANT INSERT` to the reader, `GRANT UPDATE` to `PUBLIC`, writer made member of `pg_write_all_data`; and for Q-3: function replaced by an empty body, function owner changed, `SECURITY DEFINER`, RLS enabled, RLS forced, writer member of a superuser role with `INHERIT FALSE`. Each asserts exit 1, `PROTECTION_MISSING`, and the name of the protection in the message.

### ST3 details

- `tracechain verify` takes no option in V1. `run_verify(dsn) -> CompletedProcess` runs the installed `tracechain` command (found next to `sys.executable`, refused if missing) with only `TRACECHAIN_DSN`, `PATH` and `HOME` in its environment, a timeout of 120 s, and returns code, stdout and stderr.
- `tamper(sql, params)` runs, as superuser, in one transaction: `DISABLE TRIGGER` on the three triggers, the statement, `ENABLE ALWAYS TRIGGER` on the three; then asserts the three are `A` again. Without the restore, `verify` would stop at `PROTECTION_MISSING` and never reach the chain.
- Tests: TC-12 (output line), TC-18, TC-19 (unreachable host on a closed local port; a login role member of no role; missing `TRACECHAIN_DSN`; empty value); superuser session and writer session refused with 2 (Q-2); a canary password in the DSN never appears in stdout or stderr in any of these cases; unknown subcommand exits 2.

### ST4 details

Each test builds 100 entries with `Journal` as the writer, tampers with `tamper`, runs `verify` as the reader, and asserts code 1, type and `seq`.

- TC-13: `status` of `seq` 50 changed: 50, `HASH_MISMATCH`.
- TC-14: same, with its `entry_hash` recomputed by `compute_entry_hash`: 51, `BROKEN_LINK`.
- TC-15: `seq` 50 deleted: 51, `SEQ_GAP` (expected 50).
- TC-16: `seq` 50 to 100 shifted by one, then a new entry inserted at 50 with `prev_hash` = hash of 49 and its own hash recomputed: 51, `BROKEN_LINK`.
- TC-20: last 10 deleted: code 0, `entries=90 last_seq=90`. Documents the B9 limit; stays green.
- TC-24: entry 1 and entry 100 modified (`status`); then one case per column of the 14, on entry 50, with the expected `(seq, type)` of each written in the test (for instance `seq` set to 1000: 51 `SEQ_GAP`; `prev_hash`: 50 `BROKEN_LINK`; `entry_hash`: 50 `HASH_MISMATCH`; `format_version` 2: 50 `UNKNOWN_FORMAT`; `parent_span_id` and `error_code` from null to a value and the reverse). The parameter list is checked against the table's columns read from the catalogue, so a column added later fails the test until covered.
- TC-25: contents of 40 and 60 swapped keeping their `seq`: 40, `BROKEN_LINK`; first entry deleted: 2, `SEQ_GAP`; last entry duplicated at the end (new `seq` n + 1, same other fields): n + 1, `BROKEN_LINK`; and the same duplicate with the primary key dropped (same `seq` twice): `SEQ_GAP`.

### ST5 details

- TC-08, TC-28, TC-30, TC-31: after the existing `chain_check`, also `run_verify` as the reader, code 0 and `entries=` equal to the expected count. `check_chain` stays as an independent oracle (rule 4: the test does not trust `verify` alone).
- TC-32: 100,000 valid entries written by a test helper with `COPY` as superuser (hashes computed with `compute_entry_hash`; `Journal` would take minutes). Memory: `verify` run in-process under `tracemalloc` at 10,000 and at 100,000 entries; the peak at 100,000 must be below 1.5 times the peak at 10,000 and below 32 MiB. Duration measured and written to the test report with `record_property` and a line of the pytest terminal summary (hook in `conftest.py`). The CLI is also run once on the 100,000 entries, code 0.

## Test mapping

| TC | Test | File |
| --- | --- | --- |
| TC-12 | `test_tc12_intact_log_prints_last_seq_and_hash` | `test_verify_cli.py` |
| TC-13 | `test_tc13_modified_entry_is_hash_mismatch` | `test_verify_chain.py` |
| TC-14 | `test_tc14_modified_entry_with_recomputed_hash_is_broken_link` | `test_verify_chain.py` |
| TC-15 | `test_tc15_deleted_entry_is_seq_gap` | `test_verify_chain.py` |
| TC-16 | `test_tc16_inserted_entry_is_broken_link` | `test_verify_chain.py` |
| TC-17 | `test_tc17_unknown_format_version` | `test_verify_chain.py`, `test_verify_rows.py` |
| TC-18 | `test_tc18_empty_log_is_valid` | `test_verify_cli.py` |
| TC-19 | `test_tc19_execution_errors_exit_2[*]` | `test_verify_cli.py` |
| TC-20 | `test_tc20_deleting_the_last_entries_is_not_detected` | `test_verify_chain.py` |
| TC-24 | `test_tc24_first_and_last_entry_modified[*]`, `test_tc24_each_column_modified[*]`, `test_tc24_cases_cover_every_column` | `test_verify_chain.py` |
| TC-25 | `test_tc25_swap_delete_first_duplicate_last[*]` | `test_verify_chain.py` |
| TC-32 | `test_tc32_verify_100000_entries_in_constant_memory` | `test_verify_large.py` |
| TC-33 | `test_tc33_missing_protection_is_reported[*]` | `test_verify_protections.py` |
| s03 re-run | TC-08, TC-28, TC-30, TC-31 with `run_verify` | `test_append*.py` |

## Mutation checks planned (recorded in `progress.md`)

- ST1: check order swapped (hash before link): TC-14 and TC-16 fail. `seq` check removed: TC-15 fails. Batch fetch replaced by `fetchall`: TC-32 fails.
- ST2: `tgenabled` accepting `O`: the `O` case fails. Column privilege check removed: `GRANT UPDATE (status)` case fails. Function body check removed: empty-function case fails.
- ST3: anomaly mapped to exit 0: TC-13 fails. Generic `except` removed: the unexpected-error test fails (exit is not 2).
- ST4: `tamper` without the restore of `ENABLE ALWAYS`: every ST4 test fails on `PROTECTION_MISSING`, which proves the restore is needed and checked.

## Security review

Proposed: yes (Q-4). Why: the protection check is the trust boundary of D88, the command handles a connection string with a password, and an error in the exit codes lets a tampered log pass.

## Questions for Victor

- **Q-1 Where does `verify` get the connection?** Proposed: environment variable `TRACECHAIN_DSN` only, required; no `--dsn` option. Why: a command-line argument is readable by every user of the machine (`ps`), so a password would leak (rule 7); libpq's `service=` and `.pgpass` still work through the variable. Alternative: also accept `--dsn`, with a warning.
- **Q-2 Does `verify` refuse a session that can write?** Proposed: yes; a superuser, or a role with any privilege other than `SELECT` on the table, gets exit 2. Why: B7 says `verify` reads with the reader role; deny by default makes it explicit instead of silently accepting an administrator account. Alternative: accept any role that can read the table.
- **Q-3 How far does the protection check go?** Proposed: the three contract items done fully (trigger definition and mode `A`, privileges counted through memberships and column grants) plus three extensions: the trigger function (owner, body, security), row level security, and memberships of the three group roles. Everything else in the s03 list goes to `docs/deferred.md`. Why: each extension closes a way to change or hide rows while the contract items still pass; the rest is either already caught by the hash chain or never read (`FROM ONLY`). Alternative A: contract items only (the function replaced by an empty body then passes). Alternative B: the full s03 list (about twice the catalogue queries and tests).
- **Q-4 Security review:** yes (see above).

## Notes for s05 (no action in s04)

- `examples/tamper.py` can reuse the bypass-and-restore order of the `tamper` fixture; without the restore, `verify` reports `PROTECTION_MISSING` instead of pointing to the row.
- README: document `TRACECHAIN_DSN`, the output lines and the exit codes.

Known errors to apply (`.claude/ERRORS.md`): E01 (`rtk proxy` for any `git diff`, `cat` or `curl` output sent to a file or another tool); E02 (insertions in test files anchored on the first decorator or a blank line).
