# tracechain V1 - s02 Format and hash

Contract: `../contract-v1.md` (tracechain V1). This spec covers only the part listed below; the contract prevails.

## Goal

The entry model of format 1, its validation and its canonical hash, as pure Python with no database.

## Scope

### Included

Contract sections B1 (entry format), B2 (canonical form and hash), B3 (allowed actions), B4 (`attrs`).

### Excluded

Anything that needs PostgreSQL: `seq` assignment, `prev_hash` lookup, storage (s03); `verify` (s04).

## Expected behaviour

As in contract sections B1 to B4. The validation and hashing functions take all fields as input (including `seq` and `prev_hash`) so they can be tested without a database.

## Test cases

TC-01, TC-02, TC-03, TC-04, TC-05, TC-06, TC-26, TC-27 (definitions in the contract).

## Done when

All the test cases above pass on Linux and macOS in CI; ruff and mypy strict report no error.

## Open questions

None.
