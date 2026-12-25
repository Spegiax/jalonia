# tracechain V1 - s06 No content in the trace

Contract: `../contract-v1.md` (tracechain V1). This spec covers only the part listed below; the contract prevails.

Origin: test case approved by Victor on 2026-12-25 (D111), to prove D04 (record actions, never content) and D73 (no personal data, not even as a hash) end to end.

## Goal

Prove, by a test against the real PostgreSQL, that an agent holding a prompt with personal data leaves no trace of that prompt in the log, nor in the output of `tracechain verify`.

## Scope

### Included

- TC-34 (definition in the contract), automated, `db` marker, in the fast tests.
- Negative controls that prove the search itself finds a leak (a test that cannot fail proves nothing).
- One line in the tracechain sections of `docs/threat-model.md` and `docs/compliance.md` citing TC-34, and the same in `docs/fr/`.

### Excluded

- Any change to `jalonia.tracechain` (code, SQL script, entry model). If TC-34 fails on the current code, the failure is reported to Victor as a blocker, never worked around.
- Any change to `examples/` (s05).
- PostgreSQL server logs, WAL, backups: not part of the contract wording ("stored columns and verify output").
- Detection of personal data in identifiers by the library (B4: the library cannot tell; limit already in the threat model).

## Expected behaviour

As in TC-34. The fictional prompt holds a name, an email, an IBAN and a free sentence, all fictional (rule 1). The search covers every column of every row of every table of the `tracechain` schema, read from the catalogue (a column added later is searched without changing the test), and the stdout and stderr of `tracechain verify`.

## Test cases

TC-34 (definition in the contract).

## Done when

- TC-34 and its negative controls pass in CI on PostgreSQL 16, 17 and 18.
- Each negative control fails when its leak is not detected (shown by the test itself, see the plan).
- `docs/specs/README.md` and the TC table of the contract list TC-34.

## Open questions

See the plan, "Questions for Victor".
