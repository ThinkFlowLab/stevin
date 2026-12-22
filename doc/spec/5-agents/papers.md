---
title: Papers attached to a page
order: 70
---
# Papers attached to a page

A mathematician works from papers: the one whose lemma is being extended, the preprint that states the bound, a
photographed page of a book. Attached to a page, a paper is in the context of every agent that works on that page:
each job is told which papers the page has and what their numbered results are, and pulls their text when it needs it.
A paper is a source, never a row: nothing in it carries a mark. A passage from it may back a `known` mark under the
conditions of any `known`, and only when code, not a model, identified the paper.

## Design

The page has a Papers panel, where the mathematician attaches a file, an arXiv identifier or a URL (R-121, R-123). The
paper is read in the background, page by page, and is usable as its pages come in (R-122). Code gives it a standing
(R-124):

| Standing | When |
|---|---|
| published | A Crossref record of a journal article, a proceedings paper or a book chapter has its title and an author in common with it; or arXiv's record of it names a journal. The journal reference at arXiv is written by the paper's authors, and the small print says so. |
| preprint | It matches an arXiv record that names no publication. |
| unidentified | Otherwise. |

Every job is told one line per paper and pulls the text with `paper.search` (the paragraphs of the page's papers that
match some words) and `paper.get` (R-125); a model that reads images may also look at a page itself with `paper.look`,
for what a text reading loses, a figure, a map, a table (R-267). An identified paper may back `known`; an unidentified one backs none and is
still read, told and pulled like any other (R-126; `5-agents/librarian.md`).

A page also has sources: what was fetched from a URL the mathematician confirmed with a tap on the Chair's proposal
(R-289). A source is a file, a directory or a whole repository on a repository host, at a commit, or whatever another
URL answered. It is kept beside the papers and listed in the same panel, and every job is told one line per source and
reads its files with `source.list`, `source.get` and `source.grep`. A source is material to read, not a paper: it has no
outline, no standing, and backs no mark. A theorem of a Lean source may be reviewed on the kernel
(`4-proof/assembly-and-reuse.md`, R-290).

## How it works

- The paper's index (its paragraphs with their pages) lives beside the page's log and is searched by the same code as
  the Librarian's shelf.
- The parsers run in the sandbox through the same client as the agents' programs (`7-platform/confinement.md`, R-63):
  PDF and PostScript, page images, HTML, DOCX with its mathematics as LaTeX, LaTeX source and arXiv's source archive
  with results numbered from the source's own theorem declarations.
- The reader transcribes: Markdown with LaTeX, labels as printed, nothing summarised.
- For the outline, code finds the results it can and a model proposes the rest from the first pages.
- A passage that matches only the model's reading of a page, and not the document's own text, says "as read" in the
  small print (R-126).

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Driver → reader | One page's image, rendered in the sandbox, and the transcription rules. | The page, the rows, the other pages of the paper. |
| Driver → outline call | The first pages of a paper as read (a bounded length) and the results code already found in it. | The page and its rows; a label it gives that is not on its page is dropped by code. |
| Every job's index → the page's papers | One line per readable paper: its identifier, title, authors, standing and numbered results; `paper.search` and `paper.get` in a pool of their own; a result a note names, in full. | The papers' text, unless pulled; an unreadable or forgotten paper. |
| A job's model → `paper.look` | The image of the one page it asked for, rendered in the job's sandbox as the reader's is, in the message after the call's result. | Any other page; offered to no model that reads text only. |
| Every job's index → the page's sources | One line per fetched source: its identifier, where it is from, its commit, its size and its licence files; `source.list`, `source.get` and `source.grep` in a pool of their own. | A source's files, unless pulled; a source that is being fetched or failed. |
| Librarian → the page's papers | On a Literature tap: the paragraphs of the page's identified papers that the server's search finds for the row, before its own shelf; then the works those papers cite. | An unidentified paper. |

## Requirements

### R-121 · Papers attached to a page

The mathematician MUST be able to attach papers to a page, in its Papers panel: a file dropped or chosen (PDF,
PostScript, HTML, DOCX, LaTeX source or arXiv's source archive, JPEG or PNG: a photographed page), or one fetched by its
arXiv identifier or by a URL (R-123). A paper belongs to the page and to nothing else. The server MUST store the
original beside the page's log under its SHA-256, refuse one over 50 MB, take the same file twice on one page as one
paper, and log a paper event; the fold lists the page's papers with their own identifiers (`r1`, `r2`: one counter over
the page, never reused, never a row's) and their standing. Forgetting a paper takes it off the page and keeps its file;
the archive (`3-statements/certificate-and-kernel.md`, R-20) MUST name each paper, its standing, its outline and its
file's hash, and MUST NOT carry the file. The original MUST be served only as an attachment that cannot run in the
page's origin.

### R-122 · A paper is read on the `papers` lane

A paper MUST be read by a job of the page's driver on a lane of its own (`papers`), as a lasso is: parsed in the sandbox
by one program per format (each parser runs confined, as any program does), and every page of a PDF, a PostScript file or a photograph
rendered in the sandbox and read from its image by a model that reads images (the role `reader`, which the page's model
setting does not change); where that model reads text only, the paper MUST be read from its text layer or its source
and its row's detail MUST say why (`6-runtime/models.md`, R-222). Its pages MUST be usable as they come in
(`8-invariants/invariant-8.md`); the reading's paragraphs and the document's own text are both kept, each saying whose
characters it is. A fault anywhere MUST end on the paper's warning sign with Retry, a reading a restart cut off
included, and the job MUST leave a `told` record.

### R-123 · A URL only from a host the mathematician allowed by name, or after a tap on it

A paper fetched by its URL MUST come from a host the mathematician allowed by name, asked once in the panel for each new host
and kept in a list the gear edits, on top of the consent to literature search (`7-platform/consent.md`, R-107); only
the workspace server MAY ask the egress gateway for a paper's URL, with a token no driver holds, so that no agent can have
one fetched this way, and a redirect MUST stay among the allowed hosts (`7-platform/egress-and-search-services.md`). An arXiv
identifier fetches arXiv's source, else its PDF.

Under the consent to web research (R-166 in `7-platform/consent.md`), a URL that the mathematician confirmed with a tap
MAY be fetched from any host, through the research fetch route (R-275 in `7-platform/egress-and-search-services.md`).
This is how a URL is fetched for the page, to be kept with it as a source (R-289). The Chair, or another agent at work on the page, MAY
propose such a URL and MUST NOT have it fetched: the page shows the URL and what will be fetched, and only the
mathematician's tap fetches it, because a page an agent has read can tell it to fetch another. The page does not wait
for the tap (`8-invariants/invariant-8.md`). A research task that the mathematician started reads the pages it finds
without a tap for each (R-275).

### R-124 · A paper is identified by code

A paper MUST be identified by code, never by a model: published when a Crossref record of a journal article, a
proceedings paper or a book chapter has its title and an author in common with it, or arXiv's record of it names a
journal (which its authors write, and the small print says so); a preprint when it matches an arXiv record that names no
publication; unidentified otherwise. Its outline (its numbered results and where they stand) MUST keep a label only
where code finds it on the page it names; a model's label that is not there is dropped and listed as not found.

### R-125 · Every job is told of the page's papers and pulls them

Every job but the Conjecturer's and the prover's compile turns MUST be told of the page's readable papers in its index:
one line each, with the paper's identifier, title, authors, standing and numbered results; the `told` record names
them. Nothing of a paper's text is given unasked, and an unreadable or forgotten paper is not told. `paper.search` and
`paper.get` (a result by its label, a section, a page) MUST count in a pool of their own. A note that names a result of
a paper, in any words ("use Lemma 4.1 of r1"), MUST hand that result in full to every job on the rows it applies to
(`2-page/rows-and-margin.md`, R-78), and say so when the label is not in the paper's outline. A paper is a source,
never a row: nothing in it carries a mark.

### R-126 · An identified paper may back `known`; a preprint's is dashed

A passage from a page's paper MAY make a row `known`, under every condition of any `known`
(`8-invariants/invariant-2.md`), only when the paper is identified; the server MUST check the passage in the page's
index and write the paper's standing on the citation itself, never taking an agent's word for it or for a shelf. A
`known` whose source is a preprint (a page's paper identified so, or an arXiv paper on the Librarian's shelf whose
record names no journal) MUST be drawn dashed, with "(preprint)" beside it, on every page at its next fold. A passage
that matches only a model's reading of the page MUST say so in the small print. On a Literature tap the Librarian reads
the page's identified papers after the index of named theorems and before its own shelf, and MAY then fetch the works
they cite by arXiv identifier to its own shelf, before the zbMATH mirror and the outside lookups (`5-agents/librarian.md`).

### R-267 · A model that reads images may look at a paper's page

The reader's transcription keeps a figure as its caption, so a job MUST be able to see a page of a page's paper as an
image: `paper.look` (a page, or a result or section whose page it is) MUST render that one page in the job's sandbox,
as the reader's pages are rendered, and give the image to the model in the conversation, after the call's result. It
counts in the paper tools' pool (R-125), is offered only when the page has a paper with page images (PDF, PostScript,
a photograph) and the job has a sandbox (the Chair's: the one its Python over the page's records runs in), and is never offered to a model that reads text only. What the model says of
an image is a reading like any other: it carries no mark.

### R-289 · A URL the mathematician confirmed is kept as a source of the page

The Chair MUST have a tool that proposes fetching a URL (`page.fetch`) and fetches nothing itself: its reply shows
the URL and, in words, what a tap fetches, and only the mathematician's tap on it fetches it (R-123). The server MUST
take the URL from the reply's proposal, never from the tap's event, and MUST take a proposal once. When a fetch the
Chair proposed has ended, fetched or failed, the Chair MUST go on with the request in a turn of its own, as when the jobs
a reply started have ended: the mathematician does not have to ask it to.

A URL on a host of repositories MUST be read against that host's entry in `config/egress.toml`: the links people copy
to a file, a directory or a repository, at a branch, a tag or a commit. Code names no host. A host that gives its
archives to no program that says who it is has no archive in its entry, and a link to one of its directories or
repositories MUST be refused with that reason. A link to a file fetches
that file at a commit; a link to a directory or a repository fetches the repository's archive at a commit and keeps
the directory's files. A link without a commit takes the commit its branch, or the default branch, points to when it is
fetched, and the source records that commit. These go through the gateway's route for the hosts of repositories
(`7-platform/egress-and-search-services.md`), which builds each request from the entry's templates and never takes a
URL. Any other URL goes through the research fetch route as given (R-275). An HTML answer that is a repository's own
page on a host without an entry MUST NOT be kept as its files: the Chair's notice asks for the link of its archive
or of the file instead.

An archive MUST be unpacked in the sandbox (`7-platform/confinement.md`, R-63). The archive MUST be refused whole when
a member's path leaves the target, when it has more members than a limit, or when its files are larger together than
a limit. A link, a device or a FIFO MUST NOT be unpacked, and the source names what was left out. The server MUST
check the files again as it keeps them. Nothing fetched is run: a source is data, and Lean from it is compiled only on
the kernel.

A source MUST be kept beside the page's papers with its URL, its commit, the time, who asked and through which
proposal, its files with a checksum each, its size, and the licence files found in it. Its storage counts against the
storage budget (R-112), it goes to the trash with its page, and a fetch that a restart cut off ends failed. Every
failure, such as consent being off, the host refusing, the file not being found, the archive being refused or the
sandbox not running, MUST end on the source with its reason in the Papers panel. Where consent is off, the Chair's
notice says so too (R-107). Every job but the Conjecturer's and the prover's compile turns MUST be told one line per
ready source, and the `told` record names them. `source.list`, `source.get` (a text file, from a line) and
`source.grep` (the lines that contain a text, as plain text, never as a pattern a model wrote) MUST count in a pool of
their own.

## Not built

- **A source asked for in the Papers panel.** A source comes only from the Chair's proposal and the mathematician's tap
  (R-289); the panel lists sources and adds none.
- **A branch whose name holds a `/`** (R-289): a link cannot say where such a branch's name ends and the path begins,
  so it is read as a one-part branch; a link at a commit is fetched as it is.
