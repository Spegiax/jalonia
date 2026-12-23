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

# GPL and AGPL, never LGPL: the word must not be preceded by a letter.
_GPL = re.compile(
    r"(?<![a-z0-9])a?gpl(?:v?[0-9][0-9.]*)?(?![a-z0-9])"
    r"|gnu (?:affero )?general public licen[cs]e",
    re.IGNORECASE,
)

_SPDX_TOKEN = re.compile(r"[()]|[^\s()]+")
# ASCII only: no Unicode case folding can turn a lookalike into an allowed identifier.
_SPDX_IDENTIFIER = re.compile(r"[A-Za-z0-9.+:-]+")
# PEP 508 distribution name, ASCII only. Such a name cannot start a GitHub Actions
# workflow command ("::") at the start of an output line.
_DIST_NAME = re.compile(r"[A-Za-z0-9]|[A-Za-z0-9][A-Za-z0-9._-]*[A-Za-z0-9]")
_SPDX_OPERATORS = frozenset({"AND", "OR", "WITH", "and", "or", "with"})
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
        if token in _SPDX_OPERATORS or not _SPDX_IDENTIFIER.fullmatch(token):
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
        if peek() in ("WITH", "with"):
            take()
            identifier()
            return False
        return value

    def all_of() -> bool:
        value = operand()
        while peek() in ("AND", "and"):
            take()
            # Parse first: the right operand is consumed whatever the left one is.
            right = operand()
            value = value and right
        return value

    def any_of() -> bool:
        value = all_of()
        while peek() in ("OR", "or"):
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
    """Fold compatibility forms (fullwidth letters) and drop invisible format
    characters (zero-width space), so that neither can hide GPL from the search."""
    folded = unicodedata.normalize("NFKC", value)
    visible = "".join(c for c in folded if unicodedata.category(c) != "Cf")
    return " ".join(visible.split())


def _is_gpl(values: Iterable[str]) -> bool:
    return any(_GPL.search(_gpl_text(value)) for value in values)


def _licence_of(
    expressions: list[str], free_texts: list[str], classifiers: list[str]
) -> tuple[str, bool]:
    """Return the licence to show and whether it is in the allowed list."""
    if expressions:
        # A present expression is authoritative (PEP 639): no fallback.
        shown = _printable(" | ".join(expressions)) or "(empty License-Expression)"
        return shown, len(expressions) == 1 and _spdx_allowed(expressions[0])
    if len(free_texts) == 1 and free_texts[0].isascii():
        recognised = _FREE_TEXT.get(free_texts[0].strip().lower())
        if recognised is not None:
            return recognised, True
    if classifiers:
        identifiers = [_CLASSIFIERS.get(classifier) for classifier in classifiers]
        shown = " AND ".join(
            identifier or _printable(classifier)
            for identifier, classifier in zip(identifiers, classifiers, strict=True)
        )
        return shown, all(identifier in ALLOWED for identifier in identifiers)
    text = _printable(" | ".join(free_texts))
    return (f"unrecognised: {text}" if text else "(none)"), False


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
        # The GPL search also covers a licence classifier with another spelling
        # ("license::"), which the allowed table would otherwise never see.
        licence_like = [
            value
            for value in all_classifiers
            if _gpl_text(value).casefold().startswith("license")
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

    # Every source is searched, whatever the order; no exception lifts this failure.
    if _is_gpl([*expressions, *free_texts, *licence_like]):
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
