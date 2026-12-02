---
title: "A proof plan: from the Genius's answer to a compiled graph"
order: 30
---
# A proof plan: from the Genius's answer to a compiled graph

Most claims a mathematician writes are not closed by one proof search. A proof plan is how such a claim is taken
apart: the Genius proposes steps in prose, the Critic reads them as a plan, the mathematician adopts the steps worth
having on the page, the Formaliser states the rest out of sight, and code compiles the whole plan as one Lean file
before a single step is searched. This module covers the plan from the Ideas tap to that compiled file; what happens
to the steps afterwards is `4-proof/hidden-step-trees.md`.

## Design

Every row offers the verb Ideas (`5-agents/genius.md`). On a claim, the Genius's reply is the claim's **proof plan**:
numbered steps, each a claim, a definition or a worked example with a short title, and what the claim follows from
(R-194). The Critic reads it as a plan, not as a finished argument, and may suggest an easier route (R-195). The
Prove forecast stands at its top (`4-proof/forecast.md`).

Every answer and Ideas reply of a row is kept and shown, one at a time, in a drop-down in the row's detail; one of them
is selected (R-175 in `5-agents/genius.md`). The selected answer is the row's plan:

- its **adopted** claim steps are the row's **conditions**: rows of their own, written by the server when the
  mathematician taps adopt on the step, each formalised and signed like any claim (`3-statements/sign-off.md`);
- its other claim and definition steps are the row's **hidden steps**: they never become rows, nobody signs them, and
  they are stated and searched in the row's tree (R-177).

A step becomes a row only by its own adopt: no tap adopts a whole plan and no detail signs several statements at once.

Formalise on the row states the row and its conditions together; Prove waits for every signature and then starts the
row's tree (R-176). Before any search the plan compiles as one file, the claim proved from its steps (R-194). The
plan's proof is never signed: the row's signed statement is the one it proves, frozen, and only the assembled proof
of that statement is certified (`8-invariants/invariant-3.md`). The provers are told the plan (R-182), every plan in
the tree is given the adopted steps (R-187), and when a plan dies the Genius is asked again at once, told what stands
and what failed (R-193).

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Formaliser → the row and its conditions (Formalise on a row with a plan) | The plan as the Genius wrote it, its numbered steps. The items to state, in order: each condition's identifier, theorem name, kind, prose and hypotheses, then the row. The plan's statements already written, as they stand. The page index, as for the statement call; on its first turn it may pull rows with the page tools, and it may look Mathlib up as the statement call does. The rules are the statement call's, word for word, with the rules that make the statements fit together. An item that fails the gates is asked for again alone, in a statement call with the accepted statements beside it. With Sage chosen as the statement stage, each item goes through Sage instead of one call. | The other rows in full unless it pulls them, the Genius's other answers, the literature, the image. |
| Genius → Ideas after an answer | What an Ideas call is told (`5-agents/genius.md`), and: the previous selected answer with what became of each step (adopted, hidden, closed, false with its counterexample, turns spent) and the objections still standing (R-182); the dead-plan report of R-193; every other answer on the row by its route, with the Critic's objections and suggestions (R-195); each earlier plan's last forecast with its sign and its costly steps (R-217). An answer told here carries what changed since it was written in the rows it names (R-221). | The nodes' files. |

The call that states the hidden steps and writes the plan's proof is in `4-proof/hidden-step-trees.md`.

## Requirements

### R-90 · Formalise the plan, Sign and prove the plan (withdrawn)
Withdrawn. It required an answer of the Genius with at least two claim steps to offer one tap that adopted
all its claim and definition steps and stated them in one call, and allowed the statements to be signed together on
one detail. A step becomes a row only by its own adopt; the one call is Formalise on the row (R-176), and the steps
not adopted are hidden steps (R-177). What it said of a refuted statement inside a plan is kept by R-44
(`3-statements/sign-off.md`).

### R-176 · Formalise states the row and its conditions in one call; Prove waits for their signatures
Formalise on a row MUST state, in one call, the row and every condition without a statement, so that the same object
has the same name and type throughout; each passes every gate on its own and is signed in its own detail. A step
adopted later is stated alone, shown the others' statements. Prove on the row MUST be disabled while the row or a
condition is unsigned, saying under the button, as text, "waits for the signature of …"; once all are signed it
starts the row's tree (R-177). A condition the row's statement cannot use MUST show a warning sign of its own.

### R-182 · The prover is given the selected answer; Ideas is told what became of the last
The prover MUST be given the row's selected answer, each step with the Critic's objections still standing on it; a
node, its own step and the objections on it first, then the row's route. A new Ideas MUST be told the previous
selected answer and what became of each step. A note MAY name a step as `c1.3`: the server binds it to the answer
selected when it is written; it goes first to that step's job and is shown on the step, and under another answer it
is said not followed.

### R-187 · Every plan in a tree is given the row's adopted steps
Every plan made in a row's tree (the Formaliser's from the Genius's answer, the planner's after the row's own search
stopped, a node's) MUST be given the row's adopted steps as signed statements of their own rows: told them, with the
instruction never to state one again as a lemma, and compiled with them above its skeleton. A skeleton MAY rest on
adopted steps beside its lemmas, or on adopted steps alone; its proof then waits for their proofs (R-91), and nothing
of it goes into a residue (R-180).

### R-193 · After a dead plan the Genius is asked again, told what stands and what failed
A plan dies when it is still refused as one file (R-194) or when one of its hidden steps is taken as false or left
dead (R-192). After a dead plan the Genius MUST be asked for ideas again at once, without a tap, told the dead-plan report: every
plan a tree ran on for the row and what became of each step; the hidden steps and lemmas the kernel closed, with their Lean,
to use by theorem name, each closed fact once, the plan's own steps first; each false step with its counterexample,
whether it was stated again, and whether the counterexample breaks the row itself (when it does not, the step or its
Lean was wrong, not the claim); the steps that had to be planned into lemmas, as too big for one step, their lemmas
as hints for a split; what was stopped; the Experimenter's checks on the steps; why the row's own search stopped; and
the money per step. The row's detail says why the workspace asked, with the steps it was told were left open (R-180).
Prove on the new plan is the mathematician's tap. Once a plan of the row has died, the row MUST NOT be searched or
planned without a plan of the Genius on that statement again.

The same report MUST be told to an Ideas on a row without a selected answer whose tree came from the planner, as on
the adopted answer of a question. When a residue was refused, the driver's request to the Genius MUST name the open
steps, the residue's statement, the answer the tree ran on and the job whose cost it is.

### R-194 · A plan is a compiled graph
A plan is a graph, not a chain. Each claim step of a Genius answer MUST name the steps whose conclusions its argument
uses, and the answer the steps it follows from at once; a step whose whole content is putting others together is not a
step. The Formaliser states a step that uses others with each used conclusion as a hypothesis, written as that step's
theorem concludes it, and writes the plan's proof: the signed claim proved from the step theorems and the adopted
steps by name, with no `sorry` of its own. Before any search the plan MUST compile as one file (the steps with
`sorry`, a notion of the plan's own once, then the claim with the plan's proof), the claim resting on the steps'
`sorry` and the permitted axioms only: a missing hypothesis, a cycle or a plan that does not reach the claim fails
there, the Formaliser is asked again twice told why, and a plan still refused is dead (R-192, R-193). A step the
plan's proof does not name is not searched. The plan's proof is the row's conditional proof (R-91), in place of the
row's own search beside the tree; every step is searched at once, on its own. A step stated again after a refutation
MUST still fit the plan's proof (R-206).

An assembled proof MAY be certified as Lean modules instead of one joined file (`4-proof/assembly-and-reuse.md`).

### R-195 · Ideas on a claim is read by the Critic as a proof plan
Ideas on a claim is its proof plan, and the Critic MUST read it as one: an objection is a step false as stated, a step
that does not follow from its hypotheses and the steps it uses, a claim that does not follow from the steps it names,
a conclusion used and not named, a load-bearing assumption; a true step only sketched is not an objection, since its
own search proves it. The Critic also judges the route: where a step would be hard to state or prove in Lean with
Mathlib and an easier route or statement exists, it says so as a suggestion, advice the plan may take or leave, shown
on the answer and told to the next Ideas. The plan is revised as an answer is (at most three readings), and an easier
route suggested at the first reading is worth one revision. The Genius chooses the route whose steps are each
straightforward in Lean with Mathlib and offers easier or weaker statements under "Further". The next Ideas is told
every answer on the row with the Critic's objections and suggestions, not only the selected one and those a tree ran
on, so that a new plan does not walk back into a route already shown to fail.

