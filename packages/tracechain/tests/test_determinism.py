"""Determinism of the canonical form and the hash (spec s02: TC-01, TC-27).

FORMAT 1 VALUES. The golden bytes and hashes below are values of format 1: changing
any of them breaks the verification of every existing log. A failure here means the
code changed, never that the literals should be updated.

How the literals were made, never from the code under test:

- each canonical JSON text (shown in a comment above its hex) was written by hand from
  RFC 8785 and the B1 field set: the 13 hashed fields, keys sorted, no whitespace,
  ``null`` fields present, ``entry_hash`` absent; the ASCII text was turned into hex
  with ``printf '%s' '<json>' | xxd -p``; the TC-27 hex was written byte by byte from
  the UTF-8 rules (RFC 3629);
- each expected hash was computed outside Python from the hex, with::

      printf '%s' '<hex>' | xxd -r -p | shasum -a 256

  (run as ``rtk proxy sh -c "printf '%s' '<hex>' | xxd -r -p | shasum -a 256"`` on a
  machine where rtk rewrites shell output, E01). ``xxd -r -p`` reads plain hex, so no
  shell escape can alter the bytes.

The CI jobs ``tests-linux`` and ``macos`` run these same literal expectations, which is
what makes TC-01 and TC-27 cross-platform. The subprocess tests also prove that the
result does not depend on the hash seed, on the insertion order of ``attrs`` or on the
locale. All values are fictional.
"""

import hashlib
import json
import subprocess
import sys
from typing import Any

import pytest
from jalonia.tracechain import (
    GENESIS_PREV_HASH,
    build_entry,
    canonical_bytes,
    compute_entry_hash,
)

# Flags of every child interpreter: -s skips the user site, -P keeps the current
# directory out of sys.path. Never -I or -E: both make Python ignore PYTHONHASHSEED
# and PYTHONUTF8, and the tests would pass without testing (R16). The children assert
# their own flags, so adding either one makes the tests fail.
CHILD_FLAGS = ("-s", "-P")
CHILD_TIMEOUT_SECONDS = 60

# --- TC-01 golden vectors (format 1) -------------------------------------------------

# Entry 1: seq 1, genesis prev_hash, every nullable field null, attrs empty.
ENTRY_1_FIELDS: dict[str, Any] = {
    "format_version": 1,
    "seq": 1,
    "ts": "2026-12-24T10:48:55.123Z",
    "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
    "span_id": "00f067aa0ba902b7",
    "parent_span_id": None,
    "actor": "agent:support",
    "action": "request.received",
    "status": "ok",
    "error_code": None,
    "duration_ms": None,
    "attrs": {},
    "prev_hash": "sha256:" + "0" * 64,
}
# {"action":"request.received","actor":"agent:support","attrs":{},
# "duration_ms":null,"error_code":null,"format_version":1,"parent_span_id":null,
# "prev_hash":"sha256:0000000000000000000000000000000000000000000000000000000000000000",
# "seq":1,"span_id":"00f067aa0ba902b7","status":"ok",
# "trace_id":"4bf92f3577b34da6a3ce929d0e0e4736","ts":"2026-12-24T10:48:55.123Z"}
ENTRY_1_CANONICAL_HEX = (
    "7b22616374696f6e223a22726571756573742e7265636569766564222c226163"
    "746f72223a226167656e743a737570706f7274222c226174747273223a7b7d2c"
    "226475726174696f6e5f6d73223a6e756c6c2c226572726f725f636f6465223a"
    "6e756c6c2c22666f726d61745f76657273696f6e223a312c22706172656e745f"
    "7370616e5f6964223a6e756c6c2c22707265765f68617368223a227368613235"
    "363a303030303030303030303030303030303030303030303030303030303030"
    "3030303030303030303030303030303030303030303030303030303030303030"
    "3030222c22736571223a312c227370616e5f6964223a22303066303637616130"
    "62613930326237222c22737461747573223a226f6b222c2274726163655f6964"
    "223a223462663932663335373762333464613661336365393239643065306534"
    "373336222c227473223a22323032362d31322d32345431303a34383a35352e31"
    "32335a227d"
)
ENTRY_1_HASH = "sha256:5bc94f78c6a4ee58276e2eb3fb4361a796315a9881fe52028667fbaea1d34fc5"

# Entry 2: seq 2, chained to entry 1, every attrs key and every attrs value type
# (int, including 2^53 - 1; bool; identifier text using each allowed punctuation).
ENTRY_2_FIELDS: dict[str, Any] = {
    "format_version": 1,
    "seq": 2,
    "ts": "2026-12-24T10:48:55.124Z",
    "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
    "span_id": "b7ad6b7169203331",
    "parent_span_id": "00f067aa0ba902b7",
    "actor": "user:U-0042",
    "action": "llm.call",
    "status": "ok",
    "error_code": None,
    "duration_ms": 1534,
    "attrs": {
        "tool": "kb.search-v2_x",
        "step": 2,
        "count": 9007199254740991,
        "reason_code": False,
    },
    "prev_hash": "sha256:"
    "5bc94f78c6a4ee58276e2eb3fb4361a796315a9881fe52028667fbaea1d34fc5",
}
# {"action":"llm.call","actor":"user:U-0042","attrs":{"count":9007199254740991,
# "reason_code":false,"step":2,"tool":"kb.search-v2_x"},"duration_ms":1534,
# "error_code":null,"format_version":1,"parent_span_id":"00f067aa0ba902b7",
# "prev_hash":"sha256:5bc94f78c6a4ee58276e2eb3fb4361a796315a9881fe52028667fbaea1d34fc5",
# "seq":2,"span_id":"b7ad6b7169203331","status":"ok",
# "trace_id":"4bf92f3577b34da6a3ce929d0e0e4736","ts":"2026-12-24T10:48:55.124Z"}
ENTRY_2_CANONICAL_HEX = (
    "7b22616374696f6e223a226c6c6d2e63616c6c222c226163746f72223a227573"
    "65723a552d30303432222c226174747273223a7b22636f756e74223a39303037"
    "3139393235343734303939312c22726561736f6e5f636f6465223a66616c7365"
    "2c2273746570223a322c22746f6f6c223a226b622e7365617263682d76325f78"
    "227d2c226475726174696f6e5f6d73223a313533342c226572726f725f636f64"
    "65223a6e756c6c2c22666f726d61745f76657273696f6e223a312c2270617265"
    "6e745f7370616e5f6964223a2230306630363761613062613930326237222c22"
    "707265765f68617368223a227368613235363a35626339346637386336613465"
    "6535383237366532656233666234333631613739363331356139383831666535"
    "32303238363637666261656131643334666335222c22736571223a322c227370"
    "616e5f6964223a2262376164366237313639323033333331222c227374617475"
    "73223a226f6b222c2274726163655f6964223a22346266393266333537376233"
    "3464613661336365393239643065306534373336222c227473223a2232303236"
    "2d31322d32345431303a34383a35352e3132345a227d"
)
ENTRY_2_HASH = "sha256:3bb49ae6911e2d5cfa7cd84764574c5ddb755e2f62fb4670ea61ed1cad88b44d"

# Entry 3: seq 3, chained to entry 2, status denied with its error_code, duration 0.
ENTRY_3_FIELDS: dict[str, Any] = {
    "format_version": 1,
    "seq": 3,
    "ts": "2026-12-24T10:48:56.000Z",
    "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
    "span_id": "53995c3f42cd8ad8",
    "parent_span_id": "b7ad6b7169203331",
    "actor": "agent:support",
    "action": "tool.denied",
    "status": "denied",
    "error_code": "POLICY_DENIED",
    "duration_ms": 0,
    "attrs": {"tool": "shell", "reason_code": "not_allowed"},
    "prev_hash": "sha256:"
    "3bb49ae6911e2d5cfa7cd84764574c5ddb755e2f62fb4670ea61ed1cad88b44d",
}
# {"action":"tool.denied","actor":"agent:support",
# "attrs":{"reason_code":"not_allowed","tool":"shell"},"duration_ms":0,
# "error_code":"POLICY_DENIED","format_version":1,"parent_span_id":"b7ad6b7169203331",
# "prev_hash":"sha256:3bb49ae6911e2d5cfa7cd84764574c5ddb755e2f62fb4670ea61ed1cad88b44d",
# "seq":3,"span_id":"53995c3f42cd8ad8","status":"denied",
# "trace_id":"4bf92f3577b34da6a3ce929d0e0e4736","ts":"2026-12-24T10:48:56.000Z"}
ENTRY_3_CANONICAL_HEX = (
    "7b22616374696f6e223a22746f6f6c2e64656e696564222c226163746f72223a"
    "226167656e743a737570706f7274222c226174747273223a7b22726561736f6e"
    "5f636f6465223a226e6f745f616c6c6f776564222c22746f6f6c223a22736865"
    "6c6c227d2c226475726174696f6e5f6d73223a302c226572726f725f636f6465"
    "223a22504f4c4943595f44454e494544222c22666f726d61745f76657273696f"
    "6e223a312c22706172656e745f7370616e5f6964223a22623761643662373136"
    "39323033333331222c22707265765f68617368223a227368613235363a336262"
    "3439616536393131653264356366613763643834373634353734633564646237"
    "3535653266363266623436373065613631656431636164383862343464222c22"
    "736571223a332c227370616e5f6964223a223533393935633366343263643861"
    "6438222c22737461747573223a2264656e696564222c2274726163655f696422"
    "3a22346266393266333537376233346461366133636539323964306530653437"
    "3336222c227473223a22323032362d31322d32345431303a34383a35362e3030"
    "305a227d"
)
ENTRY_3_HASH = "sha256:342fc3dce668151a857d902955c454b205a6b65bae00e88fe4a1c02af8c78640"

GOLDEN = (
    (ENTRY_1_FIELDS, ENTRY_1_CANONICAL_HEX, ENTRY_1_HASH),
    (ENTRY_2_FIELDS, ENTRY_2_CANONICAL_HEX, ENTRY_2_HASH),
    (ENTRY_3_FIELDS, ENTRY_3_CANONICAL_HEX, ENTRY_3_HASH),
)
GOLDEN_IDS = ("seq1-genesis-nulls", "seq2-every-attrs-type", "seq3-denied")


def _with_reversed_attrs(fields: dict[str, Any]) -> dict[str, Any]:
    """A copy of ``fields`` whose ``attrs`` holds the same items in reverse order."""
    reordered = dict(fields)
    reordered["attrs"] = dict(reversed(list(fields["attrs"].items())))
    return reordered


@pytest.mark.parametrize(
    ("fields", "canonical_hex", "golden_hash"), GOLDEN, ids=GOLDEN_IDS
)
def test_golden_literals_are_consistent(
    fields: dict[str, Any], canonical_hex: str, golden_hash: str
) -> None:
    """Each golden hash is the SHA-256 of its golden bytes (as computed by shasum)."""
    digest = hashlib.sha256(bytes.fromhex(canonical_hex)).hexdigest()
    assert "sha256:" + digest == golden_hash


@pytest.mark.parametrize(
    ("fields", "canonical_hex", "golden_hash"), GOLDEN, ids=GOLDEN_IDS
)
def test_golden_canonical_bytes(
    fields: dict[str, Any], canonical_hex: str, golden_hash: str
) -> None:
    entry = build_entry(**fields)
    assert canonical_bytes(entry.hashed_fields()) == bytes.fromhex(canonical_hex)


@pytest.mark.parametrize(
    ("fields", "canonical_hex", "golden_hash"), GOLDEN, ids=GOLDEN_IDS
)
def test_golden_entry_hash(
    fields: dict[str, Any], canonical_hex: str, golden_hash: str
) -> None:
    entry = build_entry(**fields)
    assert entry.entry_hash == golden_hash
    assert compute_entry_hash(entry.hashed_fields()) == golden_hash


@pytest.mark.parametrize(
    ("fields", "canonical_hex", "golden_hash"), GOLDEN, ids=GOLDEN_IDS
)
def test_golden_hash_ignores_attrs_insertion_order(
    fields: dict[str, Any], canonical_hex: str, golden_hash: str
) -> None:
    assert build_entry(**_with_reversed_attrs(fields)).entry_hash == golden_hash


def test_golden_entries_form_a_chain() -> None:
    assert ENTRY_1_FIELDS["prev_hash"] == GENESIS_PREV_HASH
    assert ENTRY_2_FIELDS["prev_hash"] == ENTRY_1_HASH
    assert ENTRY_3_FIELDS["prev_hash"] == ENTRY_2_HASH


def test_reversed_attrs_order_differs() -> None:
    """Guard of the insertion order tests: the reversed order is another order."""
    for fields in (ENTRY_2_FIELDS, ENTRY_3_FIELDS):
        reordered = _with_reversed_attrs(fields)
        assert list(reordered["attrs"]) != list(fields["attrs"])
        assert reordered["attrs"] == fields["attrs"]


# --- Fresh interpreters --------------------------------------------------------------


def _run_child(
    script: str, flags: tuple[str, ...], env: dict[str, str], stdin: bytes
) -> list[str]:
    """Run ``script`` in a fresh interpreter and return its ASCII output lines.

    Fails if the child exits with an error, writes anything to stderr, or prints
    anything that is not ASCII. ``env`` is the whole environment of the child.
    """
    assert script.isascii()
    command = [sys.executable, *CHILD_FLAGS, *flags, "-c", script]
    # S603: the command is sys.executable with fixed flags and a constant script of
    # this file, no shell and no outside input.
    completed = subprocess.run(  # noqa: S603
        command,
        input=stdin,
        capture_output=True,
        env=env,
        timeout=CHILD_TIMEOUT_SECONDS,
        check=False,
    )
    stderr = completed.stderr.decode("ascii", "backslashreplace")
    assert completed.returncode == 0, (
        f"child exited with {completed.returncode}: {stderr}"
    )
    assert stderr == "", f"child wrote to stderr: {stderr}"
    return completed.stdout.decode("ascii").splitlines()


# The child prints, in ASCII only: its flags, the seed it received, then one line per
# entry read from stdin: the order of the attrs keys it received, the canonical bytes
# in hex and the entry hash.
_CHILD_TC01 = """\
import json
import os
import sys

from jalonia.tracechain import build_entry, canonical_bytes

print("hash_randomization=" + str(sys.flags.hash_randomization))
print("ignore_environment=" + str(sys.flags.ignore_environment))
print("isolated=" + str(sys.flags.isolated))
print("seed=" + os.environ.get("PYTHONHASHSEED", "unset"))
for fields in json.loads(sys.stdin.buffer.read().decode("ascii")):
    order = "attrs=" + ",".join(fields["attrs"])
    entry = build_entry(**fields)
    data = canonical_bytes(entry.hashed_fields())
    print(order + " " + data.hex() + " " + entry.entry_hash)
"""


def _attrs_order(fields: dict[str, Any]) -> str:
    return "attrs=" + ",".join(fields["attrs"])


@pytest.mark.parametrize(
    ("seed", "hash_randomization"),
    [("0", 0), ("12345", 1)],
)
def test_golden_hashes_in_fresh_interpreters(
    seed: str, hash_randomization: int
) -> None:
    """TC-01: same bytes and hashes under two hash seeds and two ``attrs`` orders.

    The environment is built from scratch: ``PYTHONHASHSEED`` only. Nothing else is
    needed: ``sys.executable`` is the interpreter of the uv virtual environment, which
    finds ``jalonia.tracechain`` through its own site-packages (``-s`` skips only the
    user site), so no ``PATH`` and no ``PYTHONPATH`` are set.
    """
    entries = [fields for fields, _, _ in GOLDEN]
    entries += [_with_reversed_attrs(fields) for fields, _, _ in GOLDEN]
    stdin = json.dumps(entries, ensure_ascii=True).encode("ascii")

    lines = _run_child(_CHILD_TC01, (), {"PYTHONHASHSEED": seed}, stdin)

    # Flags first: proof that the child applied the environment it was given.
    assert lines[:4] == [
        f"hash_randomization={hash_randomization}",
        "ignore_environment=0",
        "isolated=0",
        f"seed={seed}",
    ]
    # The child received both orders: entries 2 and 3 come once in their written
    # order, once reversed, and the canonical bytes and hashes never change.
    sent_orders = [_attrs_order(fields) for fields in entries]
    assert sent_orders[4:] != sent_orders[1:3]
    expected = [
        f"{order} {canonical_hex} {golden_hash}"
        for order, (_, canonical_hex, golden_hash) in zip(
            sent_orders, GOLDEN + GOLDEN, strict=True
        )
    ]
    assert lines[4:] == expected


# --- TC-27: non-ASCII values, golden bytes (format 1) ---------------------------------

# A plain dict: attrs refuses these values (B4), canonical_bytes takes them.
NON_ASCII_OBJECT = {
    "accent": "\u00e9t\u00e9",
    "emoji": "\U0001f600",
    "ideogram": "\u6f22\u5b57",
}
# {"accent":"<U+00E9>t<U+00E9>","emoji":"<U+1F600>","ideogram":"<U+6F22><U+5B57>"},
# written byte by byte from the UTF-8 rules (RFC 3629).
NON_ASCII_CANONICAL_HEX = (
    "7b"  # {
    "22 61 63 63 65 6e 74 22 3a"  # "accent":
    "22 c3a9 74 c3a9 22 2c"  # "<U+00E9>t<U+00E9>",
    "22 65 6d 6f 6a 69 22 3a"  # "emoji":
    "22 f09f9880 22 2c"  # "<U+1F600>",
    "22 69 64 65 6f 67 72 61 6d 22 3a"  # "ideogram":
    "22 e6bca2 e5ad97 22"  # "<U+6F22><U+5B57>"
    "7d"  # }
)
# Computed with printf '%s' '<hex>' | xxd -r -p | shasum -a 256, where <hex> is
# NON_ASCII_CANONICAL_HEX with its spaces removed, as one argument:
# 7b22616363656e74223a22c3a974c3a9222c22656d6f6a69223a22f09f9880222c22
# 6964656f6772616d223a22e6bca2e5ad97227d
NON_ASCII_SHA256 = "39d8672d378f087f088fd599f9ff85476dde4564d37da837a57ff8640eac16d7"


def test_non_ascii_golden_literals_are_consistent() -> None:
    digest = hashlib.sha256(bytes.fromhex(NON_ASCII_CANONICAL_HEX)).hexdigest()
    assert digest == NON_ASCII_SHA256


def test_non_ascii_golden_bytes() -> None:
    data = canonical_bytes(NON_ASCII_OBJECT)
    assert data == bytes.fromhex(NON_ASCII_CANONICAL_HEX)
    assert hashlib.sha256(data).hexdigest() == NON_ASCII_SHA256


# The source of the child is ASCII: the non-ASCII values are written as \u escapes,
# which Python decodes when it compiles the script, whatever the locale.
_CHILD_TC27 = r"""
import codecs
import hashlib
import locale
import os
import sys

from jalonia.tracechain import canonical_bytes

print("utf8_mode=" + str(sys.flags.utf8_mode))
print("ignore_environment=" + str(sys.flags.ignore_environment))
print("isolated=" + str(sys.flags.isolated))
print("lc_all=" + os.environ.get("LC_ALL", "unset"))
print("locale_encoding=" + codecs.lookup(locale.getencoding()).name)
data = canonical_bytes(
    {"accent": "\u00e9t\u00e9", "emoji": "\U0001f600", "ideogram": "\u6f22\u5b57"}
)
print(data.hex())
print(hashlib.sha256(data).hexdigest())
"""


def test_non_ascii_golden_bytes_in_c_locale() -> None:
    """TC-27: same bytes and hash in a fresh interpreter, ``LC_ALL=C``, no UTF-8 mode.

    ``-X utf8=0`` turns off the UTF-8 mode that Python enables by itself in the C
    locale (PEP 540), and setting ``LC_ALL`` stops the coercion of the C locale to a
    UTF-8 one (PEP 538); the child asserts both, its locale encoding must not be
    UTF-8.

    Known limit: this is not every non-UTF-8 environment. Python 3.14 can coerce the C
    locale (PEP 538) or switch to UTF-8 mode (PEP 540) when the environment differs
    from this one, the filesystem encoding stays UTF-8 on macOS whatever the locale,
    and no other multibyte locale (for example Shift JIS) or Windows code page is
    tried. The guarantee rests on the explicit ``.encode("utf-8")`` of
    ``canonical_bytes``, which does not depend on the locale; this test checks that
    nothing on the path reads the locale.
    """
    env = {"LC_ALL": "C"}
    lines = _run_child(_CHILD_TC27, ("-X", "utf8=0"), env, b"")

    assert lines[:4] == [
        "utf8_mode=0",
        "ignore_environment=0",
        "isolated=0",
        "lc_all=C",
    ]
    assert lines[4].startswith("locale_encoding=")
    assert lines[4] != "locale_encoding=utf-8"
    assert lines[5:] == [
        bytes.fromhex(NON_ASCII_CANONICAL_HEX).hex(),
        NON_ASCII_SHA256,
    ]
