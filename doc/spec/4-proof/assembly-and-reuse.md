---
title: Putting proofs together and reusing closed work
order: 60
---
# Putting proofs together and reusing closed work

A row's proof is rarely one file a model wrote. It is put together by code: the plan's proof, the accepted proofs of
the steps it uses, a toolkit, the page's signed definitions, a bridge from a node that says the same. A fault in this
glue wastes proved work or sends a malformed file to the certificate check. This module states the rules the glue
follows. None of them is part of what makes a mark sound: the certificate check decides that alone
(`3-statements/certificate-and-kernel.md`). They decide whether the file that reaches it is the file that was meant.

The words this module uses, beside the glossary's (`1-overview/concepts.md`):
- a **step** is a statement a row's proof plan rests on, proved on its own (`4-proof/proof-plans.md`,
  `4-proof/hidden-step-trees.md`); a **stub** is a step's statement with `sorry` for its proof, which a search imports;
- a **Part** is a model's accepted Lean as Lean's parser read it: the theorem it proves, its declarations with their
  exact text, its options and `open`s (R-254); its **helpers** are its declarations other than that theorem;
- a **toolkit** is the lemmas and tactics a plan's model wrote for all its steps to share, named after the row
  (`4-proof/prover-model-and-toolkit.md`); its entries are not any part's helpers;
- a **bridge** is a fixed short proof, written by code, of a step from an adopted row that says the same
  (`4-proof/hidden-step-trees.md`);
- a declaration's **type hash** is the hash Lean computes of its type, prefixed by the toolchain that computed it; two
  statements with the same type hash say the same thing;
- `inspect` is the Lean command the kernel service appends to a file to report what it declares, each declaration's
  type hash and the constants it uses; the **challenge** is the frozen file of the signed statement and the
  **solution** the proof file graded against it (`3-statements/certificate-and-kernel.md`);
- `Page` is the namespace in which every row's statement and proof are declared.

## Design

Three rules. Lean reads every file code puts together before anything rests on it (R-219), and a model's proof is kept as
the parts Lean's parser reports, never as lines (R-254). A refusal by the certificate check is read for what it is
and is final for its file (R-257). A proof certified on another toolchain is reused only after Lean has compiled it
on the kernel's toolchain (R-220); the mark itself stands on its certificate whatever toolchain the kernel runs
later (`8-invariants/invariant-5.md`, `3-statements/certificate-and-kernel.md`).

A theorem of a Lean source fetched for the page (`5-agents/papers.md`, R-289) is **reviewed** the same way, on the
mathematician's tap (R-290). Code decides from the source's text whether it is simple enough to review here: it needs
only Mathlib, and the theorem's file with the files it imports is small. Then the prover puts it into one file, the
kernel compiles it, and the Formaliser reads its statement back. Anything else is handed to the mathematician's own
coding agent with a brief. A review sets no mark: it says that a single file, edited by the prover, compiles on our
Lean, not that the source builds as published.

When it works the mathematician sees almost nothing: a row whose steps have closed becomes `proved`. When it does
not, the row's warning sign says which of four things happened:

- **the workspace put a file together wrongly**: its own failure, naming the part that broke the file; nothing was
  sent to the certificate check;
- **the certificate check refused the file**, with the reason; the same file is not sent again, and Prove is not
  started again by the workspace;
- **the run of the check died**: the file may be certified again;
- **a proof on record no longer compiles on the kernel's toolchain**: the row keeps its mark, and its small print says that the
  proof is left out of other jobs and that Prove proves it again.

Behind these stand three rules for all code that reads or writes Lean, not only the glue: Lean is asked what Lean
text means (R-235), Lean written from a template is checked by Lean (R-236), and a string rule on Lean text is a
deviation with its reason, its check by Lean and its tests (R-237).

## How it works

The parts of a file and the declarations it reports come from Lean itself, through the kernel service
(`3-statements/certificate-and-kernel.md`): the inspection of a compiled file (`kernel/decls.py`), the outline of its
top level (`kernel/outline.py`), and the Parts built from them (`agents/leanfile.py`), whose `render` is the one
writer of a file code puts together. A check of a proof on today's toolchain is one compile, recorded on the
row as a port event, once per certificate.

### How Lean flows through the workspace

Lean text comes from a model, is read by Lean once into a structure that keeps what Lean reported, and every file or
module code writes is written from those structures and read by Lean again before anything rests on it. The four
figures follow one proof: a model's reply becomes a Part (Figure 18); a prover's turn compiles its file with the other
steps' statements as modules and hears what Lean says of it (Figure 19); the row's proof is written from the steps'
Parts as one file with a namespace per part, read by Lean and certified (Figure 20); and a recorded proof is reused,
shown and asked about (Figure 21). Below its boxes each figure carries the same running example: a claim c1, n² + n
is even, planned as two steps whose provers both name a helper `aux`, and a later row c2 proved from c1; its Lean, its
Parts, the files and Lean's answers are what the workspace and the kernel produced for it, with `…` where text is left
out. Each figure is written by `doc/lean-dataflow.py`, as built.

<figure><a href="../figures/lean-flow-1-in.svg"><img src="../figures/lean-flow-1-in.svg" alt="Figure 18. From a model's reply to a Part: the candidate file in the page's scope, Lean's outline of it, normalised into a Part, and what is recorded beside the file; the example: step c1_s2's reply, its outline, its Part and its event."></a>
<figcaption>Figure 18. From a model's reply to a Part: the candidate file in the page's scope, Lean's outline of it, normalised into a Part, and what is recorded beside the file; the example: step c1_s2's reply, its outline, its Part and its event.</figcaption></figure>

<figure><a href="../figures/lean-flow-2-turn.svg"><img src="../figures/lean-flow-2-turn.svg" alt="Figure 19. A prover's turn: the candidate and its stubs split into the Defs and Stubs modules and the turn's file, compiled by the kernel with commands that ask Lean what the file declares, uses and rests on, and the answers to the gates and the prover; the example: step c1_s2's turn."></a>
<figcaption>Figure 19. A prover's turn: the candidate and its stubs split into the Defs and Stubs modules and the turn's file, compiled by the kernel with commands that ask Lean what the file declares, uses and rests on, and the answers to the gates and the prover; the example: step c1_s2's turn.</figcaption></figure>

<figure><a href="../figures/lean-flow-3-certified.svg"><img src="../figures/lean-flow-3-certified.svg" alt="Figure 20. A row's proof: the Parts it rests on written as one file with a namespace per part, read by Lean first, certified by lake comparator, recorded with its parts, and kept in the archive; the example: c1's file, its two helpers aux each in its part's namespace."></a>
<figcaption>Figure 20. A row's proof: the Parts it rests on written as one file with a namespace per part, read by Lean first, certified by lake comparator, recorded with its parts, and kept in the archive; the example: c1's file, its two helpers aux each in its part's namespace.</figcaption></figure>

<figure><a href="../figures/lean-flow-4-reuse.svg"><img src="../figures/lean-flow-4-reuse.svg" alt="Figure 21. Where a recorded proof goes: reused in later work, relinked from its Parts into a row's proof, shown on the page and to the agents, and asked of Lean; the example: c2's file, relinked from c1's three Parts."></a>
<figcaption>Figure 21. Where a recorded proof goes: reused in later work, relinked from its Parts into a row's proof, shown on the page and to the agents, and asked of Lean; the example: c2's file, relinked from c1's three Parts.</figcaption></figure>

What is text and what is a module, as built:
- **Text**: a model's file; the file a turn compiles; every proof code puts together, and what the record, the
  page, the agents, the report and the archive keep and show: one self-contained Lean file.
- **A module**: within a turn, the page's definitions and the other steps' statements the file imports
  (`Parts.<X>.Defs`, `Parts.<X>.Stubs`, statements only, never another step's proof), built by the kernel in a project
  per set of modules. A proof the namespaced writer cannot write (one name at `Page` with two texts) is joined into one
  file as R-256 says and certified as that file; a text Lean has not read as a Part is never joined (R-256); a
  certificate on record graded as modules stays checkable from the archive.
- **What Lean read, held as data**: a Part per accepted file (its declarations with their exact text), the outline of
  every text code reads, the type hashes and uses `inspect` reports. Code decides from these, never from the text.

Why both, each where it serves better:
- **The proof is text** (R-252):
  - a proof MUST come out of the archive as one Lean file a mathematician loads into their own environment, which a
    set of modules is not;
  - certified as modules it took 1.6 times as long as the one file (191.5 s against 122.8 s)<sup><a href="#note-modules-cost">1</a></sup>:
    the check builds every module from source, and each module is a Lean run that loads Mathlib again;
  - that cost is not cut by narrower imports per part: a model that writes Lean cannot be relied on for Mathlib's module
    paths, and a narrower import changes what `simp`, instance search and the other automation see, so a proof that
    compiled against the whole of Mathlib may fail against a part of it. Every Lean file a model writes imports
    Mathlib whole, the fastest way to a file that compiles, and one file loads it once;
  - the namespaces already keep the parts apart: each part's helpers, the names Lean generates and its anonymous
    instances are qualified by the part, so they never meet, and no body is renamed.
- **A turn's stubs are modules** (R-255):
  - a stub pasted as text lands inside the prover's scope (after its theorem, inside its `noncomputable section`, under
    its options and `open`s) and mixes with it; imported, it is seen exactly as Lean declared it, whatever the prover's
    file opens or sets;
  - an error in a stub is reported against the stub's module, not shown to the prover as one on its own line;
  - a set of modules is built once in its own project and reused across turns, where pasted text is elaborated again
    at every turn;
  - only statements are imported, so the prover's file neither sees another step's proof nor restates or changes a
    stub.
- **Where they meet:** a step is accepted as a Part with its stubs as modules, as its turn compiled it, and its
  declarations are then written into the one file inside the step's namespace.

<small id="note-modules-cost"><sup>1</sup> The set-up: one recorded proof of a row, 1 727 lines in 16 parts: a toolkit
of 25 short lemmas (2 to 80 lines each), the row's theorem, and its steps one level below it, each step's proof between
3 and about 220 lines, most with helpers of their own; 72 declarations in all, on 4 signed definitions. The steps use
one another, so the modules are built mostly one after another. Each module imports only the modules of the parts it
names; importing every module before it took 230.8 s, 1.9 times the one file. Both were graded the same way: the
certificate check (`lake comparator --paranoid`), from source, no cache, one proof at a time on an otherwise idle
64-core machine; both accepted. Compiling the file without the certificate check: 89.3 s as modules, 18.1 s as one
file.</small>

**The test of this module is the glue replay** (R-258). Each recorded part, assembly and closed step is done again
by the glue as it now is and judged by Lean on the kernel's toolchain: it compiles; it declares what it should; the
theorem's type hash agrees with its statement; a closed step is accepted as a part with its stubs as modules. Every
one is compiled; the certificate check, minutes a file, runs on a rotating sample of assemblies. A file that does not
compile on the kernel's toolchain as recorded is set aside and counted, not failed. Fresh shapes written by a cheap model may be added to a run, for at
most $1 a run. Every glue failure found live becomes a fixture or a mutation in the tests, as every exploit route is
a fixture.

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Formaliser (prover) → a source's theorem in one file (R-290) | The theorem's name, its file and the files of the source it imports (each after what it imports), the source's toolchain and the kernel's; in later turns the compiler's errors, whole, or that the file declares no such theorem or rests on `sorry`. | The page, its rows and its papers; the source's other files. |
| Formaliser → the assembled statement read back (R-290) | The theorem's binders and type as Lean's outline reads them in the assembled file. | The proof, the source, the prover's turns. |
| Formaliser (prover) → a proof again on the kernel's toolchain | Prove on a row whose accepted proof does not compile on the kernel's toolchain (R-220): the prover's rules, the signed statement, the proof on record as its first file, and a note naming both toolchains and the first error, asking to change only what the new Mathlib needs. For a proof put together from a tree, the same for each step that fails, as a hidden step's search: its own Lean, the plan's toolkit as its stubs, never certified alone. | The page, the rest of the tree, the other steps of the certificate on record. |

## Requirements

The requirements run from the general to the particular: how code reads and writes Lean anywhere (R-235 to R-237);
how a model's proof is kept (R-254) and how files are put together from what was kept (R-255, R-252, R-256); what Lean
and the certificate check say of such a file (R-219, R-257); reusing a proof certified on another toolchain (R-220);
reviewing a theorem of a Lean source (R-290); and how the glue is tested (R-258).

### R-235 · What Lean text means is asked of Lean
Code that reads Lean text, anywhere in the workspace, MUST ask Lean what it means: which declarations a file has, what
a proof or a statement uses, a theorem's binders and conclusion, where a declaration begins and ends. It MUST hold
what it read in a structure that keeps what Lean reported (the parts of a file, a declaration's exact text, the names
it uses), and MUST NOT read it again from the text by rules on its characters or lines. Lean's own output (its
messages, a goal state) and text that is not Lean are outside this rule. The lines code writes as its own markers
(`-- page definition …`, `-- the statement`) and the page's `namespace Page`/`end Page` are code's format, not
Lean's: code MAY read them only in a file it wrote, where no model-written text holds one. A model's file is never read
by them: a signed section is found there by the exact text code writes for it, a marker the model wrote is dropped
and the model told, and model text that holds one is refused where it enters a file code writes.
A program code writes to ask Lean (the outline, the inspection) MUST call Lean's API within its preconditions: a text it parses with an input context of its own is elaborated in that text's context, never in the program's file, where Lean resolves the text's positions against the wrong source. Lean runs there with a panic aborting it, so a broken precondition ends the read with no answer (signal 6, or 11 inside the walls) rather than an answer computed after a panic. Such a program MUST fit one request the kernel service reads: the files read before every text (the plan's toolkit) written once for the texts that share them, and only the newest of a toolkit's versions that holds an older one whole, the texts in as many requests as they need. A request the service refused without running Lean is no answer about its texts: none is marked unreadable, and they are asked about again at the next assembly.

### R-236 · Lean written from a template is checked by Lean when it is written
Lean that code writes from a template (a challenge, a negation, a bridge, a stub, a module of an assembly) MUST be
checked by Lean when it is written, against what it must mean: the names it declares, a theorem's type by its hash, an
equation between two statements by `rfl`. A template whose Lean fails that check MUST NOT be used, and the failure is
the workspace's own.

### R-237 · A string rule on Lean text is a deviation, with its reason, its check and its tests
Where Lean cannot be asked (R-235), code MAY read or change Lean text by a string rule (a regular expression, slicing,
a rule on lines) only as a deviation, which MUST:
- say in its documentation why Lean cannot be asked there;
- have what it produces checked by Lean before anything rests on it;
- be tested on recorded files and on mutations of the shapes a model writes (a projection such as `.2.2`, a name
  qualified `Page.x`, `open … in`, a name inside a comment or a string, `let … :=` inside a type);
- be named as a deviation when it is proposed.

A change that widens a string rule to mend a misreading is a stopgap: it MUST be recorded as one, with its
replacement by Lean's own reading planned.

### R-254 · A model's proof is kept as what Lean's parser read of it
What a model writes of the page's scope (`namespace Page`, `end Page`, the section markers, a name qualified `Page.`)
MUST be dropped by code, and a prover MUST be told so on its next turn. A proof a model wrote MUST be kept as what
Lean's parser reads of it, a Part (its declarations, their exact text, its options and opens), never re-read by rules
on its lines, and a file code puts together MUST be written from Parts, by one function. A declaration that cannot be
carried into another file (`variable`, `namespace Foo`, `attribute`, …) MUST be refused with the reason, which the
prover is told.

### R-255 · A file's stubs are modules it imports, never text pasted into it
Wherever code compiles a file with stubs (a search turn; the question which `proved` rows a file uses; a plan's
skeleton, its lemmas stated with `sorry`, and its file; a lemma's fit to its parent; a cheat sheet's lemmas; the
toolkit's fit to a step; a plan whose proof rests on steps not yet closed; a bridge), the stubs MUST be modules the file
imports, never text pasted into it. The modules and the file MUST be written from the commands Lean's outline lists in
the file, the statement and each stub, asked of Lean before they are written: the file's commands keep its own line
numbers, the statement's notions and each stub are taken by the names Lean reports, and the page's signed sections come
from the records (the markers code writes around them, comments Lean never reports). A step's file that compiled MUST be
checked as a part with the stubs and facts above it as modules it imports, as its turn compiled it; the question which
`proved` rows a file uses is asked with the plan's toolkit written before it in the same file. A signed statement whose
theorem is not declared inside `namespace Page` has no plan's steps searched: its row says to formalise it again first,
and its own search, without steps, goes on. A page whose statements were all signed outside the namespace (before every
statement went inside it) has its formalisations and proofs left out by the record's format 3 (R-243), its ink and rows
kept, and its rows may be formalised again.

### R-252 · A row's proof is one file with a namespace per part
A proof code puts together from accepted parts MUST be one self-contained Lean file, the file the certificate check
grades, the record keeps and the archive gives. Each part with a theorem MUST be written inside a namespace of its own
within the page's namespace (`Page.<its theorem>_<a hash of its declarations>`), its theorem, the definitions a step's
statement declares and the row's theorem declared at `Page` (written `theorem _root_.Page.<name>` inside the part's
namespace, which Lean declares as `Page.<name>`); a toolkit's declarations at `Page`. For example, two steps whose
provers each named a helper `aux` give `Page.c1_s1_2177393d.aux` and `Page.c1_s2_ab027592.aux`, beside `Page.c1_s1`
and `Page.c1_s2` (Figure 20). The same declaration
(name and text) in two parts MUST be one, at `Page`; a part's text twice, once; a second proof of a step already held,
left out. A name declared at `Page` twice with different texts MUST be refused, and the parts are then joined as R-256
says, without a namespace per part. No body MAY be renamed. So a model MUST be given no rule for naming its helpers (a prover's helpers, a planner's
lemmas, a cheat sheet's lemmas; a toolkit's entries, shared at `Page`, keep theirs): two parts' helpers of one name,
the names Lean generates for them and their anonymous instances are qualified by their part and never meet. Lean MUST
read the file first (R-219), and no part's helper MAY be declared at `Page`. The certificate MUST record the parts the
file holds, in order, beside it. A proof that a row's assembly reuses (a step's tree, to its three levels, R-179; a proved
row it rests on) MUST enter as the files it is made of, each a part with its namespace, never as a file joined before.

### R-256 · A proof that cannot be written with a namespace per part is joined
A proof that cannot be written as R-252 says (one name at `Page` with two texts) MUST be joined from its Parts: its parts' declarations in order inside `Page`, each name once: the same text one declaration; a
theorem named as an earlier, different one, or a helper named as a part's theorem, renamed in its own part; a
definition named as an earlier one taken once, the first, the type hashes telling the two apart before the check. The
joined proof is certified as one file. A proof taken whole outside a row's assembly (re-proving, a copy, a review, the
check on a new toolchain) is the Part kept beside its file, its parts joined so. A certificate on record that graded a
proof as Lean modules, one per part, MUST stay checkable: the archive carries its modules and the re-check grades them,
with the same check (the statement compared as an elaborated term, the axioms, and every kernel's replay of all that
the solution reaches).

Every text MUST be read by Lean as a Part before it is put together, either way: the records' files, and the files
code writes to join a node, each read with its node's theorem and statement (a bridge from an adopted step or a proved
fact, a residue leaf's projection from the residue). A text with no Part MUST NOT be joined by its text, by any rule:
the job that needed it ends on the row's warning sign, naming the part and why Lean did not read it (Lean ran and
printed no outline for it, or its file is not one a part may be). A text Lean was not asked about (the kernel down, a
request it refused unread) is not set aside, and is read again at the next assembly.

### R-219 · A file code puts together is read by Lean before the certificate check
A file code puts together from accepted parts (a row's proof from its steps, a bridge from a closed node, a plan's
proof, a proof certified again after a review of the page, `3-statements/page-history-and-review.md`) MUST be read by
Lean before the certificate check: compiled, every theorem it should declare declared once in the page's namespace,
under its own name, with the type its part was accepted with, and nothing inside a second `namespace Page`. A file that
fails MUST NOT reach the certificate check: it is the workspace's own failure, on the row's warning sign, naming the
part that broke it.

### R-257 · A refusal by the certificate check is read for what it is, and is final for its file
A refusal by the certificate check MUST be read from its transcript for what it is: the solution file (it does not
declare the theorem), the challenge built from the signed statement (it does not declare its theorem), a bug of the
checking tool (a panic), or a run that died. It is final for its file: the same file MUST NOT be certified again
unless the run died. A row whose steps have all closed and whose assembled proof was refused ends its job on the
warning sign with the reason; it is not a dead plan (`4-proof/proof-plans.md`, R-192), never asking for ideas or
making a residue; and the workspace MUST NOT start Prove again by itself on that proof. A proof search stops at once
when the signed statement does not declare its theorem.

### R-220 · A proof certified on another toolchain is reused only if it compiles on the kernel's
A `proved` row's accepted proof MUST NOT be reused (a fact a tree's step may use, a `proved` row given to a search or
compared with a node, a part of an assembly) on a toolchain other than the one its certificate names unless it
compiles there; it MUST be compiled on the kernel's toolchain once for each toolchain, without a model, before it is first reused, and
the result recorded on the row (a port event). A proof that does not compile MUST be left out of every job, and the
row's small print MUST say so and that Prove proves it again; its mark stands on its certificate. Prove on such a row
MUST search its signed statement from the proof on record, told the first error and both toolchains and asked to change
only what the new Mathlib needs, and certify anew; a proof put together from a tree's steps MUST be repaired step by
step: each step it took compiled on the kernel's toolchain with the plan's toolkit, a step that fails searched again
from its own file as the tree searches one, told the error, and the row's proof put together again from the steps'
newest files and certified; with no step failing it is only put together and certified. An assembly waiting on such a
step MUST say which row to prove again. A step's type hash names its toolchain and MUST NOT be compared with one of
another.

### R-290 · A theorem of a Lean source is reviewed on the simple path, and handed off otherwise
A review of a theorem of a fetched Lean source MUST start only on the mathematician's tap on the Chair's proposal,
which names the source, the file and the theorem; the server MUST take them from the proposal. Code MUST decide whether
the source is on the simple path before any model is asked and before Lean runs on its files: it is off the path when
it is Lean 3, when the theorem's file or a file of the source it imports imports a module that is neither the source's
nor of Mathlib and what Mathlib depends on (a package the source's `lake-manifest.json` names and these files do not
import does not matter), or when those files are together over `[source_review] max_lines`. Their lines MUST be counted before Lean reads them, and which
modules a file imports MUST be asked of Lean's header parser (R-235), in a program that does not import Mathlib.

On the path, the prover MUST be given those files and both toolchains and write one file in compile turns, up to
`[source_review] max_turns` and `max_dollars`. The kernel judges the file (invariant 1): it MUST compile, and the
kernel's own reading of it MUST declare the theorem; its axioms, `sorryAx` among them, are the kernel's. Whether the
statement is the source's as written MUST be read by Lean's parser in both files, and said as unknown where the source
states it with a command of its own. The Formaliser MUST read the statement back, and compare it with a statement the
review was asked with. The notice MUST say that a single-file version edited by the prover compiles on the kernel's
Lean and that whether the source builds as published was not tested, and MUST show the differences between the
source's files and the assembled one, all of them kept as an output. A review MUST NOT set a mark.

Off the path, or when the assembly reaches its ceiling, the notice MUST say why without being asked, and MUST carry a
brief for the mathematician's own coding agent: the source's URL and commit, the file, the theorem, both toolchains,
the reason, and what to bring back (one Lean file, checked through `stevin-mcp`). The workspace MUST NOT send the brief
anywhere or call a coding agent. A review cut by a restart MUST end failed, saying so, and MUST NOT run again unasked.

Not built: the assembled proof of a theorem that is a row with a signed statement going on to the certificate check;
a coding agent called by the workspace, which would be a component of its own with a written case.

### R-258 · The glue is tested on every proof on record, and every failure found in use becomes a test
Every change to how proofs are put together MUST be run against every proof file on record, each assembly done again
and judged by Lean. Every failure of the glue found in use MUST become a test: a recorded file that shows it, or a
mutation of the shape that caused it, as every exploit route is a fixture (`8-invariants/invariant-4.md`).
