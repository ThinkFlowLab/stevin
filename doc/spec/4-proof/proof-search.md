---
title: The proof search
order: 20
---
# The proof search

A proof search is what a Prove does on one signed statement: a loop in which a model writes a Lean file, the kernel
service compiles it, and the compiler's output goes back to the model, until a file compiles that proves the frozen
statement and passes the certificate check. This module describes that loop on a single statement, and the search on
the negation that runs beside it. A claim that needs several searches is proved through a plan
(`4-proof/proof-plans.md`) whose steps are each searched this way (`4-proof/hidden-step-trees.md`).

The loop is built on five lessons from a campaign on a Lean proof benchmark with a cheap model, fixed for every agent loop here: short compile
turns against the compiler's goal state beat long turns of reasoning; a stuck search goes on in a fresh context; gates are code, not prompts; a proof is decomposed into lemmas and what compiled is cached; there is
always a ceiling on spending (`6-runtime/money-and-storage.md`).

## Design

Prove is a verb on a row whose statement is signed (`3-statements/sign-off.md`). The tap starts a background job on
the row's formal lane, shown as every job is (`6-runtime/jobs-waits-and-failures.md`). The job ends in one of four
ways: the row is `proved`; it is `refuted`, because the search on the negation found a proof (R-93); it keeps a
*conditional* proof that waits for other rows or steps (R-91); or the search stops and the row's small print names
the stop and the error it stopped on. A stop is not a failure of the workspace: the warning sign appears only where a
failure left work undone.

A Prove runs in this order:

1. **The closing attempt**: one compile turn tries the Lemma retriever's declarations and then `exact?`, and a term
   Lean itself suggests goes through the certificate check with no search; when it does not close the row, the
   deciding tactics (`decide`, `decide +kernel`, `omega`, `norm_num`) are tried on the statement as signed, one file
   each, at once, and the file of the first that closes it goes through the certificate check (R-70 in
   `5-agents/lemma-retriever-and-lean-tools.md`). The row is also compared with the page's closed facts (R-188).
2. **The briefing turn**: the prover's first turn, and its first after each restart, may look up Mathlib's names, a
   row of the page and the page's papers, in at most six calls (R-79 in `5-agents/context.md`).
3. **Compile turns**, without tools: the prover sends a file, or, where its model is allowed edits, its changes to
   the current file (R-212 in `6-runtime/models.md`); code compiles the whole file; the prover gets the compiler's
   message whole (R-111): every error, what Lean printed for `#check` and `#eval`, Lean's "Try
   this:" lines, the goal at each `sorry`, and the names near those Lean did not find (R-127).
4. **The next context**: a row's search and a hidden step's are one rule (`agents/contexts.py`): at most four fresh
   contexts of ten turns each (`[formal] contexts`, `[formal] context_turns`). A context ends when it would stop: five
   turns in a row with no proof, eight turns without progress, or its ten turns (a hidden step's also at a decline,
   R-131); the next one is given a
   cheat sheet the planner writes from that context's last file and message, or, where no sheet is written, that
   file to start from, and none of the earlier turns (R-114). A hidden step's rounds are the same (R-179). A search on
   the negation, and an exercise's Check answer, restart from the proof file after eight turns without progress
   instead.
5. **The end**: a file that compiles, declares the frozen theorem and has no `sorry` goes to the certificate check
   (`3-statements/certificate-and-kernel.md`); a file that proves the theorem from stubs is kept as a conditional
   proof (R-91); otherwise it stops when its last context stops, or on a name the kernel cannot find (R-114); a
   restart on the same error (R-127); the turn limit (R-131); R-257 when the signed statement does not declare its
   theorem. A row without a plan plans once (R-115): when its first context stops without a proof, beside the next
   contexts, and the first proof either finds ends the other.

A search has no limit of money or time of its own: the daily limit and the hold apply to all agents together
(`6-runtime/money-and-storage.md`), and a call is cut only when it goes silent. The turn limit is a setting of the
installation: 40 compile turns per search run (`[session] max_turns_per_claim` in `config/budgets.toml`), and for an
exercise's Check answer `[tutor] check_turns` (R-131).

The counts of turns in one search, as the requirements state them:

| Count | What it does | Set by | Rule |
|---|---|---|---|
| 5 turns in a row that wrote no proof | ends the context (the search, in its last) | code | R-114 |
| 8 turns without progress | ends the context; on the negation and a Check answer, restarts from the proof file | code | R-114 |
| 4 contexts | a row's and a hidden step's search: each after a failure with a sheet written from it | `[formal] contexts` | R-114, R-131, R-179 |
| 10 turns | one context | `[formal] context_turns` | R-114, R-179 |
| the end of the first context, or the first decline, or an end without a proof before it | starts the search on the negation beside it | code (`[formal] refute_after_turns` with one context) | R-93, R-131 |
| 20 turns | the search on the negation, its own | `[formal] refute_turns` | R-93 |
| 40 compile turns | the limit of one search run | `[session] max_turns_per_claim` | R-131 |
| as configured | the limit of an exercise's Check answer | `[tutor] check_turns` | R-131 |

## How it works

The prover is a role of the Formaliser (`5-agents/overview.md`): its compile turns run on the page's prover model when one is set, and on the page's model
otherwise (`4-proof/prover-model-and-toolkit.md`, R-196). The search is driven by the Formaliser's code; the
statement file is frozen at the signature and the prover cannot write it. Every compile goes to the kernel service
over HTTP, confined (`7-platform/confinement.md`), with `autoImplicit` off (R-186). The prover's file is kept as what
Lean's parser reads of it (R-254 in `4-proof/assembly-and-reuse.md`).

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Formaliser (prover) → proof search | The prover's rules and the frozen statement, for a statement in the page's namespace without the frame: the page's definitions as signed, then the theorem, and that code writes both the definitions and the frame around its file. The page's frame is code's: the file it returns holds its declarations only (R-235). The mathematician's notes for this row (a hint, a route), first. The Lemma retriever's candidates. The statements of this page the kernel has accepted, each as the declarations of its accepted proof, without the page's frame, or as its statement above the file when those are too long or rest on a definition the statement does not sign (R-74). For a row of a plan, the statements of the plan's steps not yet closed, as stubs the file imports as modules (R-219), its helpers named as it likes, except by a name Mathlib has (R-252). The helper lemmas that compiled and are complete, verbatim (R-114). The current proof file, one code wrote without the frame, and the compiler's last message (R-127). In the first turn and the first after each restart: the briefing tools, at most six calls, and the page's papers named. A second search on the statement: where the last one stopped, its last file without the frame (R-131). When the computed proof runs before the search (`[session] computed_beside` off) and closed some of its steps: its file, the steps left as `sorry`, and the computer algebra system's values, as the starting file (R-271). With a cheaper prover: the plan's toolkit above its file with its listing, and after a failure the planner's cheat sheet (R-196, R-197). Where the model is allowed edits: its edit tool on the current file (R-212). An answer told here carries what changed since it was written in the rows it names (R-221). | The claim's prose, the page, the read-back, and every claim of the page that is not proved: their prose, their statements and their marks alike. After a restart: every earlier turn. |
| Formaliser (prover) → the negation's search | The prover's rules and the frozen negation, derived by code from the signed statement. A note that the signed statement may be false through a case it leaves open, and how a counterexample is proved: apply the hypothesis to small values and derive `False`. Twenty turns of its own, beside the proof search. | The page, the retriever's candidates, the proof search's turns. |
| Formaliser (planner) → the plan of a stopped search | The planner's rules (R-115). The frozen statement file and the names it declares, which the lemmas may use. Why the search stopped, the route, the notes for the row, the retriever's candidates, the prover's last file, or its last reply as words where it gave no Lean. The Lean and Mathlib tools and the page tools; the lessons kept about the prover. In a row's tree: the row's adopted steps, signed, the lemmas of the node's last plan the kernel closed and the plan's toolkit, each group under its own head, which the skeleton may use by name and never states again, compiled above it (R-187). `page.closed_facts`, pulled: what the kernel has closed on the page, except what stands above the skeleton; the rules say to state a closed fact as a lemma rather than prove it again, and to prove at once in the file a lemma it can (R-177, R-208). Reasoning on, the page's model, a fresh context. | The prover's turns, the conversation with the Chair, the page beyond the index. |

## Requirements

### R-74 · A search is given the page's accepted statements
A proof search on a claim MUST be given the statements of its page that the kernel has already accepted, as Lean it
may use. Such a statement carries no authority into the new proof: it MUST be elaborated again and MUST pass the whole
certificate check with the proof it serves, exactly as anything else the prover writes (R-5). A proof certified on
another toolchain is given only if it compiles on the kernel's (R-220).

### R-91 · Stubs, conditional proofs and their assembly
A proof search on a row of a plan SHOULD be given the statements of the plan's steps that have not yet closed (a
condition's signed statement, a hidden step's statement as stated, R-177), as stubs (each a theorem whose body is `sorry`) placed above the prover's file by code and never written by the
prover. A proof that uses them MUST NOT set a mark: it is recorded as conditional, with the steps it uses, and the
small print names what it waits for. When those steps have closed (a condition `proved`, a hidden step's file compiled,
R-179), the proof MUST be put together with their accepted proofs, placed first, in code and pass the whole certificate check against the row's own signed statement before a
mark appears. For a row with a plan, the plan's own proof is the row's conditional proof (R-194). A row whose mark is
outdated, its signed statement resting on a definition or an assumption an accepted change replaced, MUST NOT be put
together, or its plan's proof kept as conditional, without a tap: a certificate of that statement cannot bring the mark
back, and Bring up to date is the way on.

Stubs and assembled proofs MUST be merged by the sections of the signed files, each definition once, and a notion of a
plan's own that several steps state MUST appear once. A stub whose definitions are worded otherwise than the row's own
MUST be left out of the search, since Lean refuses the second definition, and while the row is `open` its small print
MUST name each row left out and the names that differ ("c21 not used: its z, r are worded otherwise than this
row's"), at most three rows and then how many more.

A turn MAY import the page's signed definitions and the other steps' statements as Lean modules instead of having them
put above the prover's file; the prover then writes only its own declarations, and an error in the imported modules
MUST be said as the stubs', never as the prover's.

### R-93 · The search on the negation
When a proof search meets the prover's first decline, or its first context ends without a proof (R-114), or the
search ends without a proof, a search on the negation of the signed statement MUST start beside it, with twenty turns of its own. The
negation MUST be derived from the signed Lean in code and frozen as a challenge of its own; it is not a new statement
to sign. It is the signed file whole, its theorem with its `sorry` included, with one theorem added after it, before
the page's `end Page`: `theorem <theorem>_neg : ¬ (type_of% @<theorem>) := by sorry`. Lean elaborates the signed
statement's type and negates it, so code reads no part of the statement: a universe list on the name, an attribute,
a `let` or a default argument, notation are what Lean makes of them. Lean confirms the negation when its challenge is
built (named `<module>Neg2`), before any search on it. A proof of it that used the signed theorem would rest on
`sorryAx`, and a solution that restated the signed theorem would state another negation: the certificate check
refuses both. A kernel-accepted proof of exactly that negation, the text code derives and no other
(`3-statements/marks.md`), or of the one a `negation` event written before this derivation carries (¬ (∀ binders,
conclusion), the theorem cut by a text rule), with the certificate check passed, is `refuted`, with the Critic's
breakdown as for `proved`; the first certificate either search finds ends the other, a refutation found ends the job
before planning, and one statement has at most one negation's search at a time (R-207).

### R-114 · A file with `sorry` is compiled, never certified; the five-turn stop
A prover's file that contains `sorry` MUST be compiled, never certified, and never taken as a conditional proof
(R-91). Its helper lemmas whose own text has no `sorry` and whose axioms Lean reports as the permitted ones MUST be
cached for the row and are given back to the prover verbatim on later turns, and the goals it left come back to the
prover. `admit`, `axiom` and `opaque` stay refused before compiling; `native_decide` is compiled and refused by the
axiom it leaves. The prover's rules MUST say this as code does it. Every turn's file MUST be kept whole in
the page's log, so that a search can be replayed. A file Lean ran on and printed no outline for costs its turn: it is
kept, the prover is told and writes it again, and the search stops on the third such turn in a row; a kernel that cannot
be reached stops the search, the file kept first.

A reply whose file is larger than 1 MiB (or whose words are, where it has no file) is a model that ran on, never a
proof: it MUST NOT be sent to Lean or put into the next turn's context. It is kept whole and costs its turn like a
file Lean could not read: the prover is told its size and writes the whole file again, and the search stops on the
third such turn in a row, its reason on the row.

A row's search and a hidden step's MUST follow one rule: at most four fresh contexts of ten turns each (R-179 for a
step's rounds), both numbers settings. A context ends after five turns in a row that wrote no proof (a file with `sorry` that cached no new helper, a
refusal, or a reply with no Lean in it), after eight turns without progress (fewer errors or a new helper), and after
its turns; no context has a money limit of its own (R-50); the next context MUST be given a cheat sheet written from the last file and message of the context before
(R-196), or, where none is written, that file, and none of the earlier turns. The search stops when its last context
does. A search on the negation and an exercise's Check answer run in one context: five turns in a row that wrote no
proof stop it, eight turns without progress restart it from the proof file, and a restart on the same error as the
last restart stops it (R-127). When the only error of a compile
turn is the kernel's failing to find the theorem or a helper by its name, which no file the prover writes can mend,
the search MUST stop at that turn on the row's warning sign.

### R-234 · The frozen statement's header, as Lean reads it
Code that writes a proof under the signed theorem (the planner's skeleton, the retriever's turns, a bridge, a proof
carried to a restated statement) or puts it back into a prover's file MUST take the theorem's header, from its first
token to the `:=` of its value, where Lean's parser places it, never by a pattern on the text: a universe list on the
name, `lemma` for `theorem`, `open … in`, a `let … :=` or a default argument in the header, and a header repeated in a
comment are each read as Lean reads them; an `open … in` or a docstring over the theorem is the theorem's, and a plan's
lemmas start with what stands before its command and that `open`, as a plain `open`: they are written in the theorem's
context. A prover's file whose header differs from the frozen one gets the frozen header back, its proof from `:=` on
kept as written; a file without the theorem gets the header and `sorry`. When Lean cannot be asked, the job stops on the
row's warning sign; nothing falls back to the text.

### R-253 · What Lean's tools report about a model's file may guide, gate or refuse; it never accepts
What the kernel's snippets report about a file a model wrote (what it declares, each declaration's type hash, what it
uses and refers to, its own declarations' axioms, what it imports, `#print axioms`) MUST be taken only from the lines
code appended after the file, never from a message at one of the file's own lines; two answers of one kind in one
compile MUST be taken as none, with a finding in the central log; and a file after which an appended `#print axioms`
gave no answer has not been read whole (Lean stopped before its end) and MUST NOT count as compiled. These answers
remain untrusted: the file's code runs while Lean elaborates it and can write a message of its own anywhere in the
output. So they MAY guide a search, gate a step or refuse; they MUST NOT accept. Every acceptance that leads to a mark,
or carries a row's signature over to a restated statement (`3-statements/page-history-and-review.md`, the `rfl` tier
among them), MUST be the certificate check's. A forged answer costs work, never a mark: a step closed on one is
caught by the row's certificate check. Every snippet MUST be the text the slow suite last elaborated with Lean, which
records it; the fast suite fails on a snippet changed since.

### R-115 · A stuck proof search plans once, beside its next contexts
A row's proof search whose first context stops without a proof MUST plan, once per signed statement, while its next
contexts go on (*The next context*, above): the first proof either finds, of the search or of the plan's tree, MUST end the other, whose
unfinished steps are then superseded, not stopped; a search that ends before a next context opens (a budget, a hold,
one context) plans after it. With `plan_early` turned off in the gear's Money tab (`./stevinctl spending plan-early off`), the
contexts run to their end and the row plans after them, one after another. The plan is a separate call in a fresh context, with reasoning and the tools of R-113, that writes helper lemmas and a proof of the signed theorem from them. Code MUST
check that this skeleton declares nothing but its lemmas and the frozen theorem, MUST name each lemma after the
theorem itself (the planner names its lemmas as it likes; R-252), and that it compiles with the theorem resting on `sorry` and the permitted axioms alone; a refused skeleton is sent back with
the reason, at most three times. The skeleton starts from the signed file's definition sections and ends the
namespace. Code MUST try each lemma by automation and record a status, never a proof: a lemma automation closes is
marked "closes by automation", is neither attacked nor looked up for coverage, and is still searched. The lemmas
MUST become nodes of the row's tree (R-179), one level under the row, never rows; every other lemma is attacked
before any proof search on it (R-178) unless it is kept with a proof the planner compiled (R-177). The row's
proof from the lemmas is kept as conditional and put together when the lemmas it uses have closed (R-91, R-179).
Once a plan of the row has died, the row is not searched or planned again without a plan of the Genius (R-193).

### R-127 · A name check after every compile; the restart stop
After every compile of the proof search, code MUST look up each name Lean did not find in the pinned Mathlib index and
add the names near it that exist, with their statements, to the compiler's message: the same name up to case and
underscores, a longer name in its namespace, the top-level name, the namespace's names with words in common. A restart
from the proof file that does not change the first error MUST stop the search and say on which error. The same error
is the same first line of text at the same line and column of the prover's file; the text alone is not enough.

### R-273 · A file sent again is not compiled again
Within one search, a file the kernel has compiled MUST NOT be compiled again: Lean says the same of the same file, and
the answer it gave is used. A turn that sends a file the search has sent before is told so, with that turn's number and
what the prover was told then, in place of the compiler's message; otherwise the turn counts as the earlier one did,
towards giving up, a restart and the restart stop (R-114, R-127). A compile the kernel failed on its own is not kept.

### R-274 · Code removes a tactic that ran with no goal left
When the kernel reports "No goals to be solved" at a span of the prover's file that starts and ends on one line, code
MUST delete that span, with the `;` or `<;>` that joins it to the tactic before it and its line when nothing else is
left there, and the next turn MUST compile the result without a model call; the prover is told what was removed and
is shown the file. The repaired file is a proposal like any other: it is compiled, and Lean decides (invariant 1).

### R-131 · The turn limit is per search; a decline is not compiled
The proof search's limit of turns MUST be per search run, not per row, each Prove tap or automatic start having its
own (40 compile turns as shipped, `[session] max_turns_per_claim`, a tutor's derived result included, over its
contexts (R-114); an exercise's Check answer has `[tutor] check_turns`); a second
search on a statement MUST be told where the last one stopped, with its last file and error, or its last reply as words where it gave no Lean. A reply with no Lean in
it MUST NOT be compiled: it is a decline, and in a proof search it counts as a turn that wrote no proof (R-114). The
first decline of a search on the negation ends that search, and the row shows its argument; the first decline of a
hidden step's search ends that search too, and in its first round the step is then attacked once more with the
argument as the lead (R-178), a planner that then plans the step being shown the argument; the first
decline of a row's proof search starts the search on the negation (R-93).

## Not built

### R-75 · A proved lemma usable beyond its page
A lemma the mathematician has proved SHOULD be usable again beyond the page it was proved on. Wherever it is offered,
the rule of R-74 holds unchanged: it is Lean the prover may use, never a mark it may inherit, and the kernel re-checks
it in place. This is a direction, not built; rows can be copied across pages and branches
(`3-statements/page-history-and-review.md`), which is not the same thing.

