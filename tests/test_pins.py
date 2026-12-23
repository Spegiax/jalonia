"""Pins of the CI workflows and of docker compose (s01), read as plain text.

No YAML parser: it would be a new dependency (D64). The checks are strict on purpose,
so a form they do not understand is reported as a problem rather than accepted.
"""

import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted(
    path
    for path in (ROOT / ".github" / "workflows").iterdir()
    if path.suffix in {".yml", ".yaml"}
)
COMPOSE = ROOT / "deploy" / "docker-compose.yml"

_PINNED_USES = re.compile(
    r"^\s*(?:- )?uses: [\w.-]+(?:/[\w.-]+)+@[0-9a-f]{40} +# v\d+(?:\.\d+)*$"
)
_USES = re.compile(r"\buses[\"']?\s*:")
_IMAGE = re.compile(r"^\s*image:\s*(\S+)\s*$", re.MULTILINE)
_DIGEST = re.compile(r"^postgres:\d+\.\d+-[a-z]+@sha256:[0-9a-f]{64}$")
_UV_VERSION = re.compile(r'^\s*version: "([^"]*)"\s*$')


def _code_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if not line.lstrip().startswith("#")]


def unpinned_uses(workflow: str) -> list[str]:
    """Every ``uses`` that is not a 40-hex SHA followed by a version comment."""
    return [
        line.strip()
        for line in _code_lines(workflow)
        if _USES.search(line) and not _PINNED_USES.match(line)
    ]


def setup_uv_versions(workflow: str) -> list[str | None]:
    """The ``version`` input of each setup-uv step, None when the step has none."""
    lines = _code_lines(workflow)
    versions: list[str | None] = []
    for position, line in enumerate(lines):
        if "uses: astral-sh/setup-uv@" not in line:
            continue
        column = line.index("uses:")
        version = None
        for following in lines[position + 1 :]:
            if following.strip() and len(following) - len(following.lstrip()) < column:
                break
            if found := _UV_VERSION.match(following):
                version = found.group(1)
        versions.append(version)
    return versions


def image_problems(compose: str, workflow: str) -> list[str]:
    """Compose holds one digest-pinned image and the workflow services use it."""
    reference = _IMAGE.findall(compose)
    services = _IMAGE.findall(workflow)
    if len(reference) != 1 or not _DIGEST.match(reference[0]):
        return ["compose must hold one PostgreSQL image pinned by tag and digest"]
    if not services:
        return ["the workflow holds no PostgreSQL image"]
    return [image for image in services if image != reference[0]]


def _required_uv_version() -> str:
    with (ROOT / "pyproject.toml").open("rb") as stream:
        required = tomllib.load(stream)["tool"]["uv"]["required-version"]
    assert isinstance(required, str)
    assert required.startswith("=="), "required-version must be an exact pin"
    return required.removeprefix("==")


def test_workflows_exist() -> None:
    assert ROOT / ".github" / "workflows" / "ci.yml" in WORKFLOWS


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_actions_are_pinned_by_sha(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert "uses:" in text
    assert unpinned_uses(text) == []


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_setup_uv_installs_the_required_version(path: Path) -> None:
    versions = setup_uv_versions(path.read_text(encoding="utf-8"))
    assert versions
    assert set(versions) == {_required_uv_version()}


def test_ci_uses_the_compose_postgresql_image() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert image_problems(COMPOSE.read_text(encoding="utf-8"), workflow) == []


SHA = "a" * 40
IMAGE = f"postgres:1.2-trixie@sha256:{'b' * 64}"


@pytest.mark.parametrize(
    "line",
    [
        "      - uses: actions/checkout@v7",
        "      - uses: actions/checkout@main # v7.0.1",
        f"      - uses: actions/checkout@{SHA}",
        f"      - uses: actions/checkout@{SHA[:39]} # v7.0.1",
        f"      - uses: actions/checkout@{SHA} # latest",
        "      - {uses: actions/checkout@v7}",
        '      - "uses": actions/checkout@v7',
        "      - uses: docker://alpine:latest",
    ],
)
def test_an_unpinned_action_is_reported(line: str) -> None:
    assert unpinned_uses(line) == [line.strip()]


@pytest.mark.parametrize(
    ("inputs", "expected"),
    [
        ('          version: "0.0.1"\n', "0.0.1"),
        ("          enable-cache: false\n", None),
        ('      - run: true\n        version: "0.13.17"\n', None),
    ],
)
def test_a_wrong_or_missing_uv_version_is_seen(
    inputs: str, expected: str | None
) -> None:
    step = f"      - uses: astral-sh/setup-uv@{SHA} # v1\n        with:\n{inputs}"
    assert setup_uv_versions(step) == [expected]


@pytest.mark.parametrize(
    ("compose", "workflow"),
    [
        (f"image: {IMAGE}\n", f"image: {IMAGE[:-1]}c\n"),
        (f"image: {IMAGE}\n", "image: postgres:1.2-trixie\n"),
        (f"image: {IMAGE}\n", f"image: {IMAGE}\nimage: postgres:latest\n"),
        (f"image: {IMAGE}\n", ""),
        ("image: postgres:1.2-trixie\n", "image: postgres:1.2-trixie\n"),
        ("", f"image: {IMAGE}\n"),
    ],
)
def test_a_diverging_or_undigested_image_is_reported(
    compose: str, workflow: str
) -> None:
    assert image_problems(compose, workflow) != []
