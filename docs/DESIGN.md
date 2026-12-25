# Jalonia - DESIGN

Architecture principles, build order, naming and language conventions, and what is deferred. This is a principle document: it describes the long-term target. The current phase is tracechain V1 only (D58); its contract (`docs/specs/tracechain/contract-v1.md`) prevails over this document for V1 (D61).

**Sources.** `Dnn` and `Pnn` refer to `docs/technical-decisions.md`. "Vision §N" refers to the project vision document, kept outside the repository. Anything that no source settles is marked **TO VALIDATE**.

## Architecture principles

### Independent bricks

- One repository; each brick is a package under `packages/<brick>/`, installable alone, in the `jalonia` namespace (`from jalonia import tracechain`) and published as `jalonia-<brick>` (D68, D90).
- Every brick works alone, in degraded mode if needed, so that each organisation can take the combination that matches its risk (D28). Only token-broker requires another brick: tool-guard (vision §6).
- No brick trusts another on its word: identity is checked by token-broker, human approval is collected by token-broker, authorisations are checked by the tool (vision §3).
- Deny by default: what is not explicitly allowed is refused (vision §3).
- Each brick signs its own trace entries; tracechain relays them and cannot invent one (D63, deferred to V2).

Dependencies between bricks (vision §6, D43):

| Brick | Cannot work without | Works without, in degraded mode | Fully independent of |
| --- | --- | --- | --- |
| tracechain | Nothing (PostgreSQL only) | - | All other bricks |
| pseudonymizer | Nothing | tracechain: no proof of masking, no refusal box | tool-guard, token-broker, egress-guard |
| egress-guard | Nothing (it shares the pseudonymizer detectors as a library, not the service) | tracechain: blocking without proof | pseudonymizer (service), tool-guard, token-broker |
| tool-guard | An identity source (SSO or local issuer) | tracechain: no synchronous check nor reconciliation; token-broker: tools with fixed access | pseudonymizer, egress-guard |
| token-broker | tool-guard, the identity source | tracechain: no synchronous check | pseudonymizer, egress-guard |
| tool-kit | Nothing | token-broker: no token check; tracechain: no synchronous check | - |
| entry-kit | An identity source | pseudonymizer: must not be used without it when there is personal data; tracechain: no `request.received` | - |

The two dependency chains: token-broker, then tool-guard, then the identity source; and a sensitive action needs tracechain, tool-guard and token-broker together, so that an attacker must compromise two independent bricks (vision §6).

### Path of a request

1. The user writes in a channel built with entry-kit, which proves the user's identity with a signed token. A `trace_id` is created.
2. pseudonymizer replaces personal data with tokens; the mapping stays in its memory, never on disk.
3. The agent works on the masked text.
4. Every model call goes through egress-guard, which blocks the call if it still detects personal data.
5. Every tool call goes through tool-guard: tool allowed for this role, valid parameters, session not tainted.
6. token-broker checks the identity itself, collects the human approval when the action requires it, then issues a 5-minute key for that single action.
7. The tool, built with tool-kit, checks the key, applies its hard limits and, for a sensitive action, checks with tracechain that tool-guard and token-broker allowed it.
8. The answer comes back through pseudonymizer, which restores the values and adds a box built from the log (not by the agent) that lists the refused actions and the trace reference.

Source: vision §3. Steps 6 to 8 depend on decisions deferred to V2 (D35, D63).

### Policy configurable by file

- The policy of an organisation is one versioned YAML file; the policy version applied is written in each trace entry (D32).
- What the policy sets: the three action categories and their rules (D29), the session taint mode `block` or `warn` (D30), the delay of a deferred destructive action and who is asked to approve it (D34, D39), the timestamping authorities and their frequency (D36).
- The YAML policy itself is built with tool-guard (D72: item 0.8 deferred to tool-guard). tracechain V1 has no policy file and no `policy_version` field (contract V1, excluded scope).

### As few tools as possible to install and maintain

- PostgreSQL is the only mandatory third-party service; Jaeger and Caddy are optional; Ollama is used for the stress tests only (D23, D62).
- As few dependencies as possible, no GPL or AGPL dependency (D64); LGPL is accepted for a library used without modification (D86); allowed licences are listed in D93.
- Stable tools only, no preview or experimental feature (D91).

### Standards rather than home-made formats

- **Presidio** detects and replaces personal data in pseudonymizer, used locally as a library (D11).
- **OpenTelemetry** structures the traces (D12). D12 stays active, but OpenTelemetry is not in the tracechain V1 contract; format 1 only keeps `trace_id` and `span_id` in the W3C Trace Context format, compatible with OpenTelemetry for later (contract V1, B1).
- RFC 8785 canonical JSON and SHA-256 for the hash chain (contract V1, B2); RFC 3161 for timestamping (D36, V2).

**TO VALIDATE**: the vision also lists MCP for tools, JWT for keys and Pydantic, FastAPI, PyJWT, cryptography, Faker as libraries (vision §7). None of these has a decision yet; each one will need Victor's approval as a dependency (CLAUDE.md).

## Build order

tracechain, pseudonymizer, egress-guard (it reuses the pseudonymizer detectors), MCP and tool-kit, tool-guard, token-broker (D31). tracechain comes first because it depends on nothing and observes all the rest; token-broker only makes sense with tool-guard.

tracechain V1 (D58) is the current phase. The place of each V2 in the roadmap is decided when Jalonia resumes (D70).

## Naming and language conventions

- Brick names are in English everywhere, French documentation included: tracechain, pseudonymizer, egress-guard, tool-guard, token-broker, tool-kit, entry-kit (D25, D27, D42, D47).
- Project name Jalonia (D52); packages published as `jalonia-<brick>` (D68).
- Language: Python (D15).
- Code, identifiers, comments, README, specs and `docs/`: English. French translation in `docs/fr/`, same file name (D16, CLAUDE.md). Exception: `docs/technical-decisions.md` stays in French (D99).
- Commit messages in English, Conventional Commits, one line (D83).
- No em dash character anywhere (D44).

## Deferred to V2

"V2" means after tracechain V1 (D70).

| Deferred | Decision |
| --- | --- |
| Double validation ("four eyes"): the field is in the configuration, not implemented in v1; one person approves | D40 |
| Per-brick signatures of trace entries | D63 |
| RFC 3161 timestamping, authority certificate and status kept with each receipt | D36, D41 |
| Synchronous verification by tracechain before sensitive actions, failure mode per category | D35 |
| Replication to write-only storage off the machine | D50 |
| Retention by sealed `seq` ranges | D89 |
| Mutual TLS between bricks | Vision §4 (no decision: **TO VALIDATE**) |

Other deferred ideas are listed in `docs/deferred.md`.
