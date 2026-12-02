---
title: "A program as a client"
order: 55
---
# A program as a client

Beside the mathematician's page, the page drivers and the server itself, another program may work on a page: an MCP
server, a script, another system's agent. This module says what such a program is to the workspace: a class of writer
of its own, with a token of its own, which writes three kinds of event, reads rows as records it can cite, and can
never do what only the mathematician or only the kernel may.

## Design

A program is told apart from the three other writers of the record (`6-runtime/the-record.md`), in both directions:
it cannot pass as the mathematician or as an agent, and nobody passes as it (R-259). It comes from the same machine
and holds a token that opens its own routes and nothing else (R-260). It writes what the mathematician could have
typed and tapped: a row as typed text, a request for a verb, the Stop of a job, the adoption of a step. It writes
nothing a mark is computed from, and it cannot sign: a statement is read back and signed on the page
(`8-invariants/invariant-3.md`), and a proof counts on the kernel's word alone (`8-invariants/invariant-1.md`). A
proof a program found by its own means is offered, and the server asks the kernel about it as about any prover's
file (R-262).

The mathematician sees a program's work on the page as any other: its rows stand on typed ink in the page's own
hand, their small print says which program wrote them, and its requests run as jobs with their notes, costs and
Stop. What a program starts is paid for under the installation's daily limit and stops at the hold, which only the
mathematician lifts (`6-runtime/money-and-storage.md`).

Nothing waits (`8-invariants/invariant-8.md`): a request answers at once with its job, and a program asks again for
what changed (R-261). A row comes back as a record with a stable identifier, so that another system can cite the row
and say at which point of the record it read it.

## How it works

`server/external.py` holds the routes, under `/api/external/`; `server/schema.py` declares the class `external` and
the types it writes. The token is `.run/external.token`, written by the workspace server at its start as the page
drivers' is. A program names itself in the header `X-Stevin-Client`; the server writes that name into every event of
the program (`client`, and its `author`) with `via: "external"`. A name the record's own writers carry is refused: the
writer classes, the mathematician (and the person `[instance] author` names), the agents and the roles their models
are called in, and the server's parts (`server/schema.py`, `RESERVED_AUTHORS`).

| Route | What it does |
|---|---|
| `GET /api/external/status` | the version, the kernel's toolchain and Mathlib, what consent turns off and what MCP opens (R-264), the money spent against the daily limit, a hold |
| `GET /api/external/mathlib?q=&mode=&k=` | declarations of the pinned Mathlib by name, by words, by type pattern or by meaning, every hit one the index holds (`5-agents/lemma-retriever-and-lean-tools.md`) |
| `GET /api/external/boards`, `GET /api/external/boards/{board}` | the boards open to programs; a board's pages |
| `POST /api/external/boards/{board}/pages` | a new page, with its address for a browser |
| `GET /api/external/pages/{board}/{page}` | the page's rows as records |
| `GET …/rows/{row}` | one row in full: the statement and its read-back, the signature, the answers, the evidence, the certificate with its environment, the citations, its jobs and what they cost |
| `POST …/rows` | a claim, a definition, an assumption, a question or a note as typed text |
| `POST …/rows/{row}/requests` | a verb on a row (formalise, prove, ideas, literature, attack, test, compute); answers with the job |
| `POST …/rows/{row}/adopt` | a step or an idea of an answer becomes a row |
| `POST …/rows/{row}/proofs` | Lean text offered as a proof of the row's signed statement; answers with the job (R-262) |
| `POST …/jobs/{job}/stop` | the job is stopped |
| `GET …/changes?since=&wait=` | what happened since a point of the record |
| `GET …/claims.md`, `…/archive`, `…/report.zip` | the claims as Markdown; the archive and the quick report as the page gives them |

A row is named by its identifier on the page (`c3`) or its claim id. A typed row goes the way of the Chair's ask
(`5-agents/chair.md`): the server places the text where the page is empty, lays it out as typed ink
(`2-page/typed-text-and-keys.md`) and writes the row on that ink, so no model reads anything and every row still
names ink (R-9). What a row names besides its text is its kind's alone, as the Chair's own write takes it: a
definition's `defines` (the name of the notion, R-155), an assumption's `fixes` (the objects it fixes, as written),
a note's `about` (rows of the page, or a step of a row's answer, `c1.3`). A request is the page's own `request` event and the page's driver works it as it works a tap; the
job is that event. A Stop names the request it cancels, as the page's Stop does.

Every route asks consent first (R-264): MCP is the component of every program, not of `stevin-mcp` alone, and the
boards the mathematician opened in the gear are the only ones a program can tell exist.

The marker is two fields that older logs do not carry and no reader needs in them: a log without it folds as before,
so it comes with no new format (R-244).

## Requirements

### R-259 · A program is a writer of its own class, and its events say so

A program that is a client of the workspace MUST be a class of writer of its own, declared with the event types it
may write where every type is declared (R-238): a `text` as the ink of a row it writes, a `request`, an `adopt`, and
an `offer` of a proof (R-262). It
MUST NOT be able to write any other type; in particular no statement, signature, certificate, citation, search,
setting or halt. Every event it writes MUST say that a program wrote it and name the program, by the server's word and
not the program's own; an event so marked MUST be refused from the page's socket and from the agents' socket. The
program's name MUST NOT be one the record's own writers carry (the mathematician's, an agent's, a model role's or the
server's), at the routes and in the record's own check, so that no rule that reads an event's author takes a program's
event for theirs. The row
on a program's text is written by the server, MUST name the program, and its small print MUST say so under every mark; the fold tells
such a row from one the mathematician wrote or an agent proposed.

### R-260 · A program reaches the workspace from this machine, with a token of its own

A program's routes MUST answer only a peer on the same machine that carries the token of its class, and that token
MUST NOT open the agents' socket or any route of the page drivers. They MUST answer only under consent to MCP, and only
for the boards it opens (R-264). No route of a program's MAY sign a statement, set
or carry a mark, lift a hold, or change consent, the daily limit or the storage budget. What a program does MUST NOT
count as an action of the mathematician: it moves no checkpoint of the hold (R-108). A request MUST be refused, and
nothing logged, when the row does not take the verb, when consent turns the verb off, while a hold is on, while a
review holds the row, when the verb's lane is at work on the row (a program stops a job only by naming it, R-76), and
for Prove when the row's newest statement is not signed. A request MUST carry the statement it saw (R-201). A program
MAY stop any job on a page it can reach, one the mathematician started included, as the mathematician's own Stop
can. A typed
row MUST be refused, and nothing logged, when it names what its kind does not take, or names it in another shape: a
definition's notion is one name, an assumption's fixed objects a list of names, a note's rows a list of rows of the
page. Nothing MAY be awaited between the read of the page a route decides on and the write of its event
(`8-invariants/invariant-9.md`).

A board or a page a program names MUST start with a letter or a digit, so that a mistyped option is no name, and every
route but the one that makes a page MUST answer that the page does not exist rather than make it. A program MUST NOT
open a tutor page.

### R-261 · A row is read as a record, at a point of the record

A program MUST be able to read every row as a record: a stable identifier `stevin:<board>/<page>/<ref>`, the row's
kind and text, its marks as the fold computed them with the small print, whose words the row is, the newest Lean
statement with its read-back and whether it is the signed one, the signer, the verbs the row takes, what is at work on
it, what failed, and `seq`, the point of the record it was read at. One row in full MUST add the certificate the mark
rests on, with its steps, the axioms as the check listed them (null when it listed none: R-262), the proof and its
hash and the environment that graded it (`8-invariants/invariant-5.md`), whether it is accepted being derived from its
steps and never read from the event; the Critic's breakdown; the answers, the
evidence and the citations; and every job of the row with what it cost. The machine that checked a certificate, and
an origin in its environment that is no public URL, stay in the record and MUST NOT reach a program, nor the
kernel's machine in what a program is told of the workspace.

A program MUST be able to ask what happened on a page since a point of its record, and MAY ask the answer to wait for
news, for ten seconds at most; the answer MUST NOT wait for a job to end. It holds the events in a few words each,
without ink, prompts or programs, and the records of the rows they touched.

### R-262 · A proof offered from outside is certified by the server's own question to the kernel

A program MAY offer Lean text as a proof of a row's statement. The offer MUST be refused, and nothing logged or asked
of the kernel, unless the row's newest statement is the one the mathematician signed (`8-invariants/invariant-3.md`);
it is also refused for a row that is proved already, for a row a review holds, while the formal lane is at work on
the row (the agents' prover or another offer), while the storage hold is on (R-112), and when consent allows no
kernel. Between the read of the page the offer is decided on and the write of the offer with the formal lane's note,
nothing MAY be awaited, so that two offers sent together are one check. The program's event holds the hash and the
length of the offered text and the statement it is offered for, and nothing else of the program's is read: not a
verdict, not steps, not axioms, not an environment. The text is kept once, as the certificate's proof; an offer whose
check was stopped before its certificate leaves its hash and length only.

The workspace server itself MUST ask the kernel for the whole certificate check of the offered file against the signed
statement's frozen challenge, the check every prover's file passes (R-5, `8-invariants/invariant-4.md`), and the server
MUST write the certificate from the kernel's answer; the certificate names the offer and the program. The kernel's
answer checks the axioms in a step of its own and lists none, so the certificate MUST NOT hold a list of axioms: a
certificate states only what was measured (`8-invariants/invariant-5.md`). Where the list is missing, every reader of
a certificate MUST say "within the permitted ones, not listed" when its `axioms` step passed and "not listed"
otherwise, and "none" only for a listed empty one. A program MUST NOT be able to write a certificate (R-259). The mark
follows from the certificate by the fold's rules as from any other (`3-statements/marks.md`). An accepted certificate
MUST start the page's driver, whose Critic writes the breakdown unasked as a job of the row's formal lane, under the
daily limit and the hold (`8-invariants/invariant-7.md`); no request is written for it.

The check MUST be a background job: the route answers at once with the job, the row shows a note of the formal lane
while the kernel works, and the job ends on the certificate, accepted or refused. It MUST be stoppable by the program
that names it, by the page's Stop on the row or on its formal lane, and by a halt of all work; a check stopped, cut by
the server's end, or not answered by the kernel says so on the row and leaves no certificate. The known exploit
routes offered through this door are tests, as they are for the kernel service.

## Not built

`compute` is a verb a program may name and no agent works on any row today, so it is refused. A program's work on a
branch of a page's history: its routes read and write the main branch only.
