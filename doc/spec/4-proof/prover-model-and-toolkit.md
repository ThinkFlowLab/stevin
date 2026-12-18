---
title: "A prover model of its own: cheat sheet and toolkit"
order: 50
---
# A prover model of its own: cheat sheet and toolkit

Most of the money of a Prove goes into compile turns: short replies against the compiler, dominated by trial and
error. Plans and ideas need a capable model; compile turns mostly do not. The page therefore has a prover model of its
own, which may be cheaper than the model that plans. When it is, the capable model helps the cheaper one in two ways
that code can check: a **cheat sheet** for a step the prover failed on, and the plan's **toolkit**, compiled theorems
and tactics that the steps need again and again. This module specifies the split of roles, the sheet, the toolkit and
the one automatic repair of a proof after a step is stated again.

## Design

The prover model is one of the page's three models on the toolbar, set in the gear (`6-runtime/models.md`, R-94).
The prover and the planner are roles of the Formaliser, not agents (`5-agents/overview.md`).
"The planner" in this module is the capable model in its role of helping the prover. When no prover model is set,
or it is the planner's own, there is no sheet and no toolkit.

With a cheaper prover, a hidden step is searched alone first, then once more with a cheat sheet the planner writes
from the failure, and only then split into lemmas (R-196; `4-proof/hidden-step-trees.md`, R-179). The sheet is
checked by code against the pinned Mathlib before the prover reads it, and is shown in the row's detail under the
node's Lean. The toolkit is written once the plan compiles, gated and compiled by code, stands above every file of
the tree and first in the assembled proof (R-197). A proof that a restated step or lemma no longer fits is adapted
once by the planner (R-206).

**Why the toolkit is sound.** Trust begins after elaboration. The certificate check builds the challenge without the
prover's code, compares the elaborated statement outside the sandbox, checks the axioms and replays the proof in the
kernels (`3-statements/certificate-and-kernel.md`), and the toolkit is part of the certified file
(`8-invariants/invariant-4.md`). A prover's own file may already contain `elab` and `instance`; the toolkit adds
nothing a prover could not write. Its gate is therefore not the soundness boundary. What it refuses is refused for
robustness: a notation, an instance or an option placed above every file of a tree could change how those files
parse or elaborate.

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Formaliser (planner) → a cheat sheet | With a cheaper prover only, after a step's search failed: the step's Lean and words, the route, the toolkit's listing, the prover's last file and the compiler's last message (its reply as words, with no compiler's message, where it gave no Lean), and whether the prover is given that file again (a row's own search; a hidden step's prover starts without it). One call, no tools (R-196). An answer told here carries what changed since it was written in the rows it names (R-221). | The page, the other nodes, the proofs of the toolkit. |
| Formaliser (planner) → the plan's toolkit | With a cheaper prover only, once the plan compiles, and after a failed search: the claim's Lean, the steps' Lean, the plan's own notions, the toolkit so far, the failed attempt (a reply in words said as such); the Mathlib tools and `lean.try` (R-197). | The page, the nodes' searches. |
| Formaliser (planner) → a proof adapted to a restatement | The statement, its proof as it stands, the lemma as it was and as it is, the compiler's message on the old proof, every lemma as it stands; `lean.try` (R-206). | The page, the other nodes' proofs. |

## Requirements

### R-196 · The page's prover model; the planner's cheat sheet
The prover's compile turns, in every search (a row's, a hidden step's, a lemma's, a negation's), and the
Experimenter's programs MUST run on the page's prover model when the mathematician sets one in the gear, and on the
page's model otherwise; plans, ideas, statements, plan files, the planner, the Chair and the read-backs stay on the
page's model, never the prover's. The planner runs on the endpoint the configuration gives its own role, else on the
Chair's, else on the Genius's; where the configuration gives none of them an endpoint of its own, that is the page's
model.

When the prover's model is not the planner's, a hidden step is searched alone first (10 turns, the plan's toolkit
above the file, no sheet); only after that search failed, and outside the kernel's slots, so that a planner at work
holds no Lean run, the planner MUST write the prover a cheat sheet from that failure and extend the toolkit from
it, and the step is searched again in a fresh context; after each further failure once more, with a sheet written from
that one (four rounds, R-179); a step that fails its fourth round is planned. A row's search does the same between its
contexts (R-114). No search has a sheet before a failure
of its own.

A sheet is written at the reasoning effort of a role of its own (`[agents.efforts]` in `config/endpoints.toml`): the
Mathlib declarations the step needs, tactics, a sketch, helper lemmas worth keeping from a failed attempt, and
pitfalls, in one call without tools, self-contained: the prover does not see the failed attempt. Code MUST keep only
names that exist in the pinned Mathlib or the plan's toolkit, take each statement from the index, not from the
model, say which were dropped and the nearest names that exist, and give the sheet to the prover whole: the planner is
asked to keep it under 16 000 characters and 16 declarations (chosen, not measured, so that it carries in full what
of a failed attempt is worth keeping while the prover reads it whole), and nothing of it is cut (R-111). The
toolkit's listing, its statements and each entry's `use` are given to the prover whole too. The sheet stays in the prover's context through every restart, is shown in the row's
detail under the node's Lean, and the planner that splits a failed step is told it with the prover's last attempt.

### R-197 · The plan's toolkit
When a plan compiles and the prover's model is not the planner's, the planner MUST write the plan's toolkit before any
step is searched: theorems with their proofs and tactic macros, named after the row, which the steps need again and
again, such as an identity of the plan's own notions or a tactic for its arithmetic. An entry MAY also be a
metaprogramming one in the tactic category (`def`, `syntax`, `elab`, simprocs), named after the row. Code admits only
these kinds (no notation, term-level syntax or macro, rule, instance, attribute or option), no `sorry`, `admit`,
`native_decide` or `axiom`, compiles them on the page's definitions and the plan's own notions, every theorem on the
permitted axioms, drops an entry that fails, and sends the toolkit back to the planner once with what it dropped. Which kinds an entry has, its names, attributes and syntax category are read by Lean's parser; what is inside it (a `sorry`, `native_decide`, an axiom, a reference to code that runs outside the kernel such as `IO.Process`) by its compile, never by the words of its text. It
has no bound on entries or length but a ceiling of 400 000 characters, far above any toolkit written (tens of thousands of characters), since the file is
compiled above every prover file of the tree and its listing is in every prover's context; how long a toolkit should be
for how hard a proof is not measured.

Every search in the tree has the toolkit above its file and is told its entries by name, without proofs; the
assembled proof has it first, so the certificate check sees it whole: it is part of the certified file. After a
failed search the planner may add to it, never changing an entry. What several nodes add at once is merged under a
lock onto the toolkit as it then stands, and the assembled proof takes the union of the plan's toolkits. A tree taken
up again with a cheaper prover and no toolkit has one written first.

### R-206 · A proof adapted once to a restated step or lemma
A step or lemma stated again, after a refutation, that no longer fits the proof above it (the plan's proof for a
step, the node's proof for a lemma) MUST have that proof adapted once, automatically, by one planner call, its closed
siblings kept as they stand; the adaptation is checked as the plan's proof is (it compiles as one file, R-194), and
only when it fails is the restatement refused. The check, the adaptation and the write are one step under the tree's
lock, so that two siblings stated again at once see each other.

