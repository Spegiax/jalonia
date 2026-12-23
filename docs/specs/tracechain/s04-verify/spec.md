# tracechain V1 - s04 verify

Contract: `../contract-v1.md` (tracechain V1). This spec covers only the part listed below; the contract prevails.

## Goal

The `tracechain verify` command: protection check, streamed chain check, first anomaly reported, exit codes. This spec carries the V1 end criterion (D58).

## Scope

### Included

Contract section B7, on top of s02 and s03. The scenarios of s03 that say "`verify` returns 0" are run again with `verify`.

### Excluded

`replay`, external anchoring, signatures (contract, Excluded).

## Expected behaviour

As in contract section B7.

## Test cases

TC-12, TC-13, TC-14, TC-15, TC-16, TC-17, TC-18, TC-19, TC-20, TC-24, TC-25, TC-32, TC-33 (definitions in the contract).

## Done when

All the test cases above pass against a real PostgreSQL in CI; TC-13 to TC-16 prove the D58 criterion; ruff and mypy strict report no error.

## Open questions

None.
