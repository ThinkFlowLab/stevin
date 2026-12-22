---
title: The Prove forecast and a step's cost badges
order: 70
---
# The Prove forecast and a step's cost badges

A Prove on a proof plan can cost cents or many dollars, minutes or hours, and before it runs nothing on the page says
which. The Prove forecast is a line at the top of a proof plan saying where a Prove of that plan will most likely end,
in money and time, against the limits in force. It is information for the mathematician and for the agents that write
the next plan. It never stops, delays or gates anything (`8-invariants/invariant-8.md`), and it never touches a mark
(`8-invariants/invariant-1.md`).

A row's cost after the fact, in its small print, is `6-runtime/money-and-storage.md` (R-213).

## Design

An answer that proposes a proof plan (`4-proof/proof-plans.md`) shows the verdict above its steps (R-214): one of
three bands set by the limits in force (`6-runtime/money-and-storage.md`), a range, the steps it rests on most (`s2` is this answer's step 2; a note elsewhere names it
`c1.3`, R-182) and what the tree can still grow to (`4-proof/hidden-step-trees.md`). A red cross means "not today"; the warning sign in
the hold's colour means "likely past the hold". What a person reads is in plain words, for example (the numbers
are illustrative):

> this run likely does not finish unattended: 9 out of 10 runs like this trigger the automatic spending hold

> likely $4.46 more, between $0.28 and $16.28 in 8 out of 10 runs · limited by this half day's budget · depends most on
> steps s2, s3

> this proof plan likely needs about 15 steps in all, and up to 64 more if steps prove too hard to prove in one go

The forecast is restated as facts arrive (R-215): at the plan, at the Prove, after every step's first round, and as
the tree changes. All first rounds run before any step's cheat sheet is written
(`4-proof/prover-model-and-toolkit.md`), so that a forecast from facts exists before the expensive part begins.

A step may carry two badges that mean different things (R-216). **Hard** is a mathematician's sense of difficulty,
set by the Genius or by code when a remembered result was not found in Mathlib (`5-agents/genius.md`, R-174).
**Costly** is a fact, said in words: "its first proof attempt failed", or "broken into 8 smaller steps". A
**predicted costly**, drawn as predicted, comes from the Mathlib coverage lookup.

The next plan on the row and the Chair are told the verdicts (R-217).

## How it works

The forecast itself calls no model. Its records, the seed and the backtest are R-215. The seed is committed with the
code as `config/forecast-seed.json`. Every forecast can be compared with its outcome, because the last forecast
event of a job says where the job actually ended.

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Formaliser (prover) → coverage lookup on a stated step | The step's read-back (else its title) and its Lean statement, with the tools `mathlib.search`, `mathlib.get` and `mathlib.area`; on the page's prover model, reasoning off. It answers present, near or missing, with the declarations it relies on (R-216). | The page, the plan's prose, the other steps, any proof attempt, and anything remembered rather than looked up. |

## Requirements

### R-214 · The Prove forecast at the top of a proof plan
An answer that proposes a proof plan MUST show at its top, above its steps, where a Prove of it will most likely end
in money and time: within the hold, past the hold within the half day, or beyond, the bands being whatever limits are
in force when it is computed (the hold, the half day, the day; with no hold the half day and the day; a token quota that
the model's provider sets and the half day's end in their own units), the binding limit named. The verdict MUST be a frequency over runs
like this one, never "certainly", with its range (P10 to P90), the steps it rests on and what the tree can still grow
to under its three levels; a red cross MUST mean "not today" (even the P10 exceeds what today has left) and the row's
warning sign in the hold's colour "likely past the hold" (the P50 exceeds what is left before it). It is for this
claim alone, as if nothing else ran. It is shown as a fold, shut, headed "Proof cost estimate", the red cross or the
warning sign on its heading so that they show while it is shut, the verdict its content. It is information only: it MUST NOT stop, delay or gate anything and MUST NOT
carry or touch a mark; nothing is shown under the Prove button.

What a person reads MUST be in plain words; the precise terms (the hold, a split, the percentiles) stay in what
models read. With fewer than 20 finished steps on the page's kind of models, its own records and the seed's together,
the forecast MUST say that there are too few records and give no number.

### R-215 · The forecast rests on facts first; the seed and the backtest
The forecast MUST rest on facts first: at the plan, before anything is stated, from the rates of the page's models
(the shares of each cost class among steps, how often a step splits and into how many), at the Prove from the steps
as stated and as already closed, and after every step's first round, which MUST all run before any step's sheet is
written, from each step's outcome; it is restated as the tree changes. Its cost MUST be assembled from each stage's
calls and recorded tokens priced at the catalogue on the page's models now, with a host factor learned from the
ledger, a model on the mathematician's own machines costing minutes and no money, and a model without a record falling back
to the pooled rates, said so. Each computation MUST be a forecast event on the plan's answer with its verdict, range,
limits, models and prices, and the job's last one MUST say where the job actually ended. A job's `told` keeps its
tokens, seconds, models and effort per purpose, a node's money includes its sheet, its toolkit addition and its
attack, and a node records its round and its cost class.

The rates MUST include a seed of every account's records, numbers only (costs, tokens, seconds, classes, models),
committed with the code, in which an installation's own pages are read live and not counted twice. Whether the
forecast is reliable MUST be the backtest's, refreshed automatically outside the agents' process, using no model: an
installation's own Proves decide once there are 20 of them, before that every account's in the seed. A forecast the
backtest found unreliable MUST say "this prediction is uncertain".

### R-216 · The costly badge; the Mathlib coverage lookup
A step of the plan that facts show to be costly (it failed its first round, or it split) MUST carry a costly badge
beside hard, which keeps a mathematician's sense of difficulty. Each step stated in Lean MAY be looked up for Mathlib
coverage by a cheap model with the Mathlib tools, which answers present, near or missing with the declarations it
relies on; a missing puts a predicted costly on the step, drawn as such, and the forecast draws the step's class from
the rates of its answer. A label MUST NOT be built from the plan's prose until a backtest shows one predicts there.

### R-217 · The next Ideas is told earlier plans' verdicts and costly steps
The next Ideas on a row MUST be told each earlier plan's last verdict and its costly steps, what they cost and how
they ended, and after a red cross or a warning sign asked for a plan whose costly steps are avoided or replaced, and
to say what changed; a red cross MUST NOT ask for a new plan by itself. The automatic Ideas after a dead plan is a
cost of the dead plan's job. The Chair is told every verdict.

