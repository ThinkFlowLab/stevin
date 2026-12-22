---
title: "The Librarian: literature on a tap"
order: 60
---
# The Librarian: literature on a tap

The Librarian finds where the literature states something: a verbatim passage, with its locator, in a copy that lies on
the workspace's machine. It is the only agent whose work can lead to `known`, and only on a row the server writes for
what was found, after the Critic read the passage a second time. It searches when the mathematician taps **Literature**
on a row and when the Genius or the tutor (`5-agents/tutor.md`, R-152) remembers a result, and never unasked. Language
models cite papers that do not exist and results that the cited paper does not contain; the rules here keep a
recollection from ever being shown as a citation, and what the mathematician wrote from being silently identified with
what the literature says.

## Design

<figure class="shot-taken"><img src="../figures/fig-5-literature-find.webp" alt="Figure 5"><figcaption>Figure 5. A literature find: a row of its own that the server writes, with the passage verbatim; the tapped row keeps its mark and says how the passage bears on it. <i>Shown: Calculus page 7: a <code>known</code> row the server wrote with its verbatim passage and locator, a <code>known</code> from a preprint drawn dashed, and a question's small print saying where it looked. The page was served without its kernel, sandbox or agents, so the status strip, where it shows, reads them as unreachable.</i></figcaption></figure>

A Literature tap (R-65) first names the result (R-67; a note of the mathematician on the row may say what the claim is
called), then looks in these places, the nearest first:

| Where | What it is | Leaves the mathematician's machines? |
|---|---|---|
| The index of named theorems | Named theorems and definitions, on the workspace's machine (R-67). | No. |
| The page's papers | The papers attached to the page that code identified as published or as a preprint (`5-agents/papers.md`), searched before anything else that is a paper. | No. |
| The Librarian's shelf | Papers and reviews earlier lookups fetched, each with the query that found it. | No. |
| The references of the page's papers | The works the page's identified papers cite, fetched by arXiv identifier to the shelf. | Only under the consent to literature search, as an outside lookup. |
| The zbMATH mirror | A mirror of zbMATH Open's reviews and summaries on a machine the mathematician controls (`7-platform/egress-and-search-services.md`, R-71). A review found there is copied to the workspace's machine as a document of its own kind, so that a passage from it is verified verbatim like a passage from a paper. | No. |
| Outside | Keyword lookups at arXiv, zbMATH Open and Crossref, through the egress gateway, which takes no URL for them (R-64, R-72). | Yes: only with the consent to literature search (`7-platform/consent.md`, R-107) and only in a job the mathematician started by a tap. |

What is found becomes a `known` row of its own, stated as the source states it; the tapped row keeps its mark and says
"stated in the literature", "the literature says no" or "related" (R-66; `3-statements/marks.md`, R-6). The new row is
a row like any other: it can be formalised, signed and proved, and then shows both marks. "The literature says no"
refutes nothing: `refuted` needs the kernel. A `known` from a preprint is drawn dashed, with "(preprint)"
(`5-agents/papers.md`, R-126).

Inside an answer of the Genius the Librarian looks up what the answer remembers, a publication part by part, and the
step shows one of the four states listed in `5-agents/genius.md` (R-59, R-68, R-150). An old work out of copyright is
found, downloaded and read in its own language (R-164, R-165).

## How it works

The rules below hold beside the requirements.

- **Two readers for every passage.** A passage gives `known` only when the server found it verbatim at its locator in
  the local copy and two readers agree on its sense: the Librarian, which picked it, and the Critic, which reads it a
  second time without the Librarian's verdict. A passage from a paper or a review is read without reasoning, against
  the statement or question, and the Critic is told that anything merely nearby is "neither".
- **A named entry** found under the very name the step or claim gives itself is the one reading that reasons: does
  this theorem cover what is written, with its parameters given values it allows and its conclusion rearranged by
  algebra? A specialisation is the same theorem; a weaker or stronger bound, other objects or other hypotheses are
  not. For example (illustrative), AM–GM for n non-negative numbers covers a claim that (x + y)/2 ≥ √(xy) for
  x, y ≥ 0 (n = 2), and does not cover one that the inequality is strict for x ≠ y. Where the Critic still reads the two as different results, the Experimenter writes one program that puts both
  forms in the same variables, substitutes and subtracts, and the Critic is asked once more with that verdict. The
  program settles algebra only; the Critic decides alone, because no program may grant a mark.
- **The verbatim check** accepts a quote only if it is a substring of the located paragraph, runs of whitespace aside,
  and the server repeats the check on every citation event. A `known` cannot come from a paraphrase or from an agent's
  word about where a passage stands.
- **A typeset restatement** (R-66) is the one place where a model's words stand under a `known` mark
  (`8-invariants/invariant-2.md`).
- **The kinds of source** the server names are a reference entry, a review, a published paper, a preprint and a paper
  the Librarian fetched. A fetched paper was chosen by a keyword search and by nobody else, so a passage from it says
  "fetched by the Librarian". A paywalled paper yields its review or abstract, and its DOI for the mathematician's own
  browser.
- **The Librarian's shelf** records for every paper who put it there: the Librarian after a keyword search or
  following a page paper's references (after the page's identified papers it may fetch the works they cite, by arXiv
  identifier), with the date, the query, the version and the page it was fetched for. Fetched papers that no page
  cited are dropped after 30 days only by `./stevinctl corpus prune`; there is no tap to keep one. A paper the
  mathematician wants read is attached to a page (`5-agents/papers.md`).
- **The index of named theorems** is built once from ProofWiki's theorems and definitions as packaged by NaturalProofs
  (CC BY-SA) joined with Mathlib's own lists of named theorems, which give an entry its Mathlib declaration where one
  exists. The build is one download through the egress gateway, by hand.
- **A remembered result** is looked up by the name the step gives, less the hedging a model strings after it
  ("classical", "exact year not recalled"), which code cuts off so that it never becomes a search word. A step that
  names a declaration of the pinned Mathlib is looked up in Mathlib's index, not in the literature (R-59).
- **Outside lookups** carry keywords only: formulas dropped, names first, a few words. The gateway controls its traffic
  per service (`7-platform/egress-and-search-services.md`, R-72). Lookups are counted per claim and per page (50 and
  500 as shipped); past either count no request is sent, and the lookup says so ("this claim has had its 50 lookups").

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Librarian → naming call | The kind and the prose of the tapped row, and the mathematician's notes for it. For a step of the Genius, no call: the name its own source gives is looked up as written, less the hedging. | The page. |
| Librarian → picking call | The statement (the row's prose; for a step, its text and its source as remembered) and the candidate paragraphs, each with its document, its page and a bounded length of text. | The page, the question the step belongs to, the rest of the answer. |
| Critic → second reading of a passage | The statement or question, and the passage verbatim. For a restatement: the Librarian's typeset words and the passage. Read without reasoning, and told that anything nearby is "neither". | The first reader's verdict, the page, the other candidates. |
| Critic → second reading of a named entry | The step or claim, and the entry that the index of named theorems files under the very name it gives itself; asked whether the theorem covers what is written. With the second asking, the Experimenter's verdict on the two forms. | The first reader's verdict, the page, the other candidates. |
| Experimenter → the two forms (within a reading) | The entry's statement verbatim and the step that quotes it, and nothing else. | The page, the answer, the claim, the first reading's words. |
| Librarian → reference check (no model) | The parts of the reference the step gives: to the zbMATH mirror as the surnames, the title's words and the year; outside as keywords of the same under the gateway's rules, and the identifiers as given. | The step's text, the question, the page. |
| Librarian, Critic → same work | Each separately: the work as remembered (authors, title, year) and the records found by the same authors in the same year, each by its title and the start of its review; or, for an old work's full text, the scans or web pages found, each by its title, its address and a few of its words. | The step's text, the question, the page, and the other reader's answer. |
| Librarian → web search | One sentence built by code: the reference's authors, title and year, and that its full text is sought; to the web search through the metering proxy (R-165). | The step's text, the question, the page. |
| Librarian → search words | The step's text, the source as remembered, and the language of the downloaded work. | The page, the question, the work's own text. |

The Librarian's reading of a page's papers is in `5-agents/papers.md`; the Genius's own search words as a tool in
`5-agents/genius.md`.

## Requirements

### R-65 · Nothing is searched for unasked; every search ends in a record

A search MUST NOT be made unasked, on the workspace's machine or outside. What the mathematician asks through the Chair is
asked: the answer to a question the Chair writes for their message (R-104) MUST count as a job they started by a tap, and a
question it writes in a turn that code started MUST NOT. A research task that the Chair proposes MUST start only on the
mathematician's confirming tap, since a sentence to the Chair can be meant otherwise and such a task is long; the Chair
MUST NOT start one itself. Every row in the margin, whatever its kind, MUST offer "literature" and "research"; a row the
server wrote from the literature MUST NOT. Every such search MUST end in one
record that names where it looked, with what query and how many hits, and what it found, also when it broke or a budget
ended: that record closes the request, so that a restarted driver does not search again, and gives the row its small
print when nothing was found (R-7).

### R-66 · A literature find becomes a row of its own that the server writes

What the Librarian finds on a Literature tap MUST become a claim of its own that the server writes, stated as the
source states it, with the server's own copy of the citation on it; the row that was tapped MUST keep its mark and MUST
say how the passage bears on it, as far as both readers agree. Where the source's stored text is clean, the row's words
MUST be that text, copied by the server, and the Critic's reading it shows MUST be that of the passage against the
row that was tapped, on which the mark rests. Where it is not, they MAY be the Librarian's typeset restatement, which the
Critic MUST accept as saying exactly what the passage says (the same objects, hypotheses, quantifiers, constants and
bounds), without which no row is written; the verbatim passage and its credit MUST stand first in the row's sources
once the row is unfolded (R-278), and the folded row's one line MUST say that its words are from the literature and
from what kind of source ("known · typeset from arXiv", "known · from a reference entry"), and the small print MUST
say that the words are the Librarian's typesetting. One passage MUST give one row however
often it is found, and a row that was forgotten MUST NOT come back under its old identity. What kind of source a
passage is from MUST be said by the server, never by an agent.

### R-67 · A local index of named theorems and definitions

An index of named theorems and definitions, covering undergraduate mathematics and some way beyond, MUST live on the
workspace's machine and answer by name within a small fraction of a second. An entry MUST carry its statement, its
source, a link and its licence, which MUST travel with every passage taken from it, into the margin and into the
archive of R-20. The Librarian SHOULD first say what a statement is called and look that name up, because a statement
written in symbols shares no telling word with the entry that states it; the model only names, and the entry found MUST
be quoted, verified and read a second time like any passage.

### R-68 · What an answer remembers is looked up before the Critic's first reading

What an answer of the Genius remembers MUST be looked up by the Librarian before the Critic's first step-by-step
reading, and the Critic MUST be shown the statement found, verbatim, beside the step, or told that it was looked for
and not found. Of a step whose publication was found and no passage read, the Critic MUST be told that it exists, which
parts of the reference differ, and that its words were not seen; the reference check of R-150 is part of the lookup the
Critic waits for. A found step MUST NOT draw the objection that the Critic cannot vouch for it; finding a theorem
vouches for the theorem and MUST NOT be taken to vouch for how the answer applies it. Citations MUST be recorded with
the step numbers of the final draft. An adopted remembered step that was confirmed MUST be `known` under R-6, whichever
came first, the adoption or the passage, and MUST stay so when the question is forgotten.

A quick answer MUST be looked up in the index of named theorems by name and, for a publication it names by its parts
(R-150), by the identifiers it gives and in the zbMATH mirror; nothing outside, whatever the consent.

### R-150 · A remembered publication is given and checked part by part

Where the Genius remembers a publication it MUST give its parts as it remembers them (authors, title, venue, volume,
pages, year, and an arXiv id, DOI or Zbl number where it has one), and the Librarian MUST check every part: by the
identifiers given, then the zbMATH Open mirror, always, then, under the consent to literature search and in a job
started by a tap, Crossref, zbMATH's API and arXiv, each by queries that loosen step by step (the authors, the title's
words and the year; without the year; the title alone; fewer title words). Which record names the work, and whether
each part agrees, differs or is not in the record, MUST be decided by code, and the fold MUST compute it again from the
record on the page. A record with a DOI is completed from Crossref. Its arXiv copy, when it has one, is the paper read
for the passage, and no other. Each outside request is one of a claim's lookups; the mirror costs none.

Where every title query fails and the reference gives authors and a year, the Librarian MUST ask the mirror by the
authors and the year alone; of the records whose authors and year agree by code, one MAY be taken as the work under
another title only when the Librarian and the Critic, on another model family, each reading the titles without the
other's answer, name the same record. The fold MUST recompute the authors' and the year's agreement and take the record
only with both readings on the event, and the page MUST show the record's own title and that two models read it as the
same work.

On a tutor page the mathematician's message is the tap: the lookups of R-152 made in a turn that answers it may go
outside under the consent; a follow-up of the Chair's own looks in the mirror only.

### R-164 · Old works out of copyright: found, downloaded, read in their own language

For a remembered work of before 1950 of which no local copy states the step, in a job the mathematician started and
under the consent to web research (R-166), the Librarian MUST look for its full text at the Internet
Archive, by the creator, the year and the words of the remembered and the recorded titles, and MAY then look on the web
(R-165). An item MUST be taken by code when its title is the work's, otherwise only when two readers name it as in
R-150. A work MUST be downloaded only when code finds it out of copyright: the library marks the scan so (the Internet
Archive's `NOT_IN_COPYRIGHT`), or it was published more than 95 years before the current year (the United States' rule
for works published before 1931, as of 2026); otherwise the page says why it was not. The download MUST be parsed in
the sandbox: the library's OCR'd PDF, else its OCR leaf by leaf (`_djvu.xml`), else the scan's PDF, and a document
without text is not kept. The passage MUST be searched with words in the work's own language, quoted verbatim from the
OCR text, and read by the Critic as for any citation (R-6); a passage both readers take the same way stands as a
published source, with the licence, the scan's address and the leaf or printed page.

### R-165 · Web search through the metering proxy

A web search MUST go through the metering proxy as a model call that asks the model service for its web search, counted under the daily limit and the hold,
and the proxy MUST refuse a call that asks for it without the consent to web research. Its query MUST be
built by code from the reference's parts; the pages it finds MUST be put on the page as a lookup; a page MUST be
fetched only through the egress gateway, over https on its standard port, and only for a work out of copyright by its
year (R-164).

### R-277 · The research task

A research task is a long search of the literature on one row, started by a Research tap or by the mathematician's tap on
the Chair's proposal of one, which names the row, the question and the target (R-65). It MUST NOT start unless the
consent to web research is on (R-166) and its loop is installed; otherwise the Chair's conversation MUST say why, and how
to allow or install it (R-107). Before the loop starts, the Genius MUST say what is asked, the row's Lean statement MUST be
read where there is one, the Experimenter MAY compute small cases, and the Librarian MUST write a plan that the row shows;
a note of the mathematician on the row written while the task runs MUST reach the loop with its next tool answer.

The loop MUST reach nothing but Stevin: it runs in a network namespace of its own with no interface, and its model calls
and its tools go through the driver, its calls counted on the row under the daily limit and the hold (R-50), its searches
through the search adapter (R-276), its pages through the research fetch route (R-275), its programs through the sandbox.
Every refusal MUST reach the loop as the tool's answer with its reason. Its budget is a target, not a limit: at 80 % of its
dollars or its minutes every tool answer MUST tell the loop to write up, and at 100 % no tool is offered any more; nothing
running is cut, and only the daily limit, the hold and Stop end it. Stop MUST end the loop and whatever it started.

The task MUST end in one record (R-65) that holds the question, the plan, the report, its verdict (a work states it, related
works only, nothing found), every query with its service and outcome, the refused ones apart (R-276), every page read and
whether it was a possible search, and what it cost. The works the report cites by arXiv identifier, at most three, MUST be
fetched to the Librarian's shelf and read for a verbatim passage as for a Literature tap (R-6); a passage both readers take
the same way becomes a row of its own (R-66). When none does, the row MUST stay open and its small print MUST say when it
was searched, that nothing was found, and how many queries were sent. The report is a row of its own, `m` and a number
(R-288 in `2-page/rows-and-margin.md`), titled by its bottom line, with its queries and pages in its record; the row it
was asked on names it under its sources and never takes a mark from it.

## Not built / open

- **The research task's sources on the page.** A work the task found is fetched to the Librarian's shelf, not attached to the
  page, since a paper on the page is the mathematician's to attach (R-121).
- **The research loop in the WSL image and on the hosted accounts.** It is an optional install, `./stevinctl setup research`,
  for now; the standard WSL image and a hosted account do not carry it.
- **Speech.** The Librarian saying once, aloud, that a claim on the page is already in the literature belongs to a
  discussion mode that is not built (`2-page/voice.md`).
