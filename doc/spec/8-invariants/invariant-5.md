---
title: "Invariant 5 · Correctness does not depend on where a model or the kernel runs, or how large a model is, and every check can be repeated"
order: 60
---
# Invariant 5 · Correctness does not depend on where a model or the kernel runs, or how large a model is, and every check can be repeated

A mark must mean the same on a laptop with a small model as on a server with the largest, today and in five years. Two things make that so: nothing about correctness is tied to a machine or a model, and every certificate carries enough to be graded again elsewhere.

## The rules

1. **Everything is an endpoint.** Every model, every search service and the kernel are reached through one configurable endpoint each. Moving one between machines changes configuration and no code (R-27, R-28, R-71, R-92). No machine is named by the design: "a machine the mathematician controls" is a role that a laptop, a workstation or a server may fill.
2. **A mark means the same wherever the kernel and the certificate check ran**, and whatever the size of the models that proposed the proof. In no tier does a mark depend on where a model runs (`7-platform/tiers-and-install.md`).
3. **Where the kernel may run is consent, not correctness.** The mathematician trusts the checker as software, not the machine it runs on. Whether the kernel may run on a machine the mathematician does not control is the kernel-checks component of invariant 6 (R-107).
4. **Every certificate records the environment that graded it**, enough to rebuild that environment on another machine and grade the proof the same way: the Lean toolchain; the revision of Mathlib and of every package in the Lake manifest; the checker, its options and the revisions or hashes of every tool that takes part in the certificate check; the permitted axioms and the check's configuration; and the hashes of the challenge and the solution (`kernel/env.py`). The server refuses an accepted certificate without one.
5. **The row names the toolchain, never the machine.** The small print of a `proved` or `refuted` names the Lean toolchain of the certificate's environment. The machine that ran the kernel is kept in the record and is not shown.
6. **A proof is `proved` under the environment its certificate names.** A later Mathlib or toolchain that breaks the proof does not withdraw the mark.
7. **A re-check refuses another environment.** Re-checking a certificate means rebuilding the environment it names; a re-check does not grade under another one, and names each part that differs: toolchain, package revisions, checker tools. It never compares the machine. An archive carries each environment as a Lake project (R-20). A machine may keep earlier environments for re-checks.

What follows from rule 6 for later work that wants to use an old proof is R-220 in `4-proof/assembly-and-reuse.md`: a proof certified on another toolchain is reused only if it compiles on the kernel's present one.
