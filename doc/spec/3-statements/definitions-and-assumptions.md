---
title: Definition rows and assumption rows
order: 30
---
# Definition rows and assumption rows

A page of mathematics opens with a setup: "call a set *sum-free* when …", "let p be a prime with p > 5". Every claim below it means what it means only under that setup. If each statement carried its own Lean version of the setup, the same name would drift from row to row, and a chain of reasoning could be broken while every row in it was `proved`. So the setup is formalised once, on rows of its own, signed once, and put into every statement by code. A **definition row** names a notion or gives an object a value; an **assumption row** fixes objects and assumes something of them. This module specifies both. How a signed definition is changed afterwards is in `3-statements/page-history-and-review.md`.

## Design

**Which row is which** is settled by code (R-170). A definition, identifier `d`, marker *def*: "a set A is sum-free when no x, y, z ∈ A satisfy x + y = z", "let r(n) be the number of …", "take A = {1, 2, 4}". An assumption, identifier `a`, marker *hyp*: "let a, b ∈ ℕ with a, b > 0", "let p be a prime with p > 5", "assume f is continuous".

**A definition row** carries the Lean declarations of its one notion, read back and signed, never frozen as a challenge: there is nothing to prove. It lives by four gates of its own (R-155), numbered apart from a statement's gates in `3-statements/sign-off.md`: (1) one name, one signed definition; (2) a statement declares nothing of its own; (3) a statement is signed only when every definition row it lists is signed; (4) a row declares the name its words define, and none beyond its own words that another definition row owns (R-199 in `6-runtime/concurrency.md`).

**A statement's file is code's.** The statement stage writes a theorem; code puts the file together inside `namespace Page` from the imports, the signed definitions the theorem reaches and the theorem, with the binders of the signed assumptions it is under in its header (R-155, R-171). So the frozen statement, its read-back and its negation all carry the same definitions and assumptions. Every comparison in this module rests on the kernel's report of what a file declares, not on the text.

**A declaration the statement stage writes** is, by the kernel's hash, the page's row, a refusal, or a proposed definition row beside the claim, signed before the claim (R-155, R-184). To replace a signed definition that is clumsy for a later claim, the stage makes an offer, which holds nothing until the mathematician taps Review this change (R-167; `8-invariants/invariant-8.md`); when offers compete, the Chair speaks first (R-168).

**An assumption row** carries binders, read back and signed once, never proved (R-170). A claim is put under every signed assumption its variables reach (R-171), which keeps read-backs short; the mathematician can set one aside for one claim, and steps state their own hypotheses (R-172). What a statement quietly assumes beyond the setup, "continuous" on the assumption row and `ContDiff ℝ 1` in the claim, is found by the kernel and shown (R-173).

**Formalise on a claim** formalises its setup first (R-184).

## How it works

A definition's and an assumption's formalisation are jobs on the row's formal lane, like a claim's. What a job proposes is decided at the write, under one lock per page that is never held over a model call; first write wins; a statement left resting on a version of a definition other than the one signed is stated again on the signed one, by code first, and a signed or proved statement is never touched (R-198, R-199 in `6-runtime/concurrency.md`).

The kernel's report of what a file declares, and the transitive reach of a theorem through page names, are read from Lean itself, not from the text (`3-statements/certificate-and-kernel.md`).

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Formaliser → a definition row | The row's prose and the Lean name its words give; the page's signed definitions in Lean with their read-backs; the page index; Mathlib lookups; on a Re-formalize, the rejected Lean. Then its read-back, from the Lean, told the read-backs of the page definitions it uses and the page's notation for its own names and theirs (R-11). | The claims that will use it. |
| Formaliser → an assumption row | The row's prose and what it fixes, as Lean names; the page's earlier signed assumptions with their binders; the page's signed definitions in Lean; the page index; Mathlib lookups; on a Re-formalize, the rejected binders. Then its read-back: the binders and the earlier assumptions' variables it names, nothing else. | Later assumptions and the claims; the prose, for the read-back (R-11). |
| Formaliser (statement stage) → the page's definitions | As the statement call (`3-statements/sign-off.md`), and the page's signed definitions in Lean, which code puts above the theorem; a declaration it writes is the row's, a refusal with the row's Lean, an offer with its `-- why:`, or a proposed row. | Nothing more; the assembled file is code's. |
| Critic · the same notion under another name | The new definition's Lean and the page's signed definitions, in a fresh context on the verifier's model family; its proposition is tried by the kernel. | The rows that use them. A match is a warning only. |
| Chair · a choice of definitions | What a turn of the Chair is told (`5-agents/chair.md`), with, in place of the mathematician's words, a note that code started the turn ("now, not from the mathematician"), the signed definition (its read-back and Lean) and each offer to replace it (the claim offering it, its reason, read-back and Lean), and the order of the message asked for (R-168). | As a turn; it starts no work, and its buttons are code's. |

The Critic's reading of a tutor's definition in place of a signature is in `5-agents/tutor.md`; the Critic's comparison of a changed definition in a review is in `3-statements/page-history-and-review.md`.

## Requirements

### R-155 · Definition rows carry signed Lean shared by every statement

A definition row MUST be formalised on its own, its Lean the declarations of one notion and nothing that needs a proof, under the name its words define by the rule in code (gate 4): one word is kept, several are joined in lower camel case ("fractal dimension" is `fractalDimension`). The mathematician's notation MUST be accepted whatever Lean can write: the name is always a plain Lean identifier, what Lean writes kept (`ρ`, `Zₙ`, `x'`) and a decoration made a word or a `_` (`$A^{(M)}$` is `A_M`, `$x^*$` is `xStar`, `$\hat f$` is `fHat`); where another notation on the page owns that name, a superscript takes its explicit form (`A_sup_M`). A row whose Lean has been written keeps the names it was written under. Every job MUST be told each definition row's notation beside its Lean name. A row whose Lean declares another name, or a name that is not a plain identifier, MUST be refused before it is compiled. Its Lean MUST be read back, from the Lean in the page's notation (R-11), and signed as a statement is, and MUST NOT be frozen as a challenge. The row shows the marker *def*.

A statement MUST NOT declare anything of its own (gate 2): its file MUST be put together by code from the imports, the signed Lean of every definition row its theorem reaches (transitively, in dependency order, ties by name, each in a section of its own), and the theorem, inside `namespace Page`, and MUST list those rows.

A declaration the statement stage writes MUST be the page's row when it restates it (the row's Lean is used and nothing is added), a refusal when it gives a page name other Lean (unless offered, R-167), and otherwise a proposed definition row of its own beside the claim. Whether a declaration restates a page row MUST be decided by the kernel's hash of its elaborated term, compiled on its own, not by its text. A proposed definition the kernel finds the same term as a signed one under another name MUST be refused, the stage told the name to use; one the Critic only thinks the same notion stays a warning, shown in the claim's detail too. A definition proposed with a claim MUST come before that claim when their ink ties, and the claim's detail MUST show it with its read-back and a Sign of its own, and say beside its Sign buttons what they wait for.

Two signed definition rows MUST NOT declare one name (gate 1), except a row of a pending change in its review (R-160). A statement MUST be signed only when every row it lists is signed, or on a tutor page read by the Critic in place of a signature (gate 3).

The kernel MUST report what a file declares in the namespace (kind, a hash of type and value, the page names used, the line, a hidden Mathlib name, a notation token, that is, a symbol the file adds to Lean's syntax), and the kernel client MUST qualify a theorem's name in one place. A page name that hides a Mathlib name or is a token is allowed, and MUST be said in its detail and told to every agent. A definition that looks like a signed one under another name MUST be a warning, by code and by the Critic, never a refusal. A statement whose file already declares its own definitions keeps them.

### R-167 · An offer to replace a signed definition

The statement stage MAY propose to replace a signed definition the statement uses by another term under the same name, with a reason in one sentence (`-- why:` above it; without it the declaration is refused as a clash, the refusal saying how to offer). The replacement MUST be an offer on the claim's statement, with its read-back, compiled in the replaced row's place, and MUST NOT make the page pending or hold anything. The claim's detail MUST show the reason, both read-backs and both Lean side by side, and Review this change; the statement MUST NOT be signed until the change is accepted. The tap MUST write the offered Lean on the replaced row itself, which then clashes as a Re-formalize of that row does (R-160), and open the review; where the row is not yet signed, the tap writes the Lean on the row and opens no review (R-199). An offer MUST be shown outdated once its row is signed otherwise. Any signed definition may be offered for replacement, whoever wrote its Lean.

### R-168 · The Chair speaks first when offers compete

When two or more statements offer different replacements of one signed definition, the Chair MUST speak first, unasked, once for that set of offers, and its reply MUST open the conversation. Its message MUST say what happened, compare the definitions with keeping the signed one, recommend one, say it is open for discussion, and ask the mathematician to choose; code MUST add a button per offer (Review this change) and one to keep the signed definition. It starts no work.

### R-170 · Assumption rows: binders signed once

A setup that fixes objects and assumes something of them, and names no notion and gives no object a value, MUST be a row of kind assumption, identifier `a`, settled by code whatever the model called it; one that names a notion or gives a value stays a definition. Its Lean MUST be explicit binders only, for example `(a b : ℕ) (ha : 0 < a) (hb : 0 < b)`, under the names of what it fixes, using the variables of earlier signed assumptions without binding them again; the kernel MUST say which binder is a hypothesis, with automatic implicit binding off. It MUST be read back from the Lean and signed as a statement is, MUST NOT be frozen as a challenge or proved, and one variable MUST be fixed by one signed assumption. Its row MUST NOT show the open box or a mark: it has a marker of its own, the word *hyp*, the same on every assumption row, and wherever a row's mark is written for an agent or in a report it reads "assumed" ("assumed, not signed" before the signature). Its only verbs MUST be Formalise and Re-formalize: no agent acts on another verb there, so none is offered.

### R-171 · A claim is put under every signed assumption its variables reach

A claim's statement MUST be put under every signed assumption whose variables its theorem uses, and every one those use, in the page's order: code puts their binders before the theorem's own, in its header, never as a `variable` (R-154), so the frozen statement, its read-back and its negation all carry them. The statement stage writes only what the claim adds: a binder of its own that binds a fixed variable with the same type, or states an assumption's hypothesis as it is, MUST be dropped; one that binds it with another type MUST be refused. The statement MUST list the assumptions it is under, its read-back MUST begin "Under a1, a2:" and read only the rest, and it MUST be signed only under them as signed, the claim's signature covering them (`8-invariants/invariant-3.md`); a mark on a statement under an assumption since forgotten or signed anew MUST be shown outdated, as for definitions.

### R-172 · An assumption set aside on one claim

The mathematician MUST be able to set an assumption aside on one claim, and take that back, by a tap in its detail; the claim's next statement is put under the others only, and an assumption that assumes something of a set-aside assumption's variables is set aside with it. A step adopted from an answer or a proposal, a helper and a plan's step MUST state their own hypotheses, in the assumptions' names and Lean where they assume the same, and are put under no assumption.

### R-173 · Drift

Every claim statement, and every step's, MUST be compared by the kernel with the signed assumptions it speaks of:

| Statement | Compared with | What is checked |
|---|---|---|
| a claim's | the signed assumptions it is under | each hypothesis of the page's variables alone that does not follow from them; which of theirs it implies |
| a step's | the signed assumptions whose variables it binds under the same names and types | the same, and each of their hypotheses it does without |

Each item is one check, closed by a few cheap tactics. What it assumes beyond them MUST be shown in the row's detail before the signature and kept in the row's small print after it, whatever the mark; what a step does without MUST be shown in its detail. A comparison is shown, never a refusal and never a mark.

### R-184 · Formalise first formalises the definitions and assumptions before the claim

Formalise on a claim MUST first formalise, each on its own row, every prose definition row before it without Lean, then every assumption row before it without Lean, and state the claim on their Lean, under the assumptions' newest statements; the claim's Sign waits for theirs. An assumption's definitions come first. A proposed definition that is a notion of the mathematician's own rows before the claim MUST be refused. Read-backs MUST be told the read-backs of the page definitions their Lean uses, so that they call a notion by the page's word for it.

