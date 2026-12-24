---
title: "The tutor: self-study on a page of its own"
order: 100
---
# The tutor: self-study on a page of its own

No mathematician knows every field. A paper or a conversation brings up a topic the mathematician knows only by name,
and a research partner should help them learn it, with practice. The tutor is the Chair with a skill turned on (a
prompt file, `agents/skills/tutor.md`), on a page that is a tutor page from its first event. It teaches from a
syllabus in a textbook register, sets exercises and checks the answers. What it states as a result is checked like
anything else in the workspace: looked up, or proved through the kernel. The lesson is the tutor's conversation, shown
as a text the learner can go back in; the Chair stays at hand beside it, as itself. A tutor page is for self-study by a
mathematician; teaching or homework use for students remains a non-goal (`1-overview/goals.md`).

## Design

The Tutor button on the toolbar, beside Report, asks for the subject and opens a tutor page (R-144). The tutor first
asks, in a short intake, what the mathematician wants to reach and from where, then writes a syllabus with the learning plan (R-146) and teaches from it in a textbook register (R-145).
Every result it states is a row (R-151): a remembered one is looked up before the reply is shown (R-152), a derived
one is proved by the workspace afterwards (R-153), an assumed one is a row and nothing more. Exercises are rows the
mathematician answers in notes, with Hints (R-147) and Check answer, which leads to the mark `answered` (R-148,
`3-statements/marks.md`). Report writes a learning report (R-149).

The margin holds the lesson (R-283): the syllabus's sections, each taught one the tutor's text with its rows set in
where it names them, the conversation on it folded at its foot, and the learner's line at the end of the section being
taught. The Chair's panel holds a conversation of its own beside it (R-284), in which the mathematician asks about the
lesson, the page or the workspace without interrupting the tutor. The paper is as on any page: the tutor's rows'
ink, the learner's own writing, and the answers to the exercises.

<figure class="shot-taken"><img src="../figures/fig-17-tutor-page.webp" alt="Figure 17"><figcaption>Figure 17. A tutor page: the syllabus, the tutor's results as rows, and an exercise with its answer, hints and mark. <i>Shown: Demo page 11, a tutor page on exact solutions of the Navier–Stokes equations, with its second section in the margin: the lesson, and the exercise w1 open with the answer read from the ink on the sheet, its Check answer and Hints, the exercise as Lean states it and the mark <code>answered</code>; the Critic's reading of the answer is below what is shown. The page was served without its kernel, sandbox or agents, so the status strip, where it shows, reads them as unreachable.</i></figcaption></figure>

A definition the tutor writes is formalised on its own row and is not signed: the Critic's reading of its Lean against
the tutor's words (the check at the definition stage) takes the signature's place, as for an exercise's statement (`3-statements/definitions-and-assumptions.md`); its small print says "Critic agrees with self-signed tutor definition", or "Critic rejects self-signed tutor definition." with the warning sign as R-153 says. Besides these and
the tutor's derived results (R-153), nothing on a tutor page is `proved` without a signature: the mathematician's own
rows there are signed (`8-invariants/invariant-3.md`).

## How it works

The page's first event says it is a tutor page; the driver then gives the turns of the lesson the skill: a Chair turn
(`5-agents/chair.md`) with its register and scope replaced by the two sections of `agents/skills/tutor.md`, *Register* and *Scope*, which the
`told` record names with its hash. Its tools are in *Calls*. Its limits of shape are its own (`config/budgets.toml`,
`[tutor]`): a lesson writes more rows than a Chair task does, a turn looks up a bounded number of remembered results,
and Check answer and a verification have their own number of compile turns. Code, not the model, finds the result
headings in a reply, starts the Librarian's lookups, holds the reply until the Critic has read it, and starts the
verification of each derived result afterwards.

A message, a reply and a stop say when they belong to the conversation beside the lesson (`aside`); every other one
is the lesson's, as on a page recorded before there were two. The driver keeps a turn for each, so the two run at
once, and the page lays the lesson out from what the record holds already: the section each of the tutor's rows
names, the reply that wrote it, and the "Teach me this" a reply answers. No model is asked for the layout.

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Chair · on a tutor page | What a Chair turn is told, with its register and scope replaced by the two sections of `agents/skills/tutor.md`, the page's subject and the page it was opened from; the learning plan on the syllabus row (R-146), as `server/tutor.plan_lines` writes it; besides its tools, `page.syllabus` with the plan, `page.plan`, `page.write` of kind exercise, `named.search` and `named.get`, `draw` and `experimenter.plot`; the limits of `[tutor]`. | Recorded: a reply in a textbook register, one step a reply at pace "step" (R-145), tap choices as proposals, the syllabus and exercises as rows (each with what it asks, R-286), the plan and each change of it; on an answer typed to it, the tap "Check this as my answer" and no verdict (R-285). It can never open a tutor page of its own. |
| Chair · beside the lesson | What a Chair turn on a research page is told, register and scope its own, with one paragraph more (`agents/prompts.CHAIR_ASIDE`): that the lesson is the tutor's, that it teaches no next step and changes neither syllabus nor plan, and that it gives no exercise's solution and no step a check holds back; the lesson so far as the tutor's conversation with the mathematician, and its own conversation beside it. Its tools are a research page's. | The tutor's skill, tools and limits; the Critic's reading before the reply is shown. Recorded: a reply that says `aside` (R-284). |
| Critic · a tutor reply before it is shown | The subject and the reply, when code finds a Theorem, Proposition, Lemma or Corollary in it; each result row it names with its label; for a remembered one what the Librarian found; each heading that names no row. Another model family, a fresh context, no tools. | The tutor's reasoning and the conversation. Recorded: a verdict and objections, each fatal, gap or minor; on a fatal one or a gap the tutor revises once and the Critic reads again. |
| Critic · an exercise's statement | The exercise's words, its Lean statement and read-back. | The answer. Recorded: agree or not, and why, in place of a signature (R-148). |
| Critic · a tutor's derived result's statement | The result row's words, its Lean statement and read-back. | The reply's proof. Recorded: agree or not, and why, in place of a signature (R-153). |
| Critic · a tutor's definition | The tutor's words, the Lean and its read-back, on the verifier's family. | The exercises that use it. |
| Formaliser (statement stage, prover, planner) · verify | The statement and the Critic's reading as in Check answer, but the row has no notes; then the calls of a Prove tap (`4-proof/proof-search.md`): the Lemma retriever, the prover, the search on the negation, the planner. The prover's and the planner's notes are what the tutor's reply says under the result's heading. | Recorded: a frozen statement, unsigned; a certificate, a refutation or none; the plan's hidden steps; then the Critic's breakdown. |
| Formaliser (statement stage, prover) · Check answer | The statement stage as for any claim, given the exercise without its notes; the prover as for Prove, with the answer as its notes and the compile turns of `[tutor]`. | The answer, until the statement is frozen. Recorded: a frozen statement, unsigned; a certificate or none. |
| Critic · an exercise's answer | The learning plan and the sections taught (`server/tutor.plan_context`), the exercise, the mathematician's answer note by note, each headed by its name, and the proof the kernel accepted from it; when the prover wrote none, the frozen Lean statement instead, with the word that its failure says nothing against the answer; on an exercise that asks for an object, that it does, and the label `remark` for a justification it did not ask for (`agents/prompts.EXERCISE_COMPARE_OBJECT`, R-286). | Recorded: each step of the answer in order, quoted, holds, nitpick or gap ("trivial" accepted only within reason), then each missing step a gap; each with the kind of fault and, for a false inference, an instance; a gap's missing step and remedy written apart and held back until the mathematician reveals them (R-227). A quote no note holds is dropped. A gap withholds `answered`, a remark only on an exercise that asks for an argument; a comparison without a proof is recorded `unproved` and never makes it. |
| Chair · a round of Fix | What a Chair turn on a tutor page is told, with the Fix's goal in place of a message from the mathematician: the round and the most there are, the page's problems now (each row with the warning sign or outdated, with its small print; each name with two definitions), and how to settle them; besides its tools, `page.do` verb `verify` on a derived result, and no count of rows, steps or jobs. | Recorded: a reply to the learner saying what was wrong and what changed, the rows it wrote, the rows it forgot (written by the server at once), the re-checks it started; the Fix's end and its summary are code's. |
| Genius · a hint | The learning plan and the sections taught, the exercise, the answer so far, the hints already given, where the last Check answer found gaps (the quoted place and the kind of fault, from the redacted record) and the page's index without the answer's notes; reasoning off. | Recorded: one nudge, aimed at the first such place, never the solution. |

## Requirements

### R-144 · A tutor page starts only by the mathematician's tap

A tutor page MUST be started only by the mathematician's tap, on the toolbar's Tutor button or on the Chair's offer
(a proposal on a research page), never by a model's reply, as a new page of the same board whose first event says it
is a tutor page, with its subject and the page or paper that motivated it; that page MUST name the tutor page back, by
references on the same board. The page that motivated it MUST give it its models and effort (R-94), written after that first event and before the tutor's first turn. The Chair MUST NOT start one, nor act as a tutor on a research page, and a research
page never becomes a tutor page.

### R-145 · The tutor's register; stated results read by the Critic before the reply is shown

In a tutor page's lesson the Chair MUST speak in a textbook register with steps labelled derived, remembered or assumed:
definitions before use, each with a motivating example and a non-example; results with their hypotheses in full; a
proof or a sketch labelled as such, as the learning plan asks (R-146); examples computed where they can be, and
pictures drawn on rows as ink. Every row the tutor writes is a row in the margin only, with no ink: on the sheet
there are only the learner's own ink and the figures (R-104, R-83). The tutor leads the pace. At the plan's pace "step" a reply MUST be one step, held in
code: at most one definition, one result (a row per part, R-151) and one exercise, and the rows `[tutor]` allows
(`config/budgets.toml`); a write beyond them is refused to the model with the reason. Such a reply ends with one short
check question on what it taught, never marked. Once the syllabus is written, a reply's tap choices MUST be at most
three: the tutor's next step first, then at most two alternatives; the syllabus's sections stay on its row. On a tutor
page, a row the tutor wrote offers the learner's verbs (explain again, another example, an exercise on this), each a
message to the tutor; the research verbs stay one tap further. A reply that states a theorem, proposition, lemma or corollary MUST be read by
the Critic on another model family, in a fresh context, before it is shown; the reading waits for the Librarian's
lookups of the remembered results and is told what was found (R-152). On a fatal objection or a gap the tutor revises
once and the Critic reads again. At pace "step", the corrected result rows of the reply written again are counted
on their own, at most as many as a reply's results, so that a correction is never refused for what the first attempt
wrote; at pace "section" they count among the section's rows, and in a Fix (R-265) they are not counted. Every result it states is a row (R-151). A remembered Mathlib name MUST be checked by
code, as for the Genius (`5-agents/genius.md`). A standard result quoted from the index of named theorems MUST carry
its url and licence.

### R-146 · The syllabus row

Before it teaches, the tutor holds an intake of at most four short turns, each a question in tap choices with "Just
start" among them and each skippable: the goal and what is out, the prerequisites as solid, rusty or new, the
preferences (pace, proofs, exercises), and the plan read back. Its end MUST be recorded as the learning plan, a `plan`
event on the syllabus row (`{goal, out, prerequisites, pace, proofs, exercises}`, checked by `server/tutor.py`); a
change the learner asks for later MUST be a new `plan` event, so the record says which plan was in force when, and a
page without one has the defaults (pace "step", proof sketches, exercises at the end of a section). When the learner
taps or types "Just start" before answering any question, the plan recorded MUST be the defaults (no goal, nothing out,
no prerequisites), held in code whatever plan the tutor gives. The plan MUST be
told, as `server/tutor.plan_lines` writes it, to the Chair on the page, the Genius's hint and the Critic's comparison
of an answer, and the learning report names its goal. The outline, of five to ten sections, rusty or new prerequisites
first as refresher sections, MUST be a syllabus row the server places (identifier letter `y`), which no job is
told; each section MUST
offer to be taught ("teach me this") and an exercise ("an exercise on this"), and show whether it was taught. Once the
syllabus exists, every definition, example, result and note the tutor writes MUST name its section (`section`, from 1,
or "none" for a row outside the syllabus), and a row without one is refused. A section is taught once a reply has
answered its "teach me this", or once a row of the tutor's on the page names it; an exercise or a question teaches
nothing, and a forgotten row no longer counts. So a lesson the tutor leads by its next steps is counted as one the
learner led by taps.

### R-147 · Exercise rows and Hints

An exercise MUST be a row of its own (identifier letter `w`), written by the tutor and never answered by the Genius; the mathematician's
answer is the notes attached to it, in ink or typed. The tutor says, when it writes one, what it asks for: an object or
a value, or an argument (R-286). Hints MUST write one new nudge per tap from the exercise, its
notes and the hints given, never a solution; nothing about an exercise is written in advance to be withheld.

### R-148 · Check answer on a lane of its own; the mark `answered`

Check answer MUST be a job on a lane of its own, `exercise`: the exercise stated in Lean by the statement stage,
without the answer's notes and without a signature (`8-invariants/invariant-3.md`); the Critic's reading of the Lean
against the exercise's words before any proof search, the job ending there if it objects that the Lean says less than
the exercise; the statement frozen before the prover sees the answer; the proof, with the answer as the prover's
notes, through the certificate check of R-5 (the comparison need not wait for it: a file the kernel compiled is compared
at once, and `answered` is drawn dashed until the check accepts it, R-272 in `3-statements/marks.md`); and the Critic's
comparison of the answer with the accepted proof, each
step of the answer labelled holds, nitpick or gap and each missing step a gap, located and held back as R-227 says.
When the statement stands and the prover writes no proof, the Critic MUST still compare the answer, with the exercise
and its frozen statement alone, told that a proof Lean could not write is no evidence against the answer; that
comparison is recorded `unproved`, names no certificate, never counts towards `answered`, and the row MUST say it is
not backed by a Lean proof. The feedback follows the answer, not how hard the exercise is to write in Lean, and the
row MUST NOT say that the answer failed when only the Lean did. The fold MUST compute `answered` by the rule of `3-statements/marks.md` (a gap withholds it; nitpicks never do, and are
shown under it; a step that holds is no remark; a remark withholds it only on an exercise that asks for an argument,
R-286), and otherwise the row's small print MUST say which part failed, where
in the answer, and offer Hints. Before the first Check answer it says "Write a note and tap Check answer to answer this
exercise".

### R-227 · Check answer locates a gap in the learner's words and keeps its solution until asked

The Critic's comparison (R-148) MUST go through the answer step by step, in the learner's order, and give every step a
verdict, holds, nitpick or gap, pedantic about each step's justification; "trivial", "obvious" and the like are
accepted only for a step a reader at the exercise's level writes out at once, never for the step that carries the
exercise, and an answer with no argument for a part gets one gap saying so. Each item MUST quote the learner's words
at its place, kept only when code finds the quote in one of the notes, whose name it then records; it MUST say the
kind of fault without its remedy and, for a false inference, MAY give an instance on which it fails (said in the row's detail
to be the Critic's, not checked by a program). A gap's missing step and how to mend the answer MUST be written apart and
held back by the server from every reader (the row's detail, the small print, the Chair and its copy of the records, the
report, the hint) until the mathematician taps Show the missing step on that gap (a `reveal`, which only the
mathematician writes and which changes no mark). Asked in the conversation to check an answer, the tutor MUST quote
the place and say the kind of fault, and give the missing step only when asked for it. Gaps recorded before this
requirement are shown as they were.

### R-149 · A learning report on a tutor page

Report on a tutor page MUST write a learning report by the pipeline of R-137 to R-142 (`5-agents/report.md`): why (the
motivating page or paper and the first answers), what was covered (the syllabus), what the exercises showed (marks,
hints taken, nitpicks and gaps), and the sources; the motivating page's report MUST cite the tutor page by reference.

### R-151 · Every result the tutor states is a claim row the server writes, with a label

On a tutor page every result the tutor states as a Theorem, Proposition, Lemma or Corollary MUST be a claim row the
server writes, labelled derived (proved in the reply), remembered (with where it is found and the publication's
parts, as R-150 asks of the Genius) or assumed, and the result's heading MUST name its row. The heading is a line that
begins in bold with the word Theorem, Proposition, Lemma or Corollary (`**Proposition 2.2** (c3)`), indented or inside
a block quote as well, never a `#` heading or a list item: code finds a result by that form alone, and the tutor is
told to give the heading a paragraph of its own. A row MUST hold one
simple result: one statement with its hypotheses, which one proof establishes. A result in several parts is one row per
part, and a converse that fails, or any statement shown by a counterexample, is a row of its own. The reply's prose MAY
state the parts together; its heading then names every row it states, in the order of the prose, and the text names
each part's row where it states that part. Code MUST check every heading: a reply with a heading that names no row is
sent back once, and a heading still without a row is said under the reply as not checked. Every row a heading names is
bound to it, and each derived one is proved on its own (R-153). A result row the reply no longer states after a revision is offered to be forgotten.

### R-152 · A tutor's remembered results are looked up before the reply is shown

Every remembered result of a tutor reply MUST be looked up by the Librarian, as a Genius step is (R-59, R-150,
`5-agents/librarian.md`), before the Critic reads the reply and before the reply is shown, and the Critic MUST be
told, row by row, what was found: a verbatim passage, the record without a passage, the parts that differ, or nothing;
a result past the turn's cap of lookups (`remembered_lookups`), or on an installation with no Librarian's model, is
told as not looked up, never as nothing found.
The mathematician's message is the tap under which these lookups may go outside with the consent to literature
search; a follow-up of the Chair's own looks in the zbMATH mirror only. A reference not found or differing in a part
the reply relies on is a gap, and draws the one revision. What was found goes on the row at once: a verbatim passage
both readers take the same way makes the row `known` ("remembered by the tutor, confirmed"); otherwise its small print
says what was found.

### R-153 · A tutor's derived results are proved by the workspace, unsigned

Every derived result of a tutor reply MUST be proved by the workspace after the reply is shown, in a job on the row's
`exercise` lane that code starts, never the Chair (R-104) except in a Fix (R-265): its statement by the page's statement stage, the Critic's
reading of the Lean against the row's words in place of a signature, then the proof along the same path as a Prove
tap (`4-proof/proof-search.md`): the Lemma retriever, the proof search with the search on the negation beside it, the
plan of hidden steps when the search stops, the certificate check and the Critic's breakdown. What the reply says
under the result's heading MUST be given to the prover and to the planner as the row's notes. The row is `proved` or
`refuted` by the rule of `3-statements/marks.md` with that reading for the signature, its small print saying so
("Critic agrees with self-signed tutor claim"); a refused reading ends the job, the small print says "Critic rejects
self-signed tutor claim." and the panel the Critic's reason. A refused reading, and a job that ends without a proof (no
statement compiled, or the search and the plan ended without one), MUST be shown with a warning sign: the refusal is a failsafe working, and the row may be wrong as the tutor wrote it. The mathematician MUST NOT be offered to
sign, formalise, re-formalise or prove a derived result, and the server MUST refuse their signature and those taps on
it: a learner cannot judge a formalisation of what they are learning, and a signature would take the place of the
Critic's reading, even over a refusal. The row's panel shows its Lean as not signed and says that the workspace checks
it on its own. A statement the Critic agreed with MUST be
reused only while it passes the statement gates of R-154 (`3-statements/sign-off.md`); one that fails is refused with
their reason, and the result is stated again. Nowhere else may a statement go unsigned into a proof search for
`proved`, except where `8-invariants/invariant-3.md` says so.

### R-265 · Fix: the Chair makes a tutor page's teaching material consistent

A tutor page MUST show one banner while its teaching material has a problem and no Fix runs: "Potential problem with
teaching material detected. Advice: choose more capable models and click Fix", with Fix. A problem is a row with the
warning sign of R-153, a derived result whose statement rests on a definition that is gone or read anew since, or a
name with two definitions (R-160); on a tutor page this banner takes the place of the pending page's bar and its
Revise. When the page's models have not changed since the newest problem appeared, Fix MUST ask once whether to go on;
it never blocks. Fix starts a `fix` event of the mathematician's, which the server refuses on a page that is not a
tutor's, with nothing to fix, or while a Fix runs. It gives the Chair the goal of bringing the material into a
consistent form, on the page's models: it MUST accept what the Chair changes in advance, so that a row the Chair
proposes to forget in a round of Fix is forgotten by the server at once (a definition other rows rest on is not); the
Chair writes rows as in any turn, and MAY start `verify` on a derived result, which states it again rather than
reuse what the Critic agreed with before. A Fix runs in rounds, at most three, each a Chair turn whose re-checks and
verify jobs end before the next round starts; it MUST end, with a `fix` event of the driver's and a summary by code in
the thread (what was forgotten, written and proved, and what is still wrong), when no problem is left, when the rounds
are used up, when a round changed nothing, or when the mathematician stops the Chair. No model sets a mark or signs
in a Fix (invariants 1 and 3), and the page stays usable while it runs (invariant 8). The learner's notes and answers
are kept; an answered exercise whose statement rests on a definition gone or read anew since is `open`, its small
print saying so and asking for Check answer again.

### R-283 · The lesson stands in the margin as the syllabus's sections

On a tutor page the margin MUST show the lesson as the syllabus's sections (R-146), in the syllabus's order, and not
as an exchange of messages:

- A taught section is the tutor's text with its rows set in by code: where a reply's paragraph is a heading that names
  rows the reply wrote (`**Proposition 1.3** (c1)`, `**Definition 1.1** (d1)`), the rows themselves stand in its
  place, each with its own statement, mark and parts, set in by code and never by the tutor's words (invariant 1); the
  rows of the section its text does not name stand at its end. The tutor is told to name its rows and not to state
  them again; where an older reply did, on the heading's line, the row's statement takes the place of that line, and
  the lines after it (a proof) stay. The reply's first `#` heading is the section's title and is left out; any other
  heading stays.
- What the tutor says to the learner (the check question, what comes next) is not lesson text: it is what follows the
  reply's last line of three dashes or more alone, outside a displayed formula or a fenced block, and it folds at the
  section's foot with the learner's messages, "the conversation with the tutor on this section". A reply without such
  a line is lesson text whole; so is one whose last such line is followed by a heading that names rows, as an older
  reply that used the line as a separator. A reply stopped or failed is said in that conversation, never as lesson
  text, and a reply's offer to forget a result it no longer states (R-151) stands in the section after its text.
- A section not taught yet is its title, "not taught yet" and its two taps, Teach me this and An exercise on this. What
  came before the first section, the intake, is one fold over the sections, open until the syllabus is written.
- The section being taught, the one of the newest reply or message, ends in the tutor's next step and its alternatives
  to tap (R-145), the tutor's wait with its Stop while it writes (R-110), and the learner's line, in which what is
  typed is a message of the lesson.
- The learner's notes that answer an exercise fold under it, "your answer · n notes, read from your ink". The rows the
  lesson does not hold, the learner's own and the syllabus row, stand after the sections, unplaced.
- The Critic's reading of a reply (R-145) shows in its section where it objects, and folds at the section's foot with
  who wrote the reply, its model, seconds and cost.

A step's section is the one its rows name; else the section of the "Teach me this" it answers; else the section of
the step before it. The layout MUST come from the page's record alone; no model is asked for it, and a page recorded
before this requirement is laid out by the same rule.

### R-284 · The Chair beside the lesson: a conversation of its own on a tutor page

On a tutor page the Chair's panel MUST hold a conversation of its own with the Chair as it is on a research page,
beside the lesson, which stands in the margin (R-283): opened from the toolbar or its grip, as on any page, it shows
only that conversation.

A message sent there, the reply to it and a Stop tapped there MUST say `aside` in the record; the server refuses
`aside` on a page that is not a tutor page, and a tap on a reply's offer is a message of the conversation that reply is
in, whatever the tap says. The Critic's reading of such a reply, and the message that asked for it, belong with it, as
does a notice of the workspace's (R-107), which is about the installation and not the lesson.
Every other message, reply and stop is the lesson's, so a page recorded before this requirement is one lesson.

A turn on an aside is the Chair's own (`5-agents/chair.md`): its register, its scope (R-104) and its tools, without the
tutor's skill, its tools, its step and the Critic's reading before a reply is shown. It is told the lesson so far as
the tutor's conversation, and its own conversation beside it; the tutor is told the lesson and not the asides. It MUST
NOT teach the lesson's next step, change the syllabus or the learning plan, or set an exercise, and it MUST NOT give
an exercise's solution nor a step a check holds back (R-147, R-227); it says that the lesson is where the tutor is
asked. Its replies are no step of the lesson, count for no section taught (R-146) and answer no question of the
intake.

The two conversations MUST each have a turn of their own in the driver: a message to the Chair neither stops a step
of the lesson nor waits for it, and Stop ends the turn of the conversation it was tapped in. The live count of a turn
shows where its conversation is, the lesson's in the section being taught. The fixed question "Where am I on this
page…" (R-102) is asked of the Chair, beside the lesson; "learn from this" (R-116) is not offered on a tutor page. A learning report
(R-149) gives both conversations in order, the asides said as such.

### R-285 · An answer typed in the conversation is checked, never judged there

When the learner's message in the tutor's conversation answers an open exercise of the page, the tutor MUST NOT say
that it is right or wrong, in whole or in part: only Check answer judges an answer (R-148). It says that Check answer
checks it and offers one tap, the button "Check this as my answer to w1" (the exercise's identifier). It may still
answer questions about an exercise and give hints. That the reply judges nothing rests on the tutor's instructions
(`agents/skills/tutor.md`), since no rule in code reads a verdict in prose reliably; the tap's effect is code's.

The tap is the learner's (R-104): the server takes the words of the message the proposal names, which code sets to
the learner's own message of that turn and never to a model's choice or rewording, and puts them on the sheet as typed
text in the learner's name, a typeset object as the text tool writes one (`2-page/typed-text-and-keys.md`), whose
words the server checks against the log, under the exercise's ink, or where the view is empty when the exercise has none; on it a note about the exercise, the learner's words as they
typed them; and the learner's Check answer on the exercise, as their tap on its button would. No model is called
between the tap and the check other than those Check answer makes. The tap returns at once, and the wait shows on the
exercise's row as Check answer's does (invariant 8). A proposal is taken once; a reply that answers no message of the
learner's offers no such tap.

### R-286 · Check answer judges an answer against what the exercise asks

The tutor MUST say, when it writes an exercise, what it asks for (`asks` on the row): `object`, an object or a value
("give", "compute", "which", "find"), or `argument`, an argument ("show", "prove", "explain why"). A row without it
asks for an argument, so pages recorded before this requirement fold as they did.

On an exercise that asks for an object, the Critic's comparison (R-148, R-227) is told so, and a justification the
learner did not give, which the exercise did not ask for, is a `remark`: what a fuller answer would add, with how to
add it. A wrong object, or a false step the learner did write, stays a gap. Whether an item withholds `answered` is a
fixed rule in code (`server/tutor.withholds`): a gap always; a remark only on an exercise that asks for an argument,
where the Critic is not offered the label and a remark is recorded as the gap it would be. So a remark gives the
Critic no power it lacked: as before, it may withhold the mark by a gap and never grant it. On the row the remarks
stand after the comparison's verdict, in a fold, shut, headed "For a fuller answer" (with the count when there are
more), and the small print of an `answered` exercise points to it. On an exercise that asks for an argument nothing
changes.
