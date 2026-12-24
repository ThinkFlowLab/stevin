---
title: "Invariant 1 · An LLM may propose; only the kernel may accept"
order: 20
---
# Invariant 1 · An LLM may propose; only the kernel may accept

No model output may ever set a `proved` or a `refuted` mark, or any other mark.

## The rules

1. **Marks are computed, not written.** Every mark is computed on the workspace's machine from the page's records by fixed rules, in the workspace server's fold and nowhere else (`3-statements/marks.md`, R-28, R-41).
2. **No event may carry a mark.** The server refuses any event that carries one, at any depth. The agents can only append events, so no agent can set a mark by any route (`7-platform/machines-and-processes.md`).
3. **Every proposal goes through the same check.** Whatever proposes a proof, the certificate check decides (invariant 4). The Lemma retriever's attempt to close a signed statement with one theorem of Mathlib is no exception: Lean's own suggestion of a term is a proposal like any other (R-70 in `5-agents/lemma-retriever-and-lean-tools.md`). A file the kernel compiled against the signed statement may be shown `proved`, drawn dashed, while the check runs: the fold computes that from the kernel's compile, never from a model, only the check makes it final, and a refusal takes it back. A check that ended without a verdict, because it ran out of time or memory, leaves the proof dashed, with a warning sign that says so; it never makes it final (R-272 in `3-statements/marks.md`).
4. **A model may withhold a mark, never grant one.** The Critic's objection can keep a mark from being shown as complete or from being given; no reading of the Critic's produces one (Critic, `5-agents/critic-and-attack.md`).
5. **An agent's ink carries no mark.** Agents may put ink on the page, a plot or a diagram. The server, not the agent, places it and writes its row, of kind `diagram`. The figure is evidence of nothing, carries no mark and is never formalised (R-83 in `5-agents/experimenter-and-figures.md`).
6. **A mark never depends on the order in which jobs ran** (invariant 9), on where a model or the kernel ran (invariant 5), or on what was consented (invariant 6).
