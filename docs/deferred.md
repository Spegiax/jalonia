# Deferred ideas (V2 list)

Ideas kept out of the current version. No design work on them before the current version is released. One line per idea, with its source.

| Idea | Source | Added |
| --- | --- | --- |
| Retention: segments defined by an explicit `seq` range (first and last), sealed by a closing entry, purged by whole ranges. The V2 spec will set the bounds, the sealing and verification after a purge | D89 | 2026-12-22 |
| Reuse tracechain in another personal project, to check its usefulness and that it installs alone | P11 | 2026-12-22 |
| Refuse a `parent_span_id` equal to its own `span_id` (trace structure check, not in format 1) | s02 plan V-3, D98 | 2026-12-24 |
| If required status checks are added on `develop`, replace `paths-ignore` with a filter job (otherwise a documentation-only PR stays pending) | D100 | 2026-12-24 |
| After an `AppendOutcomeUnknownError`, look up the built `entry_hash` to tell whether the entry was written | s03 plan Q-4, D104 | 2026-12-24 |
| Configurable advisory lock key, several journals per database | s03 plan Q-5, D105 | 2026-12-24 |
| `verify` protection check, rest of the s03 list: structure of the table (columns, types, keys), privileges of roles other than the three, ownership of the schema and the table, event triggers, memberships of the login accounts other than the session of `verify` | s04 plan Q-3, D108 | 2026-12-24 |
| `verify` checks the B1, B3 and B4 rules of format 1 on each row (new anomaly type, contract change) | s04 security review, review.md V6 | 2026-12-24 |
