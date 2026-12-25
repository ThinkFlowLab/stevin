---
title: The lasso, regions and how ink is read
order: 50
---
# The lasso, regions and how ink is read

The lasso is how ink reaches the agents. Nothing on the paper is read until the mathematician draws a loop around it;
the loop makes a region, the server has the region read at once in the background, and the reading becomes rows in the
margin (`2-page/rows-and-margin.md`). This module specifies the region and its lifetime, who reads the ink and what
the reading is, the row that stands in the margin from the first moment, and how a text an agent wrote is read and
shown: Markdown with LaTeX between dollars, typeset, through an allowlist.

## Design

A loop drawn with the lasso tool around any ink (a line, a diagram, half a page) makes a region; so does a rectangle
drawn with the rectangular lasso, and a drag with the mouse's right button from any tool. The lasso's bar appears at
once beside the ink (`2-page/pen-tools.md`), a row stands in the margin at once (R-82), and the server starts the
reading without being asked (R-37). Nothing pops up over the ink: the mathematician goes on writing.

The Conjecturer reads the image in one call, and its reading is the record (R-29). From it the Conjecturer writes
structured records, one per row, each with its kind: a statement in prose with its formulas as LaTeX, the symbols it
uses and what they mean on this page, the rows it depends on, and a link to the strokes it was read from (R-9). The
kind of a row decides what happens to it, and rules in code settle it whatever the model said
(`2-page/rows-and-margin.md`, R-45). Where the Conjecturer's model reads text only, a lasso of handwriting ends at
once, without a model call, on its region, saying what to do instead: write it with the text tool and lasso the typed
text alone, or say it to the Chair (R-222 in `6-runtime/models.md`).

A region is being read, done, or stale (R-36), and is shaded by its state:

| State | Shading | When |
|---|---|---|
| being read | thin drifting lines | from the lasso until the reading has ended |
| done | plain grey | the reading has ended |
| stale | light red | a pen stroke made after the lasso, or after the region's last move, has a point inside the loop |

A tap on a region brings its rows into view in the margin (R-38).

<figure class="shot-taken"><img src="../figures/fig-2-region-tap.webp" alt="Figure 2"><figcaption><b>Figure 2.</b> A lassoed region tapped. The margin
brings the region's rows to its top, q7 first, and makes them flicker; the lasso's bar comes back over the ink, to recolour,
copy, move or delete it. Each loop is a region; its grey shading says the reading is done, and a row's title is the
reading, which is the record. <i>Shown: Calculus page 10, after a tap on q7's region; the margin already showed q7's row, so it did not move, and the flicker had ended.</i></figcaption></figure>

## How it works

The server renders the strokes of the lasso to an image and gives the reading to the page's driver, which calls the
Conjecturer, telling it the ink is handwriting. Whether a region is an expression, a group or a diagram is set from
the rows it reads; grouping strokes into lines and diagrams by time and space is done only in the recogniser's bench
route and for the archive's `ink.png`, and chooses no model. The Conjecturer's
call does not reason at length: reasoning is off, or at the model's lowest effort where it cannot be turned off
(`6-runtime/models.md`). The model must read images, unless it is configured as reading text only (R-222).

Recognition is a library of its own, `stevin_ink` in `ink/`, which other applications import as a wheel (R-266): the
grouping and rendering of strokes, the prompts and the call that read an image, and the step from a reading to typed
rows. What a model is told and how its reply is read is a profile; the mathematics profile is the one this page uses,
and it holds the Conjecturer's prompt and messages and the rules in code that settle a row's kind. The page's own part
stays in the workspace: the call through the agents' model client, the question when two readings differ, the rows
written to the page, the bench (`recog/`).

A text an agent wrote is read by one grammar in two places (R-43): `client/prose.js` reads it for the page, where
`client/math.js` typesets its formulas, and `server/prose.py` reads it for the PDF report. Both are held to one list of
texts with their readings, `tests/fixtures/prose/tokens.json`. Each builds what it shows from the parsed text,
element by element (R-287).

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Driver → Conjecturer (reading a lasso) | The image of the lassoed strokes, rendered by the server. The kind of ink as "handwriting" ("typed text" for typed text); whether the region is an expression, a group or a diagram is set afterwards from the rows it reads, and grouping is only in the archive's `ink.png` and in the recognisers' bench (`recog/`), which measures recognisers outside the reading path. The intact typed texts wholly inside the lasso, as exact. Every row already on the page as "identifier (short name): prose", so that a note can name one. How to tell an editing note, a note on how the rows are to be arranged (R-282 in `2-page/rows-and-margin.md`). One retry in the same conversation when the reply is not the required JSON. | Marks, statements, proofs, the Genius's answers, cited passages; the page index and the page tools (`5-agents/context.md`). |

A lasso of intact typed text alone makes no call.

## Requirements

### R-9 · Each claim record links to its strokes

Each claim record MUST link to the strokes it was read from. A row the Chair, the tutor or a program writes was read
from no ink and has none (R-104 in `5-agents/chair.md`), and so has a row made from it (an adopted step, a Literature
find, a copy); it stands until it is forgotten (R-39), where a row read from ink also goes when all its ink is erased.

A claim record's short name is bookkeeping: lowercase letters, digits and hyphens, a letter first, at most 31
characters, unique on the page. The Conjecturer's model proposes it, and a reading MUST NOT fail over it: code makes
the name valid, "row-" before a number that starts it, and gives it a number when another row has it.

### R-29 · The Conjecturer reads a lasso from its image alone; its reading is the record

The Conjecturer MUST read a lasso of handwriting from its image alone, in one call, and its reading MUST be the
record: written as the ink stands, mistakes included, never corrected, and shown as the titles of the rows the region
produced, for the mathematician to check before anything acts on it; a misreading is corrected in the ink and lassoed again, and the
rows of the earlier reading are forgotten with their bin. A typeset object or typed text held whole and untouched in the
lasso MUST go with it as exact, and a lasso of such objects alone is read by the server (R-101 in
`2-page/typed-text-and-keys.md`). There is no
separate recogniser and no question about a disagreement between two readings: one model reads the image and sorts
what it reads, and the rule that its reading is the record, shown for checking, guards against a model that silently
corrects what it reads. A reading that fails MUST end the region's wait with its reason. Ink read as an editing note
(R-282 in `2-page/rows-and-margin.md`) MUST be that one note, its prose the whole reading, whatever else the model
made of it: what it asks the section's sentences to say is the Chair's to write, never a question, a claim or another
row over the same ink, and code, not the model, holds to it.

### R-266 · Recognition is one library, for the page and for other applications

Reading ink (grouping and rendering strokes, the call that reads an image, splitting a reading into typed items) MUST
be done by one library, `stevin_ink`, that the workspace and other applications import alike, so that no part of it
exists twice. The library MUST import nothing of the workspace, read no configuration file or environment variable of
the workspace's and hold no key: the model is the caller's (its address, key and name), and a caller MAY pass a model
client of its own, through which every call then goes. The Conjecturer's calls MUST go through the agents' model
client, so that the metering proxy, the ledger and consent (invariant 6) hold for them as for every other call; a
configured recogniser is called at the address its configuration names (R-27). Its
mathematics profile MUST tell the model, byte for byte, what the Conjecturer and the recogniser are told (R-29); a
failure MUST come back as a value that says why, never as an exception.

### R-36 · A region has a lifetime and is shaded by state

A lasso around ink MUST make a region with a lifetime: being read, done, or stale. A region MUST become stale when a
pen stroke made after the lasso, or after the region's last move, has a point inside the loop, and fresh again when
that stroke is undone. Regions MUST be shaded by state while a lasso tool is selected and MUST NOT be shaded while the pen
is, except the region of a tapped margin row: a tap on a margin row shades its region, whatever the tool, and centres the view on it at
the same zoom.

### R-37 · The server reads a new region in the background

The server MUST have a new region read itself, in the background, without a tap. A reading that failed MUST be
recorded on the region and MUST end the region's wait with its reason (R-29); its row shows the warning sign, the
reading as far as there is one, and the reason (R-95 in `6-runtime/jobs-waits-and-failures.md`). A region that ended
without a row MUST stand in the margin as a placeholder row, "Unrecognized".

### R-38 · A tap on a region brings its rows into view; a region moves with its ink

A tap on a region MUST scroll the margin so that the region's first row is at its top, open a collapsed margin, and
make every row of the region flicker; nothing opens on the paper. A region that is not stale MUST be movable with its ink by holding the pen still on it for one second; the move MUST be an event,
and the logged strokes MUST NOT be rewritten.

### R-42 · One recogniser with one prompt (withdrawn)

Required that every lasso be read by one recogniser with one prompt, which transcribed every written line and
described any drawing, its text being the record. Withdrawn when the recogniser was removed from the workspace;
replaced by R-29: the Conjecturer reads the image alone and its reading is the record.

### R-43 · Agent prose is Markdown with LaTeX between dollars, and is typeset

Every text on the page that may hold mathematics (readings, claims and other rows, read-backs, audits, questions,
answers, the Critic's breakdown, the conversation with the Chair) MUST be typeset. A model MUST be asked for LaTeX
between dollars wherever it writes mathematics (single dollars in a line, double dollars for a displayed formula). The
Chair MUST be asked for Markdown in its replies in the conversation, and the Critic in the breakdown; other free prose
(a read-back, the Critic's reading of a reply, a lesson's body) is read as Markdown when it comes, without its writer
being asked for it. Text with LaTeX markup between words and outside dollars SHOULD still be typeset, and a run of it
that cannot be typeset MUST be shown as it was written, with no dollars added; a formula between delimiters that
cannot be typeset is shown as its source between dollars, and says so.

A formula MUST be read before Markdown is, so that nothing between its delimiters is read as Markdown. A formula is
what stands between single dollars (`$…$`, over a line's end but not over a blank line), between double dollars
(`$$…$$`), between `\(` and `\)` (not over a blank line), between `\[` and `\]`, or in a display environment written
bare, from `\begin{…}` to its `\end{…}` (`equation`, `align`, `alignat`, `gather`, `multline`, `flalign`, starred or
not). A dollar amount is not a formula: between single dollars no digit follows the closing one, and a dollar with
white space inside it stands free outside as well (white space, the text's edge, or punctuation that closes after it
or a bracket that opens before it), so `$5 and $6` is two prices and `$HOME and $PATH` no formula; `\$` is a dollar
sign.

Free prose (the Chair's and the Critic's turns in the conversation, a lesson's body, a breakdown, a read-back) MUST be
shown with every kind of element on R-287's list, and a line break written MUST be a line break shown. A text that is
one field of a record (a row, a step, an objection, a hint, a question, a caption, a proposal in the Chair's own
words, the read-back that stands as the text of a helper row, R-115) MUST be shown in line: its formulas, a displayed
one too, its line breaks, and of Markdown its emphasis, its code between backticks and its links only, so that a line
written as a heading, a list item, a quote or a table's row stays the text it was written as. A row cut to two lines
in the margin shows its line breaks as spaces until it is selected. The mathematician's own words (what they type or
say to the Chair, a learner's answer under its exercise and the words of it that a remark quotes), the reading of the
ink (shown before its rows or without them, R-37 and R-82, or as an option of a question), a verbatim passage, and
the text of a row or of ink in the proposal that would write it, which shows the text as it will be typed, MUST NOT be
read as Markdown.

The marks that mathematics and Lean use MUST keep their meaning in a text read as Markdown. Emphasis is written with
stars, and an underscore is never emphasis. Stars between two factors are a product or a power (`2*3`, `2**10`,
`(a+b)*c`), and one star is a product beside a formula or a bar as well (`$f$*$g$`, `|a|*b`); stars that close the
emphasis of one word, or of one formula, are emphasis all the same (`*n*th`, `**A**x`, `*f*(x)`). A star before a
hyphen and a letter is a prefix (`*-homomorphism`), and a star alone in brackets or after `^` or `_` is itself. A line
indented by four spaces is not code, and a block of code is fenced by backticks only. A line of `=` or `-` under text
is not a heading. A backslash before a punctuation mark makes the mark plain text: it is dropped before `*`, `_`, a
backtick, `#`, `$`, `%`, `&`, `~`, `<`, `>`, `+`, `-` and `.`, which a writer escapes to keep them from being read as
Markdown or as LaTeX, and kept before every other mark, where the pair may be LaTeX's own, so that `\{`, `\,` and
`\\` reach the typesetter as written.

The PDF report (`5-agents/report.md`) MUST read the same texts by the same grammar (`server/prose.py`,
`server/report_tex.py`), free prose as free prose, a field as a field, and a read-back quoted inside a sentence of the
report as a field. It sets them as LaTeX does, and differs from the page in this: a line break inside a paragraph is a
space, a heading is a bold line, a table is its rows, one a line, a rule is a space, a link is its text, followed by
its address when the text is not the address, and a formula that the report does not take as mathematics (R-287) is
its source in typewriter.

A Lean name in such a text (in backticks, or bare, such as `Nat.Prime.sq_add_sq` or `s3_aux`) MUST be shown in code
font and MUST NOT be typeset as mathematics: its underscores are not subscripts. A qualified name whose namespace is
not the page's own SHOULD link to Mathlib's documentation of it, opened in a new tab; the documentation is Mathlib's
latest, which may differ from the pinned Mathlib, and the link's title says so. A verbatim passage MUST be typeset when
its source is written in LaTeX (an entry of the index of named theorems, a review, or a page's paper read from its
LaTeX source or from a Word file, whose mathematics the parser writes as LaTeX), and MUST be shown as it stands when it
is a PDF's text, which is not LaTeX.

### R-287 · What a model wrote is shown through an allowlist

What the page shows of a model's text MUST be built from the parsed text (R-43) element by element, each of a kind on a
fixed list: a paragraph, a heading, emphasis, a list, a block quote, code, a table, a rule, a line break, a link, a
formula, and the argument of a LaTeX text command written outside a formula: bold for `\textbf`, italic for `\emph`,
`\textit` and `\textsl`, underlined for `\underline`, code for `\texttt`, and as it stands, with no colour and no
other style, for `\text`, `\textcolor` and the like. Raw HTML and whatever else the text holds MUST be shown as the
text it was written as, except that a character entity (`&lt;`) is shown as its character and an acronym's command
(`\ac{…}`) as its argument in capitals.

A model's text MUST NOT create an image and MUST NOT make the page fetch anything (invariant 6,
`8-invariants/invariant-6.md`): an image written in Markdown is shown as its "!" and a link to its address, and a
formula makes neither an image nor a link. A link a model wrote MUST be made only for an `http`, `https` or `mailto`
address, and MUST open in a new tab that has no access to the page it was opened from and is not told that page's
address; with any other address it stays the text it was written as. Such a link MUST say where it leads: its title is
its address, and one whose text is not its address is followed by the host it leads to (for `mailto`, by the address).
A research task's report is such text wherever it is shown, read and built as the Chair's prose is.
A bare `http` or `https` address in the text MUST be such a link too, its text the address as written, never typeset:
from its scheme to the first space, `<`, `>` or `"`, without what ends the sentence after it (`.`, `,`, `;`, `:`, `!`,
`?`, a quote, `*`, `_`) or a closing bracket or brace it does not open. An address without its scheme stays text.
A tap on a link opens it and does nothing else: it does not select the row or open the step the link stands in. A
button that acts (a proposal, a question's option) MUST hold no link: a link in its text is shown as its words.

The same MUST hold in the PDF report, where a link is not one that can be followed and no picture is included. A
formula of the page MUST be set there as the text it was written as, not as mathematics, when it would not compile as
written (braces that do not balance, a comment sign) or holds an environment other than those of mathematics, a
command of colour, or a command the report refuses in its writer's prose (R-137), the one its style sets a mark with
among them. The word `proved`, `refuted`, `known` or `answered` that stands alone in bold, in emphasis, in
typewriter, underlined or in a box, in a formula or outside one, is set plain there: only code typesets a mark
(invariants 1 and 2).

### R-82 · A lasso has its row in the margin at once

A lasso around ink MUST put a row into the margin at once, before the server has answered, carrying the mark `open`,
"Reading the ink…", and saying which agent reads it and for how long, until the region's rows or its placeholder row
(R-37) take its place. The mark of every row MUST blink while a kind of work on it has
a progress note in force (R-73 in `6-runtime/jobs-waits-and-failures.md`), and MUST NOT blink otherwise; a browser
that asks for reduced motion MUST be shown a steady sign instead. The blink is a view of the notes and MUST NOT be a
mark or part of one. A row that is not a claim MUST be headed by an icon for its kind (listed in
`2-page/rows-and-margin.md`) in place of the open box, the empty square a claim shows until it has a mark
(`3-statements/marks.md`); any mark such a row has earned other than `open` MUST still be shown beside the
icon.

## Not built / open

- One reader has not been measured against a separate recogniser on a test set (R-29).
