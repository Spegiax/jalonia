"""The server under test is the PostgreSQL version of the CI matrix entry (D80).

The CI sets TRACECHAIN_TEST_PG_MAJOR to the major of each matrix entry (16, 17, 18).
A local run leaves it unset: the database test is then skipped with its reason, as a
local server of any supported version is accepted (ci/postgres-versions review.md).
"""

import os
from collections.abc import Callable

import pytest

PG_MAJOR_VARIABLE = "TRACECHAIN_TEST_PG_MAJOR"


@pytest.mark.db
def test_server_major_is_the_ci_matrix_version(pg_server_version: int) -> None:
    expected = os.environ.get(PG_MAJOR_VARIABLE)
    if expected is None:
        pytest.skip(
            f"{PG_MAJOR_VARIABLE} is not set (local run): the server major version"
            f" {pg_server_version // 10000} is not checked"
        )
    assert pg_server_version // 10000 == int(expected)
    assert pg_server_version >= 160000


@pytest.mark.parametrize(
    ("value", "version"),
    [
        ("16", 180007),
        ("18", 160004),
        ("17", 180007),
        ("", 180007),
        ("18 ", 180007),
        ("v18", 180007),
        ("018", 180007),
        ("1", 180007),
        ("+18", 180007),
    ],
)
def test_a_server_of_another_major_or_a_bad_variable_fails(
    monkeypatch: pytest.MonkeyPatch,
    pg_version_check: Callable[[int], int],
    value: str,
    version: int,
) -> None:
    monkeypatch.setenv(PG_MAJOR_VARIABLE, value)
    with pytest.raises(pytest.fail.Exception):
        pg_version_check(version)


@pytest.mark.parametrize(
    ("value", "version"), [("16", 160011), ("17", 170007), ("18", 180007)]
)
def test_a_server_of_the_expected_major_passes(
    monkeypatch: pytest.MonkeyPatch,
    pg_version_check: Callable[[int], int],
    value: str,
    version: int,
) -> None:
    monkeypatch.setenv(PG_MAJOR_VARIABLE, value)
    assert pg_version_check(version) == version


def test_no_variable_means_no_check(
    monkeypatch: pytest.MonkeyPatch, pg_version_check: Callable[[int], int]
) -> None:
    monkeypatch.delenv(PG_MAJOR_VARIABLE, raising=False)
    assert pg_version_check(150000) == 150000
