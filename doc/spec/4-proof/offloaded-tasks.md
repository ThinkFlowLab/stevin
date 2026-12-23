---
title: Kinds of offloaded task and how each proof is found
order: 10
---
# Kinds of offloaded task and how each proof is found

The kernel checks any statement written in Lean once a proof exists: an integral, a limit and an ordinary differential
equation are the same to it. Offloaded tasks differ in how the proof is obtained, and therefore in how long the
mathematician waits and whether the wait ends in a proof. This module sorts the tasks into kinds, so that a reader
knows what to expect of each, and holds the one requirement on how a checked answer is sought: the computed proof
(R-271).

## Design

**The kind of a task predicts only the wait.** The kernel and the certificate check treat all kinds alike
(`3-statements/marks.md`, `3-statements/certificate-and-kernel.md`), and no kind lowers what `proved` means. A value
from a computer algebra system, a plot or an enumeration is evidence, and a claim that has only evidence is `open`
(R-7); while a proof is pending, the row's small print says in plain words how it is being sought and what evidence
exists.

Checked answers are where offloading pays most: an untrusted computer algebra system does the search, and the kernel
checks a short certificate. A proof from library lemmas is ordinary proof search (`4-proof/proof-search.md`).

### The kinds

The Mathlib names in the third column were checked on 2026-09-10 and are not re-checked by this specification; the
waits are illustrative estimates, not measurements.

**Checked answer: a computer algebra system finds it, the kernel checks a short certificate.**

| Task | How the proof is found | Lean and Mathlib (checked 2026-09-10) | Typical wait (illustrative) |
|---|---|---|---|
| Antiderivative, definite integral | The CAS proposes *F*; the kernel checks *F′ = f* and applies the fundamental theorem of calculus | `HasDerivAt` and the `Deriv` simp set with `ring`; `fun_prop` for differentiability; `intervalIntegral.integral_eq_sub_of_hasDerivAt`. Integrability side goals are the usual manual part | seconds to minutes |
| ODE: the candidate solves it | The CAS proposes *y*; the kernel checks it by substitution | The same derivative machinery | seconds to minutes |
| Polynomial identity, ideal membership | The CAS finds the cofactors; the kernel checks them | `ring`, `field_simp`, `linear_combination` | seconds |
| Rational and polynomial inequalities | A decision procedure or a certificate tactic | `norm_num`, `linarith`, `nlinarith`, `positivity`, `bound`, `gcongr`; `grind` in core Lean | seconds when the tactic succeeds |
| "For all *n* < *N*, *P n*" | Kernel evaluation | `decide`, `interval_cases`, `omega`. `native_decide` adds an axiom per computation and is refused in a prover's file (R-114) | grows with *N* |
| A number with a rigorous error bound | Verified interval arithmetic | Not in Mathlib: `girving/interval`, `leancert`, Gappa via DSLean | seconds |

**Proof from library lemmas: the agents search for it.**

| Task | How the proof is found | Lean and Mathlib (checked 2026-09-10) | Typical wait (illustrative) |
|---|---|---|---|
| ODE: the solution is unique | Prove the hypotheses of a uniqueness theorem, usually a Lipschitz bound | `ODE_solution_unique` (the Grönwall file), `IsPicardLindelof`; local in time | minutes to hours |
| Limits | Compose limit lemmas: algebra of limits, squeeze, continuity | `Filter.Tendsto` and its combinators; `fun_prop` for continuity. No limit-computing tactic was found | minutes to hours |
| Asymptotics, big-O | Compose asymptotic lemmas | `Asymptotics.IsBigO`, `IsLittleO`, `IsEquivalent` | minutes to hours |
| Series and sums | Comparison tests, known sums, telescoping | `Summable`, `HasSum`, the `tsum` lemmas | minutes to hours |
| Error bound for an approximation | Taylor's theorem with remainder, then an inequality closed by a tactic | `taylor_mean_remainder_lagrange` and relatives | minutes to hours |
| Bounds involving π and e | A library lemma at fixed precision | `Real.pi_gt_d20`, `Real.pi_lt_d20`, `Real.exp_one_near_20`; no general `norm_num` extension for `Real.exp`, `Real.log` or `Real.sqrt` was found | seconds when the precision suffices |

**Missing library: the definitions are not in Mathlib.**

| Task | How the proof is found | Lean and Mathlib | Typical wait (illustrative) |
|---|---|---|---|
| A statement about a notion Mathlib lacks, such as a special function or a concept of solution of a PDE | The missing library is built first | The statement stage reports the gap before anything is built (`3-statements/sign-off.md`) | days or more |

**Evidence: not yet a statement.**

| Task | How the proof is found | Lean and Mathlib | Typical wait |
|---|---|---|---|
| A run that seems to converge, a plot, "no counterexample below 10⁶" | None until a claim is stated. The Conjecturer proposes the claim the evidence suggests ("*xₙ → L*", "*\|xₙ − L\| ≤ C·2⁻ⁿ*", "*P n* for all *n* < 10⁶"); that claim then becomes a checked answer or a proof from library lemmas | `#eval` is not a proof | none; `open` |

**What is found rather than proved.**

| Task | How it is found | Where | Typical wait |
|---|---|---|---|
| A literature claim | A cited passage, verbatim, from a local copy: a named theorem's entry, a paper, a zbMATH review (`5-agents/librarian.md`) | Nothing in Lean until the `known` row is formalised. A paywalled paper yields its review or abstract, and its DOI for the mathematician's own browser | seconds; a `known` row of its own |
| A lemma name | Mathlib's own lists of named theorems; an index of every declaration of the pinned Mathlib; an exact match of the type | `exact?` in a compile turn; Loogle (exact) and LeanSearch (approximate, by an English sentence) among the search services (`7-platform/egress-and-search-services.md`). Every name is checked against Lean's own list of what exists at the pinned revision (R-70) | attached to the claim; sets no mark |
| A signed statement that already is a theorem of Mathlib | The closing attempt: one compile turn tries the attached declarations by name and then `exact?`; only Lean's own "Try this: exact …" counts, and the explicit term then goes through the certificate check like any proof (R-70 in `5-agents/lemma-retriever-and-lean-tools.md`) | For example the mean value theorem written in words, closed by `exact exists_deriv_eq_slope f hab hcont hdiff` with no search turn | one compile turn and the certificate check; `proved` |

### An example on the page

<figure class="shot-taken"><img src="../figures/fig-4-integral-offloaded.webp" alt="Figure 4"><figcaption>Figure 4. An integral offloaded with a certificate, as designed; the screenshot shows the kernel's path only. A first integral is a checked answer: the computer algebra system proposes an antiderivative and the kernel checks a short certificate, so the row is <code>proved</code>. A second has a value from the computer algebra system and no short certificate: the two sawtooth functions jump at different points, so a proof must split the interval or use a Fourier series. It stays <code>open</code>, with the value named as evidence, while the proof search runs. Only the kernel may accept a value. <i>Shown: Calculus page 11: ∫₀ʸ x² = y³/3 <code>proved</code> with its detail open, and ∫ sin <code>refuted</code>; no recorded page holds a CAS-certified integral, so this shows the kernel's path only. The page was served without its kernel, sandbox or agents, so the status strip, where it shows, reads them as unreachable.</i></figcaption></figure>

## How it works

Nothing in the code classifies a claim into one of these kinds before it is tried; the computed proof (R-271) is tried
on every signed statement a Prove tap reaches, after the Lemma retriever and the page's own proofs and beside the proof
search, and it is the model's skeleton that says whether a claim is a matter of computation (it may answer that it is
not). Otherwise the kind shows in what the jobs on a row do: the Experimenter's program in the sandbox proposes a value
or a certificate (`5-agents/experimenter-and-figures.md`), the Lemma retriever attaches declarations and makes the
closing attempt, and the proof search (`4-proof/proof-search.md`) runs on the signed statement whatever its kind. A
claim that needs more than one search is proved through a plan (`4-proof/proof-plans.md`) and its tree of hidden steps
(`4-proof/hidden-step-trees.md`).

The computed proof divides the work by what each part does best. Writing a Lean proof is mostly trial and error over
lemma forms, casts, side goals and the order of tactics; a model turn costs 5 to 20 seconds and a compile in the job's
warm Lean (R-270) under one, so the trial and error is code's. A model writes the proof's structure once, a computer
algebra system computes its values, and code closes the routine steps by trying a fixed ladder of tactics on each,
all of them at once in one compile. A step of the skeleton Lean refuses is code's too: it becomes a `sorry` for the
ladder before the model is asked again. The attempt runs beside the proof search, its files in the job's own REPL
beside the search's, so that a statement it cannot close is proved no later than without it.

## Requirements

### R-271 · A computed proof is tried beside the proof search
Beside the proof search on a signed statement, once per statement, a model MUST be asked for the proof's skeleton: a
tactic proof whose routine steps are `sorry` and whose computed values are named placeholders, each with a SymPy
fragment that computes it; or for its answer that no such route exists, which ends the attempt. The fragments MUST run
in the sandbox only, inside a fixed harness that writes each value as a Lean term; what the computer algebra system
checks itself (a derivative, a substitution) is evidence only (R-7). Code MUST then close each `sorry` by trying a
fixed ladder of tactics in Lean, putting back as `sorry` a step whose ladder failed, for a bounded number of
compiles, and MUST write each closed step with the one rung Lean reported closing it. A step of the skeleton Lean
refuses (a tactic that failed, a term of the wrong type, a block left with goals) MUST first be made a `sorry` by code,
with what follows it in its block, and the skeleton compiled again, a bounded number of times. A skeleton Lean still
refuses, or one with steps left open, MAY be asked for again, a bounded number of times, with Lean's errors or the goals of the open
steps; the skeleton with the fewest open steps is kept. When every step is closed the file goes through the
certificate check like any proof, and the row is `proved` only by its certificate (invariant 1), or tentatively until
it answers (R-272 in `3-statements/marks.md`). The attempt MUST run beside the proof search, its files in the job's own REPL, which takes
`repl_threads` files at once (R-270), never a second REPL for the job, which a machine with one would not have: the
first proof either finds stops the other, and the job's end, however it ends, stops the attempt; and a search that ends without a proof takes the computed one
when it comes. With `[session] computed_beside` off it runs before the search instead, and a file with steps left
open, with the values, is the search's starting file and note. The attempt is recorded on a `computed` event whether it closed or not, and a
statement with one is not tried again.
