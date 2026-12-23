"""S01-3: the failure modes of the database fixtures, proved in a separate pytest run.

Not marked db: it needs no database and runs on Linux and macOS. Each case runs the real
conftest.py (copied, never rewritten) in a pytest subprocess whose environment has no
TRACECHAIN_TEST_DSN, unless the case sets a fictional one.
"""

import shutil
from pathlib import Path

import pytest

# Narrowest place to enable the built-in pytester plugin: this module only.
pytest_plugins = ["pytester"]

CONFTEST = Path(__file__).with_name("conftest.py")
DSN_VARIABLE = "TRACECHAIN_TEST_DSN"
# Fictional values: nothing listens on port 1; the password is a marker to search for.
SENTINEL = "sentinel-not-a-secret"
UNREACHABLE_DSN = f"postgresql://postgres:{SENTINEL}@127.0.0.1:1/tracechain_test"
# Malformed DSNs that carry the sentinel: psycopg rejects each one before any network
# access, and some libpq messages quote parts of the connection string.
MALFORMED_DSNS = {
    "unterminated-quote": f"host=127.0.0.1 password='{SENTINEL}",
    "missing-equals": f"host 127.0.0.1 password={SENTINEL}",
    # libpq quotes the whole bad token, sentinel included, in its message.
    "bad-percent-encoding": (
        f"postgresql://postgres:{SENTINEL}%zz@127.0.0.1:1/tracechain_test"
    ),
    "bad-port": f"postgresql://postgres:{SENTINEL}@127.0.0.1:notaport/tracechain_test",
}
# A substring of the DSN longer than this many characters must not reach the output.
LONGEST_ALLOWED_DSN_SUBSTRING = len("host")

INNER_INI = """
[pytest]
addopts = --strict-markers -p no:cacheprovider
markers =
    db: tests that need the PostgreSQL named by TRACECHAIN_TEST_DSN
"""

MARKED_TEST = """
import pytest

@pytest.mark.db
def test_needs_database(pg_conn):
    pass
"""


@pytest.fixture
def inner(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> pytest.Pytester:
    """A pytester folder with the real conftest.py and no DSN in the environment."""
    monkeypatch.delenv(DSN_VARIABLE, raising=False)
    shutil.copyfile(CONFTEST, pytester.path / "conftest.py")
    pytester.makeini(INNER_INI)
    return pytester


def output_of(result: pytest.RunResult) -> str:
    return "\n".join([*result.outlines, *result.errlines])


def assert_one_setup_error(result: pytest.RunResult) -> None:
    """The inner db test ends as exactly one setup error and nothing else."""
    result.assert_outcomes(
        errors=1,
        passed=0,
        skipped=0,
        failed=0,
        xpassed=0,
        xfailed=0,
        deselected=0,
    )
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.ret != pytest.ExitCode.OK


@pytest.mark.parametrize("value", [None, "", "   "], ids=["unset", "empty", "blank"])
def test_missing_dsn_fails_and_never_skips(
    inner: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is not None:
        monkeypatch.setenv(DSN_VARIABLE, value)
    inner.makepyfile(test_inner=MARKED_TEST)

    result = inner.runpytest_subprocess("-m", "db")

    # A fixture failure is reported as a setup error: the test fails, it is not skipped.
    # Exact outcome, so that any drift (skip, pass, deselection) fails this test.
    assert_one_setup_error(result)
    result.stdout.fnmatch_lines([f"*{DSN_VARIABLE} is not set*"])


@pytest.mark.parametrize(
    "extra_args", [[], ["-vv", "-l", "--tb=long"]], ids=["default", "verbose"]
)
def test_unreachable_database_fails_without_leaking_the_dsn(
    inner: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, extra_args: list[str]
) -> None:
    monkeypatch.setenv(DSN_VARIABLE, UNREACHABLE_DSN)
    inner.makepyfile(test_inner=MARKED_TEST)

    result = inner.runpytest_subprocess("-m", "db", *extra_args)

    assert_one_setup_error(result)
    result.stdout.fnmatch_lines(
        [f"*cannot connect to the test database named by {DSN_VARIABLE}*"]
    )
    output = output_of(result)
    assert SENTINEL not in output
    assert UNREACHABLE_DSN not in output
    assert "127.0.0.1:1" not in output


def leaked_dsn_substrings(dsn: str, output: str) -> list[str]:
    """Substrings of ``dsn`` longer than the word ``host`` found in ``output``."""
    size = LONGEST_ALLOWED_DSN_SUBSTRING + 1
    # Every longer substring contains one of this size, so checking these is enough.
    return sorted(
        {dsn[i : i + size] for i in range(len(dsn) - size + 1)}
        & {output[i : i + size] for i in range(len(output) - size + 1)}
    )


def test_leaked_dsn_substrings_finds_a_fragment() -> None:
    # The leak detector itself must not be a no-op.
    dsn = MALFORMED_DSNS["missing-equals"]
    assert leaked_dsn_substrings(dsn, "error near 127.0.0.1 here") != []
    assert leaked_dsn_substrings(dsn, "host") == []


@pytest.mark.parametrize("dsn", MALFORMED_DSNS.values(), ids=MALFORMED_DSNS.keys())
@pytest.mark.parametrize(
    "extra_args", [[], ["-vv", "-l", "--tb=long"]], ids=["default", "verbose"]
)
def test_malformed_dsn_fails_without_leaking_it(
    inner: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    dsn: str,
    extra_args: list[str],
) -> None:
    monkeypatch.setenv(DSN_VARIABLE, dsn)
    inner.makepyfile(test_inner=MARKED_TEST)

    result = inner.runpytest_subprocess("-m", "db", *extra_args)

    assert_one_setup_error(result)
    result.stdout.fnmatch_lines(
        [f"*cannot connect to the test database named by {DSN_VARIABLE}*"]
    )
    output = output_of(result)
    assert SENTINEL not in output
    assert dsn not in output
    # Report only the count: the fragments themselves would be DSN parts.
    assert len(leaked_dsn_substrings(dsn, output)) == 0


@pytest.mark.parametrize(
    "source",
    [
        "def test_unmarked(pg_conn):\n    pass\n",
        "def test_unmarked(pg_dsn):\n    pass\n",
        (
            "import pytest\n\n"
            "@pytest.fixture\n"
            "def later(pg_conn):\n    return pg_conn\n\n"
            "def test_unmarked(later):\n    pass\n"
        ),
        (
            "import pytest\n\n"
            "@pytest.mark.parametrize('n', [1, 2])\n"
            "def test_unmarked(pg_conn, n):\n    pass\n"
        ),
        ("class TestGroup:\n    def test_unmarked(self, pg_conn):\n        pass\n"),
    ],
    ids=["pg_conn", "pg_dsn", "indirect", "parametrized", "in-class"],
)
def test_unmarked_database_test_is_a_collection_error(
    inner: pytest.Pytester, source: str
) -> None:
    inner.makepyfile(test_inner=source)

    result = inner.runpytest_subprocess()

    result.assert_outcomes(errors=1)
    assert result.ret == pytest.ExitCode.INTERRUPTED
    result.stdout.fnmatch_lines(
        ["*ERROR collecting test_inner.py*", "*test_unmarked* without the 'db' marker*"]
    )


@pytest.mark.parametrize(
    "source",
    [
        MARKED_TEST,
        (
            "import pytest\n\n"
            "pytestmark = pytest.mark.db\n\n"
            "def test_needs_database(pg_conn):\n    pass\n"
        ),
        (
            "import pytest\n\n"
            "@pytest.mark.db\n"
            "class TestGroup:\n"
            "    def test_needs_database(self, pg_conn):\n        pass\n"
        ),
    ],
    ids=["function", "module", "class"],
)
def test_marked_database_test_is_collected(inner: pytest.Pytester, source: str) -> None:
    inner.makepyfile(test_inner=source)

    result = inner.runpytest_subprocess("--collect-only", "-q")

    assert result.ret == pytest.ExitCode.OK
    result.stdout.fnmatch_lines(["*test_needs_database*", "1 test collected*"])


def test_unmarked_runtime_request_fails(inner: pytest.Pytester) -> None:
    inner.makepyfile(
        test_inner=(
            "def test_unmarked(request):\n    request.getfixturevalue('pg_dsn')\n"
        )
    )

    result = inner.runpytest_subprocess()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        ["*test_unmarked needs the database without the 'db' marker*"]
    )


def test_unmarked_database_test_is_not_deselected_silently(
    inner: pytest.Pytester,
) -> None:
    # The macOS job runs -m "not db": an unmarked database test still stops that run.
    inner.makepyfile(test_inner="def test_unmarked(pg_conn):\n    pass\n")

    result = inner.runpytest_subprocess("-m", "not db")

    assert result.ret == pytest.ExitCode.INTERRUPTED
    result.stdout.fnmatch_lines(["*without the 'db' marker*"])
