---
title: "Invariant 3 · Statement sign-off before any proof search"
order: 40
---
# Invariant 3 · Statement sign-off before any proof search

A machine-checked proof proves the Lean statement, not the sentence the mathematician wrote. The step from one to the other is the one a kernel cannot check, so it is the mathematician's: no proof is searched for until the mathematician has signed the Lean statement, read back to them in textbook notation. The flow in full is sign-off (`3-statements/sign-off.md`); this file fixes what may never be skipped and the few places where something else stands for the signature.

## The rules

### The sign-off

1. **The sequence.** Prose; a definitions audit; a Lean statement; a read-back generated *from the Lean* in textbook notation; a preamble that adds no declaration beyond Mathlib and the page's signed definition rows, or lists each; the mathematician's signature; the statement frozen; every accepted proof compared with it (R-10 to R-14).
2. **One formalisation.** There is no second, independent formalisation and no agreement check. A statement that does not say what the ink means is corrected in the ink, or by Re-formalize.
3. **Frozen at the signature.** On a signature the workspace server itself freezes the statement as a kernel challenge the prover cannot write (invariant 4).
4. **Candidates inform, never replace.** The Lemma retriever's candidates inform the statement and never replace the signature; its attempt to close a statement with one Mathlib theorem runs only on a signed statement (R-70).
5. **A listed preamble is shown as listed**, each declaration whole, never as an error (R-12). Supporting definitions the statement stage proposes travel with the statement as one (R-134).

### Definitions and assumptions are signed once

6. **Definitions on their own rows.** The definitions a statement uses are listed and shown whole on their own rows, signed once, not in every row's detail. A statement declares nothing of its own: its preamble is zero beyond the page's signed definition rows (R-155 in `3-statements/definitions-and-assumptions.md`).
7. **A standing assumption is signed once, as binders.** A standing assumption of the page ("Let p be a prime with p > 5") is signed once; code puts its binders into the header of every statement whose variables reach it. The mathematician's signature of a claim covers those binders as part of the statement, and what a statement assumes beyond them is shown before that signature and kept after it (R-170 to R-173).

### What is never signed, and why that is safe

8. **Hidden steps and the residue.** The hidden steps of a row's tree and its residue are not signed. They are what the signed row's proof rests on: each states all its hypotheses, is compiled with `autoImplicit` off, and is attacked before any search. Nobody reads a hidden step, and nothing about one sets a mark. Only the row's assembled proof, of the row's own signed statement, is certified (R-177, R-180 in `4-proof/hidden-step-trees.md`). A residue, once it is a row, is a claim like any other, searched without a signature because its Lean is derived by code.
9. **An adopted step proved from a node.** A step the mathematician adopted is a row signed on its own. It may be `proved` from a node of its parent's tree that states it: the node's file and a fixed bridge of tactics go through the whole certificate check against the step's own signed statement. The node itself is never certified; what is certified is the signed step (R-187, R-188).
10. **The plan's proof.** The proof of the row from its hidden steps, which the Formaliser writes with them, is compiled with them as one file before any search and is never signed. The row's signed statement is the one it proves, frozen, and only the assembled proof of that statement is certified (R-194 in `4-proof/proof-plans.md`). A plan's lemma steps carry none of the Genius's labels.

### On a tutor page

11. **An exercise's statement is not signed** (R-148): the learner is the one person who cannot yet judge a formalisation of the subject. The Critic's reading of the Lean against the exercise's words, on another model family and before any proof search, takes the signature's place, and `answered` is withheld when it objects.
12. **The tutor's own derived results** are read by the Critic in the same way in place of a signature (R-153).
13. **A definition row on a tutor page** is read by the Critic against the tutor's words in place of a signature, as an exercise's statement is.
14. **Nothing else.** The mathematician's own rows on a tutor page, and every row on every other page, are signed.
