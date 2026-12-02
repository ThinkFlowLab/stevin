---
title: Motivation
order: 20
---
# Motivation

Why the workspace is a page of ink with marks beside it, and why every answer in natural language stays `open`.
The design rests on published accounts of how mathematicians work and on what is known in 2026 about language
models doing mathematics in prose. Each source names the design decision it supports; the full citations are in
`9-project/references.md`.

## Mathematicians think on paper and at boards before they think in symbols

All items were checked on 2026-09-10.

| Source | What it says | What the design takes from it |
|---|---|---|
| Hadamard (1945) | Working mathematicians, Einstein among them, report that words play little role in their thinking. | The canvas accepts sketches first; nothing is read until the mathematician asks, by a lasso. |
| Pólya (1945, 1954) | "Draw a figure", "Analogy"; guessing is learnt alongside proving. | A guess stays `open`; an agent may propose, only the kernel promotes a claim to `proved`. |
| Thurston (1994) | Mathematicians use "vision, spatial sense, kinesthetic (motion) sense" and draw pictures in conversation. | The board is the primary surface; in collaboration people may edit each other's ink (`2-page/collaboration.md`, not built). |
| Tao (blog, undated) | Three stages: pre-rigorous, rigorous, post-rigorous. | A claim starts as ink with no mark; the marks record its passage to rigour without forcing it early. |
| Barany and MacKenzie (2014) | Writing on a blackboard is "supremely open to annotation, adaptation, and reconfiguration". | Ink stays ink after it is read; the reading lives in the margin. |
| Giaquinto (2007) | Visual thinking is often "a means of discovery, understanding, and even proof". | A lasso may enclose a diagram alone, and the Conjecturer must say how it read it. |
| Lakatos (1976) | Counterexamples repair the definitions and the proof. | A refuted claim is shown with its counterexample (R-25); repairs as diffs against the signed statement are specified, not built (R-26). |
| Byers (2007) | Ideas emerge from the conflict inherent in ambiguity. | The read-back turns an ambiguity into a question: may x equal y? |
| Carter (2010); De Toffoli and Giardino (2014) | Proofs found with diagrams are published without them. | A proved claim keeps its link to the sketch it came from. |
| Tao (2026) | Warns of "a verified proof of a major result that no human understands well enough to explain". | Every `proved` opens to the Critic's readable breakdown; without one it is shown as incomplete (`8-invariants/invariant-7.md`). |

Lakoff and Núñez (2000) are cited as one contested position on analogy. Burton (2004): the interview count and
typology could not be confirmed on 2026-09-10 and are not relied on.

## A mathematician's workflow is a six-stage loop

How a problem is worked, as one of the maintainers describes it, and what the system does at each stage.

| Stage | Mathematician | System | Agent |
|---|---|---|---|
| Sketch | Draws the object and writes a first guess beside it. | Stores strokes; reads nothing until asked. | none |
| Test examples | Works two or three small cases by hand. | On a lasso, reads the sketch; on a tap, runs the cases and many more, and reports counts and the smallest counterexample. | Conjecturer, Experimenter |
| Formalise and generalise | Turns the insight into a statement. | Asks about ambiguity, audits definitions, produces a Lean statement, reads it back, waits for a signature. | Formaliser |
| Spot analogies | Notices a likeness to another field. | Proposes the analogous statement and the lemma that would transfer; on a tap, searches the literature. | Genius, Lemma retriever, Librarian |
| Quantify | Asks for a rate, a constant, an error term. | Computes in a sandbox, then has the kernel check the result where a certificate exists. | Experimenter, Formaliser, kernel |
| Offload tedium | Hands over the integral, the bound, the search for who did this before. | Returns the result with its certificate, or with "no certificate" in the small print of an `open` mark. | all agents, kernel |

The stages are a loop: a counterexample sends the work back to the sketch, a literature hit reopens the analogy.
At every stage the mathematician also writes questions; they go to the Genius.

## A stylus on a screen gives the software every stroke

Every stroke arrives with a timestamp, pressure, tilt and a pointer identity, and an erasure is an explicit event,
so the page is read from the ink as it was written and the record can name the writer of every stroke. Not
everyone has a tablet or likes to write by hand, so keyboard and mouse are inputs of their own: typed text and
drawn shapes are ink like any other.

## Natural-language mathematical reasoning in 2026 is strong, fluent, and wrong without saying so

The Genius answers in prose, so its design rests on what is known about language models doing so. Every arXiv
identifier below was resolved on 2026-09-17; all numbers are reported by the papers' own authors.

| Source | What it reports | What the design takes from it |
|---|---|---|
| Aletheia, arXiv 2602.10177 | An agent that generates, verifies and revises in natural language. Of 200 gradable answers to open Erdős problems that its own verifier had passed, 137 (68.5%) were fundamentally flawed and 13 (6.5%) meaningfully correct, the other 50 falling in the table's other
categories (its Table 6, self-reported). It cites papers that do not exist or misstates real ones. | The Genius runs a generate, verify, revise loop. An answer that passed the verifier is a candidate: it stays `open`, and the page says what was checked. |
| Erdős case study, arXiv 2601.22401 | Of 13 problems solved, 8 were already in the literature; the authors name "subconscious plagiarism". | The Genius's first round asks the Librarian about everything it remembers, and it never calls a result new. |
| First Proof, arXiv 2602.05192, 2606.18119 | Refereed AI answers to research questions handle routine parts in detail and gloss over the hardest step as "standard", or cite papers that do not contain the result. | Each step of an answer is labelled derived, remembered or assumed, where the mathematician sees it. |
| Failure modes, arXiv 2606.24902 | A taxonomy: citation fabrication, premise smuggling, silent problem reformulation, local-to-global gaps. Cited for the taxonomy only. | The Critic audits premises as well as citations; the Genius restates the question it answers. |
| BrokenMath, arXiv 2510.04721; Soohak, arXiv 2605.09063 | Given a false statement, the best model of late 2025 "proved" it 29% of the time; on ill-posed problems no model stops more than half the time. | The Critic first tries to refute an answer, and attacks any claim on a tap (`5-agents/critic-and-attack.md`). "I could not answer this" and "the question is ill-posed" are normal outcomes. |
| arXiv 2602.16793, 2604.02450, 2605.20531 | A solver and its own grader converge on the same wrong solution; checking self-contained steps one by one in a fresh context beats a judge that reads the whole. | The Critic verifies in a fresh context, on another model family, step by step, never seeing the Genius's reasoning. |
| Confidence estimators, arXiv 2601.08134 | The best estimator separates right from wrong with AUROC 0.672. | The page shows no confidence number; it shows provenance. |
| AI co-mathematician, arXiv 2605.06651 | An asynchronous, stateful workspace; the published system nearest in form to this one. | Asynchrony is the rule here too (R-48). The difference is the kernel: no agent's word moves a mark. |
| FaithformBench, arXiv 2608.10916; Magenta, arXiv 2609.11319 | Autoformalisers silently correct invalid inputs into provable statements. | A `proved` on an adopted step vouches for that step's signed statement, never for the prose of the answer. A search that fails on an adopted step should say whether the mathematics or the Lean failed. |

Two facts from model cards, read on 2026-09-17 and unconfirmed by a second reading: reasoning has to be switched
on for the Genius (DeepSeek-V4-Flash is reported at 88.4 on IMOAnswerBench with thinking and 41.9 without), and
open-weight models that fit one 48 GB GPU report competition scores near the large ones, which matters for a
Critic on another family than the generator.

The conclusion the design draws: a fluent answer is a proposal. What the page can vouch for is what the kernel
accepted on a statement the mathematician signed; everything else is `open`, with its provenance in sight
(`5-agents/genius.md`, `8-invariants/invariant-1.md`).
