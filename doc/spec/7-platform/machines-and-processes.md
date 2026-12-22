---
title: Machines and processes
order: 10
---
# Machines and processes

Stevin is a handful of processes that reach each other only through narrow seams, so each may run on a machine of its
own. This module names them, says what each may and may not do, and says where each runs in the three kinds of
deployment, the tiers: hosted, basic and advanced. It states no requirement of its own; it is the picture the other
platform modules refine: what may leave the machines is consent (`7-platform/consent.md`), the one door to outside services is the
egress gateway (`7-platform/egress-and-search-services.md`), the walls around model-written programs are
confinement (`7-platform/confinement.md`), what each tier installs and consents to is tiers and install (`7-platform/tiers-and-install.md`),
and running installations for other people is a hosted installation (`7-platform/hosted-and-operations.md`).

## Design

<figure>
<img src="../figures/machines.svg" alt="The browser reaches the workspace server through the door; the drivers reach the server, the kernel, the sandbox, the search services, the models through the metering proxy and outside services through the egress gateway.">
<figcaption>Figure 10. The components and their seams. Any box may be a machine of its own; Table 10 says where each
runs in each tier. Solid boxes run on machines the mathematician controls; dashed boxes may be outside, and are reached only
through the metering proxy or the egress gateway (drawn heavier), and only for a component the mathematician consented to.</figcaption>
</figure>

**The browser.** The page is a thin client: it renders ink, captures strokes and audio, and shows rows and marks. It
holds no record and decides nothing, and it talks to the workspace through the door and to nothing else (R-18 in
consent (`7-platform/consent.md`)): fonts and the formula renderer are served by the workspace, and the page fetches nothing from
outside. A pen tablet is either a **peripheral** of the computer the browser runs on (a drawing tablet on a
workstation or a laptop) or a **client** of its own (a tablet's browser over the network). The same page runs with
keyboard and mouse (`2-page/typed-text-and-keys.md`). The microphone needs a secure context,
so a page on another device is served over HTTPS (`2-page/voice.md`).

**The door** ends HTTPS and admits a person by a link of their own, which becomes a cookie: nobody reaches a workspace
without it. In a hosted installation the door is a machine of its own, the front, with the public address; in a basic
install it is the workspace server itself, with a certificate from a local certificate authority whose root is
installed on the tablet (`7-platform/door.md`).

**The processes:**

| Process | What it does | What it may not do |
|---|---|---|
| Workspace server | Holds the append-only log of each page, folds it to state, computes every mark, serves the page over HTTP and a WebSocket, starts the page's driver at a lasso or a tap, freezes a signed statement as a kernel challenge, writes the rows only the server may write, and pushes the folded margin to every browser on the page. Keeps the records and the archive. | Accept an event that carries a mark, at any depth. |
| Driver, one per page | Runs the eight agents for one page: reads each new lasso, and takes every trigger as its own job (`6-runtime/jobs-waits-and-failures.md`). Started by the server, stopped when idle. | Touch the page other than by appending events; reach a model other than through the metering proxy; reach the kernel other than over HTTP. |
| Kernel service | Compiles short turns and runs the certificate check (`3-statements/certificate-and-kernel.md`), a configured number of Lean runs at once; where several installations share a machine, each run also takes a token from the machine's pool of Lean runs. | Run Lean outside the walls of R-63. |
| Sandbox service | Runs every program a model wrote, behind the walls of R-63 (`7-platform/confinement.md`). | Run anything unless its self-test passed. |
| Metering proxy | Stands between the agents and their models and speech: forwards each call to its model service in the form it takes (`6-runtime/models.md`, R-228), counts money, keeps the daily limit and the hold (`6-runtime/money-and-storage.md`), enforces consent for models and speech. | Forward a call for a component without consent. |
| Egress gateway | The only way out to an outside service: named services, keywords or identifiers, traffic control (egress gateway, `7-platform/egress-and-search-services.md`). | Take a URL from an agent. |
| MCP server, when started | Offers Stevin to another system's agent over the Model Context Protocol, on the loopback address behind a token: a client of the workspace server's routes for a program and of the kernel service's compile (`7-platform/mcp.md`). | Sign, set a mark, lift a hold, change consent; hold the drivers' token or a model's key. |
| Search services | Loogle, a mirror of zbMATH Open and LeanSearch with its embedding model, over the pinned Mathlib (R-71). | Answer for another Mathlib revision than the pinned one, unsaid. |

The agents' models and speech to text are endpoints, not processes of Stevin's: a model on a machine the mathematician
controls, or a provider outside, reached through the metering proxy.

**Where each runs.** A tier is a kind of deployment and the consent its setup writes by default (`7-platform/tiers-and-install.md`):

| | Tier 1 · hosted | Tier 2 · basic | Tier 3 · advanced |
|---|---|---|---|
| Browser and pen | Any browser, through a link of the mathematician's own | The computer's own browser with a pen tablet as peripheral, or a tablet as client on the same network | As Tier 2, or any arrangement the mathematician sets up |
| The door | The front: a machine of its own, the public address, a tunnel to the worker | The workspace server | Either |
| Workspace server, drivers, records, marks | The worker: one account and one installation per person | The mathematician's computer: a workstation, a laptop or a headless server | A machine the mathematician chooses |
| Kernel and certificate check | The worker, every account's Lean runs from one pool | The mathematician's computer | The mathematician's computer, or a server the mathematician controls |
| Sandbox | The worker | The mathematician's computer | A machine the mathematician controls |
| Metering proxy, egress gateway | The worker, per account | The mathematician's computer | With the workspace server |
| Agents' models, speech | A provider the operator pays | An online endpoint the mathematician names and pays | Any endpoint: a model on a machine the mathematician controls, or a provider with consent |
| Loogle, zbMATH, LeanSearch | The worker, shared read-only by every account | zbMATH and LeanSearch: their public instances, through the egress gateway; no Loogle | A machine the mathematician controls (R-71), the workspace's own included |
| Mathlib and the index files | The worker | The mathematician's computer | With the workspace server |

*Table 10: where each component runs in each tier. In Tiers 2 and 3 the mathematician installs and runs the
workspace; in Tier 1 the operator installs and every person has an installation of their own.*

A restricted network zone is an advanced deployment: the front and the worker on one server inside the zone, the
zone's own model and search services, and nothing leaving but search queries and downloads
(a hosted installation, `7-platform/hosted-and-operations.md`, `7-platform/consent.md`).

## How it works

**The server is the only writer of marks.** The agents are a client of the workspace server exactly as the browser
is: they can only append events, and the server refuses any event that carries a mark (`8-invariants/invariant-1.md`, R-41 in `3-statements/marks.md`). The server writes some rows itself, as
it writes the frozen challenge: the claim an adopted step of the Genius becomes, the row for what the Librarian found
on a Literature tap with the server's own copy of the citation, and the `diagram` row of a figure an agent drew. Its
fold computes every row's identifier and attaches each note to the rows it is about.

**Three seams.** The agents touch the page only by appending events to the workspace server, models only through the
metering proxy's endpoint, and the kernel only through its HTTP service. They are plain Python processes; replacing
the runtime that runs them replaces the driver and nothing else, and no mark depends on which runtime that is.

**Everything is an endpoint.** Every model, every search service, the kernel and the sandbox are each one URL in
`config/endpoints.toml`, so moving one between machines changes configuration and no code (`8-invariants/invariant-5.md`; R-27 in `6-runtime/models.md`, R-92 in `3-statements/certificate-and-kernel.md`). The kernel runs where the workspace runs unless the configuration
names a server's kernel. The number of cold Lean runs at once (`[kernel] slots`) bounds concurrent proof work; a file
in a job's REPL takes none. Unless the configuration sets it, it follows from the memory and the cores the kernel's
Leans may use, as measured on machines of 8 cores: 3 under 16 GB, 4 from 16 GB, 8 from 32 GB and 4 more for every
further 16 GB, never more than 5 for every 8 cores, so 5 on a laptop of 32 GB; a plan's steps queue for a slot, and every such wait is visible
(`8-invariants/invariant-8.md`). Where several installations share one machine, a pool of Lean runs
(`[kernel] pool_dir`) bounds the machine as a whole: a cold run takes a token from it after its slot, a file in a REPL
takes one alone, and a kernel that stops gives its tokens back. Each of a prover's cold Lean runs (a compile, the build
of a file's stub modules) runs on `[kernel] lean_threads` threads: 2 under 16 GB, where on 4 only one cold run fits beside the cache of
Mathlib's files and it is no faster, else 4; a REPL on `[kernel] repl_threads`, 4. Lean's own default is every hardware thread, and the
index that `exact?`, `apply?` and `hint` share, and the one `rw?` keeps, are built at their first call in a process on
all of them: on a machine of 128 threads, seven times the CPU of 2 or 4 threads, for nearly the same wall clock.
The certificate check keeps Lean's default.

**The records of a run.** At the end of every job the driver writes a `told` event (`5-agents/context.md`);
it is evidence, and no second tap withdraws it. The drivers, the workspace server and the kernel and sandbox services
write one central log together, `logs/stevin.jsonl`: a line per event with its date and time, its process and, for a
driver, its page, tokens and keys removed before a line is written. A row's warning sign opens it where its failure
was written (R-95 in `6-runtime/jobs-waits-and-failures.md`). Each process keeps its own
log as well. Coming back after a restart is R-118 in `7-platform/hosted-and-operations.md`.

**Two indexes are files, not processes**, because a Lean compile takes most of a laptop's memory: the index of named
theorems (ProofWiki as packaged by NaturalProofs, with Mathlib's own lists of named theorems) and the index of every
declaration of the pinned Mathlib (built from the compiler's files and from Lean's own list of what exists, which alone
knows the names Lean generates) are full-text files beside the workspace server (`5-agents/librarian.md`,
Lemma retriever (`5-agents/lemma-retriever-and-lean-tools.md`)).

## Not built

- **A board-sized screen** as a second thin client belongs to collaboration (`2-page/collaboration.md`).
