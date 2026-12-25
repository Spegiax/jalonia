# Threat model

Jalonia assumes that every brick may be compromised: no brick trusts another on its word. This document holds one section per brick, added with that brick. Only tracechain V1 exists today; the long-term model of the five bricks is in the project vision and is not repeated here.

## tracechain V1

References: contract `docs/specs/tracechain/contract-v1.md` (B5 to B9, test cases TC-01 to TC-33), decisions in `docs/technical-decisions.md` (Dnn). Every "detected" below names the test case that proves it, or says that no dedicated test exists; the tests run against a real PostgreSQL.

### What V1 proves, and its limit (B9)

V1 proves one thing: a row altered in the database is detected by `tracechain verify` (TC-13 to TC-16, TC-24, TC-25).

Without signatures or external anchoring, V1 does not detect:

- the deletion of the last entries (TC-20 documents it and must stay green);
- a complete rewrite of the chain by someone who recomputes every hash, such as a database administrator. The same holds for a rewrite of every entry from a given `seq` to the end, and for a table dropped and created again by the schema script, which gives an empty log, valid.

The `entry_hash` printed by `verify` lets a user note a reference point outside the database, by hand (see Recommendations). V1 has no other defence against these cases (D77).

### Assets

| Asset | Protected by |
| --- | --- |
| Integrity of the stored entries: no entry changed, removed or inserted before the last one without detection, unless every later hash is recomputed (B9) | Hash chain (B2), append-only triggers and roles (B6), `verify` (B7) |
| Order and continuity of the chain: no gap, no fork under concurrent writers | Advisory lock in each append, primary key on `seq`, unique `entry_hash` (B5, B6; TC-08, TC-28, TC-29, TC-31) |
| Absence of content and of personal values in the log | Format 1: closed lists, `attrs` allow-list, identifier-only text, `actor` form (B1, B3, B4, D73, D87; TC-03 to TC-06, TC-26). End to end: after a fictional agent held a prompt with a name, an email, an IBAN and a free sentence, no stored column and no output of `verify` holds that prompt, a fragment of more than 3 characters, or their SHA-256, SHA-1 or MD5, whole or truncated to 16 hex characters, nor hex or base64 of the clear value (D111, D112, TC-34). The agent never passes the prompt to the library: TC-34 detects accidental copies, not a caller that writes personal data in a field (B4), nor a deliberate encoding (other hash algorithms, salted hash, reversed or split value); see `docs/deferred.md` |
| Secrets: connection strings and passwords | Never in an error, a log line or an output (rule 7); `TRACECHAIN_DSN` read from the environment only (D106) |

What V1 does not protect: the confidentiality of the log (any role that can read it sees actions, timestamps and `actor` pseudonyms), its availability, and the completeness of what is recorded.

### Roles and trust boundaries

| Role | Can | Trusted for |
| --- | --- | --- |
| Writer login (member of `tracechain_writer`) | INSERT and SELECT on the table; UPDATE, DELETE and TRUNCATE refused (TC-09) | Nothing: it may write false entries (below) |
| Reader login (member of `tracechain_reader`), used by `verify` | SELECT only; INSERT refused (TC-10) | Nothing: `verify` refuses a session with more than SELECT (exit 2) |
| `tracechain_owner` (no login) | Owns the schema, the table and the trigger function; refused by the triggers like everyone (TC-09) but can disable them | Must stay without login and without member; `verify` reports otherwise (TC-33) |
| Superuser, database administrator | Everything, including disabling the triggers, rewriting the chain, presenting another table | Not trusted: this is the B9 limit |
| Network between the application or `verify` and PostgreSQL | Read and change traffic if it is not protected | Not trusted: use TLS (below) |
| Host that runs `verify` | Runs the code of `verify` and holds `TRACECHAIN_DSN` | Trusted: a compromised host can make `verify` print anything |
| PostgreSQL server | Answers every query of `verify` | Trusted: `verify` reads the catalogue and the rows from it |

Trust boundaries: the caller of `Journal.append` (an agent or an application, possibly compromised) to the library; the library to the database; the database to `verify`; `verify` to the person who reads its output.

### Attackers

#### A1. Compromised writer (the agent, the application, or anyone with the writer login)

| Can do | Detected by `verify` | Not detected |
| --- | --- | --- |
| Send invalid fields through `Journal.append` | Not needed: refused before any connection, nothing written (TC-03 to TC-06, TC-11, TC-26) | - |
| UPDATE, DELETE or TRUNCATE a row | Not needed: refused by the triggers and the grants (TC-09) | - |
| Append well-formed but false entries, through `Journal` or by a direct INSERT with hashes it computes itself | - | Not detected: entries are not authenticated, there is no signature in V1 (D58, D63). Any writer member can record an action that never happened, or under another `actor` |
| INSERT directly, without the library: an action outside the list, a free text in `attrs`, any value, with a consistent chain | - | Not detected: `verify` checks the four points of B7 only, not the field rules of format 1 (B1, B3, B4) on each row (s04 review V6, D110; in `docs/deferred.md`) |
| Insert a row whose `seq`, `prev_hash` or `entry_hash` does not continue the chain | By the chain check of B7, as `SEQ_GAP`, `BROKEN_LINK` or `HASH_MISMATCH` (the rules of TC-13 to TC-16; no dedicated test for a row inserted by the writer). A row at `seq` 2^53 - 1 or with a malformed `entry_hash` also makes every later append fail at step `build`: a noisy denial of service | - |
| Stop writing, or not record some actions | - | Not detected: there is no failure mode (stop or local queueing) in V1 (D35). The log proves nothing about actions that were never appended |
| Take the advisory lock and hold it | - | Not detected: appends wait, then fail with `JournalError` at step `lock`. Denial of service, not tampering. Any role that can connect to the database can take the same lock (fixed key, one journal per database, D105) |

Two writers at the same time never create a gap or a fork (TC-08, TC-31); a writer killed in the middle of an append writes nothing (TC-28).

#### A2. Database administrator: superuser, owner, or anyone who can act as them

| Can do | Detected by `verify` | Not detected |
| --- | --- | --- |
| Disable, drop or weaken a trigger (mode `D`, `O` or `R`, another definition, another function), grant UPDATE, DELETE, TRUNCATE or more to the writer or INSERT to the reader, replace the trigger function, enable row level security, add a rule or another trigger, attach a parent or child table, give `tracechain_owner` a login or a member | `PROTECTION_MISSING`, exit 1, even if the chain is intact (TC-33), **if the change is still in place when `verify` runs** | The protection check holds at the time `verify` runs only: "disable, tamper, re-enable" leaves no trace in the protections. The altered values are still caught by the chain (next rows) |
| Change one row (triggers bypassed), any column, first or last entry included | Detected and pointed to (TC-13, TC-24): `HASH_MISMATCH` at that `seq` for a data field or `entry_hash`; `UNKNOWN_FORMAT` at that `seq` when `format_version` is changed, `SEQ_GAP` at the next `seq` when `seq` is changed, `BROKEN_LINK` at that `seq` when `prev_hash` is changed | - |
| Change one row and recompute its own hash | `BROKEN_LINK` at the next `seq` (TC-14) | Not detected if it is the last entry: that is a rewrite of the tail (B9) |
| Delete an entry in the middle, or the first one | `SEQ_GAP` at the next `seq` (TC-15, TC-25) | - |
| Insert an entry in the middle, shifting the next `seq` | `BROKEN_LINK` at the first entry whose link no longer matches (TC-16) | - |
| Swap the content of two entries, or duplicate an entry at the end | Detected (TC-25) | - |
| Write an unknown `format_version` | `UNKNOWN_FORMAT` (TC-17) | - |
| Delete the last entries | - | Not detected (TC-20, B9) |
| Rewrite the whole chain, or every entry from a given `seq`, with every hash recomputed | - | Not detected (B9) |
| Drop the table and run the schema script again | - | Not detected: an empty log is valid (TC-18, B9) |
| Rewrite rows with `ALTER TABLE ... ALTER COLUMN ... TYPE ... USING`, which does not fire the UPDATE trigger | A changed value breaks the chain (as above; no dedicated test for this path) | The rewrite itself leaves no trace in the protections |
| Present another table to `verify`, for instance by renaming schemas while it runs | - | Not detected: a superuser can make `verify` read any chain (class B9, s04 security review) |
| Grant to `PUBLIC` a privilege that adds nothing to the writer or the reader, such as `GRANT SELECT ... TO PUBLIC` | - | Not reported: every role of the database can then read the log (confidentiality, not integrity). A privilege to `PUBLIC` that the writer or the reader did not have, such as TRUNCATE, is reported as a missing protection |
| Change what the protection check does not cover: the structure of the table (columns, types, keys), privileges of roles other than the three, event triggers, memberships of login accounts other than the session of `verify` | - | Not checked by `verify` in V1 (D108, `docs/deferred.md`) |

The triggers refuse UPDATE, DELETE and TRUNCATE for every role, superuser and owner included (TC-09 for the writer and the owner, `test_superuser_is_refused_by_the_triggers` for a superuser): an administrator has to bypass them deliberately. D102 says a superuser can bypass them only by disabling or dropping them, "which verify detects": that holds only when the bypass is still in place at the time `verify` runs, and a table rewrite (`ALTER COLUMN TYPE ... USING`) also bypasses them. In every case, a changed value is caught by the hash chain unless every later hash is recomputed (B9). A new wording of D102 is proposed to Victor in `docs/specs/tracechain/s05-example-and-docs/review.md` (V9).

#### A3. Active network attacker

| Can do | Detected by `verify` | Not detected |
| --- | --- | --- |
| Without TLS, answer the queries of `verify` in place of the server | - | Not detected: `verify` trusts the server (s04 review V5) and can print an ok result (`{"result":"ok",...}`, exit 0) for a log it never read. Use `sslmode=verify-full` and `channel_binding=require`: in V1 this TLS setting is documented, not enforced by `verify` (D110) |
| Without TLS, read the appends, or change them in flight | A change that breaks the chain is caught at the next `verify` (the rules of TC-13 to TC-16; no dedicated test for a change in transit) | Not detected: an append changed with consistent hashes is a false entry, as in A1 |
| Stop answering in the middle of an append | - | The append can block: `Journal` sets only `connect_timeout` and `lock_timeout`, no TCP keepalive and no `tcp_user_timeout` by default. The caller can set `keepalives` and `tcp_user_timeout` in the conninfo. `verify` sets keepalives, `tcp_user_timeout` and a `statement_timeout` itself |

The example (`examples/`) passes the TLS settings of the superuser connection (`sslmode`, `channel_binding`, whether they come from the string, the `PG*` variables or a service) to its `verify` run, so that run uses the same TLS settings as the superuser connection.

#### A4. Someone on the host of the application or of `verify`

- A connection string with a password, in `TRACECHAIN_DSN` or in the conninfo of `Journal`, is readable by whoever can read the environment of the process. Keep the password in `~/.pgpass` (mode `0600`) or use `service=`; never on the command line (D106).
- The library and `verify` never put the connection string, the driver text or a field value in an error message or an output line. The traceback frames still hold the field value: a value refused by `append` stays in the local variables of the frames (the caller's frame already holds it). A tool that captures local variables copies it into its report: an error-tracking SDK with local-variable capture on, `capture_locals=True` of the `traceback` module, `pytest -l`. Turn that capture off around `append`. The `DEBUG` logger of psycopg logs the host, the port and the libpq error text: keep it off.
- Whoever controls the host that runs `verify` controls its result.
- `ts` comes from the clock of the host that appends: it is informative and never used for ordering (TC-30). A wrong clock gives wrong times, not a broken chain.

#### A5. A caller that puts personal data in an entry

- Format 1 refuses free text: the `attrs` allow-list, identifier-only values, closed lists of actions and statuses, the `type:identifier` form of `actor` (TC-04 to TC-06, TC-26). Nothing is filtered silently: an invalid field is refused.
- The library cannot tell that an identifier is personal data (B4): a caller can still write a name-like identifier in `actor` or `attrs`, or a compact IBAN in `error_code` (`actor` and `error_code` accept uppercase); TC-34 writes such values on purpose to show that its search finds them. Protection relies on the allow-list, the imposed forms and this documentation.
- An `actor` pseudonym such as `user:U-0042` stays personal data for the organisation that can re-identify it (see [compliance](compliance.md)).
- The output of `verify` prints integers, hashes and fixed descriptions only, never a field value, and escapes catalogue names to printable ASCII (s04 R12).

### Other limits of V1

- `AppendOutcomeUnknownError`: when the `COMMIT` fails, nobody knows whether the entry was written. There is no automatic retry; a retry by the caller may record the action twice. The chain stays valid (D104; looking the entry up by its hash is in `docs/deferred.md`).
- One journal per database: the advisory lock key is fixed (D105).
- No retention and no purge in V1: entries are never deleted (D85, D89).
- `verify` stops at the first anomaly; what follows it is not checked in that run.
- The protection check reports the first missing protection only, in a fixed order.

### Recommendations for a deployer

No new code is needed for these.

1. **Keep a reference point outside the database.** After each `verify`, note `last_seq` and `last_entry_hash` with the date, somewhere the database administrator cannot change. Later, as the reader login, check `SELECT entry_hash FROM tracechain.tracechain_entries WHERE seq = <noted seq>` gives the noted hash, and that `verify` still exits 0 with a `last_seq` at least as large. Because each hash covers the previous one, this shows that the entries up to the noted `seq` were not changed or deleted. It shows nothing about the entries after it.
2. **Run `verify` with a dedicated reader login**, member of `tracechain_reader` only, over TLS with `sslmode=verify-full` and `channel_binding=require`, from a host you trust. Use the same TLS settings in the conninfo of `Journal`: without them, an append can be read or changed in transit (A3). Run it regularly and keep its output: the protection check only sees what is in place when it runs.
3. **Keep the database administrator apart from the people and the agents whose actions are logged.** The B9 limit means an administrator can rewrite the log undetected.
4. **Limit who can connect to the database**: any role that connects can take the advisory lock, and any privilege given to `PUBLIC` lets every role read the log.
5. **Never give `tracechain_owner` a login or a member**, and create the login roles apart, each a member of one tracechain role only (D103).
6. **Set `keepalives` and `tcp_user_timeout`** in the conninfo of `Journal` if an append must never block on a silent server.
7. **Handle `AppendOutcomeUnknownError` explicitly**: decide whether a possible duplicate or a possible missing entry is the lesser harm for your use.
