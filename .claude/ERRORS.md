# Known errors

Starts empty. Each entry: symptom, cause, rule. No agent edits this file; the orchestration does, after Victor's approval.

## E01 - `git diff` written to a file is not a valid patch (2026-12-23, approved by Victor)

- Symptom: `git diff > file` then `git apply file` fails with "No valid patches in input"; `cat` and `curl` output piped to another program can be altered the same way.
- Cause: rtk, a token-saving proxy installed on Victor's machine (not a tool of the project, not used in CI), rewrites shell commands and compresses their output before it reaches the next program.
- Rule: on this machine, when the output of `git diff`, `cat` or `curl` goes to a file or to another tool, run it as `rtk proxy <command>` to get the raw output.

## E02 - Code inserted between a decorator and its function (2026-12-24, approved by Victor)

- Symptom: a new test was inserted between a `@pytest.mark.parametrize` decorator and the function it decorates, so the decorator moved to the new code.
- Cause: the insertion was anchored on the `def` line of a decorated function, not on its first decorator.
- Rule: anchor an insertion on the first decorator of a function, or on a blank line between functions, never on the `def` line of a decorated function.
