---
title: "Stevin as an MCP server"
order: 37
---
# Stevin as an MCP server

Another system's agent uses Stevin through the Model Context Protocol: it creates a page, writes rows, asks for
verbs, reads rows as records it can cite, and uses the formal part (formalise, search Mathlib, compile Lean, offer a
proof, re-check an archive) for its own mathematics. `stevin-mcp` is the server that offers this. It is a new way into
the workspace, so this module says who reaches it, what it can do, and where it stands with consent.

## Design

`stevin-mcp` is a process of its own and a client like any other program: everything it does on a page goes through
the routes of a program that is a client (`6-runtime/programs.md`), so it writes what that class writes and nothing
else. It cannot sign a statement, set a mark, lift a hold or change consent or the daily limit, because no route it
may call can (R-260); there is no tool that speaks to the Chair. A compile goes to the kernel service, confined as
every Lean run is (`7-platform/confinement.md`).

It starts with the other services, listens on the loopback address only, and answers only a caller that holds its
token (R-263); while MCP is unticked it refuses every tool, so the check-mark, not the process, is what opens it. The mathematician sees its work on the page as any program's: rows that say which program
wrote them, jobs with their notes and costs.

Nothing waits (`8-invariants/invariant-8.md`): every tool answers within seconds. A tool that starts work on a page
returns the job, and the caller asks what changed; the work the server does itself (a compile, an export, a re-check)
is a job the same tool is asked about again. A file is handed over as a file to fetch, never inside a result.

The server's own work is bounded, because a client that loops would otherwise start Lean runs without end: a re-check
runs Lean on this machine beside the kernel service's slots, so one runs at a time (`[mcp] rechecks`, 1, as a laptop's
kernel runs one Lean at a time); four compiles may wait at the kernel service, two exports at the workspace server. The
same work asked again while it runs is the running job; work past the bound is refused at once, naming the running
job, which is how the calling model learns to wait for it with `job` rather than ask again. A re-check has a clock of
fifteen minutes a certificate, three Lean runs at the kernel's wall clock, the most `kernel.recheck` lets one take;
stopped, out of time, or with the server's end, its process group and every Lean run under it are gone before the job
says so, and no half-written file is left.

**Consent** (`8-invariants/invariant-6.md`, R-264). The server sends nothing by itself: it opens no stream and answers
only what it is asked, on the same machine. A program that holds its token reads the rows and records of the boards it
may reach, and one that sends them to a model service of its own takes them off the mathematician's machines by its own
means. So MCP is a component of consent of its own, with its check-mark in the gear's Services tab beside the others,
and below them an MCP section that chooses the boards: one check-box per board there is now, "All boards", and "New
boards", whether a program may make a board. Explicit consent starts from nothing: MCP off, no board ticked, neither
All nor New boards. Ticking MCP in the gear is the mathematician's act and turns it on, with the boards ticked below
it; with none ticked, the section says that a program reaches nothing yet. Starting the server by hand (`./stevinctl
mcp start`) is the same act in a terminal, where there is no list of boards to look at: it turns MCP on, and where
nothing is opened yet it also ticks "All boards" and "New boards", so that a program works at once, and says that every
board is shared until they are unticked in the gear. A selection the mathematician made there is kept by every later
start. A start with the other services is nobody's act and leaves consent as it is. Unticking MCP leaves the process
running and closes the door.

**What a client is given.** A client's settings need the server's address and its token. The gear's MCP section shows
whether the server runs and its address, each with Copy, and on the computer itself a Copy of the token; a paired device
and a browser through the front see the address and are told that the token is copied on the computer, since the token
opens what MCP opens and what opens a board is done there.

The door is the workspace server's routes of a program, for every program, this server included, read again at every
request so that a change holds from the next one: with MCP off every route refuses, saying where to turn it on; a
board that is not open is answered exactly as one that does not exist; the list holds the open boards alone; a page
on a board there is not yet needs "New boards", and that board is ticked from its creation, else the program could not
use what it made. A board there is that is not open is never opened by a program's new page: with "New boards" on, the
name is said to be taken, the one thing a program learns of a board it may not reach, and only of a name it guessed.
This server refuses every tool while MCP is off, a compile of the caller's own text included, and serves an exported
file only while its board is open: a key outlives no withdrawal. A job a program started runs on when its board is
closed, under the installation's own consent, daily limit and hold, as a tap's does; the program just reads nothing of
it any more. Since what a tool returns may go on to that model service, the server's own results say nothing of where
Stevin runs: no machine's name, no local path.

**An exported file's address is its permission.** A client downloads a file with a plain GET and no header, so each
export has a key of its own, 192 bits from `secrets`, inside its files' addresses (`/files/<key>/<name>`). The key
opens that export's files alone, on the loopback address, for as long as the export is kept (a day) and its board is
open to programs; it opens no page, no tool and no other export, and it is not the export's id. A wrong or expired key is answered as a missing file is,
so that the answer says nothing about what exists.

## How it works

`mcpserver/service.py` is the server, `mcpserver/tools.py` the tools. With `[mcp] autostart = true`, the default, it
starts and stops with the other services; `./stevinctl mcp start | stop | status | token | url` runs it by hand;
`./stevinctl status` shows it. The gear reads `GET /api/mcp` (running, by its open `/info`, and the address) and, on
the computer itself, `GET /api/mcp/token`. Its
port is `[mcp] port` (8620), moved with the installation's other ports, so every installation on a machine has its own.
Its token is `[mcp] token_file` (`.run/mcp.token`), written when missing and readable by the account alone; a client
sends it as `Authorization: Bearer <token>`. The name it writes under on a page's record is the client's
`X-Stevin-Client` header when it sends one, else `[mcp] client`.

The transport is the protocol's Streamable HTTP in its plainest form: one endpoint, `POST /mcp`, takes one JSON-RPC
message and answers a request with one JSON object; a notification is answered 202; a GET of the endpoint is 405, the
protocol's answer of a server that offers no stream. Nothing is kept between calls, so a restart loses only the
server's own running jobs. Both eras of the protocol are spoken: the stateless one, in which every request names its
version (`server/discover`, `tools/list`, `tools/call`), and the one before it, opened by an `initialize` handshake,
which starts no session here either; `GET /info` lists the revisions. It is written on the workspace's
own HTTP library: the part of the protocol used here is a handful of methods, and a second web framework with its
dependencies would be more to trust than it saves. The official client library is what it is tried against.

| Tool | What it does |
|---|---|
| `stevin_status` | version, kernel and Mathlib, what consent turns off and what MCP opens (All boards, New boards, how many boards; no board's name), money against the daily limit, a hold |
| `page_list`, `page_create` | the boards open to programs and a board's pages; a new page with its address for a browser |
| `page_read` | a page's rows as records (R-261) |
| `row_write` | a claim, definition, assumption, question or note as typed text |
| `row_request` | a verb on a row: formalise, prove, ideas, literature, attack, test, compute; returns the job |
| `row_read` | one row in full |
| `row_adopt`, `job_stop` | a step of an answer becomes a row; a job is stopped |
| `page_changes` | what happened since a point of the record, waiting ten seconds at most |
| `page_export` | the archive, the claims as Markdown, the quick report: files with their hashes, fetched at `GET /files/<key>/<name>` with no header |
| `formalise` | a sentence written as a row and the Formaliser asked: a row and a job, read like any; without a page, on a new page of its own |
| `mathlib_search` | the pinned Mathlib by name, by words, by type pattern, by meaning; every hit checked against the index |
| `lean_compile` | Lean text compiled at the kernel service: messages, goal states in them, axioms |
| `row_offer_proof` | a Lean proof offered for a row's signed statement (R-262) |
| `archive_recheck` | the certificate check again on a page's archive (`3-statements/certificate-and-kernel.md`, R-20) |

A tool's result is its structured content, with the same JSON as text for a client that reads only text. A refusal
(a row that does not take the verb, a statement not signed, a hold, MCP off, a board not open) is a tool error with the
workspace's own reason, which the calling model can act on.

## Requirements

### R-263 · The MCP server is a program like any other, on this machine, behind a token

`stevin-mcp` MUST be a process of its own that reaches a page only through the routes of a program that is a client
(R-259, R-260) and the kernel only through the kernel service's compile; it MUST NOT hold the page drivers' token or a
model's key, and it MUST NOT read or write a page's log itself. No tool MAY sign a statement, set a mark, lift a hold,
change consent, the daily limit or the storage budget, or send a message to the Chair.

It MAY start with the other services, and MUST refuse every tool while MCP is off (R-264); it MUST listen on the
loopback address only, and MUST refuse every request but its `/info` without its own token, which is kept in a file the account alone reads. A file an export made
is the exception: its address holds the export's key, and that key alone lets it be fetched, while consent to MCP lets
its board be reached (R-264). It MUST refuse a
request whose `Host` does not name this machine or whose `Origin` is a foreign page's, as the workspace server does
(R-226). It MUST send nothing unasked. The gear's MCP section MUST show whether it runs and the address a client is
given; the token MUST be given, for a Copy, only to the computer's own browser, never to a paired device or a browser
through the front, and never cached.

Every tool MUST answer within a client's ordinary clock for a tool (a minute): work on a page is started and
returned as a job (R-260), and the server's own work (a compile, an export, a re-check) is returned as a job when it
has not ended within the wait the caller asked for, forty seconds at most. A result MUST stay well under five
megabytes; a file is given as an address on this server, with its size and hash, never inline. A row in a result
is a record (R-261). A result the server builds itself MUST NOT name this machine or a local path (a compile's
messages, a re-check's log and steps, the text of an error are rewritten where they do).

An export's files MUST be served at an address that holds a key of the export's own, of at least 128 bits from a
cryptographic source, distinct from the export's id; the key MUST open that export's files alone, only while the export
is kept (a day) and its board is open to programs (R-264), without the server's token; a wrong or expired key, a key
whose board is closed, or a name outside the export's fixed set of file names, MUST be answered 404, never 401 or 403.

The server's own jobs MUST be bounded by kind: at most `[mcp] rechecks` re-checks at once (1 by default), four
compiles and two exports. A request for the same work as a running job (a re-check of the same page or the same
export; an export of the same page and files; a compile of the same text, names and clock) MUST return that job. A
request past the bound MUST be refused at once, naming the running jobs and that asking again with `job` waits for
them; it MUST NOT be queued. A re-check MUST end as failed, saying so, after fifteen minutes for each certificate its
archive holds. A job stopped, out of time, or ended with the server MUST leave no process of its own running (its
process group is sent SIGTERM, then SIGKILL) and no partial file; `job_stop` answers `stopped` only then. The table of
finished jobs MUST be bounded (the newest 64, a day at most).

`formalise` without a page MUST write on a new page, of the board named or of `scratch`, and say that page and its
address: it MUST NOT add a row to a page the caller did not name or make. That board MUST be open to programs, or
"New boards" on for a board there is not yet (R-264).

`mathlib_search` MUST return only declarations that exist in the pinned Mathlib's index, and goes where the
installation's consent to Mathlib search lets a search go (`7-platform/egress-and-search-services.md`).

### R-264 · Consent to MCP: the component, and the boards a program may reach

MCP MUST be a component of consent (R-107), stored with the others in the consent file, with its check-mark in the
gear's Services tab and in `./stevinctl consent`, changeable at any time and in force from the next request without a
restart. Starting `stevin-mcp` by hand (`./stevinctl mcp start`) MUST turn it on; where no board is ticked and neither
"All boards" nor "New boards" is on, it MUST turn both of those on as well, and otherwise MUST leave the selection as it
is; it MUST say what a program now reaches and where to share less. A start with the other services MUST leave consent
as it is. Ticking MCP in the gear MUST NOT tick boards; with MCP on and no board open, the MCP section MUST say that a
program reaches nothing yet. No tier names it. Below the check-marks the tab MUST have an MCP section: one check-box for each board
there is now (a board made or archived later appears or disappears; a ticked board that no longer exists is not shown,
and is dropped from the file at the next change of the selection or when it is archived), "All boards" and "New
boards". Where the file says nothing, MCP is off, no board is ticked and both are off, until the mathematician ticks MCP
or starts the server by hand. What opens a board to programs
MUST be done on the computer itself, not from a paired device, as turning a component on is (`7-platform/door.md`).

The workspace server's routes of a program (R-260) MUST decide it at every request, for every program: with MCP off
every route MUST refuse, saying that MCP is off in Stevin's settings and where to turn it on; a board is open when MCP
is on and the board is ticked or "All boards" is; a board that is not open MUST be answered in every route exactly as
a board that does not exist (404, the same reason); the list of boards MUST hold the open ones alone, and never the
archived ones; a page on a board that does not exist MUST be refused unless "New boards" is on, and the board a
program so makes MUST be ticked from its creation; a program's new page MUST NOT open a board there is that is not
open. The status MUST say whether "All boards" and "New boards" are on and how many boards are open, naming none.
`stevin-mcp` MUST pass these refusals on as its tools' own, refuse every tool while MCP is off, and serve an export's
files only while their board is open. A job a program started runs on when its board is closed; the program reads
nothing of it any more.

## Not built / open

- A board's name is said to be taken when a program asks for a new board of that name with "New boards" on and the
  board exists but is not open: the program learns that a name it guessed is a board, and nothing of it.
- A restricted zone does not lock MCP (`hosted/instance.py`): a program in the zone reaches no service beyond it.
- One token for every client: a client per token, each with its own name on the record.
- A job of the server's own does not outlive the server; a compile or a re-check cut by a restart is asked for again.
- `archive_recheck` runs the repository's re-check command as a process of the server's, on this machine's kernel
  project, beside the kernel service's slots and not through them; the bound of one at a time keeps it to one Lean run
  more than the slots. Going through the slots would need a route of the kernel service for it.
