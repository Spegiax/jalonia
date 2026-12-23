"""Check the licence of every installed distribution, deny by default (D64, D86, D93).

Usage: ``python scripts/check_licences.py`` (no argument).
Exit status: 0 all distributions pass, 1 at least one fails, 2 the check could not run
(unreadable exceptions file or unexpected argument).
"""

import re
import sys
import tomllib
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

EXCEPTIONS_PATH = Path(__file__).with_name("licence-exceptions.toml")

ALLOWED = (
    "MIT",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "Apache-2.0",
    "ISC",
    "PSF-2.0",
    "MPL-2.0",
    "LGPL-2.1-only",
    "LGPL-2.1-or-later",
    "LGPL-3.0-only",
    "LGPL-3.0-or-later",
)
_ALLOWED_FOLDED = frozenset(identifier.casefold() for identifier in ALLOWED)

# Exact free-text ``License`` values, compared trimmed and case-insensitive.
_FREE_TEXT = {
    **{identifier.casefold(): identifier for identifier in ALLOWED},
    "mit license": "MIT",
    "apache 2.0": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "bsd 3-clause": "BSD-3-Clause",
    # I2 (Victor): LGPL only when the version and "only" or "or later" are certain.
    # "LGPL", "GNU LGPL" and "GNU Lesser General Public License" stay unrecognised.
    "lgplv2.1": "LGPL-2.1-only",
    "lgplv2.1+": "LGPL-2.1-or-later",
    "lgplv3": "LGPL-3.0-only",
    "lgplv3+": "LGPL-3.0-or-later",
    "gnu lesser general public license v2.1": "LGPL-2.1-only",
    "gnu lesser general public license v2.1 or later": "LGPL-2.1-or-later",
    "gnu lesser general public license v3": "LGPL-3.0-only",
    "gnu lesser general public license v3 or later": "LGPL-3.0-or-later",
}

_OSI = "License :: OSI Approved :: "
_LESSER = _OSI + "GNU Lesser General Public License "
_CLASSIFIERS = {
    _OSI + "MIT License": "MIT",
    _OSI + "BSD License": "BSD-3-Clause",
    _OSI + "Apache Software License": "Apache-2.0",
    _OSI + "ISC License (ISCL)": "ISC",
    _OSI + "Python Software Foundation License": "PSF-2.0",
    _OSI + "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    _LESSER + "v2 or later (LGPLv2+)": "LGPL-2.1-or-later",
    _LESSER + "v3 (LGPLv3)": "LGPL-3.0-only",
    _LESSER + "v3 or later (LGPLv3+)": "LGPL-3.0-or-later",
}

# GPL and AGPL, never LGPL: the word must not be preceded by a letter. Searched on the
# text folded by _gpl_text (lowercase, ASCII lookalikes mapped, single spaces).
_GPL = re.compile(
    r"(?<![a-z0-9])a?gpl(?:v?[0-9][0-9.]*|v)?(?![a-z0-9])"
    r"|gnu (?:affero )?(?:general )?public licen[cs]e"
)
# Searched on the same text collapsed to its ASCII letters and digits: spaces,
# punctuation and every character left non-ASCII by the folding are removed first.
# Deny side, false positives accepted, no right boundary. It matches:
# - "gpl" anywhere unless right after "l" ("GPLv3only", "AGPLv3only", "LicenseGPL",
#   "G.P.L. v3", "GNU Lesser GPL"); "LGPL" never matches;
# - "affero", "gnugeneral" and "gnupublic" anywhere ("GNU General Pub. License");
# - "generalpub" unless right after "lesser" or "library" (LGPL).
# It does not cover: a GPL letter written with a lookalike missing from _LOOKALIKES
# (the collapse removes it, so "G?L" becomes "gl"); a name spelt out in another way
# ("Gen. Pub. Lic."); "GPL" glued to a word that ends in "l" ("ModelGPLv3",
# "OriginalGPL"; spaced, "Model GPL v3" is caught); "LGPL", "Lesser General
# Public" or "Library General Public" however they are meant. Such a text is still
# unrecognised, so it fails unless Victor approves an exception entry, whose licence
# is found by hand.
_GPL_SQUASHED = re.compile(
    r"(?<!l)gpl|affero|gnugeneral|gnupublic|(?<!lesser)(?<!library)generalpub"
)
# Non-ASCII letters that look like the ASCII letters and digits of the GPL patterns
# (Cyrillic, Greek, Armenian, Cherokee, Coptic, Lisu, IPA small capitals), mapped
# before the search. The table is applied before and after case folding, so its keys
# keep their case (Greek capital NU looks like N, small nu like v).
# A lookalike missing from this table cannot make a licence pass either: no non-ASCII
# SPDX identifier, free text or classifier is ever recognised, so the distribution
# fails unless Victor approves an exception entry, whose licence is found by hand.
_LOOKALIKE_SOURCES = {
    "A": "\u0410\u0391\ua4ee",
    "B": "\u0412\u0392\ua4d0",
    "C": "\u0421\ua4da",
    "E": "\u0415\u0395\ua4f0",
    "G": "\u050c\u13c0\u13f3\ua4d6",
    "I": "\u0406\u0399",
    "L": "\u13de\u2cd0\ua4e1\u14aa",
    "N": "\u039d\ua4e0",
    "O": "\u041e\u039f\u0555\ua4f3",
    "P": "\u0420\u03a1\u13e2\u146d\u2ca2\ua4d1",
    "R": "\u13a1\ua4e3",
    "S": "\u0405\u13da\ua4e2",
    "U": "\u054d\ua4f4",
    "V": "\u0474\u13d9\ua4e6",
    "Y": "\u0423\u03a5\u04ae\ua4ec",
    "a": "\u0430\u0251\u03b1",
    "b": "\u044c\u0185",
    "c": "\u0441\u03c2\u1d04",
    "e": "\u0435\u04bd\u1d07",
    "g": "\u01e5\u0261\u0262\u050d\u0581",
    "i": "\u0456\u03b9\u0131",
    "l": "\u04c0\u04cf\u029f\u2cd1\u01c0",
    "n": "\u0578\u0274\u043f",
    "o": "\u043e\u03bf\u1d0f\u0585",
    "p": "\u0440\u03c1\u1d18",
    "r": "\u0433\u0280",
    "s": "\u0455\ua731",
    "u": "\u03c5\u057d\u1d1c\u028b",
    "v": "\u03bd\u0475\u1d20",
    "y": "\u0443\u04af\u03b3",
    "3": "\u0417\u0437\u01b7\u0292",
}
_LOOKALIKES = str.maketrans(
    {
        lookalike: target
        for target, lookalikes in _LOOKALIKE_SOURCES.items()
        for lookalike in lookalikes
    }
)
# Invisible characters that NFKC keeps and that are not format characters (Cf).
_INVISIBLE = frozenset("\u115f\u1160\u3164\uffa0\u2800")

_SPDX_TOKEN = re.compile(r"[()]|[^\s()]+")
# ASCII only: no Unicode case folding can turn a lookalike into an allowed identifier.
_SPDX_IDENTIFIER = re.compile(r"[A-Za-z0-9.+:-]+")
# PEP 508 distribution name, ASCII only. Such a name cannot start a GitHub Actions
# workflow command ("::") at the start of an output line.
_DIST_NAME = re.compile(r"[A-Za-z0-9]|[A-Za-z0-9][A-Za-z0-9._-]*[A-Za-z0-9]")
# Upper case only (SPDX): "mit or apache-2.0" or "MIT With x" fails. An operator
# word in any other case is never taken for an identifier either.
_SPDX_OPERATORS = frozenset({"AND", "OR", "WITH"})
_MAX_SPDX_TOKENS = 100
_MAX_SHOWN = 80
_EXCEPTION_KEYS = frozenset({"name", "version", "licence", "reason"})


class ExceptionsFileError(Exception):
    """The exceptions file cannot be read or does not have the expected shape."""


@dataclass(frozen=True)
class LicenceException:
    name: str
    version: str
    licence: str
    reason: str


@dataclass(frozen=True)
class Result:
    name: str
    version: str
    licence: str
    verdict: str
    passed: bool


ExceptionsByKey = Mapping[tuple[str, str], LicenceException]


def _normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _printable(value: str) -> str:
    """One bounded line: metadata is external input and ends up in CI logs."""
    line = " ".join("".join(c if c.isprintable() else " " for c in value).split())
    return line if len(line) <= _MAX_SHOWN else f"{line[:_MAX_SHOWN]}..."


def load_exceptions(path: Path) -> dict[tuple[str, str], LicenceException]:
    try:
        with path.open("rb") as stream:
            document = tomllib.load(stream)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ExceptionsFileError(f"cannot read {path.name}: {error}") from error

    unknown = sorted(set(document) - {"exception"})
    if unknown:
        raise ExceptionsFileError(f"{path.name}: unknown key {unknown}")
    entries = document.get("exception", [])
    if not isinstance(entries, list):
        raise ExceptionsFileError(
            f"{path.name}: 'exception' must be an array of tables"
        )

    exceptions: dict[tuple[str, str], LicenceException] = {}
    for position, entry in enumerate(entries, start=1):
        where = f"{path.name}: entry {position}"
        if not isinstance(entry, dict) or set(entry) != _EXCEPTION_KEYS:
            raise ExceptionsFileError(
                f"{where} must hold exactly {sorted(_EXCEPTION_KEYS)}"
            )
        if not all(
            isinstance(value, str) and value.strip() for value in entry.values()
        ):
            raise ExceptionsFileError(
                f"{where}: every value must be a non-empty string"
            )
        item = LicenceException(**entry)
        if not _DIST_NAME.fullmatch(item.name):
            raise ExceptionsFileError(f"{where}: name is not a valid distribution name")
        if _is_gpl([item.licence]):
            raise ExceptionsFileError(
                f"{where}: licence is GPL or AGPL, no exception can lift it"
            )
        key = (_normalise(item.name), item.version)
        if key in exceptions:
            raise ExceptionsFileError(f"{where} is a duplicate")
        exceptions[key] = item
    return exceptions


def _spdx_allowed(expression: str) -> bool:
    """True only for a well-formed expression whose identifiers are all allowed.

    OR is no escape: ``MIT OR LicenseRef-x`` fails (D93). GPL is searched separately.
    """
    tokens: list[str] = _SPDX_TOKEN.findall(expression)
    if not tokens or len(tokens) > _MAX_SPDX_TOKENS:
        return False
    position = 0

    def peek() -> str:
        return tokens[position] if position < len(tokens) else ""

    def take() -> str:
        nonlocal position
        token = peek()
        position += 1
        return token

    def identifier() -> str:
        token = take()
        if token.upper() in _SPDX_OPERATORS or not _SPDX_IDENTIFIER.fullmatch(token):
            raise ValueError("identifier expected")
        return token

    def operand() -> bool:
        if peek() == "(":
            take()
            value = any_of()
            if take() != ")":
                raise ValueError("closing parenthesis expected")
            return value
        value = identifier().casefold() in _ALLOWED_FOLDED
        if peek() == "WITH":
            take()
            identifier()
            return False
        return value

    def all_of() -> bool:
        value = operand()
        while peek() == "AND":
            take()
            # Parse first: the right operand is consumed whatever the left one is.
            right = operand()
            value = value and right
        return value

    def any_of() -> bool:
        value = all_of()
        while peek() == "OR":
            take()
            right = all_of()
            # D93, Victor's decision: an unknown identifier (or a WITH) fails even
            # inside OR, so every branch must be allowed, as with AND.
            value = value and right
        return value

    try:
        value = any_of()
    except ValueError:
        return False
    return value and position == len(tokens)


def _gpl_text(value: str) -> str:
    """Fold the text for the GPL search, so that no lookalike can hide GPL.

    Compatibility forms are folded (fullwidth letters), accents and other combining
    marks are dropped, invisible characters are dropped (zero-width space), the
    letters of _LOOKALIKES are mapped to ASCII, then the text is case folded.
    """
    decomposed = unicodedata.normalize("NFKD", value)
    visible = "".join(
        c
        for c in decomposed
        if unicodedata.category(c) not in ("Cf", "Mn", "Me") and c not in _INVISIBLE
    )
    # Twice: case folding can turn a letter into a lookalike (Cherokee small to
    # capital letters), and the table can give an ASCII capital.
    folded = visible.translate(_LOOKALIKES).casefold()
    folded = folded.translate(_LOOKALIKES).casefold()
    return " ".join(folded.split())


def _is_gpl(values: Iterable[str]) -> bool:
    for value in values:
        text = _gpl_text(value)
        if _GPL.search(text) or _GPL_SQUASHED.search(re.sub(r"[^a-z0-9]", "", text)):
            return True
    return False


def _licence_of(
    expressions: list[str], free_texts: list[str], classifiers: list[str]
) -> tuple[str, bool]:
    """Return the licence to show and whether it is in the allowed list."""
    if expressions:
        # A present expression is authoritative (PEP 639): no fallback.
        shown = _printable(" | ".join(expressions)) or "(empty License-Expression)"
        return shown, len(expressions) == 1 and _spdx_allowed(expressions[0])
    if free_texts:
        # V-4 c (Victor, after the security review): a present free text is
        # recognised or fails, with no fallback to the classifiers. ASCII only, so no
        # lookalike is ever recognised; an empty or repeated field is unrecognised.
        if len(free_texts) == 1 and free_texts[0].isascii():
            recognised = _FREE_TEXT.get(free_texts[0].strip().lower())
            if recognised is not None:
                return recognised, True
        text = _printable(" | ".join(free_texts)) or "(empty License)"
        return f"unrecognised: {text}", False
    if classifiers:
        identifiers = [_CLASSIFIERS.get(classifier) for classifier in classifiers]
        shown = " AND ".join(
            identifier or _printable(classifier)
            for identifier, classifier in zip(identifiers, classifiers, strict=True)
        )
        return shown, all(identifier in ALLOWED for identifier in identifiers)
    return "(none)", False


def check_distribution(
    dist: metadata.Distribution, exceptions: ExceptionsByKey
) -> Result:
    try:
        fields = dist.metadata
        name = str(fields.get("Name", "")).strip()
        version = str(fields.get("Version", "")).strip()
        expressions = [
            str(value) for value in fields.get_all("License-Expression") or []
        ]
        free_texts = [str(value) for value in fields.get_all("License") or []]
        all_classifiers = [
            str(item).strip() for item in fields.get_all("Classifier") or []
        ]
        classifiers = [
            value for value in all_classifiers if value.startswith("License ::")
        ]
    except Exception as error:
        # Any unreadable metadata is a failure, never a crash or a pass.
        return Result(
            "(unknown)",
            "(unknown)",
            "(none)",
            f"FAIL (unreadable: {type(error).__name__})",
            False,
        )

    licence, allowed = _licence_of(expressions, free_texts, classifiers)
    valid_name = bool(_DIST_NAME.fullmatch(name))
    if valid_name:
        shown_name = name
    else:
        # Starts with "(": metadata never controls the start of an output line.
        shown_name = f"(invalid name: {_printable(name)})" if name else "(unknown)"
    shown_version = _printable(version) or "(unknown)"

    def result(verdict: str, *, passed: bool) -> Result:
        return Result(shown_name, shown_version, licence, verdict, passed)

    # Every source is searched, whatever the order, and every classifier whatever its
    # spelling ("Licence :: ... GPL"); no exception lifts this failure.
    if _is_gpl([*expressions, *free_texts, *all_classifiers]):
        return result("FAIL (GPL or AGPL)", passed=False)
    if not name or not version:
        return result("FAIL (no name or version)", passed=False)
    if not valid_name:
        return result("FAIL (invalid name)", passed=False)
    if allowed:
        return result("PASS", passed=True)
    exception = exceptions.get((_normalise(name), version))
    if exception is not None:
        return result(f"PASS (exception: {_printable(exception.licence)})", passed=True)
    return result("FAIL (no allowed licence)", passed=False)


def check(
    distributions: Iterable[metadata.Distribution], exceptions: ExceptionsByKey
) -> list[Result]:
    results = [check_distribution(dist, exceptions) for dist in distributions]
    return sorted(results, key=lambda item: (item.name.lower(), item.version))


def run(distributions: Iterable[metadata.Distribution], exceptions_path: Path) -> int:
    try:
        exceptions = load_exceptions(exceptions_path)
    except ExceptionsFileError as error:
        print(f"Licence check could not run: {error}", file=sys.stderr)
        return 2
    results = check(distributions, exceptions)
    for item in results:
        print(f"{item.name} {item.version} | {item.licence} | {item.verdict}")
    failures = sum(not item.passed for item in results)
    if not results:
        print("Licence check FAILED: no installed distribution found")
        return 1
    if failures:
        print(f"Licence check FAILED: {failures} of {len(results)} distributions")
        return 1
    print(f"Licence check passed: {len(results)} distributions")
    return 0


def main() -> int:
    if sys.argv[1:]:
        print("Licence check could not run: it takes no argument", file=sys.stderr)
        return 2
    return run(metadata.distributions(), EXCEPTIONS_PATH)


if __name__ == "__main__":
    sys.exit(main())
