---
title: The eight agents and how they collaborate
order: 10
---
# The eight agents and how they collaborate

Stevin divides the work of a research partner among eight agents. Each has one part of the work, one place on the page
where it replies, and at most one mark its work may lead to. None of them can set a mark: marks are computed by the
server from the record (`3-statements/marks.md`, `8-invariants/invariant-1.md`). This module is the orientation: the
agents, the kinds of work ("lanes") the page's driver runs, the rules every call between agents obeys, and Figure 9.
It has no requirements of its own; the modules it points at hold them.

## Design

### The agents

| Agent | Its work | Marks its work may lead to | Specified in |
|---|---|---|---|
| Conjecturer | Reads a lassoed region's image into its reading, which is the record, and sorts it into rows. | `open` only. | `2-page/regions-and-reading.md` |
| Formaliser | Prose to a Lean statement with its read-back; after the signature drives the proof search. Its calls go to models in four roles (*The Formaliser's roles*, below). | `proved`, through the kernel only. | `3-statements/sign-off.md`, part `4-proof/` |
| Lemma retriever | Finds declarations of the pinned Mathlib; after every signature tries once to close the statement with one of its theorems. Works inside a formal job only. | None of its own; what it closed is `proved` by the kernel's certificate. | `5-agents/lemma-retriever-and-lean-tools.md` |
| Librarian | Verbatim passages with locators, never unasked; reads the papers attached to a page. | `known` only, on a row the server writes. | `5-agents/librarian.md`, `5-agents/papers.md` |
| Experimenter | Programs in the sandbox: examples, counterexamples re-checked by a second program, plots as ink. | None. A counterexample goes to the kernel; a figure carries no mark. | `5-agents/experimenter-and-figures.md` |
| Critic | The breakdown behind every `proved`; every second reading, on another model family; Attack. | It may withhold a mark, never grant one. | `5-agents/critic-and-attack.md` |
| Genius | Answers every question, quick and then thorough, its steps labelled derived, remembered or assumed (a definition: defined); diagrams; Hints. | None. An adopted step is a claim the server writes, `open` until the workspace decides otherwise. | `5-agents/genius.md` |
| Chair | The page's conversation, with the page's whole history; acts on what it is asked; writes the report; on a tutor page is the tutor. | None. It never signs and carries no mark. | `5-agents/chair.md`, `5-agents/tutor.md`, `5-agents/report.md` |

The agents reply only through elements of the page: rows, marks, small print, tap choices and the Chair's
thread. Nothing is spoken, and a result that arrives while the mathematician works stays in the margin. A question
whose answers form a fixed set is always a tap choice (R-31, `2-page/rows-and-margin.md`).

### The Formaliser's roles

The Formaliser is one agent whose calls go to models in four roles. A role is a kind of call that the configuration
names (`[agents.<role>]` in `config/endpoints.toml`, `6-runtime/models.md`): its endpoint, its model and its
reasoning, its own or those of the role it falls back to. No role is an agent. The prover, the planner and Sage are
the Formaliser at work: they have its rights on the page and no others, and a rule stated for an agent or for the
agents holds for each of them, unless the rule names the role.

| Role | Its calls | Its model | The tags of its calls |
|---|---|---|---|
| the Formaliser's own, `formaliser` | The trivial step before the statement call (R-293); the statement call for a claim or a worked example, for a definition row, for an assumption row, and for a row with its conditions (`3-statements/sign-off.md`, `3-statements/definitions-and-assumptions.md`, `4-proof/proof-plans.md`); the hidden steps of a row, and a refuted hidden step stated again (`4-proof/hidden-step-trees.md`); every read-back (R-11). | The page's Agents model. | `formaliser`; `formaliser.trivial` for the trivial step; `formaliser.tree` for hidden steps; `readback` for a read-back. |
| Sage, `sage` | The stages that write a statement in place of the statement call when the gear puts Sage in force: Distiller, Preprocessor, Formalizer, Formatter, Rater, Corrector (R-134). The read-back stays the Formaliser's own. | The page's Agents model, at Sage's own endpoint, else the Formaliser's. | `sage.distiller`, `sage.preprocessor`, `sage.formalizer`, `sage.formatter`, `sage.rater`, `sage.corrector`. |
| the prover, `prover` | A proof search's turns, the briefing turn and the compile turns: of a row, a hidden step, a lemma, a negation, and a proof written again on the kernel's toolchain (`4-proof/proof-search.md`, R-220); the Mathlib coverage lookup on a stated step (R-216). | The page's Prover model when one is set, else the Agents model (R-196), at the Formaliser's endpoint unless the configuration gives the prover its own. | `prover`; `coverage` for the lookup. |
| the planner, `planner` | The plan of a stopped search into lemmas (R-115); a proof adapted to a restatement (R-206); and, only when the prover runs on another model, the cheat sheet for a step and the plan's toolkit (R-196, R-197), which the configuration names `sheet` and `toolkit`, each the planner at a reasoning effort of its own. | The page's Agents model: the planner's own endpoint, else the Chair's, else the Genius's (R-196). | `planner`; `planner.adapt`; `planner.sheet`; `planner.toolkit`. |

**The statement stage** is the Formaliser's statement call or Sage's stages, whichever the gear puts in force
(R-134). Where the gear and R-134 name a pipeline "the Formaliser", they mean the statement
call.

The names in code font are the code's. A role's name is its table in the configuration and the name of its model
client; every call carries a tag, which says what the call is for. The ledger and a job's `told` record keep calls,
tokens, money and seconds by tag (R-213, `6-runtime/money-and-storage.md`), and a reasoning kept from a call is
headed by the role and the tag
(`agent prover · prover`): where those records say `prover`, `planner` or `sage`, they name the Formaliser's call in
that role. The lessons kept about the prover are a subject of their own, apart from the Formaliser's (R-116,
`5-agents/chair.md`).

A *Calls* table names such a call by its agent and, in brackets, its role: "Formaliser (prover) → a node of the
tree". "Formaliser → …" without a role is a call in the Formaliser's own role, and "Formaliser (statement stage) → …"
is the statement call or Sage's stages.

### The lanes and what starts each

The driver, one process per page, takes every trigger as a background job of its own. A lane is a kind of work: one
job per row and lane at a time, rows concurrently, a second tap on a running verb stopping that job and nothing else
(R-48, R-76, `6-runtime/jobs-waits-and-failures.md`).

| Lane | What starts a job on it | Who works it |
|---|---|---|
| reading (not a lane: the region being read, R-36) | Every lasso, at once. | Conjecturer. |
| librarian | Only a tap: Literature, on a row of any kind. | Librarian, with the Critic's second reading. |
| genius | Every new question, unasked and at once; Ideas and Try harder; Redraw on a diagram row, by whoever drew it. | Genius, calling the Librarian, the Experimenter, the Lemma retriever and the Critic, and trying Lean (R-60). |
| formal | Formalise, Re-formalize, Prove on claims, examples, definitions and assumptions; a signature resumes it. | Lemma retriever, Formaliser, the Formaliser's prover, then the Critic's breakdown. |
| experimenter | Test examples, Check my example, More examples, on any row. | Experimenter. |
| critic | Only a tap: Attack, on a claim or an example; a lane of its own, so that an attack never waits behind Ideas. | Critic, with the Experimenter's re-check. |
| chair | A message in the Chair's panel, typed or spoken, or its fixed question; a follow-up when work the Chair started has ended; competing offers to replace a signed definition. One turn at a time. | Chair; the Critic on request. |
| section | Every editing note, at once and unasked (R-282 in `2-page/rows-and-margin.md`). | Chair, one call. |
| papers | A paper attached to the page. | The model in the role `reader` reads each page (R-122); code outlines and identifies it (`5-agents/papers.md`). |
| report | The Report button, or the Chair when asked for a report. | Chair, then the Critic. |
| exercise | On a tutor page: Check answer on an exercise; and, started by code, the verification of each derived result a tutor reply states. | The Formaliser's statement stage, the Formaliser's prover, the Critic. |
| review | Revise on a page with a pending change of a signed definition; started by code when the review opens. | Formaliser, the kernel, the Critic (`3-statements/page-history-and-review.md`). |

Outside a job the mathematician started, an agent looks nothing up outside the mathematician's machines; a search, a
download or a model call leaves only under the consent of its component (`7-platform/consent.md`).

### The rules of collaboration

1. **Agents touch the page only by appending events.** The driver is a WebSocket client of the server, as the browser
   is, and the server refuses any event that carries a mark. The server itself writes the rows that must not rest on
   an agent's word: the frozen challenge of a signed statement, the claim an adopted step becomes, the row for what
   the Librarian found with the server's own copy of the citation, a row the Chair was asked to write, and the
   `diagram` row of an agent's figure.
2. **Agents reach models only through the metering proxy** (`6-runtime/money-and-storage.md`, `6-runtime/models.md`),
   **the kernel only over HTTP** at one configured endpoint (`3-statements/certificate-and-kernel.md`), and an outside
   service only through the egress gateway (`7-platform/egress-and-search-services.md`), a web search being a model
   call through the proxy (R-165); programs a model wrote run
   only in the sandbox (`7-platform/confinement.md`).
3. **No two agents share a conversation.** Every call from one agent's job to another is a new conversation composed
   in code from the page's folded record and what the calling job holds; an agent never receives another's
   conversation, reasoning or tool calls. The loops that keep a conversation over several turns (the Formaliser's
   attempts at a statement, the proof search, the Experimenter's program, the Genius's draft and its revisions, a
   Chair task, a section of the report) each begin fresh.
4. **No call is given the whole page.** Every call gets the page index and pulls the rest (`5-agents/context.md`).
   What is deliberately not told to a call is part of its specification: each module lists its own calls in a "Calls"
   table (*what it is told*, *what it is not told*). Limits in characters there are the implementation's and not normative; what a call is not
   told is.
5. **The Critic's verifying calls run on another model family** than the model whose output they read, in a fresh
   context (R-57, `5-agents/critic-and-attack.md`); choosing the page's models from one family is warned about, not
   refused (`6-runtime/models.md`).
6. **Gates are code, not prompts.** Whatever must hold of a model's output (a statement's shape, a quote being
   verbatim, a counterexample being confirmed, a report's facts) is checked in code or by the kernel before anything
   rests on it.

<figure>
<a href="../figures/agents-collaboration.svg"><img src="../figures/agents-collaboration.svg" alt="How the agents collaborate, as built"></a>
<figcaption>Figure 9. How the agents collaborate, as built. Top row: the mathematician's page with its
taps; the server, which keeps the page's record, folds it, alone computes marks and writes the rows of its own; speech
to text; and the metering proxy with the daily limit and the hold. The band below: the driver, the reading of a region and the ten lanes,
each with what starts it. Middle: the eight agents, each with its model setting, the events it appends and the mark its
work may lead to (the letters in a box's corner name the lanes it works in), the mark rules, and the page tools.
Solid arrows are calls from one agent's job to another agent or to a service, numbered per lane; dashed arrows are
what comes back, or a path taken only when it is allowed or available. Below the agents: the services where the
workspace runs (the Mathlib index, the kernel service, the named theorems and the shelf, the sandbox), the search
services on a machine the mathematician controls (Loogle, LeanSearch, the zbMATH mirror), and the egress gateway, the only
way outside. At the bottom: the numbered messages of every lane, in the order of events within it. Every model call
goes through the metering proxy, which is not drawn as arrows. The drawing is generated by
<code>doc/agents-collaboration.py</code>; where it and the modules of this part differ, the modules hold.</figcaption>
</figure>

## How it works

The server starts a page's driver at the first lasso or tap and stops it when idle. The driver decides in code which
lane a trigger belongs to and runs the job; a job's calls to other agents are function calls inside the driver that
compose a new prompt. Every job ends in a `told` record (R-80), a job a restart cut off ends on the row's warning sign
(`6-runtime/jobs-waits-and-failures.md`), and every job and the Chair are told what is running (R-200,
`6-runtime/concurrency.md`).

Figure 9 is regenerated with `uv run python doc/agents-collaboration.py` whenever a call is added,
removed or changes its caller, and rendered once to check its labels.

## Not built

- **Discussion mode and spoken replies.** A second mode in which the agents also answer in speech and reply without
  waiting for a tap, entered by holding the talk button and left after a set number of seconds of silence (R-16,
  `2-page/voice.md`). The talk button records for the Chair, and every agent writes.
- **Skills other than the tutor's.** The Chair's tutor skill (`agents/skills/tutor.md`) is the only skill; a general
  mechanism for turning skills on is not built.
