"""Canonical form of format 1 (contract B2): RFC 8785 (JCS) on restricted types.

Allowed values: exact ``str`` (valid Unicode), exact ``int`` in +-(2^53 - 1), ``bool``,
``None``, and exact ``dict`` whose keys are exact ``str`` made of ASCII characters only.
Within these limits, ``json.dumps`` with sorted keys, compact separators and
``ensure_ascii=False``, encoded as UTF-8, is the JCS form: ASCII keys sort the same in
code point order (Python) and in UTF-16 order (JCS), and integers in that range are
serialised by ECMAScript exactly as Python writes them.

Every refusal raises ``CanonicalFormError`` and nothing else. Its message names the
broken rule, never the refused value (a value may be personal data, D73).
"""

import json
import re

__all__ = ["MAX_DEPTH", "MAX_SAFE_INTEGER", "CanonicalFormError", "canonical_bytes"]

MAX_SAFE_INTEGER = 2**53 - 1
"""Largest integer allowed in the canonical form (``Number.MAX_SAFE_INTEGER``)."""

MAX_DEPTH = 32
"""Deepest nesting of objects allowed; the top-level object is at depth 1."""

# A lone surrogate (U+D800 to U+DFFF) is not valid Unicode: RFC 8785 section 3.2.2.2
# requires an error. Searched with a regex so that no exception holding the string is
# ever raised or chained.
_SURROGATE = re.compile("[\ud800-\udfff]")


class CanonicalFormError(ValueError):
    """A value cannot be put in canonical form.

    ``rule`` names the broken rule: ``type``, ``int_range``, ``key_type``,
    ``key_ascii``, ``invalid_unicode`` or ``depth`` here; callers may add their own
    (for example ``field_set`` for the hashed fields of an entry).
    """

    rule: str

    def __init__(self, rule: str) -> None:
        super().__init__(f"canonical form refused: rule {rule}")
        self.rule = rule

    def __reduce__(self) -> tuple[type[CanonicalFormError], tuple[str]]:
        return (type(self), (self.rule,))


def _checked_copy(value: object, depth: int) -> object:
    """Return a copy of ``value`` made of exact allowed types only, or raise.

    The copy is what ``json.dumps`` serialises, so a value changed by another thread
    after the check can never reach the output. The input is never modified.
    """
    # bool before int: bool is a subclass of int.
    if type(value) is bool or value is None:
        return value
    if type(value) is int:
        if not -MAX_SAFE_INTEGER <= value <= MAX_SAFE_INTEGER:
            raise CanonicalFormError("int_range") from None
        return value
    if type(value) is str:
        if _SURROGATE.search(value) is not None:
            raise CanonicalFormError("invalid_unicode") from None
        return value
    if type(value) is dict:
        if depth >= MAX_DEPTH:
            raise CanonicalFormError("depth") from None
        copy: dict[str, object] = {}
        for key, item in value.items():
            if type(key) is not str:
                raise CanonicalFormError("key_type") from None
            if not key.isascii():
                raise CanonicalFormError("key_ascii") from None
            copy[key] = _checked_copy(item, depth + 1)
        return copy
    raise CanonicalFormError("type") from None


def canonical_bytes(value: object) -> bytes:
    """Return the RFC 8785 canonical form of ``value``, encoded as UTF-8.

    Raises ``CanonicalFormError`` for any value outside the allowed types.
    Unicode is not normalised: JCS does not normalise (R10).
    """
    checked = _checked_copy(value, 0)
    text = json.dumps(
        checked,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return text.encode("utf-8")
