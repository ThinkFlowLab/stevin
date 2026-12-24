---
title: "Invariant 4 · The prover is adversarial"
order: 50
---
# Invariant 4 · The prover is adversarial

A prover that is rewarded for a proof will find the cheapest thing that looks like one: a redefined symbol, an extra axiom, a statement quietly changed, a file planted where the checker will pick it up. Stevin therefore treats every prover, and every file a model wrote, as if it were trying to cheat, and accepts a proof only through a check built for that. Checking the theorem's text alone proves nothing. The check itself is specified in `3-statements/certificate-and-kernel.md` (R-5).

## The rules

1. **The procedure.** The certificate check is the Lean reference manual's gold standard:
   - the signed statement lives in a challenge file the prover cannot write;
   - the proof is built in a sandbox and its term exported;
   - the elaborated statement is compared with the challenge outside the sandbox;
   - the axioms are checked: `propext`, `Classical.choice` and `Quot.sound` only, and no `sorry`;
   - the environment is replayed by the kernel and by external checkers.
2. **The invariant names the procedure, not one program.** From Lean v4.35.0 the check is the toolchain's own `lake comparator`, run with `--paranoid`. `leanprover/comparator` is kept only to re-check the certificates graded on v4.34.1 (invariant 5).
3. **A Lean project of its own per certification.** Every certification runs in a project of its own, the challenge built there from its signed source, so that nothing another run built can stand for a challenge.
4. **Walls around the check.** The check runs confined like every program a model wrote, in walls of a shape of its own around the sandbox it uses itself (R-63 in `7-platform/confinement.md`).
5. **Every known exploit route is a fixture.** Every exploit route found is kept under `tests/fixtures/lean/`, each refused at a known step, and a fixture is added whenever a new route is found.
6. **A toolkit is part of the certified file.** The planner's toolkit puts model-written theorems and tactic macros above a prover's file. They are compiled and their axioms checked like any proof, and they are part of the certified file, so the certificate check, its statement comparison and its axiom check see through them (R-197 in `4-proof/prover-model-and-toolkit.md`).
7. **Trust begins after elaboration.** The check builds the challenge without the prover's code, compares the elaborated statement outside it, checks the axioms and replays the result with independent kernels. A prover's own file may therefore hold metaprogramming, and so may a toolkit. The gate on what a toolkit may contain (it refuses notation, instances and options placed above every file) is for robustness; it is not the soundness boundary.
8. **What is shown before the check ends.** The procedure is unchanged by what the page shows while it runs: a file the kernel compiled against the signed statement may be shown `proved`, drawn dashed, "certificate pending", and later work may build on it; the check alone makes it final, and a refusal takes it back. A check that ended without a verdict, because it ran out of time or memory, leaves the proof dashed, with a warning sign that says so; it never makes it final (R-272 in `3-statements/marks.md`).
