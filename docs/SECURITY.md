# Jalonia - SECURITY

The threat model of Jalonia as a whole: assets, attackers, attack surfaces, the impact of each compromised brick and what stops it from spreading, the invariants, and what is out of scope. This is a principle document: it describes the long-term target. What each brick implements today, and the test that proves each claim, is in `docs/threat-model.md`, one section per brick (only tracechain V1 today).

**Sources.** `Dnn` and `Pnn` refer to `docs/technical-decisions.md`. "Vision §N" refers to the project vision document, kept outside the repository. Anything that no source settles is marked **TO VALIDATE**.

**Starting assumption.** Every brick may be compromised: no brick trusts another on its word. The goal is that a compromise stays visible and that its blast radius is as small as possible (vision §4).

**TO VALIDATE (P03).** The countermeasures that follow from this model (identity proven at the entry and checked by token-broker, human approval collected by token-broker, automatic reconciliation, hard limits in the tools, Docker hardening, mTLS in v2) are in the vision but were never validated one by one.

## Assets

| Asset | Why it matters | Held by |
| --- | --- | --- |
| The tracechain log | The proof of what happened; worthless if it can be changed unseen (D58) | tracechain, in PostgreSQL |
| The pseudonymizer token mappings (token to real value) | They turn masked text back into personal data | pseudonymizer, in memory only, about 30 minutes of inactivity (vision §5, §17) |
| Keys: token signing (token-broker), trace entry signing (one per brick), log anchoring (tracechain), identity issuer (homelab demo only) | A stolen key forges tokens, entries or anchors | Each brick its own key, never shared (vision §4, §5) |
| Policies | They decide what is allowed; a changed policy silently widens access | Versioned YAML file per organisation; the version is written in each entry (D32) |
| AI provider API keys | Direct access to the model, outside every control | egress-guard, never the agent (vision §18) |

**TO VALIDATE**: the task asked for "pseudonymizer UUID mappings". The vision describes tokens computed with HMAC-SHA256 and a random session key (for example `<PERSON_7F3A>`), not UUIDs (vision §17). This document follows the vision until Victor decides.

## Attackers

| Attacker | Most likely entry |
| --- | --- |
| Prompt injection, direct or indirect (a mail, a document, a tool result) | The agent, the most likely case (vision §4) |
| A compromised brick, or its key stolen | Any brick (starting assumption) |
| A compromised or malicious tool, or a tool server supplied by a vendor | Tool results, its own access to the business system (vision §4) |
| A database administrator or anyone who can act as a PostgreSQL superuser | The log (vision §4; D77 for V1) |
| An active network attacker | Traffic between bricks and to PostgreSQL (`docs/threat-model.md`, A3) |
| Root on the host machine | Everything running on it (vision §4) |

## Attack surface per brick

| Brick | Attack surface |
| --- | --- |
| Agent | Its input text, the tool results it reads, the requests it makes to egress-guard and tool-guard (vision §3, §20) |
| entry-kit | The user channel and its sign-in; the `trace_id` it creates (vision §3) |
| pseudonymizer | The text to mask, the restore requests, its memory (vision §17) |
| egress-guard | Every request to the model; the provider API keys it holds; its single exit to the Internet (vision §18) |
| tool-guard | Every tool call and every tool result; the policy file; the tool descriptions (vision §20) |
| token-broker | Token requests from tool-guard, the user identity token, the approval page, its signing key (vision §21) |
| tool-kit (a tool) | The tokens it receives, its own access to the business system, its configuration (vision §19, §21) |
| tracechain | Its write path (writer role), its read path (`verify`), the PostgreSQL catalogue and rows (contract V1; `docs/threat-model.md`) |

## Impact of a compromised brick and what limits the spread

This is the central concern: one compromised brick must not be enough.

| Compromised | What the attacker gains | Impact on the rest | Detection | What limits the spread |
| --- | --- | --- | --- | --- |
| Agent / AI (injection) | Can ask for any tool or any model call | None if the other bricks hold | Series of refusals in the log, `injection.suspected` | tool-guard, token-broker, egress-guard, tool limits; it never sees a real value |
| entry-kit | **TO VALIDATE**: not in the vision table. It could send unmasked text or a false `request.received` | **TO VALIDATE** | **TO VALIDATE** | token-broker checks the identity itself (vision §3); the agent only accepts what comes from pseudonymizer (network isolation, vision §3) |
| pseudonymizer | The real values of the active sessions; can stop masking | Real data would leave for the model | egress-guard blocks and logs | Nothing on disk: only the active sessions are exposed |
| egress-guard | Can let data through to the model | Only if pseudonymizer failed too | Missing or inconsistent entries | pseudonymizer as first line |
| tool-guard | Can allow forbidden calls | Cannot lie about the user nor skip the approval | Reconciliation of entries | token-broker checks identity and approval itself |
| token-broker (or its key) | Can forge valid tokens | Tools accept them... | ...but a tool requires a `tool.allowed` signed by tool-guard for every sensitive action | Synchronous check, hard limits, key rotation |
| A tool | Poisoned results, abuse of its own access to the business system | Indirect injection towards the agent | Result filtering by tool-guard | Service account with the strict minimum of rights |
| tracechain | Can stop recording | Sensitive actions stopped or held, depending on the policy | Gaps in `seq`, missing timestamps | Cannot invent an entry (signatures) nor rewrite the past (external timestamping) |
| PostgreSQL | Read and change the tables | Log altered | `verify` and timestamp receipts | No personal data in the database (D73) |
| Host machine (root) | Everything running on it | Everything running on it | Outside the software scope | Nothing persisted: only current activity is exposed; the past stays provable |

Source: vision §4, except the entry-kit row. Several defences in the last column rely on decisions deferred to V2: signatures (D63), external timestamping (D36), synchronous check and failure mode (D35). In tracechain V1, the tracechain and PostgreSQL rows hold only as far as `docs/threat-model.md` states: no signature, no anchoring, and the D77 limit.

Common hardening, without a new tool (vision §4): one brick per container, no root, read-only filesystem, no superfluous Linux capability, swap and crash dumps off for pseudonymizer; separate Docker networks, the agent only sees egress-guard and tool-guard, only egress-guard reaches the Internet; one key per use and per brick; minimal images pinned by digest; separate PostgreSQL roles per brick. **TO VALIDATE** (P03).

Accepted limits (vision §4):

- If tool-guard **and** token-broker are compromised together, only the tool limits and detection after the fact remain. The attack is made costly and visible, not impossible.
- In v1, authentication between bricks relies on network separation and signatures; mTLS comes in v2.
- Injection detection is never 100 % reliable.
- In Python, a value cannot be reliably erased from memory: the defence relies on short lifetimes and process isolation.

## Non-negotiable invariants

| Invariant | Source | State in tracechain V1 |
| --- | --- | --- |
| tracechain stores no prompt, no response and no personal value, not even as a hash | D04, D73 | Enforced by format 1 for appends through the library: closed lists, `attrs` allow-list, identifier-only text (contract V1, B1 to B4). A direct INSERT by the writer role is not checked by `verify` (`docs/threat-model.md`, A1; `docs/deferred.md`) |
| The log is tamper-evident: no change, deletion, reordering or insertion goes unseen | D58, D63, D36 | Partly: a changed, deleted, inserted or swapped row before the end is detected (TC-13 to TC-16, TC-24, TC-25). Deleting the last entries and rewriting the whole chain are not detected without signatures and anchoring (D77, TC-20) |
| Synchronous verification before every sensitive action: the tool checks with tracechain that tool-guard and token-broker allowed it | D35, vision §4 | Not in V1: D35 is deferred to V2 |
| A destructive action is first held, with a snapshot of the state, for a configurable delay; the approval request goes to the user when the user can handle it; without an answer in time, the action is cancelled, never executed | D34, D39 | Not in V1: belongs to tool-kit and token-broker |

**TO VALIDATE**: the task lists "synchronous verification" as non-negotiable, while D35 has the status "deferred to V2". The two hold together if the invariant applies to the target and to every sensitive action once tool-guard and token-broker exist. Victor to confirm.

## Time anchoring

- Target: RFC 3161 timestamps from third parties. Two free authorities, often (every 10 minutes in the vision), give an independent technical proof; one eIDAS qualified authority, rarely (once a day by default), gives the legal proof. Frequency and authorities are set in the configuration (D36, vision §16).
- With each timestamp, the authority certificate and its status (qualified or not) at that time are kept next to the receipt, because authorities change certificates and owners (D41).
- The window between two timestamps stays exposed; this is accepted and written here (vision §16).
- State: deferred to V2 (D36, D41). tracechain V1 has no anchoring; its only defence against a rewrite of the tail is the reference point that `verify` prints and that a user notes by hand (D77, contract V1 B9).

## Out of scope

- An attacker with root on the host: only current activity is exposed, the past stays provable (vision §4).
- The confidentiality and availability of the tracechain log in V1 (`docs/threat-model.md`).
- AI web applications used directly in a browser; intercepting employees' traffic (vision §3, P05).
- Research on the models themselves, and the projects the vision leaves out, such as grammar-constrained decoding or protecting the weights of an in-house model (vision §1, §25).
- Attacks against third-party services or any system other than Jalonia itself: the stress tests target Jalonia only, on fictional data (vision §24, D05).

## Key design

**TO VALIDATE (P01).** Victor has not validated the key design. What follows is the proposal of the vision (§5), recorded so that it can be discussed, not a decision. No brick may rely on it before P01 is settled.

- Principle: a stolen key exposes current activity only, never the history.
- Ephemeral keys: each pseudonymizer session draws its own random 32-byte key, derived from nothing, gone with the session. The token-to-value mapping stays in memory with an expiry; nothing on disk, no vault, no master key. A restart in the middle of a session prevents restoring the answer: the user gets a logged error and starts again.
- Durable keys: token signing (token-broker), trace entry signing (one per brick), log anchoring (tracechain anchoring process), identity issuer (homelab demo only, replaced by SSO in an organisation).
- Storage: files outside the repository, readable only by the container concerned, on an encrypted disk; one script generates and rotates every key.
- Rotation: every signature carries a `kid`; on rotation the new key signs, the old private key is destroyed, the old public key is kept with its validity period. Tokens last 5 minutes; trace entries and anchors must stay verifiable for years, so a public history of all public keys and their periods is kept. A stolen key is revoked from a date; what was timestamped outside before that date stays trusted.
