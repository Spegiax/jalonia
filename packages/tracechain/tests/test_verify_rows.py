"""Pure checks of ``check_rows`` over in-memory rows (s04, ST1; contract B7).

No database: these tests run on every platform of the CI. Rows have the 14 columns of
``CHAIN_COLUMNS``, as the chain query returns them. All values are fictional.
"""

import itertools
import pickle
from collections.abc import Iterator
from typing import Any

import jalonia.tracechain as tracechain
import pytest
from jalonia.tracechain import GENESIS_PREV_HASH, build_entry, compute_entry_hash
from jalonia.tracechain._verify import (
    CHAIN_COLUMNS,
    Anomaly,
    Valid,
    VerifyError,
    check_rows,
)

Row = tuple[object, ...]

OTHER_HASH = "sha256:" + "ab" * 32
FICTIONAL_NAME = "Alice Fictive"
ESCAPE = "\x1b[2J"


def make_chain(n: int) -> list[Row]:
    """A valid chain of ``n`` rows, built with ``build_entry``."""
    rows: list[Row] = []
    prev_hash = GENESIS_PREV_HASH
    for seq in range(1, n + 1):
        entry = build_entry(
            format_version=1,
            seq=seq,
            ts="2026-12-24T10:48:55.123Z",
            trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
            span_id="00f067aa0ba902b7",
            parent_span_id=None,
            actor="agent:support",
            action="tool.requested",
            status="ok",
            error_code=None,
            duration_ms=seq,
            attrs={"step": seq},
            prev_hash=prev_hash,
        )
        fields = entry.hashed_fields()
        rows.append(tuple([*fields.values(), entry.entry_hash]))
        prev_hash = entry.entry_hash
    return rows


def changed(row: Row, *, rehash: bool = False, **values: object) -> Row:
    """``row`` with some columns replaced; ``rehash`` recomputes its ``entry_hash``."""
    record: dict[str, Any] = dict(zip(CHAIN_COLUMNS, row, strict=True))
    for name in values:
        assert name in record, name
    record.update(values)
    if rehash:
        fields = {name: record[name] for name in CHAIN_COLUMNS[:13]}
        record["entry_hash"] = compute_entry_hash(fields)
    return tuple(record[name] for name in CHAIN_COLUMNS)


def test_chain_columns_are_the_hashed_fields_then_entry_hash() -> None:
    assert (*tracechain.HASHED_FIELDS, "entry_hash") == CHAIN_COLUMNS
    assert len(CHAIN_COLUMNS) == 14


def test_verify_is_not_reexported() -> None:
    # D35: no verification API; the command is the only public interface.
    for name in ("verify", "check_rows", "Valid", "Anomaly", "VerifyError"):
        assert not hasattr(tracechain, name), name
        assert name not in tracechain.__all__


def test_tc18_empty_iterator_is_valid() -> None:
    assert check_rows(iter([])) == Valid(0, None, None)


def test_valid_chain_gives_count_last_seq_and_hash() -> None:
    rows = make_chain(5)
    assert check_rows(rows) == Valid(5, 5, str(rows[-1][13]))


def test_first_row_with_seq_2_is_seq_gap() -> None:
    row = changed(make_chain(2)[1])
    assert check_rows([row]) == Anomaly("SEQ_GAP", 2, "1", "2")


def test_seq_1_with_wrong_prev_hash_is_broken_link() -> None:
    row = changed(make_chain(1)[0], prev_hash=OTHER_HASH, rehash=True)
    assert check_rows([row]) == Anomaly("BROKEN_LINK", 1, GENESIS_PREV_HASH, OTHER_HASH)


def test_tc17_unknown_format_version() -> None:
    rows = make_chain(3)
    rows[1] = changed(rows[1], format_version=2, rehash=True)
    assert check_rows(rows) == Anomaly("UNKNOWN_FORMAT", 2, "1", "2")


def test_format_version_true_is_unknown_format() -> None:
    # True == 1 in Python: an exact type check refuses it.
    rows = make_chain(2)
    rows[0] = changed(rows[0], format_version=True)
    assert check_rows(rows) == Anomaly(
        "UNKNOWN_FORMAT", 1, "1", "not an integer (type bool)"
    )


def test_seq_true_is_seq_gap() -> None:
    rows = make_chain(2)
    rows[0] = changed(rows[0], seq=True)
    assert check_rows(rows) == Anomaly(
        "SEQ_GAP", None, "1", "not an integer (type bool)"
    )


def test_seq_not_an_int_is_seq_gap_without_seq() -> None:
    rows = make_chain(2)
    rows[1] = changed(rows[1], seq="2")
    assert check_rows(rows) == Anomaly(
        "SEQ_GAP", None, "2", "not an integer (type str)"
    )


def test_seq_jump_in_the_middle_is_seq_gap() -> None:
    rows = make_chain(4)
    del rows[1]
    assert check_rows(rows) == Anomaly("SEQ_GAP", 3, "2", "3")


def test_same_seq_twice_is_seq_gap() -> None:
    rows = make_chain(3)
    rows.append(rows[-1])
    assert check_rows(rows) == Anomaly("SEQ_GAP", 3, "4", "3")


def test_modified_field_is_hash_mismatch() -> None:
    rows = make_chain(3)
    stored = str(rows[1][13])
    rows[1] = changed(rows[1], status="denied", error_code="ACCESS_DENIED")
    recomputed = compute_entry_hash(
        dict(zip(CHAIN_COLUMNS[:13], rows[1][:13], strict=True))
    )
    assert check_rows(rows) == Anomaly("HASH_MISMATCH", 2, recomputed, stored)


def test_modified_field_with_hash_recomputed_is_broken_link_on_next() -> None:
    rows = make_chain(3)
    rows[1] = changed(rows[1], status="denied", error_code="ACCESS_DENIED", rehash=True)
    assert check_rows(rows) == Anomaly(
        "BROKEN_LINK", 3, str(rows[1][13]), str(rows[2][12])
    )


# Each rule of B7 broken alone on row 2 of 3; HASH_MISMATCH needs no rehash, the others
# recompute the hash of the changed row so that only their rule is broken.
BREAKS: dict[str, dict[str, object]] = {
    "UNKNOWN_FORMAT": {"format_version": 2},
    "SEQ_GAP": {"seq": 7},
    "BROKEN_LINK": {"prev_hash": OTHER_HASH},
    "HASH_MISMATCH": {"status": "denied", "error_code": "ACCESS_DENIED"},
}
ORDER = ("UNKNOWN_FORMAT", "SEQ_GAP", "BROKEN_LINK", "HASH_MISMATCH")


def broken_row(rules: tuple[str, ...]) -> list[Row]:
    rows = make_chain(3)
    values: dict[str, object] = {}
    for rule in rules:
        values.update(BREAKS[rule])
    rows[1] = changed(rows[1], rehash="HASH_MISMATCH" not in rules, **values)
    return rows


@pytest.mark.parametrize("rule", ORDER)
def test_each_rule_broken_alone(rule: str) -> None:
    result = check_rows(broken_row((rule,)))
    assert isinstance(result, Anomaly)
    assert result.type == rule


@pytest.mark.parametrize(("first", "second"), list(itertools.combinations(ORDER, 2)))
def test_row_breaking_two_rules_reports_the_first_in_b7_order(
    first: str, second: str
) -> None:
    result = check_rows(broken_row((first, second)))
    assert isinstance(result, Anomaly)
    assert result.type == first


@pytest.mark.parametrize(
    ("attrs", "rule"),
    [
        ([1, 2], "type"),
        ({"count": 1.5}, "type"),
        ({"count": 2**60}, "int_range"),
        ({"count": [1]}, "type"),
    ],
    ids=["list", "decimal", "int-range", "nested-list"],
)
def test_unhashable_attrs_is_hash_mismatch(attrs: object, rule: str) -> None:
    rows = make_chain(3)
    stored = str(rows[1][13])
    rows[1] = changed(rows[1], attrs=attrs)
    assert check_rows(rows) == Anomaly(
        "HASH_MISMATCH", 2, f"not computable (rule {rule})", stored
    )


def test_escape_sequence_in_prev_hash_is_never_printed() -> None:
    value = f"{FICTIONAL_NAME}{ESCAPE}"
    rows = make_chain(3)
    rows[1] = changed(rows[1], prev_hash=value, rehash=True)
    result = check_rows(rows)
    assert result == Anomaly(
        "BROKEN_LINK", 2, str(rows[0][13]), f"not a hash (length {len(value)})"
    )
    assert isinstance(result, Anomaly)
    for text in (result.expected, result.found, repr(result)):
        assert FICTIONAL_NAME not in text
        assert "\x1b" not in text


def test_escape_sequence_in_entry_hash_is_never_printed() -> None:
    value = f"{FICTIONAL_NAME}{ESCAPE}"
    rows = make_chain(3)
    rows[2] = changed(rows[2], entry_hash=value)
    result = check_rows(rows)
    assert isinstance(result, Anomaly)
    assert result.type == "HASH_MISMATCH"
    assert result.seq == 3
    assert result.found == f"not a hash (length {len(value)})"
    assert FICTIONAL_NAME not in repr(result)
    assert "\x1b" not in repr(result)


@pytest.mark.parametrize(
    ("value", "found"),
    [
        ("sha256:" + "AB" * 32, "not a hash (length 71)"),
        (OTHER_HASH + "\n", "not a hash (length 72)"),
        ("sha256:" + "ab" * 31, "not a hash (length 69)"),
        ("md5:" + "ab" * 32, "not a hash (length 68)"),
        ("", "not a hash (length 0)"),
        (None, "not a hash (type NoneType)"),
        (b"sha256:" + b"ab" * 32, "not a hash (type bytes)"),
    ],
    ids=["uppercase", "newline", "short", "other-prefix", "empty", "null", "bytes"],
)
def test_found_prev_hash_not_of_the_hash_form(value: object, found: str) -> None:
    rows = make_chain(2)
    rows[1] = changed(rows[1], prev_hash=value)
    assert check_rows(rows) == Anomaly("BROKEN_LINK", 2, str(rows[0][13]), found)


def test_check_stops_at_the_first_anomaly() -> None:
    rows = make_chain(3)
    rows[1] = changed(rows[1], status="denied", error_code="ACCESS_DENIED")

    def stream() -> Iterator[Row]:
        yield rows[0]
        yield rows[1]
        raise AssertionError("read past the first anomaly")

    result = check_rows(stream())
    assert isinstance(result, Anomaly)
    assert result.seq == 2


@pytest.mark.parametrize("width", [0, 13, 15])
def test_row_with_wrong_column_count_is_an_error(width: int) -> None:
    row = (make_chain(1)[0] * 2)[:width]
    with pytest.raises(VerifyError) as caught:
        check_rows([row])
    assert caught.value.step == "read_chain"
    assert caught.value.detail == f"row has {width} columns, expected 14"


def test_verify_error_is_picklable_and_holds_no_context() -> None:
    error = VerifyError("connect", "OperationalError")
    copy = pickle.loads(pickle.dumps(error))  # noqa: S301 - own object, test only
    assert type(copy) is VerifyError
    assert (copy.step, copy.detail) == ("connect", "OperationalError")
    assert str(copy) == "verify failed: step connect, OperationalError"
