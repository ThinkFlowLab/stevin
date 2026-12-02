---
title: How to read and change the specification
order: 0
---
# How to read and change the specification

This is the specification of Stevin: what the workspace does for the mathematician, what each agent is told and
may write, what the kernel must have checked before a mark appears, and what may leave the mathematician's machines. It is
normative for the workspace and the agents as built.

## How it is organised

The specification is cut by topic. A part is a directory, a module is one file on one topic, and a change to one
topic touches one file.

| Part | Holds |
|---|---|
| `1-overview/` | what Stevin is, why it is built this way, its goals, its vocabulary |
| `2-page/` | the sheet, the pen and the keyboard, the toolbar, regions, rows and the margin, voice |
| `3-statements/` | the marks, the way from prose to a signed statement, definitions and assumptions, the page's history, the certificate check |
| `4-proof/` | how a proof is found: the search, proof plans, the tree of hidden steps, the prover's model, assembly, the forecast |
| `5-agents/` | the eight agents, what every call is told, and each agent's work |
| `6-runtime/` | jobs, waits and failures, concurrent work, money and storage, models |
| `7-platform/` | machines and processes, consent, the egress gateway, confinement, tiers, a hosted installation |
| `8-invariants/` | the nine design invariants, one file each, as they hold today |
| `9-project/` | references |

A module follows one template, and leaves out the sections it does not need:

```
---
title: …
order: 30            # position inside its part
---
# Title            one paragraph: what this is and why it exists
## Design          short orientation: what this part is for, how its pieces fit, what the
                   mathematician sees, pointing at R-numbers; mockups and figures
## How it works    short orientation likewise: processes, events, what code decides
## Calls           one table: call · what it is told · what it is not told (and, marked "Recorded:", what is kept of its reply)
## Requirements    the main text: ### R-n · short title, then the requirement as it holds today
## Not built       what is specified and does not exist yet, with its R-numbers
                   (`## Not built / open` when it also holds questions left open)
```

The requirements are the main text of a module: every rule is stated there, once. Design and How it works only
orient the reader and point at the requirements; they do not state a rule a second time. A module without
requirements (the overview, the project's modules) is prose throughout.

Read `1-overview/summary.md` first and `1-overview/concepts.md` for the words. A reference to another module is its
path from `doc/spec/`, in code font (`3-statements/sign-off.md`); a reference to a requirement is its number
(R-10).

## What a module says

A module says what holds today, in the present tense: the rules and the requirements, and why where the reason is
part of the rule, with no account of how they came about: no dates of changes, no pages, people or pull requests.

## The rules of editing

1. **In place, by pull request.** There are no versions. A change to the system and the change to its module
   travel in the same pull request (the repository's `AGENTS.md` says how a change is made).
2. **A requirement is stated once, as it holds today**, with the key words MUST, SHOULD and MAY as in BCP 14, under
   a heading `### R-n · short title`. Amending it rewrites the statement.
3. **A requirement keeps its number for ever.** A new one takes the next free number, which
   `scripts/records.py next-id` prints. A withdrawn one stays in its module under its heading, marked withdrawn,
   with one sentence of what it required and what replaced it. Code and tests cite these numbers.
4. **An invariant changes only by the maintainers' written case**, naming the requirements it touches; the invariant's
   statement is then rewritten to hold the case as a rule (`8-invariants/README.md`).
5. **What is specified and not built stays in its module** under `## Not built`, with its requirement numbers.
6. **Nothing is said twice.** A rule lives in one module; the others refer to it.

## Writing conventions

British or American spelling, as the writer prefers. Mark names are lowercase and in code font: `known`, `proved`,
`refuted`, `open`, `answered`. Dates are absolute. An illustrative number is labelled as one; a claim that could
not be verified is marked "unconfirmed" with the date it was checked; a number reported by its own authors
elsewhere stays visibly self-reported. A measured number says how it was measured or where. No person is named.

A figure that stands alone is an `.svg` file under `figures/`. A mockup of something not yet built is inline HTML
whose styles are in `assets/mockup.css`. Where a picture of today's page is wanted and not yet taken, the module
holds a placeholder that says what the screenshot must show:
`<figure class="shot" data-shot="…"><figcaption>…</figcaption></figure>`.

## The built page

`scripts/records.py spec` puts the modules together as one HTML page (`build/spec/index.html`): the parts in the
order of their number, the modules of a part in the order of `order` in their front matter. What the page generates is never edited by hand: the
index of all requirements in numeric order, and the table of contents. `scripts/records.py check` refuses a
requirement number that is headed in two modules.
