"""The ``tracechain verify`` command: output and exit codes (s04, ST3; B7, D106, D107).

Tests marked ``db`` run the installed command in a separate process with
``run_verify``, against the real PostgreSQL. The others call ``main`` in-process with
``verify`` replaced. A password of the DSN (a random canary for the DSNs built here)
must never appear in stdout or stderr. Every line is one JSON object (review.md R5,
V7), read with ``json_line`` of conftest.py. All values are fictional.
"""

import io
import os
import re
import secrets
import socket
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import pytest
from jalonia.tracechain import Entry, Journal
from jalonia.tracechain import _cli as cli
from jalonia.tracechain._verify import Anomaly, Valid, VerifyError
from psycopg import Connection, sql
from psycopg.abc import Params, Query
from psycopg.conninfo import conninfo_to_dict, make_conninfo

PgConnection = Connection[tuple[object, ...]]
ChainCheck = Callable[[], int]
Completed = subprocess.CompletedProcess[str]
Tamper = Callable[[Query, Params], int]

TABLE = "tracechain.tracechain_entries"
NO_ROLE_LOGIN = "tracechain_test_norole_login"
MEMBER_LOGIN = "tracechain_test_member_login"
UPDATE_TRIGGER = "tracechain_entries_no_update"
HASH = re.compile(r"sha256:[0-9a-f]{64}")
USAGE_ERROR = (
    '{"result":"error","step":"arguments","reason":"usage: tracechain verify"}\n'
)


class Dsn(Protocol):
    def reveal(self) -> str: ...


class TracechainDsns(Protocol):
    """What this file reads from the ``pg_tracechain`` fixture of conftest.py."""

    @property
    def superuser(self) -> Dsn: ...
    @property
    def writer(self) -> Dsn: ...
    @property
    def reader(self) -> Dsn: ...


RunVerify = Callable[[Dsn | str | None], Completed]
JsonLine = Callable[[str, dict[str, object] | None], dict[str, object]]


# Helpers.


def append_entries(journal: Journal, n: int) -> list[Entry]:
    return [
        journal.append(
            trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
            span_id=f"{index:016x}",
            parent_span_id=None,
            actor="agent:support",
            action="tool.requested",
            status="ok",
            attrs={"step": index},
        )
        for index in range(1, n + 1)
    ]


def canary() -> str:
    return "canary" + secrets.token_hex(16)


def password_of(dsn: Dsn) -> str:
    """The password of ``dsn``. Failures never show it: no bare assert on its value."""
    password = conninfo_to_dict(dsn.reveal()).get("password")
    # Shorter, a password could appear in an output by chance and the check would
    # mean nothing.
    if not isinstance(password, str) or len(password) < 8:
        pytest.fail("the DSN has no password of 8 characters or more", pytrace=False)
    return password


def assert_secret_absent(completed: Completed, secret: str) -> None:
    # A bare assert would print stdout or stderr, which would then hold the secret.
    leaked = secret in completed.stdout or secret in completed.stderr
    assert not leaked, "the password appears in the output of the command"


def ok(entries: int, last_seq: int | None, last_hash: str | None) -> dict[str, object]:
    return {
        "result": "ok",
        "entries": entries,
        "last_seq": last_seq,
        "last_entry_hash": last_hash,
    }


def anomaly(
    anomaly_type: str, seq: int | None, expected: str, found: str
) -> dict[str, object]:
    return {
        "result": "anomaly",
        "type": anomaly_type,
        "seq": seq,
        "expected": expected,
        "found": found,
    }


def error(step: str, reason: str) -> dict[str, object]:
    return {"result": "error", "step": step, "reason": reason}


def assert_error(
    json_line: JsonLine, completed: Completed, step: str, secret: str | None
) -> str:
    """Exit 2, nothing on stdout, one error object of ``step`` on stderr; its reason."""
    if secret is not None:
        assert_secret_absent(completed, secret)
    assert completed.returncode == 2
    assert completed.stdout == ""
    fields = json_line(completed.stderr, None)
    assert list(fields) == ["result", "step", "reason"]
    assert (fields["result"], fields["step"]) == ("error", step)
    reason = fields["reason"]
    assert type(reason) is str
    return reason


def closed_port() -> int:
    """A local TCP port with nothing listening (bound then released)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def create_login_without_role(conn: PgConnection, name: str) -> str:
    """Create a login role member of no role; return its random password.

    As ``create_login`` of conftest.py: only the SCRAM verifier reaches the server.
    """
    password = canary()
    verifier = conn.pgconn.encrypt_password(
        password.encode("utf-8"), name.encode("utf-8"), b"scram-sha-256"
    )
    conn.execute(
        sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
            sql.Identifier(name), sql.Literal(verifier.decode("ascii"))
        )
    )
    return password


def stored(conn: PgConnection, column: str, seq: int) -> object:
    row = conn.execute(
        sql.SQL("SELECT {} FROM tracechain.tracechain_entries WHERE seq = %s").format(
            sql.Identifier(column)
        ),
        (seq,),
    ).fetchone()
    assert row is not None
    return row[0]


# Valid logs (TC-12, TC-18).


@pytest.mark.db
def test_tc12_intact_log_prints_last_seq_and_hash(
    pg_tracechain: TracechainDsns,
    writer_journal: Journal,
    chain_check: ChainCheck,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    entries = append_entries(writer_journal, 100)
    assert chain_check() == 100
    completed = run_verify(pg_tracechain.reader)
    assert_secret_absent(completed, password_of(pg_tracechain.reader))
    assert HASH.fullmatch(entries[-1].entry_hash) is not None
    json_line(completed.stdout, ok(100, 100, entries[-1].entry_hash))
    assert completed.stdout == (
        f'{{"result":"ok","entries":100,"last_seq":100,'
        f'"last_entry_hash":"{entries[-1].entry_hash}"}}\n'
    )
    assert completed.stderr == ""
    assert completed.returncode == 0


@pytest.mark.db
def test_tc18_empty_log_is_valid(
    pg_tracechain: TracechainDsns, run_verify: RunVerify, json_line: JsonLine
) -> None:
    completed = run_verify(pg_tracechain.reader)
    assert_secret_absent(completed, password_of(pg_tracechain.reader))
    json_line(completed.stdout, ok(0, None, None))
    assert (completed.returncode, completed.stdout, completed.stderr) == (
        0,
        '{"result":"ok","entries":0,"last_seq":null,"last_entry_hash":null}\n',
        "",
    )


# Anomalies (TC-17, TC-33).


@pytest.mark.db
def test_tc17_unknown_format_version_exits_1(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    tamper: Tamper,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    append_entries(writer_journal, 100)
    assert stored(pg_admin, "format_version", 50) == 1
    changed = tamper(
        "UPDATE tracechain.tracechain_entries SET format_version = 2 WHERE seq = %s",
        (50,),
    )
    assert changed == 1
    assert stored(pg_admin, "format_version", 50) == 2
    completed = run_verify(pg_tracechain.reader)
    assert_secret_absent(completed, password_of(pg_tracechain.reader))
    json_line(completed.stdout, anomaly("UNKNOWN_FORMAT", 50, "1", "2"))
    assert completed.stderr == ""
    assert completed.returncode == 1


@pytest.mark.db
def test_tc33_disabled_trigger_exits_1(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    chain_check: ChainCheck,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    append_entries(writer_journal, 10)
    pg_admin.execute(f"ALTER TABLE {TABLE} DISABLE TRIGGER {UPDATE_TRIGGER}")
    # The chain is intact: only the protection is missing.
    assert chain_check() == 10
    completed = run_verify(pg_tracechain.reader)
    assert_secret_absent(completed, password_of(pg_tracechain.reader))
    assert completed.returncode == 1
    assert completed.stderr == ""
    fields = json_line(completed.stdout, None)
    assert list(fields) == ["result", "type", "seq", "expected", "found"]
    assert (fields["result"], fields["type"], fields["seq"]) == (
        "anomaly",
        "PROTECTION_MISSING",
        None,
    )
    expected = fields["expected"]
    assert type(expected) is str
    assert expected.startswith(f"trigger {UPDATE_TRIGGER}: ")
    found = fields["found"]
    assert type(found) is str
    assert found.endswith(", mode D")


# Execution errors (TC-19) and refused sessions (D107).


@pytest.mark.parametrize(
    ("case", "step", "reason"),
    [
        ("closed-port", "connect", "OperationalError"),
        ("closed-port-uri", "connect", "OperationalError"),
        ("missing-variable", "environment", "TRACECHAIN_DSN is not set"),
        ("empty-value", "environment", "TRACECHAIN_DSN is empty"),
        ("blank-value", "environment", "TRACECHAIN_DSN is empty"),
    ],
)
def test_tc19_execution_errors_exit_2(
    case: str, step: str, reason: str, run_verify: RunVerify, json_line: JsonLine
) -> None:
    secret = canary()
    port = closed_port()
    dsns: dict[str, str | None] = {
        "closed-port": (
            f"host=127.0.0.1 port={port} dbname=tracechain_test"
            f" user=tracechain_test_nobody password={secret} connect_timeout=5"
        ),
        "closed-port-uri": (
            f"postgresql://tracechain_test_nobody:{secret}@127.0.0.1:{port}"
            "/tracechain_test?connect_timeout=5"
        ),
        "missing-variable": None,
        "empty-value": "",
        "blank-value": " \t ",
    }
    assert assert_error(json_line, run_verify(dsns[case]), step, secret) == reason


@pytest.mark.db
def test_tc19_login_member_of_no_role_exits_2(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    password = create_login_without_role(pg_admin, NO_ROLE_LOGIN)
    dsn = make_conninfo(
        pg_tracechain.superuser.reveal(), user=NO_ROLE_LOGIN, password=password
    )
    reason = assert_error(json_line, run_verify(dsn), "protections", password)
    assert reason == "InsufficientPrivilege"


@pytest.mark.db
def test_superuser_session_exits_2(
    pg_tracechain: TracechainDsns, run_verify: RunVerify, json_line: JsonLine
) -> None:
    completed = run_verify(pg_tracechain.superuser)
    secret = password_of(pg_tracechain.superuser)
    reason = assert_error(json_line, completed, "role_check", secret)
    assert reason == "the session role is not a read-only role (superuser)"


@pytest.mark.db
def test_writer_session_exits_2(
    pg_tracechain: TracechainDsns,
    writer_journal: Journal,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    append_entries(writer_journal, 2)
    completed = run_verify(pg_tracechain.writer)
    secret = password_of(pg_tracechain.writer)
    reason = assert_error(json_line, completed, "role_check", secret)
    assert reason == "the session role is not a read-only role (has INSERT)"


@pytest.mark.db
def test_reader_login_that_can_set_role_to_the_writer_exits_2(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    # D107: member of tracechain_reader, and of tracechain_writer WITH INHERIT FALSE,
    # SET TRUE: its own privileges show SELECT only, but SET ROLE gives INSERT.
    password = create_login_without_role(pg_admin, MEMBER_LOGIN)
    login = sql.Identifier(MEMBER_LOGIN)
    pg_admin.execute(sql.SQL("GRANT tracechain_reader TO {}").format(login))
    pg_admin.execute(
        sql.SQL("GRANT tracechain_writer TO {} WITH INHERIT FALSE, SET TRUE").format(
            login
        )
    )
    dsn = make_conninfo(
        pg_tracechain.superuser.reveal(), user=MEMBER_LOGIN, password=password
    )
    reason = assert_error(json_line, run_verify(dsn), "role_check", password)
    assert reason == (
        "the session role is not a read-only role (member of a role that has INSERT)"
    )


@pytest.mark.db
def test_dropped_table_exits_1(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    pg_admin.execute(f"DROP TABLE {TABLE}")
    completed = run_verify(pg_tracechain.reader)
    assert_secret_absent(completed, password_of(pg_tracechain.reader))
    assert (completed.returncode, completed.stderr) == (1, "")
    json_line(
        completed.stdout,
        anomaly(
            "PROTECTION_MISSING",
            None,
            f"table {TABLE}: permanent ordinary table, not a partition",
            "missing",
        ),
    )


@pytest.mark.db
def test_catalogue_name_with_escape_and_non_ascii_is_printed_escaped(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    run_verify: RunVerify,
    json_line: JsonLine,
) -> None:
    # A rule whose name holds a terminal escape sequence and a fictional non-ASCII
    # name: _verify.py escapes it (R12), the JSON escaping of the command keeps the
    # line printable ASCII (R5).
    append_entries(writer_journal, 2)
    name = "tracechain_test_\x1b[2J_Zo\u00e9"
    pg_admin.execute(
        sql.SQL("CREATE RULE {} AS ON INSERT TO {} DO INSTEAD NOTHING").format(
            sql.Identifier(name), sql.SQL(TABLE)
        )
    )
    completed = run_verify(pg_tracechain.reader)
    assert_secret_absent(completed, password_of(pg_tracechain.reader))
    assert (completed.returncode, completed.stderr) == (1, "")
    assert "\x1b" not in completed.stdout
    assert completed.stdout.isascii()
    fields = json_line(completed.stdout, None)
    assert (fields["result"], fields["type"], fields["seq"]) == (
        "anomaly",
        "PROTECTION_MISSING",
        None,
    )
    found = fields["found"]
    assert type(found) is str
    assert "tracechain_test_\\x1b[2J_Zo\\xe9" in found
    assert "\x1b" not in found


def test_malformed_dsn_exits_2_without_the_password(
    run_verify: RunVerify, json_line: JsonLine
) -> None:
    # libpq copies a fragment of a malformed string into its message.
    secret = canary()
    for dsn in (
        f"password={secret} no_equal_sign",
        f"password={secret}no_equal_sign",
        f"host=127.0.0.1 password='{secret}",
        f"postgresql://user:{secret}@[127.0.0.1/tracechain_test",
    ):
        completed = run_verify(dsn)
        assert_error(json_line, completed, "connect", secret)


# Usage errors.


def run_command(arguments: list[str], dsn: str) -> Completed:
    """``tracechain <arguments>`` with ``dsn`` in the environment (as run_verify)."""
    command = Path(sys.executable).parent / "tracechain"
    assert command.is_file()
    environment = {
        name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ
    }
    environment["TRACECHAIN_DSN"] = dsn
    # S603: the installed tracechain script with arguments written in this file.
    return subprocess.run(  # noqa: S603
        [str(command), *arguments],
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param([], id="no-subcommand"),
        pytest.param(["check"], id="unknown-subcommand"),
        pytest.param(["password=SECRET"], id="secret-as-subcommand"),
        pytest.param(["verify", "--dsn", "password=SECRET"], id="unknown-option"),
        pytest.param(["verify", "--dsn=password=SECRET"], id="unknown-option-equal"),
        pytest.param(["verify", "password=SECRET"], id="extra-argument"),
        pytest.param(["--password=SECRET", "verify"], id="option-before"),
        pytest.param(["verify", "-h"], id="help-short"),
        pytest.param(["verify", "--help"], id="help-long"),
        pytest.param(["--help"], id="help-top"),
        pytest.param(["ver"], id="abbreviated-subcommand"),
    ],
)
def test_usage_errors_exit_2_without_the_arguments(
    arguments: list[str], json_line: JsonLine
) -> None:
    secret = canary()
    given = [argument.replace("SECRET", secret) for argument in arguments]
    # The DSN names a closed port: a usage error must stop before any connection.
    dsn = f"host=127.0.0.1 port={closed_port()} password={secret}"
    completed = run_command(given, dsn)
    assert_secret_absent(completed, secret)
    assert (completed.returncode, completed.stdout, completed.stderr) == (
        2,
        "",
        USAGE_ERROR,
    )
    json_line(completed.stderr, error("arguments", "usage: tracechain verify"))


# In-process main, verify replaced: the mapping of results to exit codes.


FAKE_HASH = "sha256:" + "ab" * 32


@pytest.fixture
def fake_dsn(monkeypatch: pytest.MonkeyPatch) -> str:
    secret = canary()
    monkeypatch.setenv("TRACECHAIN_DSN", f"host=127.0.0.1 password={secret}")
    return secret


def replace_verify(monkeypatch: pytest.MonkeyPatch, outcome: object) -> list[str]:
    calls: list[str] = []

    def fake(conninfo: str) -> object:
        calls.append(conninfo)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(cli, "verify", fake)
    return calls


@pytest.mark.parametrize(
    ("outcome", "code", "stdout"),
    [
        pytest.param(
            Valid(0, None, None),
            0,
            '{"result":"ok","entries":0,"last_seq":null,"last_entry_hash":null}\n',
            id="empty",
        ),
        pytest.param(
            Valid(3, 3, FAKE_HASH),
            0,
            f'{{"result":"ok","entries":3,"last_seq":3,"last_entry_hash":"{FAKE_HASH}"}}\n',
            id="valid",
        ),
        pytest.param(
            Anomaly("HASH_MISMATCH", 7, FAKE_HASH, "not a hash (length 3)"),
            1,
            f'{{"result":"anomaly","type":"HASH_MISMATCH","seq":7,'
            f'"expected":"{FAKE_HASH}","found":"not a hash (length 3)"}}\n',
            id="hash-mismatch",
        ),
        pytest.param(
            Anomaly("PROTECTION_MISSING", None, "trigger x: mode A", "mode D"),
            1,
            '{"result":"anomaly","type":"PROTECTION_MISSING","seq":null,'
            '"expected":"trigger x: mode A","found":"mode D"}\n',
            id="protection-missing",
        ),
        pytest.param(
            Anomaly("SEQ_GAP", 2, "2", "not an integer (type bool)"),
            1,
            '{"result":"anomaly","type":"SEQ_GAP","seq":2,'
            '"expected":"2","found":"not an integer (type bool)"}\n',
            id="seq-gap",
        ),
    ],
)
def test_result_maps_to_exit_code(
    outcome: Valid | Anomaly,
    code: int,
    stdout: str,
    fake_dsn: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = replace_verify(monkeypatch, outcome)
    assert cli.main(["verify"]) == code
    out, err = capsys.readouterr()
    assert (out, err) == (stdout, "")
    # The DSN reaches verify unchanged, from TRACECHAIN_DSN only.
    assert calls == [f"host=127.0.0.1 password={fake_dsn}"]


@pytest.mark.parametrize(
    "outcome",
    [
        pytest.param(Valid(0, 0, None), id="empty-with-seq"),
        pytest.param(Valid(0, None, FAKE_HASH), id="empty-with-hash"),
        pytest.param(Valid(2, None, FAKE_HASH), id="no-seq"),
        pytest.param(Valid(2, 2, None), id="no-hash"),
        pytest.param(Valid(-1, None, None), id="negative-count"),
        pytest.param(Valid(True, 1, FAKE_HASH), id="bool-count"),
    ],
)
def test_inconsistent_valid_result_exits_2(
    outcome: Valid,
    fake_dsn: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    replace_verify(monkeypatch, outcome)
    assert cli.main(["verify"]) == 2
    assert capsys.readouterr() == (
        "",
        '{"result":"error","step":"result","reason":"inconsistent valid result"}\n',
    )


def test_object_of_another_type_exits_2(
    fake_dsn: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    replace_verify(monkeypatch, "OK entries=0")
    assert cli.main(["verify"]) == 2
    assert capsys.readouterr() == (
        "",
        '{"result":"error","step":"unexpected","reason":"AttributeError"}\n',
    )


def test_verify_error_exits_2_with_step_and_detail(
    fake_dsn: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    replace_verify(monkeypatch, VerifyError("read_chain", "QueryCanceled"))
    assert cli.main(["verify"]) == 2
    assert capsys.readouterr() == (
        "",
        '{"result":"error","step":"read_chain","reason":"QueryCanceled"}\n',
    )


@pytest.mark.parametrize(
    "error",
    [RuntimeError, ValueError, KeyError, UnicodeEncodeError],
)
def test_unexpected_exception_exits_2_with_its_type_only(
    error: type[Exception],
    fake_dsn: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    message = f"host=127.0.0.1 password={fake_dsn}"
    raised = (
        UnicodeEncodeError("utf-8", message, 0, 1, message)
        if error is UnicodeEncodeError
        else error(message)
    )
    replace_verify(monkeypatch, raised)
    assert cli.main(["verify"]) == 2
    out, err = capsys.readouterr()
    assert fake_dsn not in out
    assert fake_dsn not in err
    assert (out, err) == (
        "",
        f'{{"result":"error","step":"unexpected","reason":"{error.__name__}"}}\n',
    )


# JSON lines (review.md R5, V7): one line, one object, keys in a fixed order, printable
# ASCII only. A fictional name and a terminal escape sequence stand for what a tampered
# catalogue or a bug of _verify.py could hand to the command.

ESCAPE = "\x1b[2J"
FICTIONAL_NAME = "Zo\u00e9 Exemple"
HOSTILE = f'{ESCAPE}{FICTIONAL_NAME}\n\x7f"\\'
# HOSTILE as json.dumps(..., ensure_ascii=True) writes it, between the quotes.
HOSTILE_ESCAPED = '\\u001b[2JZo\\u00e9 Exemple\\n\\u007f\\"\\\\'


@pytest.mark.parametrize(
    ("argv", "outcome", "code", "stream", "expected"),
    [
        pytest.param(
            ["verify"], Valid(0, None, None), 0, "out", ok(0, None, None), id="empty"
        ),
        pytest.param(
            ["verify"], Valid(5, 5, FAKE_HASH), 0, "out", ok(5, 5, FAKE_HASH), id="ok"
        ),
        pytest.param(
            ["verify"],
            Anomaly("SEQ_GAP", 4, "4", "5"),
            1,
            "out",
            anomaly("SEQ_GAP", 4, "4", "5"),
            id="anomaly",
        ),
        pytest.param(
            ["verify"],
            Anomaly("PROTECTION_MISSING", None, "rules on t: none", "r"),
            1,
            "out",
            anomaly("PROTECTION_MISSING", None, "rules on t: none", "r"),
            id="anomaly-without-seq",
        ),
        pytest.param(
            ["verify"],
            VerifyError("connect", "OperationalError"),
            2,
            "err",
            error("connect", "OperationalError"),
            id="error",
        ),
        pytest.param(
            ["verify", "--help"],
            Valid(0, None, None),
            2,
            "err",
            error("arguments", "usage: tracechain verify"),
            id="usage",
        ),
    ],
)
def test_output_is_one_json_line_with_keys_in_order(
    argv: list[str],
    outcome: object,
    code: int,
    stream: str,
    expected: dict[str, object],
    fake_dsn: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    json_line: JsonLine,
) -> None:
    replace_verify(monkeypatch, outcome)
    assert cli.main(argv) == code
    out, err = capsys.readouterr()
    printed, other = (out, err) if stream == "out" else (err, out)
    assert other == ""
    # json_line checks one line, valid JSON, compact form, printable ASCII, and the
    # keys in the order of expected with values of the same type.
    fields = json_line(printed, expected)
    assert list(fields) == list(expected)


def test_escape_sequence_and_non_ascii_name_are_escaped(
    fake_dsn: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    json_line: JsonLine,
) -> None:
    # Raw values, as if _verify.py had not escaped them: the JSON escaping of the
    # command is the second layer (R23).
    replace_verify(monkeypatch, Anomaly("PROTECTION_MISSING", None, HOSTILE, HOSTILE))
    assert cli.main(["verify"]) == 1
    out, err = capsys.readouterr()
    assert err == ""
    assert out == (
        '{"result":"anomaly","type":"PROTECTION_MISSING","seq":null,'
        f'"expected":"{HOSTILE_ESCAPED}","found":"{HOSTILE_ESCAPED}"}}\n'
    )
    assert "\x1b" not in out
    assert out.isascii()
    # Escaped, not dropped: the decoded values are the values given.
    fields = json_line(out, None)
    assert (fields["expected"], fields["found"]) == (HOSTILE, HOSTILE)


def test_escape_sequence_in_an_error_reason_is_escaped(
    fake_dsn: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    json_line: JsonLine,
) -> None:
    replace_verify(monkeypatch, VerifyError("read_chain", HOSTILE))
    assert cli.main(["verify"]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err == (
        f'{{"result":"error","step":"read_chain","reason":"{HOSTILE_ESCAPED}"}}\n'
    )
    assert json_line(err, None)["reason"] == HOSTILE


HOSTILE_SCRIPT = """
import sys
from jalonia.tracechain import _cli
from jalonia.tracechain._verify import Anomaly, VerifyError
hostile = "\\x1b[2JZo\\u00e9 Exemple"
if sys.argv[1] == "anomaly":
    _cli.verify = lambda conninfo: Anomaly("PROTECTION_MISSING", None, hostile, hostile)
else:
    def failing(conninfo):
        raise VerifyError("read_chain", hostile)
    _cli.verify = failing
sys.exit(_cli.main(["verify"]))
"""


@pytest.mark.parametrize(("case", "code"), [("anomaly", 1), ("error", 2)])
def test_output_bytes_are_printable_ascii(case: str, code: int) -> None:
    # The bytes the terminal would receive, whatever the encoding of the streams.
    environment = {
        name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ
    }
    environment["TRACECHAIN_DSN"] = f"host=127.0.0.1 password={canary()}"
    environment["PYTHONIOENCODING"] = "utf-8"
    # S603: the interpreter of the test run with a script written in this file.
    completed = subprocess.run(  # noqa: S603
        [sys.executable, "-c", HOSTILE_SCRIPT, case],
        env=environment,
        capture_output=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == code
    printed, other = (
        (completed.stdout, completed.stderr)
        if case == "anomaly"
        else (completed.stderr, completed.stdout)
    )
    assert other == b""
    assert printed.endswith(b"\n")
    assert printed.count(b"\n") == 1
    assert all(0x20 <= byte <= 0x7E for byte in printed[:-1])
    assert b"\x1b" not in printed
    assert b"\\u001b[2JZo\\u00e9 Exemple" in printed


@pytest.mark.parametrize(
    "outcome",
    [
        pytest.param(Anomaly("SEQ_GAP", True, "2", "3"), id="bool-seq"),  # type: ignore[arg-type]
        pytest.param(Anomaly("SEQ_GAP", "2", "2", "3"), id="text-seq"),  # type: ignore[arg-type]
        pytest.param(Anomaly("SEQ_GAP", 2, 2, "3"), id="integer-expected"),  # type: ignore[arg-type]
        pytest.param(Anomaly("SEQ_GAP", 2, "2", None), id="no-found"),  # type: ignore[arg-type]
        pytest.param(Anomaly(None, 2, "2", "3"), id="no-type"),  # type: ignore[arg-type]
    ],
)
def test_inconsistent_anomaly_result_exits_2(
    outcome: Anomaly,
    fake_dsn: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Deny by default: a line whose types differ from the documented ones is never
    # printed, and the result is not taken as an anomaly nor as valid.
    replace_verify(monkeypatch, outcome)
    assert cli.main(["verify"]) == 2
    assert capsys.readouterr() == (
        "",
        '{"result":"error","step":"result","reason":"inconsistent anomaly result"}\n',
    )


def test_verify_error_with_a_detail_of_another_type_exits_2(
    fake_dsn: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    replace_verify(monkeypatch, VerifyError("read_chain", 7))  # type: ignore[arg-type]
    assert cli.main(["verify"]) == 2
    assert capsys.readouterr() == (
        "",
        '{"result":"error","step":"result","reason":"inconsistent error"}\n',
    )


@pytest.mark.parametrize("value", [None, "", "  "])
def test_missing_or_empty_variable_never_calls_verify(
    value: str | None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    if value is None:
        monkeypatch.delenv("TRACECHAIN_DSN", raising=False)
    else:
        monkeypatch.setenv("TRACECHAIN_DSN", value)
    calls = replace_verify(monkeypatch, Valid(0, None, None))
    assert cli.main(["verify"]) == 2
    state = "is not set" if value is None else "is empty"
    assert capsys.readouterr() == (
        "",
        '{"result":"error","step":"environment",'
        f'"reason":"TRACECHAIN_DSN {state}"}}\n',
    )
    assert calls == []


def test_usage_error_in_process_never_calls_verify(
    fake_dsn: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = replace_verify(monkeypatch, Valid(0, None, None))
    assert cli.main(["verify", f"--dsn={fake_dsn}"]) == 2
    assert capsys.readouterr() == ("", USAGE_ERROR)
    assert calls == []


# Standard streams: a line that cannot be written exits 2.


class FailingStream(io.StringIO):
    """A text stream whose ``write`` or ``flush`` raises ``OSError``."""

    def __init__(self, failing: str) -> None:
        super().__init__()
        self.failing = failing

    def write(self, text: str) -> int:
        if self.failing == "write":
            raise OSError(28, "No space left on device")
        return super().write(text)

    def flush(self) -> None:
        if self.failing == "flush":
            raise OSError(32, "Broken pipe")
        super().flush()


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_missing_standard_stream_exits_2(
    stream: str, fake_dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = replace_verify(monkeypatch, Valid(0, None, None))
    monkeypatch.setattr(sys, stream, None)
    assert cli.main(["verify"]) == 2
    assert calls == []


@pytest.mark.parametrize("failing", ["write", "flush"])
@pytest.mark.parametrize(
    "outcome",
    [
        pytest.param(Valid(0, None, None), id="valid"),
        pytest.param(Anomaly("SEQ_GAP", 2, "2", "3"), id="anomaly"),
    ],
)
def test_failed_stdout_exits_2(
    failing: str,
    outcome: Valid | Anomaly,
    fake_dsn: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    replace_verify(monkeypatch, outcome)
    monkeypatch.setattr(sys, "stdout", FailingStream(failing))
    assert cli.main(["verify"]) == 2
    # OSError with errno EPIPE is built as BrokenPipeError.
    expected = "OSError" if failing == "write" else "BrokenPipeError"
    assert capsys.readouterr().err == (
        f'{{"result":"error","step":"unexpected","reason":"{expected}"}}\n'
    )


@pytest.mark.parametrize("failing", ["write", "flush"])
def test_failed_stderr_exits_2(
    failing: str, fake_dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    replace_verify(monkeypatch, VerifyError("read_chain", "QueryCanceled"))
    monkeypatch.setattr(sys, "stderr", FailingStream(failing))
    assert cli.main(["verify"]) == 2


CLOSED_STDOUT_SCRIPT = """
import sys
from jalonia.tracechain import _cli
from jalonia.tracechain._verify import Valid
_cli.verify = lambda conninfo: Valid(0, None, None)
sys.exit(_cli.main(["verify"]))
"""


def run_script_with_stdout(stdout: int) -> Completed:
    environment = {
        name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ
    }
    environment["TRACECHAIN_DSN"] = f"host=127.0.0.1 password={canary()}"
    # S603: the interpreter of the test run with a script written in this file.
    return subprocess.run(  # noqa: S603
        [sys.executable, "-c", CLOSED_STDOUT_SCRIPT],
        env=environment,
        stdout=stdout,
        stderr=subprocess.PIPE,
        text=True,
        timeout=120,
        check=False,
    )


def test_closed_stdout_pipe_exits_2() -> None:
    # The interpreter flushes stdout again at exit: without the line sent to
    # os.devnull, the exit code would be 120.
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        completed = run_script_with_stdout(write_end)
    finally:
        os.close(write_end)
    assert (completed.returncode, completed.stderr) == (
        2,
        '{"result":"error","step":"unexpected","reason":"BrokenPipeError"}\n',
    )


def test_full_device_on_stdout_exits_2() -> None:
    if not Path("/dev/full").exists():
        pytest.skip("/dev/full exists on Linux only")
    with Path("/dev/full").open("w") as full:
        completed = run_script_with_stdout(full.fileno())
    assert (completed.returncode, completed.stderr) == (
        2,
        '{"result":"error","step":"unexpected","reason":"OSError"}\n',
    )


# The tamper fixture itself.


@pytest.mark.db
def test_tamper_that_changes_no_row_fails_and_rolls_back(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    tamper: Tamper,
) -> None:
    append_entries(writer_journal, 3)
    with pytest.raises(pytest.fail.Exception, match="changed no row"):
        tamper(
            "UPDATE tracechain.tracechain_entries SET status = 'error' WHERE seq = %s",
            (99,),
        )
    modes = pg_admin.execute(
        "SELECT t.tgname, t.tgenabled FROM pg_catalog.pg_trigger AS t"
        " WHERE t.tgrelid = 'tracechain.tracechain_entries'::pg_catalog.regclass"
        " AND NOT t.tgisinternal ORDER BY t.tgname"
    ).fetchall()
    assert modes == [
        ("tracechain_entries_no_delete", "A"),
        ("tracechain_entries_no_truncate", "A"),
        ("tracechain_entries_no_update", "A"),
    ]
