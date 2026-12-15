---
title: The egress gateway and the search services
order: 30
---
# The egress gateway and the search services

Looking something up in the literature or in Mathlib means asking a service, and a service that is not on the mathematician's machines learns what was asked. What can be hosted on a machine the mathematician controls is therefore hosted there, so that most searches never leave (R-71). What must go outside passes one narrow door, the egress gateway, which builds every request itself (R-64), controls its traffic so that the workspace is a well-behaved client (R-72), and enforces consent (`7-platform/consent.md`).

## Design

Three search services do not fit a laptop and run on a machine the mathematician controls whenever one is available:

| Service | What it answers | Over what |
|---|---|---|
| Loogle | An exact match of a type or a name pattern | The pinned Mathlib |
| LeanSearch | An approximate match of an English sentence | The pinned Mathlib, with a description per declaration |
| The zbMATH mirror | Publications and the text of their reviews | zbMATH Open's published dump |

The mathematician sees every lookup on the page with what it returned, and what the gateway did not send and why; the status strip counts them (`5-agents/librarian.md`, `5-agents/lemma-retriever-and-lean-tools.md`). A service that was worked around is no failure and shows no warning sign (`6-runtime/jobs-waits-and-failures.md`).

## How it works

**The gateway** is a process on the workspace's machine, listening on the local interface only. Its services are the tables of `config/egress.toml`: for each, the hosts it may reach, the minimum interval, the daily cap. With consent to the component concerned it reaches arXiv, zbMATH Open's live interface (the fallback when the mirror is down), Crossref and the other literature services, the public LeanSearch where the mathematician runs none, the Internet Archive and the sites a web search found (R-166 in `7-platform/consent.md`), a paper's allowed hosts, GitHub's list of Stevin's releases for the check for updates (R-268), and telemetry.

**The search services** are endpoints under `[search]` in `config/endpoints.toml`, each stating `controlled`. In a hosted installation they run once on the worker and are shared read-only by every installation (`7-platform/hosted-and-operations.md`).

**Refreshes by hand.** The index of named theorems, the zbMATH dump and the published descriptions are downloaded by a command run by hand; they are the one outbound action outside consent (R-18 in `7-platform/consent.md`).

## Requirements

### R-64 · Lookups pass one gateway: named services, keywords, never a URL

Every lookup at an outside service MUST pass one gateway on the workspace's machine in which the caller names a service from a fixed list and gives keywords or an identifier; the gateway builds the request and never takes a URL from an agent. The one exception is a paper's URL from a host the mathematician allowed by name: only the workspace server may ask for it, with a token no driver holds, and a redirect stays among the allowed hosts (R-123 in `5-agents/papers.md`). A query MUST be short and from an alphabet that cannot carry a formula or a paragraph; requests MUST be GET without a body or a cookie; a redirect MUST stay within the service; a fetched document is untrusted input and MUST be parsed inside the confinement of R-63 (`7-platform/confinement.md`).

A search runs only inside a job the mathematician started by a tap, never unasked. Every query MUST be logged and shown on the page with what it returned, and the status strip MUST count them. Programs the agents write MUST NOT have a network at all. Whether a service may be asked is the consent of R-107. The gateway MUST control its traffic as R-72 says.

### R-71 · Search services on a machine the mathematician controls; the pinned revision

A search service that does not fit the workspace's machine SHOULD run on another machine the mathematician controls, in preference to an online service, whenever its backend and data are open. Such a service MUST be confined to the local interface of its machine, MUST NOT be able to write, and MUST be reached like any model, through one configurable endpoint (R-27). Every request to such a service MUST be named in the asking job's `told` record, with the machine it went to and whether the mathematician controls it (R-80, R-107); a request to a public instance through the gateway is named as the gateway's. A literature search then ends at the zbMATH mirror without a request leaving; a review found there is copied to the workspace's machine as a document of its own kind, so that a passage from it is verified verbatim like a passage from a paper.

A service over Mathlib MUST report the revision it indexes, and the workspace MUST refuse an answer of such a service about another revision than the kernel's. A machine that is down is an ordinary state: the agents MUST go on with what the workspace's machine holds (the index of named theorems, the index of Mathlib's declarations, the papers) and MUST say on the page what was unreachable. Where descriptions written by a model are part of an index, each MUST record where it came from (the project's published descriptions, or the workspace's own model for the declarations those lack), so that all of them can be written again for the project's own revision.

Where the service is a public instance over a Mathlib of its own (the public LeanSearch, through the gateway and by keywords only, where no machine of the mathematician's can hold one), an answer about another revision MUST be kept only for the declarations that exist at the pinned revision by the workspace's own index (R-70), and dropped otherwise. The public LeanSearch MUST be asked at most once in ten seconds and at most 300 times a day per installation, the gateway's interval and cap for it (R-72, `config/egress.toml`). A Loogle pattern MUST NOT leave for a public instance: a pattern carries the page's formulas, and a basic install runs no Loogle, the Lemma retriever then working from the pinned index and `exact?` (`7-platform/machines-and-processes.md`, Table 10). A public service's terms of use MUST be read before it is configured (R-72).

### R-72 · The gateway's traffic control per service

The egress gateway MUST control its traffic per service:

- one request in flight and a minimum interval;
- a server's `Retry-After` obeyed up to a configured wait, beyond which the service is paused and callers are told at
  once;
- a jittered doubling delay where the server names none;
- no refusal asked again but "too many requests" and "unavailable";
- after a configured number of refusals in a row, no request sent for a pause that doubles while they continue;
- answers cached on disk, a search for a month and a record fetched by its identifier for good;
- a cap on requests per day.

What it did not send, and why, MUST reach the page with the lookup. A paused service MUST keep what it last answered
(its status, or that it did not answer), and the workspace's notice of the pause MUST say it and name the consent
check-mark that turns the service off. The terms of use of a service MUST be read before it is added, and accepting them is the maintainers' decision.

## Not built / open

- OpenAlex was considered as a literature service and declined by the maintainers over its terms of use.
