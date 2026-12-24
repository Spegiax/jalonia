"""Validation of entries of format 1 (contract B1, B3, B4; spec s02: TC-03 append
part, TC-04, TC-05, TC-06, TC-26).

"On append" is read as "through ``build_entry``", the function s03's ``append`` calls
before any database access (plan, test case mapping). Every refusal asserts the exact
error type, its ``field`` and its ``rule``. All values are fictional.
"""

import dataclasses
import enum
import pickle
from collections import OrderedDict
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from decimal import Decimal
from types import MappingProxyType
from typing import Any

import pytest
from jalonia.tracechain import (
    ACTIONS,
    ATTRS_KEYS,
    FORMAT_VERSION,
    GENESIS_PREV_HASH,
    MAX_SAFE_INTEGER,
    STATUSES,
    Entry,
    EntryValidationError,
    build_entry,
    canonical_bytes,
    compute_entry_hash,
    format_ts,
)

SENTINEL = "sentinel-not-personal"
OTHER_HASH = "sha256:" + "ab" * 32
ARABIC_ONE = "\u0661"  # ARABIC-INDIC DIGIT ONE: a digit for str.isdigit, not for B1

B3_ACTIONS = (
    "request.received",
    "pii.masked",
    "pii.unmasked",
    "egress.allowed",
    "egress.blocked",
    "llm.call",
    "tool.requested",
    "tool.allowed",
    "tool.denied",
    "injection.suspected",
    "session.tainted",
    "approval.requested",
    "approval.granted",
    "approval.denied",
    "approval.expired",
    "action.deferred",
    "action.cancelled",
    "token.issued",
    "tool.executed",
    "reconciliation.alert",
    "response.sent",
)


class _Str(str):
    __slots__ = ()


class _Dict(dict[str, object]):
    pass


class _IntEnum(enum.IntEnum):
    ONE = 1


def _valid(**overrides: object) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "format_version": 1,
        "seq": 1,
        "ts": "2026-12-24T10:48:55.123Z",
        "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
        "span_id": "00f067aa0ba902b7",
        "parent_span_id": None,
        "actor": "agent:support",
        "action": "llm.call",
        "status": "ok",
        "error_code": None,
        "duration_ms": 42,
        "attrs": {"tool": "search", "step": 2},
        "prev_hash": GENESIS_PREV_HASH,
    }
    fields.update(overrides)
    return fields


def _build(**overrides: object) -> Entry:
    return build_entry(**_valid(**overrides))


def _refused(field: str, rule: str, **overrides: object) -> EntryValidationError:
    with pytest.raises(EntryValidationError) as info:
        _build(**overrides)
    error = info.value
    assert type(error) is EntryValidationError
    assert (error.field, error.rule) == (field, rule)
    assert str(error) == f"entry refused: field {field}, rule {rule}"
    assert error.__cause__ is None
    assert error.__suppress_context__ is True
    return error


# --- Nominal --------------------------------------------------------------------


def test_valid_entry_accepted() -> None:
    entry = _build()
    assert entry.seq == 1
    assert entry.entry_hash == compute_entry_hash(entry.hashed_fields())
    assert dict(entry.attrs) == {"tool": "search", "step": 2}


def test_constants() -> None:
    assert FORMAT_VERSION == 1
    assert GENESIS_PREV_HASH == "sha256:" + "0" * 64
    assert type(ACTIONS) is frozenset
    assert frozenset(B3_ACTIONS) == ACTIONS
    assert len(ACTIONS) == 21
    assert frozenset({"ok", "error", "denied"}) == STATUSES
    assert frozenset({"tool", "step", "count", "reason_code"}) == ATTRS_KEYS


@pytest.mark.parametrize("action", B3_ACTIONS)
def test_every_b3_action_accepted(action: str) -> None:
    assert _build(action=action).action == action


@pytest.mark.parametrize(
    ("status", "error_code"),
    [("ok", None), ("error", "TIMEOUT"), ("denied", "POLICY_DENIED")],
)
def test_every_status_accepted(status: str, error_code: str | None) -> None:
    entry = _build(status=status, error_code=error_code)
    assert (entry.status, entry.error_code) == (status, error_code)


def test_later_entry_accepted() -> None:
    entry = _build(seq=2, prev_hash=OTHER_HASH, parent_span_id="b7ad6b7169203331")
    assert entry.prev_hash == OTHER_HASH


# --- format_version, seq, duration_ms (TC-26, TC-03) ----------------------------


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        (True, "type"),
        (False, "type"),
        (1.0, "type"),
        (Decimal(1), "type"),
        ("1", "type"),
        (None, "type"),
        (_IntEnum.ONE, "type"),
        (0, "value"),
        (2, "value"),
        (-1, "value"),
    ],
)
def test_format_version_refused(value: object, rule: str) -> None:
    _refused("format_version", rule, format_version=value)


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        (True, "type"),
        (False, "type"),
        (1.0, "type"),
        (Decimal(1), "type"),
        ("1", "type"),
        (None, "type"),
        (_IntEnum.ONE, "type"),
        (0, "range"),
        (-1, "range"),
        (2**53, "range"),
        (-(2**53), "range"),
    ],
)
def test_seq_refused(value: object, rule: str) -> None:
    _refused("seq", rule, seq=value, prev_hash=OTHER_HASH)


def test_seq_max_accepted() -> None:
    assert _build(seq=MAX_SAFE_INTEGER, prev_hash=OTHER_HASH).seq == MAX_SAFE_INTEGER


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        (True, "type"),
        (False, "type"),
        (1.0, "type"),
        (Decimal(1), "type"),
        (Decimal("1.5"), "type"),
        ("1", "type"),
        (_IntEnum.ONE, "type"),
        (-1, "range"),
        (2**53, "range"),
    ],
)
def test_duration_ms_refused(value: object, rule: str) -> None:
    _refused("duration_ms", rule, duration_ms=value)


@pytest.mark.parametrize("value", [None, 0, 1, MAX_SAFE_INTEGER])
def test_duration_ms_accepted(value: int | None) -> None:
    assert _build(duration_ms=value).duration_ms == value


# --- ts ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        (None, "type"),
        (1, "type"),
        (_Str("2026-12-24T10:48:55.123Z"), "type"),
        ("2026-12-24T10:48:55.123Z\n", "format"),
        (" 2026-12-24T10:48:55.123Z", "format"),
        ("2026-12-24T10:48:55Z", "format"),
        ("2026-12-24T10:48:55.12Z", "format"),
        ("2026-12-24T10:48:55.1234Z", "format"),
        ("2026-12-24T10:48:55.123+00:00", "format"),
        ("2026-12-24T10:48:55.123z", "format"),
        ("2026-12-24T10:48:55.123", "format"),
        ("2026-12-24 10:48:55.123Z", "format"),
        ("2026-12-24t10:48:55.123Z", "format"),
        (f"2026-12-24T10:48:55.12{ARABIC_ONE}Z", "format"),
        (f"{ARABIC_ONE}026-12-24T10:48:55.123Z", "format"),
        ("", "format"),
        ("2026-02-30T00:00:00.000Z", "date"),
        ("2027-02-29T00:00:00.000Z", "date"),
        ("2026-12-31T23:59:60.000Z", "date"),
        ("2026-13-01T00:00:00.000Z", "date"),
        ("2026-00-01T00:00:00.000Z", "date"),
        ("2026-12-00T00:00:00.000Z", "date"),
        ("2026-12-24T24:00:00.000Z", "date"),
        ("2026-12-24T10:60:00.000Z", "date"),
        ("0000-01-01T00:00:00.000Z", "date"),
    ],
)
def test_ts_refused(value: object, rule: str) -> None:
    _refused("ts", rule, ts=value)


@pytest.mark.parametrize(
    "value",
    [
        "2028-02-29T00:00:00.000Z",
        "0001-01-01T00:00:00.000Z",
        "9999-12-31T23:59:59.999Z",
        "2026-12-31T23:59:59.000Z",
    ],
)
def test_ts_accepted(value: str) -> None:
    assert _build(ts=value).ts == value


# --- trace_id, span_id, parent_span_id (TC-04, D98) -------------------------------


def _id_cases(length: int) -> list[tuple[object, str]]:
    good = ("4bf92f3577b34da6a3ce929d0e0e4736" * 2)[:length]
    return [
        (None if length == 32 else 1, "type"),
        (_Str(good), "type"),
        (good[:-1], "format"),
        (good + "a", "format"),
        (good.upper(), "format"),
        ("g" + good[1:], "format"),
        (good + "\n", "format"),
        (good[:-1] + "\n", "format"),
        (good[:-1] + ARABIC_ONE, "format"),
        ("", "format"),
        ("0" * length, "all_zero"),
    ]


@pytest.mark.parametrize(("value", "rule"), _id_cases(32))
def test_trace_id_refused(value: object, rule: str) -> None:
    _refused("trace_id", rule, trace_id=value)


@pytest.mark.parametrize(("value", "rule"), _id_cases(16))
def test_span_id_refused(value: object, rule: str) -> None:
    _refused("span_id", rule, span_id=value)


@pytest.mark.parametrize(("value", "rule"), _id_cases(16))
def test_parent_span_id_refused(value: object, rule: str) -> None:
    _refused("parent_span_id", rule, parent_span_id=value)


def test_ids_with_some_zeros_accepted() -> None:
    entry = _build(
        trace_id="0" * 31 + "1", span_id="1" + "0" * 15, parent_span_id="0" * 15 + "a"
    )
    assert entry.parent_span_id == "0" * 15 + "a"


# --- actor (TC-04, TC-26, D96) ------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        (None, "type"),
        (1, "type"),
        (_Str("agent:support"), "type"),
        ("agentsupport", "format"),
        ("agent:sup:port", "format"),
        ("agent::support", "format"),
        (":support", "format"),
        ("agent:", "format"),
        (":", "format"),
        ("", "format"),
        ("agent: support", "format"),
        ("agent :support", "format"),
        ("agent:sup port", "format"),
        ("agent:jos\u00e9", "format"),
        ("\u00e9agent:support", "format"),
        ("Agent:support", "format"),
        ("AGENT:support", "format"),
        ("1agent:support", "format"),
        ("_agent:support", "format"),
        ("agent:support\n", "format"),
        ("agent\n:support", "format"),
        ("agent:sup/port", "format"),
        ("a" + "b" * 32 + ":x", "format"),
        ("agent:" + "a" * 65, "format"),
        (f"agent:{ARABIC_ONE}", "format"),
    ],
)
def test_actor_refused(value: object, rule: str) -> None:
    _refused("actor", rule, actor=value)


@pytest.mark.parametrize(
    "value",
    [
        "agent:support",
        "user:U-0042",
        "a:b",
        "a" + "b" * 31 + ":x",
        "agent:" + "a" * 64,
        "service_x-1:A.b_c-9",
    ],
)
def test_actor_accepted(value: str) -> None:
    assert _build(actor=value).actor == value


# --- action, status (TC-04) ---------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        (None, "type"),
        (1, "type"),
        (_Str("llm.call"), "type"),
        ("LLM.CALL", "not_allowed"),
        ("llm.call ", "not_allowed"),
        (" llm.call", "not_allowed"),
        ("llm.call\n", "not_allowed"),
        ("llm_call", "not_allowed"),
        ("llm.calls", "not_allowed"),
        ("", "not_allowed"),
    ],
)
def test_action_refused(value: object, rule: str) -> None:
    _refused("action", rule, action=value)


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        (None, "type"),
        (0, "type"),
        (_Str("ok"), "type"),
        ("OK", "not_allowed"),
        ("failed", "not_allowed"),
        ("", "not_allowed"),
        ("ok\n", "not_allowed"),
        ("ok ", "not_allowed"),
    ],
)
def test_status_refused(value: object, rule: str) -> None:
    _refused("status", rule, status=value)


# --- error_code (TC-06, TC-26) ------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "value", "rule"),
    [
        ("error", None, "required"),
        ("denied", None, "required"),
        ("ok", "TIMEOUT", "forbidden"),
        ("ok", "", "forbidden"),
        ("error", "timeout", "format"),
        ("error", "Timeout", "format"),
        ("error", "TIME OUT", "format"),
        ("error", "TIME-OUT", "format"),
        ("error", "", "format"),
        ("error", "A" * 65, "format"),
        ("error", "TIMEOUT\n", "format"),
        ("error", f"E{ARABIC_ONE}", "format"),
        ("error", "\u00c9", "format"),
        ("denied", 1, "type"),
        ("denied", _Str("TIMEOUT"), "type"),
    ],
)
def test_error_code_refused(status: str, value: object, rule: str) -> None:
    _refused("error_code", rule, status=status, error_code=value)


@pytest.mark.parametrize("value", ["A" * 64, "E_1", "0", "_"])
def test_error_code_accepted(value: str) -> None:
    assert _build(status="error", error_code=value).error_code == value


# --- attrs (TC-03, TC-05, TC-26, D97) ---------------------------------------------


@pytest.mark.parametrize(
    "value",
    [None, [], [("tool", "x")], (), "tool", _Dict(tool="x"), OrderedDict(tool="x")],
)
def test_attrs_container_refused(value: object) -> None:
    _refused("attrs", "type", attrs=value)


def test_attrs_mapping_proxy_refused() -> None:
    _refused("attrs", "type", attrs=MappingProxyType({"tool": "x"}))


def test_attrs_empty_accepted() -> None:
    assert dict(_build(attrs={}).attrs) == {}


@pytest.mark.parametrize(
    "key", ["name", "Tool", "tool ", " tool", "tool\n", "", "t\u00f6ol", "\u20ac"]
)
def test_attrs_key_not_allowed(key: str) -> None:
    _refused("attrs", "key_not_allowed", attrs={"tool": "x", key: 1})


@pytest.mark.parametrize("key", [1, None, (), _Str("tool")])
def test_attrs_key_type_refused(key: object) -> None:
    _refused("attrs", "key_type", attrs={key: 1})


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        ("a b", "format"),
        ("Abc", "format"),
        ("caf\u00e9", "format"),
        ("a" * 65, "format"),
        ("", "format"),
        ("abc\n", "format"),
        ("a/b", "format"),
        (ARABIC_ONE, "format"),
        (2**53, "range"),
        (-(2**53), "range"),
        (1.0, "type"),
        (Decimal(1), "type"),
        ([1], "type"),
        ({"a": 1}, "type"),
        (None, "type"),
        (_IntEnum.ONE, "type"),
        (_Str("abc"), "type"),
        (b"abc", "type"),
    ],
)
def test_attrs_value_refused(value: object, rule: str) -> None:
    _refused("attrs.count", rule, attrs={"count": value})


@pytest.mark.parametrize(
    "value", ["a" * 64, "a", "a.b_c-9", MAX_SAFE_INTEGER, -MAX_SAFE_INTEGER, 0, True]
)
def test_attrs_value_accepted(value: object) -> None:
    entry = _build(attrs={"count": value})
    assert entry.attrs["count"] == value
    assert type(entry.attrs["count"]) is type(value)


def test_attrs_every_key_accepted() -> None:
    attrs = {"tool": "search", "step": 3, "count": False, "reason_code": "quota.low"}
    assert dict(_build(attrs=attrs).attrs) == attrs


def test_attrs_first_bad_key_reported_in_order() -> None:
    _refused("attrs.tool", "format", attrs={"tool": "A", "count": 1.5})


@pytest.mark.parametrize(("integer", "boolean"), [(1, True), (0, False)])
def test_int_and_bool_never_share_a_hash(integer: int, boolean: bool) -> None:
    """TC-26, "the reverse" as decided in D97: no B1 field expects a boolean and any
    allowed ``attrs`` key takes an integer or a boolean, so the reverse is that one can
    never pass for the other: canonical forms and hashes differ."""
    as_int = _build(attrs={"count": integer})
    as_bool = _build(attrs={"count": boolean})
    assert type(as_int.attrs["count"]) is int
    assert type(as_bool.attrs["count"]) is bool
    assert canonical_bytes(as_int.hashed_fields()) != canonical_bytes(
        as_bool.hashed_fields()
    )
    assert as_int.entry_hash != as_bool.entry_hash


# --- prev_hash --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("seq", "value", "rule"),
    [
        (2, GENESIS_PREV_HASH, "genesis"),
        (1, OTHER_HASH, "genesis"),
        (1, None, "type"),
        (1, _Str(GENESIS_PREV_HASH), "type"),
        (2, OTHER_HASH.upper(), "format"),
        (2, "SHA256:" + "ab" * 32, "format"),
        (2, "sha256:" + "AB" * 32, "format"),
        (2, "sha256:" + "a" * 63, "format"),
        (2, "sha256:" + "a" * 65, "format"),
        (2, "sha512:" + "ab" * 32, "format"),
        (2, "ab" * 32, "format"),
        (2, OTHER_HASH + "\n", "format"),
        (1, GENESIS_PREV_HASH + "\n", "format"),
        (2, "sha256:" + "a" * 63 + ARABIC_ONE, "format"),
        (2, "", "format"),
    ],
)
def test_prev_hash_refused(seq: int, value: object, rule: str) -> None:
    _refused("prev_hash", rule, seq=seq, prev_hash=value)


# --- Trailing newline in every text field ---------------------------------------


@pytest.mark.parametrize(
    ("field", "overrides", "rule"),
    [
        ("ts", {"ts": "2026-12-24T10:48:55.123Z\n"}, "format"),
        ("trace_id", {"trace_id": "4bf92f3577b34da6a3ce929d0e0e4736\n"}, "format"),
        ("span_id", {"span_id": "00f067aa0ba902b7\n"}, "format"),
        ("parent_span_id", {"parent_span_id": "00f067aa0ba902b7\n"}, "format"),
        ("actor", {"actor": "agent:support\n"}, "format"),
        ("action", {"action": "llm.call\n"}, "not_allowed"),
        ("status", {"status": "ok\n"}, "not_allowed"),
        ("error_code", {"status": "error", "error_code": "TIMEOUT\n"}, "format"),
        ("attrs.tool", {"attrs": {"tool": "search\n"}}, "format"),
        ("attrs", {"attrs": {"tool\n": "search"}}, "key_not_allowed"),
        ("prev_hash", {"seq": 2, "prev_hash": OTHER_HASH + "\n"}, "format"),
    ],
)
def test_trailing_newline_refused(
    field: str, overrides: dict[str, object], rule: str
) -> None:
    _refused(field, rule, **overrides)


# --- Order: first failure in B1 order (R6) ------------------------------------------


def test_first_failure_in_b1_order() -> None:
    _refused("format_version", "value", format_version=2, seq=0, attrs=None)
    _refused("seq", "range", seq=0, ts="bad", attrs=None)
    _refused("attrs", "type", attrs=None, prev_hash="bad")


# --- Errors never echo the value (D73, R2) -------------------------------------------


@pytest.mark.parametrize(
    ("field", "rule", "overrides"),
    [
        ("format_version", "type", {"format_version": SENTINEL}),
        ("seq", "type", {"seq": SENTINEL}),
        ("ts", "format", {"ts": SENTINEL}),
        ("trace_id", "format", {"trace_id": SENTINEL}),
        ("span_id", "format", {"span_id": SENTINEL}),
        ("parent_span_id", "format", {"parent_span_id": SENTINEL}),
        ("actor", "format", {"actor": f"agent:{SENTINEL} x"}),
        ("action", "not_allowed", {"action": SENTINEL}),
        ("status", "not_allowed", {"status": SENTINEL}),
        ("error_code", "format", {"status": "error", "error_code": SENTINEL}),
        ("error_code", "forbidden", {"error_code": SENTINEL}),
        ("duration_ms", "type", {"duration_ms": SENTINEL}),
        ("attrs", "type", {"attrs": SENTINEL}),
        ("attrs", "key_not_allowed", {"attrs": {SENTINEL: 1}}),
        ("attrs.tool", "format", {"attrs": {"tool": SENTINEL + " x"}}),
        ("attrs.tool", "type", {"attrs": {"tool": [SENTINEL]}}),
        ("prev_hash", "format", {"prev_hash": SENTINEL}),
    ],
)
def test_error_never_contains_the_value(
    field: str, rule: str, overrides: dict[str, object]
) -> None:
    error = _refused(field, rule, **overrides)
    assert SENTINEL not in str(error)
    assert SENTINEL not in repr(error)
    assert all(SENTINEL not in str(arg) for arg in error.args)
    assert error.__context__ is None or error.__suppress_context__


def test_error_after_caught_exception_has_no_context_shown() -> None:
    error = _refused("ts", "date", ts="2026-02-30T00:00:00.000Z")
    assert error.__cause__ is None
    assert error.__suppress_context__ is True


def test_direct_entry_error_never_contains_the_hash() -> None:
    fields = _valid()
    with pytest.raises(EntryValidationError) as info:
        Entry(**fields, entry_hash=SENTINEL)
    assert (info.value.field, info.value.rule) == ("entry_hash", "mismatch")
    assert SENTINEL not in str(info.value)
    assert SENTINEL not in repr(info.value)
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__ is True


def test_error_survives_pickling() -> None:
    error = EntryValidationError("attrs.tool", "format")
    copy = pickle.loads(pickle.dumps(error))  # noqa: S301 - own object, test only
    assert type(copy) is EntryValidationError
    assert (copy.field, copy.rule) == ("attrs.tool", "format")
    assert str(copy) == str(error)


def test_error_is_a_value_error() -> None:
    assert issubclass(EntryValidationError, ValueError)


# --- Immutability -------------------------------------------------------------------


def test_entry_fields_cannot_be_assigned() -> None:
    entry = _build()
    with pytest.raises(dataclasses.FrozenInstanceError):
        entry.seq = 2  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        entry.attrs = {}  # type: ignore[misc]


def test_entry_attrs_cannot_be_changed() -> None:
    entry = _build()
    assert type(entry.attrs) is MappingProxyType
    with pytest.raises(TypeError):
        entry.attrs["tool"] = "other"  # type: ignore[index]


def test_caller_dict_changed_after_build_does_not_change_entry() -> None:
    attrs: dict[str, int | bool | str] = {"tool": "search", "step": 2}
    entry = build_entry(**_valid(attrs=attrs))
    before = entry.entry_hash
    attrs["tool"] = "Not Valid"
    attrs["name"] = "x"
    del attrs["step"]
    assert dict(entry.attrs) == {"tool": "search", "step": 2}
    assert entry.entry_hash == before
    assert compute_entry_hash(entry.hashed_fields()) == before


def test_hashed_fields_is_a_new_plain_dict() -> None:
    entry = _build()
    fields = entry.hashed_fields()
    assert type(fields) is dict
    assert type(fields["attrs"]) is dict
    fields["attrs"]["tool"] = "other"  # type: ignore[index]
    fields["seq"] = 9
    assert entry.attrs["tool"] == "search"
    assert entry.hashed_fields() == _valid()


# --- Entry built directly (rule 4, R14) ---------------------------------------------


def test_direct_entry_with_right_hash_accepted() -> None:
    fields = _valid()
    built = build_entry(**fields)
    direct = Entry(**_valid(), entry_hash=built.entry_hash)
    assert direct == built
    assert type(direct.attrs) is MappingProxyType


def test_direct_entry_with_wrong_hash_refused() -> None:
    with pytest.raises(EntryValidationError) as info:
        Entry(**_valid(), entry_hash=OTHER_HASH)
    assert type(info.value) is EntryValidationError
    assert (info.value.field, info.value.rule) == ("entry_hash", "mismatch")


@pytest.mark.parametrize("value", [None, 1, _Str(OTHER_HASH)])
def test_direct_entry_hash_type_refused(value: object) -> None:
    with pytest.raises(EntryValidationError) as info:
        Entry(**_valid(), entry_hash=value)
    assert (info.value.field, info.value.rule) == ("entry_hash", "type")


def test_direct_entry_with_invalid_field_refused() -> None:
    fields = _valid(status="tampered")
    # The hash of the tampered fields is right: the refusal comes from validation.
    good_hash = compute_entry_hash(fields)
    with pytest.raises(EntryValidationError) as info:
        Entry(**fields, entry_hash=good_hash)
    assert (info.value.field, info.value.rule) == ("status", "not_allowed")


def test_direct_entry_copies_attrs() -> None:
    attrs: dict[str, int | bool | str] = {"tool": "search"}
    fields = _valid(attrs=attrs)
    entry = Entry(**fields, entry_hash=compute_entry_hash(fields))
    attrs["tool"] = "other"
    assert entry.attrs["tool"] == "search"


def test_replace_with_changed_field_refused() -> None:
    entry = _build(status="error", error_code="TIMEOUT")
    with pytest.raises(EntryValidationError) as info:
        dataclasses.replace(entry, error_code="OTHER", attrs=dict(entry.attrs))
    assert (info.value.field, info.value.rule) == ("entry_hash", "mismatch")


def test_replace_needs_plain_attrs() -> None:
    entry = _build()
    with pytest.raises(EntryValidationError) as info:
        dataclasses.replace(entry)
    assert (info.value.field, info.value.rule) == ("attrs", "type")
    assert dataclasses.replace(entry, attrs=dict(entry.attrs)) == entry


# --- format_ts ----------------------------------------------------------------------


class _NoOffset(tzinfo):
    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        return None

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None

    def tzname(self, dt: datetime | None) -> str | None:
        return None


class _DateTime(datetime):
    pass


def _ts_refused(value: object, rule: str) -> None:
    with pytest.raises(EntryValidationError) as info:
        format_ts(value)  # type: ignore[arg-type]
    assert type(info.value) is EntryValidationError
    assert (info.value.field, info.value.rule) == ("ts", rule)
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__ is True


def test_format_ts_naive_refused() -> None:
    _ts_refused(datetime(2026, 12, 24, 10, 48, 55), "timezone")


def test_format_ts_offset_none_refused() -> None:
    _ts_refused(datetime(2026, 12, 24, 10, 48, 55, tzinfo=_NoOffset()), "timezone")


@pytest.mark.parametrize(
    "value",
    [
        "2026-12-24T10:48:55.123Z",
        date(2026, 12, 24),
        1766573335,
        None,
        _DateTime(2026, 12, 24, tzinfo=UTC),
    ],
)
def test_format_ts_type_refused(value: object) -> None:
    _ts_refused(value, "type")


def test_format_ts_out_of_range_after_conversion_refused() -> None:
    _ts_refused(datetime(1, 1, 1, 0, 30, tzinfo=timezone(timedelta(hours=1))), "range")


_TZ_SENTINEL = "tz-sentinel-7f3a"


class _OffsetTooLarge(tzinfo):
    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        return timedelta(hours=25, minutes=7)

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None


class _OffsetStr(tzinfo):
    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        return _TZ_SENTINEL  # type: ignore[return-value]

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None


class _OffsetRaises(tzinfo):
    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        raise RuntimeError(_TZ_SENTINEL)

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None


@pytest.mark.parametrize("zone", [_OffsetTooLarge(), _OffsetStr(), _OffsetRaises()])
def test_format_ts_faulty_tzinfo_refused(zone: tzinfo) -> None:
    moment = datetime(2026, 12, 24, 10, 48, 55, tzinfo=zone)
    with pytest.raises(EntryValidationError) as info:
        format_ts(moment)
    error = info.value
    assert type(error) is EntryValidationError
    assert (error.field, error.rule) == ("ts", "timezone")
    for text in (str(error), repr(error), repr(error.args)):
        assert _TZ_SENTINEL not in text
        assert "25:07" not in text
        assert "1 day" not in text
    assert error.__cause__ is None
    assert error.__suppress_context__ is True


class _OffsetChanges(tzinfo):
    """Valid offset on the first call, ``None`` afterwards."""

    def __init__(self) -> None:
        self.calls = 0

    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        self.calls += 1
        return timedelta(hours=2) if self.calls == 1 else None

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None


def test_format_ts_reads_the_offset_once() -> None:
    zone = _OffsetChanges()
    moment = datetime(2026, 12, 24, 12, 48, 55, tzinfo=zone)
    assert format_ts(moment) == "2026-12-24T10:48:55.000Z"
    assert zone.calls == 1


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (
            datetime(2026, 12, 24, 10, 48, 55, 123000, tzinfo=UTC),
            "2026-12-24T10:48:55.123Z",
        ),
        (datetime(2026, 12, 24, 10, 48, 55, tzinfo=UTC), "2026-12-24T10:48:55.000Z"),
        (
            datetime(2026, 12, 24, 10, 48, 55, 999999, tzinfo=UTC),
            "2026-12-24T10:48:55.999Z",
        ),
        (
            datetime(2026, 12, 24, 10, 48, 55, 1999, tzinfo=UTC),
            "2026-12-24T10:48:55.001Z",
        ),
        (
            datetime(2026, 12, 24, 10, 48, 55, 999, tzinfo=UTC),
            "2026-12-24T10:48:55.000Z",
        ),
        (
            datetime(
                2026, 12, 24, 12, 48, 55, 5000, tzinfo=timezone(timedelta(hours=2))
            ),
            "2026-12-24T10:48:55.005Z",
        ),
        (
            datetime(2026, 12, 31, 23, 30, tzinfo=timezone(timedelta(hours=-1))),
            "2027-01-01T00:30:00.000Z",
        ),
        (
            datetime(2026, 1, 1, 0, 0, tzinfo=timezone(timedelta(hours=5, minutes=30))),
            "2025-12-31T18:30:00.000Z",
        ),
        (datetime(1, 1, 1, tzinfo=UTC), "0001-01-01T00:00:00.000Z"),
        (datetime(9, 2, 3, 4, 5, 6, 7000, tzinfo=UTC), "0009-02-03T04:05:06.007Z"),
        (
            datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=UTC),
            "9999-12-31T23:59:59.999Z",
        ),
    ],
)
def test_format_ts(moment: datetime, expected: str) -> None:
    text = format_ts(moment)
    assert text == expected
    assert _build(ts=text).ts == expected
