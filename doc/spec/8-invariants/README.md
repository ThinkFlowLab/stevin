---
title: The design invariants
order: 10
---
# The design invariants

Nine things about Stevin are fixed. They are what makes a `proved` on the page worth trusting and the workspace safe to think in, and they bind anyone, human or model, who changes the code. Everything else in this specification changes with use; the proof-search strategy underneath, in particular, is explicitly not fixed and is swapped as the field moves.

| | Invariant | In one line |
|---|---|---|
| 1 | An LLM may propose; only the kernel may accept (`8-invariants/invariant-1.md`) | No model output sets a mark; marks are computed from records by fixed rules. |
| 2 | Four marks, fixed meanings (`8-invariants/invariant-2.md`) | `proved`, `refuted`, `known`, `open`, and `answered` on a tutor page's exercise, each meaning one thing. |
| 3 | Statement sign-off before any proof search (`8-invariants/invariant-3.md`) | The mathematician signs the Lean statement, read back in textbook notation; it is frozen and every proof is compared with it. |
| 4 | The prover is adversarial (`8-invariants/invariant-4.md`) | Every proof passes the certificate check as if its author were trying to cheat. |
| 5 | Correctness does not depend on where a model or the kernel runs, or how large a model is, and every check can be repeated (`8-invariants/invariant-5.md`) | Everything is an endpoint; every certificate names the environment that graded it. |
| 6 | Nothing leaves machines the mathematician controls without the mathematician's explicit consent (`8-invariants/invariant-6.md`) | One check-mark per component, changeable at any time, enforced where traffic leaves. |
| 7 | Readable output is part of the deliverable (`8-invariants/invariant-7.md`) | A proof no human can explain is incomplete; the Critic writes the breakdown. |
| 8 | Nothing blocks the mathematician (`8-invariants/invariant-8.md`) | No element of the page waits on an agent; every wait is visible. |
| 9 | Concurrent work behaves as if it had happened in some order (`8-invariants/invariant-9.md`) | What depends on another job's work is decided at the write. |

## How an invariant is stated

Each invariant has a file of its own. Its body states the invariant as it holds today, as rules, with every amendment folded in: a reader of the body learns what is true now and nothing of how it came to be. The requirements that carry an invariant out are named by their numbers and live in the topic modules.

## How an invariant changes

None is violated or changed without a **written case**. A written case:

- is dated, and says what was found, what it decides and where the evidence is;
- names the requirements it touches;
- is kept privately by the maintainers, and the invariant's body is then restated to hold the new rule, so that the body alone says what holds;
- is never rewritten afterwards. A case that a later one overtakes stays, marked overtaken, with a pointer to the case that did.

A written case is the maintainers' to make. A pull request by anyone else that would change an invariant waits for the maintainers' written case first.

