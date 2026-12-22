---
title: The Lemma retriever, and Lean and Mathlib as tools
order: 80
---
# The Lemma retriever, and Lean and Mathlib as tools

A model that writes Lean guesses the names of Mathlib's theorems, and guesses wrongly. The Lemma retriever answers the
question "what does Mathlib have for this?" with declarations that exist at the pinned revision, for the statement
stage and for the proof search, and it tries once whether a signed statement already is a theorem of Mathlib. The same
indexes, and Lean itself as a scratchpad, are offered as tools to the agents that plan and converse: the Genius, the
Chair, the planners and the calls that state hidden steps, among others (R-113). Nothing in this module sets a mark: a retrieved lemma is a
candidate, a try is never certified, and a statement the retriever closed is `proved` by the kernel's certificate,
never by the retriever's word.

## Design

### The Lemma retriever

The Lemma retriever has no verb and no lane of its own and volunteers nothing: it works inside a Formalise or a Prove
(`3-statements/sign-off.md`, `4-proof/proof-search.md`; R-70). The declarations it attaches, each with its statement,
go to the statement stage before it writes the statement, are shown on the read-back and in the proof under "In
Mathlib", folded, one name a line, each a link to its page in the Mathlib documentation, and go to the proof search as
lemmas that exist. Their statements stay in the record. A link is the mathematician's own tap in their own browser,
not traffic of the workspace, so no consent applies to it (`7-platform/consent.md`).

A model first names the notions the claim involves, in plain words, given the claim and the page's definitions. Those
notions and names are then looked up, with no model, in three places:

| Service | What it answers | Asked with |
|---|---|---|
| The Mathlib index | Every declaration of the pinned Mathlib, by name and by words, on the workspace's machine. | The notions and names the naming call gave, and words of the claim. |
| LeanSearch | Declarations near an English sentence (approximate). | The names and notions the naming call gave, then the claim's prose, bounded in length. |
| Loogle | Declarations whose type matches a pattern (exact). | The notions of the statement's definitions audit; and, once the statement is signed, its goal as Lean prints it, with every local name a hole. |

A word search has LaTeX and filler taken out, and a candidate is shown only where it matches a notion or a name
(`3-statements/sign-off.md`, R-132). What LeanSearch answers to the statement's name is the exception: it is kept as
LeanSearch ranked it, since Mathlib's name often shares no word with the everyday one (Pascal's rule is
`Nat.choose_succ_succ`). The public LeanSearch is sent words only; a query without any (a claim written as a formula
alone) is not sent, and that is not reported as the service being unreachable. All three run on machines the mathematician controls; LeanSearch and Loogle are search
services (`7-platform/egress-and-search-services.md`, R-71) that index the very revision the kernel checks against.
When they are down the retriever goes on with the index on the workspace's machine, and the page says what was
unreachable.

The closing attempt is one Lean file with the frozen statement, the attached declarations tried by name, then
`exact?`; what closes it is Lean's "Try this: exact …". The row then says "Mathlib has it". When the attempt does not
close the statement, the deciding attempt follows: the frozen statement proved by each of `decide`, `decide +kernel`,
`omega` and `norm_num` alone, one Lean file each, compiled at once; the first in that order that closes it is the
proof. Not one file with all four in `first`: a `decide` that runs past Lean's recursion limit stops the combinator,
and the tactics after it are never tried. A finite or arithmetic statement is then proved as stated, by computation, with no
model and no search; the detail says which tactic decided it. When neither closes the statement, the proof search goes
on with the candidates as lemmas that exist. A hidden step is tried the same way when it is stated (R-188's gate,
`4-proof/hidden-step-trees.md`).

### Lean as a scratchpad and Mathlib as a library

Who has which tools is R-113: `lean.try` with the Mathlib tools for the calls that plan and converse
(`4-proof/hidden-step-trees.md`, R-189; `4-proof/prover-model-and-toolkit.md`), the Mathlib tools alone for the calls
that write a statement and for the prover's briefing. The tools:

| Tool | What it does |
|---|---|
| `lean.try` | Compiles a file the model wrote and returns what R-113 lists. |
| `lean.edit` | Changes a file compiled earlier, named by its label (`f1`, `f2`, …, a file's label within the job, not a row's identifier), by the model's own edit form, and compiles it again (`6-runtime/models.md`, R-212). |
| `mathlib.search` | Finds declarations that exist at the pinned revision: the index, LeanSearch, Loogle. |
| `mathlib.get` | Shows one declaration's statement and source, from the local checkout. |
| `mathlib.uses` | Shows where Mathlib and its Archive use a declaration. |

What a model learnt from a try it may say in its answer, where it is `open` like everything else in the answer. A try
has no network, so a tactic that would call a server outside is not available in it; `grobner` and
`linear_combination`, with coefficients from the sandbox's computer algebra, take its place. A try runs on the kernel
that the consent to kernel checks allows (`7-platform/consent.md`, R-107), and nothing of the page, the conversation or
the draft goes to the kernel or the search services: only the file, or the name or words asked for. The tools' cap per
job (20 calls as shipped) is apart from the job's other tools because a try is iterative: a name, its signature, the
argument order, again.

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Lemma retriever → naming call | The kind and the prose of the one claim, and the page's definitions; it returns the notions the claim involves, in plain words. | The page. |
| Lemma retriever → LeanSearch, Loogle, the Mathlib index (no model) | What the table of services lists. | Nothing else leaves the job; all three are on machines the mathematician controls. |
| Lemma retriever → closing attempt (no model) | One Lean file: the frozen statement and the candidates by name. | — |
| A call with the Lean and Mathlib tools (R-113) → the tools | Only what the model wrote: a Lean file for `lean.try`, or an edit of a labelled file for `lean.edit`; a declaration's name or words for the Mathlib tools, answered from the pinned index, the local checkout and the search services. Their own cap per job. The same in the planner's, the toolkit's and the hidden steps' calls. | The page, the conversation and the draft. |

## Requirements

### R-70 · The Lemma retriever returns only declarations that exist; the closing attempt

The Lemma retriever MUST return only declarations that exist at the pinned revision, by Lean's own list of them and not
by the sources alone, which do not show what Lean generates. What it attaches MUST be on the record, MUST be shown with
the read-back as the declarations' names, each a link to its documentation, and sets no mark. A closing that found the
statement in the library MUST be said in one line naming the declaration; one that found nothing is not shown. It MUST run only inside a job the mathematician started (a tap, or a question they wrote) or the Chair started as its own tap (R-104). On every signed statement,
as the first stage of Prove (R-10), it MUST try once whether the statement already is a theorem of the library; only
Lean's own suggestion of an exact term ("Try this: exact …") MAY count as closing it, the term MUST then pass the certificate check of
R-5 (`3-statements/certificate-and-kernel.md`) like any proof, and the breakdown of R-8 MUST name the library's theorem
(`5-agents/critic-and-attack.md`). A tactic that can close a goal without the named lemma (a simplifier given the lemma
as a hint) MUST NOT be used for the attempt: it credits a lemma that was not used. The attempt MUST run under a wall
clock shorter than the kernel service's own. When it does not close the statement, a deciding attempt MUST follow once
per statement: tactics that credit no lemma (`decide`, `decide +kernel`, `omega`, `norm_num`), each tried in a file
of its own and required to close the goal alone; the file of the first that closes it MUST pass the same certificate check,
in the background like the closing's (R-272 in `3-statements/marks.md`), and the breakdown MUST say
that the statement was decided as signed and by which tactic. A hidden step MUST be tried the same way when it is
stated, before its attack; one it closes is closed by that file, never attacked or searched.

### R-113 · `lean.try` and the Mathlib tools, never certified

The Genius, the Chair, the planners, the call that adapts a proof to a restatement, the call that writes a plan's
toolkit, the call that states a row's hidden steps and the coverage lookup MUST be able to try Lean and read Mathlib
themselves: a tool that compiles a file against the
pinned Mathlib on the kernel consent allows and returns its messages, the goal at every `sorry`, Lean's "Try this:"
lines and which of the declarations Lean reads in the file rest on `sorry` (each by the name the file wrote, as Lean
reads it, never a name guessed from the text); and tools that find declarations that exist at the pinned revision (the
index, LeanSearch, Loogle), show one's statement and source from the local checkout, and show where Mathlib and its
Archive use it. A try MUST NOT be certified, write a search event or count as evidence on a row
(`8-invariants/invariant-1.md`); it runs confined like every Lean run (R-63), with no network. The tools MUST have a
cap of their own per job, apart from the job's other tools. The prover's briefing, the Formaliser's statement calls and Sage's
Formalizer and Corrector MUST have the Mathlib tools and not `lean.try`; the planner's cheat sheet, the Critic and the
Experimenter have neither.

