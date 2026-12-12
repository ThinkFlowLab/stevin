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
  <a href="https://github.com/wjsuijlenh/stevin/issues">Report an issue</a>
</p>

<p align="center">
  <a href="https://github.com/wjsuijlenh/stevin/actions/workflows/fast.yml?query=branch%3Amain"><img src="https://github.com/wjsuijlenh/stevin/actions/workflows/fast.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="https://github.com/wjsuijlenh/stevin/releases"><img src="https://img.shields.io/github/v/release/wjsuijlenh/stevin?include_prereleases&label=release" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-Apache--2.0-blue" alt="Licence: Apache-2.0"></a>
</p>

![A Stevin page: a handwritten claim about primes that are sums of two squares, marked proved by the kernel, with the Critic's breakdown of the proof and the Mathlib theorems it uses](doc/spec/figures/readme-page.webp)

## Quick start

Either way: 25 GB of free disk, 8 GB of RAM, and a key for [OpenRouter](https://openrouter.ai/),
[OpenAI](https://platform.openai.com/) or [Anthropic](https://console.anthropic.com/).

**Linux**, with systemd and Landlock (kernel 5.13 or later), git, curl and [uv](https://docs.astral.sh/uv/). Setup takes
about ten minutes:

```sh
git clone --branch release https://github.com/wjsuijlenh/stevin.git
cd stevin
./stevinctl setup
```

**Windows 11**, in PowerShell. Stevin comes as a WSL distribution of its own, with Lean and Mathlib already built
inside:

```powershell
irm https://github.com/wjsuijlenh/stevin/releases/download/2026.12-rc2/install-stevin.ps1 | iex
```

Both end with the page open in your browser, or its address to open. Make a new page, write a claim, lasso it and tap
**Formalise**; sign the Lean statement if it says what you meant; tap **Prove**.

[Installing Stevin](doc/how-to/install.md) covers each step of setup on Linux, the distributions it was tried on and
the optional extras; [`vm/README.md`](vm/README.md) covers the Windows install.

## What it does

A page is a scratchpad. You write and draw on it, with a pen on a tablet or with keyboard and mouse, and point Stevin
at what you want looked at.

### Prove it

Lasso a claim and tap Formalise. You get a Lean statement, read back to you in ordinary notation, and you sign it if
it says what you meant. Tap Prove, and agents search for a proof. A claim is marked `proved` only when Lean 4 has
accepted a proof of the statement you signed; the Critic then explains the proof in words. The picture above shows
such a claim, with the Mathlib theorems the proof uses.

### Ask, and experiment

Write a question and lasso it. The Genius answers step by step, and a second model checks the answer before you see
it. The Experimenter runs programs (Python, or Sage, GAP and PARI/GP once their container is built) to test examples,
look for counterexamples and draw plots, which you can edit and annotate.

![A question about the Gaussian primes answered with a plot, those with norm 1 mod 8 in red](doc/spec/figures/readme-question.webp)

### Draw

A sketch is read as well as a formula. Here a soap film between two rings, drawn by hand, is recognised as such, and
the question gets its answer: a catenoid.

![A hand-drawn soap film between two rings, read and answered: a catenoid](doc/spec/figures/readme-diagram.webp)

### Check the literature

Tap Literature on a claim, and the Librarian searches the literature and the papers attached to the page for whether
it is already known.

![Stevin checks the literature](doc/spec/figures/readme-literature.webp)

### Read papers

Attach a paper to the page, and the Librarian reads it. If the paper states a claim of yours, the claim is marked
`known`, with the passage quoted word for word and where it stands.

![Attaching arXiv:2103.11389 to a page, its numbered results, and Jackson's theorem found in it and marked known](doc/spec/figures/readme-reading-a-paper.webp)

### Learn

Ask for a subject on a page of its own, and the Chair becomes your tutor: a syllabus, lessons and exercises. Your
answer to an exercise is checked by Lean, and where it has a gap, you are told where.

![Asking the Chair to teach Galois theory opens a tutor page: a syllabus, definitions, a proved result, an exercise](doc/spec/figures/readme-tutor-animated.webp)

### Write it up

The page becomes a report: a PDF with its LaTeX, the programs that ran and the Lean proofs.

![Asking the Chair for a report of the racing-line page: it writes the sections, the Critic reads the draft, the plots are drawn again by their programs, and a 44-page PDF comes out with the Lean proofs](doc/spec/figures/readme-report-animated.webp)

### Talk it through

The Chair has read the page's whole history. Ask it where you are, what keeps failing or what to try next, and it
answers, or does what you ask.

![Talking with the Chair about the smallest disc that contains the Mandelbrot set: what can be proved, what is only numerical, and how the outer approximations could bound it](doc/spec/figures/readme-chair-animated.webp)

### Stay in control

Nothing leaves your computer without your consent: you choose, per component, what may go online. Models cost money,
so Stevin keeps to the daily limit you set and stops runaway tasks.

## Requirements

- **Linux**, kernel 5.13 or later with Landlock turned on, and systemd.
- **25 GB of free disk and 8 GB of RAM.** Lean and Mathlib take about 12 GB of it.
- **git, curl and [uv](https://docs.astral.sh/uv/).** uv gets a Python 3.11 or later when the computer's is older.
- **A key for one model service:** [OpenRouter](https://openrouter.ai/), [OpenAI](https://platform.openai.com/) or
  [Anthropic](https://console.anthropic.com/).
- **A browser**, on the same computer or on a tablet with a stylus.

On **Windows 11**, the [quick start](#quick-start)'s command installs Stevin as a WSL distribution of its own, and
Linux's install also runs in a WSL2 distribution you already have. Not macOS. Ubuntu, Debian, Fedora and openSUSE were tried from their official cloud images; the
[table of distributions](doc/how-to/install.md#supported-linux-distributions) has the details.

## Architecture

The workspace is a server that keeps each page as an append-only log of events and computes every mark from it by
fixed rules. Eight agents (Conjecturer, Formaliser, Lemma retriever, Librarian, Experimenter, Critic, Genius and
Chair) work on a page only by appending events to it; none of them can set a mark. A Lean 4 and Mathlib kernel on
your own machine is the only component that may mark a claim `proved`. Models are reached through a metering proxy,
and every program a model wrote runs in a sandbox.

[Nine design invariants](doc/spec/8-invariants/README.md) are kept whatever else changes. The
[specification](doc/spec/README.md) is normative for the workspace and the agents as built: start with the
[summary](doc/spec/1-overview/summary.md) and the [concepts](doc/spec/1-overview/concepts.md). Figure 9 in the
[agents' overview](doc/spec/5-agents/overview.md) shows how the agents collaborate.

| Directory | Holds |
|---|---|
| [`client/`](client/README.md) | The browser page: ink, lasso, regions, margin, reply panel |
| [`server/`](server/README.md) | The workspace server: the log per page, the fold, the marks |
| [`agents/`](agents/README.md) | The eight agents and their driver |
| [`kernel/`](kernel/README.md) | The Lean project, the kernel service, the certificate check |
| [`sandbox/`](sandbox/README.md) | Where every program a model wrote runs |
| [`ink/`](ink/README.md), [`recog/`](recog/README.md) | Handwriting recognition, as a library of its own, and the workspace's side of it |
| [`corpus/`](corpus/README.md), [`search/`](search/README.md) | The Librarian's papers, and the search services |
| [`proxy/`](proxy/README.md) | The metering proxy to the model service, and the egress gateway |
| [`mcpserver/`](mcpserver/README.md) | Stevin as an MCP server for another system's agent |
| [`config/`](config/README.md) | Models and services, budgets, consent |
| [`hosted/`](hosted/README.md), [`vm/`](vm/README.md), [`speech/`](speech/README.md) | A hosted installation, Stevin as a virtual machine, speech to text |
| [`scripts/`](scripts/README.md), [`tests/`](tests/README.md) | The errands between commands, and the suites |

## Documentation

| Page | Holds |
|---|---|
| [Installing Stevin](doc/how-to/install.md) | What setup does, the distributions, the optional extras, the everyday commands |
| [A tablet through a hotspot](doc/how-to/tablet-hotspot.md) | Pairing a tablet on a network that keeps devices apart |
| [The specification](doc/spec/README.md) | What Stevin does and why, requirement by requirement |
| [The design invariants](doc/spec/8-invariants/README.md) | The nine things that do not change |
| [Repository map](AGENTS.md) | Layout, conventions, the suites, the dev-test cycle |
| [Releasing](RELEASING.md) | What is tried before a release |

## Contributing

A bug report is already a contribution; please check first that the defect has not been listed.
[`CONTRIBUTING.md`](CONTRIBUTING.md) says how to send a change, and [`AGENTS.md`](AGENTS.md) states the rules for a
person and for a coding assistant alike, with the dev-test cycle.

Questions and feedback: [`SUPPORT.md`](SUPPORT.md). A vulnerability: [`SECURITY.md`](SECURITY.md), never an issue.

## Licence

Stevin is licensed under the [Apache License 2.0](LICENSE). The works it uses are listed in
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md), and the people it owes its existence to in
[`ACKNOWLEDGEMENTS.md`](ACKNOWLEDGEMENTS.md).

---

<p align="center"><strong><code>proved</code> means proved.</strong></p>
