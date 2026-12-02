---
title: Goals and non-goals
order: 30
---
# Goals and non-goals

What the workspace is for, in nine goals that keep their numbers, and what it deliberately is not. Each goal's
module holds its rules.

## Goals

- **G1 · The page is paper.** Sketching and writing as on paper, with no mode switch; the tools are few, and one
  is added only by a written case (`2-page/canvas-and-ink.md`).
- **G2 · Fixed marks.** Every claim shows one of `known`, `proved`, `refuted`, `open` (an exercise of a tutor
  page may show `answered`), each with a fixed meaning derived by code (`3-statements/marks.md`).
- **G3 · A signed statement.** The mathematician signs a formal statement after a read-back in prose, and every
  proof is checked against it (`3-statements/sign-off.md`).
- **G4 · Checked answers.** Tedious tasks come back with a kernel-checked proof, and the page says plainly when
  none exists yet (`4-proof/offloaded-tasks.md`).
- **G5 · Replies on the page.** All the system says is written, on the page. A discussion mode in which it also
  speaks is not built (`2-page/voice.md`).
- **G6 · Consent.** Nothing leaves the machines the mathematician controls without the mathematician's explicit consent
  (`7-platform/consent.md`, `8-invariants/invariant-6.md`).
- **G7 · Collaboration reuses the individual page.** More pens, more colours, one shared list of claims. Not
  built (`2-page/collaboration.md`).
- **G8 · Nothing blocks the mathematician.** Nothing on the page waits on an agent, no agent waits on the
  mathematician, and every remaining wait is visible (`6-runtime/jobs-waits-and-failures.md`,
  `8-invariants/invariant-8.md`).
- **G9 · Answers in natural language.** A question gets an answer in prose, checked by a second reader before it
  is shown, honest about what was remembered, derived and assumed, and never mistaken for a proof
  (`5-agents/genius.md`).

## Non-goals

- **A Lean editor.** Lean is displayed here, can be typed with Lean's input method, and is tried by the agents
  through the kernel; none of that makes the page a development environment.
- **A handwriting-to-LaTeX product.** Ink is read to make rows; the reading is a means, not an output.
- **Any commitment to a search strategy.** Only what the kernel must have checked is fixed
  (`8-invariants/README.md`).
- **Autonomous research.** The mathematician chooses the questions. The Genius may propose a sharper question or
  a generalisation, which becomes part of the work only when the mathematician adopts it.
- **Teaching or homework use.** This system checks research claims. The tutor (`5-agents/tutor.md`) is self-study
  by a research mathematician getting into a neighbouring field, with no teacher, no class and no grade.

"A chat window" is not a non-goal: the Chair's conversation (`5-agents/chair.md`) is a written chat over the whole
page, on the page's record.
