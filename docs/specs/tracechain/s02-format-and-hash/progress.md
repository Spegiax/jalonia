# tracechain V1 - s02 Format and hash - progress

Plan: `plan.md` (approved by Victor on 2026-12-24). Branch: `feature/tracechain-s02-format-and-hash`.
Task start (UTC): 2026-12-24T10:48:55Z. PR opened (UTC): 2026-12-24T11:40:30Z.

| Subtask | Level | Status | Commit |
| --- | --- | --- | --- |
| ST1 - Canonical form | Critical | Done | f6b11e5 |
| ST2 - Entry model, validation and hash | Critical | Done | 0c92cfd |
| ST3 - Cross-platform determinism tests | Critical | Done | 8d4b95b |
| Review fixes (code review minors 1 and 2, security review minor 1) | Critical | Done | 01cdd5b |
| Before the PR: slow tests, audit, licence check (local: pass); code-reviewer (ready for PR) and security-reviewer (safe for PR), one round, minor points fixed in 01cdd5b or recorded in `review.md` and `plan.md` | - | Done | - |

## Mutation checks

One line per mutation: subtask, mutation made by hand, test that failed.

- ST1, `type(value) is int` replaced by `isinstance(value, int)` tested before `bool`: `test_forbidden_types_refused[<_Color.RED: 1>]` fails.
- ST1, `isinstance(value, int)` after the `bool` test: `test_forbidden_types_refused[<_Color.RED: 1>]` fails.
- ST1, `isinstance(value, str)`: `test_forbidden_types_refused[<_StrEnum.A: 'a'>]` fails.
- ST1, `isinstance(value, dict)`: `test_forbidden_types_refused[{}]` (dict subclass) fails.
- ST1, `isinstance(key, str)` for keys: `test_non_str_keys_refused['a']` (str subclass key) fails.
- ST1, key type check removed: `test_non_str_keys_refused[1]` fails.
- ST1, ASCII key check removed: `test_non_ascii_keys_refused['\u20ac']` fails.
- ST1, lone surrogate check removed: `test_lone_surrogate_refused['\ud800']` fails.
- ST1, surrogate range narrowed to U+D800 to U+DBFF: `test_lone_surrogate_refused['\udfff']` fails.
- ST1, depth limit raised (`>=` replaced by `>`): `test_depth_33_refused` fails.
- ST1, depth limit lowered to 31: `test_depth_32_accepted` fails.
- ST1, depth check removed: `test_depth_33_refused` fails (and the self-referencing dict raises `RecursionError`).
- ST1, integer range check removed: `test_integers_out_of_range_refused[9007199254740992]` fails.
- ST1, `MAX_SAFE_INTEGER = 2**53`: `test_max_safe_integer_value` fails.
- ST1, lower bound of the integer range removed: `test_integers_out_of_range_refused[-9007199254740992]` fails.
- ST1, final `type` refusal replaced by accepting the value: `test_forbidden_types_refused[1.0]` fails.
- ST1, `sort_keys=False`: `test_rfc_3_2_2_1_literals_as_object_members` fails.
- ST1, `ensure_ascii=True`: `test_rfc_3_2_2_string_sample` fails.
- ST1, default separators (whitespace emitted): `test_rfc_3_2_4_string_member_byte_for_byte` fails.
- ST1, UTF-16 encoding instead of UTF-8: `test_rfc_3_2_2_string_sample` fails.
- ST1, every `from None` removed: `test_error_never_contains_the_value[key_ascii]` fails.
- ST1, the refused key added to the message: `test_non_ascii_keys_refused['\u20ac']` fails.
- ST1, `rule` attribute always `type`: `test_integers_out_of_range_refused[9007199254740992]` fails.
- ST1, equivalent mutants (no test can fail, listed so the claim stays verifiable): `bool` and `int` tests swapped while both stay exact (`type(True) is int` is false, so the order only matters with `isinstance`, which is killed above); `allow_nan=True` (every float is refused before `json.dumps`); `json.dumps` on the input instead of the checked copy (same content when no other thread changes the input during the call).
- ST2, `pattern.fullmatch` replaced by `match` in the text checks: `test_entry_validation.py::test_trace_id_refused[4bf92f3577b34da6a3ce929d0e0e4736a-format]` fails.
- ST2, `fullmatch` replaced by `match` for `ts`: `test_entry_validation.py::test_ts_refused[2026-12-24T10:48:55.123Z\n-format]` fails.
- ST2, `fullmatch` replaced by `match` for `attrs` text values: `test_entry_validation.py::test_attrs_value_refused[a b-format]` fails.
- ST2, `type(value) is int` replaced by `isinstance` for `seq` and `duration_ms`: `test_entry_validation.py::test_seq_refused[True-type]` fails.
- ST2, `isinstance` for `format_version`: `test_entry_validation.py::test_format_version_refused[True-type]` fails.
- ST2, `isinstance(value, str)` in the text checks: `test_entry_validation.py::test_trace_id_refused[4bf92f3577b34da6a3ce929d0e0e4736-type]` (str subclass) fails.
- ST2, `isinstance(value, str)` for `action` and `status`: `test_entry_validation.py::test_action_refused[llm.call-type]` (str subclass) fails.
- ST2, closed-list type check widened to `str`, `int` or `None`: `test_entry_validation.py::test_action_refused[None-type]` fails.
- ST2, `isinstance(value, str)` for `ts`: `test_entry_validation.py::test_ts_refused[2026-12-24T10:48:55.123Z-type]` (str subclass) fails.
- ST2, `isinstance(value, dict)` for `attrs`: `test_entry_validation.py::test_attrs_container_refused[value5]` (dict subclass) fails.
- ST2, `isinstance(item, int)` for `attrs` values: `test_entry_validation.py::test_attrs_value_refused[1-type]` (`IntEnum`) fails.
- ST2, `isinstance(item, str)` for `attrs` values: `test_entry_validation.py::test_attrs_value_refused[abc-type0]` (str subclass) fails.
- ST2, `attrs` key type check removed: `test_entry_validation.py::test_attrs_key_type_refused[1]` fails.
- ST2, `isinstance(key, str)` for `attrs` keys: `test_entry_validation.py::test_attrs_key_type_refused[tool]` (str subclass key) fails.
- ST2, `attrs` allow-list check removed: `test_entry_validation.py::test_attrs_key_not_allowed[name]` fails.
- ST2, `[0-9]` replaced by `\d` and `re.ASCII` dropped in the `ts` pattern: `test_entry_validation.py::test_ts_refused[2026-12-24T10:48:55.12\u0661Z-format]` fails.
- ST2, real date check of `ts` removed: `test_entry_validation.py::test_ts_refused[2026-02-30T00:00:00.000Z-date]` fails.
- ST2, `all_zero` check removed: `test_entry_validation.py::test_trace_id_refused[00000000000000000000000000000000-all_zero]` fails.
- ST2, `parent_span_id` check skipped: `test_entry_validation.py::test_parent_span_id_refused[1-type]` fails.
- ST2, `parent_span_id` checked for format only (no `all_zero`): `test_entry_validation.py::test_parent_span_id_refused[0000000000000000-all_zero]` fails.
- ST2, `actor` type part widened to `{0,32}`: `test_entry_validation.py::test_actor_refused[abbb...b:x-format]` (33 characters) fails.
- ST2, `actor` identifier widened to `{1,65}`: `test_entry_validation.py::test_actor_refused[agent:aaa...a-format]` (65 characters) fails.
- ST2, colon allowed in the `actor` identifier: `test_entry_validation.py::test_actor_refused[agent:sup:port-format]` fails.
- ST2, upper case allowed in the `actor` type part: `test_entry_validation.py::test_actor_refused[Agent:support-format]` fails.
- ST2, `error_code` rule `required` removed: `test_entry_validation.py::test_error_code_refused[error-None-required]` fails.
- ST2, `error_code` rule `forbidden` removed: `test_entry_validation.py::test_error_code_refused[ok-TIMEOUT-forbidden]` fails.
- ST2, `error_code` format check skipped: `test_entry_validation.py::test_error_code_refused[error-timeout-format]` fails.
- ST2, `error_code` widened to `{1,65}`: `test_entry_validation.py::test_error_code_refused[error-AAA...A-format]` (65 characters) fails.
- ST2, lower case allowed in `error_code`: `test_entry_validation.py::test_error_code_refused[error-timeout-format]` fails.
- ST2, `duration_ms` minimum lowered to -1: `test_entry_validation.py::test_duration_ms_refused[-1-range]` fails.
- ST2, `seq` minimum lowered to 0: `test_entry_validation.py::test_seq_refused[0-range]` fails.
- ST2, `seq` and `duration_ms` maximum raised to 2^53: `test_entry_validation.py::test_seq_refused[9007199254740992-range]` fails.
- ST2, `attrs` integer range check removed: `test_entry_validation.py::test_attrs_value_refused[9007199254740992-range]` fails.
- ST2, `attrs` lower integer bound removed: `test_entry_validation.py::test_attrs_value_refused[-9007199254740992-range]` fails.
- ST2, `attrs` text widened to `{1,65}`: `test_entry_validation.py::test_attrs_value_refused[aaa...a-format]` (65 characters) fails.
- ST2, space allowed in `attrs` text: `test_entry_validation.py::test_attrs_value_refused[a b-format]` fails.
- ST2, `attrs` value of any other type accepted: `test_entry_validation.py::test_attrs_value_refused[1.0-type]` fails.
- ST2, `format_version` value check removed: `test_entry_validation.py::test_format_version_refused[0-value]` fails.
- ST2, `genesis` rule removed: `test_entry_validation.py::test_prev_hash_refused[2-sha256:000...0-genesis]` fails.
- ST2, `genesis` rule reduced to "seq 1 needs genesis": `test_entry_validation.py::test_prev_hash_refused[2-sha256:000...0-genesis]` fails.
- ST2, `genesis` rule reduced to "genesis needs seq 1": `test_entry_validation.py::test_prev_hash_refused[1-sha256:abab...ab-genesis]` fails.
- ST2, upper-case hex allowed in `prev_hash`: `test_entry_validation.py::test_prev_hash_refused[2-sha256:ABAB...AB-format]` fails.
- ST2, `prev_hash` dropped from `HASHED_FIELDS`: `test_entry_validation.py::test_valid_entry_accepted` (and `test_entry_hash.py::test_hashed_fields_are_the_13_b1_fields_in_order`) fails.
- ST2, `ts` dropped from `HASHED_FIELDS`: `test_entry_validation.py::test_valid_entry_accepted` fails.
- ST2, `__post_init__` hash check removed: `test_entry_validation.py::test_direct_entry_error_never_contains_the_hash` (and `test_direct_entry_with_wrong_hash_refused`) fails.
- ST2, `__post_init__` validation removed: `test_entry_validation.py::test_direct_entry_with_invalid_field_refused` fails.
- ST2, `__post_init__` `entry_hash` type check removed: `test_entry_validation.py::test_direct_entry_hash_type_refused[None]` fails.
- ST2, every `from None` removed: `test_entry_validation.py::test_format_version_refused[True-type]` (`__suppress_context__`) fails.
- ST2, copy of `attrs` dropped: `test_entry_validation.py::test_caller_dict_changed_after_build_does_not_change_entry` fails.
- ST2, `MappingProxyType` dropped (plain dict stored): `test_entry_validation.py::test_entry_attrs_cannot_be_changed` fails.
- ST2, `hashed_fields` returns the read-only view instead of a plain dict: `test_entry_validation.py::test_valid_entry_accepted` fails.
- ST2, `field_set` check removed from `compute_entry_hash`: `test_entry_hash.py::test_entry_hash_in_fields_refused` fails.
- ST2, `field_set` check reduced to "all required fields present": `test_entry_hash.py::test_entry_hash_in_fields_refused` fails.
- ST2, exact `dict` check removed from `compute_entry_hash`: `test_entry_hash.py::test_fields_not_a_dict_refused[None]` fails.
- ST2, key type check removed from `compute_entry_hash`: `test_entry_hash.py::test_non_str_field_name_refused[1]` fails.
- ST2, `format_ts` `utcoffset` check removed: `test_entry_validation.py::test_format_ts_naive_refused` fails.
- ST2, `isinstance` in `format_ts`: `test_entry_validation.py::test_format_ts_type_refused[value4]` (datetime subclass) fails.
- ST2, conversion to UTC removed from `format_ts`: `test_entry_validation.py::test_format_ts_out_of_range_after_conversion_refused` fails.
- ST2, `OverflowError` not caught in `format_ts`: `test_entry_validation.py::test_format_ts_out_of_range_after_conversion_refused` fails.
- ST2, `format_ts` rounds instead of truncating: `test_entry_validation.py::test_format_ts[moment3-2026-12-24T10:48:55.001Z]` fails.
- ST2, `format_ts` year without 4-digit padding: `test_entry_validation.py::test_format_ts[moment8-0001-01-01T00:00:00.000Z]` fails.
- ST2, `EntryValidationError.__reduce__` removed: `test_entry_validation.py::test_error_survives_pickling` fails.
- ST2, one action dropped from `ACTIONS`: `test_entry_validation.py::test_constants` fails.
- ST2, status `failed` added to `STATUSES`: `test_entry_validation.py::test_constants` fails.
- ST2, key `name` added to `ATTRS_KEYS`: `test_entry_validation.py::test_constants` fails.
- ST2, refused text added to the reported field: `test_entry_validation.py::test_trace_id_refused[4bf92f3577b34da6a3ce929d0e0e473-format]` fails.
- ST2, refused `attrs` key reported as `attrs.<key>`: `test_entry_validation.py::test_attrs_key_not_allowed[name]` fails.
- ST2, equivalent mutant (no test can fail, listed so the claim stays verifiable): `[0-9]` replaced by `\d` with `re.ASCII` kept (under `re.ASCII`, `\d` is `[0-9]`; the flag is the second barrier, killed above).
- ST3, `-E` added to `CHILD_FLAGS`: `test_determinism.py::test_golden_hashes_in_fresh_interpreters[0-0]` (and `[12345-1]`, `test_non_ascii_golden_bytes_in_c_locale`, on `ignore_environment=0`) fails.
- ST3, `-I` added to `CHILD_FLAGS`: `test_determinism.py::test_golden_hashes_in_fresh_interpreters[12345-1]` (and `[0-0]`, `test_non_ascii_golden_bytes_in_c_locale`, on `isolated=0`) fails.
- ST3, `prev_hash` dropped from `HASHED_FIELDS` in `_entry.py`: `test_determinism.py::test_golden_entry_hash[seq1-genesis-nulls]` (and every golden test that builds an entry, in process and in the children) fails.
- ST3, `sort_keys=False` in `_canonical.py`: `test_determinism.py::test_golden_canonical_bytes[seq1-genesis-nulls]` (and every golden entry test) fails.
- ST3, `ensure_ascii=True` in `_canonical.py`: `test_determinism.py::test_non_ascii_golden_bytes` (and `test_non_ascii_golden_bytes_in_c_locale`) fails.
- ST3, one nibble of `ENTRY_2_CANONICAL_HEX` changed: `test_determinism.py::test_golden_literals_are_consistent[seq2-every-attrs-type]` (and `test_golden_canonical_bytes[seq2-every-attrs-type]`, both subprocess tests) fails.
- ST3, one nibble of `ENTRY_3_HASH` changed: `test_determinism.py::test_golden_literals_are_consistent[seq3-denied]` (and `test_golden_entry_hash[seq3-denied]`, both subprocess tests) fails.
- ST3, one nibble of `NON_ASCII_CANONICAL_HEX` changed: `test_determinism.py::test_non_ascii_golden_literals_are_consistent` (and both other TC-27 tests) fails.
- ST3, child seed always `0`: `test_determinism.py::test_golden_hashes_in_fresh_interpreters[12345-1]` fails.
- ST3, child seed unset: `test_determinism.py::test_golden_hashes_in_fresh_interpreters[0-0]` (and `[12345-1]`) fails.
- ST3, `-X utf8=0` dropped from the TC-27 child: `test_determinism.py::test_non_ascii_golden_bytes_in_c_locale` (on `utf8_mode=0`) fails.
- ST3, `LC_ALL` dropped from the TC-27 child environment: `test_determinism.py::test_non_ascii_golden_bytes_in_c_locale` fails.
- ST3, reversed `attrs` entries replaced by the written order in the child input: `test_determinism.py::test_golden_hashes_in_fresh_interpreters[0-0]` (and `[12345-1]`) fails.
- ST3, child echoes a sorted `attrs` order instead of the one received: `test_determinism.py::test_golden_hashes_in_fresh_interpreters[0-0]` (and `[12345-1]`) fails.
- ST3, `_with_reversed_attrs` keeps the written order: `test_determinism.py::test_reversed_attrs_order_differs` (and both subprocess tests) fails.
- ST3, equivalent mutant (no test can fail, listed so the claim stays verifiable): `PYTHONUTF8=1` added to the TC-27 child environment (`-X utf8=0` on the command line prevails over `PYTHONUTF8`, so the child runs the same).

Statuses: To do, In progress, Done.
- Review fix, `try` around `moment.utcoffset()` in `format_ts` removed: `test_entry_validation.py::test_format_ts_faulty_tzinfo_refused[zone0]`, `[zone1]` and `[zone2]` fail.
