# tracechain V1 - s04 Verify - plan

Spec: `docs/specs/tracechain/s04-verify/spec.md`. Contract: `docs/specs/tracechain/contract-v1.md` (prevails), section B7.
Task start (UTC, D76): 2026-12-24T21:19:03Z.
Branch: `feature/tracechain-s04-verify`, from `develop`. PR to `develop`, no merge.

Status: approved by Victor on 2026-12-24 with the recommendations of Q-1 to Q-4: Q-1 recorded as D106, Q-2 as D107, Q-3 as D108 (item 7 included), Q-4 security review yes. Plan review: VALIDÉ AVEC RÉSERVES, reserves 1 to 12 taken into this version. Choices made by the orchestration: `review.md` in this folder (D95).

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
- One connection, one transaction: `REPEATABLE READ`, `READ ONLY`, `search_path = pg_catalog, pg_temp`, `lock_timeout` 10 s, `statement_timeout` 60 s (all by `SET TRANSACTION` and `SET LOCAL`, read back), `connect_timeout` 10 s, TCP keepalives (`keepalives=1`, `keepalives_idle=30`, `keepalives_interval=10`, `keepalives_count=3`) and `tcp_user_timeout` 60 s passed as connection parameters, which prevail over the same keys of the string (security review E).
- `LOCK TABLE tracechain.tracechain_entries IN ACCESS SHARE MODE` right after the settings, before any statement that takes the snapshot (security review C): the snapshot starts once the lock is granted, so a transaction holding a conflicting lock (`DROP TABLE`, most `ALTER TABLE` forms) has ended, and the table cannot be dropped or rewritten during the run. A missing table or schema at the lock, or a relation the lock refuses (`WrongObjectType`: a sequence, an index), is `PROTECTION_MISSING` for the table (exit 1); a view of the same name takes the lock and is reported by item 1 (`relkind v`). A role with no privilege on the table cannot take the lock: the lock is rolled back to a savepoint and the protection check still runs (a dropped group role stays a missing protection); the session role check then refuses that role, and the chain is never read without the lock.
- The chain read and the SQL queries on `pg_trigger`, `pg_proc`, `pg_class`, `pg_inherits`, `pg_auth_members` and `pg_rewrite` see the transaction snapshot: an append committed during the run is either fully seen or not at all. The privilege functions (`has_table_privilege`, `has_any_column_privilege`, `pg_has_role`) and `to_regprocedure` read the current catalogue, not the snapshot: a grant made during the run can be seen by them and not by the rest. Accepted and written here: the window is the duration of one run, and the next run sees the grant.
- Session role check after the protection check and before the chain read (Q-2; order changed during ST2, review.md R17): the session must not be a superuser and must have, on `tracechain.tracechain_entries`, `SELECT` and none of the seven other table privileges. Every role the session user is a member of (`pg_has_role(SESSION_USER, r, 'MEMBER')` over `pg_roles`, so with or without `INHERIT` or `SET`) must also not be a superuser and hold no privilege other than `SELECT` on the table, by the same privilege functions (security review D): a login member of `tracechain_reader` and of `tracechain_writer` `WITH INHERIT FALSE, SET TRUE` is refused. Otherwise exit 2, "the session role is not a read-only role"; the reason never names a role. So `verify` reads with the reader role, as B7 says, and a writer or administrator account is refused explicitly.

### Protection check (B7, D88, Q-3)

Run first, in a fixed order; the first missing protection is reported as `PROTECTION_MISSING` with what was expected and what was found, and the chain is not read. Every catalogue query is schema-qualified (`pg_catalog.`) and names the table by `tracechain.tracechain_entries`.

Contract items (always in scope):

1. The table exists as a permanent ordinary table, is not a partition (`relispartition`) and has no parent and no child table (`pg_inherits`, as step 4 of `schema_v1.sql`; security review A: a statement on a parent reaches the rows without the statement-level triggers of the table). Otherwise nothing else can be checked.
2. Each of the three triggers `tracechain_entries_no_update`, `_no_delete`, `_no_truncate` exists with exactly its definition: `tgtype` 18 (`BEFORE UPDATE FOR EACH STATEMENT`), 10 (`BEFORE DELETE`), 34 (`BEFORE TRUNCATE`); `tgattr` empty (an `UPDATE OF error_code` trigger does not fire on `SET status`); `tgqual` null (no `WHEN` clause); `NOT tgisinternal`; `tgfoid` = `'tracechain.tracechain_refuse_change()'::pg_catalog.regprocedure`; `tgenabled` = `A`. `D`, `O` and `R` are reported (`O` and `R` are skipped under `session_replication_role`, s03 note).
3. `tracechain_writer` has, among the eight table privileges (`SELECT`, `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `REFERENCES`, `TRIGGER`, `MAINTAIN`), exactly `INSERT` and `SELECT`; `tracechain_reader` exactly `SELECT`. The four privileges that exist on columns (`SELECT`, `INSERT`, `UPDATE`, `REFERENCES`) are checked with `has_any_column_privilege`, true for a table-level or a column-level grant (a `GRANT INSERT (seq) TO tracechain_reader` passes a table-level check); the four others with `has_table_privilege`. Both count privileges inherited through role membership (with `INHERIT`), predefined roles such as `pg_write_all_data`, and `PUBLIC`. `MAINTAIN` exists from PostgreSQL 17 and is checked only when `server_version_num` >= 170000 (on 16 it cannot be granted).
   Each role and the function are checked for existence first: a missing one is `PROTECTION_MISSING`, not an error of `has_table_privilege` or `::regprocedure` (exit 2). Right after the existence of the roles, none of the three may have `SUPERUSER`, `BYPASSRLS`, `LOGIN`, `CREATEROLE`, `CREATEDB` or `REPLICATION` (as step 1 of `schema_v1.sql`; security review B). Then the table (`relowner`) and the schema `tracechain` (`nspowner`) must be owned by `tracechain_owner`, as step 1 of `schema_v1.sql` (second security pass); the role found is never named, only "another role".

Extensions proposed in Q-3 (each closes a way around items 2 and 3, found in the s03 notes):

4. The trigger function `tracechain.tracechain_refuse_change()` is owned by `tracechain_owner`, is `plpgsql`, `SECURITY INVOKER`, has `search_path = pg_catalog, pg_temp`, and its body is the body of `schema_v1.sql` (a `CREATE OR REPLACE FUNCTION` with an empty body leaves the triggers present and enabled). The expected body is read from `schema_sql()` at run time, not copied, so the two cannot drift; an empty or missing extraction is an execution error (exit 2), and a test proves the extraction finds it.
5. Row level security is neither enabled nor forced on the table: a policy can hide rows from the reader, so `verify` would check a chain other than the stored one.
6. The three group roles are members of no role (`pg_auth_members`): a membership with `SET` but no `INHERIT` (for instance of a superuser role) is not visible to `has_table_privilege` and lets the writer become that role. `schema_v1.sql` already refuses this state. Then (security review B) `tracechain_owner` has no member (reported as a count, never by name: a login name can name a person), and no function or procedure of any schema other than `tracechain.tracechain_refuse_change()` is owned by `tracechain_owner` (a `SECURITY DEFINER` one runs with the rights of the owner).

Intermediate option of Q-3 (recommended, from the plan review):

7. No rule on the table (`pg_rewrite`) and no non-internal trigger other than the three. Why: a rule `ON INSERT DO INSTEAD INSERT INTO <other table>` still reports one row, so `Journal` reports success while every later entry goes elsewhere and `verify` returns 0; a `BEFORE INSERT FOR EACH ROW` trigger can rewrite `NEW`, hashes included, and forge later entries without breaking the chain. Both are administrator actions (class B9), but `schema_v1.sql` already has the two queries, so the cost is two queries and their tests.

Left out of s04, added to `docs/deferred.md`: structure of the table (columns, types, keys), privileges of roles other than the three, event triggers, the memberships of the login accounts. Why: a change of structure or type changes the values read and breaks the hash chain, which `verify` reports; the other points need a role other than the three, which the triggers still refuse (D102) unless items 2 or 7 fail. Parent and child tables (first left out on the wrong reason that `verify` reads `FROM ONLY`: a statement on a parent reaches the rows without the triggers of the table) and the owners of the schema and the table (an owner can disable the triggers) are checked since the security review (items 1 and 3).

### Chain check (B7)

- Reads `SELECT <14 columns> FROM ONLY tracechain.tracechain_entries ORDER BY seq` through a server-side (named) cursor, in batches of 1,000 rows. Only the previous `seq`, the previous `entry_hash` and the count are kept: memory does not grow with the log (TC-32).
- For each row, in this order: `format_version` = 1, else `UNKNOWN_FORMAT`; `seq` = previous + 1 (1 for the first), else `SEQ_GAP`; `prev_hash` = previous `entry_hash` (genesis value for the first), else `BROKEN_LINK`; `compute_entry_hash` over the 13 hashed fields = stored `entry_hash`, else `HASH_MISMATCH`. A row that cannot be hashed (for instance `attrs` holding a JSON list or a decimal, written by an administrator) is a `HASH_MISMATCH`, expected value `not computable (rule <rule>)`.
- The row check is a pure function over an iterator of rows (`check_rows`), so its order and its edge cases are tested without a database, on Linux and macOS.
- Expected and found values for each type: `UNKNOWN_FORMAT` 1 / found version; `SEQ_GAP` expected seq / found seq; `BROKEN_LINK` previous `entry_hash` / stored `prev_hash`; `HASH_MISMATCH` recomputed / stored `entry_hash`. Only integers and hashes are ever printed, never a field value of an entry (rule 2). `prev_hash` and `entry_hash` are free text in a tampered row: a found value is printed only if it matches `sha256:[0-9a-f]{64}`, otherwise as `not a hash (length <n>)`, so a name or a terminal escape sequence written by an administrator is never printed. A name read from the catalogue in a `PROTECTION_MISSING` message is escaped to printable ASCII.

### Output and exit codes

Changed on 2026-12-25 by Victor's decision (review.md V7; D109).

- One line per run, on one stream: one JSON object, then a newline. It is written by `json.dumps(obj, ensure_ascii=True, separators=(",", ":"), sort_keys=False)` with the keys in the fixed order below. Integers are JSON numbers, absent values `null`, everything else text.
- Valid: `{"result":"ok","entries":N,"last_seq":S,"last_entry_hash":"sha256:..."}` on stdout, exit 0; empty log: `{"result":"ok","entries":0,"last_seq":null,"last_entry_hash":null}`, exit 0.
- Anomaly: `{"result":"anomaly","type":"...","seq":S or null,"expected":"...","found":"..."}` on stdout, exit 1.
- Execution error (missing variable, connection, privileges, role check, timeout, unexpected driver error): `{"result":"error","step":"...","reason":"..."}` on stderr, exit 2. Like `JournalError`, the reason names the exception type or a fixed text, never the connection string or the driver text, and is printed after the `except` block. A usage error is the same object with step `arguments` and the fixed reason `usage: tracechain verify`, never the arguments, exit 2.
- Any exception not foreseen exits 2, never 0 (rule 3): `main` catches `Exception` last and maps it to 2 with its type only (step `unexpected`). A result whose fields do not have the types above (a `Valid` not self-consistent, an `Anomaly` whose `seq` is a boolean or text, an error whose reason is not text) is never printed: exit 2, step `result`.
- Escaping: `ensure_ascii=True` writes every character outside printable ASCII (control characters, DEL, non-ASCII) as a `\uXXXX` or `\n` style escape, and escapes `"` and `\`. It replaces the reduction to printable ASCII of the line (R23) and is stronger: the bytes written are printable ASCII as before, and an escape can no longer be confused with text that looks like one, nor a value with another key. The filtering of `_verify.py` is kept (found hashes only in the hash form, catalogue names escaped, R12).
- A failed write or flush, or a closed or missing stream, exits 2 (R23, R30), unchanged.

## Subtasks

Level critique: the CLAUDE.md table puts the command wrapper at Standard. Here the wrapper decides the exit code, and a bug in it (an anomaly mapped to 0, an exception swallowed) lets a broken log pass as valid: by the rule "a bug that could let a check pass silently is Critical", ST3 is Critical. The test-only subtasks are Critical for the same reason: a tampering test that tampers nothing, or a memory test that cannot fail, passes silently. No subtask is Standard or Simple except the `pyproject.toml` line, kept inside ST3 because it is one line and is proved by ST3's subprocess tests.

| ST | What | Level | How a bug would show |
| --- | --- | --- | --- |
| ST1 | `_verify.py`: session setup, role check, streamed chain check, `check_rows`, result types | Critical | `test_verify_rows.py` cases on check order fail; in-process `verify()` results for TC-12, TC-17, TC-18 fail; mutation checks below |
| ST2 | `_verify.py`: protection check, items 1 to 3 and those of Q-3 | Critical | One TC-33 case per protection, each removed alone on an intact chain (checked by `check_chain`), must give an in-process `PROTECTION_MISSING` naming it; intact schema must give `Valid` |
| ST3 | `_cli.py`, `[project.scripts]`, output, exit codes; fixtures `run_verify` and `tamper` | Critical (raised from Standard, see above) | Exit-code table tested through the installed `tracechain` command in a subprocess, TC-33 included; secret canary never in stdout or stderr |
| ST4 | Tampering tests TC-13 to TC-16, TC-20, TC-24, TC-25 | Critical | Each test also asserts that the tamper changed the stored row (before/after read as superuser), so a no-op tamper fails; mutation checks below |
| ST5 | `verify` added to TC-08, TC-28, TC-30, TC-31; TC-32 over 100,000 entries with duration in the report | Critical | TC-32 compares peaks at 10,000 and 100,000 entries; a mutation that loads all rows must make it fail |

Order: ST1, ST2, ST3, then ST4 and ST5 (both need `run_verify`). After each subtask: lint, format check, type check, fast tests, commit (one Conventional Commit line, no co-author). Slow tests before the ST5 commit.

### ST1 details

- `verify(conninfo: str) -> VerifyResult` (private) where `VerifyResult` is `Valid(count, last_seq, last_hash)` or `Anomaly(type, seq, expected, found)`; execution errors raise `VerifyError(step, detail)`, built like `JournalError` (no conninfo, no driver text, `__cause__` and `__context__` `None`).
- Isolation and read-only set with `SET TRANSACTION` first, then the settings with `SET LOCAL` (fixed literals) and the lock, none of which takes the snapshot; all read back, with `server_version_num`, in the first query after the lock. `server_version_num` is read once and passed to the protection check and the session role check.
- Tests without database: empty iterator; first row with `seq` 2; `seq` 1 with a wrong `prev_hash`; a row breaking two rules reports the first in the B7 order (four pairs); unhashable `attrs`; booleans where integers are expected (`True` is an `int`: `seq=True` must be `SEQ_GAP` and `format_version=True` must be `UNKNOWN_FORMAT`, not accepted as 1); a found `prev_hash` holding a fictional name and `\x1b[2J` is printed as `not a hash`.
- ST1 tests with a database assert the in-process result of `verify()` (run with the reader login, Q-2); exit codes are tested in ST3.

### ST2 details

- Each protection is one query returning what was found; the Python side compares with what is expected and builds the message. No `DO` block, no function created in the database (read-only session).
- Tests (in-process `verify()`, reader login): intact schema gives `Valid`; one case per protection, each on an intact chain of 10 entries, the chain proved intact by `check_chain` in the same test: `DISABLE TRIGGER`, `ENABLE TRIGGER` (`O`), `ENABLE REPLICA TRIGGER` (`R`), `DROP TRIGGER` (each of the three), trigger re-created `AFTER`, `FOR EACH ROW`, `UPDATE OF error_code` or with `WHEN (false)`, trigger calling another function, `GRANT UPDATE` / `DELETE` / `TRUNCATE` / `TRIGGER` / `MAINTAIN` / `REFERENCES` to the writer, `GRANT UPDATE (status)` and `GRANT REFERENCES (seq)` to the writer, `GRANT INSERT` and `GRANT INSERT (seq)` to the reader, `GRANT UPDATE` and `GRANT INSERT (seq)` to `PUBLIC`, writer made member of `pg_write_all_data`, a group role dropped, the function dropped; and for Q-3: function replaced by an empty body, function owner changed, `SECURITY DEFINER`, RLS enabled, RLS forced, writer member of a superuser role with `INHERIT FALSE`, a rule `ON INSERT DO INSTEAD`, a `BEFORE INSERT FOR EACH ROW` trigger. Each asserts `PROTECTION_MISSING` and the name of the protection in the message. Roles created by the tests carry the `tracechain_` prefix, so the cleanup of `conftest.py` drops them.

### ST3 details

- `tracechain verify` takes no option in V1. `run_verify(dsn) -> CompletedProcess` runs the installed `tracechain` command (found next to `sys.executable`, refused if missing) with only `TRACECHAIN_DSN`, `PATH` and `HOME` in its environment, a timeout of 120 s, and returns code, stdout and stderr.
- `tamper(sql, params)` runs, as superuser, in one transaction: `DISABLE TRIGGER` on the three triggers, the statement, `ENABLE ALWAYS TRIGGER` on the three; then asserts the three are `A` again. Without the restore, `verify` would stop at `PROTECTION_MISSING` and never reach the chain.
- Tests: TC-12 (output line), TC-17 and TC-18 through the command, TC-19 (unreachable host on a closed local port; a login role member of no role; missing `TRACECHAIN_DSN`; empty value); superuser session and writer session refused with 2 (Q-2); one TC-33 case (`DISABLE TRIGGER`) exits 1; a canary password in the DSN never appears in stdout or stderr in any of these cases, nor with a malformed string (`password=<canary> no_equal_sign`) or an unknown option, where libpq copies a fragment of the string into its message; unknown subcommand exits 2.

### ST4 details

Each test builds 100 entries with `Journal` as the writer, tampers with `tamper`, runs `verify` as the reader, and asserts code 1, type and `seq`.

- TC-13: `status` of `seq` 50 changed: 50, `HASH_MISMATCH`.
- TC-14: same, with its `entry_hash` recomputed by `compute_entry_hash`: 51, `BROKEN_LINK`.
- TC-15: `seq` 50 deleted: 51, `SEQ_GAP` (expected 50).
- TC-16: `seq` 50 to 100 shifted by one (in one statement, `seq = seq + 1` in decreasing order is not possible in SQL, so through a negative intermediate value: `seq = -seq` then `seq = -seq + 1`, both inside `tamper`, which keeps the primary key satisfied at each statement), then a new entry inserted at 50 with `prev_hash` = hash of 49 and its own hash recomputed: 51, `BROKEN_LINK`.
- TC-20: last 10 deleted: code 0, `entries=90 last_seq=90`. Documents the B9 limit; stays green.
- TC-24: entry 1 and entry 100 modified (`status`); then one case per column of the 14, on entry 50, with the expected `(seq, type)` of each written in the test (for instance `seq` set to 1000: 51 `SEQ_GAP`; `prev_hash`: 50 `BROKEN_LINK`; `entry_hash`: 50 `HASH_MISMATCH`; `format_version` 2: 50 `UNKNOWN_FORMAT`; `parent_span_id` and `error_code` from null to a value and the reverse). The parameter list is checked against the table's columns read from the catalogue, so a column added later fails the test until covered.
- TC-25: contents of 40 and 60 swapped keeping their `seq` (through a negative intermediate `seq`, as TC-16, because `entry_hash` is unique): 40, `BROKEN_LINK`; first entry deleted: 2, `SEQ_GAP`; last entry duplicated at the end (new `seq` n + 1, other fields copied, `entry_hash` recomputed for the new `seq`, so the unique constraint holds): n + 1, `BROKEN_LINK`; and an exact copy of the last entry with the primary key and the unique constraint dropped (same `seq` twice): n, `SEQ_GAP`. Each test that cannot apply its tamper fails loudly, never skips.

### ST5 details

- TC-08, TC-28, TC-30, TC-31: after the existing `chain_check`, also `run_verify` as the reader, code 0 and `entries=` equal to the expected count. `check_chain` stays as an independent oracle (rule 4: the test does not trust `verify` alone).
- TC-32: 100,000 valid entries written by a test helper with `COPY` as superuser (hashes computed with `compute_entry_hash`; `Journal` would take minutes). Memory, two measures at 10,000 and at 100,000 entries: (a) `verify()` in-process with the reader login under `tracemalloc`, peak at 100,000 below 1.5 times the peak at 10,000 and below 32 MiB; (b) the `tracechain verify` command in a subprocess, its peak RSS read with `os.wait4` (`ru_maxrss`, Linux, where `db` tests run, D92), peak at 100,000 below 1.5 times the peak at 10,000. (b) catches a client-side cursor, whose whole result libpq holds in C memory that `tracemalloc` does not see. Duration measured on the command run at 100,000 (not under `tracemalloc`, which slows it down), written to the test report with `record_property` and a line of the pytest terminal summary (hook in `conftest.py`).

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

- ST1: check order swapped (hash before link): TC-14 and TC-16 fail. `seq` check removed: TC-15 fails. Batch fetch replaced by `fetchall`: TC-32 fails. Named cursor replaced by a client-side cursor iterated row by row: TC-32 (b) fails. Hash format filter removed: the escape-sequence test fails.
- ST2: `tgenabled` accepting `O`: the `O` case fails. `tgattr` check removed: `UPDATE OF error_code` case fails. `tgqual` check removed: `WHEN (false)` case fails. Column privilege check removed: `GRANT UPDATE (status)` and `GRANT INSERT (seq)` cases fail. Function body check removed: empty-function case fails.
- ST3: anomaly mapped to exit 0: TC-13 fails. Generic `except` removed: the unexpected-error test fails (exit is not 2).
- ST4: `tamper` without the restore of `ENABLE ALWAYS`: every ST4 test fails on `PROTECTION_MISSING`, which proves the restore is needed and checked.

## Security review

Proposed: yes (Q-4). Why: the protection check is the trust boundary of D88, the command handles a connection string with a password, and an error in the exit codes lets a tampered log pass.

## Questions for Victor

- **Q-1 Where does `verify` get the connection?** Proposed: environment variable `TRACECHAIN_DSN` only, required; no `--dsn` option. Why: a command-line argument is readable by every user of the machine (`ps`), so a password would leak (rule 7); libpq's `service=` and `.pgpass` still work through the variable. Alternative: also accept `--dsn`, with a warning.
- **Q-2 Does `verify` refuse a session that can write?** Proposed: yes; a superuser, or a role with any privilege other than `SELECT` on the table, gets exit 2. Why: B7 says `verify` reads with the reader role; deny by default makes it explicit instead of silently accepting an administrator account. Alternative: accept any role that can read the table.
- **Q-3 How far does the protection check go?** Proposed: the three contract items done fully (exact trigger definition and mode `A`, privileges counted through memberships and column grants) plus four extensions: the trigger function (owner, body, security), row level security, memberships of the three group roles, and rules and other non-internal triggers (item 7). The rest of the s03 list goes to `docs/deferred.md`. Why: each extension closes a way to change, hide or divert entries while the contract items still pass; the rest breaks the hash chain or is never read (`FROM ONLY`). Alternative A: contract items only (an empty trigger function then passes). Alternative B: without item 7 (a diverting rule then passes, as an administrator action of class B9). Alternative C: the full s03 list, structure and ownership included (about twice the queries and tests).
- **Q-4 Security review:** yes (see above).

## Notes for s05 (no action in s04)

- Threat model (TC-23), from the s04 security review: the protection check holds at the time it runs ("disable, tamper, re-enable" leaves no trace); `ALTER TABLE ... ALTER COLUMN TYPE ... USING` rewrites rows without firing the UPDATE trigger (D102 wording); a privilege given to `PUBLIC` that adds nothing to the writer or the reader (`GRANT SELECT TO PUBLIC`) is not reported (confidentiality); a superuser can rename the schema after the snapshot and present another table (class B9); `verify` does not check the B1, B3, B4 rules (review.md V6).
- README: recommend `sslmode=verify-full` and `channel_binding=require` for `verify` (review.md V5).

- `examples/tamper.py` can reuse the bypass-and-restore order of the `tamper` fixture; without the restore, `verify` reports `PROTECTION_MISSING` instead of pointing to the row.
- README: document `TRACECHAIN_DSN`, the JSON output (one object per line, keys in a fixed order, stdout for `ok` and `anomaly`, stderr for `error`; review.md R5, V7, D109) and the exit codes.

## Plan review

plan-reviewer verdict: VALIDÉ AVEC RÉSERVES. All twelve reserves taken into this version: exact trigger definition (`tgtype`, `tgattr`, `tgqual`, `tgfoid`); column privileges for the four column-level privileges; TC-32 also measures the RSS of the command (a client-side cursor passes `tracemalloc`); found values filtered to the hash format; TC-16 and TC-25 tampers that the unique keys allow; ST1 and ST2 tests on the in-process result, exit codes in ST3; snapshot statement corrected; Q-3 justification corrected and item 7 added as the recommended option; existence checked before privileges; more canary cases; `check_chain` in each TC-33 case; `format_version=True`; `MAINTAIN` on PostgreSQL 16 and no `__main__.py` (review.md R10, R11).

Known errors to apply (`.claude/ERRORS.md`): E01 (`rtk proxy` for any `git diff`, `cat` or `curl` output sent to a file or another tool); E02 (insertions in test files anchored on the first decorator or a blank line).
