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

## E03 - Secret value printed by a bare assert (2026-12-25, approved by Victor)

- Symptom: a failing `assert len(password) >= 16` made pytest print the password in the failure message.
- Cause: pytest assertion rewriting repeats the values of the compared expressions.
- Rule: never a bare `assert` on a value that can be secret; check it explicitly and call `pytest.fail` with a fixed message.

## E04 - Peak memory of a command measured as a child of the test process (2026-12-25, approved by Victor)

- Symptom: TC-32 passed on macOS and failed on Linux CI, the RSS of the command growing with the size of the log.
- Cause: on Linux, the `ru_maxrss` of a child keeps the peak of the image before `execve`, that is the memory of the test process.
- Rule: measure the peak memory of a command through a fresh launcher process, never as the direct child of a large process.

## E05 - Database tests of two threads on the same cluster (2026-12-25, approved by Victor)

- Symptom: database tests failed at random while another thread ran its own.
- Cause: the tests drop every `tracechain_*` role, and roles are cluster-wide: a second database is not enough.
- Rule: one PostgreSQL container per thread that runs database tests (another port, database `tracechain_test`), and `TRACECHAIN_TEST_DSN` pointed at it.

