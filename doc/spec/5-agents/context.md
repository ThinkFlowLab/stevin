---
title: The page as the agents see it
order: 20
---
# The page as the agents see it

No model call is given the whole page. A page's record grows faster than its ink, an unproved answer handed over in
full reads like a fact, and what a job needs may stand on another page of the board. So every call gets a small, fixed
view, the page index, and pulls whatever else it needs with tools: pull over feed. Everything a job read is kept
whole, every cut of what a model reads is marked and can be read past, and every job ends in a record of what it was
told.

## Design

The **index** is text composed in code for the row a job works on (R-79; its composition is the first row of
*Calls*). Beside it a job's first prompt carries the "at work now" block when anything else is running on the page
(R-200, `6-runtime/concurrency.md`) and the kept lessons about its agent (R-116, `5-agents/chair.md`). The Chair alone
is also given the page's history (R-103).

A model that needs more pulls it with the **page tools**:

| Tool | What it returns |
|---|---|
| `page.get` | One row's record as the margin shows it: its Lean statement and read-back, its evidence (every Experimenter result, the earlier ones read from the page's log when the row's record holds only the latest; each result's summary, then its counterexample, notes and the handle of its output whole), the steps of an answer, the cited passages, the notes on it. The row may be on any page of the board. |
| `page.search` | The rows on every page of the board that mention some words, whole lines, best first. |
| `page.proof` | The proof the kernel accepted for a row. |
| `more`, `grep` | Reads on in a kept output from a position, by the handle a cut named; or its matching lines. |
| `paper.search`, `paper.get` | The page's attached papers: a search, or a result by its label, a section, a page (`5-agents/papers.md`). |
| `paper.look` | The image of one page of a page's paper, for a model that reads images: a figure, a map, a table that the text reading has as a caption (`5-agents/papers.md`, R-267). |
| `page.at_work` | What is running on the page as it stands (`6-runtime/concurrency.md`). Offered wherever the page tools go: the Critic, the Experimenter, the Chair, the Genius, the report's writer, the Formaliser's own calls, Sage's stages and the planner; not the prover's briefing. |

Lean and Mathlib as tools (`lean.try`, `mathlib.search`, `mathlib.get`, `mathlib.uses`) are specified in
`5-agents/lemma-retriever-and-lean-tools.md`, the Chair's own tools in `5-agents/chair.md`.

What a model reads of a pull is **cut** by one rule that says what it left out (R-111); an earlier answer told to a
model says **then and now** for the rows that have since changed (R-221); and the job ends in its **`told` record**
(R-80), whose summary the margin shows behind the row. A request counts as done once its job has left its `told`
record, whatever the job produced (R-106).

## How it works

The index is built by `agents/context.py` from the folded page each time a call is composed. The tools are reads of
the server, in `agents/tools.py`, and the tool loop is the same for every agent. The `told` record is written by the
driver, without a model; the archive prints it and the session report counts the jobs.

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Every job · its index | For the row worked on: every definition row in full (prose, symbols and, once signed, its Lean with the Mathlib names a page name hides; a pending definition labelled pending beside the signed one it replaces; `3-statements/definitions-and-assumptions.md`, `3-statements/page-history-and-review.md`); the notes that apply to the row (R-78), a note that names a result of an attached paper handing that result over in full (R-125); one line per other row (its identifier, its mark in brackets, its kind, the start of its prose, all of it for a call without the page tools (R-111), and a word for what stands behind it: signed, evidence, answered, a Mathlib gap, that it depends on this row); one line per readable paper (its identifier, title, authors, standing and numbered results); in the margin's reading order. | Ink and images, proofs, programs, conversations, forgotten rows, the syllabus row (R-146), an unsigned definition's Lean (a pending one excepted), the papers' text unless pulled. |
| Every job · the page tools | On a pull, what the tool returns (the table above), each reply cut by its kind with a marker and a handle where the call has `more` and `grep`, whole where it has not (R-111). | Nothing of the record; but no pull carries a mark, and the prover's compile turns, the Librarian's cascade and the Conjecturer have no tools (R-79). |
| An answer told to a model | The answer whole, an earlier one told to the next Ideas included (R-111); after it: for each row it or its objections name that has changed since, what it was and is (R-221). | Every other event since the answer. |
| Driver → the `told` record (no model) | Written at the end of every job: what R-80 lists. | Nothing: it is the record of what the job was given. |

## Requirements

### R-79 · Pull over feed: the page index and the page tools

A call to a model MUST NOT be given the page beyond its index: every definition, the notes for the row, one line per
other row and one line per readable paper (R-125). The index MUST list the rows in the page's reading order, the
margin's: the rows the mathematician ordered first, then by the top of their ink, never in the order in which they
were read. It MUST NOT hold ink or an image, a proof, a program, a conversation, a row the mathematician has
forgotten, the syllabus row (R-146), or the text of a section of the margin, which only the Chair writes and reads
(R-279 in `2-page/rows-and-margin.md`). Only the Chair is given the page's history (R-103).

A model that needs more MUST pull it itself, by tools that return one row's record, the rows of the board that mention
some words, the proof the kernel accepted (`page.proof`), and what a cut left out (`more`, `grep`). The tools MUST be
offered to the Genius, the Critic's readings and attacks, the Chair, the first turn of the Formaliser and of the
Experimenter, and the prover's briefing turn (all but `page.at_work`). Pulls MUST count against no other budget and MUST have a cap of their
own per job; the papers' tools count in a pool of their own. What is pulled is text to the model and MUST NOT carry a
mark into any event. A row's record MUST say in words what the kernel decided: a refuted row states that its signed
statement is false and shows the proof of the negation.

Where the model and its provider have tool calling, the tools MUST be offered through it (each tool's arguments as
JSON Schema, the calls handed back as data, each result a tool message), and the text protocol is the fallback for a
model without it; a call that could not be read MUST be said to the model as not run. A prompt MUST describe its tools
once, in the form that fits the call: a line naming them where they are given natively, the typed forms only where
calls are typed as text. A reply made only of tool calls MUST have every call run, in order, within the caps, and a
reply that is still only tool calls MUST NOT be shown as an answer: the model is asked once more for its answer in
words. The tool loop MUST NOT cut a reply of its own; a reply is cut only by R-111.

The Librarian's cascade, the Conjecturer and the prover's compile turns MUST NOT be offered any tool. The prover's
first turn, and its first after every restart from the proof file, is a briefing turn: it MAY look up Mathlib's names,
a row of the page and the page's papers, within a cap of its own, and then writes the file. The Formaliser's first
turn, for a statement and for a plan, MAY call `mathlib.search` and `mathlib.get`, at most as many times as the
prover's briefing turn. After every compile the prover MUST be given what `lean.try` gives besides the errors: the
output of `#check`, `#print` and `#eval`, the "Try this:" of `exact?`, `simp?` and `apply?`, and the goal at each
`sorry`. A file that compiles with such a lookup in it MUST NOT be certified as it stands (`4-proof/proof-search.md`).

### R-80 · Every job ends in a `told` record

Every job, a stopped, cancelled or failed one included, MUST end in a `told` event, the record of what it was told and
what it pulled: the identifiers of the rows indexed, the definitions and notes given, the first prompt in full, every
tool call with its arguments, the number of model calls, the cost, the seconds and how it ended. Each pull MUST record
how many characters the model read of it and the handle of the reply kept whole. The record MUST count every dollar
charged inside the job's calls, the estimate charged for a call a stop or a cancel cut included, MUST say how many
calls a stop cut, and MUST keep its money by purpose, the tag of each call (R-213, `6-runtime/money-and-storage.md`).
It MUST name where each of the job's calls went, whether the mathematician controls that machine, and the consent in force
(R-107, `7-platform/consent.md`), and the lessons (R-116) and papers (R-125) the job was given.

The record MUST be evidence: no second tap withdraws it, it ends no note, and it starts nothing. The margin MUST show
its summary behind the row, saying "cut" beside a pull that was read only in part, and the prompt only on a tap, since
the record travels with every push of the margin.

### R-111 · Everything a job reads is kept whole; every cut is marked and can be read past

Everything a job reads (a tool's reply, a program's output, a row's record, a proof) MUST be kept whole on the machine
where the workspace runs, as an output event of the page's log named by its hash. What a model reads of it MUST be cut
by one rule, one limit per kind of input (`config/budgets.toml`, `[view]`), chosen so that about 95% of recorded
outputs of the kind fit whole, and revisited from how often a model reads past a cut, which the page's report counts
(`agents/report.py`). The cut MUST follow the shape of
the text (a row's record by whole sections, the statement, the kernel's word, the breakdown and what the proof relies
on kept; a program's output by its start and its end; compiler output by its first errors and the count of the rest)
and MUST say how much it left out and name the handle by which `more` and `grep` read the rest. A cut of what a model reads or
writes MUST NOT be silent. A row that is `proved` or `refuted` MUST say which other rows its proof relies on, "no
other row" included.

An output is kept whole up to 16 MiB of characters, and the kept copy past that is cut and says so. The driver's socket
to the server MUST take the largest such output as one message; an event larger than the socket takes MUST be refused
by the driver before it is sent, so that its job fails alone: a message the socket refuses would close it, and end
every job of the page.

What a model writes MUST be stored whole: no field of an event a model's reply fills is cut, and a text longer than
what it becomes may hold (a row of typed ink, a lesson, a message) is refused and the model told, never cut. A cut of
what a model reads is allowed only in a call that has `more` and `grep`, and only with a marker that names the handle
they read; a call without them MUST be given the text whole, with one exception by method: Sage's Corrector is given
the first three compiler errors and the count of the rest, as the Sage paper does (App. B.2), since the later errors
mostly follow from the first. The prover MUST be given everything whole, in its briefing
and in every compile turn: it practically gets one look, and keeping what it is shown concise (the sheet, the toolkit)
is the planner's obligation, asked for in the planner's prompt. Brevity is asked for in a prompt, never enforced by a
cut. Before every model call, code checks the messages for a cut marker the call cannot read past and reports it
(`cut-unreadable` in the central log).

### R-221 · An answer told to a model says then and now for rows since changed

For example (illustrative), an earlier answer that leans on `c3` while `c3` was open, told to a model after `c3`
was refuted, carries the line "Since this was written: c3 was `open` and is now `refuted` (theorem `…`: a closed fact
of the page you may use by name)."

An answer told to a model MUST carry, for each row that it or the Critic's objections and suggestions on it name and
whose marks or signed statement differ from when the answer was written, or that is gone, what the row was and is; a
row now `proved` or `refuted` is given with its theorem's name. Such answers are:

- a plan's steps in a prover's route or a hidden step's words;
- the hidden steps to state or state again;
- a cheat sheet's step;
- the earlier answers told to Ideas.

Then is the page folded up to the answer's event, now the page as it stands, computed when the job is briefed; nothing
is kept for it.

## Not built / open

- R-80 requires every destination of a job's calls to be named; the search services (Loogle, the zbMATH mirror,
  LeanSearch) are not yet listed in a job's `told` record as destinations.
