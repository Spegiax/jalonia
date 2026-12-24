"""The SQL script that creates the tracechain storage (contract B6)."""

from importlib import resources

_SCRIPT = ("sql", "schema_v1.sql")


def schema_sql() -> str:
    """Return the text of ``schema_v1.sql``, the script shipped with the package.

    Run it as a superuser, in one go, stopping on the first error, for example::

        psql -v ON_ERROR_STOP=1 -f schema_v1.sql

    Without ``ON_ERROR_STOP``, psql goes on after an error, the script's ``COMMIT``
    becomes a rollback and psql still exits 0: a failure reported as success.

    The script runs in one transaction and can be replayed: a replay restores the
    privileges and the triggers. It raises SQLSTATE ``TC002`` and changes nothing when
    the existing state is not the expected one (owners, role attributes, memberships,
    table structure). The triggers it installs raise SQLSTATE ``TC001`` on UPDATE,
    DELETE and TRUNCATE, for every role, superuser included.
    """
    return (
        resources.files("jalonia.tracechain")
        .joinpath(*_SCRIPT)
        .read_text(encoding="utf-8")
    )
