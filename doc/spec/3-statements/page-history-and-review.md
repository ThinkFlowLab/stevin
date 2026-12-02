---
title: The page's history and a reviewed change
order: 40
---
# The page's history and a reviewed change

A page is a record that only grows: ink is never edited, and a signed statement never changes. Two needs follow. The mathematician wants to fix a state of the page, try something, and come back; and a signed definition that turns out wrong must be changeable without leaving old and new meanings side by side under rows that all say `proved`. The first is the page's history, in git's words: commits, tags, branches, going back. The second is the reviewed change: a new meaning for a signed name is found by the kernel, holds the rows it reaches, and enters the page only through a review in which everything that depends on it is stated and checked again.

## Design

**The history** sits behind the page's title (R-157): commits and tags (R-156), branches (R-158), going back to a commit (R-159). Nothing is copied and git itself is not used: each of these is an event in the page's own log. Rows and ink belong to a branch; rows can be copied to another page or branch (R-163).

**A change of a signed definition** starts with new work, because ink is never edited: new ink for the definition, formalised; or Re-formalize on the signed definition row; or a tap on Review this change under an offer of the statement stage (R-167 in `3-statements/definitions-and-assumptions.md`). It becomes a change when the kernel finds a clash, and while a clash stands the page is pending (R-160). The page stays editable and nothing but the rows the change reaches waits (R-162; `8-invariants/invariant-8.md`).

<figure class="shot-taken"><img src="../figures/fig-13-pending-page.webp" alt="Figure 13"><figcaption>Figure 13. A pending page: a signed name has two definitions, the rows that reach it hold their Prove, and Revise opens the review. <i>Shown: PageHistory page 3 as it stood after its commit, before the review (its log cut at that point); the row on hold does not show its reason. The page was served without its kernel, sandbox or agents, so the status strip, where it shows, reads them as unreachable.</i></figcaption></figure>

**Revise** opens the review, a screen of its own, where the rows reached are stated again, the definitions compared and the old proofs certified again; it ends in Accept or Cancel (R-161).

<figure class="shot-taken"><img src="../figures/fig-14-review.webp" alt="Figure 14"><figcaption>Figure 14. The review: the rows as committed beside the rows as the change makes them. <i>Shown: PageHistory page 3 during its review (its log cut at that point); the recorded comparison is "not equivalent · sign d2 first". The page was served without its kernel, sandbox or agents, so the status strip, where it shows, reads them as unreachable.</i></figcaption></figure>

**After the review** a row whose signature Accept did not carry is unsigned, "to be read and signed again", and is signed by the mathematician like any other statement. The old definition, its statements and their certificates stay in the log and in the commit made at the first clash. The line that says a row's answers were written with a definition since changed (R-106 in `2-page/rows-and-margin.md`) stays on signed rows as a hint, never as a hold.

## How it works

Every branch has its own fold and driver (R-158); a commit's state is the branch's events folded up to its sequence number (R-156). Going back writes a reset event, which cuts everything that writes to the page; what a branch inherited survives a reset of its parent. The review's job stops when its review closes and reads each row as it stands when it reaches it; Accept and its events are one step with its gate. These and the other rules for late writes are in `6-runtime/concurrency.md` (R-204).

The comparisons rest on the kernel's report of what a file declares (R-155): a hash of each declaration's elaborated type and value, blind to the names of bound variables.

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Critic · a changed definition in a review | The old Lean (in a namespace `Old`) and the new, on the verifier's model family; it writes the proposition that says the two are equivalent, or says they are not. Then a search on that proposition under `[review] equivalence_turns`. | The rows the change reaches. A "not equivalent" ends the comparison. |

The statement stage's calls in a review are those of `3-statements/sign-off.md`, with the change's definitions in place of the signed ones.

## Requirements

### R-156 · Commits and tags

A commit, made at any time, MUST be an event in the page's log naming its branch and the sequence number it fixes, set by the server; its state MUST be the branch's events folded up to that number, and MUST NOT change, whatever a later reset drops. A tag MUST be an event naming a commit, a short phrase and an optional paragraph; a later tag event MAY change or remove it, and the history MUST show the newest. Commit and tag are the mathematician's taps, or the Chair's on their word.

### R-157 · The history behind the page's title

The history MUST sit behind the page's title: the branches, on each its commits with tag, date and time; a tap MUST open a commit read-only, showing the page as it was, with a band saying so and the way back.

### R-158 · Branches

A branch MUST be an event naming a commit; its working copy MUST be its parent's events up to the fork, then its own, and an event MUST belong to the branch it carries or, written by the server, to the branch of what it refers to. Rows and ink belong to a branch; papers, settings, the page's kind and reports MUST be on every branch. The first edit on a commit opened read-only MUST ask for a branch's name, filled in from the tag or the date, start the branch and go ahead on it. Each branch MUST have its own sockets, fold, pushes and driver.

### R-159 · Going back to a commit

Going back to a commit MUST first say what it drops (rows, strokes, marks), then discard every event of the branch after that commit, keeping them in the log marked so; a job started before it MUST end on its row's warning sign, with the reason.

### R-160 · A clash on a signed definition; the pending page

For example (illustrative): the signed definition row d2 declares `def IsNice (n : ℕ) : Prop := n % 3 = 1`, and a new
definition row's Lean declares `def IsNice (n : ℕ) : Prop := n % 6 = 1`; the kernel's hashes of the two terms differ,
so `IsNice` has two meanings, and that is a clash.

A clash MUST be a definition row's newest Lean giving a name a signed definition declares another elaborated term, by
the kernel's hashes. The edge cases:

- the same term MUST be a duplicate, not a clash;
- prose and a claim's Re-formalize MUST NOT clash, and a successor of a proved or refuted row is an added row;
- a replacement the statement stage offers (R-167) clashes only once the mathematician taps Review this change.

A clash starts with whichever came last of the new Lean and the signature of the definition it clashes with. At the first clash the server MUST commit the log as it stood before the clashing row's Formalise request, or before that signature, so that there is always a state to go back to and a left-hand side for the review; a change that has no such commit gets it when its review opens.

While a clash stands the page MUST be pending, shown by a frame round the whole page that names the definition with two meanings and the number of rows on hold, with Revise: Prove, Formalise and Re-formalize MUST hold on the rows that reach a clashing name, saying why; their statements and the clashing rows MUST be signed in the review only; jobs not held MUST be told both definitions, the new one labelled pending; a signed definition other live signed rows use MUST NOT be forgotten. The page stays editable. It MUST end only by Accept, by going back to an earlier commit, or by forgetting every clashing row; Withdraw on the definition row that was formalised again (R-44 in `3-statements/sign-off.md`) leaves no clashing Lean and so ends it too. On a tutor page the bar is Fix's (R-265 in `5-agents/tutor.md`).

### R-161 · Revise: the review screen and Accept

Revise MUST open the review, a screen of its own: the rows as committed at the first clash, the replaced definition as signed, beside the rows as the change makes them, aligned (a new definition beside the signed row whose name it takes), the differences marked, rows that keep their meaning folded to one line, a divider that drags, the Chair at hand. The right column MUST say why each new definition is there (the offer's reason and the claim that offered it, or the claim whose statement proposed it) and what its comparison with the signed one found. The page MUST be read-only for the mathematician while the review is open, and it MUST end in Accept or Cancel, Cancel going back to the pending page with the change kept.

In the review one job works the change through. The rows reached MUST be stated again against the new definitions, by code where the same theorem compiles on them, otherwise by the statement stage; each changed definition MUST be compared with the signed one once per pair (the same term; `rfl` beside it in a namespace of its own, certified by the certificate check, a clean compile only screening for it (R-253 in `4-proof/proof-search.md`); else the Critic's proposition proved by a search under `[review] equivalence_turns`, skipped when the Critic says not equivalent); and each old proof MUST be certified again against the new statement, through the whole certificate check. The review MUST NOT run any other proof search. A row's Sign MUST wait for the changed definitions it reaches. In an open review only Prove holds on a reached row: Formalise and Re-formalize state it against the change's definitions. A new definition of the change MAY be forgotten in the review.

Accept MUST NOT wait on an agent; it MUST retire the replaced definitions, carry a signature only where the kernel showed every changed definition the row uses the same term, equal by `rfl` or proved equal, with a fresh certificate where the row was proved, and commit; a row whose signature is not carried MUST be shown unsigned, "to be read and signed again". Accept signs nothing: it MUST be refused while two new definitions of one name stand in the change, until one is forgotten, or a new definition is not signed, and a signature given in the review counts as the row's own only after Accept, so the last Sign does not end the change by itself.

In a review the Chair MUST be told the change as code reads it (each name's signed row and new definitions, each comparison, the definition rows each reached statement uses, what blocks Accept and what Accept would do) and MUST have no cap on rows, steps or jobs; each re-formalisation is one step, and a row identical to one on the page or a third rewrite without a message from the mathematician in between MUST be refused.

### R-162 · The rows a change reaches

The rows a change reaches MUST be computed by code from Lean, never guessed from text: every statement whose file holds a changed row's section (which covers a notation or an `open`), every statement whose theorem reaches a changed name, and every definition row that uses one, transitively.

### R-163 · Rows copied across pages and branches

Rows MAY be copied, ink and reading included, to another page of the board or another branch, with the definition rows they reach unless the target has the same term under the same name; the same name with another meaning MUST refuse the copy with the diff of the two definitions and offer to rename the copy (in its Lean and read-back) or cancel; a copied statement that is the same file on the target MUST carry its signature, certificates and marks, and any other MUST arrive unsigned and `open`, with a challenge name of its own, its old proof offered to the kernel. A copy records where it came from.

## Not built

- **Merging branches.** A branch can be continued, opened and gone back on; rows can be copied from one to another (R-163); two branches cannot be merged.
