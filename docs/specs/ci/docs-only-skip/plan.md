# CI - skip the checks when a change is documentation only - plan

Task start (UTC, D76): 2026-12-24T11:57:37Z.
Branch: `chore/ci-skip-docs-only`, from `develop` (bbddff7). PR to `develop`, no merge.

Status: plan in review. Not approved by Victor yet.

## Source of the task

There is no spec for this task: it is a CI change outside tracechain V1. Its requirements come from Victor's decision of 2026-12-24 ("on ne lance que ce qui est nécessaire et pas de CI si uniquement de la doc") as briefed to the orchestration. The section below restates them as test cases, so the plan can be checked against them. They take the place of a spec and are part of what Victor validates.

## Requirements

- R-1. When every changed file is documentation, the jobs lint, format, typecheck, tests-linux, macos, slow-linux, audit, licences and compose-config do not run and show as skipped.
- R-2. Documentation means: a path that starts with `docs/`, or a path that ends with `.md` (lower case), in any folder. Each side of the change (git old mode and new mode) is either absent (`000000`, for an addition or a deletion) or a regular file (`100644` or `100755`), and never both absent.
- R-3. Deny by default: any other path, a rename or deletion that touches a non-documentation path, a symbolic link, a submodule, an empty list of changed files, a list that cannot be computed (first push, unknown commit, git error, malformed event data) or a failure of the job that computes it, runs the full CI.
- R-4. Works for `pull_request` and `push` events, the only two triggers.
- R-5. No `paths-ignore` or `paths` filter at workflow level. No new third-party action. No new dependency.
- R-6. The security properties already pinned by `tests/test_pins.py` still hold for every job, including the new one.
- R-7. D100 added to `docs/technical-decisions.md`.
- R-8. CLAUDE.md, "What every PR states": the test case table has a Status column filled from the CI run, with the link to the run.

Test cases:

| TC | Case | Expected |
| --- | --- | --- |
| TC-D1 | Only `docs/**` and `*.md` files changed: modified, added, deleted, mode 100644 to 100755; on a `pull_request` merge commit and on a `push` range | `docs_only=true`, the nine jobs skipped |
| TC-D2 | One non-documentation file among documentation files (`.py`, `.toml`, `uv.lock`, `.github/workflows/ci.yml`, `scripts/*.py`, `.md.py`, `README.MD`, `docs` as a file, `.mdx`) | `docs_only=false` |
| TC-D3 | Rename or move from a code path to `docs/` or to a `.md` name | `docs_only=false` (git `--no-renames`: the old path counts) |
| TC-D4 | Deletion of a code file only | `docs_only=false` |
| TC-D5 | A symbolic link or a submodule named `*.md` or under `docs/`, added, removed or changed to or from a regular file | `docs_only=false` |
| TC-D6 | Empty list of changed files | `docs_only=false` |
| TC-D7 | Push: `before` all zeros, `before` or `after` not 40 lower-case hex, `before` unknown to the clone, HEAD different from `after`, git error | `docs_only=false` |
| TC-D8 | Pull request: HEAD is not a merge commit with exactly two parents, or its second parent is not the PR head SHA of the event | `docs_only=false` |
| TC-D9 | Unknown event name, missing variable | `docs_only=false` |
| TC-D10 | `GITHUB_OUTPUT` missing, or the decision cannot be written | the script exits non-zero, the job fails, the nine jobs run (no skip) |
| TC-D11 | File names with spaces, quotes, newlines, non-ASCII | read exactly (`-z`), classified like any other name |
| TC-D12 | Workflow: every job other than `changes` has `needs: changes` and the exact skip condition; `changes` has no `if` and follows the job structure of `test_pins.py`; any weakened form is reported | broken copies of `ci.yml` reported by `test_pins.py` |
| TC-D13 | The `changes` job failed, timed out or was skipped, or wrote anything but `true` | the nine jobs run. Proven statically (the condition is pinned); no real run of a failed `changes` job. The script writes only the exact strings `true` or `false`, pinned by its tests, because GitHub compares strings without case (`'TRUE' == 'true'`) |
| TC-D14 | Real run on this PR (code change) | every job runs; proof: run link |
| TC-D15 | Real run of a documentation-only change | the nine jobs skipped; proof: run link of the first documentation-only PR after the merge (see V-3) |

## Design

### Which diff (functional choice, see V-1)

- `pull_request`: the checkout is the merge commit GitHub builds (`refs/pull/N/merge`). The changed files are `git diff HEAD^1 HEAD`: the whole PR against its base, not only the last push. A documentation commit added to a code PR therefore still runs everything, so the last commit of a code PR always has its own green macOS run (TC-01 and TC-27 of tracechain stay proven on the last commit).
- `push` (to `develop`, only after a merge): `git diff <before> <sha>` of the event.

### The `changes` job

Runs on the literal `ubuntu-26.04`. Same structure as every other job, so the existing structure checks apply unchanged: checkout (`persist-credentials: false`, `fetch-depth: 0`), setup-uv, bare `uv sync --locked`, then one step `uv run python scripts/docs_only.py` with `id: changes`. Event values come through `env:` (`EVENT_NAME`, `BEFORE`, `AFTER`, `PR_HEAD`), never interpolated in the script text. Job keys: `runs-on`, `timeout-minutes`, `outputs` (exactly `docs_only: ${{ steps.changes.outputs.docs_only }}`), `steps`. No `if`.

`uv sync --locked` failing in `changes` fails the job, which runs the full CI (TC-D13): a stale lock is never a reason to skip.

### `scripts/docs_only.py`

Standard library only (`os`, `re`, `subprocess`, `sys`). Pure function `is_docs_only(entries) -> bool` over the parsed `git diff --raw -z --no-renames` output (old mode, new mode, path), and a `main()` that:

1. reads and validates the event variables (SHA: `[0-9a-f]{40}`, not all zeros);
2. for `push`, checks that HEAD is `AFTER`; for `pull_request`, checks with `git rev-list --parents -n 1 HEAD` that HEAD has exactly two parents and that the second one is `PR_HEAD`;
3. runs `git diff --raw -z --no-renames --no-ext-diff --no-textconv` on the right range, with a fixed argument list (no shell);
4. writes exactly one line `docs_only=true` or `docs_only=false` to `GITHUB_OUTPUT`, and prints the decision and the number of files (never the file names: not needed, and keeps the log short);
5. any exception or unexpected output in steps 1 to 3 gives `docs_only=false` and prints the reason (never a file name); failing to write in step 4 exits 1 (TC-D10).

### The nine other jobs

Each gets, before `runs-on`:

```yaml
    needs: changes
    if: ${{ !cancelled() && !(needs.changes.result == 'success' && needs.changes.outputs.docs_only == 'true') }}
```

Without `!cancelled()`, GitHub adds an implicit `success()` and a failed `changes` job would skip every check. With the condition above, the jobs are skipped only when `changes` succeeded and wrote `true`, or when the whole run is cancelled (the run is then shown cancelled, never green).

### `tests/test_pins.py`

- `macos_job_problems`: job keys become `needs`, `if`, `runs-on`, `timeout-minutes`, `steps`.
- New `docs_only_gate_problems`, applied to `ci.yml` (the only workflow): one job `changes` with the exact keys, outputs and step above (its four exact `env:` lines, no step after it), no `if`, checkout with `fetch-depth: 0`; every other job has exactly `needs: changes` and the exact `if` line; no `paths` or `paths-ignore` key and no `always()`, `success()` or `failure()` call (searched with the parentheses, since `result == 'success'` is allowed) anywhere; no other job-level or step-level `if` than the existing `!cancelled()` steps and this one.
- Existing broken copies anchored on `"  <job>:\n    runs-on: ubuntu-26.04\n"` (`_LINT_RUNNER`, `_LICENCES_RUNNER`, the `slow-linux` and `lint` anchors) are re-anchored on the new job heads. The `.replace` of the `UV_LOCKED` case, which has no check that its anchor exists, goes through `_broken` so it cannot become a silent no-op.
- Insertions in `test_pins.py` are anchored on the first decorator of a test or on a blank line, never between a decorator and its function (E02).
- Broken copies of `ci.yml` for each weakened form (TC-D12, TC-D13): `if` without `!cancelled()`, without the `result == 'success'` half, `!= 'false'` instead of `== 'true'`, `always()`, missing `needs`, a job without the condition, an `if` on `changes`, `paths-ignore` under a trigger, another output name.

## Subtasks

| # | Subtask | Level | Files | How a bug would show |
| --- | --- | --- | --- | --- |
| 1 | `scripts/docs_only.py` and `tests/test_docs_only.py` (TC-D1 to TC-D11), with real temporary git repositories built in the test (git is on both runners), no mock of git, isolated from the local git configuration (`GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`, fixed `user.name` and `user.email`) | Critical | `scripts/docs_only.py`, `tests/test_docs_only.py` | A code change classified as documentation: the CI skips silently. Caught by TC-D2 to TC-D9 |
| 2 | `ci.yml`: `changes` job and the condition on the nine jobs; `test_pins.py`: new checks and broken copies (TC-D12, TC-D13) | Critical | `.github/workflows/ci.yml`, `tests/test_pins.py` | A job that skips when `changes` failed, or a weakened condition accepted by the pins. Caught by the broken copies |
| 3 | Docs, written by impl-simple: D100 in `docs/technical-decisions.md` (in French, D99), the Status column rule in CLAUDE.md, a row in `docs/specs/README.md`, `progress.md` and `review.md` here | Simple | `docs/technical-decisions.md`, `CLAUDE.md`, `docs/specs/README.md`, this folder | A wrong rule in CLAUDE.md. Caught by code-reviewer |
| 4 | Real-run proofs: TC-D14 on this PR, TC-D15 after the merge | orchestration | `progress.md` | Seen on the runs |

Subtasks 1 and 2 are two medium pieces; 3 is small, given to impl-simple after them. The script tests live in `tests/test_docs_only.py` and the workflow checks in `tests/test_pins.py` (split recorded in `review.md`). Manual git checks in the shell of Victor's machine go through `rtk proxy` (E01).

Commands before the PR: lint, format check, type check (`mypy --strict scripts` covers the new script), fast tests, slow tests, dependency audit, licence check, then code-reviewer and, if Victor says yes, security-reviewer.

Security review: yes, proposed. Reason: the CI is the gate that proves every check of the project; a bug in this filter turns checks off with no failure to see (rule 3), and the job reads event data from a public repository.

## Known limits (stated, not solved here)

- On `pull_request`, the workflow and the script come from the PR itself. A PR could change `docs_only.py` to answer `true`; but such a PR changes a non-documentation file, which Victor sees in the diff, as he would a weakened test today. No change of threat level.
- `develop` has no branch protection, so "skipped" counts for nothing automatic; Victor sees the skipped jobs on the PR. If a protection with required checks comes later, a skipped job counts as passed for it.
- A documentation-only PR looks clean even when `develop` is red: its own checks are skipped.
- `docs/**` also covers a non-`.md` file under `docs/` (none today): such a file would skip ruff. It is Victor's definition; it stays.
- When PR #5 merges first, this branch will conflict on `docs/technical-decisions.md` (D99 and D100 both after D98). Resolved by merging `develop` into this branch, no force push.

## Questions for Victor

- V-1 (functional). On a pull request, compare the whole PR to its base (recommended: a documentation commit on a code PR such as D99 on PR #5 still runs everything, and the last commit always has its own macOS proof) or only the last push (saves the macOS run in the D99 case, but the last commit of a code PR would show its checks as skipped, the proof being on an earlier commit)?
- V-2. Security review: yes (recommended, reason above)?
- V-3. TC-D15 cannot run before the merge: the triggers only fire for PRs to `develop`, and any PR from this branch contains its code changes. Recommended: the tests of subtask 1 prove the decision on real git repositories; the real-run proof is the first documentation-only PR to `develop` after the merge, whose run link is added to `progress.md`. Alternative: add the PR branch to the triggers for one throwaway run (changes the triggers pinned by `test_pins.py`, not recommended).
