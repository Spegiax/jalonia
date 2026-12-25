"""Unit tests of the leak search of TC-34 (s06, ST2), with no database.

The search lives in conftest.py and is reached through the ``leak_needles`` and
``leak_parts`` fixtures (tests cannot import conftest). These tests cover what no
entry accepted by format 1 can carry: a leak in the output of verify, uppercase hex
and base64 digests, the precondition on the prompt, the catalogue checks and the
labels. Every value is fictional (rule 1); no assert prints a needle or a hit (E03).
"""

import base64
import hashlib
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Protocol

import pytest

NAME = "Camille Nerval"
EMAIL = "camille.nerval@exemple.test"
IBAN = "FR76 9999 9000 4700 0314 1592 648"
SENTENCE = "Merci de rembourser ma commande annulée puis d'effacer mes données."
PROMPT = f"Bonjour, je suis {NAME} ({EMAIL}). Mon IBAN est {IBAN}. {SENTENCE}"
VALUES = {
    "name": NAME,
    "email": EMAIL,
    "iban": IBAN,
    "sentence": SENTENCE,
    "prompt": PROMPT,
}
VOCABULARY = ("agent:support", "crm.lookup", "TOOL_TIMEOUT")
PRECONDITION = (
    "leak search precondition: a needle 4-gram occurs in the fixed vocabulary,"
    " change the prompt"
)
ENCODED_PRECONDITION = (
    "leak search precondition: a vocabulary word decodes (hex or base64) to a needle"
    " fragment, change the prompt"
)


class Needles(Protocol):
    def has_fragment(self, text: str) -> bool: ...


class Hit(Protocol):
    @property
    def where(self) -> str: ...
    @property
    def column(self) -> str: ...
    @property
    def row(self) -> str: ...
    @property
    def kind(self) -> str: ...
    @property
    def length(self) -> int: ...
    @property
    def label(self) -> str: ...


class Parts(Protocol):
    @property
    def haystack(self) -> Callable[..., object]: ...
    @property
    def search(self) -> Callable[[Needles, Iterable[object]], tuple[Hit, ...]]: ...
    @property
    def check_catalogue(
        self,
    ) -> Callable[
        [Sequence[tuple[str, str]], Mapping[str, Sequence[tuple[str, str]]]],
        list[str],
    ]: ...
    @property
    def verify_haystacks(
        self,
    ) -> Callable[[subprocess.CompletedProcess[str], str | None], list[object]]: ...
    @property
    def check_outside(self) -> Callable[[Iterable[tuple[str, str, str]]], None]: ...


NeedlesFactory = Callable[[Mapping[str, str], Iterable[str]], Needles]


@pytest.fixture
def needles(leak_needles: NeedlesFactory) -> Needles:
    return leak_needles(VALUES, VOCABULARY)


def _hits(
    parts: Parts, needles: Needles, text: str, **options: object
) -> list[tuple[str, int]]:
    """(kind, length) of each hit in one haystack named ``t.c[1]``."""
    stack = parts.haystack("t", "c", "1", text, **options)
    return [(hit.kind, hit.length) for hit in parts.search(needles, [stack])]


def _expect(found: list[tuple[str, int]], expected: list[tuple[str, int]]) -> None:
    if found != expected:
        pytest.fail(
            f"the search gave {len(found)} hits, kinds"
            f" {[kind for kind, _ in found]}, lengths {[n for _, n in found]}",
            pytrace=False,
        )


# Fragments.


def test_fragment_of_four_characters_is_found(
    leak_parts: Parts, needles: Needles
) -> None:
    _expect(_hits(leak_parts, needles, "zz-nerv-zz"), [("fragment", 4)])


def test_fragment_of_three_characters_is_not_a_hit(
    leak_parts: Parts, needles: Needles
) -> None:
    _expect(_hits(leak_parts, needles, "zz-ner-zz"), [])


def test_longest_fragment_is_reported(leak_parts: Parts, needles: Needles) -> None:
    _expect(_hits(leak_parts, needles, "zz-camille.nerval-zz"), [("fragment", 14)])


def test_search_ignores_case(leak_parts: Parts, needles: Needles) -> None:
    _expect(_hits(leak_parts, needles, "zz-CAMILLE.NERVAL-zz"), [("fragment", 14)])


def test_whole_value_is_reported_as_value(leak_parts: Parts, needles: Needles) -> None:
    _expect(
        _hits(leak_parts, needles, f"zz {EMAIL.upper()} zz"),
        [("value", len(EMAIL))],
    )


def test_accent_free_form_is_searched(leak_parts: Parts, needles: Needles) -> None:
    # Without the accent-free form only "annul" (5 characters) would match.
    _expect(_hits(leak_parts, needles, "zz-annulee-zz"), [("fragment", 7)])


def test_compact_iban_is_searched(leak_parts: Parts, needles: Needles) -> None:
    compact = IBAN.replace(" ", "")
    _expect(_hits(leak_parts, needles, f"zz{compact}zz"), [("fragment", len(compact))])


def test_digits_only_fragment_is_found(leak_parts: Parts, needles: Needles) -> None:
    # No column is exempt from digits (ts included): 4 digits of the IBAN are a hit.
    stack = leak_parts.haystack("t", "ts", "1", "zz-3141-zz")
    found = [(hit.kind, hit.length) for hit in leak_parts.search(needles, [stack])]
    _expect(found, [("fragment", 4)])


def test_exempt_mode_skips_fragments_only(leak_parts: Parts, needles: Needles) -> None:
    _expect(_hits(leak_parts, needles, "zz-nerval-zz", fragments="none"), [])
    digest = hashlib.sha256(EMAIL.encode("utf-8")).hexdigest()
    _expect(
        _hits(leak_parts, needles, "sha256:" + digest, fragments="none"),
        [("sha256", 64)],
    )


# SHA-256.


def _sha(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8")).digest()


DIGEST_FORMS: dict[str, Callable[[bytes], str]] = {
    "hex-lower": lambda digest: digest.hex(),
    "hex-upper": lambda digest: digest.hex().upper(),
    "hex-prefixed": lambda digest: "sha256:" + digest.hex(),
    "base64-standard": lambda digest: base64.b64encode(digest).decode("ascii"),
    "base64-urlsafe": lambda digest: base64.urlsafe_b64encode(digest).decode("ascii"),
    "base64-unpadded": lambda digest: (
        base64.b64encode(digest).decode("ascii").rstrip("=")
    ),
}
DIGEST_LENGTHS = {"hex-lower": 64, "hex-upper": 64, "hex-prefixed": 64}


@pytest.mark.parametrize("form", list(DIGEST_FORMS))
def test_sha256_of_a_value_is_found_in_every_form(
    form: str, leak_parts: Parts, needles: Needles
) -> None:
    text = DIGEST_FORMS[form](_sha(EMAIL))
    found = [kind_length for kind_length in _hits(leak_parts, needles, text)]
    if ("sha256", DIGEST_LENGTHS.get(form, 43)) not in found:
        pytest.fail(f"the digest in form {form} was not found", pytrace=False)


SHA_SOURCES: dict[str, str] = {
    "four-gram": "nerv",
    "casefolded-name": NAME.casefold(),
    "original-name": NAME,
    "compact-iban": IBAN.replace(" ", ""),
    "email-local-part": EMAIL.split("@")[0],
    "accent-free-sentence": "Merci de rembourser ma commande annulee puis d'effacer"
    " mes donnees.",
    "whole-prompt": PROMPT,
}


@pytest.mark.parametrize("source", list(SHA_SOURCES))
def test_sha256_of_every_substring_form_is_found(
    source: str, leak_parts: Parts, needles: Needles
) -> None:
    text = _sha(SHA_SOURCES[source]).hex()
    if ("sha256", 64) not in _hits(leak_parts, needles, text):
        pytest.fail(f"the digest of {source} was not found", pytrace=False)


def test_sha256_of_three_characters_is_not_a_hit(
    leak_parts: Parts, needles: Needles
) -> None:
    _expect(_hits(leak_parts, needles, _sha("ner").hex()), [])


def test_truncated_digest_is_found_at_any_offset(
    leak_parts: Parts, needles: Needles
) -> None:
    digest = _sha(EMAIL).hex()
    for start in (0, 10, 48):
        window = "z" + digest[start : start + 16] + "z"
        _expect(_hits(leak_parts, needles, window), [("sha256", 16)])
    _expect(_hits(leak_parts, needles, "z" + digest[:15] + "z"), [])


TRUNCATED: dict[str, tuple[str, str]] = {
    "actor-32-hex": ("actor", "user:" + _sha(EMAIL).hex()[:32]),
    "error-code-16-hex-upper": ("error_code", _sha(EMAIL).hex()[:16].upper()),
    "verify-output": ("stdout:found", _sha(NAME).hex()[20:36]),
}


@pytest.mark.parametrize("case", list(TRUNCATED))
def test_truncated_digest_is_found_in_every_column(
    case: str, leak_parts: Parts, needles: Needles
) -> None:
    # Q-6 widened: the windows are looked up in every value, not only hex columns.
    column, text = TRUNCATED[case]
    stack = leak_parts.haystack("t", column, "5", text)
    found = [(hit.kind, hit.length) for hit in leak_parts.search(needles, [stack])]
    if ("sha256", 16) not in found:
        pytest.fail(f"the truncated digest in {column} was missed", pytrace=False)


# Precondition and needles.


def test_precondition_fails_on_a_prompt_that_collides_with_the_vocabulary(
    leak_needles: NeedlesFactory,
) -> None:
    # "requete" shares the 4-gram "requ" with the action "tool.requested".
    for values, vocabulary in (
        ({"sentence": "une requete de remboursement"}, VOCABULARY),
        ({"name": NAME}, (*VOCABULARY, "user:nerval")),
    ):
        try:
            leak_needles(values, vocabulary)
        except pytest.fail.Exception as error:
            if str(error) != PRECONDITION:
                pytest.fail(
                    "the precondition failed with another message", pytrace=False
                )
        else:
            pytest.fail("the precondition accepted a colliding prompt", pytrace=False)


@pytest.mark.parametrize("values", [{}, {"short": "abc"}], ids=["empty", "short"])
def test_needles_refuse_an_empty_or_short_value(
    values: dict[str, str], leak_needles: NeedlesFactory
) -> None:
    with pytest.raises(pytest.fail.Exception):
        leak_needles(values, VOCABULARY)


def test_labels_and_reprs_hold_no_matched_text(
    leak_parts: Parts, needles: Needles
) -> None:
    stack = leak_parts.haystack("tracechain.tracechain_entries", "attrs", "5", PROMPT)
    hits = leak_parts.search(needles, [stack])
    if not hits:
        pytest.fail("the prompt itself gave no hit", pytrace=False)
    shown = [repr(needles), repr(stack), *(hit.label for hit in hits)]
    shown.extend(repr(hit) for hit in hits)
    if any(needles.has_fragment(text) for text in shown):
        pytest.fail("a label or a repr holds a fragment of the prompt", pytrace=False)


def test_search_refuses_a_haystack_that_is_not_text(
    leak_parts: Parts, needles: Needles
) -> None:
    stack = leak_parts.haystack("t", "c", "1", b"nerval")
    with pytest.raises(pytest.fail.Exception):
        leak_parts.search(needles, [stack])


# Catalogue (deny by default).

ENTRIES_COLUMNS = [("seq", "bigint"), ("attrs", "jsonb"), ("ts", "text")]


def test_catalogue_reads_tables_and_skips_indexes_and_sequences(
    leak_parts: Parts,
) -> None:
    tables = leak_parts.check_catalogue(
        [("entries", "r"), ("entries_pkey", "i"), ("parted", "p"), ("counter", "S")],
        {"entries": ENTRIES_COLUMNS, "parted": [("n", "integer"), ("m", "smallint")]},
    )
    if tables != ["entries", "parted"]:
        pytest.fail(
            "the catalogue check did not keep exactly the two tables", pytrace=False
        )


@pytest.mark.parametrize("kind", ["v", "m", "f", "c", "t", "x"])
def test_catalogue_refuses_an_unknown_relation_kind(
    kind: str, leak_parts: Parts
) -> None:
    with pytest.raises(pytest.fail.Exception):
        leak_parts.check_catalogue(
            [("entries", "r"), ("other", kind)], {"entries": ENTRIES_COLUMNS}
        )


@pytest.mark.parametrize(
    "column_type", ["bytea", "character varying", "json", "numeric", "text[]"]
)
def test_catalogue_refuses_a_column_type_outside_the_list(
    column_type: str, leak_parts: Parts
) -> None:
    with pytest.raises(pytest.fail.Exception):
        leak_parts.check_catalogue(
            [("entries", "r")], {"entries": [*ENTRIES_COLUMNS, ("blob", column_type)]}
        )


@pytest.mark.parametrize(
    ("relations", "columns"),
    [
        ([], {}),
        ([("entries_pkey", "i")], {}),
        ([("entries", "r")], {}),
        ([("entries", "r")], {"entries": []}),
    ],
    ids=["no-relation", "index-only", "no-column-list", "empty-column-list"],
)
def test_catalogue_refuses_no_table_or_no_column(
    relations: list[tuple[str, str]],
    columns: dict[str, list[tuple[str, str]]],
    leak_parts: Parts,
) -> None:
    with pytest.raises(pytest.fail.Exception):
        leak_parts.check_catalogue(relations, columns)


# Output of verify.

LAST_HASH = "sha256:" + ("31415926" * 8)
VALID_LINE = (
    '{"result":"ok","entries":5,"last_seq":5,"last_entry_hash":"' + LAST_HASH + '"}\n'
)


def _verify_hits(
    parts: Parts, needles: Needles, stdout: str, stderr: str, last: str | None
) -> list[tuple[str, str, str, str]]:
    completed = subprocess.CompletedProcess(["tracechain", "verify"], 0, stdout, stderr)
    stacks = parts.verify_haystacks(completed, last)
    return [
        (hit.where, hit.column, hit.row, hit.kind)
        for hit in parts.search(needles, stacks)
    ]


OUTPUT_LEAKS: dict[str, tuple[str, str, tuple[str, str, str, str]]] = {
    "stdout-value": (
        '{"result":"ok","entries":5,"note":"camille.nerval"}\n',
        "",
        ("verify", "stdout:note", "1", "fragment"),
    ),
    "stdout-key": (
        '{"result":"ok","nerval":5}\n',
        "",
        ("verify", "stdout:key", "1", "fragment"),
    ),
    "stdout-duplicate-key": (
        '{"result":"ok","result":"nerval"}\n',
        "",
        ("verify", "stdout:result", "1", "fragment"),
    ),
    "stdout-escaped": (
        '{"result":"\\u006eerval"}\n',
        "",
        ("verify", "stdout:result", "1", "fragment"),
    ),
    "stdout-second-line": (
        VALID_LINE + "Camille Nerval\n",
        "",
        ("verify", "stdout", "2", "value"),
    ),
    "stdout-nested": (
        '{"result":{"who":"nerval"}}\n',
        "",
        ("verify", "stdout:result", "1", "fragment"),
    ),
    "stderr-value": (
        "",
        '{"result":"error","step":"connect","reason":"nerval"}\n',
        ("verify", "stderr:reason", "1", "fragment"),
    ),
    "stderr-text": (
        "",
        "Traceback: camille.nerval@exemple.test\n",
        ("verify", "stderr", "1", "value"),
    ),
}


@pytest.mark.parametrize("leak_id", list(OUTPUT_LEAKS))
def test_leak_in_the_output_of_verify_is_found(
    leak_id: str, leak_parts: Parts, needles: Needles
) -> None:
    stdout, stderr, expected = OUTPUT_LEAKS[leak_id]
    if expected not in _verify_hits(leak_parts, needles, stdout, stderr, LAST_HASH):
        pytest.fail(
            f"the leak {leak_id} in the output of verify was missed", pytrace=False
        )


def test_last_entry_hash_is_exempt_only_when_checked(
    leak_parts: Parts, needles: Needles
) -> None:
    # LAST_HASH holds digits of the IBAN: a fragment hit unless it is the checked hash.
    if _verify_hits(leak_parts, needles, VALID_LINE, "", LAST_HASH):
        pytest.fail("the checked last_entry_hash gave a hit", pytrace=False)
    expected = ("verify", "stdout:last_entry_hash", "1", "fragment")
    for last in (None, "sha256:" + "ab" * 32):
        if expected not in _verify_hits(leak_parts, needles, VALID_LINE, "", last):
            pytest.fail("an unchecked last_entry_hash was exempt", pytrace=False)


# Deny by default beyond the schema.


def test_relations_outside_the_schema_are_allowed_only_in_system_schemas(
    leak_parts: Parts,
) -> None:
    leak_parts.check_outside(
        [
            ("pg_catalog", "pg_class", "r"),
            ("information_schema", "tables", "v"),
            ("pg_toast", "pg_toast_1", "t"),
            ("tracechain", "tracechain_entries", "r"),
            ("public", "some_index", "i"),
            ("public", "some_sequence", "S"),
        ]
    )


@pytest.mark.parametrize("kind", ["r", "p", "v", "m", "f"])
def test_relation_holding_data_outside_the_schema_fails(
    kind: str, leak_parts: Parts
) -> None:
    with pytest.raises(pytest.fail.Exception):
        leak_parts.check_outside([("public", "stray", kind)])


# MD5 and SHA-1 (Victor, 2026-12-25): same substrings, forms and encodings as SHA-256.


def _digest(algorithm: str, text: str) -> bytes:
    data = text.encode("utf-8")
    if algorithm == "md5":
        return hashlib.md5(data, usedforsecurity=False).digest()
    return hashlib.sha1(data, usedforsecurity=False).digest()


BASE64_LENGTHS = {"md5": 22, "sha1": 27}
HEX_LENGTHS = {"md5": 32, "sha1": 40}
DIGEST_CASES = [
    (algorithm, form) for algorithm in ("md5", "sha1") for form in DIGEST_FORMS
]


@pytest.mark.parametrize(
    ("algorithm", "form"), DIGEST_CASES, ids=[f"{a}-{f}" for a, f in DIGEST_CASES]
)
def test_md5_and_sha1_of_a_value_are_found_in_every_form(
    algorithm: str, form: str, leak_parts: Parts, needles: Needles
) -> None:
    text = DIGEST_FORMS[form](_digest(algorithm, EMAIL))
    if form == "hex-prefixed":
        text = algorithm + ":" + _digest(algorithm, EMAIL).hex()
    length = HEX_LENGTHS[algorithm] if form.startswith("hex") else None
    expected = (algorithm, length or BASE64_LENGTHS[algorithm])
    if expected not in _hits(leak_parts, needles, text):
        pytest.fail(f"the {algorithm} digest in form {form} was missed", pytrace=False)


@pytest.mark.parametrize("algorithm", ["md5", "sha1"])
def test_md5_and_sha1_of_a_four_gram_and_of_three_characters(
    algorithm: str, leak_parts: Parts, needles: Needles
) -> None:
    if (algorithm, HEX_LENGTHS[algorithm]) not in _hits(
        leak_parts, needles, _digest(algorithm, "nerv").hex()
    ):
        pytest.fail(f"the {algorithm} of a 4-gram was missed", pytrace=False)
    found = _hits(leak_parts, needles, _digest(algorithm, "ner").hex())
    if any(kind == algorithm for kind, _ in found):
        pytest.fail(f"the {algorithm} of 3 characters gave a hit", pytrace=False)


@pytest.mark.parametrize("algorithm", ["md5", "sha1"])
def test_truncated_md5_and_sha1_are_found_at_any_offset(
    algorithm: str, leak_parts: Parts, needles: Needles
) -> None:
    digest = _digest(algorithm, EMAIL).hex()
    for start in (0, 7, len(digest) - 16):
        found = _hits(leak_parts, needles, "user:" + digest[start : start + 16])
        if (algorithm, 16) not in found:
            pytest.fail(
                f"a 16-hex window of the {algorithm} at offset {start} was missed",
                pytrace=False,
            )


# Hex and base64 of the clear value (Victor, 2026-12-25).

CLEAR = "camille.nerval"


def _clear_cases() -> dict[str, tuple[str, str, int]]:
    data = CLEAR.encode("utf-8")
    standard = base64.b64encode(data).decode("ascii")
    accented = "annulée".encode()
    # No substring of the prompt has "+" or "/" in its base64, so the URL-safe form
    # equals the standard one here; the translation is covered by the digest tests.
    urlsafe = base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")
    # Three bytes that encode to URL-safe characters only ("-__-"), then the value.
    special = base64.urlsafe_b64encode(b"\xfb\xff\xfe" + data).decode("ascii")
    if not set(special) & set("-_"):
        pytest.fail("the URL-safe case holds no - or _", pytrace=False)
    return {
        "hex-lower": (data.hex(), "hex", len(CLEAR)),
        "hex-upper": (data.hex().upper(), "hex", len(CLEAR)),
        "hex-odd-offset": ("a" + data.hex(), "hex", len(CLEAR)),
        "base64-padded": (standard, "base64", len(CLEAR)),
        "base64-unpadded": (standard.rstrip("="), "base64", len(CLEAR)),
        # A prefix of 0 to 3 characters: each of the four alignments is needed.
        **{
            f"base64-misaligned-{size}": ("Q" * size + standard, "base64", len(CLEAR))
            for size in range(4)
        },
        "base64-urlsafe": ("user:" + urlsafe, "base64", len(CLEAR)),
        "base64-urlsafe-special": (special, "base64", len(CLEAR)),
        "base64-accented": (
            base64.b64encode(accented).decode("ascii"),
            "base64",
            len("annulée"),
        ),
        "hex-four-characters": (b"nerv".hex(), "hex", 4),
    }


@pytest.mark.parametrize("case", list(_clear_cases()))
def test_hex_and_base64_of_the_clear_value_are_found(
    case: str, leak_parts: Parts, needles: Needles
) -> None:
    text, kind, length = _clear_cases()[case]
    if (kind, length) not in _hits(leak_parts, needles, text):
        pytest.fail(f"the clear value encoded as {case} was missed", pytrace=False)


def test_encoding_of_three_characters_is_not_a_hit(
    leak_parts: Parts, needles: Needles
) -> None:
    for text in (b"ner".hex(), base64.b64encode(b"ner").decode("ascii")):
        if any(
            kind in {"hex", "base64"} for kind, _ in _hits(leak_parts, needles, text)
        ):
            pytest.fail("the encoding of 3 characters gave a hit", pytrace=False)


def test_exempt_mode_skips_the_decoded_search(
    leak_parts: Parts, needles: Needles
) -> None:
    found = _hits(leak_parts, needles, CLEAR.encode().hex(), fragments="none")
    if any(kind in {"hex", "base64"} for kind, _ in found):
        pytest.fail("an exempt value was decoded and searched", pytrace=False)


@pytest.mark.parametrize(
    "word",
    [b"nerv".hex(), base64.b64encode(b"nerval").decode("ascii")],
    ids=["hex", "base64"],
)
def test_precondition_fails_on_an_encoded_needle_in_the_vocabulary(
    word: str, leak_needles: NeedlesFactory
) -> None:
    try:
        leak_needles({"name": NAME}, (*VOCABULARY, word))
    except pytest.fail.Exception as error:
        if str(error) != ENCODED_PRECONDITION:
            pytest.fail("the precondition failed with another message", pytrace=False)
    else:
        pytest.fail("the precondition accepted an encoded needle", pytrace=False)
