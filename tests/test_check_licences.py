"""TC-22: the licence check over fake distribution metadata."""

from collections.abc import Callable, Sequence
from importlib import metadata
from pathlib import Path

import check_licences
import pytest

OSI = "License :: OSI Approved :: "
MIT_CLASSIFIER = OSI + "MIT License"
GNU = OSI + "GNU "
LESSER = GNU + "Lesser General Public License "


def make_dist(
    tmp_path: Path,
    *,
    name: str = "fake-pkg",
    version: str = "1.0.0",
    expression: str | None = None,
    licence: str | None = None,
    classifiers: Sequence[str] = (),
) -> metadata.Distribution:
    folder = tmp_path / f"{name}-{version}.dist-info"
    folder.mkdir()
    lines = ["Metadata-Version: 2.4", f"Name: {name}", f"Version: {version}"]
    if expression is not None:
        lines.append(f"License-Expression: {expression}")
    if licence is not None:
        lines.append("License: " + licence.replace("\n", "\n        "))
    lines.extend(f"Classifier: {classifier}" for classifier in classifiers)
    (folder / "METADATA").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return metadata.PathDistribution(folder)


def exceptions_for(
    name: str = "fake-pkg", version: str = "1.0.0"
) -> dict[tuple[str, str], check_licences.LicenceException]:
    entry = check_licences.LicenceException(name, version, "found by hand", "test")
    return {(name, version): entry}


@pytest.mark.parametrize(
    "fields",
    [
        {"expression": "GPL-3.0-only"},
        {"expression": "GPL-2.0-or-later"},
        {"expression": "AGPL-3.0-only"},
        {"expression": "gpl-3.0-only"},
        {"expression": "MIT or GPL-3.0-only"},
        {"expression": "GPL-2.0-only WITH Classpath-exception-2.0"},
        {"expression": "MIT OR GPL-3.0-only"},
        {"expression": "MIT OR LicenseRef-x OR GPL-3.0-only"},
        {"expression": "(MIT OR Apache-2.0) AND AGPL-3.0-or-later"},
        {"expression": "LicenseRef-GPL"},
        {"expression": "MIT", "licence": "GPL"},
        {
            "expression": "MIT",
            "classifiers": [GNU + "General Public License v2 (GPLv2)"],
        },
        {"licence": "GPL"},
        {"licence": "GPLv2+"},
        {"licence": "GPLv3"},
        {"licence": "GPL3"},
        {"licence": "AGPL"},
        {"licence": "AGPLv3"},
        {"licence": "gpl-3.0"},
        {"licence": "GNU GPL v3"},
        {"licence": "GNU General Public License v3"},
        {"licence": "GNU Affero General Public License"},
        {"licence": "Dual licensed:\nGNU General\nPublic License"},
        {"licence": "GPLv3", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "MIT", "classifiers": [GNU + "Affero General Public License v3"]},
        {"classifiers": [GNU + "General Public License v3 (GPLv3)"]},
        {"classifiers": [GNU + "General Public License v3 or later (GPLv3+)"]},
        {"classifiers": [GNU + "Affero General Public License v3 or later (AGPLv3+)"]},
        {"classifiers": [MIT_CLASSIFIER, GNU + "General Public License (GPL)"]},
        # Review of ST4: lookalike or invisible characters cannot hide GPL.
        {"expression": "G\u200bPL-3.0-only"},
        {"expression": "\uff27\uff30\uff2c-3.0-only"},
        {
            "licence": "GNU\u2060 General Public License",
            "classifiers": [MIT_CLASSIFIER],
        },
        # Review of ST4: a licence classifier with another spelling is still searched.
        {
            "expression": "MIT",
            "classifiers": ["license :: OSI Approved :: GNU General Public License"],
        },
        {"expression": "MIT", "classifiers": ["License::GPL"]},
        # Security review of s01 (MIN-1): each input that passed now fails as GPL.
        {"licence": "GNU Public License", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "General Public License v3", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "GNUGPLv3", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "G\u0420L-3.0", "classifiers": [MIT_CLASSIFIER]},
        {"expression": "G\u0420L-3.0-only", "classifiers": [MIT_CLASSIFIER]},
        {
            "classifiers": [
                MIT_CLASSIFIER,
                "Licence :: OSI Approved :: GNU General Public License v3",
            ]
        },
        # Variants of the same inputs.
        {"licence": "GNU Affero Public License", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "General-Public-License", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "GNU/GPL", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "GNUAGPL", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "GPLv", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "GPLv\u0417", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "\u0262\u1d18\u029f", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "\u0391G\u03a1L", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "\u050c\u03a1L", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "\u13c0\u13e2\u13de", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "\uab90\uabb2\uabae", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "G\u0301PL", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "G\u2800PL", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "G\u3164PL", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "GNU G\u0435neral Public License", "classifiers": [MIT_CLASSIFIER]},
        {"expression": "MIT", "classifiers": ["Topic :: GNU GPL v3"]},
        {
            "expression": "MIT",
            "classifiers": ["Lizenz :: GNU General Public License v3"],
        },
    ],
)
def test_gpl_and_agpl_fail_even_with_an_exception(
    tmp_path: Path, fields: dict[str, object]
) -> None:
    dist = make_dist(tmp_path, **fields)  # type: ignore[arg-type]

    result = check_licences.check_distribution(dist, exceptions_for())

    assert not result.passed
    assert result.verdict == "FAIL (GPL or AGPL)"


@pytest.mark.parametrize(
    "fields",
    [
        {"expression": "MIT"},
        {"expression": "Apache-2.0"},
        {"expression": "BSD-2-Clause"},
        {"expression": "BSD-3-Clause"},
        {"expression": "ISC"},
        {"expression": "PSF-2.0"},
        {"expression": "MPL-2.0"},
        {"expression": "LGPL-2.1-only"},
        {"expression": "LGPL-2.1-or-later"},
        {"expression": "LGPL-3.0-only"},
        {"expression": "LGPL-3.0-or-later"},
        {"expression": "Apache-2.0 OR BSD-2-Clause"},
        {"expression": "MIT AND (Apache-2.0 OR BSD-3-Clause)"},
        {"expression": "(MIT OR ISC) AND LGPL-3.0-or-later"},
        {"expression": "mit OR apache-2.0"},
        {"licence": "MIT"},
        {"licence": "  mit license  "},
        {"licence": "Apache 2.0"},
        {"licence": "Apache-2.0"},
        {"licence": "Apache License 2.0"},
        {"licence": "BSD-3-Clause"},
        {"licence": "BSD 3-Clause"},
        {"licence": "ISC"},
        {"licence": "LGPL-3.0-only"},
        {"licence": "LGPL-3.0-only", "classifiers": [LESSER + "v3 (LGPLv3)"]},
        {"licence": "MIT", "classifiers": ["License :: Other/Proprietary License"]},
        {"classifiers": [MIT_CLASSIFIER]},
        {"classifiers": [MIT_CLASSIFIER, "Programming Language :: Python :: 3"]},
        {"classifiers": [OSI + "BSD License"]},
        {"classifiers": [OSI + "Apache Software License"]},
        {"classifiers": [OSI + "ISC License (ISCL)"]},
        {"classifiers": [OSI + "Python Software Foundation License"]},
        {"classifiers": [OSI + "Mozilla Public License 2.0 (MPL 2.0)"]},
        {"classifiers": [LESSER + "v2 or later (LGPLv2+)"]},
        {"classifiers": [LESSER + "v3 or later (LGPLv3+)"]},
        {"classifiers": [MIT_CLASSIFIER, OSI + "Apache Software License"]},
    ],
)
def test_allowed_licences_pass(tmp_path: Path, fields: dict[str, object]) -> None:
    dist = make_dist(tmp_path, **fields)  # type: ignore[arg-type]

    result = check_licences.check_distribution(dist, {})

    assert result.passed
    assert result.verdict == "PASS"


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"licence": ""},
        {"licence": "LGPL"},
        {"licence": "Proprietary"},
        {"licence": "MIT OR Apache-2.0"},
        {"expression": ""},
        {"expression": "Zlib"},
        {"expression": "LicenseRef-custom", "classifiers": [MIT_CLASSIFIER]},
        {"expression": "LicenseRef-custom", "licence": "MIT"},
        {"expression": "Apache-2.0 WITH LLVM-exception"},
        {"expression": "MIT AND Zlib"},
        {"expression": "Zlib AND MIT OR Zlib"},
        {"expression": "MIT OR"},
        {"expression": "MIT Apache-2.0"},
        {"expression": "(MIT"},
        {"expression": "MIT)"},
        {"expression": "(" * 5000 + "MIT" + ")" * 5000},
        {"classifiers": ["License :: Other/Proprietary License"]},
        {"classifiers": ["License :: OSI Approved"]},
        {"classifiers": [MIT_CLASSIFIER, "License :: Other/Proprietary License"]},
        # Review of ST4: non-ASCII lookalikes are never folded into an allowed licence.
        {"expression": "B\u017fD-3-Clause"},
        {"expression": "I\u017fC"},
        {"expression": "\uff2d\uff29\uff34"},
        {"licence": "I\u017fc"},
        {"licence": "mit licen\u017fe"},
        # D93, Victor's decision: an unknown identifier fails even inside OR.
        {"expression": "MIT OR LicenseRef-x"},
        {"expression": "LicenseRef-x OR MIT"},
        {"expression": "MIT AND (Apache-2.0 OR LicenseRef-other)"},
        {"expression": "MIT OR LicenseRef-other AND LicenseRef-more"},
        {"expression": "MIT OR Zlib"},
        {"expression": "Apache-2.0 WITH LLVM-exception OR MIT"},
        {"expression": "MIT OR (Apache-2.0 WITH LLVM-exception)"},
        # V-4 c, Victor's decision: a present free text that is not recognised fails,
        # with no fallback to the classifiers.
        {"licence": "see the LICENSE file", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "UNKNOWN", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "MIT\nsee LICENSE", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "\uff2d\uff29\uff34", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "M\u0406T", "classifiers": [MIT_CLASSIFIER]},
        # m4 of the security review: SPDX operators are upper case only.
        {"expression": "mit or apache-2.0"},
        {"expression": "MIT and ISC"},
        {"expression": "MIT Or ISC"},
        {"expression": "MIT aNd ISC"},
        {"expression": "Apache-2.0 With LLVM-exception"},
        {"expression": "Apache-2.0 with LLVM-exception"},
        {"expression": "(MIT OR ISC) and Apache-2.0"},
        {"expression": "or"},
        {"expression": "MIT OR or"},
        {"licence": "LGPL", "classifiers": [LESSER + "v3 (LGPLv3)"]},
        {"licence": "GNU LGPL", "classifiers": [MIT_CLASSIFIER]},
        {
            "licence": "GNU Lesser General Public License",
            "classifiers": [MIT_CLASSIFIER],
        },
    ],
)
def test_missing_or_unknown_licence_fails(
    tmp_path: Path, fields: dict[str, object]
) -> None:
    dist = make_dist(tmp_path, **fields)  # type: ignore[arg-type]

    result = check_licences.check_distribution(dist, {})

    assert not result.passed
    assert result.verdict == "FAIL (no allowed licence)"


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"licence": "Proprietary"},
        {"expression": "Zlib"},
        {"expression": "MIT OR LicenseRef-x"},
        {"licence": "see the LICENSE file", "classifiers": [MIT_CLASSIFIER]},
        {"licence": "M\u0406T", "classifiers": [MIT_CLASSIFIER]},
    ],
)
def test_exception_covers_one_exact_version(
    tmp_path: Path, fields: dict[str, object]
) -> None:
    dist = make_dist(tmp_path, name="Fake_Pkg", **fields)  # type: ignore[arg-type]

    assert not check_licences.check_distribution(dist, {}).passed
    covered = check_licences.check_distribution(dist, exceptions_for())
    assert covered.passed
    assert covered.verdict == "PASS (exception: found by hand)"
    assert not check_licences.check_distribution(
        dist, exceptions_for(version="1.0.1")
    ).passed


def test_repeated_free_text_fails_without_fallback(tmp_path: Path) -> None:
    folder = tmp_path / "fake_pkg-1.0.0.dist-info"
    folder.mkdir()
    lines = [
        "Metadata-Version: 2.4",
        "Name: fake-pkg",
        "Version: 1.0.0",
        "License: MIT",
        "License: MIT",
        f"Classifier: {MIT_CLASSIFIER}",
    ]
    (folder / "METADATA").write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = check_licences.check_distribution(metadata.PathDistribution(folder), {})

    assert not result.passed
    assert result.verdict == "FAIL (no allowed licence)"
    assert result.licence == "unrecognised: MIT | MIT"


GPL_ESCAPED_BEFORE_M1 = [
    {"licence": "GPLv3only"},
    {"licence": "AGPLv3only"},
    {"licence": "GPL3x"},
    {"licence": "LicenseGPL"},
    {"licence": "G.P.L. v3"},
    {"licence": "G P L v3"},
    {"licence": "GPLv2orlater"},
    {"licence": "GPL3only"},
    {"licence": "GPLversion3"},
    {"licence": "GNU General Public"},
    {"licence": "GNU General Pub. License"},
    # One form for each other rule of the collapsed search.
    {"licence": "Affero License v3"},
    {"licence": "GNU General Licence v3"},
    {"licence": "GNU Public"},
    {"expression": "LicenseRef-Gpl3only"},
    {"classifiers": [OSI + "G.P.L."]},
    {"licence": "G\u146dL"},
    {"licence": "\u13f3PL"},
    {"licence": "\u01e5pl"},
    # A "GPL" right after "Lesser" is still GPL, collapsed or not (the spaced form
    # already failed before M1 and pins the same choice).
    {"licence": "GNULesserGPL"},
    {"licence": "GNU Lesser GPL"},
]


@pytest.mark.parametrize("fields", GPL_ESCAPED_BEFORE_M1)
def test_collapsed_gpl_forms_fail_even_with_mit_and_an_exception(
    tmp_path: Path, fields: dict[str, object]
) -> None:
    # M1 / N-2 of the s01 review: each form but the last passed the GPL search before.
    extra = fields.get("classifiers", [])
    assert isinstance(extra, list)
    others = {key: value for key, value in fields.items() if key != "classifiers"}
    dist = make_dist(
        tmp_path,
        classifiers=[MIT_CLASSIFIER, *extra],
        **others,  # type: ignore[arg-type]
    )

    result = check_licences.check_distribution(dist, exceptions_for())

    assert not result.passed
    assert result.verdict == "FAIL (GPL or AGPL)"


@pytest.mark.parametrize(
    "licence",
    [
        next(iter(fields.values()))
        for fields in GPL_ESCAPED_BEFORE_M1
        if "classifiers" not in fields
    ],
)
def test_collapsed_gpl_forms_are_refused_in_the_exceptions_file(
    tmp_path: Path, licence: str, capsys: pytest.CaptureFixture[str]
) -> None:
    content = ENTRY.replace('"none"', f'"{licence}"')

    assert check_licences.run([], write(tmp_path, content)) == 2
    assert "GPL or AGPL" in capsys.readouterr().err


@pytest.mark.parametrize(
    "fields",
    [
        {"licence": "LGPL"},
        {"licence": "GNU LGPL v3"},
        {"licence": "GNU Library General Public License"},
        {"licence": "GNU Library or Lesser General Public License (LGPL)"},
        {"licence": "GNU Lesser-General-Public-License"},
        {"licence": "GNU L\u0435sser General Public License"},
        {"licence": "LGPL", "classifiers": [LESSER + "v3 (LGPLv3)"]},
        {"classifiers": [GNU + "Library or Lesser General Public License (LGPL)"]},
        {"classifiers": [GNU + "Lesser General Public License v2 (LGPLv2)"]},
        {"expression": "LGPL-2.0-only"},
        # M1 / N-2: the collapsed search still leaves LGPL alone.
        {"licence": "LGPLv3only"},
        {"licence": "LGPL3"},
        {"licence": "L.G.P.L. v3"},
        {"licence": "GNU LGPL"},
        {"licence": "GNULGPLv3"},
        {"licence": "GNULesserGeneralPublicLicense"},
        {"licence": "GNULibraryGeneralPublicLicense"},
        {"licence": "Lesser General Pub. License"},
        {"expression": "LicenseRef-LGPL3only"},
        {"expression": "LGPL-2.1-only AND LicenseRef-x"},
    ],
)
def test_lgpl_text_is_never_taken_for_gpl(
    tmp_path: Path, fields: dict[str, object]
) -> None:
    dist = make_dist(tmp_path, **fields)  # type: ignore[arg-type]

    without = check_licences.check_distribution(dist, {})
    assert not without.passed
    assert without.verdict == "FAIL (no allowed licence)"
    covered = check_licences.check_distribution(dist, exceptions_for())
    assert covered.passed
    assert covered.verdict == "PASS (exception: found by hand)"


# I2 (Victor): exact LGPL free text, with the identifier each one maps to.
LGPL_FREE_TEXT = {
    "LGPLv2.1": "LGPL-2.1-only",
    "LGPLv2.1+": "LGPL-2.1-or-later",
    "LGPLv3": "LGPL-3.0-only",
    "LGPLv3+": "LGPL-3.0-or-later",
    "GNU Lesser General Public License v2.1": "LGPL-2.1-only",
    "GNU Lesser General Public License v2.1 or later": "LGPL-2.1-or-later",
    "GNU Lesser General Public License v3": "LGPL-3.0-only",
    "GNU Lesser General Public License v3 or later": "LGPL-3.0-or-later",
}


@pytest.mark.parametrize(
    "variant", [str, str.upper, str.lower, lambda text: f"  {text.swapcase()} \t"]
)
@pytest.mark.parametrize("text", list(LGPL_FREE_TEXT))
def test_exact_lgpl_free_text_passes(
    tmp_path: Path, text: str, variant: Callable[[str], str]
) -> None:
    dist = make_dist(tmp_path, licence=variant(text))

    result = check_licences.check_distribution(dist, {})

    assert result.passed
    assert result.verdict == "PASS"
    assert result.licence == LGPL_FREE_TEXT[text]


@pytest.mark.parametrize(
    "licence",
    [
        "GPLv2.1",
        "GPLv2.1+",
        "GPLv3",
        "GPLv3+",
        "AGPLv3",
        "GNU General Public License v2.1",
        "GNU General Public License v2.1 or later",
        "GNU General Public License v3",
        "GNU General Public License v3 or later",
        "GNU Affero General Public License v3",
        "LGPLv3 or GPLv3",
        "LGPLv3+ OR GPL-3.0-or-later",
        "GNU Lesser General Public License v3 or GPLv3",
        "GNU Lesser GPL v3",
        # Cyrillic ER for P, with the L dropped.
        "G\u0420Lv3",
        # Cyrillic IE for the e of General, no Lesser.
        "GNU G\u0435neral Public License v3",
    ],
)
def test_gpl_lookalikes_of_the_lgpl_table_fail_as_gpl(
    tmp_path: Path, licence: str
) -> None:
    dist = make_dist(tmp_path, licence=licence)

    result = check_licences.check_distribution(dist, exceptions_for())

    assert not result.passed
    assert result.verdict == "FAIL (GPL or AGPL)"


@pytest.mark.parametrize(
    "licence",
    [
        "LGPLv3 only",
        "LGPL v3",
        "LGPLv2",
        "LGPLv3.0",
        "LGPLv3++",
        "LGPL-3",
        "GNU LGPL v3",
        "GNU Lesser General Public License v3+",
        "GNU Lesser General Public License version 3",
        "GNU Lesser General Public License v3 or later.",
        "GNU  Lesser General Public License v3",
        # Cyrillic letters inside an exact string: ASCII only, never recognised.
        "LG\u0420Lv3",
        "\u04c0GPLv3",
        "GNU L\u0435sser General Public License v3",
    ],
)
def test_near_misses_of_the_lgpl_table_stay_unrecognised(
    tmp_path: Path, licence: str
) -> None:
    dist = make_dist(tmp_path, licence=licence)

    result = check_licences.check_distribution(dist, {})

    assert not result.passed
    assert result.verdict == "FAIL (no allowed licence)"
    assert result.licence.startswith("unrecognised: ")


@pytest.mark.parametrize(
    "name",
    ["::error::forged", "##[error]forged", "fa\u212ae-pkg", "fake pkg", "-fake-pkg"],
)
def test_invalid_distribution_name_fails_and_never_starts_a_line(
    tmp_path: Path, name: str
) -> None:
    dist = make_dist(tmp_path, name=name, expression="MIT")

    result = check_licences.check_distribution(dist, {})

    assert not result.passed
    assert result.verdict == "FAIL (invalid name)"
    assert result.name.startswith("(invalid name: ")


def test_lookalike_name_is_not_covered_by_an_exception(tmp_path: Path) -> None:
    # U+212A KELVIN SIGN lowers to "k": the name must not match "fake-pkg".
    dist = make_dist(tmp_path, name="fa\u212ae-pkg")

    result = check_licences.check_distribution(dist, exceptions_for())

    assert not result.passed
    assert result.verdict == "FAIL (invalid name)"


def test_run_output_never_starts_with_metadata(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dist = make_dist(tmp_path, name="::error::forged", expression="MIT")

    assert check_licences.run([dist], write(tmp_path, "")) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("(invalid name: ")
    assert not any(line.lstrip().startswith(("::", "##[")) for line in lines)


def test_distribution_without_metadata_fails(tmp_path: Path) -> None:
    folder = tmp_path / "empty-1.0.0.dist-info"
    folder.mkdir()

    result = check_licences.check_distribution(metadata.PathDistribution(folder), {})

    assert not result.passed


def test_metadata_cannot_forge_output_lines(tmp_path: Path) -> None:
    dist = make_dist(tmp_path, licence="first\n::error::forged " + "x" * 500)

    result = check_licences.check_distribution(dist, {})

    assert "\n" not in result.licence
    assert len(result.licence) < 120


ENTRY = (
    '[[exception]]\nname = "Fake.Pkg"\nversion = "1.0.0"\n'
    'licence = "none"\nreason = "test"\n'
)


def write(tmp_path: Path, content: str) -> Path:
    path = tmp_path / "exceptions.toml"
    path.write_text(content, encoding="utf-8")
    return path


def test_run_prints_each_distribution_and_the_verdict(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = make_dist(tmp_path, name="good", expression="MIT")
    listed = make_dist(tmp_path)

    status = check_licences.run([good, listed], write(tmp_path, ENTRY))

    assert status == 0
    assert capsys.readouterr().out.splitlines() == [
        "fake-pkg 1.0.0 | (none) | PASS (exception: none)",
        "good 1.0.0 | MIT | PASS",
        "Licence check passed: 2 distributions",
    ]


def test_run_exits_1_on_a_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dists = [make_dist(tmp_path, name="good", expression="MIT"), make_dist(tmp_path)]

    assert check_licences.run(dists, write(tmp_path, "")) == 1
    assert "Licence check FAILED: 1 of 2 distributions" in capsys.readouterr().out


def test_run_fails_when_nothing_is_installed(tmp_path: Path) -> None:
    assert check_licences.run([], write(tmp_path, "")) == 1


@pytest.mark.parametrize(
    "content",
    [
        "not toml [",
        'other = "key"\n',
        'exception = "not a list"\n',
        'exception = ["not a table"]\n',
        ENTRY.replace('reason = "test"\n', ""),
        ENTRY + 'extra = "key"\n',
        ENTRY.replace('"test"', '""'),
        ENTRY.replace('"1.0.0"', "1"),
        ENTRY + ENTRY.replace("Fake.Pkg", "fake-pkg"),
        # Review of ST4: a GPL found by hand can never become an exception.
        ENTRY.replace('"none"', '"GPL-3.0-only"'),
        ENTRY.replace('"none"', '"GNU Affero General Public License v3"'),
        ENTRY.replace('"none"', '"\uff27\uff30\uff2c v3"'),
        # Security review of s01 (MIN-1): the broadened search applies here too.
        ENTRY.replace('"none"', '"G\u0420L-3.0-only"'),
        ENTRY.replace('"none"', '"GNU Public License"'),
        ENTRY.replace('"none"', '"GNUGPLv3"'),
        # Review of ST4: the name must be a valid distribution name.
        ENTRY.replace("Fake.Pkg", "fa\u212ae-pkg"),
        ENTRY.replace("Fake.Pkg", "::error::x"),
    ],
)
def test_malformed_exceptions_file_exits_2(
    tmp_path: Path, content: str, capsys: pytest.CaptureFixture[str]
) -> None:
    good = make_dist(tmp_path, expression="MIT")

    assert check_licences.run([good], write(tmp_path, content)) == 2
    assert "could not run" in capsys.readouterr().err


def test_missing_exceptions_file_exits_2(tmp_path: Path) -> None:
    assert check_licences.run([], tmp_path / "absent.toml") == 2


def test_main_rejects_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["check_licences.py", "--allow-all"])

    assert check_licences.main() == 2


def test_repository_exceptions_file_holds_the_v1_entry_only() -> None:
    exceptions = check_licences.load_exceptions(check_licences.EXCEPTIONS_PATH)

    assert list(exceptions) == [("jalonia-tracechain", "0.0.0")]
    assert (
        exceptions["jalonia-tracechain", "0.0.0"].licence
        == "none, all rights reserved (D09)"
    )
