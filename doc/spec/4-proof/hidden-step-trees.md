---
title: The tree of hidden steps and the residue
order: 40
---
# The tree of hidden steps and the residue

A proof plan has more steps than a mathematician wants on the page. The steps of the selected answer that were not
adopted are **hidden steps**: stated in Lean, attacked, searched and, when stuck, split into lemmas, all out of sight,
in a tree under the row. The page shows one row and, in its detail, the tree folded like a file tree. Nothing in the
tree is signed and nothing in it carries a mark: only the row's own proof, put together from the tree's closed steps,
goes to the certificate check against the row's signed statement. What stays open at the end becomes one **residue**
row, derived by code. This module specifies the tree; the plan it starts from is `4-proof/proof-plans.md`.

## Design

<figure class="shot-taken"><img src="../figures/fig-15-hidden-step-tree.webp" alt="Figure 15"><figcaption>Figure 15. A row's detail with its tree of hidden steps. <i>Shown: Calculus page 8, row c4: 45 hidden steps, five of its plan's steps shown, the first open, and the row's own plan open on its four lemmas; no recorded node is "= cN", at work, false or stopped.</i></figcaption></figure>

The mathematician sees the tree in the row's detail (R-181) and, in the row's small print, how it stands (R-180,
R-192). No row ever shows a node as `refuted`: a false step is a fact about the plan, told to whoever made the plan
(R-178).

Prove on a row with hidden steps starts the tree (R-177): the hidden steps are stated in one call that also writes
the plan's proof, Prove is started on every condition, the plan is compiled as one file, and every step the plan's
proof names is searched at once, each as a node (R-194 in `4-proof/proof-plans.md`).

The life of a node:

- **compared** by the kernel with what the page already has; a match closes it without attack or search (R-188);
  else **decided** as stated when a deciding tactic closes it alone, which closes it the same way (R-70 in
  `5-agents/lemma-retriever-and-lean-tools.md`);
- **attacked** by the Critic before its search (R-178; `5-agents/critic-and-attack.md`);
- **searched** as any statement is, a briefing turn, compile turns, the name check (R-179;
  `4-proof/proof-search.md`); in at most four rounds of ten turns, each a fresh context, a row's rule; with a cheaper
  prover alone first, then up to three times more, each with a cheat sheet written after the round before failed
  (`4-proof/prover-model-and-toolkit.md`); it may pull the page's closed facts (R-208);
- **planned** into lemmas one level down when its search stops (R-179);
- **closed** when its file compiles, or when the lemmas its plan's proof uses have closed (R-179).

A step taken as false ends the plan, and the Genius is asked for a new one at once (R-192, R-193). Steps the row's
proof turns out not to need are stopped and shown **not needed** (R-191). A sound proof of a claim stops every other
attempt on it (R-207). A step a failure left open runs again at the next Prove (R-190). What stays open becomes the
residue row (R-180).

## How it works

How a tree stands is computed from the page's records, and nothing about a node is a mark
(`8-invariants/invariant-1.md`). Only signed statements are ever certified: a node gives a proof to a signed row and
is never certified itself (`8-invariants/invariant-3.md`). Each node's search is the proof search of
`4-proof/proof-search.md` with its own file, the plan's toolkit above it where there is one, and the plan's other
steps as stubs. Writes that depend on another node's state (a closure by comparison, a toolkit addition, a
restatement with its adapted proof) are made under the tree's lock, against the tree as it then stands
(`6-runtime/concurrency.md`, `8-invariants/invariant-9.md`).

The row's proof is put together by code from the plan's proof and the files of the steps it uses, read by Lean, and
only then sent to the certificate check; a refused assembly whose steps are all closed makes no residue and asks for
no ideas (R-219 and R-257 in `4-proof/assembly-and-reuse.md`).

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Formaliser → the hidden steps of a row | The row's signed Lean, the conditions' signed Lean, the page's definitions in Lean, the aliases to write out, the page's assumption names, the hidden definition steps' words, the answer's short form, and each hidden step's words and hypotheses, with its uses by theorem name and what the claim follows from. The Lean and Mathlib tools, `lean.try` among them (R-189). It writes the plan's proof as well, and is asked again twice with the compiler's verdict on the plan as one file (R-194). An answer told here carries what changed since it was written in the rows it names (R-221). | The page index, the notes, the Critic's objections (the search is told those). |
| Formaliser → a refuted hidden step stated again | The step's words, its Lean, the confirmed counterexample, or the planner's reason that it cannot be proved as stated, said as checked by no program, and its drift lines against the signed assumptions (R-178). A restatement that no longer fits the plan is adapted once (R-206) and otherwise refused. The answer carries what changed since it was written (R-221). | The page, the rest of the tree. |
| Formaliser (prover) → a node of the tree | The node's Lean; its own step with the Critic's objections on it, then the row's route; the notes on its step, then the row's notes; how many steps and lemmas the kernel closed under an earlier plan, where there are any; that a step it finds false is said so in words, which ends its search and, in the step's first round, is put to the test (R-131, R-178), and after that is read by a planner that plans the step; the briefing tools, `page.closed_facts` among them (R-208). | The other nodes, the tree's state, any conditional proof. |

## Requirements

### R-177 · Prove on a row with hidden steps starts its tree
Prove on a row with hidden steps MUST start its tree: the hidden steps stated in one call, which also writes the
plan's proof (R-194), each a top-level theorem stating all its own hypotheses and inheriting none of the page's
standing assumptions (R-172 in `3-statements/definitions-and-assumptions.md`), aliases of page definitions written
out, a notion of its own named after it, at its first statement and at every restatement; Prove started on every
condition not `proved` or searching, each a row of its own whose search is its own job; the plan compiled with the
conditions and the hidden steps as stubs (R-91, R-194). No step of the tree MAY become a row. Work done on a
statement and an answer MUST be kept with them: a new selection governs the next Prove only. Stop on the row stops
its search and its tree, not the conditions' own searches; the row signed anew ends the tree, its nodes shown
superseded.

A lemma whose proof the planner wrote in a file it compiled, and which compiles in the plan's file, is kept with that
proof and MUST NOT be attacked or searched: the kernel has accepted it under its own hypotheses. Kept with a proof
that names sibling lemmas, it closes by code once they do; if a sibling it names is stated again, its proof is
compiled again, and one that fails makes it an ordinary node.

### R-178 · Every node is attacked before its search
Every node MUST be attacked before its search (the Critic, a counterexample confirmed by a second program), except a
lemma kept with its proof (R-177) and a node closed by comparison (R-188). Refuted once, it MUST be stated again once,
told the counterexample and its drift lines against the signed assumptions (R-173), and told to keep the conclusion
the plan's proof applies; stated again, it MUST take the type hash Lean reads for its new statement, or none when
Lean gives none, never keep its old statement's; refuted again, or refuted with no restatement that compiles, it is false, its
counterexample tried against the statement its plan is for (confirmed, the negation of that statement is searched,
R-93), and the false step goes to whoever made the plan: the Genius at the next Ideas, or a node's planner, which
plans again once. A hidden step whose first-round search ends by the prover's decline (R-131) MUST be attacked once
more in that run, the prover's argument given to the attack as a lead and nothing more: a counterexample a second
program confirms is taken as at its first attack, and without one the step goes on to its second round and its plan as
after any failed first round. A step its planner finds false or unprovable as stated is stated again once in the same way, told the
planner's reason and that no program checked it. No row MAY show a node `refuted`. A step taken up again after it had
passed its attack is not attacked again.

### R-179 · Four rounds of ten turns, planned when stuck, three levels, twelve lemmas
A node MUST be searched as a row is, for at most 10 turns a round, in at most four rounds, each a fresh context (R-114;
`[formal] contexts` and `[formal] context_turns`; with a cheaper prover each round after the first after a sheet
written from the round before, R-196), and planned when stuck by R-115's planner, its lemmas nodes one level
down: at most 3 levels under the row, at most 12 lemmas a plan. A planned node closes when the lemmas its plan's proof
uses have closed, followed through the kept proofs of R-177 and checked after every closure, its file put together
from theirs; the lemmas its proof does not use are never started, and those still at work are stopped and shown
unused. The row's own plan rests on the lemmas its proof uses only. A node compiles; it is never `proved`: only the
row's assembled proof goes to the certificate check, or the proof of an adopted step the node states (R-188). How many
nodes search at once is bounded by the kernel's slots.

### R-180 · The residue row; how the tree stands
For example (illustrative): row c4's tree ends with two leaves open, one stated as `(x : ℝ) (hx : 0 < x) : f x < 1`
and one as `(n : ℕ) : g n ≤ n`. Code makes one residue row, c9, stating `(∀ (x : ℝ) (hx : 0 < x), f x < 1) ∧
(∀ (n : ℕ), g n ≤ n)`; nobody signs it. If c9 is `proved`, c4 is assembled from c9's proof, the first leaf by `.1`
and the second by `.2`, and certified against c4's own signed statement.

When the tree ends with leaves open, or a Stop ends it, every closure MUST be checked once more, and a row whose proof
is complete by then is assembled and certified. Otherwise the open leaves, or the nodes that stand for them (below),
MUST become one residue row: the conjunction of their statements as stated, each closed over its own hypotheses, a notion a leaf states above its theorem stated
once above the conjunction; derived by code, read back, attacked, never signed. Its statement stands in for a
signature only when the mark rules derive the same Lean from the leaves again, as they derive a negation, and its
`proved` says "derived by code, not signed". A `refuted` residue says the route is dead; the row it serves stays
`open`. Proved, the row is assembled from it, each leaf by projection, and certified against its own signed
statement. A notion of a leaf stays inside the residue and is not promoted to a definition row. A Stop's residue is
written after the stopped job's cancel, and the cancel MUST NOT take back its statement or the stopped job's
conditional proof it finishes (R-76): the row stays, and so do the statement it stands on and the proof the row is put
together from.

A residue MUST name at most 4 nodes of the tree and hold at most 2 000 characters (the notions counted; both chosen,
not measured, to keep a residue one statement a mathematician can read). The limit is on nodes, not on leaves: a step
that could not be proved is planned into lemmas, so the tree that got furthest ends with the most leaves. Where the
open leaves are past either limit, a planned node MUST stand for every leaf open below it, its statement in their
place, one node at a time until the residue fits: among the nodes that stand above two or more of the residue's nodes,
the one that sets aside the fewest closed lemmas for each node it takes away, then the deepest. What was open below a
node taken this way is shown **not needed**; its closed lemmas stay closed facts of the page (R-208). A node that rests on an adopted step, or keeps a proof of its own, is never taken in its
leaves' place. When no node above is left to take, or when two nodes state one notion differently, no residue is made:
the Genius is asked for ideas again, told what failed (at once when the tree ended by itself; as an offer after a
Stop).

The row's small print MUST say, computed from the records, how its tree stands: at work (closed of all), closed and
waiting for adopted steps, `proved` on condition of its residue row (named, with the steps left and "prove it to
finish"), or ended open (the steps open, why no residue, and the answer the Genius was asked for); beside any mark the
row has. The residue's small print MUST name the row it finishes, and its leaves in the row's detail MUST name the
residue row. An answer asked by the workspace MUST say why in its detail, with the steps it was told were left open.

### R-181 · The tree in the row's detail
The row's detail MUST show its tree as a file tree: every node a title of about five words, never Lean, its state,
seconds and cost; a tap shows its Lean and the prover's last file. The tree is folded, every node closed until tapped
and its lemmas drawn only while it is open, and what is open MUST stay open as the detail is drawn again. An open node
shows its read-back, generated from its Lean when it is stated and again when it is stated again, above its Lean. The
lemmas of the row's own planner are a group of their own after the answer's steps, titled after the row ("c5's own
plan"). Nodes are not promoted to rows.

### R-188 · Nodes compared by the kernel with adopted steps and closed facts
The kernel, not a model, decides whether two statements say the same. Every node MUST be compared, before its attack
and again when it is stated again, with the adopted steps whose statements share most of its names, operators and
numerals (at most two): by the kernel, each way, a fixed bridge of tactics stating the one from the other. A node
stated from an adopted step is ready once that step is `proved`, its file the step's accepted proof and the bridge; an
adopted step stated from a node that compiles is sent through the whole certificate check with the node's file and the
bridge, on its own signed statement, and the Critic writes its breakdown. The detail says "= c4", "follows from c4" or
"gives c4" beside the node.

The comparison MUST also run, one way, with every closed fact of the page:

| When | What is compared | With |
|---|---|---|
| a node is stated | the node | the closed nodes of every tree on the page and the `proved` rows (a match closes the node by that proof, never attacked or searched) |
| a node closes | the node | every node still at work on the page (its work stopped, it is closed by that proof, under the tree's lock) and every signed row not `proved` |
| at Prove, beside the Lemma retriever | the row | the closed nodes of every tree |

Candidates are found by code, in this order:

1. an equal hash of the elaborated statement's type, of the same toolchain only (R-220);
2. then at most four by the words of their conclusions, hypotheses and the binder or ∀ form aside.

A node resting on adopted steps is left out before any compile. A closed node's proof is joined after its plan's
toolkit (R-197), which its proofs may use, as the row's own assembly joins it. The bridge introduces
binders, and unfolds the page's definitions and `one_div` where the plain bridge fails. A bridge that does not compile
is said in the central log with Lean's first error. A row proved so MUST say in
its detail the tree and step its proof came from.

### R-189 · The call that states hidden steps has `lean.try`
The call that states a row's hidden steps MUST have `lean.try`, and so MUST each of its two retries of a step refused.

### R-190 · A step a failure left open runs again at the next Prove
A hidden step a failure left open (its planner's model did not answer in time, say) MUST be run again at the row's
next Prove, as one a restart or a Stop cut off, the plan above it and its closed siblings kept; one the workspace's
own code failed on twice the same way MUST NOT. A planner whose model did not answer MUST NOT be taken as the
planner's word that the step is false: the step is not stated again for it.

### R-191 · Steps the row's proof does not rest on are stopped and shown not needed
Once the row's search has a proof resting on some of the hidden steps (R-91's conditional proof), every other step of
the tree not closed or false MUST be stopped with its lemmas and shown not needed; it is not an open leaf, not a
fault, not counted among the tree's steps, and the row's next Prove MUST NOT state or run it again while that proof
stands. A step the proof rests on goes on to its end.

### R-192 · A step taken as false ends the plan
A hidden step of the row's plan taken as false (refuted again after its one restatement, or refuted with no
restatement that compiles), or left dead (a lemma of its plan false after its one new plan), ends the plan: every
other step of the plan still at work MUST be stopped with its lemmas and shown stopped, and the row's own search
beside the tree with them, where one runs (a tree whose plan has no compiled proof of the row, R-194). Closed steps and false steps are kept: they are facts. A stopped step is not an open leaf,
no residue is made of a dead plan, and the row's next Prove on the same plan MUST NOT run it again. Inside a step's
own plan the same holds for its lemmas: a false lemma stops the others, and the step's one new plan is given the
lemmas the kernel closed, to use by name, kept under it when it does. The row's small print says the plan ended, why,
and what was kept.

### R-207 · A sound proof of a claim stops every other attempt on it
A sound proof of a claim, whatever its provenance, MUST stop every other attempt on that claim, with a note saying
why, and leave one certificate and one breakdown: a closed node that gives an adopted row its proof stops that row's
Prove, and a row `proved` stops the nodes that say the same. A step adopted during a tree MUST be compared with the
nodes at work. One statement has at most one negation's search at a time.

### R-208 · Closed facts pulled by a running step and by the planner
A running hidden step MAY pull what the kernel has closed on the page (`page.closed_facts`, in its briefing turn):
the other steps of its tree, the steps and lemmas closed under an earlier plan or in another row's tree, and the proved
rows. A file that names a closed fact has its proof put above it by code and carried in its solution, and a step MUST
NOT declare a closed fact's name again. Nothing of them is told unless pulled, except their number: a step of a plan
that follows an earlier one MUST be told how many steps and lemmas were closed before it and that they are to be named,
not proved again. The planner MAY pull them too: `page.closed_facts` lists what the kernel has closed on the page, statements
only, except what stands above the planner's skeleton already (R-187), which it uses by name; a lemma it states as one of them is closed by R-188's comparison when it is stated.

## Not built / open

The races of a proof tree beyond those the requirements above settle are not specified here: see
`6-runtime/concurrency.md`.
