# tracechain V1 - s02 Format and hash - choices made by the orchestration (D95)

One line per point: what was chosen, why, how to undo.

| # | Chosen | Why | How to undo |
| --- | --- | --- | --- |
| R1 | Code in private modules `_canonical.py` and `_entry.py`, public names re-exported by `jalonia.tracechain` | One public surface for s03, s04 and users; internals free to move | Rename the modules; the public names stay |
| R2 | Error messages name the field and the rule, never the refused value | A refused value may be personal data (D73) and callers often log exceptions | Add the value to the message in `EntryValidationError` |
| R3 | Text rules use `re.fullmatch` with ASCII classes; type checks are exact (`type(x) is ...`) | `$` accepts a trailing newline, `\d` accepts non-ASCII digits, `isinstance` accepts `bool` as `int` and subclasses with custom serialisation: all would let an invalid value through silently | Relax the checks in `_entry.py` and `_canonical.py` |
| R4 | `prev_hash` equal to the genesis value if and only if `seq` is 1 | Direct reading of B1; a later entry pointing to the genesis value can only be an error or a forgery | Drop the "only if" half of the check |
| R5 | `build_entry` requires `attrs` as a `dict`; mapping `None` to `{}` is left to s03's `append` (B5 default) | Validation never fixes a value silently (rule 3); the default belongs to the API that declares it | Accept `None` in `build_entry` |
| R6 | First failure raised, fields checked in B1 order | Deterministic errors, simple tests | Collect all failures in one error |
| R7 | `compute_entry_hash` checks canonical types only, not B1 rules | s04 must recompute the hash of a tampered row and report `HASH_MISMATCH`, not crash on validation | Call the validation inside it (s04 would then need its own path) |
| R8 | Canonical form refuses nesting deeper than 32 objects | Format 1 needs 2 levels; deep input must give an explicit error, never `RecursionError` | Change the constant |
| R9 | `format_ts` included in s02 | The `ts` text is part of format 1 (B1); s03 only calls it | Move it to s03 |
| R10 | No Unicode normalisation in the canonical form | JCS does not normalise; normalising would be a silent change of the data | None needed: normalising would be a format change |
| R11 | No CI change: s02 tests carry no `db` or `slow` marker, so they run in `tests-linux` and `macos` | Those two jobs are the "two machines" of TC-01 and TC-27 | Add a dedicated job |
| R12 | `ts` strict: real calendar date required, second 60 refused | B1 asks for ISO 8601 UTC; a leap second or an impossible date can only come from a bug or a forgery | Relax the `ts` check |
| R13 | Lower-case hexadecimal required in `prev_hash` | `entry_hash` is always written in lower case, so any other `prev_hash` cannot match a real entry | Accept upper case |
| R14 | A direct `Entry(...)` call revalidates every field and recomputes the hash, refused if the given hash differs | Rule 4: a caller cannot hand s03 an entry with a forged hash (plan review M-2) | Remove the `__post_init__` check |
| R15 | `compute_entry_hash` raises only `CanonicalFormError`, including for a wrong field set | s04 must tell a tampered row (anomaly, exit 1) from an execution error (exit 2) (plan review M-3) | Let other exception types through |
| R16 | Determinism subprocesses started with `-s -P` and an environment built from scratch, flags printed and asserted | `-I` and `-E` ignore `PYTHONHASHSEED` and `PYTHONUTF8`, so the test would pass without testing (plan review E-1) | Change the flags in `test_determinism.py` |
| R17 | Mutation checks made by hand and listed in `progress.md` | A mutation tool would be a dependency (D64); the list makes the claim verifiable | Drop the list |
| R18 | `canonical_bytes` serialises a checked copy of the input, never the input itself | Another thread changing the input after the check cannot slip a refused value into the output | Pass the input to `json.dumps` |
| R19 | Lone surrogates found with a regex, not by catching `UnicodeEncodeError` | A caught `UnicodeEncodeError` holds the whole string and stays in `__context__` (D73) | Go back to `encode` in a `try` |
| R20 | Every `raise` of `CanonicalFormError` uses `from None`, also outside an `except` | Uniform rule, tested by `__suppress_context__` | Remove it outside `except` blocks |
| R21 | Depth counted in objects: the top-level object is at depth 1, a lone scalar at 0; `MAX_DEPTH` not re-exported | Most direct reading of "deeper than 32 objects"; not in the planned public API | Change the comparison or export it |
| R22 | `CanonicalFormError.__reduce__` keeps `rule` through pickling | Without it, unpickling puts the message in `rule` | Remove the method and its test |
| R23 | A dict changed by another thread during the walk raises Python's `RuntimeError`, not `CanonicalFormError` | Caller bug, not an input to hash; rows read by s04 are never shared | Catch `RuntimeError` in `canonical_bytes` |
| R24 | Extra rule names: `value` (format_version not 1), `date` (well-formed but impossible `ts`), `key_type` and `key_not_allowed` (attrs), `timezone` and `range` (`format_ts`) | One stable name per refusal, documented in the `_entry.py` docstring | Rename in `_entry.py` and the tests |
| R25 | `format_ts` raises `EntryValidationError` (field `ts`) and requires an exact `datetime` | Explicit refusal, same exact-type rule as R3 | Use `isinstance` or another error type |
| R26 | With `status` `ok`, any non-`None` `error_code` is refused as `forbidden` before its type or format is checked | The presence alone breaks B1 | Reorder `_check_error_code` |
| R27 | `compute_entry_hash` requires an exact `dict` (rule `type`) and checks key types before the field set | Deny by default; no foreign `__hash__` runs; only `CanonicalFormError` escapes. s04 builds a plain dict per row | Convert with `dict(fields)` |
| R28 | A direct `Entry(...)` requires an exact `dict` for `attrs`, so `dataclasses.replace(entry)` needs `attrs=dict(entry.attrs)` | No arbitrary mapping accepted; tested | Accept `MappingProxyType` in `_validated_fields` |
| R29 | `build_entry` validates twice (its own copy, then `Entry.__post_init__`) | One validation path for both entry points; the "no copy" mutation is caught | Let `build_entry` rely on `Entry` alone |
| R30 | The first refused `attrs` key follows insertion order | Deterministic (R6) | Sort the keys before checking |
| R31 | `Entry` is not hashable (`MappingProxyType`) and not picklable; equality works | Not needed by the plan; s03 and s04 use `hashed_fields()` | Add `__hash__` and `__reduce__` when a spec needs them |
| R32 | TC-27 limit reworded: with `LC_ALL=C` and `-X utf8=0` the locale is not coerced (measured), and the test asserts the child's locale encoding is not UTF-8 | The plan's sentence (C locale coerced) was wrong for this setup; the extra assertion proves the condition | Restore the plan's sentence and drop the `locale_encoding` assertion |
| R33 | Children also print `ignore_environment` and `isolated` (asserted 0), stderr must be empty, and the child echoes the `attrs` key order it received | Without the echo, dropping the reversed order went unnoticed (mutation survived) | Remove these assertions |
| R34 | Data sent to the child as ASCII JSON on stdin; entry 3 also chained to entry 2; child env holds only `PYTHONHASHSEED` (or `LC_ALL=C`), no `PATH` or `PYTHONPATH` | Keeps order and types; the venv finds the package through its editable `.pth` (checked with `env -i`) | Change `test_determinism.py` |
| R35 | Golden canonical JSON written by hand, converted to hex with `xxd -p`, hashes computed with `shasum -a 256` and checked again with `openssl dgst -sha256` | Two tools outside Python, independent of the code under test | None needed |
| R36 | `format_ts` reads `utcoffset()` once, inside a `try`, and converts with that offset instead of `astimezone(UTC)`; any failure of a caller's `tzinfo` becomes `EntryValidationError` field `ts` rule `timezone` | Code review minor 2: other exception types escaped, one with the offset in its message; `astimezone` calls `utcoffset()` again and a `tzinfo` answering `None` the second time would silently use the local zone | Restore `astimezone(UTC)` in the same `try` |
| R37 | `compute_entry_hash` annotated `dict[str, object]`, run-time check kept | Code review minor 1: the annotation now matches R27 | Annotate `Mapping` again |
| R38 | Not changed after the review: the 13 field names written by hand in four places of `_entry.py` | Guarded by `test_hashed_fields_are_the_13_b1_fields_in_order` and the mutation checks; not a defect | Generate `hashed_fields` from `HASHED_FIELDS` |
| R39 | Decided by Victor (D99): `docs/technical-decisions.md` stays in French, as before this branch (D96 to D98 follow it) | Victor's decision on 2026-12-24; no translation of the decision history | Revoke D99 and translate the file |
