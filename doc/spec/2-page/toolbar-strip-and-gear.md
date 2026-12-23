---
title: The toolbar, the status strip and the gear
order: 40
---
# The toolbar, the status strip and the gear

The hand that holds the pen rests on the screen: on its lower part and, for a right-hander, to the right of the pen.
A control under that hand is a control touched by accident. So every control of the page is in one toolbar at the top
or in the margin, the margin is on the side away from the writing hand, and the strip at the bottom only shows. This
module specifies where the controls are, what the strip says, what the gear's panel holds, and the margin as a view.

## Design

The toolbar is one row of icons at the top, in four groups from left to right (R-85):

| Group | What it holds |
|---|---|
| The page's file operations | the boards, the page menu (the page's number until it is opened, then every page with its full name; there are no previous and next buttons), the history, new page, delete page, export (the archive, R-20: its wait shown on the button and the strip, a second tap stops it, a failure said on the strip with the server's reason), Fit |
| Drawing | the tools (`2-page/canvas-and-ink.md`), one colour button with the palette's five colours behind it, the pen's popover (its width and response to pressure with a sample stroke, and the switches for straightening, joining and scratch-out, `2-page/pen-tools.md`), undo and redo |
| The agents | the papers (`5-agents/papers.md`), the report (`5-agents/report.md`), the tutor (`5-agents/tutor.md`), talk (`2-page/voice.md`), the Chair and its fixed question (`5-agents/chair.md`), and the page's three models, Agents, Prover and Critic (R-218 in `6-runtime/models.md`) |
| At the right edge | the writing hand (a setting of the browser), the keys (`2-page/typed-text-and-keys.md`) and the gear |

<figure class="shot-taken"><img src="../figures/fig-12-toolbar-and-strip.webp" alt="Figure 12"><figcaption><b>Figure 12.</b> The toolbar in its four groups and the status strip. <i>Shown: Calculus page 10, no job running. The page was served without its kernel, sandbox or agents, so the status strip, where it shows, reads them as unreachable.</i></figcaption></figure>

The strip at the bottom shows and cannot be tapped (R-4, R-85). The gear opens the settings panel, in five tabs; what
a setting of the installation changes is specified in the module named, the panel being only where it is set:

| Tab | What it holds |
|---|---|
| Services | the kernel, the sandbox and the indexes with their state; what may leave this computer, the consent per component (`7-platform/consent.md`); MCP, the boards a program may reach (R-264) |
| Models | the statement stage, the shortlist of models, the effort, each model's providers (R-248), where the models run (`6-runtime/models.md`) |
| Lessons | the lessons kept on every board (R-116, `5-agents/chair.md`), filtered by agent and kind; Strike and Bring back on each; the switch "Give lessons to the agents they are about" |
| Money | the limit, the day and split markers, the hold, what was spent this week, today and this half day (`6-runtime/money-and-storage.md`) |
| Storage | the budget, the hold, what is used (`6-runtime/money-and-storage.md`) |

Below the tabs, the panel links to the About page, opened in a new tab so that the board stays as it is: the commit
running and the repository's `ACKNOWLEDGEMENTS.md` (R-117).

The margin is a view (R-81), and when it has no row it says how to start (R-120).

## Requirements

### R-4 · What the status strip shows

The status strip MUST show, from left to right: one dot for the services (the link to the workspace, the agents, the
kernel, the models, the sandbox), green with "all services OK" when all are up, and MUST name in red or amber only
those that are not; beside the dot, what the agents are doing, every kind of work that is running (R-73); the money
spent today against the limit, and nothing else of the spending (`6-runtime/money-and-storage.md`); and the storage
used against its budget in absolute units, the unit following the size ("255 MB of 10 GB", illustrative; R-112); and,
at the right, the zoom (🔍 with a percentage), which only shows: `0` resets the view and Fit or `f` brings all ink
into view (R-32 in `2-page/canvas-and-ink.md`). It shows no telemetry (R-97). A
service the agents are working around is a notice at the dot, not a warning sign on a row (R-130 in
`6-runtime/jobs-waits-and-failures.md`). The kernel, its Mathlib version and the machine it runs on, and the machine
each model runs on, MUST be named in the settings panel at all times. A kernel of this installation that is still
testing its own walls (R-63 in `7-platform/confinement.md`) MUST be named in amber as starting, not in red as
unreachable: the page is usable while it does, and proving waits for it.

### R-81 · The margin's width and collapse are a view setting of the browser

The margin's width and whether it is collapsed MUST be a view setting of the browser, like the pen's width, never a
tool (R-3) and never part of the record, so two browsers on one page may show it differently. The width is dragged at
the margin's edge, with pen, mouse or finger, and a double-tap there collapses it to a strip; a collapsed margin MUST
still say how many rows have an agent at work, and a row selected or revealed MUST open it. Its side MUST be away
from the writing hand, the left for a right hand by default, as a setting of the browser.

### R-85 · No control where the writing hand rests

A control MUST NOT be placed where the writing hand rests: along the bottom of the screen, or on the side of the
writing hand. What follows from this, and the rules that go with it:

- **Placement.** Every control of the page MUST be in the toolbar at the top or in the margin; the margin is on the
  side away from the writing hand.
- **The toolbar.** It MUST be one row in four groups: the page's file operations at the left, drawing, the agents,
  and the writing hand, the keys and the gear at the right edge.
- **The status strip.** It MUST be at the bottom, MUST NOT respond to a tap, and MUST show what R-4 lists in a fixed
  order, with the details available from the toolbar.
- **Ink colour.** The ink colour MUST be one of the palette's five, and the server MUST refuse any other.
- **Destructive operations.** A destructive page operation MUST take two deliberate taps, and a second tap within
  0.1 s of the first MUST NOT count.
- **A panel over the paper** (the Chair's, R-102) MUST let a finger scroll it and MUST take a finger's tap only while
  the pen is not near the glass, the paper's palm rule.
- **The hold.** The answer to a hold is a bar under the toolbar, since the strip takes no tap (R-108).

### R-120 · An empty margin says how to start

A margin with no row MUST say how to start, in three steps and a line on the Chair: write a claim, a question or an
example, lasso it, tap a row for what can be done with it (the statement signed before any proof search, only the
kernel marking a row `proved`), or ask the Chair; with the toolbar's own icons, so that it reads the same on the
tablet, where a button's title shows only on a long press. It MUST give way to the first row, the pending row of a
lasso included, and come back when the last row is forgotten. A tutor page's margin MUST NOT say it: its margin is the
lesson (R-283 in `5-agents/tutor.md`), from the first message, and a page of rows of one's own is not how a
lesson starts. The margin MUST NOT carry a line on the workspace's
mode while discussion mode is not built.

### R-248 · The Models tab shows each model's providers, used and left out with the reason, and has one probed again

For every model a scan measured or this installation learned about (R-246, R-247 in `6-runtime/models.md`; R-249 to
R-251 in `6-runtime/providers.md`), the gear's Models tab MUST show, per kind of call, the providers in use, the most
trusted first, each with its trust and its measured counts, and the providers left out, each with its reason, whether
a scan, a trial, a probe or passing failures excluded it, since when, and for passing failures until when. A provider
that was left out and is in use again MUST be shown as such, with what had excluded it.

Each provider left out by a scan, a trial or a probe MUST have a button that has it probed again now (R-251); while
the probe runs the row MUST say so with what has been asked and what failed, and passed, the provider MUST move to
those in use; failed, the row MUST say when the probe was and which of its askings failed, beside the reason that
excluded the provider. A row is short: a failure is a sign with its count (a runner for a reasoning that ran away,
scissors for a reply cut mid-thought, a closed mouth for no answer) and in brackets who found it (a chart for a scan,
a stopwatch for a probe) and when; the signs' words MUST be on the page. The button puts no provider back unchecked. A scan older than a month MUST say so, with the command
that measures again.

The tab MUST have one check-mark, on unless the mathematician turns it off, that allows a provider to be probed while
the installation is used (R-251), and beside it the most one hour of that can cost for the models shown, from their
prices and the cap on a probe's reply, and what it is for: providers that recovered come back, and those trusted are
checked before the mathematician's work meets a failure. Every change made here MUST hold from the next call of every
process, without a restart, and MUST be logged with its time. The view changes no consent (`7-platform/consent.md`):
every provider shown is reached under the consent to models.
