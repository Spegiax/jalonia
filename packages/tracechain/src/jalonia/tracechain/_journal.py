"""Appending entries to the PostgreSQL log (contract B5; decisions D101, D104, D105).

``Journal(conninfo)`` opens one new connection per append and closes it at the end
(D101). One append is one transaction:

1. isolation forced to ``READ COMMITTED`` and, by ``set_config`` with ``is_local``,
   ``search_path = pg_catalog, pg_temp``, ``lock_timeout`` and ``synchronous_commit``,
   over any default of the database or the role; ``synchronous_commit`` is set to
   ``on`` unless the session already uses the stronger ``remote_apply``, which is kept;
   the four values are read back and checked;
2. ``pg_catalog.pg_advisory_xact_lock`` on a fixed key (D105), alone in its statement;
3. the last ``seq`` and ``entry_hash`` read in a separate statement, from the table
   ``ONLY`` (never a child table): under ``READ COMMITTED`` each statement takes a new
   snapshot, so this one sees the commit of the previous lock holder;
4. the entry built by ``build_entry`` (never an ``Entry`` from the caller), inserted,
   then ``COMMIT``. The ``INSERT`` must report exactly one row: a rule or a trigger
   that silently drops the row fails the append at step ``insert``.

Every name in the SQL is schema-qualified, so a table or a function of the same name
earlier in a role's ``search_path`` is never used. Every value is a query parameter.

Errors. The caller's fields are validated before any database access: an invalid input
raises ``EntryValidationError`` and opens no connection. Any other failure raises
``JournalError`` naming the step and the exception type, never the conninfo nor the
driver text, which can repeat parts of it. The error is raised after the ``except``
block has ended, so ``__cause__`` and ``__context__`` are both ``None``. A failure
during ``COMMIT`` raises ``AppendOutcomeUnknownError``: the entry may or may not be
written (D104). There is no automatic retry. On every failure the connection is
closed without commit, so the server rolls the transaction back and nothing is written.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import NoReturn, final

import psycopg
from jalonia.tracechain._entry import (
    FORMAT_VERSION,
    GENESIS_PREV_HASH,
    Entry,
    EntryValidationError,
    build_entry,
    format_ts,
)
from psycopg.types.json import Jsonb

__all__ = [
    "LOCK_KEY",
    "AppendOutcomeUnknownError",
    "Journal",
    "JournalError",
]

LOCK_KEY = 0x7472616365636831
"""Key of the advisory lock taken by every append: the ASCII bytes ``tracech1`` read as
a signed 64-bit integer. Fixed, so one journal per database (D105)."""

_MAX_TIMEOUT = 2_147_483_647
"""Largest ``lock_timeout`` PostgreSQL accepts, in milliseconds (also used as the bound
of ``connect_timeout_s``)."""

_DRY_RUN_TS = "1970-01-01T00:00:00.000Z"
"""A valid ``ts`` for the validation of the caller's fields, before the real one."""

# set_config with is_local true is SET LOCAL, with the value as a query parameter.
# synchronous_commit: off, local and remote_write are weaker than on and are raised to
# on; remote_apply is stronger and kept (current_setting gives the canonical name).
_CONFIGURE = (
    "SELECT pg_catalog.set_config('search_path', 'pg_catalog, pg_temp', true),"
    " pg_catalog.set_config('lock_timeout', %s, true),"
    " pg_catalog.set_config('synchronous_commit',"
    " CASE pg_catalog.current_setting('synchronous_commit')"
    " WHEN 'remote_apply' THEN 'remote_apply' ELSE 'on' END, true)"
)
_SYNCHRONOUS_COMMIT_ACCEPTED = frozenset({"on", "remote_apply"})
# Read back in a separate statement; pg_settings gives lock_timeout in milliseconds.
_READ_SETTINGS = (
    "SELECT pg_catalog.current_setting('search_path'),"
    " (SELECT s.setting FROM pg_catalog.pg_settings AS s"
    " WHERE s.name = 'lock_timeout'),"
    " pg_catalog.current_setting('synchronous_commit'),"
    " pg_catalog.current_setting('transaction_isolation')"
)
_LOCK = "SELECT pg_catalog.pg_advisory_xact_lock(%s::pg_catalog.int8)"
_READ_LAST = (
    "SELECT seq, entry_hash FROM ONLY tracechain.tracechain_entries"
    " ORDER BY seq DESC LIMIT 1"
)
_INSERT = (
    "INSERT INTO tracechain.tracechain_entries"
    " (format_version, seq, ts, trace_id, span_id, parent_span_id, actor, action,"
    " status, error_code, duration_ms, attrs, prev_hash, entry_hash)"
    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)

_Connection = psycopg.Connection[tuple[object, ...]]


class JournalError(Exception):
    """An append failed and wrote nothing (except ``AppendOutcomeUnknownError``).

    ``step`` names the step that failed (``connect``, ``configure``, ``lock``,
    ``read_last``, ``build``, ``insert``, ``commit``); ``detail`` gives the exception
    type or the reason. Neither ever holds the conninfo or a field value.
    """

    step: str
    detail: str

    def __init__(self, step: str, detail: str) -> None:
        super().__init__(f"append failed: step {step}, {detail}")
        self.step = step
        self.detail = detail

    def __reduce__(self) -> tuple[type[JournalError], tuple[str, str]]:
        return (type(self), (self.step, self.detail))


class AppendOutcomeUnknownError(JournalError):
    """``COMMIT`` failed: the entry may or may not be written (D104).

    No automatic retry: a retry may record the action twice (the chain stays valid).
    """


@dataclass(frozen=True, slots=True)
class _Failure:
    """What the transaction recorded about a failure: no exception, no driver text."""

    step: str
    detail: str

    def error(self) -> JournalError:
        if self.step == "commit":
            return AppendOutcomeUnknownError(self.step, self.detail)
        return JournalError(self.step, self.detail)


def _now() -> datetime:
    """Time source of ``ts``: the current moment in UTC. Replaced in TC-30 only."""
    return datetime.now(UTC)


def _check_timeout(name: str, value: object) -> int:
    # bool is a subclass of int: an exact type check refuses True and False. 0 means
    # "wait forever" in libpq and PostgreSQL, so it is refused too (rule 3).
    if type(value) is not int:
        raise ValueError(f"{name} must be an int") from None
    if not 0 < value <= _MAX_TIMEOUT:
        raise ValueError(f"{name} must be between 1 and {_MAX_TIMEOUT}") from None
    return value


@final
class Journal:
    """The log in the PostgreSQL database named by ``conninfo`` (D101).

    ``conninfo`` is a libpq connection string or URI; it is kept in a closure, never in
    an attribute, so no ``repr`` shows it, and a ``Journal`` cannot be pickled.
    ``connect_timeout_s`` and ``lock_timeout_ms`` must be exact ``int`` from 1 to
    2,147,483,647; anything else raises ``ValueError``.
    """

    __slots__ = ("_connect_timeout_s", "_conninfo", "_lock_timeout_ms")
    _conninfo: Callable[[], str]
    _connect_timeout_s: int
    _lock_timeout_ms: int

    def __init__(
        self,
        conninfo: str,
        *,
        connect_timeout_s: int = 10,
        lock_timeout_ms: int = 10_000,
    ) -> None:
        if type(conninfo) is not str:
            raise TypeError("conninfo must be a str") from None
        connect_timeout = _check_timeout("connect_timeout_s", connect_timeout_s)
        lock_timeout = _check_timeout("lock_timeout_ms", lock_timeout_ms)
        object.__setattr__(self, "_conninfo", lambda: conninfo)
        object.__setattr__(self, "_connect_timeout_s", connect_timeout)
        object.__setattr__(self, "_lock_timeout_ms", lock_timeout)

    def __setattr__(self, name: str, value: object) -> NoReturn:
        raise AttributeError("Journal is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        raise AttributeError("Journal is immutable")

    def __repr__(self) -> str:
        return (
            f"Journal(<conninfo redacted>, connect_timeout_s={self._connect_timeout_s},"
            f" lock_timeout_ms={self._lock_timeout_ms})"
        )

    def __reduce__(self) -> NoReturn:
        raise TypeError("Journal cannot be pickled: it holds the conninfo")

    def append(
        self,
        trace_id: str,
        span_id: str,
        parent_span_id: str | None,
        actor: str,
        action: str,
        status: str,
        error_code: str | None = None,
        duration_ms: int | None = None,
        attrs: dict[str, int | bool | str] | None = None,
    ) -> Entry:
        """Append one entry and return it, as written (contract B5).

        Raises ``EntryValidationError`` for an invalid field (no connection opened),
        ``AppendOutcomeUnknownError`` if ``COMMIT`` failed, and ``JournalError`` for
        any other failure; in the last case nothing is written.
        """
        # attrs None means no attributes (s02 R5). The dry build validates every field
        # of the caller with a fixed seq, ts and prev_hash, before any database access.
        checked = build_entry(
            format_version=FORMAT_VERSION,
            seq=1,
            ts=_DRY_RUN_TS,
            trace_id=trace_id,
            span_id=span_id,
            parent_span_id=parent_span_id,
            actor=actor,
            action=action,
            status=status,
            error_code=error_code,
            duration_ms=duration_ms,
            attrs={} if attrs is None else attrs,
            prev_hash=GENESIS_PREV_HASH,
        )
        outcome = self._append_checked(checked)
        if isinstance(outcome, _Failure):
            # Raised here, outside any except block: no __cause__, no __context__.
            raise outcome.error()
        return outcome

    def _append_checked(self, checked: Entry) -> Entry | _Failure:
        """Run the append transaction for the fields of ``checked``.

        Never raises an ``Exception``: a failure is returned as a ``_Failure`` that
        keeps the step and the exception type name only. The connection is always
        closed; closed without commit, the transaction is rolled back by the server.
        """
        step = "connect"
        conn: _Connection | None = None
        try:
            conn = psycopg.connect(
                self._conninfo(),
                connect_timeout=self._connect_timeout_s,
                autocommit=False,
            )
            # Sent as BEGIN ISOLATION LEVEL READ COMMITTED by the first statement.
            conn.isolation_level = psycopg.IsolationLevel.READ_COMMITTED

            step = "configure"
            conn.execute(_CONFIGURE, (str(self._lock_timeout_ms),))
            settings = conn.execute(_READ_SETTINGS).fetchone()
            if (
                settings is None
                or len(settings) != 4
                or settings[0] != "pg_catalog, pg_temp"
                or settings[1] != str(self._lock_timeout_ms)
                or settings[2] not in _SYNCHRONOUS_COMMIT_ACCEPTED
                or settings[3] != "read committed"
            ):
                return _Failure(step, "session settings not applied")

            step = "lock"
            conn.execute(_LOCK, (LOCK_KEY,))

            step = "read_last"
            last = conn.execute(_READ_LAST).fetchone()

            step = "build"
            if last is None:
                seq, prev_hash = 1, GENESIS_PREV_HASH
            else:
                last_seq, last_hash = last
                if type(last_seq) is not int or type(last_hash) is not str:
                    return _Failure(step, "last entry malformed (column type)")
                seq, prev_hash = last_seq + 1, last_hash
            try:
                entry = build_entry(
                    format_version=FORMAT_VERSION,
                    seq=seq,
                    ts=format_ts(_now()),
                    trace_id=checked.trace_id,
                    span_id=checked.span_id,
                    parent_span_id=checked.parent_span_id,
                    actor=checked.actor,
                    action=checked.action,
                    status=checked.status,
                    error_code=checked.error_code,
                    duration_ms=checked.duration_ms,
                    attrs=dict(checked.attrs),
                    prev_hash=prev_hash,
                )
            except EntryValidationError as refusal:
                # The caller's fields were checked already: a refusal here comes from
                # the last row of the database or from the time source.
                return _Failure(
                    step,
                    f"last entry or clock malformed (field {refusal.field},"
                    f" rule {refusal.rule})",
                )

            step = "insert"
            inserted = conn.execute(
                _INSERT,
                (
                    entry.format_version,
                    entry.seq,
                    entry.ts,
                    entry.trace_id,
                    entry.span_id,
                    entry.parent_span_id,
                    entry.actor,
                    entry.action,
                    entry.status,
                    entry.error_code,
                    entry.duration_ms,
                    Jsonb(dict(entry.attrs)),
                    entry.prev_hash,
                    entry.entry_hash,
                ),
            )
            # A rule (DO INSTEAD NOTHING) or a BEFORE trigger returning NULL drops the
            # row without an error: anything but exactly one row is a failure.
            if inserted.rowcount != 1:
                return _Failure(step, "row not written")

            step = "commit"
            conn.commit()
            return entry
        except Exception as error:
            # Only the type name is kept: the driver text may repeat the conninfo.
            return _Failure(step, type(error).__name__)
        finally:
            if conn is not None:
                conn.close()
