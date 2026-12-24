# CI - docs-only skip - choices made by the orchestration (D95)

One line per point: what was chosen, why, how to undo.

| # | Chosen | Why | How to undo |
| --- | --- | --- | --- |
| R1 | Plan and review in `docs/specs/ci/docs-only-skip/` | The task is not a tracechain spec; `ci/` keeps the `<area>/<task>` layout of `docs/specs/` without a fake spec number | Move the folder; update the link in the PR and in `docs/specs/README.md` |
| R2 | Branch `chore/ci-skip-docs-only` (name given by the brief) rather than `feature/<brick>-<task>` | No brick: it is a CI chore | Rename the branch before the PR |
| R3 | Decision written by a Python script (`scripts/docs_only.py`) run with `uv run`, not inline bash | Testable on real git repositories by pytest and type-checked by `mypy --strict scripts`; the `changes` job keeps the job structure that `test_pins.py` already checks | Inline the logic in the workflow (loses the tests) |
| R4 | `git diff --raw -z --no-renames` | `--no-renames` makes a move from code to `docs/` count its old path; `--raw` gives the modes, to refuse symbolic links and submodules; `-z` reads every file name exactly | Drop the flags (each one reopens a case of TC-D3, TC-D5, TC-D11) |
| R5 | `.md` matched in lower case only | Deny by default: `README.MD` runs the CI; there is no such file today | Match case-insensitively |
| R6 | The script logs the decision and the file count, not the file names | Short log; names are visible on the PR anyway | Print the names |
| R7 | D100 added on a branch from `develop`, where D99 (PR #5) is not yet | Number reserved by the brief; the conflict is a two-line merge | Renumber if Victor wants another order |
| R8 | Script tests in a new `tests/test_docs_only.py`, workflow checks in `tests/test_pins.py` | `test_pins.py` reads workflows as text; the script is tested on real git repositories, a different kind of test | Move the tests into `test_pins.py` |
| R9 | Push run also checks that HEAD is the event's `after` | Same guard as the merge-commit check on pull requests (plan review) | Remove the check |
