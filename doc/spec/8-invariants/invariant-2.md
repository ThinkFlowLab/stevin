---
title: "Invariant 2 · Four marks, fixed meanings"
order: 30
---
# Invariant 2 · Four marks, fixed meanings

A row carries one of four marks, and each means exactly one thing wherever and whenever it appears. On a tutor page an exercise row may carry a fifth, `answered`. The marks, their small print and how they are drawn are marks (`3-statements/marks.md`); this file fixes what each may mean.

## The rules

### `proved`

1. The kernel accepted a proof of the **signed** statement (invariant 3), without `sorry`, with no axiom beyond `propext`, `Classical.choice` and `Quot.sound`, and the certificate check passed (invariant 4, R-5).
2. A certificate without the Critic's breakdown is shown as incomplete (invariant 7, R-8).
3. Two kinds of row may be `proved` although nobody signed their statement, and each says so in its small print:
   - **a result the tutor states and proves itself on a tutor page** (R-153): the Critic's reading of the Lean against the row's words, on another model family and before any proof search, stands for the signature; the kernel, the certificate check and the breakdown decide as for any claim. The small print says the statement was read, not signed.
   - **a residue** (R-180): its statement is derived by code from the open leaves of a row's tree, and the mark rules derive it again before its certificate counts, as they derive a negation (R-93). Its small print says "derived by code, not signed", and its `proved` says only what its Lean says. The row it serves is `proved` only by its own assembled proof, certified against its own signed statement.

### `refuted`

4. The same as `proved`, for the negation of the signed statement; the negation is derived by the mark rules, not taken from a model. Repairs of the refuted claim are shown as diffs (R-25, R-26).

### `known`

5. The Librarian found a **verbatim** passage with a locator in a **local copy**, and the Critic's second reading of the passage's sense agrees. A paraphrase never produces it.
6. A local copy is: a paper on the workspace's machine; an entry of the index of named theorems; a stored review; or a paper the mathematician attached to the page, when code identified it from arXiv's and Crossref's records as published or as a preprint (R-124, R-126).
7. A `known` from a preprint is drawn dashed, with "(preprint)" beside it; papers the Librarian fetched from arXiv that name no journal count as preprints. A passage that matches only a model's reading of a paper's page says so. An unidentified paper (a draft, a photograph of notes) is context for the agents and never the source of a mark.
8. A passage found on a Literature tap marks **a row of its own that the server writes**, stated as the source states it; the row the tap was made on keeps its mark and points to it. Where that row's words are the Librarian's typesetting of the passage, the Critic must accept them as faithful and the passage stands directly beneath: the one place where a model's words stand under a `known` mark.
9. **The second reading is asked the right question.** Where the passage is the entry that the index files under the very name the text gives its source, the question is whether that named theorem covers what is written: a specialisation of its parameters and an algebraic rearrangement of its conclusion are the same result and reach `known`; a different bound, other objects or other hypotheses do not. The Experimenter may compare the two forms by computer algebra and the Critic is shown what it found, but the Critic alone decides.
10. **Found and read differently is recorded, never silence.** A passage that was found and that the second reading takes differently is recorded as found, with the disagreement and with no mark.
11. `known` is weaker than `proved` by nature: a signal that there is literature on exactly this. A `known` row can be formalised and proved like any claim.

### `open`

12. Everything else, with the small print naming what evidence exists (R-7).

### `answered`

13. On an exercise row of a tutor page only (R-148). It is computed by fixed rules from the records like the other four: the kernel and the certificate check as for `proved`, the Critic not objecting that the Lean says less than the exercise, and no gap in the answer. A model may withhold it, never grant it (invariant 1).
