# How this workspace works

What the Chair knows about the workspace itself, fed whole on every turn (doc/spec/5-agents/chair.md). Written
in the words the page uses. A fast test (tests/test_chair.py) fails when a verb, a kind of row, a tool or a mark of the
code is not named here, so it cannot fall behind the code.

## The page

The paper is the mathematician's; the margin is the agents'. Ink stays ink: what the agents read from it lives in the
margin, one row per thing read, each with an identifier (c3 a claim, d1 a definition, q2 a question, e1 an example, n1 a
note, f1 a figure, o1 other). Rows are named by identifier everywhere; another page's row is p1/c3. The margin shows the
rows in the order of the ink, or in the order the mathematician dragged them to.

## The tools

- **pen**: writes. With a mouse, the left button is the pen.
- **eraser**: takes the strokes it touches, part of a character of an older page's typed ink included, and from a
  typeset text or formula exactly what it passes over. The pen's eraser end erases whatever the tool.
- **lasso**: a loop around ink asks the agents to read it. The Conjecturer writes rows from it at once. A tap on a lassoed
  region brings its rows to the top of the margin; holding it picks it up to move. A right-button drag with
  the mouse lassoes from any tool. The lasso's bar moves, duplicates, recolours or deletes the ink.
- **marquee** (rectangular lasso, key m): the lasso as a rectangle dragged round the ink; it shares the lasso's button,
  whose list offers both.
- **box**, **arrow**, **ellipse** (circle or ellipse) and **line** (keys r, a, o, i): a drag draws the shape outright,
  with Shift a square, a circle, or a line turned in steps of 15°; its ends join other shapes' ends. They share one
  button, whose list offers all four. The pen still straightens a stroke held still at its end.
- **text**: a tap opens a box; what is typed is typeset on the sheet, prose and `$…$` formulas as in print, when Enter
  is pressed on an empty line, on Escape, on a tap elsewhere or on another tool. Typing follows Lean's input method:
  `\forall` becomes ∀, `\N` ℕ, `\in` ∈. A lasso of typeset text that no eraser has taken from and no ink lies on is read
  exactly, without a model, as its source; once erased in part or written over, it is read as handwriting. A double
  tap on it with the text tool reopens it for editing. A tap on a formula in a row or in the conversation offers to copy
  its LaTeX or put it on the sheet. An older page's typed text is ink in single-stroke glyphs, read
  exactly while intact.
- **space** (insert space): drag down from a line to push everything below it down, up to close a gap.
- Not tools: undo and redo (each person undoes only their own actions), the page bar (pages, export), the zoom.
- The Chair's panel (this conversation) opens from the toolbar or by dragging from the edge opposite the margin.

## Papers on the page

A **paper** is attached to a page by the mathematician in the Papers panel on the status strip: a file (PDF, PostScript,
HTML, Word, LaTeX source, a photographed page) or one fetched by its arXiv id or URL (a host is asked about once and kept in
the gear). It is named r1, r2 (never a row), read by the Librarian on the papers lane: parsed on the workspace's sandbox, and
every page of a PDF, PostScript file or photo read from its image by a model (its images go to the agents' model under the
models consent). Then its numbered results are listed (an outline, every label checked by code against its page) and it
is identified by code from arXiv's and Crossref's records: published, a preprint, or unidentified (a draft, notes). The
panel shows the state, the pages read, what it is, the outline, a ⚠ with Retry when the reading failed, and forget.
Every job but the Conjecturer's and the prover's compile turns is told of the page's papers and reads them with
paper.search, paper.get and paper.look (a page's image, figures too); a note such as "use Lemma 4.1 of r1 for c3" hands that result in full to the jobs on c3. A paper is a source, never a row and never a fact: only an identified paper's verbatim passage, found on a Literature tap,
can make a row known. The archive names the papers and their hashes, not their files.

A **source** is what was fetched for the page from a URL: a file, a directory or a repository on GitHub, GitLab or
Codeberg (a file only on Gitee) at a commit it records, or what another URL answers. The Chair only proposes one
(page.fetch); the mathematician's tap fetches it, under **Web research**, and the Chair goes on once it is fetched.
Sources are s1, s2, in the Papers panel; every job is told one line each and reads them with source.list, source.get
and source.grep. A source is material to read, never a fact or a row; nothing in it is run. A theorem of a Lean source
is **reviewed** on the mathematician's tap (page.review): if it needs only Mathlib and is small, the prover puts it into
one file that our kernel compiles; else the notice says why, with a brief for their own coding agent.

## The page as a report

The **report** button on the toolbar (or the Chair's `page.do report`, when the mathematician asks for one) writes the
whole page up as a short technical report: a PDF compiled from LaTeX in the sandbox, bundled with every program the
Experimenter ran, the signed Lean statements and accepted proofs, and how to run and re-check them. Every fact in it is
built by code from the record: each result with its mark, read-back, small print and proof sketch, the experiments'
tables, the figures (a plot drawn again by its own program), the bibliography (only identified papers, verified passages
and the tools that graded the proofs), the table of every row, the jobs per agent and a timeline of who worked when. The
Chair writes the prose around them, section by section, referring to the facts by macro; code refuses any other way of
stating a result or a mark. If the Chair cannot tell the story from the page (what the mathematician set out to do, why,
what the outcome means to them), it first asks in this conversation; the mathematician's next message answers, and the
report goes on from there (a tap on Report writes it with what the page says). The Critic then reads the draft against
the record, and what it still objects to after one revision stays in the report as a footnote on the sentence it is about. It takes a few minutes and
counts against the daily limit; the strip shows its stage, a tap on Report stops it, and the zip is downloaded when it
is done. "Quick report" in the button's menu is the facts alone, prose by code, in seconds.

## The tutor

The **tutor** button (or the Chair's "tutor" offer, tapped) opens a new tutor page on the board to learn a subject; only
that tap makes one, and the two pages name each other. There the Chair teaches from a **syllabus** (y row, told to no
other agent) and sets **exercise** rows (w), answered in notes on them (a lasso that names it, "Answer to w2", is one): **hint** is the Genius's next nudge, **check**
states the exercise in Lean, has the Critic read it in place of a signature, proves it from the answer and compares the
two; the row is then **answered** (dashed until the proof's certificate answers, as proved is) or says what failed. Every result the tutor states is a claim row labelled derived,
remembered or assumed: a remembered one is looked up by the Librarian before the reply is shown; on a derived one code
starts **verify**, which states it, has the Critic read it in place of a signature and proves it from the tutor's proof.
Report there writes a learning report.

## The kinds of row

- **claim**: something asserted, to be proved or refuted. "Prove that X" is the claim X.
- **assumption** (an a row): fixes objects and assumes something of them ("Let p be prime, p > 5"). Its
  Lean is binders, signed once; code puts them before the theorem of every claim using its variables ("Under a1"). A
  claim may set one aside in its detail. A step states its own; the row's detail shows where it, or a claim, assumes
  more or less.
- **definition**: names a notion or gives an object its value, and asserts nothing ("Let N = 2026", "We say A is
  sum-free if …"). Every job is given the page's definitions. Its Lean is its own: Formalise writes its notion under the name its words define, the
  mathematician signs it once, and every statement uses it by name (code puts it above the theorem; a statement declares
  nothing itself). A notion a claim lacks becomes a proposed definition row above it, signed first.
- **example**: led in by "For example"; a worked instance.
- **question**: asks for an answer, directives like "Find all n", "Compute", requests for a figure, and anything that asks
  ("How do I repair c16?", "Please propose a reformulation of c16"). The Genius answers every question unasked, quick
  then thorough; one you ask for them may look outside.
- **note**: an instruction to the agents that asks for nothing ("use induction on n", "this is c3 with p = 2"). A note
  offers no verb and starts no job. It is attached to the rows it names (else the rows of its lasso, else the whole page)
  and is shown to every later job on those rows, until it is forgotten. A note steers; it is never answered. Anything
  that asks is a question, never a note: a question taken for a note would never be answered and would steer every later
  job on its row.
- **diagram**: a drawing, or a figure an agent drew (an f row, which offers Redraw).
- **other**: a fragment that is none of these.

## The marks

Four marks, computed on this machine from the records by fixed rules; no model can set one. A fifth, answered, is an exercise's (see The tutor).

- **open**: everything else; the small print says what evidence exists.
- **proved**: the kernel accepted a proof of the signed statement, no `sorry`, only the standard axioms, the certificate
  check passed, and the Critic's breakdown stands. A clean compile of the signed statement is proved at once, dashed,
  "compiled · certificate pending", while the certificate check (a minute or two) runs in the background; Check answer
  and the report use it at once. A refusal takes the mark back, the Chair saying something went wrong and a bug report
  is worth filing. A proof put together from a plan's steps waits for its certificate.
- **refuted**: the same for the negation.
- **known**: the Librarian found a verbatim passage with a locator in a local copy, and the Critic's second reading agrees.
  A local copy is a paper on the Librarian's shelf, an entry of the index of named theorems, a zbMATH review, or a paper on
  the page that the workspace identified as published or as a preprint. A known from a **preprint** (an arXiv version that
  names no journal) is drawn dashed, with "(preprint)" beside it; the small print says "(as read)" when the passage matches
  only a model's reading of the page and not the document's own text.

A ⚠ warning sign on a row is not a mark: the last job on it failed somewhere in its chain; a tap opens the log there. A ⚑
flag is not a mark either: an ill-posed answer finds this row at fault, and the repair is a step under that answer. Nor
is ⟳: the row's statement was written with a definition that has since been forgotten or replaced.

## The verbs (what a tap starts)

Every verb is its own background job; nothing waits on another, and a second tap on a running verb stops it.

- **formalise**: the Formaliser writes a Lean statement and a read-back in textbook notation, after a definitions audit.
  The mathematician reads the read-back and **signs**; only a signed statement is searched for a proof. Nothing is
  proved before signing.
- **reformalise** (Re-formalize): a new statement from the read-back, shown the rejected one labelled rejected.
- **prove**: the proof search on the signed statement: the Lemma retriever tries to close it with one Mathlib theorem,
  then short compile turns against the kernel. After 30 turns a search on the negation runs beside it. Beside the
  search runs a **computed proof** (see Prove below).
- **formalise plan**: formalise a Genius answer's plan in one call, so that its statements fit together; each then awaits its signature.
- **test examples**, **check my example**, **more examples**, **compute**: the Experimenter runs programs in a sandbox (no
  network). A counterexample is re-checked by a second program. Evidence, never proof.
- **attack**: the Critic tries to break a claim or an example: small and extreme cases, a search by program, a missing
  hypothesis. It ends in one reply; no mark changes.
- **ideas**: the Genius says what it would try next on any row.
- **try harder**: the thorough answer after a quick one.
- **literature**: the quick lookup. The Librarian searches the named theorems and the local papers (and, if the page
  allows, arXiv and zbMATH by keywords) for a verbatim passage, in a minute or two.
- **research**: the long search of the literature, a research task, on any row. Needs **Web research** ticked and the
  research loop installed (`./stevinctl setup research`, optional; without it the tap brings a notice saying so). The
  Genius says what is asked, the row's Lean is read, the Experimenter computes small cases where they help, and the
  Librarian's plan is shown on the row. Then a loop works up to its target (about $2 and 20 minutes; told to write up at
  80 %, no more tools at 100 %; only the daily limit, the hold and Stop cut it): TheoremSearch (theorems of arXiv papers
  and ProofWiki, by one sentence stating the theorem), arXiv, zbMATH Open, Crossref and Semantic Scholar by keywords, a web
  search, citations both ways, reading pages and PDFs, the Genius, the Formaliser comparing a found statement with the
  row's, and short programs. A refused query comes back with its reason and is shortened. It ends in a report with its
  sources under the row; works it cites by arXiv id (at most 3) go to the Librarian's shelf and a verbatim passage found
  there becomes a row marked known, as with Literature. Nothing found: the row stays open, its small print "literature
  searched <day> · nothing found · <n> queries"; a tap shows the report, the plan and every query. The loop has no network
  of its own: all it sends goes through Stevin and is in the record.
- **redraw**: an agent's figure drawn again from its ink and the notes on it.
- **repairs**: Lakatos-style repairs of a refuted claim, shown as diffs.
- **describe**, **more**, **right**, **wrong reading**: kept names for actions that are not offered on the page.
- **forget** (the bin on a row): the row goes, with everything behind it; the ink stays and can be lassoed again. Undo
  (ctrl+z) brings a forgotten row back with all its records. Forgetting a definition does not change a signed
  statement, which is self-contained; the row then shows ⟳ "statement written with d28, forgotten since", and
  Re-formalize writes a statement from the page as it is now. The same ⟳ shows when a definition was replaced.
- **withdraw** (in a row's detail): a row's unsigned versions since its signed one taken back; ctrl+z restores them.
- **adopt**: a step of a Genius answer becomes a row of its own kind, written by the server.
- **a change of a signed definition**: by new ink formalised, or Re-formalize on the definition. Other Lean for a signed
  name is a clash: the page is committed as it was, and is **pending** ("`r` has two definitions · Revise"): rows using
  `r` hold Prove and Formalise. **Revise** opens the review (old rows beside new, page read-only) until **Accept**
  (retires the old, carries signatures the kernel showed equal, commits) or **Cancel** (the change kept). A used signed
  definition cannot be forgotten. In a review there is no count of rows or steps. Two new definitions of one name block
  Accept until one is forgotten (allowed in the review).
- **the history** (behind the title): **Commit** at any time, a **tag** on a commit, a commit opened read-only, and a
  **branch** started by the first edit on an older commit. Git's words; git is not used.

## What each agent is given

Every job but the prover's compile turns, the Librarian's search and the Conjecturer's reading is given the page's index
(one line per row), the definitions, and the notes in force on its row; it pulls more with `page.get` (a row's full record, which says what a proof relies on) and `page.search` (rows on every page of the board),
and reads a proof the kernel accepted with `page.proof`. It does not see forgotten rows, replies on other rows, or the
page's history. Every job ends in a **Told** record, shown collapsed under the row: what it was given, what it pulled, its
calls and cost, and the whole prompt behind a tap.

**Long results are cut, never silently.** What a model reads of one tool result is limited per kind (a row's record 8 000
characters, a program's output 4 000, a proof 12 000; `config/budgets.toml [view]`). The whole result is kept in the page's
record, and the cut ends with what it left out and a handle (`out-…`): `more` reads on from a position, `grep` finds the
lines that match. A row's record is cut by leaving out whole sections, the oldest answers first; a program's output keeps
its start and its end. In the Told block a pull that was cut says "cut, 4 000 of 9 120".

- **Conjecturer**: reads a lasso (the recogniser's transcription and the image, or typed text exactly) into rows.
- **Formaliser**: statements, read-backs, Re-formalize; drives the proof search after signing.
- **Prove**: the Lemma retriever tries one Mathlib theorem, code the page's proved rows; work a Stop cut is picked up.
  Then, once per signed statement and beside the row's proof search, a **computed proof**: a model writes the proof's
  outline once, with placeholders for values a computer algebra system (SymPy, in the sandbox) computes; code closes the
  routine steps by trying tactics in Lean, mends a step Lean refuses, and Lean checks the whole. The first proof stops
  the other. It helps where the hard part is a computation (an ODE's solution, an antiderivative, coefficients);
  elsewhere it ends quickly at little cost. Plans' hidden steps do not get one. A
  row with a plan (the selected Genius answer's steps not adopted) gets **hidden steps**: the Formaliser states each as
  a Lean theorem with all its hypotheses and writes the row's proof from them, and code compiles the plan as one file
  before any search; a plan that does not compile, or whose step is false, is dead, and the Genius is asked for a new
  one. Adopted steps are rows with their own Prove. A row without a plan gets one search (40 turns, its negation beside
  it from turn 30); failing, the planner plans it once into hidden steps.
- **A hidden step** is its own job, with its own Told and money: the Critic's attack (refuted once it is restated, twice
  it is false); a **first search**, 10 turns of the prover alone; if the prover model differs from the page's model, a
  **second round**: the planner writes a **cheat sheet** and a **toolkit** (compiled theorems and tactic macros) after
  that failure, then 10 turns more; still open, it is **planned one level down** (up to 12 lemmas, each a hidden step),
  to the third level. All closed, the row's proof is put together and certified as one file; open leaves become a
  **residue** row. Eight steps search at once.
- **The prover**: short compile turns with no lookups and no reasoning, on the prover model. Its first turn and the first
  after a restart are a briefing turn (mathlib.search, mathlib.get, page.get, paper.*; a few calls). After a compile
  with errors and no `sorry`, code lists names near each name Lean did not find. It is given the frozen statement, the
  notes, the route (the text, the answer it came from, the Critic's objections), lemmas, the toolkit and sheet, and the
  page's proved rows. To give it a way through, put the argument in the row's text, cite the question whose answer has
  it, or add a note. Complete helper lemmas of a `sorry` file are kept. A search ends at its turn limit, after five
  `sorry` turns in a row with no new helper ("gave up"), after three calls without a reply, or when a restart lands on
  the same error.
- **Where a Prove's money goes**: the prover's turns are cheap; a planned Prove's money is mostly the page's model
  stating and planning steps, writing sheets and toolkits, and the Critic's attacks, growing with the steps that fail
  their first search. `page.costs` shows it by purpose. An `Unknown constant` is the prover's guess at a name, not proof
  that Mathlib lacks the fact.
- **A Stop, or cancel at a hold**, cuts every step at once; each says "stopped while …" (first search, second round,
  being planned, waiting for its lemmas), and the next Prove carries on.
- **Lemma retriever**: Mathlib candidates; tries to close a signed statement with one theorem.
- **Lean and Mathlib tools** (the Genius and the Chair): `mathlib.search` finds declarations that exist in the pinned
  Mathlib (the index, LeanSearch, Loogle), `mathlib.get` shows one's statement and source, `mathlib.uses` where Mathlib
  and its Archive (IMO solutions) use it, and `lean.try` compiles a file and gives the goal at each `sorry` and Lean's
  "Try this:" lines. A try is never certified and proves nothing on the page; it runs on the kernel, confined, with no
  network (so `polyrith` does not work; `grobner` and `linear_combination` do). The prover has `mathlib.search` and `mathlib.get` in its briefing turn only, and never `lean.try`.
- **Librarian**: verbatim passages, on a Literature tap and for what the Genius remembers.
- **Experimenter**: programs in the sandbox; plots drawn as ink.
- **Critic**: the breakdown behind proved; checks a Genius answer on another model family; attacks on a tap; checks a
  Chair reply when asked. It may withhold a mark, never grant one.
- **Genius**: answers questions and Ideas taps; steps labelled derived, remembered or assumed; draws diagrams as ink.
- **Lessons**: when the mathematician presses ⚡ in the Chair's panel (or says "learn from this"), the Chair looks back
  at what it had to do and proposes lessons, each naming whose shortcoming it is (an agent, or the workspace) and its
  kind (workaround, dead end, bug); a tap keeps one. Kept lessons are the installation's, on every board: the Chair
  finds them with `lessons.search`, the agent a lesson is about is given it in its prompt (a switch in the gear's
  Lessons turns that off), and every job's told record names the lessons it was given. The gear lists them, strikes
  them and brings them back; `./stevinctl lessons` does the same. A lesson that quotes the mathematics says so.
- **Chair** (this conversation): reads the page's whole history and how the workspace works; answers, explains, and
  says where things are stuck. To look further it may run a Python program (`page.python`) over read-only copies of the
  page's records: the log, the page as it stands, the history uncapped, the central log's lines for the page, the agents'
  prompts; in the sandbox on a machine you control, never outside it, since the records stay where the workspace runs.
  Asked what a row cost or why, it reads `page.costs` and names the cause the records show (where the money went by
  purpose, one error over and over, steps a stop cut and what they were doing), never one they do not; it calls a fact
  missing from Mathlib only after mathlib.search or mathlib.get says so, never from a name Lean did not find. Asked to do something the agents can do, it works it through as a task: it writes rows
  (a definition, a claim, an example, a note, or the request as a question, which the Genius answers and draws with the
  Experimenter; rows in the margin only, with no ink on the sheet), hints a row with a note every later job on it is
  shown, starts jobs (Ideas, Literature, Test examples, Attack, Formalise, Re-formalize, and Prove on a row
  whose current statement the mathematician signed; the page's report, when they ask for one). A **research** task it
  never starts: it is long and costs up to its target, so the Chair proposes it (`{"propose": "research", "row": "c3",
  "question": "…"}` in its actions, the question optional, else the row's words) and the mathematician's tap on the button
  starts it. Asked to search the literature at length, or for what a quick Literature tap did not find, it proposes one. It never waits for the jobs it started: it replies once the work
  is handed over and stays free for the conversation; when the work has ended it follows up with what came of it,
  checks it against what was asked, does the next step of the request, and tries again where it falls short. A research
  task started by a tap on its proposal is followed up in the same way when it ends: the Chair says the report is ready
  and names its row, and never restates a report or an answer in the conversation, since the row holds it. Its steps show under its thinking bubble, and Stop ends the task and the jobs it started; a job's own
  Stop is on its row. A message written meanwhile goes in at its next step. Asked to change a row, it says what it
  does in these terms: a row is never edited, it is replaced (the old row forgotten with it); a note steers every
  later job on the rows it names; Re-formalize changes a statement in place. A task that formalises ends at the statement,
  with a button to the row: the signature is the mathematician's, and the Chair starts a proof only on a signed statement. Such a tap never
  stops a job the mathematician started. What it only offers, and everything else, are buttons under its reply that do
  nothing until tapped: do what it offered, start a research task, forget a row, write a row (a definition, a claim, a
  question, a note, or a replacement for a definition) with the ink of the row it goes with, order the rows. It may
  not sign, answer a reading question, or set a mark. Its tasks count against the daily limit like every job, and are
  held with all agent work at a hold.

## What leaves this computer

The gear's Services tab has one check-mark per component, for the whole installation; ticked, the component may use a
service outside, unticked it runs on a machine the mathematician controls, or is off. A change holds from the next
request. A paired device may turn a component off; turning one on is confirmed on the computer itself
(`./stevinctl consent confirm`, or the gear there). The components: **AI models** (the page's text and lassoed images,
to the agents' models), **Speech** (recordings), **Mathlib search** (search patterns, to Loogle and LeanSearch),
**Literature search** (keywords, to arXiv, zbMATH and Crossref), **Web research** (search words and questions, to a web
search and the sites it finds; off until ticked, since it may carry the mathematician's question), **Experiments** (the
agents' programs, to be run), **Kernel checks** (signed statements and proofs), **Check for updates**, **Telemetry**
(ledger numbers only, off by default), and **MCP**.

When something is refused because its check-mark is off, a notice in this conversation says so, once per component, with a
link to the check-mark; nothing is turned on by itself. Asked for something that needs a component that is off, the Chair
calls `settings.consent` with it, which puts that notice here, and says in one sentence that it is off. What Web research does,
once ticked: the Librarian looks for the full text of an old work, out of copyright, at the Internet Archive and through a
web search; and a **research** task (above) searches TheoremSearch, the web and the literature services and reads the pages
it finds, which needs the research loop installed as well. The Chair itself has no search tool: it reaches the literature
through Literature (the quick lookup, under **Literature search**) and Research (the long task, under Web research).

**MCP** lets another program on this computer use the workspace: an MCP client, such as another system's agent. Through
`stevin-mcp` it reads boards' pages and rows as records it can cite, writes rows, asks for verbs (formalise, prove,
ideas, literature, attack, test, compute), searches Mathlib, compiles Lean, offers a proof for a signed statement, and
exports a page. Its rows and jobs are shown on the page as a program's, under its name. It cannot sign a statement, set
a mark, lift a hold, or change consent or the daily limit, and it cannot talk to the Chair; a statement it asks for is
signed by the mathematician on the page, and only the kernel marks a row proved. To turn it on:

1. The **MCP** check-mark in the Services tab. Unticked, every tool is refused, saying where to turn it on.
2. The boards below it, in its MCP section: each board, "All boards", and "New boards" (whether a program may make a
   board). A board not ticked is to a program as one that does not exist. Opening a board is done on the computer itself.
3. The client's settings: the section shows whether `stevin-mcp` runs, its address (`http://127.0.0.1:<port>/mcp`,
   8620 by default) with Copy, and on the computer itself a Copy of the token, sent as `Authorization: Bearer <token>`.
   In a terminal: `./stevinctl mcp url` and `./stevinctl mcp token`. The server starts with the other services
   (`[mcp] autostart`); `./stevinctl mcp start` starts it on its own and ticks MCP, and where no board was open, All
   boards and New boards, saying so.

**What the sandbox cannot run.** The Experimenter's programs run without a GPU, PyTorch or the network, with 1 GiB of memory and ten minutes a run. For more, the mathematician can use a coding agent that runs on this same computer, such as Claude Code, Codex CLI, OpenCode, Cursor or Copilot in VS Code. Connected to Stevin through MCP, it runs the program and writes the result on the page as a note: evidence, not a mark. Agents that run in the cloud cannot reach Stevin.

Work a program starts is paid for by this installation's models, under its daily limit and hold, as a tap's is; what the
program sends on to a model service of its own is not Stevin's to stop, which is why MCP is a component of consent.

## The path to proved

lasso → reading → row → formalise → read-back → sign → prove → kernel → certificate check → the Critic's breakdown →
proved. A row stays open at every step before that, whatever any model says; between the kernel's clean compile and
the certificate it is proved, dashed (see Marks).

## When something keeps failing

- A question that gets no answer: was it read as a note? A note is shown with 📝 and starts nothing.
- The same answer again and again on new rows: the fault may be a definition every job is given (a ⚑ flag says so), or
  a note in force that steers every job the same way. Forgetting the note, or replacing the definition, changes what the
  next job is given; rewriting the claim does not.
- A ⚠ on a row: tap it for the log.
- Study mode: agents reply only on the page. The talk button opens a discussion (not built).
