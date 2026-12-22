---
title: "The Genius: answers in natural language"
order: 30
---
# The Genius: answers in natural language

Mathematicians write questions on the page all the time: "can we get n/3 + c·n?", "why does this fail for δ > 0?".
The Genius is the colleague who answers them at the level the question deserves: a reference, a two-line argument, a
plan of attack, or "I don't know, but it breaks here". It answers in natural language, uses no formal method, and is
expected to have ideas and to say more than it was asked. The name is meant in its older sense, the attendant spirit
that prompts a person's thoughts, not an authority: it promises ideas, not that they are right, and everything the
Genius writes is `open`.

## Design

<figure class="shot-taken"><img src="../figures/fig-8-genius-answer.webp" alt="Figure 8"><figcaption>Figure 8. The Genius answers a question: steps of a kind with their labels, what it remembers looked up before the answer is shown, and everything <code>open</code>. <i>Shown: Calculus page 8, q1: a thorough answer in three rounds, with labelled steps, hard badges, a reference that exists but whose passage was not checked, and the Critic's objections. The page was served without its kernel, sandbox or agents, so the status strip, where it shows, reads them as unreachable.</i></figcaption></figure>

A question is answered without a verb, as a job on its row's Genius lane (R-53); every row offers **Ideas**, which
asks the Genius what it would try next (R-61). An answer is the question as read, the short answer, numbered steps and
an optional Further (R-54, R-174). Every step has a label and a kind:

| Label | Meaning |
|---|---|
| derived | Argued here, from the page and the earlier steps. |
| remembered | A result from memory, with the name and the source as the Genius remembers them. |
| assumed | Used without argument: the places where a paper would say "standard" or "well known". |
| defined | A definition the answer introduces. A definition asserts nothing, so it is never derived or assumed; a standard notion is labelled remembered. |

The Genius is first asked whether it knows the answer at once; a quick answer the Critic agrees with is shown in a few
seconds with **Try harder** beside it, and everything else goes to the thorough stage, where the Genius generates, the
Critic verifies and the Genius revises (R-56, R-57). The small print says what was done and never a percentage (R-58).
What the answer remembers is looked up by the Librarian before the Critic reads it (R-59), and a remembered step is
shown in one of four states:

| State | What the step shows | What it can lead to |
|---|---|---|
| Found | "found", the verbatim passage and its locator. | `known`, by the rule of that mark, on the claim the step becomes when it is adopted (`3-statements/marks.md`, R-6). |
| Found under that name | "found under that name", the passage the index files under the name the step gives, which the Critic's second reading takes to say something else, with its note. | No mark. |
| The reference exists | The record found for the publication, each part of the reference that differs from it ("year: remembered 2013, the record 2014"), and "verbatim passage not checked". | No mark: the work exists, what it says is still a recollection. |
| Not found | "remembered · not found in …", the name and source as the Genius gave them and every place it was looked for ("not found in the index of named theorems or the zbMATH mirror (3 queries)"); under a quick answer also "Try harder looks further". | No mark. The Critic's objection that it cannot vouch for the step stands. |

A step or an idea enters the margin only by **adopt**, as an `open` row (R-55); every answer of a row is kept and one
is selected (R-175). On a claim the selected answer is the row's proof plan, which the Critic reads as a plan
(`4-proof/proof-plans.md`, R-195; `4-proof/hidden-step-trees.md`). The other agents are the Genius's tools (R-60).

## How it works

The rules below hold beside the requirements.

- **Which questions.** The page's driver answers the questions written since it started for the page, up to a
  configured number; an older question takes a tap on Ideas.
- **What the Genius is given** is the page index, the rest pulled with the page tools (`5-agents/context.md`, R-79);
  never the image of the region.
- **The quick stage** is one call without tools and without reasoning, one quick reading by the Critic, also without
  reasoning, and a gate in code that refuses an answer that is long, hedges or changes its mind. The thorough stage is
  told the quick answer and the Critic's verdict as hints it must not trust. After Try harder the thorough reply is the
  row's selected answer.
- **The thorough stage** is one conversation: the draft, then at most a configured number of revisions (three by
  default), each being the Genius's own last draft and the objections that rewriting can meet. Tool results and page
  pulls have caps of their own per job.
- **The first round** runs three things side by side before the Critic's step-by-step reading: the Critic's plan to
  refute, which considers each remembered result and its negation apart from the argument, the Experimenter's test, and
  the Librarian's lookup of every remembered step (`5-agents/librarian.md`, R-68, R-150). The Critic waits for the
  lookup and reads each remembered step against what was found, not against its own memory: finding a theorem vouches
  for the theorem, never for how it is applied. It reads a definition only for being well defined and used in one
  sense.
- **Objections.** One the Genius resolved is kept on the record and dropped from view. One about a recollection the
  Critic cannot vouch for is not sent back for rewriting: it is the Librarian's to settle. Further is not verified.
- **Citations are recorded after the final draft**, with its step numbers, because a revision renumbers steps.
- **No answer written.** The job says why on the page (for example that the model reasoned through its whole budget)
  and makes one second attempt in the same conversation, on a smaller budget, that asks the opposite: for a claim, a
  counterexample from the smallest cases, or which small cases hold; for a question, its smallest instances.
- **Kinds.** The kind is asked for in the prompt and settled in code (`2-page/rows-and-margin.md`, R-45); the step
  shows its kind's icon beside its label. A notion that later steps use gets a definition step of its own, and the
  steps that use it restate it among their hypotheses; a notion used only inside one claim may be set up in that
  claim's first sentence.
- **Adopt** is written by the server from the reply's own words with no model. The adopted row is a row like any other
  of its kind; the Genius's argument for the step travels with it as the informal sketch for its proof.
- **The wait** is shown on the row with the agent, the stage and the seconds ("Genius · round 2 · revising · 48 s").
  An answer's cost and seconds are shown with it; it has no ceiling of its own (`6-runtime/money-and-storage.md`).
- **An answer told to a later job** says, for the rows it names whose mark or signed statement changed since it was
  written, then and now (`5-agents/context.md`, R-221). What the next Ideas is told about earlier plans is in
  `4-proof/proof-plans.md` (R-193) and `4-proof/forecast.md` (R-217).

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Genius → quick call | The question (prose and symbols) and the page index. No tools, no reasoning. | The image, Lean, programs. |
| Genius → thorough call | The kind, the question, the page index; a quick answer that did not pass and the Critic's verdict on it, marked as hints. Then its tool results and page pulls, and per revision its own last draft and the objections that rewriting can meet (id, step, severity, text). The second attempt, in the same conversation, asks the opposite. | The image. The Critic's reasoning. Objections about a recollection. |
| Critic → quick check, plan to refute, step-by-step reading | The question. The page index; the plan to refute and the step-by-step reading may pull rows with the page tools. The answer as it will stand on the page: the question as the answer read it, the outcome, the short answer, and each step with its label, kind, hypotheses, the steps it uses, whether it is flagged hard, and its source as remembered. The step-by-step reading adds, under each remembered step, the passage the Librarian found, or that the publication exists with the record, the parts that differ and that its words were not seen, or what Mathlib states, or that it was looked for and not found; the Experimenter's result line; on a later round, its own earlier objections by id. | How the answer was produced: the Genius's conversation, its reasoning, its tool calls and what they returned, the quick hint, earlier drafts. The further ideas. |
| Genius → Librarian (tool) | The Genius's own search words. Outside, only as keywords under the egress gateway's rules (`7-platform/egress-and-search-services.md`, R-64). | — |
| Genius → Experimenter (tool) | The page index, the item on the page, and the task in the Genius's words; the page tools on its first turn. | The Genius's conversation and its draft. |

The calls that plot and draw are in `5-agents/experimenter-and-figures.md`, the Lean and Mathlib tools in
`5-agents/lemma-retriever-and-lean-tools.md`, the lookups of remembered steps in `5-agents/librarian.md`, a hint on
an exercise in `5-agents/tutor.md`.

## Requirements

### R-53 · Every question goes to the Genius at once

Every question the Conjecturer identifies MUST go to the Genius at once, as its own background job. The Genius MUST be
given the question's reading and the page index, and pulls everything else (definitions not shown in full, claims with
their marks and signed statements, earlier answers, the passages the Librarian verified) with the page tools (R-79).

### R-54 · The shape of an answer

The Genius answers in natural language and MAY reason informally or answer from memory. An answer MUST restate the
question as the Genius read it, in one sentence, give the short answer first, in one or two sentences (asked of the
model; the short answer is stored and shown whole whatever its length, never cut), and give the
argument as numbered steps with their hypotheses written out, so that each can be read, checked and adopted alone, each
labelled derived, remembered or assumed, or, for a definition, defined or remembered. Each step MUST be one kind of
row, a claim, a definition or a worked example, settled in code by the rules of R-45; a question MUST go among the
further ideas. "I could not answer this", with what was tried and the step where each attempt breaks, and "the question
is ill-posed", with the reason and well-posed variants as tap choices (R-31), MUST be offered as ordinary outcomes. An
ill-posed answer that finds a row of the page at fault MUST name it, and that row MUST show so, with the way to the
answer and its repair; this is not a mark. The Genius MAY add what it was not asked (a generalisation, a sharper question, a connection, a better approach, a remark,
an example), kept apart from the argument as Further.

### R-55 · Everything the Genius writes is `open`; a step becomes a row only by adopt

Nothing the Genius writes MAY carry any mark but `open`, whatever the Critic said of it. Every step and every idea MUST
be adoptable by one tap, which writes it into the margin as one `open` row of the step's or idea's own kind (R-54; a
further idea may also be a question), labelled as proposed by the Genius and linked to the answer and through it to the
question's strokes (R-9); a step without a kind is read as a claim. A part of an answer MUST
NOT enter the margin unadopted. The mark of an adopted claim MUST be shown on its step, and the answer as a whole MUST NOT carry a mark: a
`proved` step vouches for its own signed statement and for nothing else in the prose.

### R-56 · The Critic verifies an answer, which is shown before the verification ends

An answer MUST be verified by the Critic, and MUST be shown as soon as it is written, marked as not yet verified, while the verification runs; the verified answer then takes its place (R-233). A quick answer, given without reasoning when the Genius
knows at once, MAY be shown after one quick reading on which the Critic agrees outright; it MUST say in its small print
that it is a quick answer, MUST carry a "Try harder" tap that starts the thorough stage, and MUST NOT be shown when it
hedges or changes its mind (a gate in code, not a prompt). Everything else, and that tap, MUST go through the thorough
stage: in a fresh context that holds the question, the page context and the written answer, and MUST NOT hold the
Genius's reasoning. The Critic MUST first try to refute the short answer, with the Experimenter's counterexample search
where it can be tested, and MUST then check each step with only the hypotheses that step states. The Genius revises,
for at most a configured number of rounds, and each revision MUST be shown as the draft in its turn. Objections still standing MUST be shown under the answer in the Critic's
name. A draft MUST be a record of its own that names the reply replacing it; nothing on it MAY be adopted, and it
gives no mark. When the reply's outcome differs from what a draft said (an `ill-posed` draft answered after all, or the
reverse), the reply MUST say what the draft said and that the checks withdrew it.

### R-57 · The verifier is of another model family

The Critic's model for the verification pass SHOULD be of another family than the Genius's, and the pass SHOULD be
repeated with differently worded prompts when the verifier is a small model. Choosing both models of one family is
warned about in the gear, not refused (`6-runtime/models.md`, R-94).

### R-58 · Provenance in place of confidence

An answer MUST show its provenance: the rounds run, the objections open, the steps by label, whether a counterexample
search ran and to what bound, and what the Librarian found. It MUST NOT show a numeric confidence.

### R-59 · Remembered steps are looked up, and shown as what the lookup found

The Librarian MUST look up every remembered step before the Critic's first step-by-step reading (R-68). A remembered
result MUST be shown as a recollection until the Librarian has a verbatim passage for it under R-6. A remembered step
that names a declaration of the pinned Mathlib MUST be looked up in that Mathlib's index, not in the literature, and
the Critic MUST be shown what Mathlib states; this is no state of its own on the step. A passage found under the name
the step gives that the Critic's second reading takes to say something else MUST be shown as "found under that name",
with the Critic's note, and MUST NOT give `known`. A remembered step whose publication the Librarian found by R-150, and of
which no passage was read, MUST be shown as "the reference exists", with the record, each part of the reference that
differs from it, and "verbatim passage not checked"; it MUST NOT give `known`. "Not found" MUST name every place it
was looked for, computed from the records, a quick answer's included, and under a quick answer MUST say that Try harder
looks further. The Genius MUST NOT call a result new.

### R-60 · The other agents as tools

The Genius MAY call the Librarian, the Experimenter and the Lemma retriever while it answers, MAY try Lean
(`5-agents/lemma-retriever-and-lean-tools.md`, R-113) and MAY draw a diagram (`5-agents/experimenter-and-figures.md`,
R-83). What they return MUST enter the answer with its own status: a verbatim passage, evidence to a stated bound
(R-7), a lemma that exists. A counterexample the Experimenter reports inside an answer passes the re-check of R-69.

### R-61 · Every row offers Ideas and Literature

Every row in the margin, whatever its kind, MUST offer the verb "ideas", which asks the Genius what it would try next
on that ink with the page as context. The reply has the form of R-54 and goes through R-55 to R-59. Every row MUST
also offer "literature", except a row the server wrote from the literature (R-65).

### R-62 · The Genius's own endpoint and per-answer ceilings (withdrawn)

Required an endpoint of its own for the Genius with reasoning on, ceilings per answer in tokens, money and wall-clock
time, every call to a third-party model counted as an escalation, and the short answer spoken once in discussion mode.
Withdrawn: the ceilings, when the daily limit and the hold took their place (`6-runtime/money-and-storage.md`,
R-50, R-108) and an answer's cost and seconds are shown with it; the escalation count, with R-19, by consent per component (`7-platform/consent.md`, R-107); the endpoint of its own by the page's models and the effort
setting, which moves the thorough stage's reasoning (`6-runtime/models.md`, R-94). Spoken answers are not built
(`2-page/voice.md`, R-16).

### R-174 · A hard flag on a step; steps hold only the argument

A Genius step MAY be flagged hard, by the Genius or by code (a remembered result the Mathlib check did not find under
the name the step gives). The flag is not a label: the detail MUST show a badge beside the step's adopt, in the answer's
own order, and the Critic MUST be told which steps are hard. An answer's steps MUST hold only what its argument needs;
a remark, a generalisation, an example or a sharper question goes into Further. Every step SHOULD carry a title of at
most about five words, bounded by code.

### R-175 · Every answer of a row kept, one selected

Every answer and Ideas reply of a row MUST be kept and shown, one at a time, as tabs in the row's section
(R-278 in `2-page/rows-and-margin.md`). A tab only shows; choosing the plan is an action, so the answer shown MUST
carry the button "Use as proof plan" unless it is the selected one, which its tab MUST tick. One is selected: the newest
until the mathematician selects another, and an answer that arrives later is selected. Under an answer the short
answer stands as text, directly followed by *Steps, as asked*, open, each step one line with its label that unfolds to
its text and its adopt or to the row it became, and *Further, not asked*, folded. The remarks on the answer come after
the steps: the question as read, what an unchecked draft said, the Critic's open objections and suggestions, and
*Critic feedback applied*, folded, the objections the revision met, then what was done. The Prove forecast stands
above the short answer as a fold, shut, headed *Proof cost estimate* (R-214 in `4-proof/forecast.md`). The
selected answer is the row's plan: its adopted claim steps are the row's conditions, its other claim and definition
steps its hidden steps. A row adopted from Further, an example step, or a step of another answer is neither a condition nor a hidden step:
Prove on the row does not wait for it.

## Not built / open

- **Spoken answers.** In a discussion mode the Genius would speak the short answer once and write the rest, and answer
  a spoken question about the mathematics on the page. Neither is built; voice reaches the Chair
  (`2-page/voice.md`, R-16).
