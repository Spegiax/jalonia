"""S01-3: the failure modes of the database fixtures, proved in a separate pytest run.

Not marked db: it needs no database and runs on Linux and macOS. Each case runs the real
conftest.py (copied, never rewritten) in a pytest subprocess whose environment has no
TRACECHAIN_TEST_DSN, unless the case sets a fictional one. Exception: the last test,
marked db, gives the inner run a real DSN naming another database, to prove that the
reset refuses it before dropping anything.
"""

import shutil
from pathlib import Path
from typing import Protocol

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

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
    # Same fragment detector as the malformed DSNs: the driver message names the host
    # and port separately, so whole-string checks alone would miss it.
    assert len(leaked_dsn_substrings(UNREACHABLE_DSN, output)) == 0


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

    # Exact outcome: one collection error stops the run before any test runs.
    result.assert_outcomes(
        errors=1,
        passed=0,
        skipped=0,
        failed=0,
        xpassed=0,
        xfailed=0,
        deselected=0,
    )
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

    # Exact outcome: the request fails the test body, it is neither an error nor a skip.
    result.assert_outcomes(
        failed=1,
        passed=0,
        skipped=0,
        errors=0,
        xpassed=0,
        xfailed=0,
        deselected=0,
    )
    assert result.ret == pytest.ExitCode.TESTS_FAILED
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


# A byte 0xff after the sentinel. Python decodes it as the surrogate U+DCFF, and
# monkeypatch.setenv encodes it back to 0xff (surrogateescape) in the subprocess.
NON_UTF8_DSN = f"postgresql://postgres:{SENTINEL}\udcff@127.0.0.1:1/tracechain_test"
NON_UTF8_DSN_BYTES = (
    b"postgresql://postgres:" + SENTINEL.encode() + b"\xff@127.0.0.1:1/tracechain_test"
)
VARIANTS = {"default": [], "verbose": ["-vv", "-l", "--tb=long"]}


def assert_no_dsn_leak(dsn: str, output: str) -> None:
    assert SENTINEL not in output
    assert dsn not in output
    # Report only the count: the fragments themselves would be DSN parts.
    assert len(leaked_dsn_substrings(dsn, output)) == 0


def test_non_utf8_dsn_reaches_the_inner_run(
    inner: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Proves the inner run receives the raw byte 0xff, not a cleaned value.
    monkeypatch.setenv(DSN_VARIABLE, NON_UTF8_DSN)
    inner.makepyfile(
        test_inner=(
            "import os\n\n"
            "def test_receives_the_byte():\n"
            f"    raw = os.environb[{DSN_VARIABLE.encode()!r}]\n"
            f"    same = raw == {NON_UTF8_DSN_BYTES!r}\n"
            "    assert same\n"
        )
    )

    result = inner.runpytest_subprocess()

    result.assert_outcomes(passed=1, failed=0, errors=0, skipped=0)
    assert result.ret == pytest.ExitCode.OK


@pytest.mark.parametrize("extra_args", VARIANTS.values(), ids=VARIANTS.keys())
def test_non_utf8_dsn_fails_without_leaking_it(
    inner: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, extra_args: list[str]
) -> None:
    monkeypatch.setenv(DSN_VARIABLE, NON_UTF8_DSN)
    inner.makepyfile(test_inner=MARKED_TEST)

    result = inner.runpytest_subprocess("-m", "db", *extra_args)

    # Outcome: one setup error, nothing else. The type name proves the
    # UnicodeEncodeError path ran.
    assert_one_setup_error(result)
    result.stdout.fnmatch_lines(
        [
            f"*cannot connect to the test database named by {DSN_VARIABLE}"
            " (UnicodeEncodeError)*"
        ]
    )
    output = output_of(result)
    assert_no_dsn_leak(NON_UTF8_DSN, output)
    assert "\\udcff" not in output
    assert "\\xff" not in output


FAILING_USERS_OF_PG_DSN = {
    "test": (
        "import pytest\n\n"
        "@pytest.mark.db\n"
        "def test_fails_on_purpose(pg_dsn):\n"
        "    assert pg_dsn is None\n"
    ),
    "fixture": (
        "import pytest\n\n"
        "@pytest.fixture\n"
        "def broken(pg_dsn):\n"
        "    raise RuntimeError('fails on purpose')\n\n"
        "@pytest.mark.db\n"
        "def test_uses_broken(broken):\n"
        "    pass\n"
    ),
}
# Exact outcome per case: a failing test body is a failure, a failing fixture an error.
EXPECTED_OUTCOME = {
    "test": {"failed": 1, "errors": 0},
    "fixture": {"failed": 0, "errors": 1},
}


@pytest.mark.parametrize("case", FAILING_USERS_OF_PG_DSN.keys())
@pytest.mark.parametrize("extra_args", VARIANTS.values(), ids=VARIANTS.keys())
def test_failing_user_of_pg_dsn_never_prints_it(
    inner: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    extra_args: list[str],
) -> None:
    monkeypatch.setenv(DSN_VARIABLE, UNREACHABLE_DSN)
    inner.makepyfile(test_inner=FAILING_USERS_OF_PG_DSN[case])

    result = inner.runpytest_subprocess("-m", "db", *extra_args)

    result.assert_outcomes(
        **EXPECTED_OUTCOME[case],
        passed=0,
        skipped=0,
        xpassed=0,
        xfailed=0,
        deselected=0,
    )
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    if case == "test":
        # The value pytest prints for the argument is the redacted form.
        result.stdout.fnmatch_lines([f"*<{DSN_VARIABLE} redacted>*"])
    output = output_of(result)
    assert_no_dsn_leak(UNREACHABLE_DSN, output)
    assert "127.0.0.1:1" not in output


REDACTED_DSN_CHECKS = f"""
import copy
import pickle

import pytest

SENTINEL = {SENTINEL!r}


@pytest.mark.db
def test_redacted(pg_dsn):
    shown = [repr(pg_dsn), str(pg_dsn), f"{{pg_dsn}}", f"{{pg_dsn!r}}", "%s" % pg_dsn]
    leaked = any(SENTINEL in text for text in shown)
    assert not leaked
    assert repr(pg_dsn) == "<{DSN_VARIABLE} redacted>"
    assert not hasattr(pg_dsn, "__dict__")
    with pytest.raises(AttributeError):
        pg_dsn.extra = 1
    with pytest.raises(AttributeError):
        del pg_dsn._reveal
    with pytest.raises(TypeError):
        pickle.dumps(pg_dsn)
    with pytest.raises(TypeError):
        copy.copy(pg_dsn)
    revealed = SENTINEL in pg_dsn.reveal()
    assert revealed
"""


def test_redacted_dsn_hides_the_value_everywhere_but_reveal(
    inner: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(DSN_VARIABLE, UNREACHABLE_DSN)
    inner.makepyfile(test_inner=REDACTED_DSN_CHECKS)

    result = inner.runpytest_subprocess("-m", "db")

    result.assert_outcomes(passed=1, failed=0, errors=0, skipped=0)
    assert result.ret == pytest.ExitCode.OK


# Security review M1: the reset runs only on the database tracechain_test.


class Dsn(Protocol):
    def reveal(self) -> str: ...


OTHER_DATABASE = "tracechain_guard_other"
MARKER_ROLE = "tracechain_test_guard_marker"
ADMIN_TEST = """
import pytest

@pytest.mark.db
def test_needs_admin(pg_admin):
    pass
"""


def connect_other(dsn: str) -> psycopg.Connection[tuple[object, ...]]:
    """Connect to the other database; a failure names the error type only."""
    try:
        return psycopg.connect(dsn, connect_timeout=5, autocommit=True)
    except Exception as error:
        message = f"cannot connect to {OTHER_DATABASE} ({type(error).__name__})"
    pytest.fail(message, pytrace=False)


@pytest.mark.db
def test_reset_refuses_a_database_other_than_tracechain_test(
    pg_admin: psycopg.Connection[tuple[object, ...]],
    pg_dsn: Dsn,
    inner: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other_dsn = make_conninfo(pg_dsn.reveal(), dbname=OTHER_DATABASE)
    database = sql.Identifier(OTHER_DATABASE)
    pg_admin.execute(
        sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(database)
    )
    pg_admin.execute(sql.SQL("CREATE DATABASE {}").format(database))
    try:
        # What a reset would drop: a tracechain_* role of the cluster and the schema
        # tracechain of the other database.
        pg_admin.execute(
            sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(MARKER_ROLE))
        )
        with connect_other(other_dsn) as other:
            other.execute("CREATE SCHEMA tracechain")
        monkeypatch.setenv(DSN_VARIABLE, other_dsn)
        inner.makepyfile(test_inner=ADMIN_TEST)

        result = inner.runpytest_subprocess("-m", "db")

        assert_one_setup_error(result)
        result.stdout.fnmatch_lines(
            [f"*{DSN_VARIABLE} must name the database tracechain_test*"]
        )
        password = conninfo_to_dict(other_dsn).get("password")
        output = output_of(result)
        assert not password or str(password) not in output
        assert other_dsn not in output
        roles = pg_admin.execute(
            "SELECT count(*) FROM pg_catalog.pg_roles WHERE rolname = %s",
            (MARKER_ROLE,),
        ).fetchone()
        assert roles == (1,)
        with connect_other(other_dsn) as other:
            schemas = other.execute(
                "SELECT count(*) FROM pg_catalog.pg_namespace"
                " WHERE nspname = 'tracechain'"
            ).fetchone()
        assert schemas == (1,)
    finally:
        pg_admin.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(database)
        )
