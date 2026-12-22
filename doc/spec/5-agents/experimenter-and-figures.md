---
title: The Experimenter, and figures as ink
order: 50
---
# The Experimenter, and figures as ink

The Experimenter writes programs and runs them in the sandbox: it reruns the mathematician's hand-worked examples,
enumerates small cases, searches for a counterexample, compares two forms of a statement, and plots. What it reports is
evidence and leaves a row `open`; a counterexample is called one only after a second program confirmed it, and it
reaches `refuted` only through the kernel. This module also specifies how a figure, a plot of the Experimenter or a
diagram of the Genius, reaches the page: as ink the server places, on a row of its own, carrying no mark, and how
**Redraw** draws any diagram row again.

## Design

**Testing a claim.** A claim or a worked example offers **Test examples**. The Experimenter first reruns the
mathematician's hand-worked cases on the page and says whether it agrees (a disagreement there usually means the ink
was misread), then enumerates: small cases exhaustively, larger ones by sampling. It reports counts, wall-clock time
and the smallest counterexample, if any, on the row. The claim stays `open`, and the small print under the mark records
the bound tested (`3-statements/marks.md`, R-7). Programs are written to finish (R-136) and run confined, with no
network (`7-platform/confinement.md`, R-63): Python in an environment of its own, and Sage, GAP, PARI/GP, Maxima and
Singular in a container, where a program that fails exits with an error, so that no result printed after one is taken as
evidence. They are written by the page's prover model when the mathematician has set one, and by the
page's model otherwise (`4-proof/prover-model-and-toolkit.md`, R-196).

**Counterexamples.** The re-check of R-69 applies wherever a program reports a counterexample: on a Test examples tap,
in the Genius's test of its own answer (`5-agents/genius.md`), and in the Critic's Attack
(`5-agents/critic-and-attack.md`). A confirmed counterexample is still evidence. A finite one is sent to the kernel as
a decidable statement; only a kernel-accepted proof of the negation, through the certificate check, makes the claim
`refuted` (`3-statements/marks.md`, R-25), and the repairs of the refuted claim follow from there.

**Worked examples.** A re-run of a worked example, the mathematician's or numbers an answer reports, lists one check
per stated value: the value computed, the value stated, and whether they match. Code sets "agrees" or "disagrees" from
those checks, never from the program's own word, and a disagreement is recomputed by a second program before the page
shows it (R-269). A figure a program drew is checked by running that program, whose code the figure keeps; points read
off the drawing are estimates and never show the figure wrong.

**Figures.** There is no verb for a figure: a question that asks for a picture ("Draw a triangle with its incircle") is
answered by the Genius, which either draws a diagram itself or asks the Experimenter for a plot. Either is drawn by a
program in the sandbox with a small drawing library (`sandbox/stevindraw`: plots captured as lines, plane figures, solids
with their hidden edges dashed, labels in single-stroke glyphs) and reaches the page as strokes on a `diagram` row
(identifier `f1`, `f2`, …) that the mathematician can erase part of, write into and lasso (R-83). The five colours are
graphite (the pen's), blue, red, green and orange. Every `diagram` row offers **Redraw**, for a figure that came out
badly laid out and for one the mathematician edited by hand (R-84).

## How it works

- **The program author** keeps one conversation over a few turns: each further turn is the run's failure and the last
  lines of its output. On its first turn it may pull rows with the page tools.
  A program fenced as Python that imports Sage runs as a Sage program where the container is, and a Sage program's own
  numbers are written as JSON numbers, so that its result line can be printed.
- **The re-check** is a new conversation given the same task text and the reported witness, nothing else.
- **A plot or a diagram inside an answer** is a tool call of the Genius. The plot goes to the Experimenter; the diagram
  goes to the Genius's own model in a fresh context that holds the task and nothing of the answer being written. Either
  has up to three program turns, and the drawing library's modules go with every run.
- **Placement** is the server's: it takes the figure's lines in the figure's own units, the last view the page
  reported, and the boxes of the ink and the regions, and appends the strokes, the region and the `diagram` row. The
  agent appends a figure and nothing else.
- **Redraw by a text-only model.** Where the model that would draw reads text only, Redraw says why it cannot
  (`6-runtime/models.md`, R-222).

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Experimenter → program author | The page index (definitions in full, the notes for the row, one line per other row), the claim's symbols, and the statement to test with its kind; or the mathematician's hand-worked example and the claim it illustrates; the instruction to estimate growth and ramp input sizes (R-136); the CPU threads of the sandbox's slice, shared with the runs beside it, and that there is no GPU, and the languages besides Python only where the sandbox's `/info` lists them, each with what it is for and that it is installed, to be used when the task names it or when it has built in what Python would need written out by hand (else that only Python runs). On its first turn it may pull rows with the page tools. Each further turn: the run's failure (an output past the 64 kB the sandbox keeps said as the reason its result line was lost) and its output, stderr then stdout, each from its start. | The other rows in full unless it pulls them. |
| Experimenter → re-check of a counterexample | The same task text and the reported witness. | The first program, its output and its conversation: the point of the re-check (R-69). |
| Experimenter → recomputation of a disagreement | The same task text and the checks that did not match, each with the value computed and the value stated. | The first program, its output and its conversation (R-269). |
| Experimenter → the first author, after a failed re-check | Back in the first conversation: the witness and why it failed. | The second program. |
| Genius → Experimenter, a plot (tool) | The page index, the item on the page, and what to plot in the Genius's words; the plotting rules and the drawing library's summary. Up to three program turns. | The Genius's conversation and its draft. |
| Genius → its own model, a diagram (tool) | The same, with the drawing rules: a fresh context that holds the task and nothing of the answer being written. | The Genius's conversation and its draft. |
| Redraw on a diagram row (tap) | The drawing rules of whoever drew it (the Experimenter's plotting rules or the Genius's drawing rules); what R-84 lists, the image on the first turn only. Up to three program turns. | The rest of the page index and the page tools; the answer the figure was drawn in; the image on a fix turn. |
| Server → the figure's placement (no model) | The figure's lines in its own units, the last view of the page, the boxes of the ink and the regions. | Everything else: the agent does not choose where its figure goes. |

The Experimenter's comparison of two forms of a statement for the Critic's second reading is in
`5-agents/librarian.md`; its re-check of the Critic's witness in `5-agents/critic-and-attack.md`.

## Requirements

### R-69 · A counterexample is re-checked by a second program in a fresh context

A counterexample reported by a program MUST NOT be shown as one until a second program, written in a fresh context that
holds the statement and the witness and nothing of the first program, has evaluated the statement at the witness
exactly and returned one of three verdicts: confirmed, not confirmed, or not an instance of the statement. A witness
that fails goes back to the first program's author once, with the reason. A witness that is not an instance of the
statement (a parameter of the test method) or at which the statement holds MUST be recorded as withdrawn, and the run
as inconclusive. For example (illustrative), a program that tests ∫₀¹ x² dx = 1/3 with a midpoint sum and reports
"fails at n = 10 subintervals" names a witness that is not an instance: the statement has no variable n. A result that contradicts itself MUST go back to its author without a second program.

### R-269 · A worked example's verdict is its checks', and a disagreement is recomputed

A program that re-runs a worked example MUST report one check per value the page or the answer states (the value
computed, the value stated, whether they match), and code MUST set the result from them: "agrees" when all match,
"disagrees" when one does not; a result without checks goes back to its author. A value expected rather than stated
(what a random draw usually gives) MUST NOT be a check. A disagreement MUST NOT be shown until a second program, in a
fresh context with the task and the failing checks and nothing of the first program, has recomputed those values and
confirmed it; one it does not confirm goes back to the first author once, and is recorded as inconclusive if it stands.
A check of a figure a program drew MUST be given that program; a check from points read off the drawing MUST NOT be
"disagrees". For example (illustrative), a program that reproduces every reported value of a seeded least-squares run
and prints "disagrees" because a norm lies above its expected size is recorded as "agrees", with what code changed in
its notes.

### R-83 · Plots and diagrams reach the page as ink the server places

The Experimenter MAY answer with a plot and the Genius with a diagram, and either MUST reach the page as ink: strokes in
a palette of at most five colours, graphite being the pen's, each line with a weight that makes it thicker or thinner
as pressure does the pen's ink, placed by the server, by a rule in code, in an empty part of the mathematician's last
reported view nearest its centre and at or below it before above it, and cut into strokes short enough that the eraser
takes only what it touches. The figure MUST be a region at once and a row of its own, of kind `diagram`, that the server
writes, tied to the row that asked for it; forgetting that row MUST NOT remove the figure, and the ordinary tools edit
it. A figure MUST NOT carry a mark or count as evidence for one (`8-invariants/invariant-1.md`); the program that drew
it MUST run confined like any other (R-63) and stay on the record. A raster image MUST NOT be put on the page; a typeset
object (R-99 in `2-page/typed-text-and-keys.md`) is vector outlines with its source, not an image.

A figure's labels and markers MUST stay readable on the page: the server MUST scale a figure so that its smallest
label's capital letters are at least 12 page px high and its smallest marker 6 px wide, beyond the share of the view if
need be and up to 900 by 900 px, and MUST refuse a figure whose labels cannot reach 12 px within that, with the numbers
and how to fix them, to the program that drew it. A label stays single-stroke glyphs, its line as thick as typed text of
an older page at its height (`2-page/typed-text-and-keys.md`, R-99), and a marker's thin enough that it is four of its lines across; a large label's
curves are rounded and its corners kept.

Every model that draws MUST be told the five colours, that no grey or transparency exists, that a line recedes by being
thinner or dashed, the rule for labels and markers, and to put a legend outside the axes.

### R-84 · Redraw on every diagram row

Every row of kind `diagram` MUST offer "redraw". A tap MUST give the model the ink of the row as it is now, as an image:
for a figure an agent drew, its strokes still on the page and every pen stroke written inside its region since; for a
lassoed row, its strokes still on the page. With it go what the figure was drawn for (the instruction it was drawn
from, else its caption and the row that asked for it; for a sketch, the reading of it), for an agent's figure the
program that drew it, the mathematician's notes on the row (R-78), which say what to change, and how high the figure's
smallest label came out on the page and how wide the figure was. The image MUST show the lines as thick as the page
draws them, and the model MUST be told that where the image and the program disagree about how the figure looks, the
image is right.

Whoever drew the figure MUST draw it again: the Experimenter a plot of its own, the Genius a diagram of its own and
every sketch in the mathematician's hand; a lasso that took in one agent's figure keeps that figure's author and
program. The new figure MUST reach the page by R-83, placed beside and not over the old one, with a row of its own tied
to the tapped row; the old ink MUST stay until the mathematician erases it. The job runs on the tapped row's genius
lane, whoever drew the figure, so that one lane holds every Redraw; a second tap stops it (R-76), and it ends in a `told` record (R-80).

### R-136 · The Experimenter estimates growth and ramps input sizes

The Experimenter MUST be asked to estimate how its program's time grows, assuming exponential when unsure, to start
from trivially small inputs and raise the size while timing each step, aiming under 10 seconds, and to print each
size's result as it is done; the sandbox's wall stays the hard limit. Every program that produced no result MUST be
kept on the row with why and what it printed.

