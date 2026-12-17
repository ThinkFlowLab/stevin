<h1 align="center">Stevin</h1>

<p align="center">
  <strong>Do mathematics the way you think.</strong><br>
  Write, type or draw freely, while AI agents help you with your hardest questions,<br>
  guard-railed by an unforgiving proof checker.
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#what-it-does">What it does</a> ·
  <a href="#requirements">Requirements</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#documentation">Documentation</a> ·
  <a href="https://github.com/ThinkFlowLab/stevin/issues">Report an issue</a>
</p>

<p align="center">
  <a href="https://github.com/ThinkFlowLab/stevin/actions/workflows/fast.yml?query=branch%3Amain"><img src="https://github.com/ThinkFlowLab/stevin/actions/workflows/fast.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="https://github.com/ThinkFlowLab/stevin/releases"><img src="https://img.shields.io/github/v/release/ThinkFlowLab/stevin?include_prereleases&label=release" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-Apache--2.0-blue" alt="Licence: Apache-2.0"></a>
</p>

![A Stevin page: the handwritten question whether the sum of the first n cubes equals the square of the sum of the first n numbers, and beside it the answer marked proved by the kernel, with the checks it passed and the Critic's breakdown of the proof](doc/spec/figures/readme-formula.webp)

## Quick start

You need a key for [OpenRouter](https://openrouter.ai/), [OpenAI](https://platform.openai.com/) or
[Anthropic](https://console.anthropic.com/).

**Linux** with systemd and Landlock (kernel 5.19 or later), 8 GB of RAM (16 GB recommended) and 25 GB of free disk; git, curl,
[uv](https://docs.astral.sh/uv/), Go 1.21 or later and bubblewrap. Setup names the command for whichever is missing,
and takes under ten minutes with a decent internet connection:

```sh
git clone --branch release https://github.com/ThinkFlowLab/stevin.git
cd stevin
./stevinctl setup
```

**Windows 11** with 16 GB of RAM (32 GB recommended) and 30 GB of free disk, in PowerShell. Stevin comes as a WSL distribution of its own,
with Lean and Mathlib already built inside; the download is about 5 GB:

```powershell
irm https://github.com/ThinkFlowLab/stevin/releases/download/2026.12-rc3/install-stevin.ps1 | iex
```

When it finishes, Stevin opens the page in your browser or prints its address. Make a new page, write a claim, lasso
it and tap **Formalise**; sign the Lean statement if it says what you meant; tap **Prove**.

[Installing Stevin](doc/how-to/install.md) covers each step of setup on Linux, the distributions it was tried on and
the optional extras; [`vm/README.md`](vm/README.md) covers the Windows install.

## What it does

A page is a scratchpad. You write and draw on it, with a pen on a tablet or with keyboard and mouse, and select what
Stevin should look at. Eight agents, each with a name and a job, do the work.

### Prove it

Lasso a claim and tap Formalise. You get a Lean statement, read back to you in ordinary notation, and you sign it if
it says what you meant. Tap Prove, and agents search for a proof. A claim is marked `proved` only when Lean 4 has
accepted a proof of the statement you signed; the Critic then explains the proof in words. The picture above shows
such a claim.

### Ask, draw and experiment

Write a question and lasso it. The Genius answers step by step, and a second model checks the answer before you see
it. Stevin reads sketches too: here it recognises a hand-drawn circle rolling on a line, the Genius says how long one
arc of the curve is, and the Experimenter draws the curve. The Experimenter runs programs (Python, or Sage, GAP, PARI/GP, Maxima and
Singular once their container is built) to test examples, look for counterexamples and draw plots, which you can edit
and annotate.

![A hand-drawn circle rolling on a line with a point P on its rim and two handwritten questions; beside it the answer, each arc has length 8r, with its derivation, and under it the Experimenter's plot of the cycloid](doc/spec/figures/readme-drawing.webp)

### Write it up

The page becomes a report: a PDF with its LaTeX, the programs that ran and the Lean proofs.

![Four pages of a 44-page report written from a page about racing lines: the title and abstract, the mathematician's sketch as a figure, the Experimenter's plots, and a Lean statement with its definitions](doc/spec/figures/readme-report.webp)

### And more

[The tour](doc/how-to/tour.md) goes through every feature.

- **Check the literature.** Tap Literature on a claim, and the Librarian searches the literature and the papers
  attached to the page for whether it is already known.
- **Read papers.** Attach a paper to the page, and the Librarian reads it. If the paper states a claim of yours, the
  claim is marked `known`, with the passage quoted word for word and where it is in the paper.
- **Learn.** Ask for a subject on a page of its own, and the Chair becomes your tutor: a syllabus, lessons and
  exercises. Your answer to an exercise is checked by Lean, and where it has a gap, you are told where.
- **Talk it through.** The Chair has read the page's whole history. Ask it where you are, what keeps failing or what
  to try next, and it answers, or does what you ask.
- **Stay in control.** Nothing leaves your computer without your consent: you choose, per component, what may go
  online. Models cost money, so Stevin keeps to the daily limit you set and stops runaway tasks.

## Requirements

- **Linux**, kernel 5.19 or later with Landlock turned on, and systemd.
- **25 GB of free disk and 8 GB of RAM, 16 GB recommended.**
- **git, curl, [uv](https://docs.astral.sh/uv/), Go 1.21 or later and bubblewrap.** uv gets a Python 3.11 or later when
  the computer's is older.
- **A key for one model service:** [OpenRouter](https://openrouter.ai/), [OpenAI](https://platform.openai.com/) or
  [Anthropic](https://console.anthropic.com/).
- **A browser**, on the same computer or on a tablet with a stylus.

On **Windows 11**, with 16 GB of RAM (32 GB recommended) and 30 GB of free disk, the [quick start](#quick-start)'s command installs Stevin
as a WSL distribution of its own; Linux's install also runs in a WSL2 distribution you already have. macOS is not
supported. Ubuntu, Debian, Fedora and openSUSE were tried from their official cloud images; the
[table of distributions](doc/how-to/install.md#supported-linux-distributions) has the details.

## Architecture

The workspace is a server that keeps each page as an append-only log of events and computes every mark from it by
fixed rules. Eight agents (Conjecturer, Formaliser, Lemma retriever, Librarian, Experimenter, Critic, Genius and
Chair) work on a page only by appending events to it; none of them can set a mark. A Lean 4 and Mathlib kernel on
your own machine is the only component that may mark a claim `proved`. Models are reached through a metering proxy,
and every program a model wrote runs in a sandbox.

The [specification](doc/spec/README.md) is normative for the workspace and the agents as built: start with the
[summary](doc/spec/1-overview/summary.md) and the [concepts](doc/spec/1-overview/concepts.md). Figure 9 in the
[agents' overview](doc/spec/5-agents/overview.md) shows how the agents collaborate.

### What does not change

Nine [design invariants](doc/spec/8-invariants/README.md) hold whatever else changes:

1. **A model may propose; only Lean may accept.** No model's output sets a mark; marks are computed from the record by
   fixed rules.
2. **Four marks, each meaning one thing:** `proved`, `refuted`, `known` and `open`.
3. **You sign the statement before any proof is searched for.** It is read back to you in ordinary notation, then
   frozen, and every proof is compared with it.
4. **The prover is treated as an adversary.** Every proof is checked as if its author were trying to cheat.
5. **Correctness does not depend on which model is used or where anything runs,** and every check can be repeated.
6. **Nothing leaves your computer without your consent,** given per component and changeable at any time.
7. **A proof must be readable.** One that nobody can explain is incomplete, so every proof comes with a breakdown in
   words.
8. **Nothing makes you wait.** The page never blocks on an agent, and every wait is visible.
9. **Work done at the same time behaves as if it had been done in some order.**

## Documentation

| Page | Holds |
|---|---|
| [Installing Stevin](doc/how-to/install.md) | What setup does, the distributions, the optional extras, the everyday commands |
| [The tour](doc/how-to/tour.md) | Every feature, one at a time |
| [A tablet through a hotspot](doc/how-to/tablet-hotspot.md) | Pairing a tablet on a network that keeps devices apart |
| [Troubleshooting](doc/how-to/troubleshooting.md) | A symptom, its cause and what to do: what you see listed first, a red segment of the status strip among them |
| [The specification](doc/spec/README.md) | What Stevin does and why, requirement by requirement |
| [The design invariants](doc/spec/8-invariants/README.md) | The nine things that do not change, each with its reasons |
| [Repository map](AGENTS.md#layout) | What each directory holds, the conventions, the suites, the dev-test cycle |
| [Releasing](RELEASING.md) | What is tried before a release |

## Contributing

A bug report is already a contribution; please check that it has not been reported already.
[`CONTRIBUTING.md`](CONTRIBUTING.md) says how to send a change, and [`AGENTS.md`](AGENTS.md) states the rules for a
person and for a coding assistant alike, with the dev-test cycle.

Questions and feedback: [`SUPPORT.md`](SUPPORT.md). A vulnerability: [`SECURITY.md`](SECURITY.md), never an issue.

## Licence

Stevin is licensed under the [Apache License 2.0](LICENSE). The works it uses are listed in
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md), and the people it owes its existence to in
[`ACKNOWLEDGEMENTS.md`](ACKNOWLEDGEMENTS.md).

---

<p align="center"><strong><code>proved</code> means proved.</strong></p>
