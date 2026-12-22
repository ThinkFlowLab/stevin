---
title: "The Chair: the page's conversation"
order: 90
---
# The Chair: the page's conversation

A page holds rows, and every other agent sees one row and an index of the rest. A mathematician who is stuck needs
someone who has followed the whole page: what was tried, what keeps failing, what the workspace can do about it. The
Chair is that agent. It holds the page's conversation in a panel, is given the page's whole history on every turn,
knows how the workspace works, and can act: it writes rows it is asked to write, starts jobs as taps of its own and
works a request through until it is done. It never signs, and nothing it says or writes carries a mark.

## Design

**The panel** (R-102) is hidden by default and holds a thread that is part of the page's record. The mathematician
types in its text box, with Lean's input method (`2-page/typed-text-and-keys.md`), or speaks: the transcript goes to
the Chair as a message marked as spoken, uncondensed (`2-page/voice.md`).

<figure class="shot-taken"><img src="../figures/fig-16-chair-panel.webp" alt="Figure 16"><figcaption>Figure 16. The Chair's panel: the thread, a task's steps under a reply, proposals as taps, and the Critic on request. <i>Shown: Calculus page 1. The page was served without its kernel, sandbox or agents, so the status strip, where it shows, reads them as unreachable.</i></figcaption></figure>

**What it knows.** Every turn is given the page's timeline, the rows as they stand, the thread, what is at work now
(R-200, `6-runtime/concurrency.md`) and a text on how the workspace works (R-103, R-105). It pulls what else it needs
with the page tools (`5-agents/context.md`) and with tools of its own:

| Tool | What it does |
|---|---|
| `page.python` | Runs a program over a read-only copy of the page's records (the log with ink as boxes and the kept outputs, the page as it stands, the history uncapped, the central log's lines for the page, the agents' prompts, the workspace text), in the sandbox on a machine the mathematician controls. For questions nobody foresaw. Counted as a pull. |
| `page.costs` | Reads from the records what a row cost and why (R-213, `6-runtime/money-and-storage.md`); without a row, the page's money by row. Its content is in *Calls*. |
| `lessons.search` | Searches the kept lessons (R-116). |
| `settings.consent` | Puts a notice with a link to a component's check-mark in the conversation, when what was asked needs a component that is off, such as a web search; it turns nothing on (R-107, `7-platform/consent.md`). |
| `lean.try`, `mathlib.search`, `mathlib.get`, `mathlib.uses` | Lean as a scratchpad and Mathlib as a library; nothing tried this way is ever certified (`5-agents/lemma-retriever-and-lean-tools.md`). |

**What it does** (R-104, R-133). The Chair acts on what it is asked and advises after. It writes a row it is asked to
write, hints a row, and starts jobs as taps of its own; it does not wait for what it started, and follows up when
that work has ended. Its actions are tools inside its turn (`page.write`, `page.ask`, `page.hint`, `page.section`, `page.do`), and a
turn that has acted is a task, which goes on until its reply or Stop. Everything else that changes the page is a
proposal the mathematician taps. While it thinks, the turn streams with its counts, and Stop ends it (R-110). The
Critic reads a reply only on request (R-135). Asked, the Chair proposes lessons from what it had to do, in an
ordinary turn, which the mathematician keeps by a tap and the agents concerned are then given (R-116).

**The Chair elsewhere.**

- On a tutor page the Chair is the tutor (`5-agents/tutor.md`).
- The Chair writes the page's report on the `report` lane (`5-agents/report.md`).
- When two or more statements offer different replacements of one signed definition, the Chair speaks first, unasked,
  once for that set of offers (R-168, `3-statements/definitions-and-assumptions.md`); in an open review it is told the
  change as code reads it (`3-statements/page-history-and-review.md`).
- The Prove forecast is told to the Chair (`4-proof/forecast.md`).

## How it works

A turn is a job on the page's `chair` lane, one at a time; the message (`say`) and the answer (`chair`) are events.
The server computes the timeline from the log and passes the live count and a task's steps to the page without
logging them. A follow-up is a turn started by code. What landed on the page during a turn and that the Chair could
not have read is said under its reply by code, with no model call, and the Chair never says a job started except on
the driver's word (R-203, `6-runtime/concurrency.md`). The text on how the workspace works is `agents/workspace.md`;
the lessons are managed with `./stevinctl lessons` and the gear's Lessons tab.

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Chair · a turn | The page's timeline; the rows with their marks, flags and notes in force, and the margin's sections with the rows each holds; the thread, every turn whole (a stop's reason as context); the check-marks of the consent that are off; what is at work now; the text on how the workspace works, whole; its kept lessons. The page tools, `page.python`, `page.costs`, `lessons.search`, the Lean and Mathlib tools; the task tools (write, ask, hint, section, do) with the task's limits of steps, rows written and jobs started (none in a reviewed change), whose results come back as the next message with any message the mathematician sent meanwhile. Streamed. | Recorded: the reply, its proposals, the rows and jobs its tools started, its steps, a `told` record with the raw reply. The live count and the steps as they pass are never logged. Other agents' conversations and reasoning. |
| Chair · a section from an editing note | The note; the rows in the margin's order, each its identifier, kind and first words; the sections that stand, with the rows each holds (`prompts.SECTION_FROM_NOTE`). | Recorded: the section with the note it stands on, or the note not applied and why; a `told`. The page's history, the thread, the rows' records. |
| Chair · a follow-up | As a turn, with, in place of the mathematician's words and labelled as not from the mathematician, what came of each job the earlier reply started. | As a turn. |
| Chair → a row's cost (`page.costs`, no model) | From the records: every job on the row with its agent, verb, status, calls, the calls a stop cut, money and seconds, stopped and failed jobs included; the money by purpose; its proof searches; the first line of each Lean error with how many turns it came back, and the names near each name Lean did not find; each hidden step with its searches' ends and whether it ended by itself or a stop cut it, doing what; the failures recorded. Without a row, the page's money by row and what was spent on no row. | The jobs' prompts and replies, and the proxy's totals. |
| Critic · reading a Chair reply (on request) | The reply and the messages it answered; the reply's proposals as the page shows them; the rows as they stood when the Chair replied and as they are now; a fresh context on the Critic's model family; the page tools. | The Chair's reasoning and tool calls. Its verdict in the thread: agrees, objects or unsure. |
| Every agent → its kept lessons | The active lessons the mathematician kept about that agent, on every board, after its system prompt, as data with their kind, page and date; none to the prover's compile turns or the read-back, those kept about the prover to the planner; none when the setting is off. | Struck and retired lessons; another agent's lessons. |

The Chair's call for a choice of definitions is in `3-statements/definitions-and-assumptions.md`; its calls for the
report and on a tutor page are in `5-agents/report.md` and `5-agents/tutor.md`.

## Requirements

### R-102 · The Chair's conversation in a panel hidden by default

The page MUST offer a conversation with the Chair in a panel hidden by default, opened from the Chair's button on the
toolbar or by a pen or mouse drag from the edge opposite the margin. The panel lies over the paper, where a palm
rests: a finger MUST scroll the thread, and the panel MUST take a finger's tap on a proposal or a button only while
the pen is not near the glass (on it, or above it within 0.8 s; R-85); the buttons in its head and its text box take
a touch as any control does. The pen's drag MUST scroll the thread too, and sideways a table or a displayed formula
wider than the panel; the pen on a link, a row's link, a fold or a button is a tap. Opening the panel MUST put the
cursor in the text box only when it was opened by a mouse or a key; after the pen or a finger the box waits for a tap,
so that a tablet's on-screen keyboard does not cover the screen. A pen or mouse drag on the panel's inner edge MUST
set its width, kept per browser; a touch there does nothing. On a tutor page the panel holds the Chair's conversation
beside the lesson, and the lesson stands in the margin (R-283, R-284 in `5-agents/tutor.md`).

What the mathematician writes there (a `say`) and what the Chair or the Critic answers (a `chair`) MUST be events of
the page's log, folded into its thread, so that the thread survives a reload, reaches every browser and goes into the
archive; only the mathematician may say and only the agents may answer. A fixed question, "Where am I on this page,
what keeps failing, and what would get me unstuck?", MUST be one tap away, as the "?" button both on the toolbar and in the panel's head.
Rows named in a reply MUST be links to the rows, except inside a typeset formula, a fenced block of code and a link's
own text; in a code span a row is a link only when the span is that one row's identifier and nothing else.

### R-103 · Every turn is given the page's timeline

On every turn the Chair MUST be given the page's history as a timeline computed from the log by a pure function
(forgotten rows kept and marked, every job reduced to its agent, verb, outcome, seconds and cost, the oldest part
folded per row over a cap), the rows as they stand with their marks, flags and notes in force, the conversation (every
turn whole: no tool reads an older one, R-111), and the text on how the workspace works; it MAY pull rows with the page tools (R-79).

### R-104 · A turn is a job on the chair lane; what the Chair may do

A turn MUST be a job of its own on the page's `chair` lane, with no ceiling of money or time of its own (R-50, R-110),
and MUST end in a reply, a failure included, and a `told` record (R-80) that keeps the model's raw reply. A message
sent while a turn runs MUST stop it, unless the turn has acted and is a task (below), and the next turn answers every message since the last reply.

Asked to do something the agents can do, the Chair MUST do it rather than explain how. Asked to write something, it
MUST write it at once as the row asked for (a definition, claim, example, note or question): a row in the margin that
the server writes, stored before the write is acknowledged to the model, with nothing placed on the sheet. The sheet is
the mathematician's working space, and the margin is where a row is read; only a figure reaches the sheet (R-83); a question it writes (`page.ask`, for a request it
passes on) is answered by the agents as any question is. A question it writes in answer to a message of the
mathematician's is the mathematician's own request: the server MUST write beside its row a request to answer it, marked
as the Chair's, so that the Librarian may look outside for it as for a tap (R-65). It MUST act only on what it is asked, put a mere description nowhere until told how it should be written, and
never add a goal. It MAY hint a row with a note that every later job on that row is shown (R-185,
`2-page/rows-and-margin.md`). Asked to group rows, it MUST write the section itself (`page.section`), naming the rows
and writing only the text between them, and MUST NOT write one unasked (R-279, R-280 in `2-page/rows-and-margin.md`);
ordering the whole margin stays a proposal the mathematician taps. An editing note the Conjecturer read is acted on
at once: the Chair writes its section in one call, on the page's lane `section`, or says why it cannot (R-282). It MAY start a job on a row (Ideas, Literature, Test examples, Attack, Formalise, whose
statement waits for the signature; Prove only as R-133 allows; the report as R-139 says) as a tap marked as its own;
such a tap MUST NOT stop a job the mathematician started (R-76) and MUST NOT be made on a row that a running job is
producing. When that work has ended it MUST check the outcome against what was asked and say so in the thread, with
how to get it without the Chair next time.

What the Chair does MUST be tools inside its turn, each returning its outcome to the model at once, a refusal in terms
the model can repair ("q1 is a question; write it as a claim first") and never shown to the mathematician. A turn that
has acted is a task, which MUST go on until its reply, Stop, or a cancel at the hold (R-108), under limits of shape
only (writes, jobs, steps). A message sent during a task MUST NOT stop it and goes in at its next step, the reply
answering both. A task's steps MUST show under the turn's bubble, one line each, and stay with its reply. Stop MUST
end the task and the jobs it started, as a second tap would. A task that formalises reads the read-back against what
was meant, hints and formalises again at most three times, and MUST end at the statement with a way to it: the
signature is the mathematician's. An offer MUST be a proposal that starts the task when tapped, never an action.
Beside the page tools the Chair MUST have `page.python`: a program over a read-only copy of the page's records,
counted as a pull.

Everything else that changes the page MUST be a proposal the mathematician taps (R-31): forget a row, write a row in
its words through the adopt path, order the rows; and a research task, which the tap starts as the mathematician's
own request (R-65, R-277 in `5-agents/librarian.md`). A proposal
that replaces a row stands beside it. The tap is the mathematician's event, naming the reply and the proposal, and a
proposal is taken once.

The Chair MUST NOT sign, answer a reading question, or set or carry a mark. Whatever it could not do MUST be said in
the mathematician's terms ("I could not propose that row: d1 is not on the page"), never as the workspace's
internals, and never as "On it" when nothing started. A turn or a Critic reading cancelled at a hold ends in a
cancelled event; the next message takes the cancelled ones along, and the Critic is offered again.

The Critic MUST read a Chair reply when the mathematician asks, by its choice under the reply or in words, in a fresh
context on the Critic's model, its verdict a reply in the thread; nothing goes to the Critic unasked (R-135).

On a tutor page the Chair asks what the mathematician knows and sets exercises: "never add a goal" holds there for
goals, not for the tutor's own questions and exercises. A tutor's derived result is proved by a job that code starts
after the reply (R-153), not by the Chair.

### R-105 · The Chair explains how the workspace works, from a text a test keeps in step with the code

The Chair MUST be able to explain how the workspace works, from a text it is given whole on every turn, and a test
MUST fail when a tool, a verb, a kind of row, a mark or a component of consent of the code is not named in that
text. Asked whether the
mathematician is using the workspace wrongly, and on the fixed question, it MUST say whether the fault lies in the
use, in the workspace's behaviour or in the mathematics; where the text does not say, it MUST say that it does not
know. Asked what a row cost or why, it reads the records (`page.costs`) and names a cause only where they show it.
Asked to change a row, the Chair MUST say in the workspace's terms what it does: a row is replaced, never edited; a
note steers every later job on the rows it names; Re-formalize changes a statement in place. Asked for what its own
tools cannot do, it MUST say where in the workspace it can be done, not only that it cannot.

### R-110 · The turn streams with live counts; Stop ends it at once

The Chair's turn MUST stream, and the page MUST show its tokens read, thought and written and its money while it runs,
about twice a second, from a count the server passes on and never logs. A Stop MUST end the turn at once, closing the
stream; the panel MUST then ask why, with four choices ("It took too long", "You misunderstood me", "I said it
wrongly", "Not what I need now") or the mathematician's own words, and the reason MUST go to
the next turn as context, starting none itself.

### R-116 · Lessons the Chair proposes and the mathematician keeps

When the mathematician asks (the ⚡ button in the Chair's panel, which sends "(learn from this)" as a message, or in
words), the Chair MUST propose lessons from what it had to do, in an ordinary turn whose prompt carries the passage on
lessons; there is no separate call for it. Each lesson is a one-line summary and a body, whose shortcoming it is
(an agent, the Formaliser's prover apart from the Formaliser, or the workspace), its kind (a workaround, a dead end, a bug), the events it rests on, and whether it quotes the mathematician's mathematics, which
the offer MUST show. A lesson MUST be kept only by the mathematician's tap, into one store for the installation, on
every board, with the mathematician's data and never in the repository, append-only, naming the revision of the code (its git commit) it was made under.
The Chair MUST be able to search the kept lessons; the agent a lesson is about MUST be given its active lessons,
after its system prompt, as data, unless the mathematician turned that off in the gear, except the prover's compile
turns and the read-back, which never get any, the lessons about the prover being given to the planner when it plans
a stopped search (R-115); every job's `told` record MUST name the lessons it was given. The
mathematician MUST be able to list, strike and bring back lessons; a lesson that a change of the code makes
needless is retired by that change, naming its commit.

### R-133 · The Chair may start Prove on a signed statement, and follows up instead of waiting

The Chair MAY start Prove on a row whose current statement the mathematician signed; it never signs, and never starts
Prove on a statement nobody signed. The Chair MUST NOT wait on a job it started: it replies once the work is handed
over, and when that work has ended, or after a set time as the work then stands, a follow-up turn starts by itself,
reporting what came of it as fully as the request asked and doing the next step of the request. What a row holds is
read there: a follow-up MUST NOT restate or rewrite a research task's report or the Genius's answer to a question row
in the conversation; it says once that it is ready, names its row and gives at most its bottom line. A research task
started by the mathematician's tap on a Chair reply's proposal MUST be followed up in the same way when it ends,
whatever else runs on its row.

### R-135 · The Critic's reading of a Chair reply sees its proposals; Replace replaces

The Critic's reading of a Chair reply MUST be given the reply's proposals as the page shows them, and the rows as they
stood when the Chair replied as well as now. A proposal that replaces a row MUST forget that row when it is adopted,
and the undo of the adoption MUST bring it back.

## Not built / open

- **Spoken replies.** The Chair writes; text to speech is not built (R-16, `2-page/voice.md`).
- **Skills.** The tutor's is the only skill; the Chair cannot turn a skill on itself.
- **A known limit.** A row the Chair writes in its own words can misstate what the mathematician meant; the read-back
  is where the mathematician sees that, before signing.
