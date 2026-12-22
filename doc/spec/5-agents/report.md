---
title: The page as a technical report
order: 110
---
# The page as a technical report

A page of mathematics worked with Stevin ends in something to hand to a colleague. The report is that: the page as a
short technical report, a PDF compiled from LaTeX, bundled with every program the Experimenter ran and the Lean
statements and proofs, so that a reader can compile it, run the experiments again and re-check the proofs. Its rule
is the workspace's own: a model may write prose, but every fact in the report (a statement, a mark, a number, a
figure, a reference) is built by code from the record.

## Design

The toolbar's Report button, beside the archive, opens a menu: **Write the report** (the Chair writes it, section by
section; a few minutes), **Quick report** (the facts alone, prose by code, at once) and **Download the last one**
(R-139). What the report holds and what code builds of it is R-137; the bundle it comes in is R-138. The Chair
outlines it, asking the mathematician about the story where the page does not tell it (R-140), and writes it a
section per turn through gates; the Critic reads the draft against the record (R-141); the figures are the record's
(R-142). On a tutor page the same pipeline writes a learning report (R-149, `5-agents/tutor.md`).

## How it works

The report is a job of the page's driver on the `report` lane. A section's turn is a short turn against LaTeX, as the
prover's turns are against Lean: reasoning off, and no token limit of its own (R-109). The server applies the gates,
draws the plots again, compiles in the sandbox (`7-platform/confinement.md`) and keeps the bundle beside the page's
log; no mark is involved. A report's facts are those of the moment its prose read them, and a reset of the page cuts
a running report (R-204, `6-runtime/concurrency.md`). Money falls under the daily limit and the hold, like all work
(`6-runtime/money-and-storage.md`).

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Chair · the report's outline | The page's rows as the report will state them (each row's mark, kind, text, read-back of its signed statement, small print, the Critic's breakdown of a `proved` one, the Genius's answer, the experiments, the cited passages), the bibliography's keys, the page's history (capped), the conversation, the mathematician's answers to an interview, the macros; the page tools. On a page that follows the margin, the margin's sections (each one's key, title, prose and rows in order) and the rows no section holds, and that the sections are fixed. | It returns, in LaTeX, a title, the story and a plan per section, or at most four questions to the mathematician (only before any were asked). |
| Chair · a section of the report | The same, with the outline, the sections written so far, the macros and the rules the gates apply; on a page that follows the margin, the rows of the section in the margin's order and how a section of the margin is written; after a refusal, the gates' reasons or TeX's errors; after the Critic's reading, its objections and the section as it stood. | The Lean, the programs and the proofs. It returns one LaTeX fragment that refers to rows, figures and sources by macro only; code expands every fact and refuses the rest. |
| Critic · the report's draft | The record as the outline had it, and the draft's prose with every macro replaced by what code will typeset for it; another model family, a fresh context, no tools. | The writer's reasoning and its earlier drafts. It returns objections, each a sentence quoted word for word and what the record says instead. |

## Requirements

### R-137 · A page as a technical report: a PDF from LaTeX, every fact built by code

A page MUST be available as a technical report, a PDF compiled from LaTeX, with a title, an abstract, an
introduction, related work (from the sources in its bibliography), background, the main result and experiments, a discussion, a conclusion, references and
appendices: the bundled files and how to run them, the signed Lean statements, and the conversation with the Chair.
When at least one row stands in a section of the margin (R-279, `2-page/rows-and-margin.md`), the report MUST follow
the margin instead: between the abstract and the conclusion its sections are the margin's, in the margin's order and
with their titles, each built from the section's connecting prose and its rows in the margin's order, read from the
fold, so that an editing note's arrangement is the report's too; then a closing section with the rows no section holds,
the table of every row and how the page was worked. Each row is set out in the section that holds it. A research
report row (R-288) is set out there with its question and its verdict in words, its own headings as subsections, and
its sources in the bibliography, its numbered citations citing them. A page whose rows are all unplaced, and a tutor
page (R-149), MUST be reported with the fixed sections above, as if the margin had no sections.
Code MUST build every fact in it from the record: each result's read-back of its signed statement in the body (the
Lean statement in the appendix), its mark as the fold computes it, the Critic's breakdown as the proof sketch of a
`proved` one, the table of every row with its mark, every question's answer, the experiments, the figures from the
diagram rows' ink, the agents' jobs from the `told` records, and the bibliography from the papers code identified, the
sources of verified passages and the tools that graded the proofs; nothing in the bibliography comes from a model's
memory. Prose MAY come from a model, and then refers to rows, figures and sources only through macros code expands;
the writer never sees or writes the Lean, the programs or the proofs. A gate in code MUST refuse a row or
bibliography key the page does not have, a theorem-like environment written by hand, a mark set as one outside a
macro, and every command that reads or writes a file, runs a program or redefines a command. The PDF MUST be compiled
on a machine the mathematician controls, inside the sandbox's walls, offline and without shell escape. Where the
sandbox has no TeX, a report MUST be refused before anything is spent on it, from the Report button and from the Chair
alike, saying how to install it (`./stevinctl setup tex`); asked for knowingly, the bundle comes without the PDF and says why. The toolbar MUST offer it beside the archive (R-20). A figure whose program
made a plot SHOULD be drawn again by that program for the report, with real text, and kept only when it leaves the
ink on the record (R-142).

### R-138 · The report's bundle: sources, programs, Lean statements and proofs

The report MUST come as one bundle with the PDF, its LaTeX sources and a script that compiles them offline, every
program the Experimenter ran on a row of the page and every figure's program, byte for byte with its output on the
record and a script that runs each again and compares its last line of output, the packages they may import, and the
R-20 archive's Lean files, record and manifest unchanged (`3-statements/certificate-and-kernel.md`), so that
`./stevinctl recheck` re-checks the proofs from the bundle as from the archive. The appendix and the README MUST list every
file with what it is, and say how to compile the report, run the programs and re-check the proofs, with the toolchain,
the Mathlib revision and the permitted axioms.

### R-139 · The report is a job on the report lane, which the Chair writes

The report MUST be a job of the page's driver on a lane of its own, `report`, which the Chair writes: asked for by
the Report button, or by the Chair when the mathematician asks it for one (`5-agents/chair.md`). It MUST outline the
report first (a title, the story and a plan per section), from the rows as code states them, the page's history and
the conversation, then write one section per turn. Every section MUST pass the gates of R-137 and a compile of the
whole report with it before it is kept; a section's turn is a short turn against LaTeX, with reasoning off and no
token limit of its own (R-109), its live count on the strip; a refused section is asked for again with the gates' reasons or
TeX's errors, and a section that does not pass after three turns is code's, with a note in the report saying so. Code
MUST put into the results every row's result, every question's answer, the table of every row and how the page was
worked, wherever the writer placed them or left them out. On a page that follows the margin (R-137) the outline's
sections are the margin's: the writer is given them, with each section's prose and rows and the rows no section holds,
and MUST NOT add, drop, merge or reorder sections; a gate MUST refuse a section that sets out a row another section
holds (it names that row with `\row`), and code MUST set out in each section every row of it the writer left out. While it is written the button pulses; the strip MUST show
the job's stage and seconds, a tap on Report stops it (R-76), and the tab that asked downloads the report when it is
done, the strip saying what came back: the number of pages, or why there is no PDF. It is kept beside the page's log,
the newest offered again in the button's menu. Without a model (no consent to models, a hold) the prose is code's and
the report says why. The quick report, prose by code at once, stays in the menu.

### R-140 · The Chair asks at most four questions when the page does not tell the story

When the Chair cannot tell from the page what the report's story is (what the mathematician set out to do, why, what
the outcome means to them), it MUST ask, in its conversation, at most four questions, and the job MUST end there
rather than wait (`8-invariants/invariant-8.md`). The mathematician's next messages to the Chair are the answers, and
the report is written from them without a second interview; a tap on Report writes it from what the page says. The
answers are the report's, not a turn of the Chair's.

### R-141 · The Critic reads the report's draft against the record

The Critic MUST read the written report against the record on its own model family in a fresh context, every macro
replaced by what code will typeset for it, and object to each sentence that says more than the record, quoting it
word for word. A section it objects to is revised once and read again; an objection still open MUST stay in the
report, as a footnote on the sentence it quotes (under its section when that sentence is not found), and on the
report's record.

### R-142 · A report's figures are the record's; plots are drawn again by their own programs

A report's figures MUST be the record's: a diagram row's ink as a vector drawing, or, for a plot whose program
captured a matplotlib figure, the same program run again unchanged in the sandbox, its figure written as a PDF with
real text, kept only when its ink matches the ink the page placed (else the ink stays). The report MUST show the
page's history as a timeline built by code from the `told` records, the readings and the mathematician's ink, taps,
messages and signatures, one row per agent; and `\ink{ref}` shows a row in the mathematician's handwriting.

