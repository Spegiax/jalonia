# tracechain V1 - s03 Storage and append

Contract: `../contract-v1.md` (tracechain V1). This spec covers only the part listed below; the contract prevails.

## Goal

The append-only PostgreSQL table, its roles and triggers, and `journal.append` with its lock, so that concurrent writers produce one chain with no gap and no fork.

## Scope

### Included

Contract sections B5 (appending an entry) and B6 (storage), on top of s02.

### Excluded

`verify` (s04). Tests that need `verify` use a minimal chain check written for the test only, or are listed in s04.

## Expected behaviour

As in contract sections B5 and B6.

## Test cases

TC-07, TC-08, TC-09, TC-10, TC-11, TC-28, TC-29, TC-30, TC-31 (definitions in the contract). Where a test case says "`verify` returns 0", s03 checks the chain with the test helper; s04 runs the same scenarios again with `verify`.

## Done when

All the test cases above pass against a real PostgreSQL in CI; ruff and mypy strict report no error.

## Open questions

None.
