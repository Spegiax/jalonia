# tracechain V1 - s04 Verify - choices made by the orchestration (D95)

One line per point: what was chosen, why, how to undo.

| # | Chosen | Why | How to undo |
| --- | --- | --- | --- |
| R1 | The first commit of the branch marks s03 as Done (#7) in `docs/specs/README.md` | PR #7 is merged into `develop`; the status was stale | Revert the line in that commit |
| R2 | The core of `verify` stays private (`_verify.py`), not re-exported | The contract excludes a verification API (D35); the command is the only public interface | Re-export `verify` from `jalonia.tracechain` |
| R3 | One `REPEATABLE READ READ ONLY` transaction for the protection check and the chain read; `lock_timeout` and `connect_timeout` 10 s | Same snapshot for both checks, no write possible, bounded waits (as s03 R5) | Separate transactions, other timeouts |
| R4 | The first missing protection only is reported, in a fixed order | B7: "stops at the first anomaly" | Report every missing protection |
| R5 | Output lines `OK entries=...`, `ANOMALY type=... seq=... expected=... found=...` on stdout, `ERROR <step>: <reason>` on stderr | One line, easy to read by a person and by a script; only integers and hashes printed (rule 2) | Change the format in `_cli.py` and its tests |
| R6 | A row that cannot be hashed is `HASH_MISMATCH` with expected `not computable (rule <rule>)` | B7 has five anomaly types; the stored hash cannot match a value that cannot be hashed | Add a sixth type (contract change, Victor) |
| R7 | `check_chain` of s03 kept next to `verify` in TC-08, TC-28, TC-30, TC-31 | Independent oracle: a test does not trust `verify` alone (rule 4) | Remove the `chain_check` calls |
| R8 | TC-32 fills 100,000 entries with `COPY` as superuser, hashes computed in Python | `Journal` opens one connection per append (D101): minutes for 100,000 | Fill with `Journal` |
| R9 | TC-32 measures memory with `tracemalloc` in-process (peak at 100,000 below 1.5 times the peak at 10,000 and below 32 MiB) | Measures Python allocations precisely; process RSS is noisy | Measure `ru_maxrss` of a subprocess |
