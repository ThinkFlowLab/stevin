---
title: The certificate check and the kernel service
order: 50
---
# The certificate check and the kernel service

Lean's kernel is the only component of Stevin that may say a statement is proved. But "Lean accepted this file" is not enough: the file was written by a model that is rewarded for an accepted proof, and Lean runs the file's own code while it elaborates. A model can redefine a notion, shadow a notation, add an instance, weaken the theorem, or plant a declaration the kernel never checked, and end with a file that compiles and whose theorem line reads exactly as signed. The **certificate check** is the procedure that makes an accepted proof mean what the mathematician signed. The **kernel service** is the process that runs it, and every other Lean run, behind one endpoint. This module specifies both, and how a certificate can be checked again elsewhere. Its invariants are `8-invariants/invariant-4.md` (the prover is adversarial) and `8-invariants/invariant-5.md` (correctness does not depend on where anything runs, and every check can be repeated).

## Design

**What the mathematician sees** of the procedure is nothing, and that is intended. A row turns `proved` or `refuted` with the kernel's time and the toolchain in its small print (`3-statements/marks.md`); a proof that fails any part of the check sets no mark, and a refusal is read for what it is and is final for its file (`4-proof/assembly-and-reuse.md`). What matters to the mathematician is that `proved` on this page means the same as on any other installation, whoever wrote the proof and wherever the kernel ran.

**The check** has five parts: the challenge, the build, the comparison, the axioms, the replay (R-5). Trust begins after elaboration: the last three see only the exported terms, and checking the theorem's text proves nothing. The procedure is fixed; the program that runs it may change with the toolchain (`8-invariants/invariant-4.md`). The walls round the build are those of every program a model wrote, in a shape of their own for the certificate check (R-63 in `7-platform/confinement.md`); the kernel service tests its own walls when it starts and refuses to serve unless every escape it tries is refused.

**Every known exploit is a fixture.** Every route by which a wrong proof was ever accepted, found in testing or in review, is kept as a Lean file under `tests/fixtures/lean/` with a test that the check refuses it, at the part that should refuse it. Among them: an added instance, a shadowed notation, a redefinition, a weakened theorem, a `variable`, `sorry`, an added axiom, `native_decide`, reading a key or opening a socket from inside the build, automatic implicit binding, a declaration added without the kernel or with the kernel's type check skipped, and a doctored build product for another challenge. A fixture is added whenever a new route is found.

**The kernel service** is one process behind one configurable URL (R-92). It offers

- **compile**: a file compiled with its messages, for the short turns of a proof search, the gates of the statement stage, `lean.try`, and the questions code asks of Lean. Never a certificate. A caller MAY ask for its own wall clock, shorter than the service's default for a turn that must not hold a slot long, or longer, up to a ceiling of the configuration, for a file whose size needs it (an assembled proof's check before its certificate); the answer says the clock the run had;
- **challenges**: freeze a signed statement (R-14 in `3-statements/sign-off.md`);
- **certify**: the certificate check of a solution against a challenge, answered with each part's verdict and the environment that graded it;
- **info**: the environment it would grade under.

It runs as many cold Lean runs at once as it has slots, one run to a slot (`7-platform/machines-and-processes.md` says how many a machine gets), runs on one challenge name waiting for each other; a certification from Lean v4.35.0 takes five slots at once, one per external kernel; one checkout serves every run (R-186 for a machine with several accounts).

**A certificate says by what it was graded, not where** (R-28, R-92), and a page's archive can be re-checked on another machine under the same environment (R-20). A proof is `proved` under the environment its certificate names: a later Mathlib that breaks the proof does not withdraw the mark; the proof is then not reused by other jobs until it compiles on today's toolchain or is proved again (R-220 in `4-proof/assembly-and-reuse.md`).

## How it works

**At a signature**, the server asks the kernel service to freeze the statement: a challenge file under a name of its own, with the row's definitions and assumptions as code put them together, inside `namespace Page`.

**At a proof**, the driver sends the solution to *certify*. The service builds a fresh project, builds challenge and solution confined, runs the checker, parses its transcript into the five parts and answers with each part's verdict, the times and the environment. The driver appends the answer to the page's log as a certificate event, and the fold derives the mark (`3-statements/marks.md`): it accepts a certificate only of exactly the row's frozen challenge, or of the negation that the mark rules derive from it, with every part passed and an environment named.

**What code asks of Lean.** So that no caller has to guess from the text, the service also answers what a compiled file declares in the page's namespace (R-155 in `3-statements/definitions-and-assumptions.md`) and the outline of a file as Lean's own parser reads it (each top-level command, the name it declares, where it begins and ends). The gates of `3-statements/sign-off.md`, the comparisons of `3-statements/definitions-and-assumptions.md` and the assembly of `4-proof/assembly-and-reuse.md` rest on these.

## Requirements

### R-5 · `proved` derives from the five-part certificate check

A `proved` mark MUST be derived from a certificate check with five parts, the gold standard of the Lean reference manual:

1. *the challenge*: the signed statement lives in a challenge file the prover cannot write, which the server writes at the signature from the signed text, with `sorry` for a proof, read-only and never overwritten (R-14);
2. *the build*: the proof is built confined, in a sandbox, and its term exported; the prover's file may contain anything Lean accepts, metaprogramming included, and nothing it does while it is built is trusted;
3. *the comparison*: the proved declaration MUST match the challenge as an elaborated term, compared outside the sandbox, by a program the prover's code never ran in, so that a theorem line that reads the same over a changed definition, notation or instance does not match;
4. *the axioms*: the proof MUST contain no `sorry` and use no axiom beyond `propext`, `Classical.choice` and `Quot.sound`;
5. *the replay*: the exported environment MUST be replayed by the Lean kernel and by external checkers, which rebuild every declaration the proof reaches from the export alone, so that a declaration added without the kernel is refused.

A model's output MUST NOT set the mark. Until the check answers, a file the kernel compiled clean against the signed statement is a tentative proof, `proved` drawn dashed, which the check makes final or takes back (R-272 in `3-statements/marks.md`).

From Lean v4.35.0 the check MUST be Lean's own `lake comparator`, run with `--paranoid`, so that besides the Lean kernel the export is replayed by five external kernels, nanoda, Lean's paranoid checker (leanchecker-paranoid), lean4lean, con-leche and con-ron; the five run at once, each its own run of the check taking a slot of its own of the kernel service, the certification's clock is 1.75 times that of one run (the five at once measured 1.38 times one run, and the rest
is margin), and each MUST accept. A check whose run was cut or died is asked once more with the five one after another, the rest not begun once one has not accepted (R-272 in `3-statements/marks.md`); all five MUST still accept. A certificate graded on v4.34.1 is re-checked with `leanprover/comparator`, `lean4export` and nanoda, built at pinned commits, which grade nothing else. An environment that graded a certificate MUST NOT be dropped: a certificate can always be re-checked in the environment that graded it (R-20).

Every certification MUST run in a Lean project of its own: the challenge copied there read-only and built there from its signed source, the solution built in that project's build directory, which is the only writable place on the search path and which no other certification can write, and the project deleted afterwards, so that nothing another run built can stand for a challenge. A proof assembled from parts is certified as one file (R-252, R-256 in `4-proof/assembly-and-reuse.md`); one on record that was certified as Lean modules is checked again as modules in such a project, by the same check.

### R-20 · A page exports as one archive that can be re-checked

A page MUST be exportable as one archive (the page's log with the outputs kept whole (R-111), the folded rows, a readable list of them, the ink as an image, the signed statements and accepted proofs as Lean files byte for byte, the signed definition and assumption rows as Lean files of their own and never as challenges, with the modules of a proof certified as modules, the configurations of the certificate check, a manifest of hashes) that another machine can re-check without the runtime (`./stevinctl recheck <archive>`). The archive MUST carry, for every environment that graded an accepted proof, a Lake project that rebuilds it. The re-check verifies the manifest, writes each certified statement as a fresh challenge, MUST run the full certificate check of R-5 on the archived proof and MUST NOT touch the original challenges. A re-check MUST NOT grade a certificate under another environment than the one it names; it names each part that differs (the toolchain, a package's revision, a checker's commit, the axioms), and it never compares machines. A machine MAY keep earlier environments for re-checks; a certificate is graded by the one that reproduces it.

### R-28 · Correctness does not depend on where a model or the kernel runs

Correctness MUST NOT depend on where a model or the kernel runs or on a model's size: every mark is computed where the workspace runs, from the records, by the rules of `3-statements/marks.md`; the kernel's checks behind a mark run where the configuration puts them, and each certificate names the environment that graded it (R-92). Where the kernel and the Librarian's verifications may run is a matter of consent (R-107), not of correctness.

### R-92 · The kernel service

The kernel service MUST be one configurable endpoint (R-27), and MAY run many Lean runs at once where its machine has the cores. By default it is the one on the machine where the workspace runs; an installation MAY name another on a machine the mathematician controls, or, while the mathematician consents to kernel checks (R-107 in `7-platform/consent.md`), on one the mathematician does not. When it does not answer, or runs another Mathlib revision than the workspace machine's, the workspace machine's own kernel MUST stand in; a certification on a kernel that lacks the challenge MUST freeze it from the signed text first. Every certificate MUST name the environment that graded it, enough to rebuild it on another machine and grade the proof the same way: the Lean toolchain; the revision of Mathlib and of every package in the Lake manifest; the checker, by its name and commits or, for `lake comparator`, `--paranoid` and the hash of every toolchain binary that takes part; the permitted axioms; and the hashes of what was graded (the challenge, the solution, the configuration, and the modules where the proof was certified as modules). The server MUST refuse an accepted certificate without one. The machine that checked stays in the record and MUST NOT be shown on the row.

### R-186 · `autoImplicit` off; a pool of Lean runs per machine

Every file a compile turn sends to Lean MUST be compiled with `autoImplicit` off: a misspelt or unbound name is an error, not a new variable bound out of sight. On a machine with several accounts, every account's kernel SHOULD take a token of one pool of Lean runs shared by the machine before each run, so that the accounts together stay within the machine's cores.

