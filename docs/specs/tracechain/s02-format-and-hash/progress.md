# tracechain V1 - s02 Format and hash - progress

Plan: `plan.md` (approved by Victor on 2026-12-24). Branch: `feature/tracechain-s02-format-and-hash`.
Task start (UTC): 2026-12-24T10:48:55Z.

| Subtask | Level | Status | Commit |
| --- | --- | --- | --- |
| ST1 - Canonical form | Critical | Done | - |
| ST2 - Entry model, validation and hash | Critical | To do | - |
| ST3 - Cross-platform determinism tests | Critical | To do | - |
| Before the PR: slow tests, audit, licence check, code-reviewer, security-reviewer | - | To do | - |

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

Statuses: To do, In progress, Done.
