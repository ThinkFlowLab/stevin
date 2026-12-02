---
title: Summary
order: 10
---
# Summary

Stevin is a research partner for mathematicians, machine-checked and running on a machine the mathematician
controls. The mathematician works on a page; eight agents read it, formalise, search, experiment, answer and hold
the page's conversation; and a Lean 4 / Mathlib kernel is the only component whose verdict can mark a claim `proved` or
`refuted`.

**The page** (`2-page/`). A sheet of ink with a margin. The mathematician writes with a stylus as on paper, or
types and draws with keyboard and mouse; typed text is ink too. Nothing is read until a lasso is drawn around
some ink; the Conjecturer then reads the region and writes rows into the margin: claims, definitions,
assumptions, questions, examples, notes. A reading never replaces the ink.

**Marks** (`3-statements/marks.md`). Every claim carries one of four marks. `proved`: the kernel accepted a proof
of the statement the mathematician signed, and the certificate check passed. `refuted`: the same for its
negation. `known`: a verbatim passage with a locator was found in a local copy of a publication. `open`:
everything else, its small print naming the evidence that exists. A fifth, `answered`, exists only on exercise
rows of a tutor page. Marks are computed by fixed rules from the page's record; no model can set one.

**From prose to a signed statement** (`3-statements/`). Before any proof is searched, the claim is formalised as
a Lean statement, read back in textbook notation generated from the Lean, and signed by the mathematician. The
signed statement is frozen, and every accepted proof is checked against it. Definitions and standing assumptions
are rows of their own, signed once and shared; the page keeps a history with commits and branches, and a change
to a signed definition is reviewed before it takes effect.

**Proof** (`4-proof/`, `3-statements/certificate-and-kernel.md`). Prove on a signed row first tries one Mathlib
theorem, then a search in short compile turns against the kernel. A proof plan is compiled as a whole before
anything is searched; the steps the mathematician adopts become rows, the rest are searched as a tree of hidden
steps under the row, and what stays open becomes one residue row. The prover is treated as an adversary: it
cannot write the challenge, the proof is built confined, and independent kernels replay it.

**The agents** (`5-agents/`). The Conjecturer reads; the Formaliser states and drives the proof search; the Lemma
retriever finds what Mathlib already has; the Librarian finds verbatim passages, on a tap, and reads the papers
attached to a page; the Experimenter runs programs in a sandbox; the Critic writes the readable breakdown behind
every `proved`, verifies the Genius on another model family, and attacks a claim on a tap; the Genius answers
questions in natural language, and nothing it writes carries any mark but `open`; the Chair holds the page's
conversation, does what it is asked through the taps the mathematician has, tutors on a page of its own, and
writes a page up as a report.

**Nothing blocks the mathematician** (`6-runtime/`). Every trigger is a background job; every wait is visible
with its agent, stage and seconds; a second tap stops a job. Concurrent work behaves as if it had happened in
some order. One daily limit bounds what the agents spend, and a hold stops them when they have spent a set share
of it since the mathematician last acted.

**Where things run** (`7-platform/`). The components may each run on a machine of their own; the browser talks only
to the workspace, through its door. Models and search services are endpoints in a configuration; whether a component
may use one outside the mathematician's machines is the mathematician's consent, one check-mark per component. A tier is a kind of
deployment with its consent defaults: hosted, basic or advanced. The first open-source release is Tier 2, the basic
install on the mathematician's own computer.

**What is fixed** (`8-invariants/`). Nine design invariants: an LLM may propose and only the kernel may accept;
the marks mean what they say; the statement is signed before any proof search; the prover is adversarial;
correctness does not depend on where anything runs, and every check can be repeated; nothing leaves the mathematician's
machines without consent; readable output is part of the deliverable; nothing blocks the mathematician;
concurrent work behaves as if ordered. The proof-search strategy underneath is not fixed.

**Not built.** Collaboration of several people on one page, a discussion mode in which the system speaks, and a
personal library of proved lemmas across pages are directions, stated in their modules.
