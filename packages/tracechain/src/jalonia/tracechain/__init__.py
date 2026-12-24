"""tracechain: tamper-evident log of AI actions.

Public names are re-exported here; the private modules may move.
"""

from jalonia.tracechain._canonical import (
    MAX_SAFE_INTEGER,
    CanonicalFormError,
    canonical_bytes,
)
from jalonia.tracechain._entry import (
    ACTIONS,
    ATTRS_KEYS,
    FORMAT_VERSION,
    GENESIS_PREV_HASH,
    HASHED_FIELDS,
    STATUSES,
    Entry,
    EntryValidationError,
    build_entry,
    compute_entry_hash,
    format_ts,
)
from jalonia.tracechain._journal import (
    AppendOutcomeUnknownError,
    Journal,
    JournalError,
)
from jalonia.tracechain._schema import schema_sql

__all__ = [
    "ACTIONS",
    "ATTRS_KEYS",
    "FORMAT_VERSION",
    "GENESIS_PREV_HASH",
    "HASHED_FIELDS",
    "MAX_SAFE_INTEGER",
    "STATUSES",
    "AppendOutcomeUnknownError",
    "CanonicalFormError",
    "Entry",
    "EntryValidationError",
    "Journal",
    "JournalError",
    "build_entry",
    "canonical_bytes",
    "compute_entry_hash",
    "format_ts",
    "schema_sql",
]
