"""No content in the trace (s06, TC-34; D04, D73, D111).

A fictional agent holds a fictional prompt (a name, an email, an IBAN and a free
sentence) for its whole run and writes the 5-step trace of B8 through a real
``Journal``. The leak search of conftest.py (``leak_needles``, ``leak_scan``) then reads
every column of every row of every table of the schema ``tracechain``, from the
catalogue, and the output of ``tracechain verify``, and looks for the prompt, its
values, any fragment of 4 characters or more of them, and their SHA-256.

The negative controls run the same agent with one deliberate leak on step 5, each
accepted by format 1 (the B4 limit: the library cannot tell that a text is personal
data), and require the search to find it. The refused attempts check that a value
refused by format 1 writes nothing and that the error leaves no trace of it.

Every value is fictional (rule 1). No assert prints a needle, a hit or an error text
(E03): failures use ``pytest.fail`` with fixed messages naming a place and a kind.
"""

import base64
import hashlib
import json
import logging
import re
import secrets
import subprocess
import time
import traceback
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from typing import Protocol

import pytest
from jalonia.tracechain import (
    HASHED_FIELDS,
    Entry,
    EntryValidationError,
    Journal,
    format_ts,
)
from psycopg import Connection

PgConnection = Connection[tuple[object, ...]]
Completed = subprocess.CompletedProcess[str]

# The fictional prompt. The bank code 99999 is not assigned in France (checked against
# the list of French monetary financial institutions, see review.md); the IBAN key and
# the RIB key are valid, so the IBAN looks real to a detector.
NAME = "Camille Nerval"
EMAIL = "camille.nerval@exemple.test"
IBAN = "FR76 9999 9000 4700 0314 1592 648"
SENTENCE = "Merci de rembourser ma commande annulée puis d'effacer mes données."
PROMPT = f"Bonjour, je suis {NAME} ({EMAIL}). Mon IBAN est {IBAN}. {SENTENCE}"
PROMPT_VALUES = {
    "name": NAME,
    "email": EMAIL,
    "iban": IBAN,
    "sentence": SENTENCE,
    "prompt": PROMPT,
}
IBAN_COMPACT = IBAN.replace(" ", "")
IBAN_BANK_CODE = "99999"
# A 4-gram of the prompt made of a to f only (in "effacer"), for attrs-hex-letters.
HEX_LETTERS = "face"
EMAIL_SHA256 = hashlib.sha256(EMAIL.encode("utf-8")).hexdigest()
EMAIL_SHA1 = hashlib.sha1(EMAIL.encode("utf-8"), usedforsecurity=False).hexdigest()
EMAIL_MD5 = hashlib.md5(EMAIL.encode("utf-8"), usedforsecurity=False).hexdigest()
# URL-safe base64 of the name; for this name it equals the standard form (no + or /).
NAME_BASE64URL = base64.urlsafe_b64encode(NAME.encode("utf-8")).decode().rstrip("=")
NAME_HEX = NAME.encode("utf-8").hex()

ACTOR = "agent:support"
TOOL = "crm.lookup"
TIMEOUT_CODE = "TOOL_TIMEOUT"
AGENT_VOCABULARY = (ACTOR, TOOL, TIMEOUT_CODE)

ENTRIES = "tracechain.tracechain_entries"
ENTRIES_TABLE = "tracechain_entries"
ENTRIES_COLUMNS = (*HASHED_FIELDS, "entry_hash")
STEPS = 5
MAX_DURATION_MS = 999
_YEAR_LIKE = re.compile(r"(?:19|20)[0-9]{2}", re.ASCII)
_TS = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z", re.ASCII
)


class Dsn(Protocol):
    def reveal(self) -> str: ...


class TracechainDsns(Protocol):
    @property
    def reader(self) -> Dsn: ...


class Needles(Protocol):
    """What this file uses of ``LeakNeedles`` (conftest.py)."""

    def has_fragment(self, text: str) -> bool: ...
    def holds_needle(self, text: str) -> bool: ...


class Hit(Protocol):
    @property
    def where(self) -> str: ...
    @property
    def column(self) -> str: ...
    @property
    def row(self) -> str: ...
    @property
    def kind(self) -> str: ...
    @property
    def length(self) -> int: ...
    @property
    def label(self) -> str: ...


class Scan(Protocol):
    @property
    def hits(self) -> tuple[Hit, ...]: ...
    @property
    def columns(self) -> dict[str, tuple[str, ...]]: ...
    @property
    def values(self) -> dict[tuple[str, str], tuple[tuple[str, str | None], ...]]: ...


class Parts(Protocol):
    """What this file uses of ``LeakParts`` (conftest.py)."""

    @property
    def haystack(self) -> Callable[..., object]: ...
    @property
    def search(self) -> Callable[[Needles, Iterable[object]], tuple[Hit, ...]]: ...


NeedlesFactory = Callable[[Mapping[str, str], Iterable[str]], Needles]
LeakScan = Callable[[PgConnection, Needles, Completed], Scan]
RunVerify = Callable[[Dsn | str | None], Completed]
JsonLine = Callable[[str, dict[str, object] | None], dict[str, object]]
Tamper = Callable[[str, tuple[object, ...]], int]


def _iban_key_is_valid(iban: str) -> bool:
    """ISO 13616 check: the rearranged IBAN, letters as numbers, modulo 97 is 1."""
    compact = iban.replace(" ", "")
    rearranged = compact[4:] + compact[:4]
    digits = "".join(str(int(char, 36)) for char in rearranged)
    return int(digits) % 97 == 1


def _rib_key_is_valid(iban: str) -> bool:
    """French RIB key: 97 - (89 bank + 15 branch + 3 account) mod 97."""
    bban = iban.replace(" ", "")[4:]
    bank, branch, account, key = bban[:5], bban[5:10], bban[10:21], bban[21:]
    remainder = (89 * int(bank) + 15 * int(branch) + 3 * int(account)) % 97
    return int(key) == 97 - remainder


def prompt_needles(factory: NeedlesFactory) -> Needles:
    """The needles of the prompt, after the preconditions on the prompt itself."""
    checks = (
        IBAN_COMPACT.startswith("FR")
        and len(IBAN_COMPACT) == 27
        and IBAN_COMPACT[4:9] == IBAN_BANK_CODE
        and _iban_key_is_valid(IBAN)
        and _rib_key_is_valid(IBAN),
        HEX_LETTERS in PROMPT and re.fullmatch(r"[a-f]{4}", HEX_LETTERS) is not None,
        _YEAR_LIKE.search(PROMPT.replace(" ", "")) is None,
        all(value in PROMPT for value in (NAME, EMAIL, IBAN, SENTENCE)),
    )
    if not all(checks):
        pytest.fail("the fictional prompt breaks a precondition", pytrace=False)
    return factory(PROMPT_VALUES, AGENT_VOCABULARY)


def crm_lookup(prompt: str) -> int:
    """The fake tool: receives the prompt, returns how many values it holds."""
    return sum(value in prompt for value in (NAME, EMAIL, IBAN, SENTENCE))


class FictionalAgent:
    """An agent that holds the prompt for its whole run and writes the 5 steps of B8.

    ``trace_id`` and ``span_id`` are drawn with ``secrets.token_hex`` and drawn again
    while one gives any hit of the search (a needle 4-gram, a needle decoded from its
    hex or base64, a digest window), so these caller-chosen columns need no
    exemption.
    """

    def __init__(self, prompt: str, needles: Needles) -> None:
        self._prompt = prompt
        self._needles = needles
        self.drawn: list[tuple[str, str]] = []

    def _draw(self, nbytes: int) -> str:
        while True:
            value = secrets.token_hex(nbytes)
            if value.count("0") != len(value) and not self._needles.holds_needle(value):
                return value

    def run(
        self, journal: Journal, leak: Mapping[str, object] | None = None
    ) -> list[Entry]:
        """Write the 5 steps; ``leak`` replaces fields of step 5 (negative controls)."""
        trace_id = self._draw(16)
        started = time.perf_counter_ns()
        count = crm_lookup(self._prompt)
        duration_ms = (time.perf_counter_ns() - started) // 1_000_000
        if duration_ms > MAX_DURATION_MS:
            pytest.fail("the fake tool ran 1,000 ms or more", pytrace=False)
        steps: list[dict[str, object]] = [
            {"action": "request.received", "status": "ok", "attrs": {"step": 1}},
            {
                "action": "tool.requested",
                "status": "ok",
                "attrs": {"step": 2, "tool": TOOL},
            },
            {
                "action": "tool.allowed",
                "status": "ok",
                "attrs": {"step": 3, "tool": TOOL},
            },
            {
                "action": "tool.executed",
                "status": "error",
                "error_code": TIMEOUT_CODE,
                "duration_ms": duration_ms,
                "attrs": {"step": 4, "tool": TOOL, "count": count},
            },
            {"action": "response.sent", "status": "ok", "attrs": {"step": 5}},
        ]
        if leak is not None:
            steps[-1] = {**steps[-1], **leak}
        entries: list[Entry] = []
        parent: str | None = None
        for step in steps:
            span_id = self._draw(8)
            fields: dict[str, object] = {
                "trace_id": trace_id,
                "span_id": span_id,
                "parent_span_id": parent,
                "actor": ACTOR,
                **step,
            }
            self.drawn.append((str(fields["trace_id"]), span_id))
            entries.append(journal.append(**fields))  # type: ignore[arg-type]
            parent = span_id
        return entries


def _stored_text(entry: Entry, column: str) -> str | None:
    """The ``::text`` form PostgreSQL gives of a field of ``entry`` other than attrs."""
    value: object = getattr(entry, column)
    return None if value is None else str(value)


def check_read_not_blind(
    scan: Scan, entries: list[Entry], window: tuple[str, str]
) -> None:
    """The search read the exact columns, every row, and the values written."""
    if scan.columns.get(ENTRIES_TABLE) != ENTRIES_COLUMNS:
        pytest.fail(
            "the leak search did not read exactly the 14 columns of the log",
            pytrace=False,
        )
    expected_rows = [str(entry.seq) for entry in entries]
    if expected_rows != [str(seq) for seq in range(1, STEPS + 1)]:
        pytest.fail("the agent did not write seq 1 to 5", pytrace=False)
    for column in ENTRIES_COLUMNS:
        read = scan.values.get((ENTRIES_TABLE, column), ())
        if [row for row, _ in read] != expected_rows:
            pytest.fail(
                f"the leak search did not read 5 rows of column {column}",
                pytrace=False,
            )
        for entry, (_, text) in zip(entries, read, strict=True):
            if column == "attrs":
                same = text is not None and json.dumps(
                    json.loads(text), sort_keys=True
                ) == json.dumps(dict(entry.attrs), sort_keys=True)
            else:
                same = text == _stored_text(entry, column)
            if not same:
                pytest.fail(
                    f"column {column} at seq {entry.seq} differs from the entry"
                    " written",
                    pytrace=False,
                )
    start, end = window
    if any(_TS.fullmatch(entry.ts) is None for entry in entries):
        pytest.fail("a ts is not in the exact B1 format", pytrace=False)
    if any(not start <= entry.ts <= end for entry in entries):
        pytest.fail("a ts is outside the time window of the test", pytrace=False)


def run_agent_and_verify(
    journal: Journal,
    needles: Needles,
    run_verify: RunVerify,
    reader: Dsn,
    leak: Mapping[str, object] | None = None,
) -> tuple[FictionalAgent, list[Entry], Completed, tuple[str, str]]:
    start = format_ts(datetime.now(UTC))
    agent = FictionalAgent(PROMPT, needles)
    entries = agent.run(journal, leak)
    end = format_ts(datetime.now(UTC))
    completed = run_verify(reader)
    if completed.returncode != 0:
        pytest.fail("tracechain verify did not exit 0", pytrace=False)
    return agent, entries, completed, (start, end)


@pytest.mark.db
def test_tc34_no_content_in_trace_nor_verify_output(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    run_verify: RunVerify,
    json_line: JsonLine,
    leak_needles: NeedlesFactory,
    leak_scan: LeakScan,
) -> None:
    needles = prompt_needles(leak_needles)
    agent, entries, completed, window = run_agent_and_verify(
        writer_journal, needles, run_verify, pg_tracechain.reader
    )
    scan = leak_scan(pg_admin, needles, completed)
    # Hits first: the checks below may print values, which hold no needle once the
    # search found none.
    if scan.hits:
        pytest.fail(
            "content of the prompt found: " + "; ".join(hit.label for hit in scan.hits),
            pytrace=False,
        )
    if [(entry.trace_id, entry.span_id) for entry in entries] != agent.drawn:
        pytest.fail("the stored ids differ from the ids drawn", pytrace=False)
    if entries[3].attrs.get("count") != crm_lookup(PROMPT):
        pytest.fail("the result of the fake tool was not recorded", pytrace=False)
    check_read_not_blind(scan, entries, window)
    expected: dict[str, object] = {
        "result": "ok",
        "entries": STEPS,
        "last_seq": STEPS,
        "last_entry_hash": entries[-1].entry_hash,
    }
    fields = json_line(completed.stdout, None)
    if [(key, type(value), value) for key, value in fields.items()] != [
        (key, type(value), value) for key, value in expected.items()
    ]:
        pytest.fail("the output of verify is not the expected line", pytrace=False)
    if completed.stderr != "":
        pytest.fail("tracechain verify wrote to stderr", pytrace=False)


# Negative controls: one deliberate leak on step 5 (seq 5), accepted by format 1, and
# the hit it must give: (column, kind, length of the longest match).
DIGITS = IBAN_COMPACT[2:]
LEAKS: dict[str, tuple[dict[str, object], tuple[str, str, int]]] = {
    "attrs-name": (
        {"attrs": {"step": 5, "tool": "camille.nerval"}},
        ("attrs", "fragment", len("camille.nerval")),
    ),
    "attrs-email-sha256": (
        {"attrs": {"step": 5, "reason_code": EMAIL_SHA256}},
        ("attrs", "sha256", 64),
    ),
    "actor-name-upper": (
        {"actor": "user:Camille.Nerval"},
        ("actor", "fragment", len("Camille.Nerval")),
    ),
    "error-code-iban": (
        {"status": "error", "error_code": IBAN_COMPACT.upper()},
        ("error_code", "fragment", len(IBAN_COMPACT)),
    ),
    "attrs-iban-digits": (
        {"attrs": {"step": 5, "tool": DIGITS[15:23]}},
        ("attrs", "fragment", 8),
    ),
    "duration-iban-digits": (
        {"duration_ms": int(DIGITS[15:19])},
        ("duration_ms", "fragment", 4),
    ),
    "trace-id-iban-digits": (
        {"trace_id": DIGITS + "a" * (32 - len(DIGITS))},
        ("trace_id", "fragment", len(DIGITS)),
    ),
    "attrs-hex-letters": (
        {"attrs": {"step": 5, "tool": HEX_LETTERS}},
        ("attrs", "fragment", len(HEX_LETTERS)),
    ),
    "actor-email-sha256-truncated": (
        {"actor": "user:" + EMAIL_SHA256[:32]},
        ("actor", "sha256", 16),
    ),
    "error-code-email-sha256-truncated": (
        {"status": "error", "error_code": EMAIL_SHA256[:16].upper()},
        ("error_code", "sha256", 16),
    ),
    "trace-id-email-md5": ({"trace_id": EMAIL_MD5}, ("trace_id", "md5", 32)),
    "actor-email-sha1-truncated": (
        {"actor": "user:" + EMAIL_SHA1[:32]},
        ("actor", "sha1", 16),
    ),
    "actor-name-base64": (
        {"actor": "user:" + NAME_BASE64URL},
        ("actor", "base64", len(NAME)),
    ),
    "trace-id-name-hex": (
        {"trace_id": NAME_HEX + "a" * (32 - len(NAME_HEX))},
        ("trace_id", "hex", len(NAME)),
    ),
}


@pytest.mark.db
@pytest.mark.parametrize("leak_id", list(LEAKS))
def test_tc34_search_finds_a_deliberate_leak(
    leak_id: str,
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    run_verify: RunVerify,
    leak_needles: NeedlesFactory,
    leak_scan: LeakScan,
) -> None:
    needles = prompt_needles(leak_needles)
    _, entries, completed, _ = run_agent_and_verify(
        writer_journal,
        needles,
        run_verify,
        pg_tracechain.reader,
        LEAKS[leak_id][0],
    )
    if [entry.seq for entry in entries] != list(range(1, STEPS + 1)):
        pytest.fail("the agent did not write seq 1 to 5", pytrace=False)
    scan = leak_scan(pg_admin, needles, completed)
    column, kind, length = LEAKS[leak_id][1]
    found = {
        (hit.where, hit.column, hit.row, hit.kind, hit.length) for hit in scan.hits
    }
    if (ENTRIES, column, str(STEPS), kind, length) not in found:
        pytest.fail(
            f"the search missed the leak in {column} at seq {STEPS}"
            f" (expected {kind} {length}); hits: "
            + "; ".join(hit.label for hit in scan.hits),
            pytrace=False,
        )
    elsewhere = [hit for hit in scan.hits if (hit.where, hit.row) != (ENTRIES, "5")]
    if elsewhere:
        pytest.fail(
            "the search found a hit outside seq 5: "
            + "; ".join(hit.label for hit in elsewhere),
            pytrace=False,
        )


# Refused attempts (Q-4): (field and rule of the refusal, fields of the attempt).
REFUSED: dict[str, tuple[tuple[str, str], dict[str, object]]] = {
    "actor-name-raw": (("actor", "format"), {"actor": "user:" + NAME}),
    "actor-email": (("actor", "format"), {"actor": "user:" + EMAIL}),
    "error-code-name": (
        ("error_code", "format"),
        {"status": "error", "error_code": NAME},
    ),
    "error-code-email": (
        ("error_code", "format"),
        {"status": "error", "error_code": EMAIL},
    ),
    "attrs-value-name-raw": (("attrs.tool", "format"), {"attrs": {"tool": NAME}}),
    "attrs-value-iban-raw": (
        ("attrs.tool", "format"),
        {"attrs": {"tool": IBAN.upper()}},
    ),
    "attrs-value-sentence": (
        ("attrs.tool", "format"),
        {"attrs": {"tool": SENTENCE}},
    ),
    "attrs-key-name": (("attrs", "key_not_allowed"), {"attrs": {"nerval": 1}}),
}


def _error_texts(error: BaseException) -> list[str]:
    """Every text a refusal can show, its chained exceptions included."""
    texts: list[str] = []
    current: BaseException | None = error
    while current is not None:
        texts.extend((str(current), repr(current)))
        texts.extend(str(arg) for arg in current.args)
        texts.extend(traceback.format_exception_only(current))
        if isinstance(current, EntryValidationError):
            texts.extend((current.field, current.rule))
        current = current.__cause__ or current.__context__
    return texts


def _row_count(conn: PgConnection) -> int:
    row = conn.execute(
        "SELECT pg_catalog.count(*) FROM ONLY tracechain.tracechain_entries"
    ).fetchone()
    if row is None or type(row[0]) is not int:
        pytest.fail("cannot count the rows of the log", pytrace=False)
    return row[0]


@pytest.mark.db
@pytest.mark.parametrize("attempt_id", list(REFUSED))
def test_tc34_refused_attempt_leaves_no_content(
    attempt_id: str,
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    run_verify: RunVerify,
    leak_needles: NeedlesFactory,
    leak_scan: LeakScan,
    leak_parts: Parts,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    recwarn: pytest.WarningsRecorder,
) -> None:
    needles = prompt_needles(leak_needles)
    caplog.set_level(logging.DEBUG)
    agent = FictionalAgent(PROMPT, needles)
    agent.run(writer_journal)
    if _row_count(pg_admin) != STEPS:
        pytest.fail("the agent did not write 5 rows", pytrace=False)
    (expected_field, expected_rule), attempt = REFUSED[attempt_id]
    fields: dict[str, object] = {
        "trace_id": secrets.token_hex(16),
        "span_id": secrets.token_hex(8),
        "parent_span_id": None,
        "actor": ACTOR,
        "action": "tool.requested",
        "status": "ok",
        **attempt,
    }
    refusal: EntryValidationError | None = None
    try:
        writer_journal.append(**fields)  # type: ignore[arg-type]
    except EntryValidationError as error:
        refusal = error
    except Exception:
        raise pytest.fail.Exception(
            f"attempt {attempt_id} raised another exception than EntryValidationError",
            pytrace=False,
        ) from None
    if refusal is None:
        pytest.fail(f"attempt {attempt_id} was accepted", pytrace=False)
    if (refusal.field, refusal.rule) != (expected_field, expected_rule):
        pytest.fail(
            f"attempt {attempt_id} was refused for another field or rule",
            pytrace=False,
        )
    # What the run and the refusal left on stdout, stderr, the logs and the warnings.
    out, err = capfd.readouterr()
    side_texts = [
        out,
        err,
        caplog.text,
        *(record.getMessage() for record in caplog.records),
        *(str(warning.message) for warning in recwarn),
    ]
    haystacks = [
        leak_parts.haystack("error", attempt_id, str(number), text)
        for number, text in enumerate(_error_texts(refusal), start=1)
    ]
    haystacks.extend(
        leak_parts.haystack("output", attempt_id, str(number), text)
        for number, text in enumerate(side_texts, start=1)
    )
    hits = leak_parts.search(needles, haystacks)
    if hits:
        pytest.fail(
            "the refusal or its output holds content of the prompt: "
            + "; ".join(hit.label for hit in hits),
            pytrace=False,
        )
    if _row_count(pg_admin) != STEPS:
        pytest.fail(f"attempt {attempt_id} wrote a row", pytrace=False)
    completed = run_verify(pg_tracechain.reader)
    if completed.returncode != 0:
        pytest.fail("tracechain verify did not exit 0", pytrace=False)
    scan = leak_scan(pg_admin, needles, completed)
    if scan.hits:
        pytest.fail(
            "content of the prompt found after the refusal: "
            + "; ".join(hit.label for hit in scan.hits),
            pytrace=False,
        )


# The exemptions of entry_hash and prev_hash hold only for verified values: a stored
# value changed by a superuser (triggers disabled for the UPDATE only, then restored by
# the tamper fixture) is searched in full.
TAMPERED_HASH = "sha256:" + DIGITS + "a" * (64 - len(DIGITS))
TAMPERS = {
    "entry-hash": (
        "UPDATE tracechain.tracechain_entries SET entry_hash = %s WHERE seq = 5",
        "entry_hash",
    ),
    "prev-hash": (
        "UPDATE tracechain.tracechain_entries SET prev_hash = %s WHERE seq = 5",
        "prev_hash",
    ),
}


@pytest.mark.db
@pytest.mark.parametrize("tamper_id", list(TAMPERS))
def test_tc34_search_exempts_only_verified_hashes(
    tamper_id: str,
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    run_verify: RunVerify,
    leak_needles: NeedlesFactory,
    leak_scan: LeakScan,
    tamper: Tamper,
) -> None:
    # Once a hash of seq 5 is changed, the entry_hash of seq 5 is no longer verified
    # (in the prev-hash case) and its random 64 hex are searched in full: a chance hit
    # comes in about 2 % of runs (digit 4-grams of the IBAN; the decoded hex and
    # base64 are much rarer). Hence hits on seq 5 and in the verify output are
    # tolerated; a future test that alters another row must account for it.
    needles = prompt_needles(leak_needles)
    run_agent_and_verify(writer_journal, needles, run_verify, pg_tracechain.reader)
    query, column = TAMPERS[tamper_id]
    if tamper(query, (TAMPERED_HASH,)) != 1:
        pytest.fail("the tamper did not change exactly one row", pytrace=False)
    completed = run_verify(pg_tracechain.reader)
    if completed.returncode != 1:
        pytest.fail("tracechain verify did not report the anomaly", pytrace=False)
    scan = leak_scan(pg_admin, needles, completed)
    found = {
        (hit.where, hit.column, hit.row, hit.kind, hit.length) for hit in scan.hits
    }
    if (ENTRIES, column, str(STEPS), "fragment", len(DIGITS)) not in found:
        pytest.fail(
            f"the search exempted an unverified {column} at seq {STEPS}; hits: "
            + "; ".join(hit.label for hit in scan.hits),
            pytrace=False,
        )
    elsewhere = [
        hit
        for hit in scan.hits
        if (hit.where, hit.row) != (ENTRIES, str(STEPS)) and hit.where != "verify"
    ]
    if elsewhere:
        pytest.fail(
            "the search found a hit elsewhere: "
            + "; ".join(hit.label for hit in elsewhere),
            pytrace=False,
        )


@pytest.mark.db
def test_tc34_search_reads_a_table_added_to_the_schema(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    run_verify: RunVerify,
    leak_needles: NeedlesFactory,
    leak_scan: LeakScan,
) -> None:
    # No seq column: the table is read in ctid order.
    needles = prompt_needles(leak_needles)
    _, _, completed, _ = run_agent_and_verify(
        writer_journal, needles, run_verify, pg_tracechain.reader
    )
    try:
        pg_admin.execute("CREATE TABLE tracechain.extra (note text)")
        pg_admin.execute(
            "INSERT INTO tracechain.extra (note) VALUES (%s)", ("camille.nerval",)
        )
        scan = leak_scan(pg_admin, needles, completed)
    finally:
        pg_admin.execute("DROP TABLE IF EXISTS tracechain.extra")
    if scan.columns.get("extra") != ("note",):
        pytest.fail("the search did not read the added table", pytrace=False)
    found = {(hit.where, hit.column, hit.kind, hit.length) for hit in scan.hits}
    if ("tracechain.extra", "note", "fragment", 14) not in found:
        pytest.fail("the search missed the leak in the added table", pytrace=False)


@pytest.mark.db
def test_tc34_search_fails_on_a_table_outside_the_schema(
    pg_tracechain: TracechainDsns,
    pg_admin: PgConnection,
    writer_journal: Journal,
    run_verify: RunVerify,
    leak_needles: NeedlesFactory,
    leak_scan: LeakScan,
) -> None:
    needles = prompt_needles(leak_needles)
    _, _, completed, _ = run_agent_and_verify(
        writer_journal, needles, run_verify, pg_tracechain.reader
    )
    refused = False
    try:
        pg_admin.execute("CREATE TABLE public.tracechain_stray (note text)")
        try:
            leak_scan(pg_admin, needles, completed)
        except pytest.fail.Exception:
            refused = True
    finally:
        pg_admin.execute("DROP TABLE IF EXISTS public.tracechain_stray")
    if not refused:
        pytest.fail("the search accepted a table outside the schema", pytrace=False)
