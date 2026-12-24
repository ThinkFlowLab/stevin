# A tour of Stevin: every feature, one at a time

What Stevin does on a page, one feature at a time, under the names the README gives them. To try them yourself,
follow [`install.md`](install.md).

## Prove it

Lasso a claim and tap Formalise. You get a Lean statement, read back
to you in ordinary notation, and you sign it if it says what you meant. Tap Prove, and agents search for a proof. A
claim is marked `proved` only when Lean has accepted a proof of the statement you signed, and the Critic then explains
the proof in words. The picture below shows such a claim, with the Mathlib theorems the proof uses.

![The Stevin scratchpad](../spec/figures/readme-page.webp)

## Check the literature

Tap Literature on a claim, and the Librarian searches the literature and the papers
attached to the page for whether it is already known.

![Stevin checks the literature](../spec/figures/readme-literature.webp)

## Ask, and experiment

Write a question and lasso it. The Genius answers, step by step, and
a second model checks the answer before you see it. The Experimenter runs programs (Python, or Sage, GAP, PARI/GP,
Maxima and Singular once their container is built) to test examples, look for counterexamples and draw plots, which you can
edit and annotate further, if you like.

![Stevin: the Gaussian primes, those with norm 1 mod 8 in red](../spec/figures/readme-question.webp)

## Draw

A sketch is read as well as a formula. Here a soap film between two rings, drawn by hand, is
recognised as such, and the question gets its answer: a catenoid.

![A hand-drawn soap film between two rings, read and answered: a catenoid](../spec/figures/readme-diagram.webp)

## Read papers

Attach a paper to the page, and the Librarian reads it. If the paper states a claim of yours, the
claim is marked `known`, with the passage quoted word for word and where it stands.

![Attaching arXiv:2103.11389 to a page, its numbered results, and Jackson's theorem found in it and marked known](../spec/figures/readme-reading-a-paper.webp)

## Learn

Ask for a subject on a page of its own, and the Chair becomes your tutor: a syllabus, lessons and
exercises. Your answer to an exercise is checked by Lean, and where it has a gap, you are told where.

![Asking the Chair to teach exact solutions of the Navier–Stokes equations: it offers a tutor page, the page opens with its syllabus of six sections, the first two lessons appear in the margin, each with a definition and an example, and an exercise is answered by hand and marked answered](../spec/figures/readme-tutor-animated.webp)

## Write it up

The page becomes a report: a PDF with its LaTeX, the programs that ran and the Lean proofs.

![Asking the Chair for a report of the racing-line page: it writes the sections, the Critic reads the draft, the plots are drawn again by their programs, and a 44-page PDF comes out with the Lean proofs](../spec/figures/readme-report-animated.webp)

## Talk it through

The Chair has read the page's whole history. Ask it where you are, what keeps failing or what
to try next, and it answers, or does what you ask.

![Talking with the Chair about the smallest disc that contains the Mandelbrot set: what can be proved, what is only numerical, and how the outer approximations could bound it](../spec/figures/readme-chair-animated.webp)

## Stay in control

Nothing leaves your computer without your consent. You choose, per component, what may go online. Models cost money,
so Stevin makes sure that your (self-imposed) daily limit isn't exceeded while it also protects against runaway tasks.

![The gear's panel, Outside this computer: one check-mark per component, each saying what it sends, where it goes and what happens without it](../spec/figures/readme-consent.webp)
