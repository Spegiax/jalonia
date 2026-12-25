"""A fake agent writes one trace of 5 steps, then ``tracechain verify`` runs (B8).

Run from the repository root, against the throwaway database of
``deploy/docker-compose.yml``::

    export TRACECHAIN_EXAMPLE_DSN="host=127.0.0.1 port=5432 dbname=tracechain_test \\
        user=postgres"
    uv run python examples/fake_agent.py

The password of the superuser stays out of the string and out of the shell history:
it goes in ``~/.pgpass`` (mode ``0600``), as the README shows.

The script applies the schema script (replayable), creates two demo login roles with
random passwords (a writer and a reader), appends the 5 entries as the writer, then
runs ``tracechain verify`` as the reader and exits with its exit code (0 expected).
Run twice, it appends a second trace: the journal is append-only, nothing is reset.

Every value is fictional. Each entry is printed as integers and closed-list values only:
no content, no personal data (rule 2).
"""

import secrets
import sys

import _demo
from jalonia.tracechain import Journal, JournalError, schema_sql

ACTOR = "agent:support"
TOOL = "crm.lookup"
# action, status, error_code, duration_ms, attrs: the 5 steps of B8.
STEPS: tuple[tuple[str, str, str | None, int, dict[str, int | bool | str]], ...] = (
    ("request.received", "ok", None, 2, {"step": 1}),
    ("tool.requested", "ok", None, 1, {"step": 2, "tool": TOOL}),
    ("tool.allowed", "ok", None, 1, {"step": 3, "tool": TOOL}),
    ("tool.executed", "error", "TOOL_TIMEOUT", 30, {"step": 4, "tool": TOOL}),
    ("response.sent", "ok", None, 4, {"step": 5}),
)


def apply_schema(conn: _demo.AdminConnection) -> None:
    """Run the schema script, which holds its own BEGIN and COMMIT; exit 2 on error."""
    failure: str | None = None
    try:
        # bytes: no parameter is passed, so the whole script goes as one simple query.
        conn.execute(schema_sql().encode("utf-8"))
    except Exception as error:
        failure = type(error).__name__
    if failure is not None:
        # The caller closes the session, which rolls back the transaction the script
        # opened: nothing of the script is kept.
        _demo.fail("schema", failure)


def append_trace(journal: Journal) -> None:
    """Append the 5 steps of one trace, each the child of the step before."""
    trace_id = secrets.token_hex(16)
    parent_span_id: str | None = None
    for action, status, error_code, duration_ms, attrs in STEPS:
        span_id = secrets.token_hex(8)
        failure: str | None = None
        try:
            entry = journal.append(
                trace_id=trace_id,
                span_id=span_id,
                parent_span_id=parent_span_id,
                actor=ACTOR,
                action=action,
                status=status,
                error_code=error_code,
                duration_ms=duration_ms,
                attrs=attrs,
            )
        except JournalError as error:
            # step and detail never hold the conninfo nor a field value (_journal.py).
            failure = f"step {error.step}, {error.detail}"
        if failure is not None:
            _demo.fail("append", failure)
        print(f"seq={entry.seq} action={entry.action} status={entry.status}")
        parent_span_id = span_id


def run() -> int:
    conn = _demo.admin_connection()
    try:
        apply_schema(conn)
        writer = _demo.recreate_login(conn, _demo.WRITER_LOGIN, "tracechain_writer")
        reader = _demo.recreate_login(conn, _demo.READER_LOGIN, "tracechain_reader")
    finally:
        conn.close()
    append_trace(Journal(writer))
    return _demo.run_verify(reader)


def main() -> int:
    return _demo.guarded(run)


if __name__ == "__main__":
    sys.exit(main())
