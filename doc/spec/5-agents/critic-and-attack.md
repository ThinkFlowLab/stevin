---
title: "The Critic: breakdown, second readings and Attack"
order: 40
---
# The Critic: breakdown, second readings and Attack

The Critic is the workspace's referee. It reads what the other agents produced, in a fresh context and on a model of
another family than theirs, and says what does not hold. It may withhold a mark and never grant one. It has one verb
of its own, **Attack**, by which the mathematician asks it to break a row before anyone tries to prove it. This module
gathers the Critic's jobs, each specified where it applies, and specifies Attack (R-98); the breakdown's rule is R-8 in `3-statements/marks.md`.

## Design

### What the Critic may and may not do

- It **may withhold** `proved`, `refuted`, `known` and, on a tutor page, `answered`: without its breakdown a
  certificate is shown incomplete; without its agreeing second reading a passage gives no `known`; with a gap in its
  comparison an exercise is not `answered` (`3-statements/marks.md`).
- It **may grant nothing**. No reading of the Critic sets a mark, and the mark rules do not take its word for anything
  the kernel or a verbatim check decides (`8-invariants/invariant-1.md`). An answer it approved and a statement it
  failed to break are `open`.
- It works in a **fresh context**: it is given the written thing to read and never how it was produced (the other
  agent's conversation, reasoning, tool calls or earlier drafts).
- Its verifying calls run on the **Critic's model**, chosen on the toolbar, which should be of another family than the
  page's model (`6-runtime/models.md`, R-94; R-57).

### The Critic's jobs

| Job | When | What it decides | Specified in |
|---|---|---|---|
| The breakdown behind a mark | After the certificate check passed on a proof of a signed statement, of its negation, or of an adopted step. | A readable account of the proof; without it the certificate is incomplete. | Below; `3-statements/marks.md` (R-8); `8-invariants/invariant-7.md` |
| Verifying an answer of the Genius | Once the answer or Ideas reply is written, while it is shown as an unchecked draft (R-233). | Objections, which stand under the answer; on a claim, suggestions of an easier route for a proof plan. | `5-agents/genius.md` (R-56, R-57); `4-proof/proof-plans.md` (R-195) |
| The second reading of a cited passage | Before any `known`. | Whether the passage states the row, in sense; whether a typeset restatement is faithful; whether a named entry covers the step. | `5-agents/librarian.md` (R-66, R-67) |
| Reading two titles as the same work | When a remembered reference is found only under another title. | Which record, if any, is the work; taken only when it and the Librarian name the same one. | `5-agents/librarian.md` (R-150, R-164) |
| Attack | On a tap, on a claim or a worked example. | One `open` reply. | Below (R-98) |
| Reading a Chair reply | On request only. | A verdict in the thread: agrees, objects or unsure. | `5-agents/chair.md` (R-135) |
| Reading a report's draft | When the Chair has written the page's report. | Objections, each a sentence quoted word for word against the record. | `5-agents/report.md` |
| On a tutor page | Before a reply that states a result is shown; before a proof search on an exercise's or a derived result's statement; after a proof of an exercise. | Objections to the reply; agreement that the Lean says what the words say, in place of a signature; the gaps in the mathematician's answer. | `5-agents/tutor.md` (R-148, R-152, R-153) |
| Definitions | When a definition is formalised or changed. | Whether it is the same notion as a signed one under another name; whether a changed definition is equivalent. A match is a warning only. | `3-statements/definitions-and-assumptions.md`; `3-statements/page-history-and-review.md` |

It also names, when the kernel refutes a claim, the step or hypothesis the counterexample breaks, from which repairs
are proposed (`3-statements/marks.md`, R-25, R-26).

### The breakdown

Every `proved` and every `refuted` mark opens to the Critic's breakdown: what the proof does, step by step, in the
words of the claim (`8-invariants/invariant-7.md`). What the Critic is given is in the Calls table. A proof the Lemma
retriever closed with a theorem of Mathlib is broken down by naming that theorem, with its statement and docstring
(`5-agents/lemma-retriever-and-lean-tools.md`, R-70). A proof certified as modules (`4-proof/assembly-and-reuse.md`)
is read as its parts in order, the helper lemmas the prover added in the order Lean's parser listed them, which is
the order they build on each other; a proof certified as one file is read as that
file. A file put together from the steps of a plan (R-252) is read as that file too, once, after the steps it proves,
each as the page states it, in the file's order; never as each part's own text, since a plan's toolkit is recorded at
each extension, each copy holding the one before, and its parts come to many times the file. A proof that is a
computation, a trivial claim's (R-293 in `3-statements/sign-off.md`) or a statement a deciding tactic closed as it stands
(R-70), is broken down in at most two sentences and without headings: what was computed, why that settles the claim as
stated, and the tactic that closed it; there is no argument whose shape, helpers and Mathlib lemmas could be named.

### Attack

Attack is the request to break a claim or a worked example (a row adopted from a reply included) before anyone proves
it (R-98). The Critic is told to attack as a referee would, in this order:

1. the smallest and the extreme cases;
2. a counterexample by search, through a program in the sandbox and not in its head;
3. a hypothesis the statement needs and does not state, and a reading of a notation under which it fails
   (natural-number subtraction, a sum that starts at 0 or at 1);
4. when the page holds an argument for the row, the step of it that fails.

It does not try to prove the row. The one reply has one of four outcomes:

| Outcome | What the reply holds |
|---|---|
| A counterexample | The witness, given concretely, confirmed by a second program. |
| A hole | No counterexample, but a missing hypothesis, an edge case that depends on a convention, an ambiguity. |
| No hole found | The cases and readings it tried. |
| Nothing found to say | The reason. |

A witness the second program did not confirm goes back to the Critic once, with the reason; one still not confirmed is
never called a counterexample, and the reply says what was reported and why it was withdrawn. With a counterexample or
a hole the reply offers the **repaired statement** (the weakest hypothesis added, the corrected bound) as an item to
adopt, beside its steps.

A confirmed counterexample is evidence, not a refutation. The way from it to `refuted` is the ordinary one: adopt the
witness as an example, formalise it, sign it, and let the kernel prove the negation.

Attack runs beside a proof search, a test or an answer of the Genius on the same row; a second tap on it stops it and
nothing else (`6-runtime/jobs-waits-and-failures.md`, R-48, R-76). It has no money or time limit of its own.

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Critic → breakdown call | The claim's prose, the accepted proof file, the names of its helper lemmas (each declaration once), its axioms. For a file put together from a plan's steps: before it, each step it proves (its item, title and read-back, by its theorem). When the retriever closed it: the declaration of Mathlib, its statement and docstring. When a deciding tactic or the trivial step's tactics closed it: that it was not searched for, and the tactic. For a proof certified as modules: its parts in order, each with what it proves, the parts it uses and its module. | The search's conversation and its failed turns. |
| Critic → attack call | The kind, the prose and the symbols of the row; its Lean statement and read-back when it has one, labelled signed or not. The page index; page pulls and programs (the Experimenter's tool, given the page index and the item) within caps of their own. After a witness that a second program did not confirm, once more in the same conversation: the witness, the verdict and why. On a hidden step whose prover declined (R-178): the prover's argument that it is false, as a lead, not a finding. | Every other reply under the row (the Genius's answer, earlier attacks), the proof search and its turns: an attack reads the row afresh. |
| Experimenter → re-check of the Critic's witness | The page index, the row and its Lean statement, and the witness. | The attack, its programs and its reasoning (R-69). |

The Critic's other calls are listed with the modules named in the table of its jobs.

## Requirements

### R-98 · Attack is worked by the Critic on a lane of its own; one reply; no mark changes

Attack on a claim or a worked example MUST be worked by the Critic on the Critic's model, as a kind of work of its own
(R-48), and MUST end in one reply under the row whatever happens (R-49): a counterexample, a hole, nothing found, or
nothing written with the reason. A counterexample MUST NOT be shown as one until a second program in a fresh context
confirmed it at the witness (R-69). The reply MUST NOT change the row's mark (`8-invariants/invariant-1.md`); a repaired
statement it proposes MUST become a row only by an adopt tap, written by the server (R-55). Attack MUST NOT be offered
on a row that asserts nothing (a question, a definition, a note).

