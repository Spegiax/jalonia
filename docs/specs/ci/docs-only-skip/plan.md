# CI - skip the checks when a change is documentation only - plan

Task start (UTC, D76): 2026-12-24T11:57:37Z.
Branch: `chore/ci-skip-docs-only`, from `develop`. PR to `develop`, no merge.

Status: simple version approved by Victor on 2026-12-24 ("Je valide la simplification"). It replaces the first plan (filter job and script), which stays in the history of this file. Choices made by the orchestration: `review.md` in this folder (D95).

## Source of the task

No spec: Victor's decision of 2026-12-24, "on ne lance que ce qui est nécessaire et pas de CI si uniquement de la doc", recorded as D100.

## Design

Native GitHub filter on both triggers of `.github/workflows/ci.yml`:

```yaml
    paths-ignore: ['docs/**', '**/*.md']
```

GitHub skips the whole workflow when every changed file matches one of the two patterns. Any other file, including workflows, scripts, `pyproject.toml` and `uv.lock`, runs the full CI. No script, no filter job, no new action, no new dependency.

## Test cases

| TC | Case | Test |
| --- | --- | --- |
| TC-D1 | Both triggers carry exactly `paths-ignore: ['docs/**', '**/*.md']` | `tests/test_pins.py::test_ci_skips_only_documentation_changes`, and `trigger_problems` (exact `on:` block) in `test_workflow_security_properties` |
| TC-D2 | A broader, extra, missing, reformatted or `paths:` filter is reported | `tests/test_pins.py::test_a_broader_or_missing_docs_filter_is_reported` (12 broken copies of `ci.yml`) |
| TC-D3 | Every other workflow property still holds | existing `tests/test_pins.py` tests, unchanged |
| TC-D4 | A code change runs the full CI | the run of this PR |

## Subtasks

| # | Subtask | Level | How a bug would show |
| --- | --- | --- | --- |
| 1 | `ci.yml` triggers and `tests/test_pins.py` | Critical | A broader pattern would skip checks silently: caught by TC-D2 |
| 2 | D100, `docs/deferred.md`, CLAUDE.md (Status column of the test case table), `docs/specs/README.md` | Simple | Wrong text: caught by code-reviewer |

Security review: no (Victor, 2026-12-24). code-reviewer only, one round.

## Known limits

- With a required status check on `develop`, a documentation-only PR would stay pending: recorded in `docs/deferred.md`.
- A documentation-only PR shows no CI run, even when `develop` is red.
- A non-`.md` file under `docs/` (none today) would skip ruff.
- GitHub filters paths on the first 300 changed files only: a very large PR whose first 300 files are all documentation could be skipped.
