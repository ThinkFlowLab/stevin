---
title: The egress gateway and the search services
order: 30
---
# The egress gateway and the search services

Looking something up in the literature or in Mathlib means asking a service, and a service that is not on the mathematician's machines learns what was asked. What can be hosted on a machine the mathematician controls is therefore hosted there, so that most searches never leave (R-71). What must go outside passes one narrow door, the egress gateway, which makes every request itself (R-64), controls its traffic so that the workspace is a well-behaved client (R-72), and enforces consent (`7-platform/consent.md`).

## Design

Three search services do not fit a laptop and run on a machine the mathematician controls whenever one is available:

| Service | What it answers | Over what |
|---|---|---|
| Loogle | An exact match of a type or a name pattern | The pinned Mathlib |
| LeanSearch | An approximate match of an English sentence | The pinned Mathlib, with a description per declaration |
| The zbMATH mirror | Publications and the text of their reviews | zbMATH Open's published dump |

The mathematician sees every lookup on the page with what it returned, and what the gateway did not send and why; the status strip counts them (`5-agents/librarian.md`, `5-agents/lemma-retriever-and-lean-tools.md`). A service that was worked around is no failure and shows no warning sign (`6-runtime/jobs-waits-and-failures.md`).

## How it works

**The gateway** is a process on the workspace's machine, listening on the local interface only. Its services are the tables of `config/egress.toml`: for each, the hosts it may reach, the minimum interval, the daily cap. With consent to the component concerned it reaches arXiv, zbMATH Open's live interface (the fallback when the mirror is down), Crossref and the other literature services, the public LeanSearch where the mathematician runs none, the Internet Archive and the sites a web search found (under web research, R-166 in `7-platform/consent.md`), a paper's allowed hosts, GitHub's list of Stevin's releases for the check for updates (R-268), and telemetry.

**The search services** are endpoints under `[search]` in `config/endpoints.toml`, each stating `controlled`. In a hosted installation they run once on the worker and are shared read-only by every installation (`7-platform/hosted-and-operations.md`).

**Refreshes by hand.** The index of named theorems, the zbMATH dump and the published descriptions are downloaded by a command run by hand; they are the one outbound action outside consent (R-18 in `7-platform/consent.md`).

## Requirements

### R-64 · Lookups pass one gateway: keywords to named services, a URL only to a fetch route

Every lookup at an outside service MUST pass one gateway on the workspace's machine in which the caller names a service from a fixed list and gives keywords or an identifier; the gateway builds the request, and such a service route never takes a URL. A URL goes only to a fetch route, which fetches it with one GET request of the gateway's own. The fetch routes are three, each with its callers and their tokens: a page's paper, asked for by the workspace server alone with a token no driver holds (R-123 in `5-agents/papers.md`); a work out of copyright that a web search found (R-164, R-165 in `5-agents/librarian.md`); and the research fetch route (R-275). The route for the hosts of repositories is a service route, not a fetch route: the workspace server alone asks it, with the same token, for a file, an archive or the commit a branch is at, named by owner, repository, commit and path, and the gateway builds the URL from the host's entry (R-289 in `5-agents/papers.md`). A query MUST be short and from an alphabet that cannot carry a formula or a paragraph, except at a service that finds a theorem by a sentence, which is under web research (R-166) and holds the sentence to the same length; requests MUST be GET without a body or a cookie; a redirect MUST stay within the service, or pass a fetch route's own checks again; a fetched document is untrusted input and MUST be parsed inside the confinement of R-63 (`7-platform/confinement.md`).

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

### R-275 · The research fetch route

The egress gateway MUST have a fetch route for web research (R-166 in `7-platform/consent.md`). It has two callers, each with a token of its own: the research task, and the workspace server for a URL the mathematician confirmed (R-123 in `5-agents/papers.md`). The research task fetches the pages it reads without a tap for each: the consent and the tap that started the task (R-65 in `5-agents/librarian.md`) cover them, and the refusals below bound them. At each request it reads the consent and refuses the request unless web research is on and no zone's lock forbids it (R-223). It makes one GET request without a body, over http or https on ports 80 and 443 only.

It MUST refuse, each with a typed reason that reaches the agent that asked, never as an empty result:

- an address that is loopback, private, link-local or on the installation's own network, for IPv4 and IPv6: the gateway resolves the name itself and connects to the address it checked, so that behind a web proxy, which would resolve the name in its place, it refuses every URL;
- a URL longer than a limit (500 characters as it is sent), since its path can carry text too, and the result pages of the search engines listed in `config/egress.toml`;
- every host of a service that has a route of its own, matched by the host's suffix: the refusal names the tool to use instead;
- a URL whose decoded query string is longer than the limit on a query of R-276: the refusal gives the limit and the length.

Each of these checks MUST be made again at each redirect. The gateway MUST control its traffic per host: one request in flight, a minimum interval, `Retry-After` obeyed (R-72), a cap on the bytes of one answer and a daily cap per token. It MUST record every request with its whole URL, and mark a fetch whose URL has a query string as a possible search, since a site's own search page takes keywords that way. The job's `told` record names the hosts, and the status strip counts the requests per host.

### R-276 · The search adapter

Every search of a research task MUST go through one search adapter, which asks services through their interfaces for programs and never reads a search engine's result pages. The adapter MUST check each query before it leaves and refuse one longer than its limit; length is the only ground, since a search for a theorem by its meaning uses the words of the question by its nature. The agent MUST be told the reason, the limit and the query's length, so that it can shorten the query, and MUST NOT be given an empty result. A service that does not answer, or does not hold what was asked for, such as the references of a work it has no list of, MUST NOT be reported as having found nothing. The task's record MUST list a refused query as refused, apart from the searches that found nothing and those that failed. To a service that takes keywords the query goes without its formulas (R-64), and the agent MUST be told what was sent. What a work cites and what cites it are asked by the work's identifier. A web search MUST be given the checked query as its whole prompt and nothing else.

## Not built / open

- OpenAlex as a literature service is postponed: it needs an API key, so one setting more for everyone who installs Stevin.
- The fetch of a URL the mathematician confirmed (R-123): the route has the server's token, and nothing asks it yet. The research task (R-277 in `5-agents/librarian.md`) asks both the route and the search adapter.
