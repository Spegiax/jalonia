"""Fixtures for the tests that need the PostgreSQL named by TRACECHAIN_TEST_DSN (S01-3).

Deny by default: a missing DSN or an unreachable database fails the test, it never
skips. The DSN carries a password, so it never reaches a message or a test report:
failures use ``pytrace=False`` and are raised ``from None``, which drops the driver
error and its text. ``pg_dsn`` hands out a ``RedactedDsn``, never the raw string,
because pytest prints the arguments of any failing test or fixture.
"""

import os
from collections.abc import Callable, Generator
from typing import NoReturn, final

import psycopg
import pytest

DSN_VARIABLE = "TRACECHAIN_TEST_DSN"
DB_FIXTURES = frozenset({"pg_dsn", "pg_conn"})
CONNECT_TIMEOUT_SECONDS = 5
REDACTED = f"<{DSN_VARIABLE} redacted>"


@final
class RedactedDsn:
    """The test DSN behind a value whose ``repr`` and ``str`` never show it.

    The string lives only in a closure, not in an attribute, so no repr of this object,
    of its ``__dict__`` or of its slots can print it. ``reveal()`` is called in one
    place: the connection in ``pg_conn``.
    """

    __slots__ = ("_reveal",)
    _reveal: Callable[[], str]

    def __init__(self, value: str) -> None:
        object.__setattr__(self, "_reveal", lambda: value)

    def __setattr__(self, name: str, value: object) -> NoReturn:
        raise AttributeError(f"{type(self).__name__} is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        raise AttributeError(f"{type(self).__name__} is immutable")

    def __repr__(self) -> str:
        return REDACTED

    def __str__(self) -> str:
        return REDACTED

    def __reduce__(self) -> NoReturn:
        raise TypeError(f"{type(self).__name__} cannot be pickled")

    def reveal(self) -> str:
        """The raw DSN. For the connection only: never log, print or assert on it."""
        return self._reveal()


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
def pg_dsn(request: pytest.FixtureRequest) -> RedactedDsn:
    """The test DSN, redacted in any repr or str. Never revealed to a test body."""
    # Second guard, for a fixture requested at run time with request.getfixturevalue.
    if request.node.get_closest_marker("db") is None:
        pytest.fail(
            f"{request.node.nodeid} needs the database without the 'db' marker",
            pytrace=False,
        )
    dsn = os.environ.get(DSN_VARIABLE, "")
    if not dsn.strip():
        pytest.fail(f"{DSN_VARIABLE} is not set: the 'db' tests need it", pytrace=False)
    return RedactedDsn(dsn)


@pytest.fixture
def pg_conn(
    pg_dsn: RedactedDsn,
) -> Generator[psycopg.Connection[tuple[object, ...]]]:
    """An open connection to the test database, closed after the test."""
    try:
        conn = psycopg.connect(pg_dsn.reveal(), connect_timeout=CONNECT_TIMEOUT_SECONDS)
    except Exception as error:
        # Any exception, not only psycopg.Error: a DSN holding a byte that is not UTF-8
        # raises UnicodeEncodeError. from None: the message may repeat parts of the
        # DSN, so only the exception type name is kept.
        raise pytest.fail.Exception(
            f"cannot connect to the test database named by {DSN_VARIABLE}"
            f" ({type(error).__name__})",
            pytrace=False,
        ) from None
    try:
        yield conn
    finally:
        conn.close()
