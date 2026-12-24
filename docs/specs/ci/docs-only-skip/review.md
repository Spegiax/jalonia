# CI - docs-only skip - choices made by the orchestration (D95)

One line per point: what was chosen, why, how to undo.

| # | Chosen | Why | How to undo |
| --- | --- | --- | --- |
| R1 | Plan and review in `docs/specs/ci/docs-only-skip/` | Not a tracechain spec; `ci/` keeps the `<area>/<task>` layout of `docs/specs/` without a fake spec number | Move the folder; update the row in `docs/specs/README.md` |
| R2 | Branch `chore/ci-skip-docs-only` rather than `feature/<brick>-<task>` | No brick: a CI chore | Rename the branch |
| R3 | The exact `on:` block, filter included, is pinned by `trigger_problems`, plus a dedicated test and 12 broken copies | Any change to the filter fails a test instead of skipping checks silently | Drop the filter lines from `_EXPECTED_TRIGGERS` |
| R4 | The `docs/deferred.md` line is written in English | `docs/` is in English; only `docs/technical-decisions.md` is in French (D99) | Translate the line |
| R5 | D100 placed after D95 on a branch from `develop`, where D99 (PR #5) is not yet | Number given by the brief; the conflict with PR #5 is a one-line merge | Renumber |
| R6 | The `db` fast test was not run locally (no local password for the compose database); it runs in CI | The change touches no code | Run it with `TRACECHAIN_TEST_DSN` set |
| R7 | No `progress.md` for this task | No spec; the task fits in one PR and its status is in `docs/specs/README.md` | Add `progress.md` in this folder |
