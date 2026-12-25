# Jalonia - PRODUCT

What Jalonia is for, for whom, and what it does not do. This is a principle document: it describes the long-term target. What is built now is set by the current phase (tracechain V1 only, D58) and by the specs in `docs/specs/`.

**Sources.** `Dnn` and `Pnn` refer to `docs/technical-decisions.md`. "Vision" refers to the project vision document, which is kept outside the repository; its sections are cited as "vision §N". Anything that no source settles is marked **TO VALIDATE**.

## The problem

An organisation that deploys an AI agent faces four threats (vision §6):

| Threat | Brick that answers it |
| --- | --- |
| Personal data sent to the AI provider | pseudonymizer, then egress-guard |
| A manipulated AI that acts on systems | tool-guard (with tool-kit for hard limits) |
| Permanent access stolen | token-broker |
| No way to prove what happened | tracechain |

The agent itself is treated as untrusted: it never sees a real personal value, and its only two network exits, to the model and to the tools, each go through a control brick (vision §3).

## For whom

Organisations that use an AI system in their own activity, which the AI Act calls "deployers" (vision §9). Jalonia is generic: it is not built for a given organisation and runs on fictional data only (D74, vision §1).

## What Jalonia does

Jalonia is one coherent system made of bricks that fit together, not a collection of demos (D02). Five independent defensive bricks and two shared libraries (vision §1, D25, D27, D42, D47):

| Name | Kind | Role |
| --- | --- | --- |
| tracechain | brick | Verifiable trace log: records what the agent does, step by step, never the content (D04) |
| pseudonymizer | brick | Replaces personal data with tokens before the agent sees the text, and restores them on the way back (D11) |
| egress-guard | brick | Controls everything that leaves for the AI model; second line behind pseudonymizer (D27) |
| tool-guard | brick | Controls every tool call: allowed for this role, valid parameters, session not tainted (D29, D30) |
| token-broker | brick | Issues short-lived, single-use keys, one per action, after its own identity check and, for a sensitive action, a human approval (D39) |
| tool-kit | library | Builds protected tools: the protective core, generic adapters and one configuration file per system (D42) |
| entry-kit | library | Builds the user entry points (a web page in v1, a bot later): authenticates the user, opens the trace (D47) |

## Combining the bricks by risk level

Each organisation takes the combination that matches its risk (D28). A brick that answers a threat the organisation does not have is not needed. Only one brick truly requires another: token-broker has no meaning without tool-guard (vision §6).

The rule for tool-guard: no action on a system, no tool-guard; a single action (send a mail, drop a file), and it is needed (vision §6).

Fictional examples (vision §6):

| Organisation (fictional) | Use of AI | tracechain | pseudonymizer | egress-guard | tool-guard | token-broker |
| --- | --- | --- | --- | --- | --- | --- |
| Accounting firm, 12 people | Drafting only, no action on systems | Yes | Yes | Yes | - | - |
| B2B distributor, 90 people | Agent on the ERP and the mailbox | Yes | Yes | Yes | Yes | Yes |
| Regional bank | Back office, files, transfers | Yes, high availability | Yes | Yes | Yes | Yes, with mTLS |
| Clinic | Medical secretariat, planning | Yes, degraded mode for urgent cases | Yes | Yes | Yes | Yes |
| High-volume e-commerce | Customer service, refunds | Yes, several chains | Yes | Yes | Yes | Yes |
| Software publisher | Agents that write and deploy code | Yes | - | Optional | Yes | Yes |

High availability, several chains and mTLS are outside tracechain V1 (vision §4, §16).

## A system without an API stays read-only or is left out

Jalonia acts on a business system only through an API. A system without an API is either connected read-only or left out: no fragile screen automation (D33). As soon as the AI writes or deletes, the tool must be built with tool-kit; a tool server supplied by the software vendor is acceptable read-only, behind tool-guard (D38).

## Independent of the AI provider

No brick depends on a specific AI provider (D26). Claude, OpenAI or a local model must be able to plug in (vision §1). egress-guard speaks the Anthropic API and OpenAI-compatible APIs; tools go through MCP (vision §3).

## AI Act compliance by design

Jalonia is built to the level of Article 12 of the AI Act (record-keeping) from the start: an obligation for high-risk uses, good practice for the others (D37). It also follows GDPR data protection by design: no personal data in the trace log, not even as a hash (D73).

Jalonia does not make an organisation compliant on its own: it covers the technical part of its obligations and makes it provable. Governance, contracts, training and impact assessments stay with the organisation (vision §9). The tracechain part is detailed in `docs/compliance.md`.

**TO VALIDATE**: the application dates of the AI Act and the exact obligations per article are in the vision (§9) but must be checked against the current law before they are written in the repository. They are left out of this document on purpose.

## What Jalonia does not do

- It is not tied to an AI provider (D26).
- It is not research on the models themselves (vision §1).
- It does not cover AI web applications used directly in a browser (chatgpt.com, claude.ai): their traffic is not a public API. A governance guide is an option after v1.0 (vision §3, P05).
- It does not intercept employees' traffic (P05, vision §23).
- It does not make an organisation compliant by itself (vision §9).
- It does not promise that a prompt injection is always detected: the defence relies on what the agent is allowed to do, not on detection (vision §4).
- It does not use real data, at any stage (D74).

**TO VALIDATE**: P05 (v1 channel and scope of uses) is still open; the two lines above that cite it come from the vision, not from a decision.

## Status

Only tracechain V1 is being built (D58). The other bricks have neither a spec nor code. Ideas outside the current phase go to `docs/deferred.md`.
