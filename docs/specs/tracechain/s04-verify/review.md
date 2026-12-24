# tracechain V1 - s04 Verify - choices made by the orchestration (D95)

One line per point: what was chosen, why, how to undo.

| # | Chosen | Why | How to undo |
| --- | --- | --- | --- |
| R1 | The first commit of the branch marks s03 as Done (#7) in `docs/specs/README.md` | PR #7 is merged into `develop`; the status was stale | Revert the line in that commit |
| R2 | The core of `verify` stays private (`_verify.py`), not re-exported | The contract excludes a verification API (D35); the command is the only public interface | Re-export `verify` from `jalonia.tracechain` |
| R3 | One `REPEATABLE READ READ ONLY` transaction for the protection check and the chain read; `lock_timeout` and `connect_timeout` 10 s | Same snapshot for the chain and the SQL catalogue queries, no write possible, bounded waits (as s03 R5); the privilege functions read the current catalogue, accepted (plan, Connection and session) | Separate transactions, other timeouts |
| R4 | The first missing protection only is reported, in a fixed order | B7: "stops at the first anomaly" | Report every missing protection |
| R5 | Output lines `OK entries=...`, `ANOMALY type=... seq=... expected=... found=...` on stdout, `ERROR <step>: <reason>` on stderr | One line, easy to read by a person and by a script; only integers and hashes printed (rule 2) | Change the format in `_cli.py` and its tests |
| R6 | A row that cannot be hashed is `HASH_MISMATCH` with expected `not computable (rule <rule>)` | B7 has five anomaly types; the stored hash cannot match a value that cannot be hashed | Add a sixth type (contract change, Victor) |
| R7 | `check_chain` of s03 kept next to `verify` in TC-08, TC-28, TC-30, TC-31 | Independent oracle: a test does not trust `verify` alone (rule 4) | Remove the `chain_check` calls |
| R8 | TC-32 fills 100,000 entries with `COPY` as superuser, hashes computed in Python | `Journal` opens one connection per append (D101): minutes for 100,000 | Fill with `Journal` |
| R9 | TC-32 measures memory with `tracemalloc` in-process (peak at 100,000 below 1.5 times the peak at 10,000 and below 32 MiB) | Measures Python allocations precisely; process RSS is noisy | Measure `ru_maxrss` of a subprocess |
| R10 | `MAINTAIN` checked only when `server_version_num` >= 170000 | The privilege exists from PostgreSQL 17; D80 allows 16, where `has_table_privilege(..., 'MAINTAIN')` raises and `verify` would always exit 2 | Require PostgreSQL 17 (change of D80, Victor) |
| R11 | No `python -m jalonia.tracechain` entry point; the installed `tracechain` command only | Not asked by B7; one entry point less to test | Add `__main__.py` |
| R12 | A found `prev_hash` or `entry_hash` is printed only if it matches `sha256:[0-9a-f]{64}`, else `not a hash (length <n>)`; catalogue names escaped to printable ASCII | A tampered row can hold a name or a terminal escape sequence (rule 2, plan review reserve 4) | Print the raw value |
| R13 | When the table is missing, the role check skips the privilege part (the superuser check stays); the protection check reports the missing table | No privilege can exist on a missing table; one place reports it | Raise a `VerifyError` in the role check |
| R14 | Superuser checked on `SESSION_USER`, `CURRENT_USER` and `is_superuser` | A login role that can `SET ROLE` to a superuser, or the reverse, is refused either way | Check `is_superuser` only |
| R15 | `SELECT` required at table level; a `SELECT` granted on some columns only is refused | `verify` reads every column | Accept column-level `SELECT` on the 14 columns |
| R16 | A found value of the wrong type is printed `not a hash (type <type>)` or `not an integer (type <type>)`; a row without 14 columns raises `VerifyError` at step `read_chain` | Never print a raw value; a wrong column count is a structure the read cannot trust | Print the value, or report an anomaly |
| R17 | Protection check before the session role check (B7: "first checks the protections"); role check still before the chain read | A privilege given to `tracechain_reader` or `PUBLIC`, or a dropped group role, is a missing protection (exit 1), not an execution error | Role check first (those states then exit 2) |
| R18 | Triggers also required to have no argument (`tgnargs` = 0); required privileges required at table level; `proconfig` never printed, only `config other (n settings)` | Exact definition; nothing printed from the catalogue beyond names | Drop the `tgnargs` condition; print `proconfig` |
| R19 | A login member of no role fails at step `protections` (`InsufficientPrivilege` on the schema), exit 2 | Without `USAGE` on the schema the catalogue lookup of the function is refused; exit 2 is what TC-19 expects | Look the function up in `pg_proc` to fail at `role_check` instead |
| R20 | A function body that differs only by line endings (script installed with CRLF) is reported `PROTECTION_MISSING` | Deny by default: a false positive is a refusal, never a silent pass | Normalise line endings before comparing |
| R21 | No `-h`/`--help` (`add_help=False`), `allow_abbrev=False`; a usage error prints the fixed line `ERROR arguments: usage: tracechain verify`, never the arguments | `--help` would exit 0 without verifying; arguments may hold a password | `add_help=True`, argparse default messages |
| R22 | `TRACECHAIN_DSN` made only of spaces is treated as empty (exit 2) | Deny by default | Accept it and let libpq refuse |
| R23 | The command reduces every printed line to printable ASCII, in addition to `_verify.py`; an inconsistent `Valid` exits 2 (`ERROR result`); unforeseen errors use step `unexpected`, and exit 2 even if writing the error fails | Defence in depth on the exit code and the terminal | Remove the second escaping and the consistency check |
| R24 | `tamper` returns the row count and fails the test when it is 0, the transaction rolled back and the triggers left at `A` | A tamper that changes nothing must never let a test pass | Return without checking |
| R25 | TC-24 also covers `duration_ms` in both directions (null to value and the reverse); the per-column cases check the line prefix and its uniqueness, the other tampering tests the full line | `duration_ms` is the third nullable column; the expected values of the column cases are not all simple to compute | Remove the cases; compute every full line |
| R26 | The "no field value in stdout" check covers text fields and `attrs`, not integers | `seq` is printed by design and a short digit run can occur inside a printed hash | Check integers too, with a hash-aware match |
| R27 | TC-32 extends the 10,000-entry chain to 100,000 by `COPY` instead of resetting the table; `chain_check` used as oracle at both sizes; a warm-up call of `verify()` before the 10,000 measure | No trigger bypass needed; the warm-up keeps one-time imports out of the first peak | Reset the table between sizes |

## To review with Victor

Points decided by the orchestration while Victor was away (2026-12-24, from 23:27 Paris time), to be reviewed together.

| # | Point | What was done | What to decide |
| --- | --- | --- | --- |
| V1 | The two TC-32 mutation checks of the plan (rows read by `fetchall`; client-side cursor) were not run: the permission mode of the session refused to run a test against a deliberately broken `_verify.py` | TC-32 is written and green (peaks: tracemalloc 1.92 MB at 10,000 and 1.93 MB at 100,000; RSS 41.8 MB and 43.0 MB). That TC-32 fails on a non-streamed read is not proved by a run | Run the two mutations by hand (steps in `progress.md`), or allow that action |
| V2 | Order of the checks: protections before the session role check (R17), so a privilege given to `tracechain_reader` or `PUBLIC` is exit 1, not 2 | Applied, tests updated | Confirm, or go back to the role check first |
