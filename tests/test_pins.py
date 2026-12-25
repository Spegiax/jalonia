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
_ACTION = re.compile(r"^\s*(?:- )?uses: ([^@\s]+)@")
# Case-sensitive on purpose: GitHub resolves "Actions/Checkout" to the same action,
# and the input checks below look for these exact names.
_ALLOWED_ACTIONS = {"actions/checkout", "astral-sh/setup-uv"}
_IMAGE_KEY = re.compile(r"\bimage[\"']?\s*:")
_IMAGE = re.compile(r"^\s*image: (\S+)$")
_DIGEST = re.compile(r"^postgres:\d+\.\d+-[a-z]+@sha256:[0-9a-f]{64}$")
_UV_VERSION = re.compile(r'^\s*version: "([^"]*)"$')
_VERSION_KEY = re.compile(r"^\s*[\"']?version[\"']?\s*:")


def _code_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if not line.lstrip().startswith("#")]


def unpinned_uses(workflow: str) -> list[str]:
    """Every ``uses`` that is not a 40-hex SHA followed by a version comment."""
    return [
        line.strip()
        for line in _code_lines(workflow)
        if _USES.search(line) and not _PINNED_USES.match(line)
    ]


def unknown_actions(workflow: str) -> list[str]:
    """Every ``uses`` whose action is not one of the reviewed ones, spelled exactly."""
    problems = []
    for line in _code_lines(workflow):
        if not _USES.search(line):
            continue
        found = _ACTION.match(line)
        if not found or found.group(1) not in _ALLOWED_ACTIONS:
            problems.append(line.strip())
    return problems


def _with_children(block: list[str]) -> list[str]:
    """The direct children of the ``with:`` of a step block, stripped."""
    column = block[0].index("uses:")
    children: list[str] = []
    inside = False
    level: int | None = None
    for line in block[1:]:
        if not line.strip():
            continue
        if _indent(line) == column:
            inside = line.strip() == "with:"
            level = None
            continue
        if inside:
            level = _indent(line) if level is None else level
            if _indent(line) == level:
                children.append(line.strip())
    return children


def setup_uv_versions(workflow: str) -> list[str | None]:
    """The ``version`` input of each setup-uv step, None when it is not exactly one.

    The version must be a direct input under ``with:``: a ``version`` key anywhere
    else in the step (``env:`` for example) makes it None, not a second answer.
    """
    versions: list[str | None] = []
    for block in _step_blocks(workflow, "astral-sh/setup-uv"):
        mentions = [line for line in block[1:] if _VERSION_KEY.match(line)]
        version = None
        found = _UV_VERSION.match(mentions[0]) if len(mentions) == 1 else None
        if found and mentions[0].strip() in _with_children(block):
            version = found.group(1)
        versions.append(version)
    return versions


def _images(text: str) -> tuple[list[str], list[str]]:
    """The image references, and every ``image`` key line not in the exact form."""
    references: list[str] = []
    malformed: list[str] = []
    for line in _code_lines(text):
        if not _IMAGE_KEY.search(line):
            continue
        if found := _IMAGE.match(line):
            references.append(found.group(1))
        else:
            malformed.append(line.strip())
    return references, malformed


# YAML forms that could carry an image key the line regexes above do not see: a
# double-quoted key with an escape ("\x69mage"), an explicit key ("? image"), an
# anchor or an alias (a key spelled elsewhere), and the job container (an image too).
_KEY_DODGES = (
    (re.compile(r'"[^"]*\\[^"]*"\s*:'), "a double-quoted key with an escape"),
    (re.compile(r"(?:^|[\s{\[,])\?(?:\s|$)"), "an explicit ? key"),
    (re.compile(r"(?:^|\s)&[\w-]"), "a YAML anchor"),
    (re.compile(r"(?:^|[\s{\[,])\*[\w-]"), "a YAML alias"),
    (re.compile(r"<<\s*:"), "a YAML merge key"),
    (re.compile(r"\bcontainer[\"']?\s*:"), "a job container"),
)
# Victor, 2026-12-25 (s04 review V8): the database jobs run on PostgreSQL 16, 17 and 18.
_PG_MAJORS = ["16", "17", "18"]
_PG_ENTRY = re.compile(r"^- pg: (\d+)$")
_SERVICE_IMAGE = "image: ${{ matrix.image }}"
# No job-level if, env, container or other key: an if (matrix.pg == 18) would skip
# versions while the matrix still lists them.
_DATABASE_JOB_KEYS = [
    "name",
    "strategy",
    "runs-on",
    "timeout-minutes",
    "services",
    "steps",
]
# The steps after checkout, setup-uv and the sync: one pytest run, no if, no other key,
# exact marker and env. The DSN uses the POSTGRES_PASSWORD of the job's own service.
_DATABASE_RUNS = {
    "tests-linux": 'uv run pytest -m "not slow"',
    "slow-linux": "uv run pytest -m slow",
}
_DSN_LINE = re.compile(
    r"^TRACECHAIN_TEST_DSN: postgresql://postgres:(\S+)@127\.0\.0\.1:5432/tracechain_test$"
)
_MAJOR_LINE = "TRACECHAIN_TEST_PG_MAJOR: ${{ matrix.pg }}"
_RESTART_LINE = (
    "TRACECHAIN_TEST_PG_RESTART: docker restart ${{ job.services.postgres.id }}"
)
_COMPOSE_REFUSED = "compose must hold one PostgreSQL image pinned by tag and digest"


def key_dodges(text: str) -> list[str]:
    """Every code line in a YAML form the image check does not read."""
    return [
        f"{reason}: {line.strip()}"
        for line in _code_lines(text)
        for pattern, reason in _KEY_DODGES
        if pattern.search(line)
    ]


def _matrix_images(body: list[str]) -> list[tuple[str, str]] | None:
    """The (pg, image) entries of the job matrix; None for any other form.

    The only form understood is ``strategy:`` then ``matrix:`` holding ``include:``
    alone, each entry exactly ``- pg: N`` then ``image: <reference>``.
    """
    level = _indent(body[0])
    strategy = [
        i
        for i, line in enumerate(body)
        if _indent(line) == level and line.strip() == "strategy:"
    ]
    if len(strategy) != 1:
        return None
    block: list[str] = []
    for line in body[strategy[0] + 1 :]:
        if _indent(line) <= level:
            break
        block.append(line)
    matrix = [
        i
        for i, line in enumerate(block)
        if _indent(line) == level + 2 and line.strip() == "matrix:"
    ]
    if len(matrix) != 1:
        return None
    lines: list[str] = []
    for line in block[matrix[0] + 1 :]:
        if _indent(line) <= level + 2:
            break
        lines.append(line)
    if not lines or (_indent(lines[0]), lines[0].strip()) != (level + 4, "include:"):
        return None
    pairs = lines[1:]
    if not pairs or len(pairs) % 2:
        return None
    entries: list[tuple[str, str]] = []
    for pg_line, image_line in zip(pairs[::2], pairs[1::2], strict=True):
        pg = _PG_ENTRY.match(pg_line.strip())
        image = _IMAGE.match(image_line)
        if (
            not pg
            or not image
            or _indent(pg_line) != level + 6
            or _indent(image_line) != level + 8
        ):
            return None
        entries.append((pg.group(1), image.group(1)))
    return entries


def _database_step_problems(name: str, body: list[str]) -> list[str]:
    """After the sync, the job runs exactly its pytest step, unconditionally.

    Its keys are ``run`` and ``env`` only, so no ``if`` (``matrix.pg == 18``), no
    ``continue-on-error`` and no other marker or ``-k`` can drop a version or a test.
    """
    if name not in _DATABASE_RUNS:
        return [f"{name}: not a database job of the CI ({sorted(_DATABASE_RUNS)})"]
    steps = _job_steps(body)
    passwords = [
        line.strip().removeprefix("POSTGRES_PASSWORD: ")
        for line in body
        if line.strip().startswith("POSTGRES_PASSWORD: ")
    ]
    if steps is None or len(passwords) != 1:
        return [f"{name}: the database steps are not understood"]
    refused = [f"{name}: the steps after the sync are not exactly its pytest run"]
    if len(steps) != 4:
        return refused
    env = [_MAJOR_LINE] + ([_RESTART_LINE] if name == "slow-linux" else [])
    step = steps[3]
    step_env = step.get("env", [])
    dsn = _DSN_LINE.match(step_env[1]) if len(step_env) > 1 else None
    if (
        set(step) != {"run", "env"}
        or step["run"] != [_DATABASE_RUNS[name]]
        or step_env[0] != ""
        or not dsn
        or dsn.group(1) != passwords[0]
        or step_env[2:] != env
    ):
        return refused
    return []


def _job_image_problems(
    name: str, body: list[str], reference: str
) -> tuple[list[tuple[str, str]], list[str]]:
    """The matrix of a job holding an image, and what is wrong with it.

    The job keys are exactly ``_DATABASE_JOB_KEYS``, in this order, so no job-level
    ``if`` can skip a version. The job uses ``image: ${{ matrix.image }}`` as its only
    service image, right under
    ``services:`` then ``postgres:``. Its matrix lists PostgreSQL 16, 17 and 18 in this
    order, each pinned by tag and digest on its own major version, 18 being the
    compose image. A literal service image or any other expression is refused.
    """
    entries = _matrix_images(body)
    if entries is None:
        return [], [f"{name}: no matrix of PostgreSQL images in the exact form"]
    problems = []
    keys = [key.split(":")[0] for key in _job_keys(body)]
    if keys != _DATABASE_JOB_KEYS:
        problems.append(f"{name}: job keys {keys} instead of {_DATABASE_JOB_KEYS}")
    if [pg for pg, _ in entries] != _PG_MAJORS:
        problems.append(f"{name}: the matrix does not list exactly pg {_PG_MAJORS}")
    for pg, image in entries:
        if not _DIGEST.match(image) or not image.startswith(f"postgres:{pg}."):
            problems.append(f"{name}: pg {pg} is not pinned by tag and digest: {image}")
    if dict(entries).get("18") != reference:
        problems.append(f"{name}: the pg 18 image is not the compose image")
    problems += _database_step_problems(name, body)
    level = _indent(body[0])
    images = [line for line in body if _IMAGE_KEY.search(line)]
    service = [i for i, line in enumerate(body) if line.strip() == _SERVICE_IMAGE]
    if len(images) != len(entries) + 1 or len(service) != 1:
        problems.append(f"{name}: the service image is not exactly {_SERVICE_IMAGE}")
        return entries, problems
    at = service[0]
    where = [(_indent(body[i]), body[i].strip()) for i in range(at - 2, at + 1)]
    if at < 2 or where != [
        (level, "services:"),
        (level + 2, "postgres:"),
        (level + 4, _SERVICE_IMAGE),
    ]:
        problems.append(f"{name}: {_SERVICE_IMAGE} is not the postgres service image")
    return entries, problems


def image_problems(compose: str, workflow: str) -> list[str]:
    """Compose holds one digest-pinned image; the workflow runs it among 16, 17, 18.

    Every image key of the workflow belongs to a job that passes
    ``_job_image_problems``, and all these jobs list the same matrix.
    """
    reference, compose_malformed = _images(compose)
    if (
        compose_malformed
        or key_dodges(compose)
        or len(reference) != 1
        or not _DIGEST.match(reference[0])
    ):
        return [_COMPOSE_REFUSED]
    if dodges := key_dodges(workflow):
        return dodges
    jobs, problems = _jobs(workflow)
    if problems:
        return problems
    matrices: list[list[tuple[str, str]]] = []
    accounted = 0
    for name, body in jobs.items():
        images = [line for line in body if _IMAGE_KEY.search(line)]
        if not images:
            continue
        accounted += len(images)
        entries, found = _job_image_problems(name, body, reference[0])
        matrices.append(entries)
        problems += found
    if accounted != sum(1 for line in _code_lines(workflow) if _IMAGE_KEY.search(line)):
        problems.append("an image key outside a job")
    if not matrices:
        problems.append("the workflow holds no PostgreSQL image")
    holding = {
        name
        for name, body in jobs.items()
        if any(_IMAGE_KEY.search(line) for line in body)
    }
    if missing := sorted(set(_DATABASE_RUNS) - holding):
        problems.append(f"database jobs without their PostgreSQL matrix: {missing}")
    if any(matrix != matrices[0] for matrix in matrices):
        problems.append("the jobs do not list the same PostgreSQL images")
    return problems


# Documentation only (D100): these two patterns on both triggers, nothing broader.
_DOCS_ONLY = "    paths-ignore: ['docs/**', '**/*.md']"
_EXPECTED_TRIGGERS = [
    "  pull_request:",
    "    branches: [develop]",
    _DOCS_ONLY,
    "  push:",
    "    branches: [develop]",
    _DOCS_ONLY,
]
_EXPECTED_PERMISSIONS = ["  contents: read"]
_PERMISSIONS_KEY = re.compile(r"\bpermissions[\"']?\s*:")
_JOB_KEY = re.compile(r"^\s*[\w-]+:\s*$")
_TIMEOUT = re.compile(r"^\s*timeout-minutes:\s*\d+\s*$")
_OR_TRUE = re.compile(r"\|\|\s*(?:true|:|exit\s+0|echo)(?![\w-])")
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
    """Only pull_request and push, both on develop: no other trigger.

    Both ignore exactly ``docs/**`` and ``**/*.md`` (D100), so a change that touches
    any other file runs the whole CI.
    """
    problems = []
    code = "\n".join(_code_lines(workflow))
    if re.search(r"pull_request_target|workflow_dispatch|workflow_run", code):
        problems.append(
            "pull_request_target, workflow_dispatch or workflow_run is present"
        )
    if _top_level_block(workflow, "on") != _EXPECTED_TRIGGERS:
        problems.append(
            "the triggers are not exactly pull_request and push on develop,"
            " each with paths-ignore docs/** and **/*.md"
        )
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
    """How many steps using ``action`` lack the exact input ``setting`` under ``with:``.

    A step also counts when its key appears anywhere else in the step with another
    value (``env:`` for example), so a second spelling cannot hide a weak one.
    """
    key = setting.split(":")[0]
    return sum(
        1
        for block in _step_blocks(workflow, action)
        if setting not in _with_children(block)
        or any(key in line and line.strip() != setting for line in block[1:])
    )


_SHELL_KEY = re.compile(r"\b(?:shell|defaults)[\"']?\s*:")


def shell_problems(workflow: str) -> list[str]:
    """No continue-on-error, no ``|| true``, ``|| :``, ``|| exit 0`` or ``|| echo``.

    No shell but plain bash either.

    ``shell: bash`` runs ``bash -eo pipefail``; a custom template such as
    ``bash {0}`` or another shell would let a failing command inside a script pass.
    ``defaults:`` is refused so that the shell of a step is always written on it.
    """
    return [
        line.strip()
        for line in _code_lines(workflow)
        if "continue-on-error" in line
        or _OR_TRUE.search(line)
        or (_SHELL_KEY.search(line) and line.strip() != "shell: bash")
    ]


def _jobs(workflow: str) -> tuple[dict[str, list[str]], list[str]]:
    """The body lines of each job, and the problems that prevent reading them."""
    block = _top_level_block(workflow, "jobs")
    if not block:
        return {}, ["no jobs block"]
    job_indent = _indent(block[0])
    jobs: dict[str, list[str]] = {}
    current: list[str] = []
    for line in block:
        if _indent(line) < job_indent:
            return {}, [f"unexpected indentation: {line.strip()}"]
        if _indent(line) == job_indent:
            if not _JOB_KEY.match(line):
                return {}, [f"unexpected job line: {line.strip()}"]
            name = line.strip().removesuffix(":")
            if name in jobs:
                return {}, [f"job {name} is defined twice"]
            current = jobs.setdefault(name, [])
            continue
        current.append(line)
    return jobs, []


_STEP_KEY = re.compile(r"^([a-z][a-z-]*):(?: (.*))?$")


def _job_steps(body: list[str]) -> list[dict[str, list[str]]] | None:
    """Each step of a job body as {key: lines}; None for any form not understood.

    The first line of each key holds its inline value; the following lines are its
    nested content. Quoted keys, flow mappings and duplicate keys are not understood.
    """
    if not body:
        return None
    level = _indent(body[0])
    starts = [
        i
        for i, line in enumerate(body)
        if _indent(line) == level and line.strip() == "steps:"
    ]
    if len(starts) != 1:
        return None
    steps: list[dict[str, list[str]]] = []
    item = -1
    key = ""
    for line in body[starts[0] + 1 :]:
        if _indent(line) <= level:
            break
        if item < 0:
            item = _indent(line)
        text = line.strip()
        if _indent(line) == item:
            if not text.startswith("- "):
                return None
            steps.append({})
            text = text.removeprefix("- ")
        elif _indent(line) != item + 2:
            if not steps or not key or _indent(line) < item + 2:
                return None
            steps[-1][key].append(text)
            continue
        found = _STEP_KEY.match(text)
        if not steps or not found or found.group(1) in steps[-1]:
            return None
        key = found.group(1)
        steps[-1][key] = [found.group(2) or ""]
    return steps or None


_SYNC_STEPS = (
    {"run": ["uv sync --locked"]},
    {"run": ["uv sync --locked --all-groups"]},
)


def job_structure_problems(workflow: str) -> list[str]:
    """Every job: checkout, setup-uv, then ``uv sync --locked`` with nothing else.

    The sync step has no ``if`` and no other key, so a stale lock always fails the
    job. Checkout and setup-uv appear once per job. A script of several lines
    declares ``shell: bash``, so a failing command in the middle of it fails.
    """
    jobs, problems = _jobs(workflow)
    if problems:
        return problems
    for name, body in jobs.items():
        steps = _job_steps(body)
        if steps is None or len(steps) < 3:
            problems.append(f"{name}: steps not understood")
            continue
        uses = [step["uses"][0] for step in steps if "uses" in step]
        if len(uses) != 2:
            problems.append(
                f"{name}: {len(uses)} actions instead of checkout and setup-uv"
            )
        if not steps[0].get("uses", [""])[0].startswith("actions/checkout@"):
            problems.append(f"{name}: the first step is not actions/checkout")
        if not steps[1].get("uses", [""])[0].startswith("astral-sh/setup-uv@"):
            problems.append(f"{name}: the second step is not astral-sh/setup-uv")
        if steps[2] not in _SYNC_STEPS:
            problems.append(f"{name}: the third step is not a bare uv sync --locked")
        for step in steps:
            script = step.get("run", [""])
            if script[0][:1] in {"|", ">"} and step.get("shell") != ["bash"]:
                problems.append(
                    f"{name}: a script of several lines without shell: bash"
                )
    return problems


_EXPORT = (
    "uv export --locked --all-groups --no-emit-workspace --format requirements-txt"
    ' -o "$RUNNER_TEMP/requirements.txt"'
)
_EXPORT_GUARDS = [
    "grep -E '^psycopg==' \"$RUNNER_TEMP/requirements.txt\"",
    "grep -E '^pytest==' \"$RUNNER_TEMP/requirements.txt\"",
]


def audit_export_problems(workflow: str) -> list[str]:
    """The audit export is followed, in the same bash step, by its non-empty guards.

    pip-audit reports no vulnerability on an empty requirements file, so the audit
    would pass on nothing if the export lost the runtime or the development set.
    """
    jobs, problems = _jobs(workflow)
    steps = _job_steps(jobs.get("audit", [])) if not problems else None
    if steps is None:
        return problems or ["audit: steps not understood"]
    exports = [step for step in steps if _EXPORT in step.get("run", [])]
    if len(exports) != 1:
        return [f"audit: {len(exports)} export steps instead of 1"]
    step = exports[0]
    if step["run"][0] != "|" or step.get("shell") != ["bash"] or "if" in step:
        return ["audit: the export is not an unconditional bash script"]
    if step["run"][1:] != [_EXPORT, *_EXPORT_GUARDS]:
        return ["audit: the export is not followed by its guards alone"]
    return []


_UNLESS_CANCELLED = "${{ !cancelled() }}"
_MACOS_CHECKS = [
    'uv run pytest -m "not slow and not db"',
    'uv run pytest -m "slow and not db"',
    "uv run python scripts/check_licences.py",
]


def _job_keys(body: list[str]) -> list[str]:
    """The keys of a job body, in order, as written (``runs-on: x``)."""
    level = _indent(body[0]) if body else -1
    return [line.strip() for line in body if _indent(line) == level]


def macos_job_problems(workflow: str) -> list[str]:
    """One macOS job, so one runner: its checks are steps that each report a result.

    The job holds only runs-on, timeout-minutes and steps (no matrix, no job ``if``).
    After checkout, setup-uv and the bare sync, each check is a single ``run`` with
    ``if: ${{ !cancelled() }}`` and nothing else, so a failing check never skips the
    next one. Every other job runs on the literal ubuntu-26.04 runner.
    """
    jobs, problems = _jobs(workflow)
    if problems:
        return problems
    if "macos" not in jobs:
        return ["no macos job"]
    # Literal runners only: an expression or a matrix could put another job on macOS.
    others = [
        name
        for name, body in jobs.items()
        if name != "macos"
        and [key for key in _job_keys(body) if key.startswith("runs-on")]
        != ["runs-on: ubuntu-26.04"]
    ]
    if others:
        return [f"jobs not on a literal ubuntu-26.04 runner: {others}"]
    body = jobs["macos"]
    keys = [key.split(":")[0] for key in _job_keys(body)]
    if keys != ["runs-on", "timeout-minutes", "steps"]:
        return [f"macos: job keys {keys} instead of runs-on, timeout-minutes, steps"]
    if "runs-on: macos-26" not in _job_keys(body):
        return ["macos: not runs-on: macos-26"]
    steps = _job_steps(body)
    if steps is None or len(steps) < 3:
        return ["macos: steps not understood"]
    expected = [{"run": [check], "if": [_UNLESS_CANCELLED]} for check in _MACOS_CHECKS]
    if steps[2] != {"run": ["uv sync --locked --all-groups"]} or steps[3:] != expected:
        return ["macos: the steps are not the sync then the three checks"]
    return []


_IF_FALSE = re.compile(r"^\s*(?:- )?if:\s*(?:false|\$\{\{\s*false\s*\}\})\s*$")


def disabled_problems(workflow: str) -> list[str]:
    """No job or step is switched off with ``if: false``."""
    return [line.strip() for line in _code_lines(workflow) if _IF_FALSE.match(line)]


def matrix_problems(workflow: str) -> list[str]:
    """No ``fail-fast: true``; every job with a matrix declares ``fail-fast: false``."""
    problems = [
        line.strip()
        for line in _code_lines(workflow)
        if "fail-fast" in line and line.strip() != "fail-fast: false"
    ]
    jobs, errors = _jobs(workflow)
    if errors:
        return problems + errors
    for name, body in jobs.items():
        if not any(line.strip().startswith("matrix:") for line in body):
            continue
        level = _indent(body[0])
        strategy = [
            i
            for i, line in enumerate(body)
            if _indent(line) == level and line.strip() == "strategy:"
        ]
        children = []
        if len(strategy) == 1:
            for line in body[strategy[0] + 1 :]:
                if _indent(line) <= level:
                    break
                if _indent(line) == level + 2:
                    children.append(line.strip())
        if "fail-fast: false" not in children:
            problems.append(f"{name}: a matrix without strategy fail-fast: false")
    return problems


_AUDIT_RUNS = [
    "'uv pip install --no-config --require-hashes --no-deps --only-binary :all:"
    ' --python "$RUNNER_TEMP/audit-venv" -r .github/requirements/pip-audit.txt\'',
    '\'"$RUNNER_TEMP/audit-venv/bin/pip-audit" --strict --disable-pip --require-hashes'
    ' -r "$RUNNER_TEMP/requirements.txt"\'',
    '\'"$RUNNER_TEMP/audit-venv/bin/pip-audit" --strict --disable-pip --require-hashes'
    " -r .github/requirements/pip-audit.txt'",
]


def audit_run_problems(workflow: str) -> list[str]:
    """No ``uvx``; the hashed install, the audit and the self-audit are all there."""
    problems = [line.strip() for line in _code_lines(workflow) if "uvx" in line]
    jobs, errors = _jobs(workflow)
    steps = _job_steps(jobs.get("audit", [])) if not errors else None
    if steps is None:
        return problems + (errors or ["audit: steps not understood"])
    runs = [step["run"][0] for step in steps if "run" in step]
    problems += [f"audit: missing step {run}" for run in _AUDIT_RUNS if run not in runs]
    return problems


_LICENCE_STEP = {"run": ["uv run python scripts/check_licences.py"]}


def licence_step_problems(workflow: str) -> list[str]:
    """The licence check runs in the Linux licences job and in the macos job."""
    jobs, errors = _jobs(workflow)
    steps = _job_steps(jobs.get("licences", [])) if not errors else None
    if steps is None:
        return errors or ["licences: steps not understood"]
    if _LICENCE_STEP not in steps:
        return ["licences: no licence check step"]
    return macos_job_problems(workflow)


def uv_locked_problems(workflow: str) -> list[str]:
    """The top-level env is exactly ``UV_LOCKED: "1"``, set nowhere else.

    With it, every uv command refuses an out-of-date lock, so a step that runs after
    a failed sync cannot pass on a re-synced environment. A second ``UV_LOCKED`` line,
    under a job or a step, could switch it off.
    """
    problems = []
    if _top_level_block(workflow, "env") != ['  UV_LOCKED: "1"']:
        problems.append('the top-level env is not exactly UV_LOCKED: "1"')
    mentions = [line for line in _code_lines(workflow) if "UV_LOCKED" in line]
    if len(mentions) != 1:
        problems.append(f"{len(mentions)} UV_LOCKED lines instead of 1")
    return problems


def jobs_without_timeout(workflow: str) -> list[str]:
    """Every job carries its own ``timeout-minutes``, at job level."""
    jobs, problems = _jobs(workflow)
    if problems:
        return problems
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
    assert unknown_actions(text) == []
    assert job_structure_problems(text) == []
    assert disabled_problems(text) == []
    assert matrix_problems(text) == []
    assert uv_locked_problems(text) == []


def test_ci_audit_is_hashed_and_audits_itself() -> None:
    assert audit_run_problems(CI.read_text(encoding="utf-8")) == []


def test_ci_runs_the_licence_check_on_linux_and_macos() -> None:
    assert licence_step_problems(CI.read_text(encoding="utf-8")) == []


def test_ci_audit_never_runs_on_an_empty_export() -> None:
    assert audit_export_problems(CI.read_text(encoding="utf-8")) == []


def test_every_workflow_file_is_checked() -> None:
    # A file the checks above do not read must not be one GitHub could run.
    entries = sorted((ROOT / ".github" / "workflows").iterdir())
    assert entries
    assert [entry for entry in entries if entry not in WORKFLOWS] == []
    assert all(entry.is_file() for entry in entries)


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


def test_ci_skips_only_documentation_changes() -> None:
    triggers = _top_level_block(CI.read_text(encoding="utf-8"), "on")
    assert triggers is not None
    assert triggers.count(_DOCS_ONLY) == 2
    assert triggers[triggers.index("  pull_request:") + 2] == _DOCS_ONLY
    assert triggers[triggers.index("  push:") + 2] == _DOCS_ONLY


_IGNORE = "    paths-ignore: ['docs/**', '**/*.md']\n"


@pytest.mark.parametrize(
    "workflow",
    [
        _broken(_IGNORE, ""),
        _broken(_IGNORE, "", 2),
        _broken(_IGNORE, "    paths-ignore: ['**']\n"),
        _broken(_IGNORE, "    paths-ignore: ['docs/**', '**/*.md', '**/*.py']\n"),
        _broken(_IGNORE, "    paths-ignore: ['docs/**', '**/*.md', 'tests/**']\n"),
        _broken(_IGNORE, "    paths-ignore: ['docs/**', '**/*.md*']\n"),
        _broken(_IGNORE, "    paths-ignore: ['**/docs/**', '**/*.md']\n"),
        _broken(_IGNORE, "    paths-ignore: ['docs/**', '**/*.md']\n" * 2),
        _broken(_IGNORE, "    paths: ['packages/**']\n"),
        _broken(_IGNORE, _IGNORE + "    paths: ['packages/**']\n"),
        _broken(_IGNORE, '    paths-ignore: ["docs/**", "**/*.md"]\n'),
        _broken(_IGNORE, "    paths-ignore:\n      - 'docs/**'\n      - '**/*.md'\n"),
    ],
)
def test_a_broader_or_missing_docs_filter_is_reported(workflow: str) -> None:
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


# Added by the critical review of ST5 (level rule, 2026-12-24): each case below
# passed the previous checks while weakening the workflow.

_CHECKOUT_LINE = re.search(
    r"^      - uses: actions/checkout@[0-9a-f]{40} +# v[\d.]+\n",
    CI.read_text(encoding="utf-8"),
    re.MULTILINE,
)
assert _CHECKOUT_LINE is not None
_REFERENCE = _images(COMPOSE.read_text(encoding="utf-8"))[0][0]
_SYNC = "      - run: uv sync --locked\n"
_RUFF = "      - run: uv run ruff check .\n"


@pytest.mark.parametrize(
    "line",
    [
        f"      - uses: Actions/Checkout@{SHA} # v7.0.1",
        f"      - uses: actions/cache@{SHA} # v4.0.0",
        f"      - uses: actions/checkout/sub@{SHA} # v7.0.1",
        "      - uses: ./.github/actions/local",
        f"      - uses: docker://alpine@sha256:{'c' * 64}",
    ],
)
def test_an_unreviewed_action_is_reported(line: str) -> None:
    assert unknown_actions(line) == [line.strip()]


def test_a_reviewed_action_is_accepted() -> None:
    assert unknown_actions(f"      - uses: astral-sh/setup-uv@{SHA} # v1\n") == []


@pytest.mark.parametrize(
    "inputs",
    [
        '          version: "0.0.1"\n        env:\n          version: "0.13.17"\n',
        '          enable-cache: false\n        env:\n          version: "0.13.17"\n',
        '          version: "0.13.17"\n          version: "0.0.1"\n',
        '          version: "0.13.17"  # pinned\n',
        '          version: "0.13.17"\n        env:\n          version: "0.13.17"\n',
    ],
)
def test_a_uv_version_outside_with_or_doubled_is_none(inputs: str) -> None:
    step = f"      - uses: astral-sh/setup-uv@{SHA} # v1\n        with:\n{inputs}"
    assert setup_uv_versions(step) == [None]


def test_a_uv_version_hidden_in_env_is_reported_in_ci() -> None:
    workflow = _broken(
        '          version: "0.13.17"\n',
        '          version: "0.1.0"\n        env:\n          version: "0.13.17"\n',
    )
    assert None in setup_uv_versions(workflow)


@pytest.mark.parametrize(
    "workflow",
    [
        _broken(f"image: {_REFERENCE}\n", "image: postgres:latest  # see compose\n"),
        _broken(f"image: {_REFERENCE}\n", '"image": postgres:latest\n'),
        _broken(f"image: {_REFERENCE}\n", "image:  postgres:latest\n"),
        _broken(f"image: {_REFERENCE}\n", f"image: {_REFERENCE} # pinned\n"),
    ],
)
def test_an_image_in_another_form_is_reported(workflow: str) -> None:
    compose = COMPOSE.read_text(encoding="utf-8")
    assert image_problems(compose, workflow) != []


def test_a_compose_image_in_another_form_is_reported() -> None:
    compose = f"image: {_REFERENCE}\nimage: postgres:latest # other\n"
    assert image_problems(compose, CI.read_text(encoding="utf-8")) == [_COMPOSE_REFUSED]


@pytest.mark.parametrize(
    ("workflow", "action", "setting"),
    [
        (
            _broken(
                "          persist-credentials: false\n",
                "          persist-credentials: true\n"
                "        env:\n          persist-credentials: false\n",
            ),
            CHECKOUT,
            "persist-credentials: false",
        ),
        (
            _broken(
                "          persist-credentials: false\n",
                "          persist-credentials: false\n"
                "          persist-credentials: true\n",
            ),
            CHECKOUT,
            "persist-credentials: false",
        ),
        (
            _broken(
                "        with:\n          persist-credentials: false\n",
                "        env:\n          persist-credentials: false\n",
            ),
            CHECKOUT,
            "persist-credentials: false",
        ),
        (
            _broken(
                "          enable-cache: false\n",
                "          enable-cache: true\n"
                "        env:\n          enable-cache: false\n",
            ),
            SETUP_UV,
            "enable-cache: false",
        ),
    ],
)
def test_a_safe_input_outside_with_is_reported(
    workflow: str, action: str, setting: str
) -> None:
    assert steps_missing_input(workflow, action, setting) == 1


@pytest.mark.parametrize(
    "workflow",
    [
        _broken("        shell: bash\n", "        shell: bash {0}\n"),
        _broken("        shell: bash\n", "        shell: sh\n"),
        _broken("        shell: bash\n", "        shell: python\n"),
        _broken("        shell: bash\n", "        shell: 'bash'\n"),
        _broken("permissions:\n", "defaults:\n  run:\n    shell: bash\npermissions:\n"),
    ],
)
def test_a_shell_that_hides_a_failure_is_reported(workflow: str) -> None:
    assert shell_problems(workflow) != []


@pytest.mark.parametrize(
    "workflow",
    [
        _broken(_SYNC, ""),
        _broken(_SYNC, "      - run: uv sync\n"),
        _broken(_SYNC, "      - run: uv sync --frozen\n"),
        _broken(_SYNC, "      - run: uv sync --locked || true\n"),
        _broken(_SYNC, _SYNC + "        if: false\n"),
        _broken(_SYNC, _SYNC + "        if: ${{ !cancelled() }}\n"),
        _broken(_SYNC, _SYNC + "        env:\n          UV_FROZEN: 1\n"),
        _broken(_CHECKOUT_LINE.group(0), ""),
        _broken(_RUFF, _CHECKOUT_LINE.group(0) + _RUFF),
        _broken(_RUFF, f"      - uses: actions/checkout@{SHA} # v1\n" + _RUFF),
        _broken("        shell: bash\n        run: |\n", "        run: |\n"),
        _broken(_RUFF, "      - {run: uv run ruff check .}\n"),
        _broken(_RUFF, '      - "run": uv run ruff check .\n'),
        _broken(_RUFF, "      - run: uv run ruff check .\n        run: true\n"),
        _broken("    steps:\n", "    stages:\n"),
        _broken("    steps:\n", "    steps: []\n"),
    ],
)
def test_a_job_that_skips_or_weakens_the_locked_sync_is_reported(
    workflow: str,
) -> None:
    assert job_structure_problems(workflow) != []


_EXPORT_STEP = "      - name: Export the locked runtime and development dependencies\n"
_PYTEST_GUARD = "          grep -E '^pytest==' \"$RUNNER_TEMP/requirements.txt\"\n"


@pytest.mark.parametrize(
    "workflow",
    [
        _broken(_PYTEST_GUARD, ""),
        _broken(_PYTEST_GUARD, _PYTEST_GUARD.rstrip("\n") + " || true\n"),
        _broken(
            _PYTEST_GUARD,
            _PYTEST_GUARD + '          rm "$RUNNER_TEMP/requirements.txt"\n',
        ),
        _broken(_EXPORT_STEP, _EXPORT_STEP + "        if: ${{ !cancelled() }}\n"),
        _broken(
            "        shell: bash\n        run: |\n          uv export",
            "        run: |\n          uv export",
        ),
        _broken("uv export --locked --all-groups", "uv export --locked"),
        _broken("  audit:\n", "  dependency-audit:\n"),
    ],
)
def test_an_audit_that_could_run_on_nothing_is_reported(workflow: str) -> None:
    assert audit_export_problems(workflow) != []


def test_a_job_defined_twice_is_reported() -> None:
    assert jobs_without_timeout(_broken("  format:\n", "  lint:\n")) != []


def test_ci_runs_every_macos_check_in_one_job() -> None:
    assert macos_job_problems(CI.read_text(encoding="utf-8")) == []


_IF = "        if: ${{ !cancelled() }}\n"
_MAC_FAST = '      - run: uv run pytest -m "not slow and not db"\n'
_MAC_SLOW = '      - run: uv run pytest -m "slow and not db"\n'
_MAC_LICENCES = "      - run: uv run python scripts/check_licences.py\n" + _IF
_LICENCES_RUNNER = "macOS is checked in the macos job.\n    runs-on: ubuntu-26.04\n"
_LICENCES_MATRIX = (
    "macOS is checked in the macos job.\n    strategy:\n      fail-fast: false\n"
    "      matrix:\n        runner: [ubuntu-26.04, macos-26]\n"
    "    runs-on: ${{ matrix.runner }}\n"
)


@pytest.mark.parametrize(
    "workflow",
    [
        _broken(_MAC_FAST + _IF, _MAC_FAST),
        _broken(_MAC_SLOW + _IF, _MAC_SLOW),
        _broken(_MAC_SLOW + _IF, _MAC_SLOW + "        if: ${{ always() }}\n"),
        _broken(_MAC_SLOW + _IF, _MAC_SLOW + "        if: false\n"),
        _broken(_MAC_SLOW + _IF, _MAC_SLOW + _IF + "        timeout-minutes: 1\n"),
        _broken(_MAC_LICENCES, ""),
        _broken(_MAC_LICENCES, _MAC_LICENCES.replace(".py", ".py --help")),
        _broken(_MAC_FAST + _IF + _MAC_SLOW + _IF, _MAC_SLOW + _IF + _MAC_FAST + _IF),
        _broken(_MAC_FAST, '      - run: uv run pytest -m "not slow"\n'),
        _broken(
            "      - run: uv sync --locked --all-groups\n",
            "      - run: uv sync --locked\n",
        ),
        _broken("  macos:\n", "  tests-macos:\n"),
        _broken("    runs-on: macos-26\n", "    runs-on: macos-15\n"),
        _broken("    runs-on: macos-26\n", "    runs-on: macOS-26\n"),
        _broken("    runs-on: macos-26\n", "    if: false\n    runs-on: macos-26\n"),
        _broken(
            "    runs-on: macos-26\n",
            "    runs-on: macos-26\n    strategy:\n      fail-fast: false\n"
            "      matrix:\n        n: [1, 2]\n",
        ),
        _broken(
            "    runs-on: ubuntu-26.04\n    timeout-minutes: 30\n",
            "    runs-on: macos-26\n    timeout-minutes: 30\n",
        ),
        _broken(_LICENCES_RUNNER, _LICENCES_MATRIX),
        _broken(_LICENCES_RUNNER, "    runs-on: ${{ 'ubuntu-26.04' }}\n"),
    ],
)
def test_a_split_or_weakened_macos_job_is_reported(workflow: str) -> None:
    assert macos_job_problems(workflow) != []


# N-1 (Victor, 2026-12-24): accidental weakenings of the audit, of a step or job,
# of a matrix and of the licence check.

_AUDIT_SELF = (
    '      - run: \'"$RUNNER_TEMP/audit-venv/bin/pip-audit" --strict --disable-pip'
    " --require-hashes -r .github/requirements/pip-audit.txt'\n"
)
_AUDIT_PROJECT = '-r "$RUNNER_TEMP/requirements.txt"\''


@pytest.mark.parametrize(
    "workflow",
    [
        _broken(_AUDIT_SELF, "      - run: uvx pip-audit==2.10.1 -r x.txt\n"),
        _broken("--require-hashes --no-deps", "--no-deps"),
        _broken("--require-hashes " + _AUDIT_PROJECT, _AUDIT_PROJECT),
        _broken(
            "--require-hashes -r .github/requirements/pip-audit.txt'",
            "-r .github/requirements/pip-audit.txt'",
        ),
        _broken(_AUDIT_SELF + _IF, ""),
        _broken("  audit:\n", "  vulnerabilities:\n"),
    ],
)
def test_a_weakened_audit_is_reported(workflow: str) -> None:
    assert audit_run_problems(workflow) != []


@pytest.mark.parametrize(
    "workflow",
    [
        _broken(_RUFF, _RUFF + "        if: false\n"),
        _broken(_IF, "        if: false\n"),
        _broken(_IF, "        if: ${{ false }}\n"),
        _broken("  lint:\n    runs-on:", "  lint:\n    if: false\n    runs-on:"),
    ],
)
def test_a_disabled_step_or_job_is_reported(workflow: str) -> None:
    assert disabled_problems(workflow) != []


@pytest.mark.parametrize(
    "workflow",
    [
        _broken("uv run ruff check .", "uv run ruff check . || exit 0"),
        _broken("uv run ruff check .", "uv run ruff check . ||exit 0"),
        _broken("uv run ruff check .", "uv run ruff check . || echo lint failed"),
    ],
)
def test_an_exit_or_echo_after_a_failure_is_reported(workflow: str) -> None:
    assert shell_problems(workflow) != []


_LINT_RUNNER = "  lint:\n    runs-on: ubuntu-26.04\n"
_MATRIX = "      matrix:\n        n: [1, 2]\n"
_RUNNER = "    runs-on: ubuntu-26.04\n"


@pytest.mark.parametrize(
    "workflow",
    [
        _broken(_LINT_RUNNER, "  lint:\n    strategy:\n" + _MATRIX + _RUNNER),
        _broken(
            _LINT_RUNNER,
            "  lint:\n    strategy:\n      fail-fast: true\n" + _MATRIX + _RUNNER,
        ),
        _broken(
            _LINT_RUNNER,
            "  lint:\n    strategy:\n"
            + _MATRIX
            + "        fail-fast: false\n"
            + _RUNNER,
        ),
        _broken(
            _LINT_RUNNER,
            "  lint:\n    strategy:\n      fail-fast: ${{ false }}\n"
            + _MATRIX
            + _RUNNER,
        ),
    ],
)
def test_a_matrix_without_fail_fast_false_is_reported(workflow: str) -> None:
    assert matrix_problems(workflow) != []


_LINUX_LICENCES = (
    "      - run: uv run python scripts/check_licences.py\n\n  compose-config:"
)


@pytest.mark.parametrize(
    "workflow",
    [
        _broken(_LINUX_LICENCES, "\n  compose-config:"),
        _broken(_LINUX_LICENCES, _LINUX_LICENCES.replace("licences.py", "licenses.py")),
        _broken(_LINUX_LICENCES, _LINUX_LICENCES.replace("\n\n", "\n" + _IF + "\n")),
        _broken(_MAC_LICENCES, ""),
        _broken("  licences:\n", "  licence-check:\n"),
    ],
)
def test_a_removed_licence_check_is_reported(workflow: str) -> None:
    assert licence_step_problems(workflow) != []


_UV_LOCKED = 'env:\n  UV_LOCKED: "1"\n'


@pytest.mark.parametrize(
    "workflow",
    [
        _broken(_UV_LOCKED, ""),
        _broken(_UV_LOCKED, 'env:\n  UV_LOCKED: "0"\n'),
        _broken(_UV_LOCKED, "env:\n  UV_LOCKED: 0\n"),
        _broken(_UV_LOCKED, "env:\n  UV_LOCKED: 1\n"),
        _broken(_UV_LOCKED, 'env:\n  UV_LOCK: "1"\n'),
        _broken(_UV_LOCKED, 'env:\n  uv_locked: "1"\n'),
        _broken(_UV_LOCKED, _UV_LOCKED + '  UV_FROZEN: "1"\n'),
        _broken(_UV_LOCKED, "").replace(
            "  lint:\n    runs-on: ubuntu-26.04\n",
            "  lint:\n    runs-on: ubuntu-26.04\n    "
            + _UV_LOCKED.replace("\n  ", "\n      "),
        ),
        _broken(
            "  lint:\n    runs-on: ubuntu-26.04\n",
            '  lint:\n    runs-on: ubuntu-26.04\n    env:\n      UV_LOCKED: "0"\n',
        ),
        _broken(_SYNC, _SYNC + '        env:\n          UV_LOCKED: ""\n'),
    ],
)
def test_a_missing_or_weakened_uv_locked_is_reported(workflow: str) -> None:
    assert uv_locked_problems(workflow) != []


# PostgreSQL 16, 17 and 18 in the database jobs (Victor, 2026-12-25, s04 review V8;
# D80 allows 16 or later). The pg 18 reference is the compose image.

_PG16 = (
    "postgres:16.16-trixie"
    "@sha256:8c56a5f8982cf54400049fdfa1887ac6c3894f9a3c2e1c96646a69a7b9751084"
)
_PG17 = (
    "postgres:17.12-trixie"
    "@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57"
)
_PG18 = (
    "postgres:18.7-trixie"
    "@sha256:5bf055c7e002b432aea71501b03b09c53097f68e4456a87529efb48637fae579"
)
_ENTRY16 = f"          - pg: 16\n            image: {_PG16}\n"
_ENTRY17 = f"          - pg: 17\n            image: {_PG17}\n"
_ENTRY18 = f"          - pg: 18\n            image: {_PG18}\n"
_SERVICE_TAIL = (
    "        # The pg 18 reference is the one of deploy/docker-compose.yml"
    " (D80: 16 or later).\n"
    "        image: ${{ matrix.image }}\n"
)
_SERVICE = "      postgres:\n" + _SERVICE_TAIL
_OTHER_DIGEST = "c" * 64


def test_ci_runs_the_decided_postgresql_images() -> None:
    jobs, problems = _jobs(CI.read_text(encoding="utf-8"))
    assert problems == []
    expected = [("16", _PG16), ("17", _PG17), ("18", _PG18)]
    for name in ("tests-linux", "slow-linux"):
        assert _matrix_images(jobs[name]) == expected
        assert _SERVICE_IMAGE in [line.strip() for line in jobs[name]]
    assert _PG18 == _REFERENCE


_NOT_PINNED = "is not pinned by tag and digest"
_NOT_LISTED = "the matrix does not list exactly pg"
_NOT_FORM = "no matrix of PostgreSQL images in the exact form"
_NOT_SAME = "the jobs do not list the same PostgreSQL images"
_NOT_COMPOSE = "the pg 18 image is not the compose image"
_NOT_SERVICE = "the service image is not exactly"
_NOT_THERE = "is not the postgres service image"
_OUTSIDE = "an image key outside a job"


@pytest.mark.parametrize(
    ("workflow", "expected"),
    [
        # Tag without digest, in one job or in both.
        (_broken(f"image: {_PG16}\n", "image: postgres:16.16-trixie\n"), _NOT_PINNED),
        (
            _broken(f"image: {_PG17}\n", "image: postgres:17.12-trixie\n", 2),
            _NOT_PINNED,
        ),
        (_broken(f"image: {_PG18}\n", "image: postgres:18.7-trixie\n", 2), _NOT_PINNED),
        # Short digest, wrong algorithm, upper-case hex, no tag.
        (_broken(f"image: {_PG16}\n", f"image: {_PG16[:-1]}\n", 2), _NOT_PINNED),
        (_broken(f"image: {_PG17}\n", f"image: {_PG17}0\n", 2), _NOT_PINNED),
        (
            _broken(
                f"image: {_PG16}\n", f"image: {_PG16.replace('sha256', 'sha512')}\n"
            ),
            _NOT_PINNED,
        ),
        (_broken(f"image: {_PG17}\n", f"image: {_PG17.upper()}\n"), _NOT_PINNED),
        (
            _broken(f"image: {_PG16}\n", f"image: postgres@{_PG16.split('@')[1]}\n", 2),
            _NOT_PINNED,
        ),
        (_broken(f"image: {_PG16}\n", "image: postgres:latest\n", 2), _NOT_PINNED),
        # A version missing, in one job or in both.
        (_broken(_ENTRY16, ""), _NOT_LISTED),
        (_broken(_ENTRY17, "", 2), _NOT_LISTED),
        (_broken(_ENTRY18, "", 2), _NOT_LISTED),
        (_broken(_ENTRY16 + _ENTRY17 + _ENTRY18, "", 2), _NOT_FORM),
        # An extra version, before or after, in one job or in both.
        (
            _broken(
                _ENTRY16,
                f"          - pg: 15\n            image: postgres:15.9-trixie"
                f"@sha256:{_OTHER_DIGEST}\n" + _ENTRY16,
                2,
            ),
            _NOT_LISTED,
        ),
        (
            _broken(
                _ENTRY18,
                _ENTRY18
                + f"          - pg: 19\n            image: postgres:19.1-trixie"
                f"@sha256:{_OTHER_DIGEST}\n",
            ),
            _NOT_LISTED,
        ),
        (_broken(_ENTRY18, _ENTRY18 + _ENTRY18, 2), _NOT_LISTED),
        # Versions reordered, or a major version that does not match its image.
        (_broken(_ENTRY16 + _ENTRY17, _ENTRY17 + _ENTRY16, 2), _NOT_LISTED),
        (_broken("          - pg: 16\n", "          - pg: 17\n", 2), _NOT_LISTED),
        (_broken(f"image: {_PG16}\n", f"image: {_PG17}\n", 2), _NOT_PINNED),
        # Include differing between jobs: each list well formed, not the same.
        (_broken(_PG17, f"{_PG17.split('@')[0]}@sha256:{_OTHER_DIGEST}"), _NOT_SAME),
        (_broken(_PG16, f"postgres:16.15-trixie@sha256:{_OTHER_DIGEST}"), _NOT_SAME),
        # The pg 18 image is not the compose image, in both jobs.
        (
            _broken(_PG18, f"{_PG18.split('@')[0]}@sha256:{_OTHER_DIGEST}", 2),
            _NOT_COMPOSE,
        ),
        (
            _broken(_PG18, f"postgres:18.6-trixie@{_PG18.split('@')[1]}", 2),
            _NOT_COMPOSE,
        ),
        # Another expression, or a literal image, as the service image.
        (_broken(_SERVICE_IMAGE, "image: ${{ matrix.img }}"), _NOT_SERVICE),
        (_broken(_SERVICE_IMAGE, "image: ${{matrix.image}}", 2), _NOT_SERVICE),
        (
            _broken(_SERVICE_IMAGE, "image: ${{ matrix.image || 'postgres:latest' }}"),
            _NOT_SERVICE,
        ),
        (_broken(_SERVICE_IMAGE, "image: ${{ env.IMAGE }}", 2), _NOT_SERVICE),
        (_broken(_SERVICE_IMAGE, "image: ${{ matrix['image'] }}"), _NOT_SERVICE),
        (_broken(_SERVICE_IMAGE, "image: postgres:latest", 2), _NOT_SERVICE),
        (_broken(_SERVICE_IMAGE, f"image: {_PG18}", 2), _NOT_SERVICE),
        (_broken(_SERVICE_IMAGE, f"image: {_PG18}"), _NOT_SERVICE),
        (
            _broken(_SERVICE_IMAGE, _SERVICE_IMAGE + " # pinned by the matrix"),
            _NOT_SERVICE,
        ),
        # The matrix in another form.
        (_broken(_ENTRY16, f"          - {{pg: 16, image: {_PG16}}}\n"), _NOT_FORM),
        (
            _broken("        include:\n", "        exclude: []\n        include:\n"),
            _NOT_FORM,
        ),
        (
            _broken("        include:\n", "        include:\n          - pg: 16\n"),
            _NOT_FORM,
        ),
        (
            _broken(
                "      matrix:\n        include:\n",
                "      matrix:\n        image: [postgres:latest]\n        include:\n",
            ),
            _NOT_FORM,
        ),
        (
            _broken(
                "      matrix:\n", "      matrix: ${{ fromJSON(vars.PG) }}\n  x:\n"
            ),
            _NOT_FORM,
        ),
        (_broken("    strategy:\n", "    strategy: {}\n    x:\n"), _NOT_FORM),
        (
            _broken(
                _ENTRY16, _ENTRY16.replace("            image", "              image")
            ),
            _NOT_FORM,
        ),
        # The service image elsewhere, or a second image in the job.
        (_broken(_SERVICE, "      db:\n" + _SERVICE_TAIL), _NOT_THERE),
        (
            _broken(
                _SERVICE, _SERVICE + "      cache:\n        image: postgres:latest\n"
            ),
            _NOT_SERVICE,
        ),
        (
            _broken(
                "    services:\n",
                f"    services:\n      cache:\n        image: {_PG18}\n",
            ),
            _NOT_SERVICE,
        ),
        (
            _broken(
                _SERVICE,
                "      postgres:\n        env:\n          image: ${{ matrix.image }}\n",
            ),
            _NOT_THERE,
        ),
        # An image key outside a job.
        (_broken(_UV_LOCKED, _UV_LOCKED + "  image: postgres:latest\n"), _OUTSIDE),
    ],
)
def test_a_wrong_postgresql_matrix_is_reported(workflow: str, expected: str) -> None:
    problems = image_problems(COMPOSE.read_text(encoding="utf-8"), workflow)
    assert any(expected in problem for problem in problems), problems


_ESCAPE = "a double-quoted key with an escape"
_EXPLICIT = "an explicit ? key"
_ANCHOR = "a YAML anchor"
_ALIAS = "a YAML alias"
_MERGE = "a YAML merge key"
_CONTAINER = "a job container"


@pytest.mark.parametrize(
    ("workflow", "expected"),
    [
        # Each form below holds an image key the line regexes would not see.
        (
            _broken(_SERVICE, _SERVICE + '        "\\x69mage": postgres:latest\n'),
            _ESCAPE,
        ),
        (
            _broken(_SERVICE, _SERVICE + '        "im\\u0061ge": postgres:latest\n'),
            _ESCAPE,
        ),
        (
            _broken(
                _SERVICE, _SERVICE + "        ? image\n        : postgres:latest\n"
            ),
            _EXPLICIT,
        ),
        (
            _broken(_SERVICE, _SERVICE + "        {? image : postgres:latest}\n"),
            _EXPLICIT,
        ),
        (
            _broken(_UV_LOCKED, _UV_LOCKED + "  NAME: &key image\n").replace(
                _SERVICE, _SERVICE + "        *key : postgres:latest\n", 1
            ),
            _ALIAS,
        ),
        (
            _broken(_SERVICE, "      postgres: &service\n" + _SERVICE_TAIL)
            + "  other:\n    services:\n      postgres: *service\n",
            _ANCHOR,
        ),
        (_broken(_SERVICE, _SERVICE + "        <<: {}\n"), _MERGE),
        (
            _broken(
                "    timeout-minutes: 10\n",
                "    timeout-minutes: 10\n    container: postgres:latest\n",
            ),
            _CONTAINER,
        ),
        (
            _broken(
                "    timeout-minutes: 10\n",
                "    timeout-minutes: 10\n    'container':\n"
                "      image: postgres:latest\n",
            ),
            _CONTAINER,
        ),
    ],
)
def test_an_image_key_in_a_form_not_read_is_reported(
    workflow: str, expected: str
) -> None:
    problems = image_problems(COMPOSE.read_text(encoding="utf-8"), workflow)
    assert any(problem.startswith(expected + ": ") for problem in problems), problems


@pytest.mark.parametrize(
    "line",
    [
        '    "\\x69mage": postgres:latest\n',
        "    ? image\n    : postgres:latest\n",
        "    x: &k image\n    *k : postgres:latest\n",
    ],
)
def test_a_compose_image_key_in_a_form_not_read_is_reported(line: str) -> None:
    compose = COMPOSE.read_text(encoding="utf-8").replace(
        "    environment:\n", line + "    environment:\n", 1
    )
    assert line in compose
    assert key_dodges(compose) != []
    assert image_problems(compose, CI.read_text(encoding="utf-8")) == [_COMPOSE_REFUSED]


def test_the_real_workflow_and_compose_have_no_unread_form() -> None:
    assert key_dodges(CI.read_text(encoding="utf-8")) == []
    assert key_dodges(COMPOSE.read_text(encoding="utf-8")) == []


_TESTS_NAME = "    name: tests-linux (pg ${{ matrix.pg }})\n"
_SLOW_NAME = "    name: slow-linux (pg ${{ matrix.pg }})\n"
_JOB_KEYS = "job keys"


@pytest.mark.parametrize(
    "workflow",
    [
        _broken(_TESTS_NAME, _TESTS_NAME + "    if: ${{ matrix.pg == 18 }}\n"),
        _broken(_SLOW_NAME, _SLOW_NAME + "    if: ${{ matrix.pg != 16 }}\n"),
        _broken(_TESTS_NAME, _TESTS_NAME + '    "if": ${{ matrix.pg == 18 }}\n'),
        _broken(_TESTS_NAME, _TESTS_NAME + "    needs: lint\n"),
        _broken(_TESTS_NAME, _TESTS_NAME + "    env:\n      PGOPTIONS: -c fsync=off\n"),
        _broken(_TESTS_NAME, ""),
        # Keys in another order: runs-on moved before name.
        _broken(
            "  tests-linux:\n" + _TESTS_NAME,
            "  tests-linux:\n    runs-on: ubuntu-26.04\n" + _TESTS_NAME,
        ).replace(
            "    runs-on: ubuntu-26.04\n    timeout-minutes: 10\n    services:",
            "    timeout-minutes: 10\n    services:",
            1,
        ),
    ],
)
def test_a_database_job_with_another_key_is_reported(workflow: str) -> None:
    problems = image_problems(COMPOSE.read_text(encoding="utf-8"), workflow)
    assert any(_JOB_KEYS in problem for problem in problems), problems


# Replaces the minimal workflows of s01, which were refused only because they held
# no jobs block: each copy below starts from ci.yml.
@pytest.mark.parametrize(
    ("compose", "workflow", "expected"),
    [
        (None, _broken(_PG18, _PG18[:-1] + "c", 2), _NOT_COMPOSE),
        (None, _broken(_PG18, _PG18.split("@")[0], 2), _NOT_PINNED),
        (
            None,
            _broken(
                _SERVICE, _SERVICE + "      cache:\n        image: postgres:latest\n"
            ),
            _NOT_SERVICE,
        ),
        (None, _broken(_SERVICE_TAIL, "        env: {}\n", 2), _NOT_SERVICE),
        (f"image: {_PG18.split('@')[0]}\n", None, _COMPOSE_REFUSED),
        ("", None, _COMPOSE_REFUSED),
        (f"image: {_PG18}\nimage: {_PG18}\n", None, _COMPOSE_REFUSED),
    ],
)
def test_a_diverging_or_undigested_image_is_reported(
    compose: str | None, workflow: str | None, expected: str
) -> None:
    real_compose = COMPOSE.read_text(encoding="utf-8")
    real_ci = CI.read_text(encoding="utf-8")
    problems = image_problems(
        real_compose if compose is None else compose,
        real_ci if workflow is None else workflow,
    )
    assert any(expected in problem for problem in problems), problems


_PYTEST_FAST = '      - run: uv run pytest -m "not slow"\n'
_PYTEST_SLOW = "      - run: uv run pytest -m slow\n"
_NOT_STEPS = "the steps after the sync are not exactly its pytest run"


@pytest.mark.parametrize(
    ("workflow", "expected"),
    [
        (
            _broken(
                _PYTEST_FAST, _PYTEST_FAST + "        if: ${{ matrix.pg == 18 }}\n"
            ),
            _NOT_STEPS,
        ),
        (
            _broken(
                _PYTEST_SLOW, _PYTEST_SLOW + "        if: ${{ matrix.pg != 16 }}\n"
            ),
            _NOT_STEPS,
        ),
        (
            _broken(_PYTEST_FAST, _PYTEST_FAST + "        continue-on-error: true\n"),
            _NOT_STEPS,
        ),
        (
            _broken(_PYTEST_SLOW, _PYTEST_SLOW + "        timeout-minutes: 1\n"),
            _NOT_STEPS,
        ),
        (
            _broken(
                _PYTEST_FAST, '      - run: uv run pytest -m "not slow and not db"\n'
            ),
            _NOT_STEPS,
        ),
        (
            _broken(_PYTEST_SLOW, '      - run: uv run pytest -m "slow and not db"\n'),
            _NOT_STEPS,
        ),
        (
            _broken(
                _PYTEST_FAST,
                '      - run: uv run pytest -m "not slow" -k "not schema"\n',
            ),
            _NOT_STEPS,
        ),
        (_broken(_PYTEST_SLOW, "      - run: uv run pytest -m slow -x\n"), _NOT_STEPS),
        (
            _broken(
                _PYTEST_FAST,
                '      - run: uv run pytest -m "not slow"\n      - run: true\n',
            ),
            _NOT_STEPS,
        ),
        (_broken("          " + _MAJOR_LINE + "\n", "", 2), _NOT_STEPS),
        (
            _broken(
                "          " + _MAJOR_LINE + "\n",
                "          TRACECHAIN_TEST_PG_MAJOR: 18\n",
            ),
            _NOT_STEPS,
        ),
        (_broken("          " + _RESTART_LINE + "\n", ""), _NOT_STEPS),
        (
            _broken(
                "@127.0.0.1:5432/tracechain_test", "@127.0.0.1:5433/tracechain_test"
            ),
            _NOT_STEPS,
        ),
        (
            _broken("postgresql://postgres:", "postgresql://postgres:other-", 2),
            _NOT_STEPS,
        ),
        (
            _broken(
                "          " + _MAJOR_LINE + "\n",
                "          " + _MAJOR_LINE + "\n          PYTEST_ADDOPTS: -k nothing\n",
            ),
            _NOT_STEPS,
        ),
        (
            _broken(
                _PYTEST_FAST,
                '      - run: uv run pytest -m "not slow"\n        shell: bash\n',
            ),
            _NOT_STEPS,
        ),
        (_broken("  tests-linux:\n", "  db-tests:\n"), "not a database job of the CI"),
    ],
)
def test_a_database_job_that_skips_or_narrows_its_tests_is_reported(
    workflow: str, expected: str
) -> None:
    problems = image_problems(COMPOSE.read_text(encoding="utf-8"), workflow)
    assert any(expected in problem for problem in problems), problems


_FAST_STEP = re.search(
    r'^      - run: uv run pytest -m "not slow"\n(?:        .*\n)+',
    CI.read_text(encoding="utf-8"),
    re.MULTILINE,
)
assert _FAST_STEP is not None


@pytest.mark.parametrize(
    "workflow",
    [
        _broken(_FAST_STEP.group(0), ""),
        _broken(_FAST_STEP.group(0), "      - run: uv run ruff check .\n"),
    ],
)
def test_a_removed_pytest_step_is_reported(workflow: str) -> None:
    problems = image_problems(COMPOSE.read_text(encoding="utf-8"), workflow)
    assert any(_NOT_STEPS in problem for problem in problems), problems
