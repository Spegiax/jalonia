"""Entries of format 1 (contract B1, B3, B4): model, validation and hash (B2).

Validation is the barrier against personal data in the log (D73, D87) and its input
comes from callers that may be compromised (rule 4), so every check is strict:

- text rules use ``re.fullmatch`` with ASCII-only classes (``[0-9]``, never ``\\d``) and
  ``re.ASCII``, so a trailing newline or a non-ASCII digit never matches;
- type checks are exact (``type(x) is int``), so ``bool``, ``IntEnum`` and subclasses of
  ``str`` or ``dict`` are refused where they are not the exact type;
- fields are checked in B1 order and the first failure is raised (R6);
- nothing is fixed or filtered silently (rule 3).

Every refusal raises ``EntryValidationError`` with ``field`` and ``rule``. Its
message names the field and the rule, never the refused value (R2). An ``attrs`` key
outside the allow-list is reported as field ``attrs`` (the key itself may be a name);
``attrs.<key>`` is used only for an allowed key. Every refusal is raised ``from None``
so that no value stays in a chained traceback.

Rules (``rule`` attribute):

- ``type``: not the exact expected type (also ``attrs`` itself, or a value of
  ``attrs.<key>``);
- ``value``: ``format_version`` is not 1;
- ``range``: integer outside its bounds (``seq`` 1 to 2^53 - 1, ``duration_ms`` 0 to
  2^53 - 1, ``attrs.<key>`` within +-(2^53 - 1)), or a ``ts`` moment that cannot be
  converted to UTC (``format_ts``);
- ``format``: text not matching its pattern;
- ``date``: ``ts`` well formed but not a real UTC date and time (``2026-02-30``, second
  60, year 0);
- ``all_zero``: ``trace_id``, ``span_id`` or ``parent_span_id`` made only of zeros
  (D98);
- ``not_allowed``: ``action`` or ``status`` outside its closed list;
- ``required``: ``error_code`` missing while ``status`` is ``error`` or ``denied``;
- ``forbidden``: ``error_code`` given while ``status`` is ``ok``;
- ``key_type``: an ``attrs`` key that is not an exact ``str`` (field ``attrs``);
- ``key_not_allowed``: an ``attrs`` key outside ``ATTRS_KEYS`` (field ``attrs``);
- ``genesis``: ``prev_hash`` equal to ``GENESIS_PREV_HASH`` while ``seq`` is not 1, or
  different from it while ``seq`` is 1 (R4);
- ``timezone``: ``format_ts`` given a naive datetime, or one whose ``utcoffset()`` is
  ``None``, raises, or returns a value ``datetime`` refuses;
- ``mismatch``: an ``Entry`` built directly with an ``entry_hash`` that is not the hash
  of its fields (R14).
"""

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType
from typing import cast

from jalonia.tracechain._canonical import (
    MAX_SAFE_INTEGER,
    CanonicalFormError,
    canonical_bytes,
)

__all__ = [
    "ACTIONS",
    "ATTRS_KEYS",
    "FORMAT_VERSION",
    "GENESIS_PREV_HASH",
    "HASHED_FIELDS",
    "STATUSES",
    "Entry",
    "EntryValidationError",
    "build_entry",
    "compute_entry_hash",
    "format_ts",
]

FORMAT_VERSION = 1
"""The only format of V1 (B1)."""

GENESIS_PREV_HASH = "sha256:" + "0" * 64
"""``prev_hash`` of the entry with ``seq`` 1, and of no other entry (B1, R4)."""

ACTIONS: frozenset[str] = frozenset(
    {
        "request.received",
        "pii.masked",
        "pii.unmasked",
        "egress.allowed",
        "egress.blocked",
        "llm.call",
        "tool.requested",
        "tool.allowed",
        "tool.denied",
        "injection.suspected",
        "session.tainted",
        "approval.requested",
        "approval.granted",
        "approval.denied",
        "approval.expired",
        "action.deferred",
        "action.cancelled",
        "token.issued",
        "tool.executed",
        "reconciliation.alert",
        "response.sent",
    }
)
"""The closed list of actions (B3)."""

STATUSES: frozenset[str] = frozenset({"ok", "error", "denied"})
"""The closed list of statuses (B1)."""

ATTRS_KEYS: frozenset[str] = frozenset({"tool", "step", "count", "reason_code"})
"""The allow-list of ``attrs`` keys (B4)."""

HASHED_FIELDS: tuple[str, ...] = (
    "format_version",
    "seq",
    "ts",
    "trace_id",
    "span_id",
    "parent_span_id",
    "actor",
    "action",
    "status",
    "error_code",
    "duration_ms",
    "attrs",
    "prev_hash",
)
"""The 13 fields covered by ``entry_hash``, in B1 order (B2: all but ``entry_hash``)."""

_HASHED_SET = frozenset(HASHED_FIELDS)

_TS = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})\.([0-9]{3})Z",
    re.ASCII,
)
_TRACE_ID = re.compile(r"[0-9a-f]{32}", re.ASCII)
_SPAN_ID = re.compile(r"[0-9a-f]{16}", re.ASCII)
# D96: exactly one colon; neither part may contain one.
_ACTOR = re.compile(r"[a-z][a-z0-9_-]{0,31}:[A-Za-z0-9._-]{1,64}", re.ASCII)
_ERROR_CODE = re.compile(r"[A-Z0-9_]{1,64}", re.ASCII)
_ATTRS_TEXT = re.compile(r"[a-z0-9._-]{1,64}", re.ASCII)
_HASH = re.compile(r"sha256:[0-9a-f]{64}", re.ASCII)


class EntryValidationError(ValueError):
    """An entry field breaks a rule of format 1.

    ``field`` names the field (``attrs.<key>`` for a value of an allowed ``attrs`` key);
    ``rule`` names the broken rule (see the module docstring). The value is never in the
    message.
    """

    field: str
    rule: str

    def __init__(self, field: str, rule: str) -> None:
        super().__init__(f"entry refused: field {field}, rule {rule}")
        self.field = field
        self.rule = rule

    def __reduce__(self) -> tuple[type[EntryValidationError], tuple[str, str]]:
        return (type(self), (self.field, self.rule))


def _refuse(field: str, rule: str) -> EntryValidationError:
    return EntryValidationError(field, rule)


def _check_seq_like(field: str, value: object, minimum: int) -> None:
    if type(value) is not int:
        raise _refuse(field, "type") from None
    if not minimum <= value <= MAX_SAFE_INTEGER:
        raise _refuse(field, "range") from None


def _check_text(field: str, value: object, pattern: re.Pattern[str]) -> str:
    if type(value) is not str:
        raise _refuse(field, "type") from None
    if pattern.fullmatch(value) is None:
        raise _refuse(field, "format") from None
    return value


def _check_ts(value: object) -> None:
    if type(value) is not str:
        raise _refuse("ts", "type") from None
    match = _TS.fullmatch(value)
    if match is None:
        raise _refuse("ts", "format") from None
    year, month, day, hour, minute, second, millis = (int(g) for g in match.groups())
    try:
        datetime(year, month, day, hour, minute, second, millis * 1000, tzinfo=UTC)
    except ValueError:
        raise _refuse("ts", "date") from None


def _check_id(field: str, value: object, pattern: re.Pattern[str]) -> None:
    text = _check_text(field, value, pattern)
    if text.count("0") == len(text):
        raise _refuse(field, "all_zero") from None


def _check_closed(field: str, value: object, allowed: frozenset[str]) -> str:
    if type(value) is not str:
        raise _refuse(field, "type") from None
    if value not in allowed:
        raise _refuse(field, "not_allowed") from None
    return value


def _check_error_code(value: object, status: str) -> None:
    if value is None:
        if status != "ok":
            raise _refuse("error_code", "required") from None
        return
    if status == "ok":
        raise _refuse("error_code", "forbidden") from None
    _check_text("error_code", value, _ERROR_CODE)


def _check_attrs(value: object) -> None:
    """Check ``value``, the private copy of ``attrs``."""
    if type(value) is not dict:
        raise _refuse("attrs", "type") from None
    for key, item in value.items():
        if type(key) is not str:
            raise _refuse("attrs", "key_type") from None
        if key not in ATTRS_KEYS:
            raise _refuse("attrs", "key_not_allowed") from None
        field = f"attrs.{key}"
        if type(item) is bool:
            continue
        if type(item) is int:
            if not -MAX_SAFE_INTEGER <= item <= MAX_SAFE_INTEGER:
                raise _refuse(field, "range") from None
            continue
        if type(item) is str:
            if _ATTRS_TEXT.fullmatch(item) is None:
                raise _refuse(field, "format") from None
            continue
        raise _refuse(field, "type") from None


def _validated_fields(
    *,
    format_version: object,
    seq: object,
    ts: object,
    trace_id: object,
    span_id: object,
    parent_span_id: object,
    actor: object,
    action: object,
    status: object,
    error_code: object,
    duration_ms: object,
    attrs: object,
    prev_hash: object,
) -> dict[str, object]:
    """Return the 13 hashed fields, ``attrs`` replaced by a checked private copy.

    The copy is made before any check, so a caller changing its dict during or after
    the call can never slip a refused value past the checks. Raises
    ``EntryValidationError`` on the first failure, in B1 order.
    """
    attrs_copy: object = attrs
    if type(attrs) is dict:
        attrs_copy = dict(cast(dict[object, object], attrs))

    if type(format_version) is not int:
        raise _refuse("format_version", "type") from None
    if format_version != FORMAT_VERSION:
        raise _refuse("format_version", "value") from None
    _check_seq_like("seq", seq, 1)
    _check_ts(ts)
    _check_id("trace_id", trace_id, _TRACE_ID)
    _check_id("span_id", span_id, _SPAN_ID)
    if parent_span_id is not None:
        _check_id("parent_span_id", parent_span_id, _SPAN_ID)
    _check_text("actor", actor, _ACTOR)
    _check_closed("action", action, ACTIONS)
    checked_status = _check_closed("status", status, STATUSES)
    _check_error_code(error_code, checked_status)
    if duration_ms is not None:
        _check_seq_like("duration_ms", duration_ms, 0)
    _check_attrs(attrs_copy)
    checked_prev = _check_text("prev_hash", prev_hash, _HASH)
    if (checked_prev == GENESIS_PREV_HASH) != (seq == 1):
        raise _refuse("prev_hash", "genesis") from None

    return {
        "format_version": format_version,
        "seq": seq,
        "ts": ts,
        "trace_id": trace_id,
        "span_id": span_id,
        "parent_span_id": parent_span_id,
        "actor": actor,
        "action": action,
        "status": status,
        "error_code": error_code,
        "duration_ms": duration_ms,
        "attrs": attrs_copy,
        "prev_hash": prev_hash,
    }


def compute_entry_hash(fields: dict[str, object]) -> str:
    """Return ``"sha256:"`` + hex SHA-256 of the canonical form of ``fields``.

    ``fields`` must be an exact ``dict`` holding exactly the 13 ``HASHED_FIELDS``. Only
    canonical types are checked, not the B1 rules (R7), so s04 can hash a tampered row.
    Any input that cannot be hashed raises ``CanonicalFormError`` and nothing else
    (R15): rule ``type`` if ``fields`` is not an exact ``dict``, ``key_type`` for a key
    that is not an exact ``str``, ``field_set`` for a missing field, an extra field or
    ``entry_hash`` itself, and every refusal of ``canonical_bytes``. The annotation
    says ``dict``; the run-time check stays because callers may be untyped (R27).
    """
    if type(fields) is not dict:
        raise CanonicalFormError("type") from None
    for key in fields:
        if type(key) is not str:
            raise CanonicalFormError("key_type") from None
    if len(fields) != len(_HASHED_SET) or set(fields) != _HASHED_SET:
        raise CanonicalFormError("field_set") from None
    return "sha256:" + hashlib.sha256(canonical_bytes(fields)).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True)
class Entry:
    """One entry of format 1, valid and with its hash checked.

    A direct call is not trusted (rule 4): ``__post_init__`` validates every field and
    recomputes ``entry_hash``, and refuses the object (field ``entry_hash``, rule
    ``mismatch``) if the given hash differs. ``attrs`` is a read-only view over a
    private copy of the dict given.

    The guarantee holds at construction only. Python cannot stop code in the same
    process from changing a frozen dataclass (``object.__setattr__``) or the dict
    behind ``attrs``, so a consumer must never trust an ``Entry`` it did not build
    itself in the same call: s03's ``append`` builds its own entry with
    ``build_entry``.
    """

    format_version: int
    seq: int
    ts: str
    trace_id: str
    span_id: str
    parent_span_id: str | None
    actor: str
    action: str
    status: str
    error_code: str | None
    duration_ms: int | None
    attrs: Mapping[str, int | bool | str]
    prev_hash: str
    entry_hash: str

    def __post_init__(self) -> None:
        fields = _validated_fields(
            format_version=self.format_version,
            seq=self.seq,
            ts=self.ts,
            trace_id=self.trace_id,
            span_id=self.span_id,
            parent_span_id=self.parent_span_id,
            actor=self.actor,
            action=self.action,
            status=self.status,
            error_code=self.error_code,
            duration_ms=self.duration_ms,
            attrs=self.attrs,
            prev_hash=self.prev_hash,
        )
        given: object = self.entry_hash
        if type(given) is not str:
            raise _refuse("entry_hash", "type") from None
        if given != compute_entry_hash(fields):
            raise _refuse("entry_hash", "mismatch") from None
        attrs_copy = cast(dict[str, int | bool | str], fields["attrs"])
        object.__setattr__(self, "attrs", MappingProxyType(attrs_copy))

    def hashed_fields(self) -> dict[str, object]:
        """Return a new plain dict of the 13 hashed fields, ``attrs`` as a plain dict.

        ``compute_entry_hash(entry.hashed_fields()) == entry.entry_hash``.
        """
        return {
            "format_version": self.format_version,
            "seq": self.seq,
            "ts": self.ts,
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "actor": self.actor,
            "action": self.action,
            "status": self.status,
            "error_code": self.error_code,
            "duration_ms": self.duration_ms,
            "attrs": dict(self.attrs),
            "prev_hash": self.prev_hash,
        }


def build_entry(
    *,
    format_version: int,
    seq: int,
    ts: str,
    trace_id: str,
    span_id: str,
    parent_span_id: str | None,
    actor: str,
    action: str,
    status: str,
    error_code: str | None,
    duration_ms: int | None,
    attrs: dict[str, int | bool | str],
    prev_hash: str,
) -> Entry:
    """Validate the fields of an entry, compute its hash and return the ``Entry``.

    ``attrs`` must be an exact ``dict`` (``None`` is refused: s03 maps it to ``{}``,
    R5); it is copied before any check. Raises ``EntryValidationError`` on the first
    failure, in B1 order.
    """
    fields = _validated_fields(
        format_version=format_version,
        seq=seq,
        ts=ts,
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id=parent_span_id,
        actor=actor,
        action=action,
        status=status,
        error_code=error_code,
        duration_ms=duration_ms,
        attrs=attrs,
        prev_hash=prev_hash,
    )
    entry_hash = compute_entry_hash(fields)
    return Entry(
        format_version=format_version,
        seq=seq,
        ts=ts,
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id=parent_span_id,
        actor=actor,
        action=action,
        status=status,
        error_code=error_code,
        duration_ms=duration_ms,
        attrs=cast(dict[str, int | bool | str], fields["attrs"]),
        prev_hash=prev_hash,
        entry_hash=entry_hash,
    )


def format_ts(moment: datetime) -> str:
    """Return the B1 ``ts`` text (``YYYY-MM-DDTHH:MM:SS.mmmZ``) of ``moment``.

    ``moment`` must be an exact, timezone-aware ``datetime``: a naive one, or one whose
    ``utcoffset()`` is ``None``, is refused (field ``ts``, rule ``timezone``). It is
    converted to UTC and truncated (never rounded) to the millisecond. The text is
    built from explicit fields, never ``strftime``, whose year padding differs between
    platforms.
    """
    if type(moment) is not datetime:
        raise _refuse("ts", "type") from None
    # ``utcoffset()`` runs the caller's ``tzinfo`` code, which may raise anything or
    # return a value that ``datetime`` refuses (``TypeError``, ``ValueError`` whose
    # message holds the offset): every such failure is a ``timezone`` refusal.
    try:
        offset = moment.utcoffset()
    except Exception:
        raise _refuse("ts", "timezone") from None
    if offset is None:
        raise _refuse("ts", "timezone") from None
    # The conversion uses the offset read once above, so a ``tzinfo`` that answers
    # differently on a second call cannot change the moment after the check.
    try:
        utc = (moment.replace(tzinfo=None) - offset).replace(tzinfo=UTC)
    except OverflowError:
        raise _refuse("ts", "range") from None
    except ValueError, TypeError:
        raise _refuse("ts", "timezone") from None
    return (
        f"{utc.year:04d}-{utc.month:02d}-{utc.day:02d}"
        f"T{utc.hour:02d}:{utc.minute:02d}:{utc.second:02d}"
        f".{utc.microsecond // 1000:03d}Z"
    )
