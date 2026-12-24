---
title: Rows, their kinds, notes and verbs
order: 60
---
# Rows, their kinds, notes and verbs

Everything the agents read from the ink, and everything they answer, stands in the margin as rows. A row has an
identifier that a person can write in ink and a model can be told to use, a kind that decides what can be done with
it, and verbs that start work on it. This module specifies the identifiers, the kinds and the rules in code that
settle them, which rows are formalised, notes as the mathematician's instruction to the agents, the verbs, and how a
row is forgotten, brought back, reordered and brought up to date.

## Design

A row's identifier is a letter for its kind and a number (R-77): `c3` is the third claim, `d1` the first definition,
`p1/c3` a row of another page of the board. The kind decides what happens to a row, so each kind has a definition,
which is told to the Conjecturer; where a rule in code can see it, the rule settles the kind whatever the model
called it (R-45). Rows of kinds other than claim are headed by an icon in place of the open box (R-82 in
`2-page/regions-and-reading.md`).

| Letter | Kind | What it is | Icon |
|---|---|---|---|
| `c` | claim | A statement asserted to be true. | the open box, or its mark |
| `d` | definition | A sentence that introduces or names a notion, or gives an object a value, and asserts nothing to be proved ("Define …", "take A = …"). | `def` |
| `a` | assumption | A setup that fixes objects and assumes something of them, names no notion and gives no object a value ("Let a, b ∈ ℕ with a, b > 0", "Let p be a prime with p > 5", "Assume f is continuous"). It never shows the open box, since nothing about it is to be proved. | `hyp` |
| `q` | question | Ink that asks for an answer. | `?` |
| `e` | example | A worked example. | `e.g` |
| `n` | note | Ink addressed to the agents (R-78). | a notepad |
| `f` | diagram (a figure) | A drawing: a sketch in the mathematician's hand or a figure an agent drew (`5-agents/experimenter-and-figures.md`). | a set square |
| `o` | other | Ink that is none of these. | |
| `x` | computation | A kind that is withdrawn; rows written with it keep it and their letter. | |
| `m` | report | A research task's report (R-288): a row the fold makes from the task's record, with no ink. | a page |

A tutor page has two further kinds of row, the syllabus and the exercise (`5-agents/tutor.md`). An exercise's detail
shows the answer, the Lean, the Critic's comparison step by step and, on an exercise that asks for an object, the
remarks of a fuller answer after it in a fold, shut, "For a fuller answer" (R-286).

The verbs on a row depend on its kind (R-31):

| Kind | Verbs |
|---|---|
| claim, example | Formalise, Prove, Test examples, Attack (`3-statements/sign-off.md`, `4-proof/proof-search.md`, `5-agents/experimenter-and-figures.md`, `5-agents/critic-and-attack.md`) |
| definition, assumption | Formalise; never Prove |
| question | none for answering: the Genius answers it unasked (`5-agents/genius.md`) |
| diagram | Redraw |
| note | none |
| report | Research again, on the row it was asked on (R-288); not Ideas nor Literature |
| every row | Ideas (`5-agents/genius.md`) and Literature (`5-agents/librarian.md`); a row the server wrote from the literature does not offer to be looked up again |

The margin reads as a paper (R-278). Folded, a row is one line: its mark or kind, its identifier, its first words, and
one short phrase on where it stands (`proved`, "signed", "awaits signature", "ideas", "known · preprint"). Only a row
at work shows more: what runs, for how long, what it has cost so far, and Stop. Unfolded, a row is a section one reads,
set in the formulas' serif face, its parts in a fixed order, the answer right after the statement. Every part but the
verbs and the record opens with one kind of heading, a line in small capitals under a rule with whose it is at its right
("PROOF · checked by Lean · explained by the Critic", "IDEAS · Genius", "EVIDENCE · Experimenter · not a proof"), and an
agent's text under it is set apart by a rule at its left, so that a heading inside that text never reads as the next
part's:

1. the verbs, the ones done ticked, and under them, once, what Prove waits for ("Prove is available once the statement
   below is signed");
2. the statement: before the signature, what the Lean statement says, the Lean definitions explained (the
   definitions audit), the Lean, Sign; how it was stated (a preamble with nothing to read, who wrote it, in how many
   rounds, at what temperature) in a fold; folded once signed ("The Lean statement, signed by …"), the read-back, the Lean definitions explained and the
   Lean as signed;
3. the proof: while the row is neither proved nor refuted, headed "Not proved yet", the Formaliser's work, task by task
   (R-291), the Mathlib declarations related to the statement in its formalisation's stage ("Related in Mathlib", one
   name a line, each a link to its page in the Mathlib documentation), and nowhere else; once proved, the Critic's
   breakdown as text, ended by ∎; folded, the certificate with the Lean and the hidden steps as a tree of folds. Only on
   a claim or an example: a definition, an assumption, a question, a note and a figure have no such part;
4. the Genius's answer: its text, its steps right under it, then the remarks on it (R-175 in `5-agents/genius.md`);
   while a job of the Genius's runs, its stages under its draft, folded at the part's end once its checked
   answer is in (R-294). Once
   the row is proved or refuted, and on a row with no proof of its own, what only bears on a proof to come is left out:
   the proof cost estimate, the plan's line, the Critic's easier routes;
5. the evidence: the Experimenter's latest run as text, the runs folded, each with its program and output; the
   Critic's attack;
6. the sources: the passage a `known` row rests on; what Literature found and searched; the report of each research
   task on the row, named as its own row (R-288);
7. the record, folded last: where the row came from in one line ("a step of the Genius's answer to c2", "found for
   c6"), the row's small print (what evidence stands behind it, why a job ended), the certificate check's steps with
   their verdicts in a fold of their own ("Certificate check: 6 of 6 steps passed"), what each job
   was told, its calls, seconds and money, each prompt in a fold (`6-runtime/jobs-waits-and-failures.md`; R-213 in
   `6-runtime/money-and-storage.md`).

A button puts something in action; what only shows (a prompt, a program and its output, a Lean file, a certificate)
is a fold that opens in place. Every row has a bin and a drag handle (R-39, R-40, R-106); a note of the
mathematician's stands right after the row it is about (R-78).

A page starts flat: its rows in the page's order. Rows are grouped into **sections** only when the mathematician asks
for it, in the Chair's conversation or in an editing note, a note written in ink and lassoed like any other that says
how the rows are to be arranged; there is no button for it (R-279, R-282). The Chair writes a section: a title, the rows it
holds in their order, and its own text between them. The text names its rows, and code sets in each row's own
statement and mark, so no model's paraphrase stands beside a mark and the text stays right when a row's record
changes. Folded, a section is its heading; unfolded, it reads as a page of a paper, each row in it whole and still
unfolding to its parts. A row stands in one section at most (R-280); the rows no section holds stand after the
sections, under "Not placed in a section", and only they are ordered by a drag. A section is removed by its button
with its rows kept, which ctrl+z undoes (R-281). The section's text is told to no other agent
(`5-agents/context.md`). A changed signed definition or assumption has rules of
its own (`3-statements/page-history-and-review.md`).

## Requirements

### R-31 · Fixed-answer questions are tap choices; verbs depend on the kind

A question with a fixed set of answers (yes or no, one of a few readings) MUST be put as a tap choice on the row or in the margin,
never as text to type or as speech. The verbs on a margin row MUST depend on the kind of ink, and a
verb MUST NOT be offered unless something acts on it. A wrong reading has no verb: it is corrected in the ink and
lassoed again. A second tap on a running verb stops it (R-76 in `6-runtime/jobs-waits-and-failures.md`). The verbs
MUST stand first in a row's unfolded section, a verb already tapped ticked (R-278).

### R-39 · Every row carries a bin; forgetting is a tombstone

Every row in the margin MUST carry a bin, at its right. Forgetting a row MUST remove it and every record naming it
from the fold, as a tombstone in the log; lassoing the same ink again writes it again. Forgetting the last row of a
region MUST forget the region and its reading; and any job running on a forgotten row MUST stop.

### R-40 · Rows are reorderable and the order is part of the record

The rows of the margin MUST be reorderable by the mathematician, by a drag handle, a strip the row's full height
along its left edge, and the order MUST be part of the record, shared by every browser on the page; reordering is
undone like ink (R-33 in `2-page/canvas-and-ink.md`). The handle and the bin stay where they are when the margin is
on the right for a left hand. The rows not ordered by a drag follow the top of their ink, and a row with no ink
(R-9) follows them in the order it was written. A note that stands right after its row (R-78) MUST move with that row
and MUST NOT carry a handle of its own, and a dragged row MUST NOT be dropped between a row and its notes.
On a page with sections, only the rows no section holds MUST carry a handle; a drag orders them among themselves,
and the rows a section holds keep their places in the page's order (R-280).

### R-45 · Which rows are formalised, and the kinds settled by rules in code

Claims and worked examples MUST be formalised as statements and may be proved (`3-statements/sign-off.md`).
Definition rows and assumption rows MUST be formalised on their own rows, read back and signed (R-155, R-170), and
MUST NOT offer Prove; every statement of the page that uses them is put together from their signed Lean by code
(`3-statements/definitions-and-assumptions.md`, R-184). Questions, notes, diagrams and other rows are not formalised
and MUST NOT offer Formalise or Prove.

The kind of a row MUST be settled by rules in code, whatever kind the Conjecturer gave it. The rules are tried in
this order, and the first that matches decides:

1. a request for a figure ("Draw …", "Sketch …", "Plot …", "Illustrate …", "Make a diagram of …") MUST be a question,
   a note included, unless it is a note that names a figure row or is lassoed with a drawing (R-78); "Sketch of proof"
   and a random draw ("Draw two cards at random") are not requests for a figure;
2. a sentence that opens with a directive asking for an answer ("Find …", "Solve …", "Compute …", "Determine …",
   "Evaluate …", "Classify …") MUST be a question, beside "Prove that" too;
3. "Prove that X" and "Show that X" MUST be a claim and MUST NOT be a question;
4. a sentence that introduces, fixes or names objects or assumes something about them and asserts nothing to be
   proved ("Let …", "Assume …", "Suppose …", "Fix …", "Define …", "take A = …") MUST be a definition or an
   assumption: an assumption when it names no notion and gives no object a value, a definition otherwise (R-170).

Besides these, only what "For example", "Example" or "E.g." leads in MAY be an example, and no new row has the kind
computation (`x`, withdrawn): a computation is a claim, and so can be formalised and refuted.

### R-77 · Every row has an identifier

Every row MUST have an identifier, a letter for its kind and a number, computed by the server's fold from the page's
log and by nothing else: one counter per kind per page over every row ever written, so that a number is never reused,
a forgotten row keeps its number, a re-fold gives the same identifiers, and nothing a browser or an agent sends can
set one. Every place that names a row (the margin, a row's detail, the archive, the session report, every prompt to a
model) MUST use it, as the mathematician does in ink, and a row of another page MUST be named with its page.

### R-78 · Note rows: the mathematician's instruction to the agents

A row of kind note is the mathematician's instruction to the agents ("use induction on n", "this is c3 with p = 2",
"see d1 on page 1", "ignore the earlier answer"), written in ink and lassoed, on its own or with a claim. It MUST be
attached to the rows it is about by a rule in code, never by a model (the rows it names by identifier, in its text
outside formulas, else the other rows of its lasso, else the whole page), MUST be shown to every job on those rows at
the job's start, as the mathematician's note (`5-agents/context.md`), and MUST NOT offer a verb, start a job, set a
mark or unlock anything a gate refuses: it is a proposal like a model's. An editing note is the one exception to
"start a job": its section is written at once (R-282). A job MUST NOT wait on a note; one written
while a job runs is seen by the next job. The row shows a grey square in place of a mark, the text, and the rows it
applies to. Unless it is an editing note (R-282), it MUST stand right after the first row it names, and three or more notes after one row MUST fold into one
line that names the row and how many notes there are; a note about the whole page, or about a row not in the margin,
stands where its ink puts it.

A note asks for nothing. Ink that asks for an answer (a question mark, how, why, what, propose, suggest, reformulate)
MUST be a question, settled by a rule in code whatever the model called it, even when it names a row, and the rows it
names MUST be what it depends on. A request for a figure MUST NOT be a note, since a note starts no job, unless it
says how to change a figure already drawn (it names the figure row, or is lassoed with the drawing), where it steers
that figure's Redraw (R-84 in `5-agents/experimenter-and-figures.md`); otherwise it is a question (R-45).

### R-106 · Unforget; outdated work says so; Bring up to date

A forgotten row MUST come back, with every record behind it, on an unforget, the undo of a forget; the last of a row's
forgets and unforgets decides. A row whose statement was written with a definition that has since been forgotten, or
replaced by an adopted row, MUST say so ("written with d1, forgotten since"), from the told record of the job that
wrote the statement; this is not a mark, and the statement, signed or not, does not change. The same holds for every
answer of the Genius, attack of the Critic and test of the Experimenter on a row: one written with a definition that
has since been forgotten, replaced by an adopted row, or with definitions that now stand in another order, MUST be
shown as outdated, folded under a line that says what changed, until its verb is tapped again; the row MUST offer one
tap, Bring up to date, that asks every such verb again, and MUST say when a Re-formalize since ended without a
statement. A request MUST count as done once its job has left its told record, whatever it produced.

### R-185 · A Chair note about rows is shown in their detail

A note the Chair writes about rows MUST be shown in their detail, with the statement (R-278), where it can be
forgotten, and has no ink on the sheet; a note the mathematician writes in ink stays a row.

### R-279 · A section is written by the Chair when the mathematician asks, its rows set in by code

A section MUST be written only when the mathematician asks for it, never on the Chair's own initiative. It MUST be a
title, the rows it holds in their order, and the Chair's text between them, which names rows and does not restate
them; the page MUST show each row of a section with its own statement and mark, set in by code from the fold, so that
no model's words stand in a row's place or beside its mark. A section written again in the place of another MUST keep
its identifier (s1, s2, …). Unfolded, a section MUST read as text, each of its rows whole and still unfolding to its
parts (R-278); folded, it MUST be its heading.

### R-280 · A row stands in one section; the unplaced rows stand after the sections

A row MUST stand in one section at most. A section that would take a row another section holds MUST be refused when
it is written, with the reason, unless it is written in that section's place: the page as it stands at the write
decides (invariant 9). A note, a syllabus and an exercise MUST NOT be held by a section: a note stands after the row it
is about (R-78). A new row, and every row no section holds, MUST stand unplaced, after the sections, one line each; only
the unplaced rows MUST be ordered by a drag, which MUST leave the rows a section holds where they stood in the page's
order. A tutor page's sections are its syllabus's (`5-agents/tutor.md`).

### R-281 · A section is removed with its rows kept, and undone like ink

A section MUST carry one button that removes it and keeps its rows, which then stand unplaced: a bin on its heading
line, as a row's bin, whose words are "Remove the section, keep its rows"; ctrl+z MUST bring it
back, unless one of its rows has been placed in another section since, which refuses the return with the reason. A
row of a section that is forgotten MUST be taken out of it by code, and the section MUST say so; no model writes the
section again for it, and a section whose rows are all forgotten no longer stands.

### R-282 · An editing note is acted on at once and stands as a rule

A note that says how the rows are to be arranged (grouped into a section with a title, or put in an order) is an
editing note: a note with that property, read as such by the Conjecturer, keeping the note's ink, identifier and the
rows it names. It MUST be acted on at once, as a question is answered at once, without a tap and without the Chair
deciding whether to: the Chair writes the section it asks for in one call, and the wait shows on the note. The section
MUST stand on the note: it keeps the rows and the order it was written with until the note is forgotten or all its
ink erased, which removes it and leaves its rows unplaced; a row written later is not placed by an older note. A note
whose section would take a row another section holds, that names a row this page does not have, or that asks for
nothing the Chair can write as a section, MUST NOT be applied, and MUST say why on its row with the warning sign, judged
once, when it is read; a row it names that is missing is said by name, never left out in silence, and a note that names
the very section that holds the row is told that a second note does not change a section, not to remove it; it stands among the
unplaced rows until it is forgotten or its ink erased. On a tutor page, whose sections are its syllabus's, a note is
never an editing note. A section written again in the conversation still stands on the notes it was written from. An
editing note's typed text that is edited (a typeset object, or the glyph strokes of an older page's text,
`2-page/typed-text-and-keys.md`) MUST be read again at once, without a forget or a lasso by hand: its new note
takes the old one's place, and one undo of the edit brings the old text, note and section back. A section written from
a note that takes the place of a fallen one, because the note's text was edited or its ink read again, MUST keep that
section's identifier; a new identifier is for a new section only. An applied editing note MUST stand, folded, at the foot of the section
it wrote, and the section's button MUST forget it, which ctrl+z undoes. Where an undo brings a note back after its rows
were placed in a section written since, the later section MUST keep them and the note MUST say so.

### R-278 · A row folds to one line and unfolds to its parts in a fixed order

Folded, a row MUST be one line: its mark or kind, its identifier, its first words, and one short phrase on where it
stands, said by code from the fold and never by a model; only a row at work MUST show more, on a second line: what
runs, for how long, what it has cost so far, and its Stop. Unfolded, a row MUST show its parts in the order of the
Design above (verbs, statement, proof, the Genius's answer, evidence, sources, record), leaving out a part with nothing
in it, and a definition, an assumption, a question, a note and a figure MUST NOT have a proof part. A part MUST say
whose it is, in a heading that is the same for every part and unlike any heading an agent's text may hold. Text on the
page MUST NOT name a rule of this specification, and MUST NOT say twice what the row waits for. What only shows (a prompt, a program and its output, a Lean file, a certificate, the tree of hidden
steps) MUST be a fold that opens in place, never a button; a prompt or a program MUST be fetched from the record when
its fold opens, not before; the record MUST be folded and last. A fold opened stays open while the page changes.

### R-288 · A research task's report is a row of its own

Every Research tap (R-277 in `5-agents/librarian.md`) MUST have a row of its own, kind `report`, made by the fold from
the tap and the task's record with no event of its own, its identifier `m` and a number, one counter per page over
every Research tap, so that a number is never reused (R-77). While the task runs the row MUST be at work under the
question asked, with what it has cost so far and a Stop that stops that task only; a task stopped before it wrote its
report MUST leave no row. Folded, the row MUST be its icon (a magnifying glass, 🔎), its identifier, the report's
bottom line in its own words, and the verdict in words of code ("stated in a work", "related works", "nothing found"); it MUST have no mark
(invariant 1). Unfolded, it MUST show Research again, the report's text along its own headings, each heading a fold,
the bottom line open, when the report is longer than 1 500 characters and has more than one, the report's sources
last among them, and then the record: the row it was asked on, a tap away, the question, the target, the plan, every
query, the refused ones apart, every page read, and what it cost. Its text MUST be fetched from the record when the
row unfolds. It MUST have no statement, no proof part and no Copy to…. Once its task has ended, with a report or
without one, it MUST have a bin as every row has: forgetting it takes it out of the margin, the row it was asked on no
longer names it and no later job is told its summary, the log keeps the tap and the task's record, and ctrl+z brings
it back; while the task runs it MUST have no bin, its Stop being what ends it, and a forget does not hide it. The row
it was asked on MUST name it under its sources, a tap away. A note MAY name it, a section MAY hold it and an editing note MAY place it, as any
row; it stands right after the row it was asked on and that row's notes until it is placed, whether or not that row
has ink, the reports on one row in the order they were written, and last when that row has left the margin. The
report's text MUST be read as every agent's prose is (R-287), and only there: the Chair names the row when the task
has ended (R-133) and does not restate it in the conversation.

### R-291 · The Formaliser's work on a row is shown task by task until the answer is found

A claim's or an example's proof part MUST show what the Formaliser is doing on it, one line a task, in this
order: the formalisation (Sage's stage and round, the compiles, then whether the statement awaits signature); the
attempts before the search (already in Mathlib, decided by computation, proved on the page), each with its outcome and
seconds; the computed proof (R-271 in `4-proof/offloaded-tasks.md`), with its stage, its holes closed and refused, and
its outcome in its own words; the proof search, with its context and turn; the search on the negation, with why and
when it started; and the proof plan. A task MUST say whether it waits (and for what), runs, is done (and how it
ended), failed, or was stopped (and by what). A task's running model call MUST show its tokens and seconds on that
task's line, so that two calls of one row are told apart. Each change of a task's state is a `work` event, which a Stop
MUST NOT take back: after a Stop the overview MUST remain, the tasks then running said to be stopped by it. The
overview MUST be open while the row is neither proved nor refuted, and folded to one line once it is, drawn dashed
included (R-272 in `3-statements/marks.md`); a refusal that takes the mark back opens it again. A row without `work`
events (a page recorded before them) MUST show its search's line as before.

A definition's or an assumption's row, stated and never proved, MUST show the same overview after its Lean, with the
formalisation alone: open while it runs, failed or was stopped, folded once its Lean is stated. A definition or an
assumption that a claim's job states first has its tasks on its own row; the claim's formalisation says which row it
is stating.

### R-292 · The work done for a row's Lean is one list of stages, and Lean is shown as Lean

The Formaliser's work (R-291) MUST be one list in the order of the work, every stage on a line of one format: a dot
for its state (done, running, waiting, stopped, failed, not needed), its name, what came of it in a few words, and its
time, cost and calls at the right of the line; a stage with more to show folds open on it, in the same format one
level in. The stages are the formalisation, the attempts before the search, the computed proof, the proof search, the search on the negation, the proof plan (its tree under it) and,
last, the certificate (the checkers' times, the axioms and the proof in Lean). A compiled proof the certificate check
rejected MUST stay in the list, failed, with why, the check's steps and its Lean (R-272 in `3-statements/marks.md`),
under "Not proved yet" while the row is open. While a compiled proof's certificate is pending, its line and the list's
folded heading MUST say where the check stands, also when a check that ended without a verdict runs again: that it waits, with how many jobs are before it (the jobs that use Lean
or wait for it, where the check needs the machine alone, and the checks that came first), that it runs, and that it is
the second try, one kernel at a time. Jobs that start meanwhile go first, so the number can rise; the opened line says
so. The check outlives the job that found the proof: a Stop of the row MUST NOT mark it stopped. A page recorded before the `work`
events MUST show what its record has (the lookups, the closing, the deciding, the tree, the certificate) as such
stages; what a stage says is not said again in a line of its own above the list.

The formalisation MUST open on its own steps in order, each with what it does and its seconds: the lookup in Mathlib,
Sage's Distiller, Preprocessor, Formalizer and Formatter, then one line a round with its verdict (compiled, or why it
was refused, and the Rater's word) and whether the Corrector rewrote it, then the read-back; and under them the names
looked up, folded as "Related in Mathlib". Its line MUST say, besides how it ended, how many rounds it took and why
the others were refused ("Sage, 5 rounds · 4 refused as trivially true"), and "signed" once the statement is signed.

Under the plan, the tree MUST show the planner's toolkit as a list, an entry by its short name with its use and its
Lean on a tap; the steps the proof uses first, and the steps it does not use in one folded group; each step opening
on its read-back, its Lean, the planner's cheat sheet for its prover and the prover's last file. The cheat sheet MUST
be drawn in its sections (the sketch as prose, the helper lemmas and the tactics as Lean, the declarations as a list
of names with their statements, the pitfalls as a list), the instructions to the prover a note on it.

Lean in the margin MUST be highlighted (keywords, tactics, comments, strings, numbers; `sorry` marked in a proof and
muted in a statement, where it is the place of the proof) without changing its text, a qualified Mathlib name a link
to its documentation. A file's preamble (its imports and the page's definitions and assumptions, which every file of
a page repeats) MUST be one folded line above the file's own Lean, which comes first. Every Lean box MUST offer a copy
of the whole file and a wide reader over the page; a file longer than 40 lines is cut with a "show all".

## Not built / open

- Two verbs are specified and not offered: "compute" on an integral, a limit or an ODE
  (`4-proof/offloaded-tasks.md`), and "repairs" on a refuted claim (R-26 in `3-statements/marks.md`). The server
  accepts both among its request verbs, but nothing acts on them, so by R-31 no row offers them. The flag on a row an ill-posed answer blames ("repair: step n there", R-54) is not a verb.
- Which verbs are used and which are missed is not measured.
- The Critic's breakdown of a long proof names Lean helpers throughout and reads as a log, not as a proof; how the
  breakdown is written is `5-agents/critic-and-attack.md`'s.

### R-294 · The Genius's answer job is shown stage by stage until its checked answer is in

The Genius part MUST show what the Genius's newest Answer, Ideas or Try harder job did, one line a stage, in the order
the stages began: the quick answer and the Critic's quick reading of it; the draft; the remembered steps the Librarian
looked up; the Critic's refutation plan and the Experimenter's test; each round's reading by the Critic and each
revision, a line a round. A stage MUST say whose it is when it is not the Genius's own, whether it runs, is done (and
what came of it, in words written by code: "answered · 7 steps: 1 defined, 6 derived", "2 objections", "no
counterexample …"), failed, or was stopped (and by what), and its seconds; a stage's running model call MUST show its
tokens and seconds on that stage's line. Each change of a stage's state is a `work` event of the Genius's, carrying the
reply it is writing, which a Stop MUST NOT take back: after a Stop of the Genius's lane the stages then running are said
to be stopped by it. The stages MUST be open while the job runs, under its draft (under the part's heading while there is none), and folded to one
line at the part's end once its checked answer is in ("The Genius's work · checked in 2 rounds, 1 objection open · 6
stages · 94 s"). While they are shown, the draft MUST NOT repeat who checks it in a line of its own. A row whose Genius
job wrote no `work` event shows its answer as before.
