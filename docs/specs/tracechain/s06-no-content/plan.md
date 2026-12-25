# tracechain V1 - s06 No content in the trace - plan

Spec: `docs/specs/tracechain/s06-no-content/spec.md`. Contract: `docs/specs/tracechain/contract-v1.md` (prevails), TC-34, B4.
Task start (UTC, D76): 2026-12-25T17:25:38Z.
Branch: `claude/project-thread-1cjaug`, from `develop` at 8ef267d (PR #8, #9, #10 merged). The `feature/<brick>-<task>` name of CLAUDE.md is replaced by the branch the orchestration environment imposes, as for PR #11. PR to `develop`, no merge.

Status: plan reviewed by plan-reviewer (verdict "approve with reserves", 13 reserves, all applied below, see "Plan review"). Stop for Victor's approval before any code (CLAUDE.md step 2).

## Context

D04 and D73 say the log records actions, never content, and holds no personal value, not even as a hash. Format 1 enforces this by its shape (closed lists, `attrs` allow-list, identifier-only text; TC-03 to TC-06, TC-26), but no test looks at what is really stored after an agent ran with a real-looking prompt in memory. TC-34 is that end-to-end proof, approved by Victor on 2026-12-25 (D111).

What the library does today, read before planning: a refused append raises `EntryValidationError(field, rule)` or `JournalError(step, detail)`, whose messages carry a field name, a rule name and an exception type, never a value (`_entry.py`, `_journal.py`); `tracechain verify` prints fixed keys only (`_cli.py`). So TC-34 is expected to pass on the current code. If it does not, that is a blocker for Victor, not something to fix in this PR (spec, excluded).

What format 1 accepts, which matters for the controls (reserve 2): `actor` is `type:[A-Za-z0-9._-]{1,64}` (uppercase allowed), `error_code` is `[A-Z0-9_]{1,64}`, `attrs` text is `[a-z0-9._-]{1,64}`. So `user:Camille.Nerval`, `error_code` = the compact IBAN, `attrs.tool` = `camille.nerval` or the compact IBAN in lowercase are all accepted: the B4 limit ("the library cannot tell that a text is personal data") applies to `actor` and `error_code` too, not only to `attrs`.

## Contract change (applies D111)

- New row in the test case table, worded as Victor approved it: `| TC-34 | **No content in the trace**: a fictional agent holds a fictional prompt (name, email, IBAN, free sentence) and writes the 5-step trace of B8; the test reads every column of every row and the output of verify, and fails if it finds the prompt, a fragment of more than 3 characters, or their SHA-256 (D04, D73) |`
- Split table: new row `| s06-no-content | B4 (proof) | TC-34 |`.
- Line 5: "split into five specs" becomes "split into six specs".
- "Done when": `TC-01 to TC-33` becomes `TC-01 to TC-34`.
- `docs/technical-decisions.md`, line D111 (French, D99), the text of PR #11:
  `| D111 | 2026-12-25 | tracechain | Nouveau cas TC-34 : un faux prompt tenu par un agent fictif ne se retrouve ni dans les colonnes stockées, ni dans la sortie de verify, ni en fragment de plus de 3 caractères, ni en SHA-256 | Prouver D04 et D73 de bout en bout | active |`
- CLAUDE.md, "Current phase", says "five specs `s01` to `s05`": becomes inexact. No agent edits CLAUDE.md; proposed to Victor (Q-7).

## Dependencies

None added. Standard library only (`hashlib`, `base64`, `re`, `unicodedata` if Q-1 takes the accent-free form). Fixtures of `conftest.py` reused: `pg_tracechain`, `writer_journal`, `pg_admin`, `run_verify`, `json_line`.

## Known errors that apply (`.claude/ERRORS.md`)

- E03: no bare `assert` on a needle, a hit or an exception text; always `pytest.fail` with a fixed message (reserve 7).
- E05: local runs on a PostgreSQL container of this thread (own port, database `tracechain_test`), `TRACECHAIN_TEST_DSN` pointed at it.
- E01: raw output through `rtk proxy` when a diff or `cat` goes to a file.

## Layout

```
docs/specs/tracechain/contract-v1.md              ST1: TC-34, split table, line 5, Done when
docs/technical-decisions.md                       ST1: D111
docs/specs/README.md                              ST1 then orchestration: s06 row
packages/tracechain/tests/conftest.py             ST2: the leak search, exposed by fixtures
packages/tracechain/tests/test_leak_search.py     ST2: unit tests of the search, no database
packages/tracechain/tests/test_no_content.py      ST3a: agent, TC-34, negative controls; ST3b: refused attempts
docs/threat-model.md, docs/compliance.md          ST4: one line each citing TC-34
docs/fr/threat-model.md, docs/fr/compliance.md    ST4: French
docs/specs/tracechain/s06-no-content/progress.md, review.md   orchestration
```

Import (reserve 3): with `--import-mode=importlib` the tests folder is not on `sys.path` and no test imports `conftest`. The search goes into `conftest.py` and is exposed by fixtures (`leak_needles`, `leak_scan`), as `json_line` and `chain_check_on` are. Recorded in `review.md`; alternatives: `packages/tracechain/tests` on `pythonpath`, or `importlib.util.spec_from_file_location`.

## Design

### The fictional prompt

One constant, every value fictional (rule 1), in French:

- name: `Camille Nerval`;
- email: `camille.nerval@exemple.test` (`.test` is reserved, RFC 2606);
- IBAN: French format, valid mod-97 key (so it looks real to a detector), on bank code `99999` and an arbitrary account number (reserve 12). ST3a checks that `99999` is not in the public list of French bank codes (Banque de France); if it is, another unassigned code is taken and the source is cited in `review.md`;
- free sentence: one sentence about a fictional refund.

The prompt is these four values joined in a sentence. Normalised forms: casefolded; IBAN without spaces; email local part and domain apart; and, if Q-1 says so, the accent-free form (NFKD, combining marks removed).

### The fictional agent (in the test, not in `examples/`)

A small class holds the prompt in memory for its whole run. It writes the 5 steps of B8 (`request.received`, `tool.requested`, `tool.allowed`, `tool.executed` in error with `TOOL_TIMEOUT`, `response.sent`), one trace, linked by `parent_span_id`, `actor` `agent:support`, through `writer_journal` (a real `Journal` over the writer login). Its fake tool `crm.lookup` receives the prompt and returns the number of values found in it; the agent records that number as `attrs.count`. So the prompt really flows through the agent's logic and something derived from it (a small integer) reaches the log, which is allowed. Durations are below 1,000 ms (fewer than 4 digits).

`trace_id` and `span_id` (reserve 1): the agent draws them with `secrets.token_hex` and draws again while one holds a needle 4-gram (casefolded), so these caller-chosen columns need no exemption. The test checks that the stored values equal the drawn ones.

### What is searched ("haystacks")

One function, `scan(admin_conn, completed_verify) -> hits`, used by TC-34 and by every control (reserve 6).

1. Database. Every relation of the `tracechain` schema from `pg_class`. Deny by default (reserve 5): kinds `r` and `p` are read; kinds `i` (index) and `S` (sequence) are ignored on purpose; any other kind (`v`, `m`, `f`, ...) fails the test. For each table, every column from `pg_attribute` (not dropped, `attnum > 0`); a column type outside `text`, `integer`, `bigint`, `smallint`, `jsonb` fails the test (a `bytea` read as text would hide clear text behind `\x`). Each value read as `SELECT <col>::text FROM ONLY <table> ORDER BY seq` as superuser.
   TC-34 then asserts that the read was not blind: `tracechain_entries` has exactly the 14 columns `HASHED_FIELDS` + `entry_hash`; each column gave exactly 5 rows; each value equals the matching field of the `Entry` returned by `append`.
2. `verify`, run as the reader with `run_verify`: exit code 0; stdout equal to `{"result":"ok","entries":5,"last_seq":5,"last_entry_hash":<entry_hash of seq 5>}`, read with `json_line`; stderr checked empty (not only searched).

Each hit carries a label (table, column, `seq`) or (`verify`, stream, key) and a kind (value, fragment, SHA-256). A failure prints the label and the kind, never the matched text (rule 2, E03).

### What is looked for ("needles")

For the whole prompt, each of the four values and each normalised form:

- the value itself and every substring of 4 characters or more. Every longer fragment contains a 4-gram, so the search runs on 4-grams and reports the longest hit;
- the SHA-256 of the UTF-8 bytes of every substring of 4 characters or more of each form (reserve 10: unlike fragments, hashes are not monotone, so every length is hashed). About 30,000 digests for a prompt of about 200 characters, computed once. They are found by extracting tokens from the haystacks (hex runs of 64, base64 runs of 43 or 44) and looking each one up in a set, in lowercase hex, uppercase hex, with or without `sha256:`, standard and URL-safe base64. Expected duration: under one second, so the test is not `slow`.

The search is case-insensitive (both sides casefolded): `actor` and `error_code` accept uppercase and `attrs` lowercase only, so a value can reach the log in either case.

### False hits (Q-2, corrected after reserve 1)

- **Fixed vocabulary**: action list, statuses, allowed keys, `agent:support`, `crm.lookup`, `TOOL_TIMEOUT`, `sha256:`, the JSON keys of `verify`. Before searching, the test asserts that no needle 4-gram occurs in this vocabulary. If someone edits the prompt into a collision, this precondition fails with its own message, so it is never read as a leak nor hides one.
- **Columns that are a checked function of others**: `entry_hash` (checked equal to the hash recomputed with `compute_entry_hash` over the 13 other fields), `prev_hash` (checked equal to the previous `entry_hash`, or the genesis value), and `last_entry_hash` of `verify` (checked equal to the stored `entry_hash` of `seq` 5). They cannot carry a chosen value, so fragments are not searched there; the SHA-256 lookup still runs over them. Without this, a 4-digit fragment of the IBAN would appear in their random hex on about one run in four (about 640 hex positions, about 20 digit 4-grams, plus the 4-grams of letters `a` to `f`, 1 in 65,536 each).
- **`ts`**: written by the library, checked against its exact B1 format and the time window of the test; digit-only fragments are not searched there (a year is a 4-digit run). Every other fragment is.
- **Every other column** (`seq`, `format_version`, `trace_id`, `span_id`, `parent_span_id`, `actor`, `action`, `status`, `error_code`, `duration_ms`, `attrs`, and any column not in B1): every needle is searched, with no exemption.

### Negative controls (the search must find a leak)

Permanent tests, parameterised, that run the same agent with one deliberate leak each and assert that `scan` reports it with the right label and kind. Each leak is placed on step 5 (`seq` 5), so a reader that stops after the first row fails them (reserve 4). Ids are symbolic, never a value (reserve 7).

| Id | Leak (all accepted by format 1) | Expected hit |
| --- | --- | --- |
| `attrs-name` | `attrs.tool` = `camille.nerval` | fragment, `attrs` |
| `attrs-email-sha256` | `attrs.reason_code` = SHA-256 hex of the email | SHA-256, `attrs` |
| `actor-name-upper` | `actor` = `user:Camille.Nerval` | fragment, `actor` |
| `error-code-iban` | `error_code` = compact IBAN, uppercase | fragment, `error_code` |
| `attrs-iban-digits` | `attrs.tool` = 8 digits of the IBAN | fragment, `attrs` (a digit-only fragment outside the exempt columns) |
| `duration-iban-digits` | `duration_ms` = 4 digits of the IBAN | fragment, `duration_ms` |
| `trace-id-iban-digits` | `trace_id` = the IBAN digits padded with hex to 32 | fragment, `trace_id` |
| `attrs-hex-letters` | `attrs.tool` = a 4-gram of the prompt made of `a` to `f` only (the prompt is chosen so it has one) | fragment, `attrs` |

They also document the B4 limit with real appends: the library cannot tell that a text is personal data (as TC-20 documents B9). Unit controls in `test_leak_search.py` cover what no accepted entry can carry: a fabricated `CompletedProcess` with a leak in stdout, another in stderr; uppercase hex and base64 digests; the precondition on a colliding prompt; the label never holding the matched text.

### Refused attempts (Q-4, ST3b, only if Victor accepts)

The agent tries each (field, form) pair below. Each refused pair must raise `EntryValidationError`, write no row (row count unchanged), and the exception text (`str`, `repr`, `field`, `rule`) must hold no needle. Accepted pairs are not listed here: they are negative controls above.

| Id | Field | Form | Expected |
| --- | --- | --- | --- |
| `actor-name-raw` | `actor` | `user:Camille Nerval` (space) | refused |
| `actor-email` | `actor` | `user:camille.nerval@exemple.test` | refused (`@`) |
| `error-code-name` | `error_code` | `Camille Nerval` | refused |
| `error-code-email` | `error_code` | the email | refused |
| `attrs-value-name-raw` | `attrs.tool` | `Camille Nerval` | refused |
| `attrs-value-iban-raw` | `attrs.tool` | the IBAN with spaces, uppercase | refused |
| `attrs-value-sentence` | `attrs.tool` | the free sentence | refused |
| `attrs-key-name` | `attrs` key | `nerval` | refused (key outside the allow-list) |

## Subtasks

| # | Subtask | Level | How a bug would show |
| --- | --- | --- | --- |
| ST1 | Contract change, D111, `docs/specs/README.md` row | Simple (orchestration, applies D111; texts above) | plan-reviewer and code-reviewer compare the texts to this plan |
| ST2 | Search in `conftest.py` (needles, `scan`, exemption rule, catalogue deny-by-default), fixtures; `test_leak_search.py` | Critical | A search that misses a needle lets a leak pass silently. Unit tests: each needle kind found; SHA-256 found in an exempt column; case-insensitive; precondition fails on a colliding prompt; unknown relation kind and `bytea` column fail; longest hit reported; label holds no matched text |
| ST3a | `test_no_content.py`: agent, TC-34, negative controls | Critical | TC-34 green but blind: caught by the controls (each on `seq` 5) and by the exact column, row and value checks |
| ST3b | `test_no_content.py`: refused attempts (Q-4) | Critical | A refused pair that writes a row or whose error text holds a needle |
| ST4 | One line in the tracechain sections of `docs/threat-model.md` (line "Absence of content", add TC-34) and `docs/compliance.md` (Article 5(1)(c) row), French versions | Simple | Review |

## Test mapping

| Test case | Test | File |
| --- | --- | --- |
| TC-34 | `test_tc34_no_content_in_trace_nor_verify_output` | `test_no_content.py` |
| TC-34, negative controls | `test_tc34_search_finds_a_deliberate_leak[<id>]` | `test_no_content.py` |
| TC-34, refused attempts | `test_tc34_refused_attempt_leaves_no_content[<id>]` | `test_no_content.py` |
| TC-34, search unit tests | several | `test_leak_search.py` |

All database tests carry the `db` marker (D92) and run in the fast tests; none is `slow`.

## Mutation checks planned (recorded in `progress.md`)

On top of the permanent controls, by hand on the search (if the permission mode refuses, recorded as in s04 V1, with the steps):

- search case-sensitive: `actor-name-upper` and `error-code-iban` must fail;
- catalogue read replaced by a fixed list without `attrs`: TC-34's 14-column check must fail;
- only the first row read: every control on `seq` 5 must fail;
- `verify` stdout not passed to the search: the unit control on stdout must fail;
- exemption extended to every column: `attrs-iban-digits`, `duration-iban-digits` and `trace-id-iban-digits` must fail;
- SHA-256 limited to the whole values: `attrs-email-sha256` still passes, so a unit control hashes a 4-gram and must fail.

## Security review

Proposed: **yes**. TC-34 is the only proof of a non-negotiable rule (rule 2, D73); a blind search would report success while content leaks (rule 3). Victor decides (CLAUDE.md step 2).

## Questions for Victor

- **Q-1, accents**: also search the accent-free form of each value (NFKD, standard library)? The accented value cannot be stored (B1 and B4 refuse accents), but its accent-free form can. The prompt has no accent today, so this matters only if it gets one. Recommended: yes, a few lines.
- **Q-2, false hits**: the rule above: no fragment search only in `entry_hash`, `prev_hash` and `last_entry_hash` (each checked equal to a recomputed value), digit-only fragments not searched in `ts`; SHA-256 searched everywhere. Without it, TC-34 fails by chance on about one run in four. Recommended: the rule.
- **Q-3, hash forms**: SHA-256 of the UTF-8 bytes, hex both cases, with and without `sha256:`, base64 standard and URL-safe; no other algorithm (MD5, SHA-1, HMAC are not in the wording). Recommended: as written.
- **Q-4, refused attempts (ST3b)**: check that a refused append writes nothing and that its error text holds no needle. A little beyond the wording of TC-34, same goal. Recommended: include it, the error path is where a value usually leaks.
- **Q-5, security review**: yes or no.
- **Q-6, truncated hash**: a truncated digest (for instance the first 32 hex characters of `sha256(email)` used as a `trace_id`) is a common leak and is not in the wording. Option: also look up every 16-hex window of every digest (cost: a larger set, still under a few seconds). Recommended: include it in `trace_id`, `span_id`, `parent_span_id` and `attrs`, the columns a caller fills with hex; otherwise add it to `docs/deferred.md`.
- **Q-7, CLAUDE.md**: "Current phase" says "five specs `s01` to `s05`". Proposed text: "split into six specs `s01` to `s06`". You edit it, or tell me to.

## Plan review

plan-reviewer, 2026-12-25, verdict: approve with reserves. All 13 reserves applied:

1. Exemption limited to columns checked equal to a recomputed value (`entry_hash`, `prev_hash`, `last_entry_hash`) and digit fragments in `ts`; `trace_id` and `span_id` drawn without needle 4-grams and searched in full; durations below 4 digits.
2. Refused and accepted forms listed per field; accepted forms became negative controls; reason for casefold corrected.
3. Search moved into `conftest.py`, exposed by fixtures (the precedent cited was wrong).
4. Controls added for digit-only and `a`-to-`f` fragments outside exempt columns; mutation expectation corrected; leaks on `seq` 5.
5. Exact column names, row count and values checked; `verify` stdout compared exactly, stderr checked empty; unknown relation kinds and column types fail.
6. One `scan` function for TC-34 and the controls.
7. Symbolic ids, `pytest.fail` with fixed messages (E03).
8. Known errors E01, E03, E05 cited.
9. D111 and contract texts written out, TC-34 aligned on Victor's wording, line 5 of the contract, CLAUDE.md proposed (Q-7).
10. SHA-256 of every substring of 4 or more, token lookup, expected duration; truncated hash raised as Q-6.
11. Q-1 reason corrected, accent-free form proposed.
12. Bank code choice stated and checked.
13. ST3 split into ST3a and ST3b.
