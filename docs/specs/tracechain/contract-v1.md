# tracechain V1 - spec

References: D58 (V1 contract), D61 (this spec prevails over the long-term design of tracechain), D70 (meaning of V2), D72 (reduced foundations), D73 (no personal data), D76 (time per PR), D77 (documented limit). Decision IDs refer to `docs/technical-decisions.md`.

This file is the V1 contract: goal, scope, entry format and the full list of test cases. Work is split into six specs, each in its own folder with its spec, plan and progress file. Each spec refers to this contract and does not copy it.

| Spec | Contract sections | Test cases |
| --- | --- | --- |
| `s01-foundations` | Reduced foundations | TC-22 |
| `s02-format-and-hash` | B1, B2, B3, B4 | TC-01 to TC-06, TC-26, TC-27 |
| `s03-storage-and-append` | B5, B6 | TC-07 to TC-11, TC-28 to TC-31 |
| `s04-verify` | B7 | TC-12 to TC-20, TC-24, TC-25, TC-32, TC-33 |
| `s05-example-and-docs` | B8, B9 | TC-21, TC-23 |
| `s06-no-content` | B4 (proof) | TC-34 |

## Goal

A Python library that records an agent's actions in an append-only, hash-chained PostgreSQL log, and a command that verifies the integrity of that log. V1 must prove one thing: **a row altered in the database is detected by the verification command.**

## Scope

### Included

1. Python library `jalonia-tracechain`, in `packages/tracechain/src/jalonia/tracechain/`, imported as `from jalonia import tracechain` (D90), with a function that appends an entry.
2. Versioned entry format (format 1), SHA-256 hash over canonical JSON.
3. Append-only PostgreSQL storage: separate roles, UPDATE, DELETE and TRUNCATE refused.
4. `tracechain verify` command.
5. Example: a fake agent in 5 steps, one of which fails.
6. Edge-case tests: entry modified, deleted, inserted.
7. Documentation: README (with the D77 limit), tracechain section of the threat model, tracechain section of the compliance document.
8. Reduced foundations (D72): repository, uv workspace, ruff, mypy, pytest, GitHub Actions CI, PostgreSQL through docker compose, `.env.example`.

### Excluded (tracechain V2 or later)

| Excluded | Why |
| --- | --- |
| Per-brick signatures (`signer`, `kid`, `sig`), "who writes what" check | D58, D63 |
| RFC 3161 timestamping, external anchoring | D58, D36 |
| Synchronous verification, verification API, reconciliation | D58, D35 |
| Failure mode (stop or local queueing) | D35 |
| Integration with the other bricks | D58 |
| OpenTelemetry and Jaeger integration | D12 stays active but is not in the D58 contract |
| `tracechain replay` | Not in the D58 contract |
| `content_hash` | D73 |
| `policy_version` | Used by tool-guard; comes with a format 2 |
| Retention and purge | V2 (D89) |
| Writer as a service, queue | V1 is a library (D85) |

## Expected behaviour

### B1. Entry format (format 1)

| Field | Type | Rule |
| --- | --- | --- |
| `format_version` | integer | Always `1` in V1. Lets V2 add fields without breaking verification of the history |
| `seq` | integer | Assigned by the library, starts at 1, no gap, unique |
| `ts` | text | UTC, ISO 8601 to the millisecond, `Z` suffix. Informative: never used for ordering |
| `trace_id` | text | 32 lowercase hexadecimal characters (W3C Trace Context format, OpenTelemetry-compatible for later) |
| `span_id` | text | 16 lowercase hexadecimal characters |
| `parent_span_id` | text or null | 16 hexadecimal characters, or null for the first step of a trace |
| `actor` | text | `type:identifier` form (e.g. `agent:support`, `user:U-0042`). A pseudonym, never a name |
| `action` | text | Closed list (B3) |
| `status` | text | `ok`, `error` or `denied` |
| `error_code` | text or null | Uppercase letters, digits and `_`, at most 64 characters. Required if `status` is `error` or `denied`, null otherwise |
| `duration_ms` | integer or null | Zero or positive |
| `attrs` | object | Allow-listed keys (B4) |
| `prev_hash` | text | `entry_hash` of the previous entry; for `seq` = 1, `sha256:` followed by 64 zeros |
| `entry_hash` | text | `sha256:` + hexadecimal SHA-256 of the canonical form of all other fields |

### B2. Canonical form and hash

- The canonical form is RFC 8785 JSON (JCS). To get it without a dependency, values are limited to: text, integer between -(2^53 - 1) and 2^53 - 1, boolean, null, object. No decimal number, no list.
- Within these limits, `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` encoded as UTF-8 yields the JCS form, provided all keys are ASCII. This is checked by tests against RFC 8785 examples.
- `entry_hash` is computed over all fields except `entry_hash` itself, `prev_hash` included.
- A value outside these types is refused on append, with an explicit error.

### B3. Allowed actions

The closed list of the long-term design, taken as is so the format does not have to change later (D81): `request.received`, `pii.masked`, `pii.unmasked`, `egress.allowed`, `egress.blocked`, `llm.call`, `tool.requested`, `tool.allowed`, `tool.denied`, `injection.suspected`, `session.tainted`, `approval.requested`, `approval.granted`, `approval.denied`, `approval.expired`, `action.deferred`, `action.cancelled`, `token.issued`, `tool.executed`, `reconciliation.alert`, `response.sent`. An action outside the list is refused.

### B4. `attrs`: no personal data (D73)

- V1 key allow-list: `tool`, `step`, `count`, `reason_code`. Any other key is refused on append. Nothing is filtered silently.
- Values: integer, boolean, or text limited to an identifier: characters `a-z`, `0-9`, `.`, `_`, `-`, 1 to 64 characters, no space, no uppercase (D87). Free text therefore cannot carry a name or a sentence.
- The library cannot tell that a text contains personal data. Protection relies on the allow-list, the imposed `actor` form and the documentation. This limit is written in the threat model.

### B5. Appending an entry

- API: `journal.append(trace_id, span_id, parent_span_id, actor, action, status, error_code=None, duration_ms=None, attrs=None)`. Returns the written entry. The library computes `format_version`, `seq`, `ts`, `prev_hash` and `entry_hash`.
- An append runs in one transaction that takes an exclusive PostgreSQL lock (`pg_advisory_xact_lock`), reads the last entry, computes and inserts. Several processes can therefore write at the same time without creating a gap or a fork.
- A failed append (validation, database unavailable) raises an exception and writes nothing. Never a partial write, never a silent failure.

### B6. Storage

- One table `tracechain_entries`: one column per field, `seq` as primary key, unique constraint on `entry_hash`.
- Three roles:
  - `tracechain_owner` owns the schema; the script is run by a superuser and creates the three roles without login (D103);
  - `tracechain_writer` has INSERT and SELECT only;
  - `tracechain_reader` has SELECT only and is used by `verify`.
- Triggers refuse UPDATE, DELETE and TRUNCATE for every role, superuser included; a superuser can only bypass them by disabling or dropping them (D102).
- The schema is created by a versioned SQL script that can be replayed without error.

### B7. `tracechain verify`

- First checks the protections (D88), through the PostgreSQL catalogue: the UPDATE, DELETE and TRUNCATE triggers exist and are enabled; the writer role has no UPDATE, DELETE or TRUNCATE privilege; the reader role has SELECT only. A missing protection is a `PROTECTION_MISSING` anomaly, stating what is missing.
- Then reads all entries in `seq` order, with the reader role, as a stream.
- For each entry, checks in this order:
  1. `format_version` is known;
  2. `seq` = previous `seq` + 1, and 1 for the first;
  3. `prev_hash` = `entry_hash` of the previous entry;
  4. recomputed `entry_hash` = stored `entry_hash`.
- Stops at the first anomaly and prints it: `seq`, anomaly type (`PROTECTION_MISSING`, `UNKNOWN_FORMAT`, `SEQ_GAP`, `BROKEN_LINK`, `HASH_MISMATCH`), expected value, found value.
- If everything is valid, prints the number of entries and the `seq` and `entry_hash` of the last one.
- Exit codes: 0 valid, 1 anomaly, 2 execution error (connection, privileges).
- An empty log is valid (0 entries).

### B8. Fake agent example

A script `examples/fake_agent.py` writes a trace of 5 steps linked by `parent_span_id`:
1. `request.received`
2. `tool.requested`
3. `tool.allowed`
4. `tool.executed`, with status `error` and an `error_code`
5. `response.sent`

It then runs `verify`. A second script, `examples/tamper.py`, modifies a row as superuser and runs `verify` again, which points to it.

### B9. Documented limit (D77)

Without signatures or external anchoring, V1 does not detect:
- deletion of the last entries;
- a complete rewrite of the chain by someone who recomputes every hash (a database administrator).

This limit is stated in the README and in the threat model. The `entry_hash` printed by `verify` lets a user note a reference point outside the database, by hand.

## Test cases

Each test case is automated unless stated otherwise.

| ID | Test case |
| --- | --- |
| TC-01 | The same object yields the same `entry_hash` on every run and on two machines (macOS and Linux in CI) |
| TC-02 | RFC 8785 examples limited to the allowed types produce the expected canonical form |
| TC-03 | A decimal value, a list, an out-of-range integer or a non-ASCII key is refused on append |
| TC-04 | An action outside the list, an unknown `status`, an `actor` not in `type:identifier` form, a malformed `trace_id` or `span_id` is refused |
| TC-05 | An `attrs` key outside the allow-list is refused; a text value outside the identifier format (space, uppercase, accent, more than 64 characters) is refused |
| TC-06 | Missing `error_code` with `status` = `error` is refused; `error_code` present with `status` = `ok` is refused |
| TC-07 | The first entry has `seq` = 1 and `prev_hash` = `sha256:` + 64 zeros |
| TC-08 | 1,000 appends launched in parallel from 4 processes yield `seq` 1 to 1,000 with no gap, and `verify` returns 0 |
| TC-09 | With the writer role, UPDATE, DELETE and TRUNCATE fail |
| TC-10 | With the reader role, INSERT fails |
| TC-11 | A refused append or an unavailable database raises an exception and writes no row |
| TC-12 | Intact log of 100 entries: `verify` returns 0 and prints the last `seq` and `entry_hash` |
| TC-13 | **Modified entry**: as superuser, triggers bypassed, change the `status` of entry 50; `verify` returns 1 and points to `seq` 50, `HASH_MISMATCH` |
| TC-14 | **Modified entry with its own hash recomputed**: `verify` points to `seq` 51, `BROKEN_LINK` |
| TC-15 | **Deleted entry** in the middle (`seq` 50): `verify` points to `seq` 51, `SEQ_GAP` |
| TC-16 | **Inserted entry** in the middle (following `seq` shifted): `verify` points to the first entry whose link no longer matches, `BROKEN_LINK` |
| TC-17 | Unknown `format_version`: `verify` points to the entry, `UNKNOWN_FORMAT` |
| TC-18 | Empty log: `verify` returns 0 |
| TC-19 | Unreachable database or insufficient privileges: `verify` returns 2 |
| TC-20 | Deletion of the last 10 entries: `verify` returns 0. This test documents the B9 limit and must stay green |
| TC-21 | The fake agent writes 5 entries linked by `parent_span_id`, one with `error`; `tamper.py` makes `verify` fail (run in CI) |
| TC-22 | No GPL or AGPL dependency: licence check of all dependencies in CI; LGPL is allowed for a library used without modification (D86) |
| TC-23 (manual) | README, tracechain section of the threat model and tracechain section of the compliance document written, B9 limit included |
| TC-24 | **Tampering extremes**: modify the first entry, the last one, and each column one at a time (test parameterised over every column); each case is detected and pointed to |
| TC-25 | Swap the content of two entries while keeping their `seq`; delete the first entry; duplicate an entry at the end: each case is detected |
| TC-26 | **Value bounds**: a 64-character identifier accepted, 65 refused; integers at +-(2^53 - 1) accepted, beyond refused; a boolean refused where an integer is expected and the reverse (Python trap: `True` is an `int`) |
| TC-27 | The canonical form of a non-ASCII value (accents, emoji, ideograms) yields the same hash on macOS and Linux (unit test of the canonical-form function; format 1 refuses these characters in `attrs`) |
| TC-28 | Process killed in the middle of an append (lock taken, before commit): no row written, the next append succeeds, `verify` returns 0 |
| TC-29 | PostgreSQL restarted between two appends: the chain continues with no gap |
| TC-30 | Clock going backwards between two appends: the append succeeds and `verify` returns 0 (order comes from `seq`, never from `ts`) |
| TC-31 | 8 parallel processes, some killed at random: no gap, no fork, `verify` returns 0 |
| TC-32 | `verify` over 100,000 entries in CI: constant memory (streamed read, no full load) and duration reported in the test report |
| TC-33 | Trigger disabled (`ALTER TABLE ... DISABLE TRIGGER`), trigger dropped, or UPDATE granted to the writer role: `verify` returns 1 with `PROTECTION_MISSING`, even if the chain is intact |
| TC-34 | **No content in the trace**: a fictional agent holds a fictional prompt (name, email, IBAN, free sentence) and writes the 5-step trace of B8; the test reads every column of every row and the output of verify, and fails if it finds the prompt, a fragment of more than 3 characters, or their SHA-256 (D04, D73) |

## Done when

- The D58 criterion is met: a row altered in the database is detected by `tracechain verify` (TC-13 to TC-16).
- TC-01 to TC-34 pass, CI is green, ruff and mypy in strict mode (D84) report no error.
- Each PR states Claude Code's time and Victor's time (D76).
- The version tag is set on `main`.

## Decided questions

| ID | Question | Decision |
| --- | --- | --- |
| Q1 | Retention and purge | D89: no segment field in format 1. In V2, segments are defined by an explicit `seq` range (first and last), sealed by a closing entry carrying its bounds and the hash of its last entry; purge by whole ranges |
| Q2 | Python and PostgreSQL versions | D80: Python 3.12 or later, PostgreSQL 16 or later, exact versions checked and pinned at start |
| Q3 | PostgreSQL driver | D86: psycopg 3, LGPL accepted for a library used without modification |
| Q4 | `attrs` allow-list | D87: keys `tool`, `step`, `count`, `reason_code`; text values limited to the identifier format |
| Q5 | Closed list of actions | D81: the 21 actions of the long-term design from format 1 |
| Q6 | `verify` checks the protections | D88: yes, see B7 and TC-33 |
