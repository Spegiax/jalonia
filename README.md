# Jalonia

**tracechain V1** is a Python library that records the actions of an AI agent in an append-only, hash-chained PostgreSQL log, and a command, `tracechain verify`, that checks the integrity of that log. Each entry records an action (which step, which tool, which status), never a prompt, a response or a personal value.

**What V1 proves.** A row altered in the database is detected by `tracechain verify`: a changed field, a deleted or inserted entry in the middle, or two entries swapped make it exit 1 and name the entry (see the [threat model](docs/threat-model.md) for the tests that prove each case).

**What V1 does not detect.** Without signatures or external anchoring, V1 does not detect:

- the deletion of the last entries;
- a rewrite of every entry from a given `seq` to the end with every hash recomputed, such as a complete rewrite of the chain by a database administrator, or a change of the last entry alone with its hash recomputed;
- a table dropped and created again by the schema script, which gives an empty log, valid.

**Your reference point.** When the log is valid, `verify` prints the `seq` and the `entry_hash` of the last entry. Note them by hand, outside the database: later, the entry at that `seq` must still have that hash. This is the only defence V1 offers against the cases above, for the entries up to the noted `seq` only.

Personal project. All rights reserved. Work in progress, not production-ready.

## The repository

Jalonia is a personal security project for AI deployment: five independent bricks (tracechain, pseudonymizer, egress-guard, tool-guard, token-broker) and two libraries (tool-kit, entry-kit), published under the `jalonia-` prefix. Each brick is a package under `packages/<brick>/`, installable alone, in the `jalonia` namespace (`from jalonia import tracechain`). Only tracechain V1 exists today, in `packages/tracechain/`.

Installed alone (`pip install jalonia-tracechain`), tracechain depends on `psycopg` without an implementation extra, as psycopg recommends for a library: the import then needs the libpq client library of the system (for example `libpq5` on Debian), or install `psycopg[binary]` next to it. The repository does not need this: `uv sync` installs `psycopg[binary]` with the development tools.

## Quick start: the fake agent example

Needs Docker, [uv](https://docs.astral.sh/uv/) and a shell, from the repository root.

1. Start a throwaway PostgreSQL. Copy `deploy/.env.example` to `deploy/.env` and set your own `POSTGRES_PASSWORD` in it (never commit `deploy/.env`), then:

   ```sh
   docker compose -f deploy/docker-compose.yml up -d postgres
   uv sync
   ```

2. Give the example the connection string of the superuser of that throwaway cluster, in `TRACECHAIN_EXAMPLE_DSN`. Roles are cluster-wide: the example creates and changes roles in the whole PostgreSQL cluster, not only in the database, so never point it at a cluster that matters. Keep the password out of the string and out of your shell history: put it in `~/.pgpass` (mode `0600`), as one line `127.0.0.1:5432:tracechain_test:postgres:<password>`, then:

   ```sh
   export TRACECHAIN_EXAMPLE_DSN="host=127.0.0.1 port=5432 dbname=tracechain_test user=postgres"
   ```

   The scripts refuse to run (exit 2, nothing changed) when the variable is missing or empty, when the connection fails, when the session is not a superuser, or when the database is not named `tracechain_test`. `tamper.py` forges a row: never point it at a database that matters. The scripts pass the TLS settings of the superuser connection (`sslmode`, `channel_binding`, whether they come from the string, the `PG*` variables or a service) to the `verify` run.

3. Run the fake agent. It applies the schema script, creates two demo login roles with random passwords kept in memory only and valid for one hour (`VALID UNTIL`), writes one trace of 5 steps (step 4, `tool.executed`, fails with an `error_code`), then runs `tracechain verify`:

   ```sh
   uv run python examples/fake_agent.py
   ```

   Expected output (the hash differs on every run). The `seq=` lines are printed by the script; the last line is the output of `tracechain verify`, passed through unchanged (one JSON object, see [`tracechain verify`](#tracechain-verify)):

   ```text
   seq=1 action=request.received status=ok
   seq=2 action=tool.requested status=ok
   seq=3 action=tool.allowed status=ok
   seq=4 action=tool.executed status=error
   seq=5 action=response.sent status=ok
   {"result":"ok","entries":5,"last_seq":5,"last_entry_hash":"sha256:<64 hexadecimal digits>"}
   ```

   Run again, it appends a second trace (`seq` 6 to 10): the log is append-only, nothing is reset.

4. Tamper with the log. As superuser, `tamper.py` disables the protection triggers, changes the last failed `tool.executed` entry to `status = 'ok'` with no `error_code` (hiding the failure, the row still valid against the field rules), enables the triggers again, then runs `verify`:

   ```sh
   uv run python examples/tamper.py
   ```

   Expected output, after one run of `fake_agent.py`:

   ```text
   tampered seq=4: status error -> ok
   {"result":"anomaly","type":"HASH_MISMATCH","seq":4,"expected":"sha256:<recomputed hash>","found":"sha256:<stored hash>"}
   ```

Exit codes of both scripts: the exit code of `tracechain verify` (0 valid, 1 anomaly), or 2 for an error of the script or of `verify`. An error of the script itself is one line on stderr, `ERROR <step>: <reason>`; an error of `verify` is its JSON error object, passed through unchanged. To start again from an empty database: `docker compose -f deploy/docker-compose.yml down`, then `up -d postgres` (no named volume, see `deploy/docker-compose.yml`).

## Use tracechain in a project

### 1. Create the storage

Run the schema script once per database, as a superuser, stopping on the first error:

```sh
psql "service=<your service>" -v ON_ERROR_STOP=1 -f packages/tracechain/src/jalonia/tracechain/sql/schema_v1.sql
```

Without `-v ON_ERROR_STOP=1`, psql goes on after an error and still exits 0: a failure reported as success. The same text is returned by `tracechain.schema_sql()`. The script runs in one transaction and can be replayed (a replay restores the triggers and the privileges). It creates the table `tracechain.tracechain_entries` and three roles without login and without password: `tracechain_owner` (owns the objects), `tracechain_writer` (INSERT and SELECT), `tracechain_reader` (SELECT). Triggers refuse UPDATE, DELETE and TRUNCATE for every role, superuser included. It refuses to run (SQLSTATE `TC002`, nothing changed) when it is not run by a superuser or when the existing state is not the expected one.

### 2. Create the login roles, apart

The script holds no password. Create one login for the application that writes and one for `verify`, each a member of one role only, for example in psql:

```sql
CREATE ROLE app_writer LOGIN;
GRANT tracechain_writer TO app_writer;
CREATE ROLE app_verifier LOGIN;
GRANT tracechain_reader TO app_verifier;
\password app_writer
\password app_verifier
```

`\password` sends only an encrypted verifier, so the password never appears in a statement or the server log. Never grant `tracechain_owner` to a login, never make the verifier login a member of `tracechain_writer` or of any role with more than SELECT on the table: `verify` reports or refuses it.

### 3. Append entries

```python
import os
import secrets

from jalonia import tracechain

journal = tracechain.Journal(os.environ["APP_TRACECHAIN_DSN"])  # the writer login
entry = journal.append(
    trace_id=secrets.token_hex(16),
    span_id=secrets.token_hex(8),
    parent_span_id=None,
    actor="agent:support",
    action="tool.executed",
    status="error",
    error_code="TOOL_TIMEOUT",
    duration_ms=1200,
    attrs={"tool": "crm.lookup", "step": 4},
)
print(entry.seq, entry.entry_hash)
```

`Journal(conninfo, *, connect_timeout_s=10, lock_timeout_ms=10_000)` takes a libpq connection string or URI. Each `append` opens a new connection, takes an exclusive advisory lock, reads the last entry, inserts the new one and commits, in one transaction, so several processes can write at the same time without a gap or a fork. One journal per database (fixed lock key). The library computes `format_version`, `seq`, `ts`, `prev_hash` and `entry_hash`, and returns the `Entry` as written.

Field rules (format 1). Types are exact: `True` is refused where an integer is expected, and the reverse.

| Field | Rule |
| --- | --- |
| `trace_id` | 32 lowercase hexadecimal characters, not all zeros |
| `span_id` | 16 lowercase hexadecimal characters, not all zeros |
| `parent_span_id` | Same as `span_id`, or `None` for the first step of a trace |
| `actor` | `type:identifier`, for example `agent:support` or `user:U-0042`: type `[a-z][a-z0-9_-]{0,31}`, identifier `[A-Za-z0-9._-]{1,64}`. A pseudonym, never a name |
| `action` | One of the 21 actions of `tracechain.ACTIONS` (for example `request.received`, `tool.requested`, `tool.allowed`, `tool.executed`, `response.sent`) |
| `status` | `ok`, `error` or `denied` |
| `error_code` | `[A-Z0-9_]{1,64}`; required when `status` is `error` or `denied`, refused when it is `ok` |
| `duration_ms` | Integer from 0 to 2^53 - 1, or `None` |
| `attrs` | Keys `tool`, `step`, `count`, `reason_code` only; values an integer within +-(2^53 - 1), a boolean, or a text `[a-z0-9._-]{1,64}`. `None` means no attributes |

Errors. Nothing is filtered or fixed silently.

| Exception | When | Written |
| --- | --- | --- |
| `EntryValidationError` (a `ValueError`), attributes `field` and `rule` | A field breaks a rule; raised before any connection is opened | Nothing |
| `JournalError`, attributes `step` (`connect`, `configure`, `lock`, `read_last`, `build`, `insert`, `commit`) and `detail` | The database is unavailable, the lock wait exceeds `lock_timeout_ms`, the last row is malformed, the row is not written | Nothing |
| `AppendOutcomeUnknownError` (a `JournalError`, step `commit`) | The `COMMIT` failed | Unknown: the entry may or may not be written. There is no automatic retry; a retry may record the action twice (the chain stays valid) |
| `TypeError`, `ValueError` | `Journal` built with a conninfo that is not a `str`, or a timeout that is not an `int` from 1 to 2,147,483,647 | Nothing |

No exception message ever holds the connection string, the driver text or a field value. The traceback frames still hold the field value: a refused value stays in the local variables of the frames (the caller's frame already holds it). A tool that captures local variables copies it into its report: an error-tracking SDK with local-variable capture on, `capture_locals=True` of the `traceback` module, `pytest -l`. Turn that capture off around `append`.

## `tracechain verify`

```sh
export TRACECHAIN_DSN="service=<your verifier service>"
uv run tracechain verify
```

- The connection string is read from the environment variable `TRACECHAIN_DSN` only; there is no `--dsn` option, because a command-line argument is visible to every user of the machine. Put the password in `~/.pgpass` or use `service=` (`pg_service.conf`), never in the string itself.
- Use the verifier login, member of `tracechain_reader` only. A superuser session, or a login that holds or can reach any privilege other than SELECT on the table, is refused (exit 2).
- Against an active network attacker, `verify` is only as good as the connection: use `sslmode=verify-full` and `channel_binding=require` (in the service or the string).
- `verify` first checks the protections in the PostgreSQL catalogue (triggers present with their exact definition and enabled always, privileges of the writer and reader roles, trigger function, owners, row level security, rules, other triggers, memberships), then reads every entry in `seq` order and checks, for each one: known `format_version`, `seq` = previous + 1, `prev_hash` = previous `entry_hash`, recomputed `entry_hash` = stored one. It stops at the first anomaly.

Output (D109): one line, one JSON object, then the exit code. Results `ok` and `anomaly` go to stdout, `error` to stderr; the exit codes are 0, 1 and 2 as below. The keys always come in the order shown; integers are JSON numbers, an absent value is `null`, everything else is text. The line is written by `json.dumps` with `ensure_ascii=True`: every character outside printable ASCII (control characters, non-ASCII) is written as an escape such as `\u001b`, and `"` and `\` are escaped, so the line is printable ASCII and a value can never be read as another key.

| Result | Stream | Line | Exit code |
| --- | --- | --- | --- |
| Valid log | stdout | `{"result":"ok","entries":<n>,"last_seq":<seq>,"last_entry_hash":"<hash>"}` | 0 |
| Empty log | stdout | `{"result":"ok","entries":0,"last_seq":null,"last_entry_hash":null}` | 0 |
| Anomaly | stdout | `{"result":"anomaly","type":"<type>","seq":<seq or null>,"expected":"<e>","found":"<f>"}` | 1 |
| Execution error | stderr | `{"result":"error","step":"<step>","reason":"<reason>"}` | 2 |

Anomaly types: `PROTECTION_MISSING`, `UNKNOWN_FORMAT`, `SEQ_GAP`, `BROKEN_LINK`, `HASH_MISMATCH`. Only integers, hashes and fixed descriptions are printed, never a field value. A `PROTECTION_MISSING` anomaly has `seq` `null`; its `expected` and `found` are text in JSON, a description of the protection that may hold spaces and commas, for example with the update trigger disabled (one line):

```text
{"result":"anomaly","type":"PROTECTION_MISSING","seq":null,"expected":"trigger tracechain_entries_no_update: tgtype 18, columns 0, WHEN no, internal no, arguments 0, function tracechain.tracechain_refuse_change(), mode A","found":"tgtype 18, columns 0, WHEN no, internal no, arguments 0, function tracechain.tracechain_refuse_change(), mode D"}
```

Read it with any JSON parser (in Python, `json.loads`). Error steps: `arguments`, `environment`, `connect`, `configure`, `protections`, `role_check`, `read_chain`, `result`, `unexpected`. Exit code 0 means a valid log and nothing else: a usage error, a missing variable, an output that cannot be written or any unforeseen error exits 2. There is no `--help`.

The protection check holds at the time `verify` runs: a protection disabled then restored in between leaves no trace (altered values still break the chain). Run `verify` regularly and keep its output. See the [threat model](docs/threat-model.md) for everything V1 does and does not detect.

## Versions tested

Python 3.14 and PostgreSQL 18 (`postgres:18.7-trixie`), in CI on Linux; the tests that need a database run on Linux only, the others on Linux and macOS. The decisions allow Python 3.12 and PostgreSQL 16 or later, but CI runs neither, and the packages currently require Python 3.14.

## Development

| Purpose | Command |
| --- | --- |
| Lint | `uv run ruff check .` |
| Format check | `uv run ruff format --check .` |
| Type check | `uv run mypy --strict -p jalonia.tracechain` (CI also runs `uv run mypy --strict scripts` and `uv run mypy --strict examples`) |
| Tests (fast) | `uv run pytest -m "not slow"` |
| Tests (slow: concurrency, kills, restarts, 100,000 entries) | `uv run pytest -m slow` |
| Dependency audit | pip-audit installed with `--require-hashes` from `.github/requirements/pip-audit.txt`, run over the requirements exported from `uv.lock` (see the `audit` job of `.github/workflows/ci.yml`) |
| Licence check | `uv run python scripts/check_licences.py` |
| Test database | `docker compose -f deploy/docker-compose.yml up -d postgres`; tests read `TRACECHAIN_TEST_DSN` (see `deploy/.env.example`) |

The database tests drop the schema `tracechain` and every `tracechain_*` role of the cluster: `TRACECHAIN_TEST_DSN` must name a throwaway database named `tracechain_test`.

## Documents

- [Threat model](docs/threat-model.md): what each attacker can do, what `verify` detects and what it does not.
- [Compliance](docs/compliance.md): what tracechain V1 brings for the EU AI Act and the GDPR, and what stays with the organisation.
- [French documentation](docs/fr/).
- [Contract of tracechain V1](docs/specs/tracechain/contract-v1.md), [technical decisions](docs/technical-decisions.md) (in French), [deferred ideas](docs/deferred.md).
