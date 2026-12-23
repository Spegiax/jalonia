"""Fixtures for the tests that need the PostgreSQL named by TRACECHAIN_TEST_DSN (S01-3).

Deny by default: a missing DSN or an unreachable database fails the test, it never
skips. The DSN carries a password, so it never reaches a message or a test report:
failures use ``pytrace=False`` and are raised ``from None``, which drops the driver
error and its text.
"""

import os
from collections.abc import Generator

import psycopg
import pytest

DSN_VARIABLE = "TRACECHAIN_TEST_DSN"
DB_FIXTURES = frozenset({"pg_dsn", "pg_conn"})
CONNECT_TIMEOUT_SECONDS = 5


def _db_marker_error(item: pytest.Function) -> str | None:
    used = sorted(DB_FIXTURES.intersection(item.fixturenames))
    if used and item.get_closest_marker("db") is None:
        return f"{item.nodeid} uses {', '.join(used)} without the 'db' marker"
    return None


@pytest.hookimpl(wrapper=True)
def pytest_pycollect_makeitem(
    collector: pytest.Module | pytest.Class, name: str, obj: object
) -> Generator[None, object, object]:
    """Collection guard: a test that needs the database must be marked ``db``.

    Without the marker it would run in the macOS job, which has no database. The error
    is raised while the module is collected, so pytest reports a collection error.
    """
    result = yield
    candidates = result if isinstance(result, list) else [result]
    errors = [
        message
        for item in candidates
        if isinstance(item, pytest.Function)
        and (message := _db_marker_error(item)) is not None
    ]
    if errors:
        raise pytest.UsageError("; ".join(errors))
    return result


@pytest.fixture
def pg_dsn(request: pytest.FixtureRequest) -> str:
    """The test DSN. Never handed to a test body for assertions."""
    # Second guard, for a fixture requested at run time with request.getfixturevalue.
    if request.node.get_closest_marker("db") is None:
        pytest.fail(
            f"{request.node.nodeid} needs the database without the 'db' marker",
            pytrace=False,
        )
    dsn = os.environ.get(DSN_VARIABLE, "")
    if not dsn.strip():
        pytest.fail(f"{DSN_VARIABLE} is not set: the 'db' tests need it", pytrace=False)
    return dsn


@pytest.fixture
def pg_conn(pg_dsn: str) -> Generator[psycopg.Connection[tuple[object, ...]]]:
    """An open connection to the test database, closed after the test."""
    try:
        conn = psycopg.connect(pg_dsn, connect_timeout=CONNECT_TIMEOUT_SECONDS)
    except psycopg.Error:
        # from None: the driver message may repeat parts of the DSN.
        raise pytest.fail.Exception(
            f"cannot connect to the test database named by {DSN_VARIABLE}",
            pytrace=False,
        ) from None
    try:
        yield conn
    finally:
        conn.close()
