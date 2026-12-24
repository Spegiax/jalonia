"""Hash of entries of format 1 (contract B2; spec s02: TC-01 every field in the hash).

``compute_entry_hash`` is the path s04 takes on rows read from the database: it checks
canonical types only (R7) and raises ``CanonicalFormError`` and nothing else on a row it
cannot hash (R15). All values are fictional. Golden vectors are in
``test_determinism.py`` (ST3).
"""

import hashlib
import re
from types import MappingProxyType
from typing import Any

import pytest
from jalonia.tracechain import (
    GENESIS_PREV_HASH,
    HASHED_FIELDS,
    CanonicalFormError,
    Entry,
    build_entry,
    canonical_bytes,
    compute_entry_hash,
)

HASH_FORMAT = re.compile(r"sha256:[0-9a-f]{64}", re.ASCII)

B1_ORDER = (
    "format_version",
    "seq",
    "ts",
    "trace_id",
    "span_id",
    "parent_span_id",
    "actor",
    "action",
    "status",
    "error_code",
    "duration_ms",
    "attrs",
    "prev_hash",
)


def _row(**overrides: object) -> dict[str, Any]:
    """A plain dict built like a row read from the database (``attrs`` a plain dict)."""
    row: dict[str, Any] = {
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
    row.update(overrides)
    return row


def _refused(fields: object, rule: str) -> None:
    with pytest.raises(CanonicalFormError) as info:
        compute_entry_hash(fields)  # type: ignore[arg-type]
    assert type(info.value) is CanonicalFormError
    assert info.value.rule == rule


def test_hashed_fields_are_the_13_b1_fields_in_order() -> None:
    assert HASHED_FIELDS == B1_ORDER
    assert type(HASHED_FIELDS) is tuple
    assert "entry_hash" not in HASHED_FIELDS


def test_hash_is_sha256_of_canonical_form() -> None:
    row = _row()
    expected = "sha256:" + hashlib.sha256(canonical_bytes(row)).hexdigest()
    assert compute_entry_hash(row) == expected
    assert HASH_FORMAT.fullmatch(expected) is not None


# --- B2: every hashed field changes the hash, entry_hash excluded --------------------

CHANGES: dict[str, object] = {
    "format_version": 2,
    "seq": 2,
    "ts": "2026-12-24T10:48:55.124Z",
    "trace_id": "4bf92f3577b34da6a3ce929d0e0e4737",
    "span_id": "00f067aa0ba902b8",
    "parent_span_id": "b7ad6b7169203331",
    "actor": "agent:billing",
    "action": "tool.requested",
    "status": "error",
    "error_code": "TIMEOUT",
    "duration_ms": 43,
    "attrs": {"tool": "search", "step": 3},
    "prev_hash": "sha256:" + "ab" * 32,
}


def test_changes_cover_every_hashed_field() -> None:
    assert set(CHANGES) == set(HASHED_FIELDS)


@pytest.mark.parametrize("field", HASHED_FIELDS)
def test_each_hashed_field_changes_the_hash(field: str) -> None:
    assert _row()[field] != CHANGES[field]
    assert compute_entry_hash(_row(**{field: CHANGES[field]})) != compute_entry_hash(
        _row()
    )


def test_entry_hash_includes_prev_hash() -> None:
    entry = build_entry(**_row(seq=2, prev_hash="sha256:" + "ab" * 32))
    other = build_entry(**_row(seq=2, prev_hash="sha256:" + "cd" * 32))
    assert entry.entry_hash != other.entry_hash


def test_entry_hash_in_fields_refused() -> None:
    row = _row()
    row["entry_hash"] = compute_entry_hash(_row())
    _refused(row, "field_set")


@pytest.mark.parametrize("field", HASHED_FIELDS)
def test_missing_field_refused(field: str) -> None:
    row = _row()
    del row[field]
    _refused(row, "field_set")


@pytest.mark.parametrize("extra", ["extra", "Seq", "seq ", ""])
def test_extra_field_refused(extra: str) -> None:
    _refused(_row(**{extra: 1}), "field_set")


def test_extra_field_replacing_one_refused() -> None:
    row = _row()
    del row["ts"]
    row["timestamp"] = "2026-12-24T10:48:55.123Z"
    _refused(row, "field_set")


def test_empty_fields_refused() -> None:
    _refused({}, "field_set")


@pytest.mark.parametrize(
    "fields",
    [
        None,
        [],
        list(_row().items()),
        "row",
        MappingProxyType(_row()),
    ],
)
def test_fields_not_a_dict_refused(fields: object) -> None:
    _refused(fields, "type")


@pytest.mark.parametrize("key", [1, None, (), b"seq"])
def test_non_str_field_name_refused(key: object) -> None:
    row: dict[object, object] = dict(_row())
    row[key] = 1
    _refused(row, "key_type")


# --- null fields are present, not omitted ---------------------------------------------


def test_null_fields_are_in_the_canonical_form() -> None:
    form = canonical_bytes(_row())
    assert b'"error_code":null' in form
    assert b'"parent_span_id":null' in form


def test_null_field_never_shares_a_hash_with_a_missing_one() -> None:
    with_null = _row(duration_ms=None)
    assert HASH_FORMAT.fullmatch(compute_entry_hash(with_null)) is not None
    without = dict(with_null)
    del without["duration_ms"]
    _refused(without, "field_set")
    assert compute_entry_hash(with_null) != compute_entry_hash(_row())


# --- Tampered but canonical rows are hashed (R7, for s04) ---------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "tampered"},
        {"seq": 0},
        {"format_version": 2},
        {"attrs": {"name": "Not Allowed"}},
        {"error_code": "TIMEOUT"},
        {"prev_hash": "not a hash"},
        {"seq": "1"},
        {"duration_ms": True},
        {"attrs": {}},
        {"trace_id": "0" * 32},
    ],
)
def test_tampered_canonical_row_is_hashed(overrides: dict[str, object]) -> None:
    digest = compute_entry_hash(_row(**overrides))
    assert HASH_FORMAT.fullmatch(digest) is not None
    assert digest != compute_entry_hash(_row())


# --- Error contract for s04: only CanonicalFormError (R15) ---------------------------


def _self_referencing() -> dict[str, object]:
    value: dict[str, object] = {}
    value["tool"] = value
    return value


class _Dict(dict[str, object]):
    pass


@pytest.mark.parametrize(
    ("attrs", "rule"),
    [
        ({"count": 1.5}, "type"),
        ({"count": float("nan")}, "type"),
        ({"count": [1]}, "type"),
        ([("tool", "x")], "type"),
        ({"t\u00f6ol": 1}, "key_ascii"),
        ({1: 1}, "key_type"),
        ({"count": 2**53}, "int_range"),
        ({"count": -(2**53)}, "int_range"),
        ({"tool": "\ud800"}, "invalid_unicode"),
        ({"\ud800": 1}, "key_ascii"),
        (_self_referencing(), "depth"),
        ({"tool": object()}, "type"),
        (_Dict(tool="x"), "type"),
    ],
)
def test_unhashable_attrs_raise_only_canonical_form_error(
    attrs: object, rule: str
) -> None:
    _refused(_row(attrs=attrs), rule)


@pytest.mark.parametrize(
    ("field", "value", "rule"),
    [
        ("seq", 1.0, "type"),
        ("ts", "\udfff", "invalid_unicode"),
        ("duration_ms", 2**64, "int_range"),
        ("actor", b"agent:support", "type"),
    ],
)
def test_unhashable_field_raises_only_canonical_form_error(
    field: str, value: object, rule: str
) -> None:
    _refused(_row(**{field: value}), rule)


# --- Round trip, the exact path of s04 ------------------------------------------------


def test_round_trip_through_hashed_fields() -> None:
    entry = build_entry(**_row())
    assert compute_entry_hash(entry.hashed_fields()) == entry.entry_hash


def test_round_trip_through_a_database_like_row() -> None:
    entry = build_entry(**_row())
    row = {
        "seq": 1,
        "format_version": 1,
        "attrs": {"step": 2, "tool": "search"},
        "ts": "2026-12-24T10:48:55.123Z",
        "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
        "span_id": "00f067aa0ba902b7",
        "parent_span_id": None,
        "actor": "agent:support",
        "action": "llm.call",
        "status": "ok",
        "error_code": None,
        "duration_ms": 42,
        "prev_hash": GENESIS_PREV_HASH,
    }
    assert compute_entry_hash(row) == entry.entry_hash
    assert Entry(**row, entry_hash=entry.entry_hash) == entry


def test_insertion_order_does_not_change_the_hash() -> None:
    row = _row()
    reversed_row = {key: row[key] for key in reversed(list(row))}
    reversed_row["attrs"] = {"step": 2, "tool": "search"}
    assert compute_entry_hash(reversed_row) == compute_entry_hash(row)


def test_compute_entry_hash_does_not_modify_its_input() -> None:
    row = _row()
    before = repr(row)
    compute_entry_hash(row)
    assert repr(row) == before
