# Stevin

Stevin is a math assistant. Its interface mimics a scratchpad that you, the mathematician, can freely write and draw
on. While you do, it will look at everything you point it at and provide you with ideas, criticism, small numerical
experiments, including plots, literature checks, and Lean 4 formalisations. Formalisations are proposed for assumptions,
definitions, claims, and proofs and are checked with Lean 4's lake comparator so that you can be sure that `proved`
means proved.

![The Stevin scratchpad](doc/spec/figures/readme-page.webp)

## Trying it

Stevin is a locally run web-service that you connect to with your web-browser. Because of Lean's toolchain, it requires
a Linux kernel >= 5.13 with Landlock turned on, systemd, and 25 GB of free disk and 8 GB of RAM. To begin, it needs
only git, curl and [uv](https://docs.astral.sh/uv/), which gets a Python 3.11 or later when the computer's is older. For AI, it needs a key for one model service:
[OpenRouter](https://openrouter.ai/), [OpenAI](https://platform.openai.com/) or
[Anthropic](https://console.anthropic.com/).

```sh
git clone --branch 2026.12-rc1 https://github.com/ThinkFlowLab/stevin.git
cd stevin
./stevinctl setup
```

Stevin keeps everything in the folder you cloned it to, alongside its sources: your pages and settings, and what setup
installs, in `local/` there. Deleting the folder removes Stevin. Setup prepares it in roughly these steps:

1. **Prerequisite check**: for each missing dependency, it prints the command that installs it on your distribution
   (apt, dnf, pacman or zypper). It never runs `sudo` itself.
2. **Model picker**: given the model service (OpenRouter, OpenAI or Anthropic) and an API key, you pick the models to
   run Stevin's agents with. The key is kept in `local/keys`, readable by you alone.
3. **Consent**: you are asked explicitly for each service that Stevin may contact outside your own machine.
4. **Installation**: it installs Lean and Mathlib, which takes about half an hour and about 12 GB. If you already use
   Lean through elan, setup uses your elan (its Lean versions are shared). If you already have Mathlib built at the
   version Stevin needs, `./stevinctl setup --mathlib DIR` uses it instead of a copy of its own; setup never writes
   into a Lean project it did not make.
5. **Done**: it prints a URL (http://localhost:XXXX) at the end. Open that address in your browser, create a new page,
   and you're ready to go.

Pressing Enter at a question takes the basic install's choice, so a password and the key are all you have to type.

### Supported Linux distributions

| Distribution | Remarks |
|---|---|
| Ubuntu 26.04 LTS | supported; setup names the `sysctl` that lets the sandbox make its user namespaces under AppArmor |
| Debian 13 | supported; setup names `dbus-user-session`, which its cloud image lacks |
| Fedora 45 | supported |
| openSUSE Leap 16.1 | supported |
| openEuler 26.09 | **not supported**: its kernel is built without Landlock |

Each was tried from its official cloud image with `vm/test-distros.sh`. Other recent distributions with systemd and
Landlock should work the same way.

### Optional extras


- `./stevinctl setup tex` checks for the TeX Live packages a report's PDF needs and names the missing ones.
- `./stevinctl setup sage` builds the container with [Sage](https://www.sagemath.org/),
  [GAP](https://www.gap-system.org/) and [PARI/GP](https://pari.math.u-bordeaux.fr/) for the Experimenter (needs
  Docker; several GB). Without it, experiments run in Python.
- **An Android/iOS tablet**: `./stevinctl door on`, `./stevinctl restart`, `./stevinctl door pair`, and open
  the link on the tablet. If your network keeps devices apart,
  [`doc/how-to/tablet-hotspot.md`](doc/how-to/tablet-hotspot.md) shows how to pair it through a hotspot of
  the computer's own.

## Main features

**Proves and formally verifies your statements.** Lasso a claim and tap Formalise. You get a Lean statement, read back
to you in ordinary notation, and you sign it if it says what you meant. Tap Prove, and agents search for a proof. A
claim is marked `proved` only when Lean has accepted a proof of the statement you signed, and the Critic then explains
the proof in words. The picture above shows such a claim, with the Mathlib theorems the proof uses.

**Looks up the literature.** Tap Literature on a claim, and the Librarian searches the literature and the papers
attached to the page for whether it is already known.

![Stevin checks the literature](doc/spec/figures/readme-literature.webp)

**Answers your questions, and runs experiments.** Write a question and lasso it. The Genius answers, step by step, and
a second model checks the answer before you see it. The Experimenter runs programs (Python, or Sage, GAP and PARI/GP
once their container is built) to test examples, look for counterexamples and draw plots, which you can
edit and annotate further, if you like.

![Stevin: the Gaussian primes, those with norm 1 mod 8 in red](doc/spec/figures/readme-question.webp)

**Reads your drawings.** A sketch is read as well as a formula. Here a soap film between two rings, drawn by hand, is
recognised as such, and the question gets its answer: a catenoid.

![A hand-drawn soap film between two rings, read and answered: a catenoid](doc/spec/figures/readme-diagram.webp)

**Reads papers.** Attach a paper to the page, and the Librarian reads it. If the paper states a claim of yours, the
claim is marked `known`, with the passage quoted word for word and where it stands.

![Attaching arXiv:2103.11389 to a page, its numbered results, and Jackson's theorem found in it and marked known](doc/spec/figures/readme-reading-a-paper.webp)

**Teaches.** Ask for a subject on a page of its own, and the Chair becomes your tutor: a syllabus, lessons and
exercises. Your answer to an exercise is checked by Lean, and where it has a gap, you are told where.

![Asking the Chair to teach Galois theory opens a tutor page: a syllabus, definitions, a proved result, an exercise](doc/spec/figures/readme-tutor-animated.webp)

**Writes up the page.** The page becomes a report: a PDF with its LaTeX, the programs that ran and the Lean proofs.

![Asking the Chair for a report of the racing-line page: it writes the sections, the Critic reads the draft, the plots are drawn again by their programs, and a 44-page PDF comes out with the Lean proofs](doc/spec/figures/readme-report-animated.webp)

**Talks it through.** The Chair has read the page's whole history. Ask it where you are, what keeps failing or what
to try next, and it answers, or does what you ask.

![Talking with the Chair about the smallest disc that contains the Mandelbrot set: what can be proved, what is only numerical, and how the outer approximations could bound it](doc/spec/figures/readme-chair-animated.webp)

**Nothing leaves your computer without your consent.** You choose, per component, what may go online. Models cost money,
so Stevin makes sure that your (self-imposed) daily limit isn't exceeded while it also protects against runaway tasks.

## Introduction to its internals

The workspace is a server that keeps each page as an append-only log of events and computes every mark from it by
fixed rules; eight agents (Conjecturer, Formaliser, Lemma retriever, Librarian, Experimenter, Critic, Genius and Chair)
are clients of it that can only append events. Nine design invariants are kept whatever else changes; they are in
`doc/spec/8-invariants/`.

The specification in `doc/spec/` is normative for the workspace and the agents as built: start with
`doc/spec/1-overview/summary.md` and `doc/spec/1-overview/concepts.md`. `scripts/records.py spec` builds it into one
page. Figure 9 in `doc/spec/5-agents/overview.md` shows how the agents collaborate.

## Contributions

Read [`CONTRIBUTING.md`](CONTRIBUTING.md): We're already happy with a bug report, although we kindly ask you to confirm
that the defect hasn't been listed already.  To guide your agentic AI coding tool, [`AGENTS.md`](AGENTS.md) states
the rules and how the dev-test cycle works.

## Help, security, licence

Questions and feedback: [`SUPPORT.md`](SUPPORT.md). A vulnerability: [`SECURITY.md`](SECURITY.md). Stevin is under
the Apache License 2.0 ([`LICENSE`](LICENSE)); the works it uses are listed in
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). The people Stevin owes its existence to are in
[`ACKNOWLEDGEMENTS.md`](ACKNOWLEDGEMENTS.md).
