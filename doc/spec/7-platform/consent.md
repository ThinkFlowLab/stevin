---
title: "Consent: what may leave the mathematician's machines"
order: 20
---
# Consent: what may leave the mathematician's machines

A page of mathematics in progress is among the most private things a mathematician has: unpublished ideas, in their own hand. Stevin therefore sends nothing to a machine the mathematician does not control unless the mathematician has said so, component by component, and can take it back at any moment (`8-invariants/invariant-6.md`). "The mathematician" is the person who works on the page and whose installation it is; in a hosted installation each person is the mathematician of their own, on the operator's machines (R-117 in `7-platform/hosted-and-operations.md`).

## Design

The gear's panel (`2-page/toolbar-strip-and-gear.md`) and `./stevinctl consent` show ten components, one check-mark each for the whole installation (R-107):

| Component | What leaves when it is on | Without consent |
|---|---|---|
| Models | The page's text and the images of what is lassoed, to the agents' models | A model on a machine the mathematician controls, or the agents are off |
| Speech | Recordings, to be written out | Speech to text on a machine the mathematician controls, or voice is off |
| Mathlib search | The agents' search words, to the public LeanSearch through the egress gateway; no Loogle pattern leaves | The mathematician's own Loogle and LeanSearch, and the index of Mathlib on the workspace's machine |
| Literature search | Keywords and identifiers, to arXiv, zbMATH Open and Crossref; papers are fetched | The zbMATH mirror, the index of named theorems, the papers already held |
| Web search and downloads | Search words built by code from a remembered reference, to a web search; requests for works out of copyright, to the Internet Archive and the sites the search finds. Never the page. | Off |
| Experiments | The agents' programs and their inputs, to be run | The sandbox on the workspace's machine |
| Kernel checks | Signed statements and proofs, to be checked by Lean | The kernel on a machine the mathematician controls |
| Check for updates | A request for the list of Stevin's releases, to GitHub, once a day; nothing of the mathematician's (R-268 in `7-platform/tiers-and-install.md`) | Off: no notice of a new release |
| Telemetry | Numbers from the ledger only (R-97 in `7-platform/tiers-and-install.md`) | Off |
| MCP | The rows and records of the boards the mathematician opens to programs, to a program on this computer that holds the token (an MCP client, another system's agent), which may pass them on to a model service of its own (R-264) | Off: every route of a program refuses |

A tier is a set of defaults for these check-marks (`7-platform/tiers-and-install.md`), MCP excepted: no tier names it, and starting `stevin-mcp` turns it on, with "All boards" and "New boards" where nothing is opened yet. Below the check-marks, the MCP section chooses the boards a program may reach: one check-box per board there is now, "All boards" and "New boards" (R-264). On top of the consent to literature search, a paper is fetched by its URL only from a host the mathematician allowed by name, asked once and kept in a list the gear edits (R-123 in `5-agents/papers.md`). Money and time are not part of consent: the daily limit and the hold are money and storage (`6-runtime/money-and-storage.md`).

**What holds whatever is consented:**

- the tablet talks only to the workspace's machine (R-18);
- the page's records stay where the workspace runs;
- programs a model wrote have no network wherever they run, Lean included, and the Chair's Python over the page's records runs only in a sandbox on a machine the mathematician controls (R-63 in `7-platform/confinement.md`);
- the Librarian asks outside only inside a job the mathematician started, by a tap or by a message to the Chair (R-65 in `5-agents/librarian.md`);
- no consent changes how a mark is computed.

## How it works

One rule decides where a call goes (`server/consent.py`, R-107), and it is enforced where the traffic leaves, not where it is asked for:

| Where | What it refuses without consent |
|---|---|
| The metering proxy | A model call, a transcription, a call asking the model service for its web search |
| The egress gateway | A request to any outside service of a component: literature services, public Mathlib search, the web and archive services, the check for updates, telemetry |
| The choice of kernel and sandbox | A kernel or sandbox on a machine the mathematician does not control |
| The workspace server's routes of a program | Every route without consent to MCP; a board not opened to programs, answered as one that is not there (R-264) |

The consent in force is the file `config/consent.toml` (written by the setup, the gear's panel and `./stevinctl consent`; not under version control; its `[mcp]` table holds the boards opened to programs), read at every request; every change is appended to `logs/consent.jsonl`. A restricted network zone puts a lock above it (R-223); what the page does when a zone's only model reads text and no images is R-222 in `6-runtime/models.md`.

## Requirements

### R-18 · The client connects only to the workspace's machine; nothing goes outside without consent

The client MUST connect only to the workspace's machine. The workspace MUST NOT make an outbound connection to a machine the mathematician does not control except for a component the mathematician has consented to (R-107), or for a refresh of an index run by hand (the index of named theorems, the zbMATH dump and the published descriptions of R-71 are such refreshes). Every such destination MUST be named in the status strip and its calls counted there. The kernel, the certificate check and the sandbox go outside only with consent to kernel checks or experiments.

### R-226 · The workspace server answers only its own page and its own drivers

The workspace server MUST refuse, in every configuration and before anything else is done, a request whose `Host` does not name it, and a request whose `Origin` is not the origin of its `Host`. The names it answers to are IP addresses, `localhost`, the hosted front's name and the names the mathematician lists in `[server] names`. So a website open in the mathematician's browser, or one whose name is made to resolve to the mathematician's computer, can neither open a page's socket nor change anything, and the same holds for any device on the network. A request without `Origin` is not a foreign page's, since a browser sends one with every socket and every cross-origin request that changes anything. The page drivers MUST be told apart by a secret the server writes into a file only the account reads (`.run/agents.token`), never by the peer's address, since the mathematician's browser on the same computer is a peer on the loopback too. Every refusal is a test.

### R-19 · Cloud escalation with consent per session (withdrawn)

Required that an escalation to a cloud model have a consent per session and a spend ceiling, and that the status strip show the count of cloud calls. Replaced by consent per component (R-107) and by the daily limit and the hold (R-50, R-108).

### R-107 · Consent per component for the whole installation, enforced where traffic leaves

Consent to leave the mathematician's machines MUST be one setting per component for the whole installation, not per page, session or job: the agents' models, speech, Mathlib search, literature search, web search and downloads (R-166), experiments, kernel checks, the check for updates (R-268), telemetry and MCP (R-264). The settings MUST show, for each, what it sends, where it would go and where it runs without consent. A change MUST take effect from the next request of every process without a restart; a request already sent is not recalled.

Every configured endpoint MUST state whether it is on a machine the mathematician controls (`controlled = true|false` in `config/endpoints.toml`); it is never inferred, and a process MUST refuse to start while one does not state it. A call of a component MUST go to the first of its endpoints, in the mathematician's order, that is up and is either on a machine the mathematician controls or outside with consent in force. For example
(illustrative), speech configured as `[speech]`, a transcription model reached through the metering proxy
(`controlled = false`), then `[speech.local]`, Whisper on a server of the mathematician's (`controlled = true`): with
the speech consent a recording goes to `[speech]`; without it, to `[speech.local]`, or, when that is down, nowhere.
Consent permits and does not require: the mathematician may order an endpoint of their own first, for quality, speed or cost. With no such endpoint the component is off, and every button and every refusal that would use it MUST say so, why, and where it is allowed: Settings (the gear) → Services → Outside this computer → the component's check-mark (the talk button without the speech consent and without a speech service of the mathematician's says that no speech recognition runs locally, that none outside is allowed, and that check-mark).

Consent MUST be enforced where the traffic leaves: by the metering proxy for the models and speech, per model service, a call routed to a model service with `controlled = true` asking none (R-228), by the egress gateway for every outside service, by the choice of kernel and sandbox, and for MCP by the workspace server's routes of a program (R-264). Every change MUST be logged with its time, and every `told` record MUST name where each of the job's calls went, whether the mathematician controls that machine, and the consent in force. A consent file that is missing or unreadable consents to nothing; a file that does not name web search and downloads leaves that one component on (R-166). The Librarian asks outside only with consent to literature search, and only inside a job started by a tap. A component a zone has locked (R-223) reads as off.

### R-166 · Web search and downloads as a component of their own

Web search and downloads MUST be a component of their own in the consent (R-107): what it sends is the search words, to a web search reached through the metering proxy, and the requests for works out of copyright, to the Internet Archive and to the sites the search finds. Until the maintainers decide otherwise it MUST be on where the consent file does not name it, and off where the file says so, an opt-out; the panel and `./stevinctl consent` show it on like any other component, and the mathematician turns it off there. Tier 3 turns it off. The metering proxy MUST refuse a call carrying a web-search plugin, and the egress gateway its archive and web services, without it.

### R-223 · A restricted zone's lock on consent components

An installation in a network zone that nothing may leave MUST be able to lock consent components off in a file its accounts cannot write, `/etc/stevin-zone.toml`: the file belongs to the machine's administrator and is readable by every account. A locked component MUST read as off (on the machines the mathematician controls, or not at all) whatever the consent file, the gear or `./stevinctl consent` say, and the gear MUST show it locked with the zone's name; no check-mark lifts it. The environment variable `STEVIN_ZONE` MAY name a further lock file, whose locks are added to the machine's and never lift one of them. A lock file that cannot be read, or whose existence cannot be told, MUST lock every component. The model endpoint the metering proxy forwards to MUST be read from the configuration, never built in, and no process but the egress gateway MAY be started with a web proxy in its environment, so that the gateway stays the only process that can reach beyond the zone. No mark depends on the lock.

## Not built

- **A telemetry collector.** Telemetry has a check-mark and nothing to send to (R-97).
- **Review of the opt-out.** Web search and downloads being on by default is the maintainers' decision "for now"; no date is set for reviewing it.
