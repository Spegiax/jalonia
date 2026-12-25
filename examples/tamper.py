"""A database administrator hides a failed tool execution; ``verify`` points to it (B8).

Run from the repository root, after ``examples/fake_agent.py``::

    export TRACECHAIN_EXAMPLE_DSN="host=127.0.0.1 port=5432 dbname=tracechain_test \\
        user=postgres"
    uv run python examples/tamper.py

The password of the superuser stays out of the string and out of the shell history:
it goes in ``~/.pgpass`` (mode ``0600``), as the README shows.

As superuser, in one transaction, the script disables the three protection triggers,
changes the last ``tool.executed`` entry in error to ``status = 'ok'`` with no
``error_code`` (the row stays valid against B1, only the hash catches it), and enables
the triggers again. Without that restore, ``verify`` would report
``PROTECTION_MISSING`` instead of pointing to the row. Then it runs
``tracechain verify`` as a new demo reader login and exits with its exit code
(1 expected, an anomaly line of type ``HASH_MISMATCH``).

The script refuses any database other than ``tracechain_test``: it forges a row.
"""

import sys

import _demo
from psycopg import sql

TABLE = sql.SQL("tracechain.tracechain_entries")
# Exactly one row: the last tool.executed entry in error. ONLY: never a child table.
TAMPER = (
    "UPDATE ONLY tracechain.tracechain_entries SET status = 'ok', error_code = NULL"
    " WHERE seq = (SELECT max(seq) FROM ONLY tracechain.tracechain_entries"
    " WHERE action = 'tool.executed' AND status = 'error')"
    " RETURNING seq"
)
TRIGGER_MODES = (
    "SELECT t.tgname, t.tgenabled FROM pg_catalog.pg_trigger AS t"
    " WHERE t.tgrelid = 'tracechain.tracechain_entries'::pg_catalog.regclass"
    " AND NOT t.tgisinternal"
)


class _NothingToTamper(Exception):
    """Raised inside the transaction so that it is rolled back."""


def _set_triggers(conn: _demo.AdminConnection, mode: sql.SQL) -> None:
    for name in _demo.PROTECTION_TRIGGERS:
        conn.execute(
            sql.SQL("ALTER TABLE {} {} TRIGGER {}").format(
                TABLE, mode, sql.Identifier(name)
            )
        )


def tamper(conn: _demo.AdminConnection) -> int:
    """Change one row with the triggers bypassed and restored; return its ``seq``.

    Exit 2, with the transaction rolled back (triggers and table unchanged), when not
    exactly one row changed or on any database error.
    """
    failure: str | None = None
    seq: object = None
    try:
        with conn.transaction():
            _set_triggers(conn, sql.SQL("DISABLE"))
            changed = conn.execute(TAMPER).fetchall()
            if len(changed) != 1:
                raise _NothingToTamper
            seq = changed[0][0]
            _set_triggers(conn, sql.SQL("ENABLE ALWAYS"))
    except _NothingToTamper:
        failure = "no entry to tamper (run examples/fake_agent.py first)"
    except Exception as error:
        failure = type(error).__name__
    if failure is not None:
        _demo.fail("tamper", failure)
    # bool is a subclass of int: refused too.
    if not isinstance(seq, int) or isinstance(seq, bool):
        _demo.fail("tamper", "the changed row has no integer seq")
    return seq


def check_triggers(conn: _demo.AdminConnection) -> None:
    """Exit 2 unless the three protection triggers are in mode ``A`` (always)."""
    failure: str | None = None
    modes: dict[str, str] = {}
    try:
        rows = conn.execute(TRIGGER_MODES).fetchall()
        modes = {str(name): str(mode) for name, mode in rows}
    except Exception as error:
        failure = type(error).__name__
    if failure is not None:
        _demo.fail("triggers", failure)
    if any(modes.get(name) != "A" for name in _demo.PROTECTION_TRIGGERS):
        _demo.fail("triggers", "the protection triggers were not restored")


def run() -> int:
    conn = _demo.admin_connection()
    try:
        seq = tamper(conn)
        check_triggers(conn)
        print(f"tampered seq={seq}: status error -> ok")
        reader = _demo.recreate_login(conn, _demo.READER_LOGIN, "tracechain_reader")
    finally:
        conn.close()
    return _demo.run_verify(reader)


def main() -> int:
    return _demo.guarded(run)


if __name__ == "__main__":
    sys.exit(main())
