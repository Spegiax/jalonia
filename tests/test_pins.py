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


_EXPECTED_TRIGGERS = [
    "  pull_request:",
    "    branches: [develop]",
    "  push:",
    "    branches: [develop]",
]
_EXPECTED_PERMISSIONS = ["  contents: read"]
_PERMISSIONS_KEY = re.compile(r"\bpermissions[\"']?\s*:")
_JOB_KEY = re.compile(r"^\s*[\w-]+:\s*$")
_TIMEOUT = re.compile(r"^\s*timeout-minutes:\s*\d+\s*$")
_OR_TRUE = re.compile(r"\|\|\s*(?:true|:)(?![\w-])")
_HASHED_REQUIREMENT = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9.+!-]+(?: --hash=sha256:[0-9a-f]{64})+$"
)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _top_level_block(workflow: str, key: str) -> list[str] | None:
    """Non-blank code lines under a top-level ``key:``; None unless it appears once."""
    lines = _code_lines(workflow)
    starts = [i for i, line in enumerate(lines) if line.rstrip() == f"{key}:"]
    if len(starts) != 1:
        return None
    block: list[str] = []
    for line in lines[starts[0] + 1 :]:
        if line.strip() and _indent(line) == 0:
            break
        if line.strip():
            block.append(line.rstrip())
    return block


def trigger_problems(workflow: str) -> list[str]:
    """Only pull_request and push, both on develop: no other trigger."""
    problems = []
    code = "\n".join(_code_lines(workflow))
    if re.search(r"pull_request_target|workflow_dispatch|workflow_run", code):
        problems.append(
            "pull_request_target, workflow_dispatch or workflow_run is present"
        )
    if _top_level_block(workflow, "on") != _EXPECTED_TRIGGERS:
        problems.append("the triggers are not exactly pull_request and push on develop")
    return problems


def permission_problems(workflow: str) -> list[str]:
    """One top-level ``permissions: contents: read`` and no other permissions key."""
    problems = []
    if _top_level_block(workflow, "permissions") != _EXPECTED_PERMISSIONS:
        problems.append("top-level permissions are not exactly contents: read")
    keys = [line for line in _code_lines(workflow) if _PERMISSIONS_KEY.search(line)]
    if len(keys) != 1:
        problems.append(f"{len(keys)} permissions keys instead of 1")
    return problems


def _step_blocks(workflow: str, action: str) -> list[list[str]]:
    """The lines of each step that uses ``action``, from its ``uses`` line on."""
    lines = _code_lines(workflow)
    blocks = []
    for position, line in enumerate(lines):
        if f"uses: {action}@" not in line:
            continue
        column = line.index("uses:")
        block = [line]
        for following in lines[position + 1 :]:
            if following.strip() and _indent(following) < column:
                break
            block.append(following)
        blocks.append(block)
    return blocks


def steps_missing_input(workflow: str, action: str, setting: str) -> int:
    """How many steps using ``action`` lack the exact input line ``setting``."""
    return sum(
        1
        for block in _step_blocks(workflow, action)
        if not any(line.strip() == setting for line in block)
    )


def shell_problems(workflow: str) -> list[str]:
    """No continue-on-error, no ``|| true`` and no ``|| :``."""
    return [
        line.strip()
        for line in _code_lines(workflow)
        if "continue-on-error" in line or _OR_TRUE.search(line)
    ]


def jobs_without_timeout(workflow: str) -> list[str]:
    """Every job carries its own ``timeout-minutes``, at job level."""
    block = _top_level_block(workflow, "jobs")
    if not block:
        return ["no jobs block"]
    job_indent = _indent(block[0])
    jobs: dict[str, list[str]] = {}
    current: list[str] = []
    for line in block:
        if _indent(line) < job_indent:
            return [f"unexpected indentation: {line.strip()}"]
        if _indent(line) == job_indent:
            if not _JOB_KEY.match(line):
                return [f"unexpected job line: {line.strip()}"]
            current = jobs.setdefault(line.strip().removesuffix(":"), [])
            continue
        current.append(line)
    missing = []
    for name, body in jobs.items():
        level = _indent(body[0]) if body else -1
        if not any(_indent(line) == level and _TIMEOUT.match(line) for line in body):
            missing.append(name)
    return missing


def unhashed_requirements(requirements: str) -> list[str]:
    """Every requirement is an exact pin followed by at least one sha256 hash."""
    logical: list[str] = []
    pending = ""
    for raw in requirements.splitlines():
        line = raw.strip()
        if not pending and (not line or line.startswith("#")):
            continue
        if line.endswith("\\"):
            pending += line.removesuffix("\\").strip() + " "
            continue
        logical.append(pending + line)
        pending = ""
    if pending:
        logical.append(pending.strip())
    if not logical:
        return ["no requirement"]
    return [line for line in logical if not _HASHED_REQUIREMENT.match(line)]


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


CI = ROOT / ".github" / "workflows" / "ci.yml"
AUDIT_REQUIREMENTS = ROOT / ".github" / "requirements" / "pip-audit.txt"
AUDIT_INPUT = ROOT / ".github" / "requirements" / "pip-audit.in"
CHECKOUT = "actions/checkout"
SETUP_UV = "astral-sh/setup-uv"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_workflow_security_properties(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert trigger_problems(text) == []
    assert permission_problems(text) == []
    assert _step_blocks(text, CHECKOUT)
    assert steps_missing_input(text, CHECKOUT, "persist-credentials: false") == 0
    assert _step_blocks(text, SETUP_UV)
    assert steps_missing_input(text, SETUP_UV, "enable-cache: false") == 0
    assert shell_problems(text) == []
    assert jobs_without_timeout(text) == []


def test_every_audit_requirement_is_hashed() -> None:
    requirements = AUDIT_REQUIREMENTS.read_text(encoding="utf-8")
    assert unhashed_requirements(requirements) == []
    pins = [
        line.strip()
        for line in AUDIT_INPUT.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert pins == ["pip-audit==2.10.1"]
    assert re.search(r"^pip-audit==2\.10\.1 \\$", requirements, re.MULTILINE)


def _broken(old: str, new: str, count: int = 1) -> str:
    """A copy of ci.yml with ``old`` replaced; fails if ``old`` is not there."""
    text = CI.read_text(encoding="utf-8")
    assert old in text, f"the broken copy needs {old!r} in ci.yml"
    return text.replace(old, new, count)


_PR = "  pull_request:\n    branches: [develop]\n"


@pytest.mark.parametrize(
    "workflow",
    [
        _broken(_PR, "  pull_request_target:\n    branches: [develop]\n"),
        _broken(_PR, _PR + "  workflow_dispatch:\n"),
        _broken(_PR, _PR + "  schedule:\n    - cron: '0 0 * * *'\n"),
        _broken(_PR, "  pull_request:\n"),
        _broken(
            "  push:\n    branches: [develop]\n", "  push:\n    branches: [main]\n"
        ),
        _broken("on:\n", "'on':\n"),
        _broken("on:\n", "on: [pull_request, push]\nx:\n"),
        _broken("name: ci\n", "name: ci\non:\n  push:\n"),
    ],
)
def test_a_wrong_trigger_is_reported(workflow: str) -> None:
    assert trigger_problems(workflow) != []


@pytest.mark.parametrize(
    "workflow",
    [
        _broken("  contents: read\n", "  contents: write\n"),
        _broken("  contents: read\n", "  contents: read\n  id-token: write\n"),
        _broken("permissions:\n  contents: read\n", "permissions: write-all\n"),
        _broken("permissions:\n  contents: read\n", ""),
        _broken(
            "    timeout-minutes: 10\n",
            "    timeout-minutes: 10\n    permissions:\n      contents: read\n",
        ),
        _broken(
            "    timeout-minutes: 10\n",
            '    timeout-minutes: 10\n    "permissions": {}\n',
        ),
    ],
)
def test_a_wrong_permission_is_reported(workflow: str) -> None:
    assert permission_problems(workflow) != []


@pytest.mark.parametrize(
    ("workflow", "action", "setting"),
    [
        (
            _broken("persist-credentials: false", "persist-credentials: true"),
            CHECKOUT,
            "persist-credentials: false",
        ),
        (
            _broken("        with:\n          persist-credentials: false\n", ""),
            CHECKOUT,
            "persist-credentials: false",
        ),
        (
            _broken("enable-cache: false", "enable-cache: true"),
            SETUP_UV,
            "enable-cache: false",
        ),
        (
            _broken("          enable-cache: false\n", ""),
            SETUP_UV,
            "enable-cache: false",
        ),
    ],
)
def test_a_step_without_its_safe_input_is_reported(
    workflow: str, action: str, setting: str
) -> None:
    assert steps_missing_input(workflow, action, setting) == 1


@pytest.mark.parametrize(
    "workflow",
    [
        _broken(
            "      - run: uv sync --locked\n",
            "      - run: uv sync --locked\n        continue-on-error: true\n",
        ),
        _broken("uv run ruff check .", "uv run ruff check . || true"),
        _broken("uv run ruff check .", "uv run ruff check . ||true"),
        _broken("uv run ruff check .", "uv run ruff check . || :"),
        _broken('test "$ports"', 'test "$ports" -eq 0 || : ; test "$ports"'),
    ],
)
def test_an_ignored_failure_is_reported(workflow: str) -> None:
    assert shell_problems(workflow) != []


@pytest.mark.parametrize(
    "workflow",
    [
        _broken("    timeout-minutes: 10\n", ""),
        _broken("    timeout-minutes: 30\n", ""),
        _broken("    timeout-minutes: 10\n", "    timeout-minutes: ten\n"),
        _broken(
            "    timeout-minutes: 10\n", "    steps:\n      - timeout-minutes: 10\n"
        ),
        _broken("  lint:\n", "  lint: {}\n  other:\n"),
        _broken("jobs:\n", "workflow-jobs:\n"),
    ],
)
def test_a_job_without_timeout_is_reported(workflow: str) -> None:
    assert jobs_without_timeout(workflow) != []


def _broken_requirements(old: str, new: str) -> str:
    text = AUDIT_REQUIREMENTS.read_text(encoding="utf-8")
    assert old in text, f"the broken copy needs {old!r} in pip-audit.txt"
    return text.replace(old, new, 1)


_URLLIB3 = re.search(
    r"^urllib3==[^\n]*\\\n(?:    --hash=[^\n]*\n)+",
    AUDIT_REQUIREMENTS.read_text(encoding="utf-8"),
    re.MULTILINE,
)
assert _URLLIB3 is not None


@pytest.mark.parametrize(
    "requirements",
    [
        _broken_requirements(_URLLIB3.group(0), "urllib3==2.8.1\n"),
        _broken_requirements("urllib3==2.8.1", "urllib3>=2.8.1"),
        _broken_requirements("urllib3==2.8.1 \\", "urllib3 \\"),
        _broken_requirements("--hash=sha256:", "--hash=md5:"),
        _broken_requirements("--hash=sha256:", "--hash=sha256:0"),
        _broken_requirements("urllib3==2.8.1", "-e ./local\nurllib3==2.8.1"),
        _broken_requirements("urllib3==2.8.1", "--no-binary :all:\nurllib3==2.8.1"),
        "# only comments\n",
        "",
    ],
)
def test_an_unhashed_audit_requirement_is_reported(requirements: str) -> None:
    assert unhashed_requirements(requirements) != []
