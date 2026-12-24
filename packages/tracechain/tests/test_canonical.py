"""Canonical form of format 1 (contract B2, spec s02: TC-02, TC-03, TC-26, TC-27).

Every expected byte string below is written by hand from the rules of RFC 8785, as
hexadecimal or as an ASCII literal, never copied from the output of the code under
test. The RFC section is cited next to each vector.
"""

import copy
import enum
import pickle
import unicodedata
from collections import OrderedDict, defaultdict
from decimal import Decimal
from types import MappingProxyType

import pytest
from jalonia.tracechain import MAX_SAFE_INTEGER, CanonicalFormError, canonical_bytes

SENTINEL = "sentinel-not-personal"


def _refused(value: object, rule: str) -> CanonicalFormError:
    with pytest.raises(CanonicalFormError) as info:
        canonical_bytes(value)
    assert type(info.value) is CanonicalFormError
    assert info.value.rule == rule
    return info.value


def _nested(levels: int) -> dict[str, object]:
    """Return ``levels`` objects nested in one another, the innermost holding 1."""
    value: object = 1
    for _ in range(levels):
        value = {"k": value}
    assert type(value) is dict
    return value


# --- TC-02: RFC 8785 vectors -------------------------------------------------------

# RFC 8785 section 3.2.2 sample string, written in ECMAScript as
# "\u20ac$\u000F\u000aA'\u0042\u0022\u005c\\\"\/". Code points: U+20AC, "$", U+000F,
# U+000A, "A", "'", "B", '"', "\", "\", '"', "/".
RFC_STRING = '\u20ac$\u000f\nA\'B"\\\\"/'
# Section 3.2.2.2 applied: "€$\u000f\nA'B\"\\\\\"/" with the euro sign in UTF-8
# (section 3.2.4). Same bytes as the "string" member of the section 3.2.4 hex dump.
RFC_STRING_BYTES = bytes.fromhex(
    "22 e2 82 ac 24 5c 75 30 30 30 66 5c 6e 41 27 42 5c 22 5c 5c 5c 5c 5c 22 2f 22"
)


def test_rfc_3_2_2_string_sample() -> None:
    # RFC 8785 section 3.2.2 and 3.2.2.2.
    assert canonical_bytes(RFC_STRING) == RFC_STRING_BYTES


def test_rfc_3_2_2_string_sample_ascii_view() -> None:
    # RFC 8785 section 3.2.3 output, string member, read as text.
    assert canonical_bytes(RFC_STRING) == '"€$\\u000f\\nA\'B\\"\\\\\\\\\\"/"'.encode()


def test_rfc_3_2_4_string_member_byte_for_byte() -> None:
    # RFC 8785 section 3.2.4: the dump ends with
    # 2c 22 73 74 72 69 6e 67 22 3a 22 e2 82 ac 24 5c 75 30 30
    # 30 66 5c 6e 41 27 42 5c 22 5c 5c 5c 5c 5c 22 2f 22 7d.
    # The object below keeps only the "string" member, since lists and decimal numbers
    # are outside format 1.
    expected = bytes.fromhex(
        "7b 22 73 74 72 69 6e 67 22 3a 22 e2 82 ac 24 5c 75 30 30"
        "30 66 5c 6e 41 27 42 5c 22 5c 5c 5c 5c 5c 22 2f 22 7d"
    )
    assert canonical_bytes({"string": RFC_STRING}) == expected


def test_rfc_3_2_2_1_literals_as_object_members() -> None:
    # RFC 8785 section 3.2.2.1: null, true and false. The RFC sample holds them in a
    # list, refused in format 1, so they are placed as object members here.
    value = {"literals_null": None, "literals_true": True, "literals_false": False}
    expected = b'{"literals_false":false,"literals_null":null,"literals_true":true}'
    assert canonical_bytes(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, b"null"),
        (True, b"true"),
        (False, b"false"),
    ],
)
def test_rfc_3_2_2_1_literals_top_level(value: object, expected: bytes) -> None:
    # RFC 8785 section 3.2.2.1.
    assert canonical_bytes(value) == expected


def test_rfc_3_2_3_ascii_part_of_sorting_sample() -> None:
    # RFC 8785 section 3.2.3 sample, ASCII keys only: "\r" (U+000D) sorts before "1"
    # (U+0031). Bytes: {"\r":"Carriage Return","1":"One"}.
    value = {"1": "One", "\r": "Carriage Return"}
    expected = bytes.fromhex(
        "7b 22 5c 72 22 3a 22 43 61 72 72 69 61 67 65 20 52 65 74 75 72 6e 22"
        "2c 22 31 22 3a 22 4f 6e 65 22 7d"
    )
    assert canonical_bytes(value) == expected


def test_rfc_3_2_3_sorted_recursively() -> None:
    # RFC 8785 section 3.2.3: "sorted recursively", by code point (UTF-16 code units are
    # the same for ASCII): "B" (0x42) < "_" (0x5f) < "a" (0x61) < "b" (0x62).
    value = {
        "b": {"z": 1, "a": {"y": True, "c": None}},
        "a": "x",
        "_": 0,
        "B": False,
    }
    expected = b'{"B":false,"_":0,"a":"x","b":{"a":{"c":null,"y":true},"z":1}}'
    assert canonical_bytes(value) == expected


def test_rfc_3_2_3_sort_ignores_insertion_order() -> None:
    # RFC 8785 section 3.2.3: the order of the properties in the input does not matter.
    first = {"a": 1, "b": {"c": 2, "d": 3}}
    second = {"b": {"d": 3, "c": 2}, "a": 1}
    assert (
        canonical_bytes(first)
        == canonical_bytes(second)
        == b'{"a":1,"b":{"c":2,"d":3}}'
    )


def test_rfc_appendix_b_zero() -> None:
    # RFC 8785 Appendix B, "Zero": 0.
    assert canonical_bytes(0) == b"0"


def test_rfc_3_2_1_no_whitespace() -> None:
    # RFC 8785 section 3.2.1: no whitespace between tokens.
    value = {"a": {"b": 1, "c": "d e"}, "f": None}
    assert canonical_bytes(value) == b'{"a":{"b":1,"c":"d e"},"f":null}'


def test_empty_object_and_string() -> None:
    # RFC 8785 sections 3.2.2.2 and 3.2.3 applied to empty values.
    assert canonical_bytes({}) == b"{}"
    assert canonical_bytes("") == b'""'
    assert canonical_bytes({"": ""}) == b'{"":""}'


# RFC 8785 section 3.2.2.2: U+0008, U+0009, U+000A, U+000C and U+000D as \b \t \n \f \r,
# every other code point from U+0000 to U+001F as \u00hh in lower case hexadecimal.
_SHORT_ESCAPES = {0x08: b"\\b", 0x09: b"\\t", 0x0A: b"\\n", 0x0C: b"\\f", 0x0D: b"\\r"}
_CONTROL_CASES = [
    (chr(code), _SHORT_ESCAPES.get(code, b"\\u00" + f"{code:02x}".encode("ascii")))
    for code in range(0x20)
]


@pytest.mark.parametrize(("char", "escaped"), _CONTROL_CASES)
def test_rfc_3_2_2_2_control_characters(char: str, escaped: bytes) -> None:
    # RFC 8785 section 3.2.2.2, first rule.
    assert canonical_bytes(char) == b'"' + escaped + b'"'


@pytest.mark.parametrize(
    ("char", "expected"),
    [
        ("\u0000", bytes.fromhex("22 5c 75 30 30 30 30 22")),  # \u0000
        ("\u000f", bytes.fromhex("22 5c 75 30 30 30 66 22")),  # \u000f, lower case
        ("\u001a", bytes.fromhex("22 5c 75 30 30 31 61 22")),  # \u001a, lower case
        ("\u001f", bytes.fromhex("22 5c 75 30 30 31 66 22")),  # \u001f, lower case
        ("\u0008", bytes.fromhex("22 5c 62 22")),  # \b
        ("\u000c", bytes.fromhex("22 5c 66 22")),  # \f
        ('"', bytes.fromhex("22 5c 22 22")),  # \"
        ("\\", bytes.fromhex("22 5c 5c 22")),  # \\
        ("/", bytes.fromhex("22 2f 22")),  # not escaped
        ("\u007f", bytes.fromhex("22 7f 22")),  # outside U+0000 to U+001F: as is
        (" ", bytes.fromhex("22 20 22")),  # U+0020: as is
    ],
)
def test_rfc_3_2_2_2_escapes_as_hex(char: str, expected: bytes) -> None:
    # RFC 8785 section 3.2.2.2, both rules, expected bytes in hexadecimal.
    assert canonical_bytes(char) == expected


def test_rfc_3_2_2_2_keys_follow_string_rules() -> None:
    # RFC 8785 section 3.2.2.2: property names are serialised as strings.
    assert canonical_bytes({'a"\\\n': 1}) == bytes.fromhex(
        "7b 22 61 5c 22 5c 5c 5c 6e 22 3a 31 7d"
    )


# --- TC-27: UTF-8 bytes of non-ASCII text (RFC 8785 sections 3.2.2.2 and 3.2.4) -----


# Expected bytes computed by hand from the UTF-8 encoding rules (RFC 3629):
# U+00E9 e-acute    -> c3 a9          U+00F1 n-tilde -> c3 b1
# U+0301 combining acute accent -> cc 81
# U+1F600 grinning face -> f0 9f 98 80
# U+6F22 -> e6 bc a2, U+5B57 -> e5 ad 97 (two ideograms)
# U+2028 line separator -> e2 80 a8, U+2029 paragraph separator -> e2 80 a9
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("\u00e9t\u00e9", bytes.fromhex("22 c3 a9 74 c3 a9 22")),
        ("ma\u00f1ana", bytes.fromhex("22 6d 61 c3 b1 61 6e 61 22")),
        ("\U0001f600", bytes.fromhex("22 f0 9f 98 80 22")),
        ("\u6f22\u5b57", bytes.fromhex("22 e6 bc a2 e5 ad 97 22")),
        # JCS escapes neither U+2028 nor U+2029 (outside U+0000 to U+001F).
        ("a\u2028b", bytes.fromhex("22 61 e2 80 a8 62 22")),
        ("a\u2029b", bytes.fromhex("22 61 e2 80 a9 62 22")),
    ],
)
def test_utf8_bytes_of_non_ascii_text(text: str, expected: bytes) -> None:
    assert canonical_bytes(text) == expected
    assert canonical_bytes({"v": text}) == b'{"v":' + expected + b"}"


def test_nfc_and_nfd_are_not_normalised() -> None:
    # JCS does not normalise Unicode (R10): the NFC and NFD forms of one word differ.
    nfc = "caf\u00e9"
    nfd = "cafe\u0301"
    assert unicodedata.normalize("NFC", nfd) == nfc
    assert unicodedata.normalize("NFD", nfc) == nfd
    assert canonical_bytes(nfc) == bytes.fromhex("22 63 61 66 c3 a9 22")
    assert canonical_bytes(nfd) == bytes.fromhex("22 63 61 66 65 cc 81 22")
    assert canonical_bytes(nfc) != canonical_bytes(nfd)


# --- TC-26: integer bounds ---------------------------------------------------------


def test_max_safe_integer_value() -> None:
    assert MAX_SAFE_INTEGER == 9007199254740991


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (9007199254740991, b"9007199254740991"),
        (-9007199254740991, b"-9007199254740991"),
        ({"n": 9007199254740991}, b'{"n":9007199254740991}'),
        ({"n": -9007199254740991}, b'{"n":-9007199254740991}'),
        (-1, b"-1"),
        (1, b"1"),
    ],
)
def test_integers_in_range_serialised_exactly(value: object, expected: bytes) -> None:
    assert canonical_bytes(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        9007199254740992,  # RFC 8785 Appendix B, "Max pos int" (2^53)
        -9007199254740992,  # RFC 8785 Appendix B, "Max neg int" (-2^53)
        295147905179352830000,  # RFC 8785 Appendix B, "~2**68"
        -295147905179352830000,
        10**400,  # beyond the default int to str conversion limit
    ],
)
def test_integers_out_of_range_refused(value: int) -> None:
    _refused(value, "int_range")
    _refused({"n": value}, "int_range")


# --- TC-03: canonical refusals -----------------------------------------------------


class _Color(enum.IntEnum):
    RED = 1


class _StrEnum(enum.StrEnum):
    A = "a"


class _Text(str):
    __slots__ = ()


class _Number(int):
    pass


class _Mapping(dict[str, object]):
    pass


@pytest.mark.parametrize(
    "value",
    [
        1.0,
        0.5,
        float("nan"),
        float("inf"),
        float("-inf"),
        -0.0,
        Decimal(1),
        Decimal("0.1"),
        [],
        [1],
        (),
        (1,),
        set(),
        {1},
        frozenset(),
        b"",
        b"a",
        bytearray(b"a"),
        1j,
        object(),
        _Color.RED,
        _StrEnum.A,
        _Text("a"),
        _Number(1),
        _Mapping(),
        OrderedDict(),
        defaultdict(int),
        MappingProxyType({}),
    ],
    ids=repr,
)
def test_forbidden_types_refused(value: object) -> None:
    _refused(value, "type")
    _refused({"v": value}, "type")
    _refused({"a": {"b": value}}, "type")


@pytest.mark.parametrize(
    "key",
    [1, 0, True, False, None, 1.0, ("a",), b"a", _Text("a"), _StrEnum.A, _Color.RED],
    ids=repr,
)
def test_non_str_keys_refused(key: object) -> None:
    # json.dumps would turn 1 into "1" (and True into "true") silently.
    _refused({key: 1}, "key_type")
    _refused({"a": {key: 1}}, "key_type")


@pytest.mark.parametrize(
    "key",
    [
        "\u20ac",  # RFC 8785 section 3.2.3 sample: euro sign
        "\u00f6",  # RFC 8785 section 3.2.3 sample: o with diaeresis
        "\U0001f600",  # RFC 8785 section 3.2.3 sample: emoji, grinning face
        "\u0080",  # RFC 8785 section 3.2.3 sample: control U+0080
        "\ufb33",  # RFC 8785 section 3.2.3 sample: Hebrew letter dalet with dagesh
        "caf\u00e9",
        "\ud800",  # lone surrogate: not ASCII either
    ],
    ids=ascii,
)
def test_non_ascii_keys_refused(key: str) -> None:
    _refused({key: 1}, "key_ascii")
    _refused({"a": {key: 1}}, "key_ascii")


# --- Extreme cases -----------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    # Built with chr(): some tools cannot tell lone surrogate literals apart.
    [
        chr(0xD800),
        chr(0xDFFF),
        chr(0xDEAD),
        "a" + chr(0xD83D),
        chr(0xDE00) + "b",
        "ok" + chr(0xD800) + "ok",
    ],
    ids=ascii,
)
def test_lone_surrogate_refused(text: str) -> None:
    # RFC 8785 section 3.2.2.2, note on lone surrogates.
    _refused(text, "invalid_unicode")
    _refused({"v": text}, "invalid_unicode")


def test_depth_32_accepted() -> None:
    expected = b'{"k":' * 32 + b"1" + b"}" * 32
    assert canonical_bytes(_nested(32)) == expected


def test_depth_33_refused() -> None:
    _refused(_nested(33), "depth")


def test_depth_far_beyond_limit_refused_without_recursion_error() -> None:
    _refused(_nested(100_000), "depth")


def test_self_referencing_dict_refused() -> None:
    value: dict[str, object] = {}
    value["self"] = value
    _refused(value, "depth")


def test_mutually_referencing_dicts_refused() -> None:
    first: dict[str, object] = {}
    second: dict[str, object] = {"first": first}
    first["second"] = second
    _refused(first, "depth")


def test_shared_subobject_accepted() -> None:
    # The same dict twice, without a cycle, is a tree for JSON.
    shared = {"x": 1}
    assert canonical_bytes({"a": shared, "b": shared}) == b'{"a":{"x":1},"b":{"x":1}}'


def test_first_refusal_in_walk_wins_over_serialisation() -> None:
    # Everything is checked before json.dumps runs: a float after valid members is
    # refused.
    _refused({"a": 1, "b": "x", "c": 1.5}, "type")


def test_input_never_modified() -> None:
    inner = {"z": 1, "a": None}
    value = {"b": inner, "a": "\u00e9", "c": True}
    snapshot = copy.deepcopy(value)
    order = list(value)
    inner_order = list(inner)
    canonical_bytes(value)
    assert value == snapshot
    assert list(value) == order
    assert list(inner) == inner_order
    assert value["b"] is inner


def test_input_never_modified_on_refusal() -> None:
    value: dict[str, object] = {"b": {"z": 1}, "a": [1], "c": 1}
    snapshot = copy.deepcopy(value)
    order = list(value)
    _refused(value, "type")
    assert value == snapshot
    assert list(value) == order


def test_result_is_bytes() -> None:
    assert type(canonical_bytes({"a": 1})) is bytes


def test_error_is_a_value_error() -> None:
    assert issubclass(CanonicalFormError, ValueError)


def test_error_round_trips_through_pickle() -> None:
    error = CanonicalFormError("depth")
    # Only our own object, built in this test, is unpickled.
    restored = pickle.loads(pickle.dumps(error))  # noqa: S301
    assert type(restored) is CanonicalFormError
    assert restored.rule == "depth"
    assert str(restored) == str(error)


# --- Errors never echo the value ---------------------------------------------------


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        ({SENTINEL + "-\u00e9": 1}, "key_ascii"),
        ({"a": {SENTINEL + "-\u00e9": 1}}, "key_ascii"),
        (SENTINEL + "\ud800", "invalid_unicode"),
        ({"v": SENTINEL + "\ud800"}, "invalid_unicode"),
        ({SENTINEL: 1.5}, "type"),
        ({"v": SENTINEL.encode()}, "type"),
        ({"v": _Text(SENTINEL)}, "type"),
        ({_Text(SENTINEL): 1}, "key_type"),
    ],
    ids=[
        "key_ascii",
        "nested_key_ascii",
        "surrogate",
        "nested_surrogate",
        "float",
        "bytes",
        "str_subclass",
        "str_subclass_key",
    ],
)
def test_error_never_contains_the_value(value: object, rule: str) -> None:
    error = _refused(value, rule)
    assert SENTINEL not in str(error)
    assert SENTINEL not in repr(error)
    assert all(SENTINEL not in str(arg) for arg in error.args)
    assert error.args == (f"canonical form refused: rule {rule}",)
    assert error.__cause__ is None
    assert error.__suppress_context__ is True
    assert error.__context__ is None
