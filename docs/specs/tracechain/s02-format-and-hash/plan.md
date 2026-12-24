# tracechain V1 - s02 Format and hash - plan

Spec: `docs/specs/tracechain/s02-format-and-hash/spec.md`. Contract: `docs/specs/tracechain/contract-v1.md` (prevails), sections B1 to B4.
Task start (UTC, D76): 2026-12-24T10:48:55Z.
Branch: `feature/tracechain-s02-format-and-hash`, from `develop`. PR to `develop`, no merge.

Status: approved by Victor on 2026-12-24 with the recommendations of V-1 to V-4: V-1 recorded as D96, V-2 as D97, V-3 as D98, V-4 security review yes. Progress: `progress.md` in this folder. Choices made by the orchestration: `review.md` in this folder (D95).

## Context

s01 left an empty package `jalonia.tracechain` with ruff, mypy strict, pytest and a CI on Linux and macOS. s02 adds the entry model of format 1, its validation and its canonical hash, as pure Python with no database. s03 (append) and s04 (verify) call what s02 provides; nothing here touches PostgreSQL.

## Dependencies

None added. Standard library only: `json`, `hashlib`, `re`, `datetime`, `dataclasses`, `types`. Tests use pytest (already in the dev group) and `subprocess` for the cross-process checks.

## Layout

```
packages/tracechain/src/jalonia/tracechain/_canonical.py   canonical form (B2)
packages/tracechain/src/jalonia/tracechain/_entry.py       format 1 model, validation, hash (B1, B3, B4)
packages/tracechain/src/jalonia/tracechain/__init__.py     public names re-exported, __all__
packages/tracechain/tests/test_canonical.py
packages/tracechain/tests/test_entry_validation.py
packages/tracechain/tests/test_entry_hash.py
packages/tracechain/tests/test_determinism.py
```

No test of s02 carries the `db` or `slow` marker, so all of them run in `tests-linux` and in the `macos` job (`-m "not slow and not db"`). No CI change.

## Public API (used by s03 and s04)

- `canonical_bytes(value: object) -> bytes`: RFC 8785 form of an allowed value, UTF-8 encoded. Raises `CanonicalFormError`.
- `FORMAT_VERSION = 1`, `GENESIS_PREV_HASH = "sha256:" + "0" * 64`, `ACTIONS` (frozenset of the 21 B3 actions), `STATUSES` (`ok`, `error`, `denied`), `ATTRS_KEYS` (`tool`, `step`, `count`, `reason_code`), `HASHED_FIELDS` (the 13 B1 fields other than `entry_hash`, in B1 order), `MAX_SAFE_INTEGER = 2**53 - 1`.
- `Entry`: frozen, slotted, keyword-only dataclass with the 14 B1 fields. `attrs` is stored as a read-only mapping (`MappingProxyType`) over a private copy. A direct `Entry(...)` call is not trusted (rule 4): `__post_init__` validates every field and recomputes `entry_hash`, and refuses the object if the given `entry_hash` differs (`EntryValidationError`, field `entry_hash`, rule `mismatch`). `Entry.hashed_fields()` returns a new plain `dict` of the 13 hashed fields, with `attrs` converted back to a plain `dict`, so that `compute_entry_hash(entry.hashed_fields()) == entry.entry_hash`.
- `build_entry(*, format_version, seq, ts, trace_id, span_id, parent_span_id, actor, action, status, error_code, duration_ms, attrs, prev_hash) -> Entry`: copies `attrs` first, then validates every field (B1, B3, B4) on the copy, computes `entry_hash` over the copy and returns the `Entry`. s03 calls it with the `seq`, `ts` and `prev_hash` it computes.
- `compute_entry_hash(fields: Mapping[str, object]) -> str`: `"sha256:"` + hex SHA-256 of `canonical_bytes(fields)`. It checks canonical types only, not the B1 rules, so s04 can recompute the hash of a tampered row. Error contract: any input it cannot hash raises `CanonicalFormError` and nothing else (never `TypeError`, `RecursionError`, `UnicodeEncodeError` or the `ValueError` of a circular reference): a missing field, an extra field or `entry_hash` itself (rule `field_set`), and every canonical refusal. A row read from the database that raises `CanonicalFormError` can only be a tampered row; s04 decides how to report it, s02 only makes it possible.
- `format_ts(moment: datetime) -> str`: the B1 `ts` text (`YYYY-MM-DDTHH:MM:SS.mmmZ`) of a timezone-aware datetime, converted to UTC, truncated to the millisecond, built from explicit fields (`f"{year:04d}"`, never `strftime`, whose year padding differs between Linux and macOS). A naive datetime, or one whose `utcoffset()` is `None`, is refused.
- `EntryValidationError(ValueError)` with attributes `field` and `rule`; `CanonicalFormError(ValueError)` with attribute `rule`. Messages name the field and the rule broken, never the value (a refused value may be personal data, D73). An `attrs` key outside the allow-list is reported as `field="attrs"` (the key itself may be a name); `attrs.<key>` is used only for an allowed key. Every error raised while handling another exception (`datetime`, `UnicodeEncodeError`, whose `.object` holds the whole string) uses `raise ... from None`, so the value is not in a chained traceback either.

## Validation rules (exact)

All text checks use `re.fullmatch` with ASCII-only character classes (`[0-9]`, never `\d`; `re.ASCII`), so a trailing newline or a non-ASCII digit never matches. All type checks are exact (`type(x) is int`, `is str`, `is bool`, `is dict`): `bool`, `IntEnum`, `str` and `dict` subclasses are refused where they are not the exact type. Fields are checked in B1 order; the first failure is raised.

| Field | Rule |
| --- | --- |
| `format_version` | `int`, equal to 1 |
| `seq` | `int`, 1 to 2^53 - 1 |
| `ts` | `str`, `[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z`, and a real UTC date and time (`2026-02-30...` and second `60` refused) |
| `trace_id` | `str`, `[0-9a-f]{32}`, not all zeros (see V-3) |
| `span_id` | `str`, `[0-9a-f]{16}`, not all zeros (see V-3) |
| `parent_span_id` | `None`, or `str` `[0-9a-f]{16}` not all zeros (see V-3) |
| `actor` | `str`, `type:identifier` (grammar: see V-1) |
| `action` | `str` in `ACTIONS` |
| `status` | `str` in `STATUSES` |
| `error_code` | `None` or `str` `[A-Z0-9_]{1,64}`; required if `status` is `error` or `denied`, `None` if `ok` |
| `duration_ms` | `None`, or `int` 0 to 2^53 - 1 |
| `attrs` | `dict` with `str` keys in `ATTRS_KEYS` (empty allowed); values `int` in +-(2^53 - 1), `bool`, or `str` `[a-z0-9._-]{1,64}` (D87; see V-2) |
| `prev_hash` | `str`, `sha256:[0-9a-f]{64}`; equal to `GENESIS_PREV_HASH` if and only if `seq` is 1 |

Canonical form (B2), in `canonical_bytes`: allowed values are exact `str`, `int` in +-(2^53 - 1), `bool`, `None`, and `dict` with exact `str` keys that are ASCII. A `str` that is not valid Unicode (lone surrogate) is refused, as RFC 8785 section 3.2.2.2 requires. Nesting deeper than 32 objects is refused with `CanonicalFormError` (rule `depth`), never a `RecursionError`; a self-referencing dict hits the same limit. `bool` is tested before `int`. The walk checks everything first, then `json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)` encoded as UTF-8. Unicode is not normalised (NFC and NFD forms give different hashes, as JCS requires).

## Subtasks

### ST1 - Canonical form (Critical, impl-critique)

Critical: canonical form and hashing are in the Critical row of CLAUDE.md. A bug here changes every hash silently or lets two different entries share one canonical form.

- `_canonical.py` as described above, `CanonicalFormError` with a `rule` per refusal (`type`, `int_range`, `key_type`, `key_ascii`, `invalid_unicode`, `depth`).
- `test_canonical.py`:
  - TC-02: RFC 8785 vectors limited to the allowed types, each citing its section: the 3.2.2 string `"\u20ac$\u000F\u000aA'\u0042\u0022\u005c\\\"\/"` gives `"€$\u000f\nA'B\"\\\\\"/"`; the 3.2.2 literals placed as object members (`{"literals_null": null, ...}`, since lists are refused) give `null`, `true`, `false`; the 3.2.3 rule "sorted recursively" on nested ASCII keys, and its ASCII part (`"\r"` before `"1"`); Appendix B `0` gives `0`; whitespace never emitted (3.2.1); the 3.2.4 bytes for the string part compared byte for byte. Every control character U+0000 to U+001F checked against the 3.2.2.2 rule (`\b \t \n \f \r`, others `\u00hh` lowercase), plus `"`, `\`, `/` (not escaped) and U+007F (as is).
  - TC-03 (canonical part): a `float` (including `1.0`, `nan`, `inf`), a `Decimal`, a `list`, a `tuple`, a `set`, `bytes`, an int out of range, a non-`str` key (`1`, which `json.dumps` would turn into `"1"` silently), a non-ASCII key (the RFC 3.2.3 keys `\u20ac`, `\u00f6`, emoji) are refused with `CanonicalFormError`.
  - TC-26 (canonical part): +-(2^53 - 1) accepted and serialised exactly; +-2^53 (Appendix B "Max pos int" and "Max neg int") and 295147905179352830000 (Appendix B) refused.
  - TC-27 (unit part): accents, emoji, ideograms, U+2028 and U+2029 (not escaped in JCS), NFC and NFD forms of one word: expected UTF-8 bytes written by hand as hex literals from the RFC rules, never copied from the output of the code; NFC and NFD give different bytes.
  - Extreme cases: lone surrogate refused; depth 32 accepted, 33 refused; a self-referencing dict refused with rule `depth`; `IntEnum`, `str` subclass and `dict` subclass refused; the input object is never modified.
  - Errors never echo the value: a non-ASCII key and a string with a lone surrogate, each carrying a sentinel, give a `CanonicalFormError` whose `str`, `repr` and `args` do not contain it, with `__cause__ is None` and `__suppress_context__ is True`.
- How a bug would show: an expected byte string or an expected refusal fails in `test_canonical.py`. Silent-pass risk: an expected value copied from the code instead of the RFC; mitigated by citing the RFC section next to each vector and writing expected bytes as hex by hand. Each refusal rule is checked by mutation (see "Mutation checks").

### ST2 - Entry model, validation and hash (Critical, impl-critique)

Critical: validation of entries and hashing are in the Critical row of CLAUDE.md, and validation is the D73 barrier against personal data in the log.

- `_entry.py`: constants, `EntryValidationError`, `Entry` (with its `__post_init__` check and `hashed_fields`), `build_entry`, `compute_entry_hash`, `format_ts`, the rules of the table above. The hash lives in ST2 so that ST2 is a complete, green commit on its own.
- `__init__.py`: re-exports and `__all__`.
- `test_entry_validation.py`, parameterised, each refusal asserting `field` and `rule` of the error:
  - TC-03 (append part, through `build_entry`): a decimal in `attrs` and in `duration_ms`, a list in `attrs`, an out-of-range integer in `attrs`, `seq` and `duration_ms`, a non-ASCII key in `attrs` are refused.
  - TC-04: an action outside the list (also `LLM.CALL`, `llm.call ` with a space, `llm.call\n`), an unknown `status` (`OK`, `failed`, empty), an `actor` not in `type:identifier` form (no colon, two colons, empty part, space, accent, `type` in upper case), a malformed `trace_id` and `span_id` (31 and 33 characters, upper case, `g`, trailing newline, all zeros) are refused. Also a malformed `parent_span_id`.
  - TC-05: an `attrs` key outside the allow-list (`name`, `Tool`, `tool ` with a space) is refused; a text value with a space, an upper-case letter, an accent, 65 characters, empty, or a trailing newline is refused.
  - TC-06: `status` `error` and `denied` without `error_code` refused; `status` `ok` with `error_code` refused; `error_code` in lower case, with a space, empty, 65 characters refused; 64 accepted.
  - TC-26: an identifier of 64 characters accepted, 65 refused (in `attrs`, in `error_code`, in the identifier part of `actor`); `seq` and `duration_ms` at 2^53 - 1 accepted, at 2^53 refused; `seq` 0 refused; `duration_ms` -1 refused; `attrs` ints at +-(2^53 - 1) accepted, beyond refused; `True` and `False` refused for `format_version`, `seq` and `duration_ms` (Python trap: `bool` is an `int`); the reverse as decided in V-2.
  - Other extreme cases: every text field with a trailing `\n` refused; non-ASCII digits (`"١"`) refused in `ts` and ids; `ts` with an impossible date, second 60, no milliseconds, `+00:00` instead of `Z`, lower-case `z` refused; `prev_hash` genesis with `seq` 2 refused, non-genesis with `seq` 1 refused, upper-case hex refused; `attrs` `None`, a list, a dict subclass refused; `attrs` empty accepted; a valid entry for each of the 21 actions and each status accepted.
  - Errors never echo the value: for each field, a refused value carrying a sentinel (`sentinel-not-personal`), also as an `attrs` key outside the allow-list, and `str(exc)`, `repr(exc)` and `exc.args` do not contain it; `__cause__ is None` and `__suppress_context__ is True`.
  - `Entry` is immutable: assigning a field and changing `attrs` after `build_entry` both fail; mutating the dict passed to `build_entry` after the call does not change the entry or its hash.
  - `Entry` built directly: with a wrong `entry_hash` refused (rule `mismatch`); with an invalid field refused; with the right hash accepted.
  - `format_ts`: a naive datetime refused, and one with a `tzinfo` whose `utcoffset()` is `None`; a non-UTC aware datetime converted; microseconds truncated, not rounded; years 1 and 9999 formatted with 4 digits and accepted by the `ts` validator.
- `test_entry_hash.py` (with ST2, since the hash is in ST2):
  - B2: `entry_hash` excludes itself and includes `prev_hash`: changing each of the 13 hashed fields one at a time (parameterised over `HASHED_FIELDS`) changes the hash; passing `entry_hash` in the fields, a missing field or an extra field raises exactly `CanonicalFormError` rule `field_set`.
  - `null` fields are present in the canonical form (`"error_code":null`), not omitted: an entry with `error_code` `None` and one without the key cannot share a hash.
  - `compute_entry_hash` accepts a semantically invalid but canonical row (for example `status` `"tampered"`) and returns a hash: s04 needs it.
  - Error contract for s04, parameterised: each forbidden value in `attrs` of a row (float, list, non-ASCII key, integer out of range, lone surrogate, self-referencing dict) raises exactly `CanonicalFormError`, never another exception type.
  - Round trip, the exact path of s04: `compute_entry_hash(entry.hashed_fields()) == entry.entry_hash`, and the same hash from a plain dict built like a row read from the database (`attrs` a plain `dict`).
- How a bug would show: a refusal test that passes an invalid value through fails, each rule checked by mutation (see "Mutation checks"). Silent-pass risk, the main one of s02: a value accepted that should be refused (`$` instead of `fullmatch`, `isinstance` instead of `type is`, `\d`); each of these traps has its own test.

### ST3 - Cross-platform determinism tests (Critical, impl-critique)

Critical: tests that prove an integrity property. TC-01 is the proof that the same entry gives the same hash on Linux and macOS; a test here that passes without testing its conditions would hide a platform-dependent hash. ST3 adds tests only, no library code.

- `test_determinism.py`:
  - TC-01, golden vectors: three entries written as literals in the test (seq 1 with genesis `prev_hash` and nulls; seq 2 chained to the first, with every `attrs` key and value type; one with `status` `denied`), each with its expected canonical bytes, written by hand as hex from the RFC rules, and its expected `entry_hash`. The expected hashes are computed once outside Python from the hex, with `printf '%s' '<hex>' | xxd -r -p | shasum -a 256` (no shell escape can alter the bytes), and the command is written in the test docstring. Comment: these values are format 1; changing them breaks the verification of existing logs.
  - TC-01, every run: the hashes of the golden entries are computed in two fresh interpreters started with `sys.executable -s -P` (never `-I` or `-E`, which make Python ignore `PYTHONHASHSEED` and `PYTHONUTF8`) and an environment built from scratch, with `PYTHONHASHSEED` 0 and 12345 and `attrs` given in two different insertion orders. The child prints, in ASCII only, `sys.flags.hash_randomization`, the seed it received and the results in hex; the test asserts the flags first (proof the environment was applied), then that every result equals the golden values.
  - TC-27, cross-platform: the golden canonical bytes and hash of an object holding accented, emoji and ideogram values, computed in a fresh interpreter started the same way with `-X utf8=0` and `LC_ALL=C`; the child prints `sys.flags.utf8_mode` (asserted 0) and the results in hex, which must equal the literals. Known limit, written in the test: with `LC_ALL` set and `-X utf8=0`, PEP 538 and PEP 540 do not apply (checked during ST3: the child's locale encoding is ASCII), but other environments (Shift JIS, Windows) are not tested; the guarantee rests on the explicit `.encode("utf-8")` of `canonical_bytes`, which does not depend on the locale.
  - The two machines of TC-01 and TC-27 are the CI jobs `tests-linux` (`ubuntu-26.04`) and `macos` (`macos-26`), which run the same literal expectations.
- How a bug would show: a golden test fails on one platform or in one subprocess, or the flags printed by the child do not match. Silent-pass risk: golden values copied from the code under test after a bug, or a subprocess that ignores its environment; mitigated by the hand-written hex, the independent `shasum` computation and the asserted flags.

## Mutation checks

No mutation tool (it would be a dependency, D64). The implementer makes each mutation by hand (one rule removed or weakened, for example `fullmatch` replaced by `match`, `type is` by `isinstance`, one field removed from the hashed set, `-E` added to the subprocess), runs the tests, checks that at least one fails, reverts, and lists every mutation with the failing test in `progress.md`.

## Order

ST1, then ST2, then ST3. After each subtask: lint, format check, type check (`uv run mypy --strict -p jalonia.tracechain` and `uv run mypy --strict scripts`), fast tests, then one commit (Conventional Commits, one line, English, only the text the change needs: no trailer, no co-author line, no tool mention).

Known errors to apply (`.claude/ERRORS.md`): E01, any `git diff`, `cat` or `curl` output sent to a file or another tool runs as `rtk proxy <command>` (this includes the U+2014 search and the `shasum` computation of the golden vectors); E02, in the parameterised test files, insertions are anchored on the first decorator or on a blank line, never on the `def` line of a decorated function.

## Notes for s03, s04 and s05 (no action in s02)

- s03: the hash covers the `ts` text and the types of `attrs`. s03 must store `ts` as text (or rebuild it exactly with `format_ts`) and read `attrs` back with its original types (jsonb keeps integer and boolean apart; a cast would change the hash). s03 maps `attrs=None` to `{}` before `build_entry` (R5).
- s04: `compute_entry_hash` raises only `CanonicalFormError` on a row it cannot hash; that row is tampered.
- s03 (security review, minor 1): an `Entry` is valid at construction only; code in the same process can still change it (`object.__setattr__`, the dict behind `attrs`). `append` never accepts an `Entry` from its caller: it inserts the values of the `build_entry` made in the same call.
- s05 (security review, minor 2): a refused value stays in the local variables of the traceback frames (the caller's frame already holds it). The threat model and the README state this limit and advise turning off local-variable capture (error-tracking SDKs, `capture_locals`, `pytest -l`) around `append`.

## Test case mapping

| Test case | Subtask | Test |
| --- | --- | --- |
| TC-01 | ST2, ST3 | `test_determinism.py` (golden vectors, subprocesses with two hash seeds), green in `tests-linux` and `macos`; `test_entry_hash.py` (every field in the hash) |
| TC-02 | ST1 | `test_canonical.py`, RFC 8785 vectors |
| TC-03 | ST1, ST2 | `test_canonical.py` (canonical refusals), `test_entry_validation.py` (refusals through `build_entry`) |
| TC-04 | ST2 | `test_entry_validation.py` |
| TC-05 | ST2 | `test_entry_validation.py` |
| TC-06 | ST2 | `test_entry_validation.py` |
| TC-26 | ST1, ST2 | `test_canonical.py` (integer bounds), `test_entry_validation.py` (identifier and integer bounds, bool trap) |
| TC-27 | ST1, ST3 | `test_canonical.py` (expected bytes), `test_determinism.py` (fresh interpreter, `LC_ALL=C`), green in `tests-linux` and `macos` |

"On append" in TC-03 to TC-06 is read as "through `build_entry`", the function s03's `append` calls before any database access; s03 adds the test that a refused append writes no row (TC-11).

## Questions for Victor (functional choices)

- **V-1 Grammar of `actor`.** The contract gives `type:identifier` and the examples `agent:support`, `user:U-0042` (upper case in the identifier). Proposed: `type` is `[a-z][a-z0-9_-]{0,31}`, open list; `identifier` is `[A-Za-z0-9._-]{1,64}`; exactly one colon. Alternative: a closed list of types (for example `agent`, `user`, `service`). Recommendation: the proposed open grammar, since the contract names no list; a closed list can come with format 2. To know: allowing upper case in the identifier (needed by the example `user:U-0042`) also lets `user:JeanDupont` through, which D87 prevents in `attrs`. A lower-case-only identifier would block it but contradicts the contract's example; either way, the library cannot tell a pseudonym from a name (B4), and the documentation (s05) says that `actor` holds a pseudonym only.
- **V-2 TC-26 "the reverse" (an integer refused where a boolean is expected).** No B1 field expects a boolean, and B4 lets any `attrs` key hold an integer, a boolean or an identifier. Proposed: no per-key type in V1 (B4 as written); "the reverse" is tested where it applies: `1` and `True` (and `0` and `False`) give different canonical forms and different hashes, so one can never pass for the other. Alternative: per-key types (for example `count` integer 0 or more, `step` integer or identifier), which adds rules to format 1.
- **V-3 W3C ids.** W3C Trace Context makes all-zero `trace_id` and `span_id` invalid. Proposed: refused, also for `parent_span_id`, which is also required in lower case (the contract says "16 hexadecimal characters" without "lowercase" for it). Not checked: `parent_span_id` equal to `span_id` (trace structure, left to later). Recommendation: as proposed.
- **V-4 Security review.** Proposed: yes (see below).

## Security review: yes (approved, V-4)

Reason: s02 defines what the hash covers and how it is computed; a canonicalisation or hashing bug breaks the integrity proof that V1 exists for (D58). Validation is the only barrier against personal data in the log (D73, D87), and its input comes from callers that may be compromised (rule 4).

## Before the PR

Slow tests, audit and licence check; `rtk proxy git diff develop...` searched for U+2014 and secrets (E01); code-reviewer, then security-reviewer if V-4 is approved. Then `docs/specs/README.md` and `progress.md` updated, PR opened with start and end times, Victor's time line, test mapping, reviewer verdicts, `docs/deferred.md` additions, and the points of `review.md`.

## Plan review

plan-reviewer verdict: VALIDÉ AVEC RÉSERVES. All reserves taken into this version: subprocesses started with `-s -P` and their flags asserted, instead of `-I`, which ignored `PYTHONHASHSEED` and `PYTHONUTF8` (E-1); hash moved into ST2 so each subtask is a green commit (M-1); direct `Entry(...)` revalidated and its hash checked (M-2); `compute_entry_hash` raises only `CanonicalFormError` (M-3); no refused `attrs` key in errors and `from None` everywhere (M-4); round trip `Entry` to hash tested (M-5); manual mutations listed in `progress.md` (M-6); `format_ts` without `strftime`, copy before validation, hand-written golden hex with `xxd -r -p`, U+2028 and U+2029, notes for s03 and s04, E01 and E02 (minor points). The reviewer confirmed V-1 to V-3 as functional choices and added the point now in V-1 (upper case in the identifier).
