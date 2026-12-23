---
title: From prose to a signed statement
order: 20
---
# From prose to a signed statement

Before any proof is searched for, the mathematician must agree that the Lean statement says what they meant. A proof of the wrong statement is worthless and looks exactly like a proof of the right one, and a model that writes both statement and proof can make the statement easy. So the statement is written first, read back in a textbook's words from the Lean itself, checked by gates in code, signed by the mathematician, and frozen; every proof the kernel later accepts is compared with the frozen statement. This module specifies that path. Its invariant is `8-invariants/invariant-3.md`.

## Design

**What is formalised.** Formalise is offered on claims and worked examples, whose statement is a theorem, and on definition rows and assumption rows, whose Lean is signed once and shared by the page's statements (`3-statements/definitions-and-assumptions.md`). A question has no statement until an answer is written as a claim (R-183). A diagram is described, never formalised. Formalise on a claim first formalises the definition and assumption rows before it (R-184).

**The statement stage** is whichever pipeline the gear puts in force, Sage or the Formaliser (R-134); under either it is the Formaliser's work, Sage being one of its roles (`5-agents/overview.md`). Both read the page the same way, pass the same gates and end at the same sign-off. An ambiguity in the ink reaches the mathematician as gaps in the row's detail, not as a question (R-13); a question with a fixed set of answers is a tap choice there.

**The detail** of a formalised row shows three things side by side (Figure 3): the mathematician's own ink or prose; the read-back (R-11) with the definitions audit under it; and the Lean statement with its indicators and buttons. The definitions audit lists each library notion the statement uses, with its meaning in one line, and the page's definition rows the statement rests on by identifier; a definition proposed with the claim is shown in the claim's detail with its own read-back and its own Sign (R-155). Above the Sign buttons stand the warnings: the preamble indicator (R-12), "⚠ Not in Mathlib as such" (R-47), and what the statement assumes beyond the signed assumptions it is under (R-173). Beside disabled Sign buttons the detail says what they wait for.

<figure class="shot-taken"><img src="../figures/fig-3-read-back-and-sign.webp" alt="Figure 3"><figcaption>Figure 3. The read-back and Sign: what the mathematician reads before signing a statement. <i>Shown: Calculus page 6, row c9, a statement of the Formaliser's; no recorded unsigned statement reads back "Under a1, a2:" or names Sage. The page was served without its kernel, sandbox or agents, so the status strip, where it shows, reads them as unreachable.</i></figcaption></figure>

**The gates.** A statement reaches the row's detail only when it has passed every gate. A gate is code, not a prompt; each refusal is a reason given back to the statement stage, which tries again.

1. It compiles, with `autoImplicit` off (R-186).
2. It declares nothing of its own: code puts its file together (R-155, R-171).
3. Its shape is one the workspace can freeze, read back and negate (R-154).
4. It is not trivially true (R-46).
5. It is not a statement the mathematician rejected (R-44).
6. No counterexample of the page refutes it (R-44).

Where Mathlib lacks a notion that cannot be defined from what it has, the stage writes no statement but a gap (R-47), checked by search before it stands (R-132). The gates are a warning and not a guarantee: a statement can pass every one and be false or beside the point. The signature exists for that.

**The buttons.** Sign freezes the statement (R-10, R-14); Sign and prove also starts the search; Re-formalize asks for the next version; Withdraw takes unsigned statements back (R-44). A statement that does not say what the ink means can also be corrected where the error is: in the ink, lassoed again. A signed statement can still be false: the search on its negation, derived by code and never signed, is in `4-proof/proof-search.md` (R-93).

**Where the signature is replaced.** On a tutor page an exercise's statement, a definition row and the tutor's own derived results are not signed: the Critic's reading of the Lean against the words, before any proof search, takes the signature's place (`5-agents/tutor.md`). Hidden steps of a row's tree, the plan's proof and a residue are never signed (`4-proof/hidden-step-trees.md`, `4-proof/proof-plans.md`). Everything else is signed as specified here.

## How it works

A formalisation is one background job on the row's formal lane (`6-runtime/jobs-waits-and-failures.md`); a second tap on the verb stops it and withdraws what it wrote. The job's statement event carries the Lean, the read-back, the audit, the gaps, the version, the temperature and the pipeline. The fold derives from the log which statement is the row's newest, which is signed, and which are rejected.

On a signature the server asks the kernel service to write the challenge, and the row's small print reads "signed · freezing the statement" until the kernel answers. Every declaration of a page lives in the Lean namespace `Page`, so that a page's names never clash with Mathlib's; the theorem's full name, `Page.` before it, is written in one place, the kernel client (R-155).

What a formalisation job proposes is decided at the write, against the page as it then stands (R-198, R-199 in `6-runtime/concurrency.md`).

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Formaliser → statement call | The kind, the prose and the symbols of the claim. The page index: every definition (identifier, short name, prose, symbols), the mathematician's notes for this row, one line per other row. The page's signed definitions in Lean, which code puts above the theorem. The Lemma retriever's candidates (declaration, statement, docstring). The theorem's name. On a Re-formalize, right under the claim: the rejected statements and why (R-44). On its first turn it may pull rows with the page tools; it may look Mathlib up (`mathlib.search`, `mathlib.get`, at most six calls). The conversation continues for at most three attempts, each rejection being a gate's reason. After a gap whose notions a search finds, what was found, once (R-132). | The other rows in full unless it pulls them, the Genius's answers, the literature, the image. A Re-formalize starts anew at another temperature. |
| Formaliser → statement call, under assumptions | As the statement call, with the page's assumptions listed on their own (prose and signed binders) and what they are to this row: a claim is under each whose variables it uses and writes only what it adds; a step states its own hypotheses, in the assumptions' names and Lean where it assumes the same. Rows set aside on the claim are named. | Nothing more; code, not the model, puts the binders in (R-171). |
| Formaliser → trivial step (R-293) | The page index and the row's prose, as the statement call, and the theorem's name; whether the claim is trivial, and if so its statement. | The Lemma retriever's candidates, the page's tools and the Mathlib lookups: a trivial claim needs none. Not asked again on a Re-formalize of a trivial statement. |
| Formaliser (Sage) → Distiller, Preprocessor, Formalizer, Formatter | Each: the kind, the prose and the page index, as the statement call, with `page.get` and `page.search` in the first stages and what a stage read passed on to every later one. The Preprocessor also the Distiller's reading; the Formalizer the Declarative Normal Form and the theorem's name, with the Mathlib lookups; the Formatter only the Lean. | The page beyond its index and what the stages pulled. |
| Formaliser (Sage) → Rater, Corrector | The Rater: the claim, the page index, the Lean, and what the earlier stages read. The Corrector: the same, the normal form, the first three compiler errors with the name check, the Rater's failing dimensions and its compiled draft, the prior failed attempts; the Mathlib lookups. | The rest of the page. |
| Formaliser → read-back call | The Lean statement, the read-backs of the page definitions its Lean uses (R-184), and the page's notation for their names (R-11). | The claim's prose, on purpose: a read-back that saw the prose could repeat it instead of reading the Lean (R-11). |

## Requirements

### R-10 · No proof search before the signature

A proof search MUST NOT start on a statement before the mathematician has signed it after a prose read-back. The signature MUST be the formalisation's last step: nothing else follows it, and the closing attempt with one Mathlib theorem is the first stage of Prove (R-70, `4-proof/proof-search.md`). The exceptions are those of `8-invariants/invariant-3.md` and no others.

### R-11 · The read-back is generated from the Lean

The read-back MUST be generated from the Lean statement and from nothing else, but for the read-backs of the page definitions it uses and the page's notation for its page names. It MUST write a page name in the page's notation, never as its Lean identifier (`$A^{(M)}$`, not `A_sup_M`), and the definitions audit beside it MUST list how each such notation is written in Lean, for the row's own names and every page definition its Lean uses. It MUST be written as a textbook states a theorem, with typeset formulas and standard notation for Lean's encodings (vectors in ℝⁿ, sequences (aₙ), sums with Σ, not "a function from Fin n to the reals"), and it SHOULD name the metric, order or topology wherever Lean's default instance differs from what a textbook reader assumes: ℝ × ℝ in Mathlib carries the maximum distance, and a statement about the length of a curve means something else under it.

### R-12 · The preamble indicator

The read-back MUST show how many declarations the statement adds beyond Mathlib and the page's signed definition rows, and list each. The count has three states: none (✓); listed declarations (ⓘ), each shown whole, to be read before signing; and an axiom (✗), which is refused. A listed declaration is not an error. Every gate that checks what an agent declared, the planner's and the prover's included, MUST leave the signed declarations out.

Withdrawn in part: this requirement first also asked for a second, independent formalisation and an indicator of whether the two elaborate to the same term. Nothing replaced it; a statement that does not say what the ink means is corrected in the ink or by Re-formalize (R-44).

### R-13 · An ambiguity reaches the mathematician as gaps in the row's detail

When the ink admits two readings that give different theorems, the ambiguity MUST reach the mathematician as gaps
shown in the row's detail before signing: under Sage, the Rater's objections still standing after its rounds. The statement
stage MUST NOT put a question of two readings; the reading signed is the one the read-back states (R-11).

### R-14 · The signed statement is frozen

The signed statement MUST be frozen: on the signature the server itself writes it as a kernel challenge under a name of its own, write-once and read-only, before any agent hears of it. Every accepted proof MUST be compared with it, as an elaborated term (R-5), before a mark is shown. A kernel that already holds the statement's name with another text (a statement named by another kernel: a page replayed, restored or imported, or a kernel two installations share) MUST say which text it holds; the signed text is then frozen, and certified, under a name made from the text itself, never graded against the other. Freezing MUST check that the statement elaborates, and refuse it, unwritten, when it does not. A job that freezes a statement (a formalisation, a plan's step, a residue, a negation) checks it in the job's REPL (R-270), as it compiles its files, and not by a build of its own: a certification builds the challenge in a project of its own (R-5), and nothing else reads that build.

### R-44 · Sign, Sign and prove, Re-formalize, Withdraw

The read-back MUST offer Sign, Sign and prove (which signs and starts the proof search at once) and Re-formalize.

Re-formalize MUST produce the next version of the statement, starting anew at another sampling temperature, in the cycle 0.2, 0.7, 1.0, 0.45, 0.85 and then again from the start, for the Formaliser's call and for every stage of Sage alike; the row's detail MUST show the version and the temperature. One formalisation is produced per request. On an unsigned statement the next version takes its place. A signed statement of which nothing is proved or refuted MUST offer Re-formalize as well: the new version is a new statement, frozen under its own name and signed afresh (R-14); the old signature stays with the old statement, and until the new one is signed the row says that it waits. On a refuted row, Re-formalize MUST leave the row as the record of what was refuted and formalise a new row with the same prose and ink, which points to it and whose statement stage is told the refuted row's statements, notes and refutation; a refuted row has one such successor at a time.

The statement stage MUST be shown the statements the mathematician rejected, under the claim itself and labelled as rejected, each once, and told why: the row's notes, and the proof of the negation when the kernel refuted it. A statement that is one the mathematician rejected, as Lean elaborates both (its `typeHash`: up to layout and the names of its binders; the order of its hypotheses counts), MUST be refused by a gate, with that reason. On a row whose statement was written with definitions the page has changed since (R-106 in `2-page/rows-and-margin.md`), the earlier statement is not a rejected one: the statement stage MUST be told what changed and that the earlier statement may stand unchanged if it already says what the page now says, and the gate does not refuse it.

Every statement the statement stage proposes for any row of a page MUST be tried by the kernel against the counterexample of every refuted row of that page (the new statement's negation compiled with the proof that refuted the old one) and refused when that proof goes through, the refusal naming the row.

A row whose newest statement is not its signed one MUST offer Withdraw: every unsigned statement written since the signed one is taken back and the signed statement stands again, and a change of a definition that rested on them ends; on a row never signed, the newest statement only. The server MUST list what it takes back, an undo MUST bring it back, and a withdrawn statement MUST NOT be signed. Withdraw is the mathematician's tap only; a row being formalised now offers none, because the second tap on the running verb already stops it.

### R-46 · The triviality gate

A claim's statement that a fixed trivial tactic (`intros; try and_intros; all_goals first | with_reducible rfl | exact trivial | assumption`) proves MUST be rejected before it reaches the read-back, with the reason on the record: a definition restated as a theorem true by `rfl`, a restated hypothesis, `p ↔ p`. Worked examples are exempt, since a computation is meant to be settled by evaluation; so is a statement the trivial step (R-293) says is trivial, which its copy must close instead. The trivial copy states Lean's own type of the statement, `theorem <theorem>_trivial : type_of% @<theorem>`, so code reads no part of the statement and the copy carries no scope of its own; it MUST be compiled in the statement's file (before the page's `end Page`), and only the errors within its own lines are its own: an error elsewhere, such as the kernel's `#print axioms`, is the statement's.

### R-293 · A trivial claim is stated at once and proved on Sign

Before Sage, the Formaliser MUST ask once whether a claim is trivial (a fact a reader takes in at a glance, such as
`1 + 1 = 2` or `17 * 23 = 391`) and, if the model says so, take its statement from that answer. The statement MUST then
pass every gate of R-46 except one, turned round: its trivial copy, with the gate's tactics and `decide` and `norm_num`,
MUST close it. When the model says it is not trivial, or the copy does not close it, the statement is made as before,
with the gate on. A trivial statement MUST be read back as any statement and MUST say so: "trivial" on the row
("trivial · awaits signature", "proved · trivial") and, at the read-back, why, and that Sign proves it.

Sign on a trivial statement MUST start its proof, whatever the verb that formalised it: the statement under the copy's
tactics, compiled once and then proved, dashed, until its certificate check accepts it (R-272), with no search and no
model call; the Critic writes its breakdown as for any proof. On the Formaliser's work (R-291) the proof is the deciding stage's ("trivial: proved by
computation"), and the formalisation's steps show the trivial step in place of Sage's. Re-formalize on a trivial statement MUST state it again
without the trivial step, with the gate on, since that tap says the statement is not what the claim means.

### R-47 · Every notion through a Mathlib counterpart or a definition

The statement stage MUST name every notion through a Mathlib counterpart, a definition row of the page, or a definition it proposes from what Mathlib has (R-155). A near counterpart MUST be listed with its difference and shown above Sign ("⚠ Not in Mathlib as such"). Where Mathlib has no counterpart of a notion and the notion cannot be defined from what Mathlib has, the statement stage MUST NOT produce a statement but a gap, a record under the claim; the small print MUST say what Mathlib lacks ("not formalised: Mathlib lacks …") until the next tap or a statement, and the row's detail shows the text in full with Re-formalize live. A gap MUST answer the tap that asked (Formalise, Prove or Re-formalize) and end the lane's progress note, MUST be withdrawn by a second tap as a statement is, and counts as an attempt for the next temperature.

### R-132 · A gap is checked by search before it stands

A gap ("Mathlib lacks …") MUST name the notions it says are missing, and code MUST search for each (the pinned index by name and words, LeanSearch when it is up) before the gap stands; what is found MUST be shown to the model once, to be used or refused with a reason. A statement whose gaps say Mathlib lacks a notion is checked the same way. The gap's row MUST say what was searched, what came back and why none fits, or that it is unchecked while search is down. The Lemma retriever MUST search by the notions a claim involves, given the page's definitions, with LaTeX and filler taken out of any word search, and show a candidate only where it matches a notion or a name.

### R-134 · The statement stage: Sage or the Formaliser

The installation MUST offer, in the gear, which pipeline writes statements: Sage (Hirtz, Jafarrahmani, Sagueni, Zhou, Deng, Zhang, arXiv:2609.35790), the default, a chain of stages (Distiller, Preprocessor, Formalizer, Formatter, then a Rater and a Corrector), or the Formaliser, which answers in one call; the choice is in force from the next formalisation. Sage's Verifier MUST include the Formaliser's gates, and a statement it writes passes the same sign-off (`8-invariants/invariant-3.md`). Sage MUST read the page as the Formaliser does: `page.get` and `page.search` in its Distiller, Preprocessor and Formalizer, the Mathlib lookups in its Formalizer and Corrector, the rows the claim names given whole by code, and what a stage read passed to every later stage, the Rater included. The row's detail, the small print and the told record MUST name the pipeline.

### R-154 · Shapes of statement refused in code

A statement, by either pipeline, MUST be refused in code when it wraps its theorem in a namespace (which renames it), declares a `variable` (a hypothesis its declaration does not show, which the frozen header, the read-back and the negation would leave out), has an `end` that closes no section the file opened, has a hypothesis of type `True`, or has a `sorry` or an `admit` anywhere but as its theorem's body: in its binders or its type, as a term or as a tactic inside `by` (no proof of such a statement can avoid `sorryAx`). A `section` or `noncomputable section`, named or not, with or without its `end`, MUST NOT be refused. Its theorem MUST be found by its name at the top level of the file by the kernel's `#print axioms`, or the statement is sent back. Each refusal is a reason the statement stage is given, as for any gate. An assumption's binders are put by code into the theorem's header, never as a `variable` (R-171).

### R-169 · The triviality warning (withdrawn)

Required a statement that `simp_all` or `aesop` proves from its own hypotheses to say so before signing; withdrawn because such a warning misses a conclusion that follows from the hypotheses by a step neither tactic finds. Nothing replaces it.

### R-183 · A question's answer formalised completely

On a question's answer that answers it (not "I could not answer this" or "the question is ill-posed", R-54), one tap MAY write the answer as a claim row and formalise it, completely, so that the statement cannot be met by half the answer ("exactly these": an iff or an equality of sets; a least or greatest value: `IsLeast`, `IsGreatest`); its negation MUST be searched from the first turn. The question stays a question.

## Not built / open

- A statement can be wrong in a way the read-back hides (a default metric, a missing `0 ≤ r`); R-11's SHOULD is the only defence beside the mathematician's reading.
