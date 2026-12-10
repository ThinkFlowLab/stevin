---
title: A hosted installation and its operation
order: 60
---
# A hosted installation and its operation

An installation can serve people other than the one who runs it: a colleague opens a link in a browser and has a workspace, with nothing to install. This is Tier 1 of tiers and install (`7-platform/tiers-and-install.md`); the same scripts set up a restricted network zone, an advanced (Tier 3) deployment. This module says what such an installation owes the people who use it and how it is operated. The procedure for the operator is `hosted/README.md` and is not restated here.

## Design

A person's link opens on the welcome page, which says before anything else who can read what they put in (R-117). From there the workspace is their own installation, in which they are the mathematician in the sense of consent (`7-platform/consent.md`). It comes back by itself after the machine restarts (R-118), and it is updated only while they are away (R-143). Their records are theirs to have exported or deleted at any time, and when the installation closes (R-224).

<figure class="shot-taken"><img src="../figures/fig-11-welcome-page.webp" alt="Figure 11"><figcaption>Figure 11. The welcome page of a hosted installation. <i>Shown: the welcome page of an installation with eight boards. The page was served without its kernel, sandbox or agents, so the status strip, where it shows, reads them as unreachable.</i></figcaption></figure>

In a restricted network zone the worker and its front are one server inside the zone, with the zone's own model. Consent components are locked there (R-223 in `7-platform/consent.md`), a model that reads text only is never sent an image (R-222 in `6-runtime/models.md`), and there is no money limit, the hold guarding storage only (R-108 in `6-runtime/money-and-storage.md`).

## How it works

**A front and a worker.** The front holds the door and nothing else: the web server that ends HTTPS, each person's link, and one end of an encrypted tunnel; no workspace runs on it. The worker has no public address; it dials the front through the tunnel and runs every installation, one account each, with what the installations share read-only: Mathlib, Loogle, the zbMATH mirror and LeanSearch (egress gateway and search services, `7-platform/egress-and-search-services.md`), and the result of the provider scan run in the administrator's account, copied to each account at its update (R-246 in `6-runtime/models.md`).

## Requirements

### R-117 · A hosted installation: the welcome page, the notice, an installation and a link per person

An installation that serves people other than the one running it MUST open on a page that lists that person's boards and links to the About page, which shows the repository's acknowledgements. Its operator MAY add a notice of their own, which the page MUST show framed, before anything else, as the operator wrote it: what they see of the data put in and what they do with it is theirs to say. Stevin ships no notice's text: an installation without one configured, and every installation that serves only the person running it (a basic install, the WSL distribution), shows none.

Each person's installation MUST be their own: their own records, consent, spending, key, kernel and sandbox, under an account of their own on the operator's machine, with nothing of one person's reachable from another's. Each person is the mathematician of their own installation; their consent starts from Tier 1's defaults and is theirs to change. It is reached through a link of their own that the operator can revoke at once; opened once, the link becomes a cookie, and from then on the browser is routed to that person's workspace. Each installation, a developer's worktree slot included (`scripts/README.md`), MUST have an address of its own on the front, and one browser MUST be able to hold several installations' links at once: opening one link, in any order and any number of times, MUST NOT change which installation another tab, bookmark or history entry reaches, nor send a link or a request to any installation but its own. The agents' socket MUST be accepted only from that machine itself, a kernel or sandbox MUST refuse a request without its installation's token, and the machine's firewall closes each account's ports to the others.

### R-118 · An installation comes back by itself after a restart

An installation MUST come back by itself after the machine it runs on restarts, for whatever reason and whatever the order in which the machine brings up its networks: each installation is a unit of its account that starts with the machine, every service up and listening on its configured addresses, an address that is not up yet included (a tunnel's address may come after the server first tries it), the pages as they were. A start that leaves any service down MUST say so and MUST be tried again until every service is up. An event MUST be on disk before it is sent on, so that a power cut loses at most the event being written; a damaged line MUST be skipped on reading, said in the central log, and MUST NOT damage the next event. A job the restart cut off ends on its row's warning sign, which says what happened, instead of a wait that counts for ever (`6-runtime/jobs-waits-and-failures.md`).

### R-143 · A hosted installation is updated only when its mathematician is idle

An update of a hosted installation MAY be rolled out at any hour, without the operator waiting for a quiet one, and then it MUST restart an installation only when its mathematician has not acted for a set time (ten minutes by default) and no job is at work on any of its pages (a lane, a reading, a report, a Chair answer not yet come); a job is never cut off by an update. The update asks each installation whether it is idle and waits where it is not; an installation whose server does not answer is updated at once, and one that cannot answer the question is left for an update by hand.

Every open page MUST reload by itself when the server it reconnects to runs another version, and every page load MUST say "Stevin has been updated" with the subjects of the commits since the notice was last dismissed, without blocking anything (`8-invariants/invariant-8.md`). The notice is acknowledged when it is dismissed, not when it is shown, and the acknowledgement is kept by the installation, not the browser: several updates while the mathematician is away make one notice, and the tablet and the computer show it once.

### R-209 · A page captured for a film

A page MAY be captured for a film (`./stevinctl capture`): what the log does not hold, the unlogged messages between server and page and what happens only in the browser, is kept in a file beside the page's log, never in the log, the fold or a mark, and off by default.

### R-224 · A person's records: export and deletion on request, and when the installation closes

On a hosted installation each person MUST be able to ask at any time for an export of all their records and for
their deletion, and the operator MUST then provide the export, or delete the records. When the installation closes,
each person MUST be given an export of all their records, and the accounts and records that remain MUST be deleted
30 days after it closes.

### R-225 · Worktree slots: private installations beside the main one (withdrawn)

Required that an account may have up to nine worktree slots, each a full installation of its own on a branch, isolated
from the main installation and from other accounts. Withdrawn from the specification as a developer facility, not a
part of the workspace; `scripts/README.md` (*Worktree slots*) describes it.

## Not built

- **A public hosted service** with sign-in by e-mail and a budget per person: see `7-platform/tiers-and-install.md`.
- **Export and deletion of a person's records (R-224)** are done by the operator by hand; no command in `hosted/` does either yet (checked 2026-11-13).
