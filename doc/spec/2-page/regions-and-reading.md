---
title: The lasso, regions and how ink is read
order: 50
---
# The lasso, regions and how ink is read

The lasso is how ink reaches the agents. Nothing on the paper is read until the mathematician draws a loop around it;
the loop makes a region, the server has the region read at once in the background, and the reading becomes rows in the
margin (`2-page/rows-and-margin.md`). This module specifies the region and its lifetime, who reads the ink and what
the reading is, the row that stands in the margin from the first moment, and the rule that all mathematics on the page
is typeset.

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
reading, which is the record. <i>Shown: Calculus page 10, after a tap on q7's region.</i></figcaption></figure>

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

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Driver → Conjecturer (reading a lasso) | The image of the lassoed strokes, rendered by the server. The kind of ink as "handwriting" ("typed text" for typed text); whether the region is an expression, a group or a diagram is set afterwards from the rows it reads, and grouping is only in the archive's `ink.png` and in the recognisers' bench (`recog/`), which measures recognisers outside the reading path. The intact typed texts wholly inside the lasso, as exact. Every row already on the page as "identifier (short name): prose", so that a note can name one. One retry in the same conversation when the reply is not the required JSON. | Marks, statements, proofs, the Genius's answers, cited passages; the page index and the page tools (`5-agents/context.md`). |

A lasso of intact typed text alone makes no call.

## Requirements

### R-9 · Each claim record links to its strokes

Each claim record MUST link to the strokes it was read from. A row the Chair, the tutor or a program writes was read
from no ink and has none (R-104 in `5-agents/chair.md`), and so has a row made from it (an adopted step, a Literature
find, a copy); it stands until it is forgotten (R-39), where a row read from ink also goes when all its ink is erased.

### R-29 · The Conjecturer reads a lasso from its image alone; its reading is the record

The Conjecturer MUST read a lasso of handwriting from its image alone, in one call, and its reading MUST be the
record: written as the ink stands, mistakes included, never corrected, and shown as the titles of the rows the region
produced, for the mathematician to check before anything acts on it; a misreading is corrected in the ink and lassoed again, and the
rows of the earlier reading are forgotten with their bin. A typeset object or typed text held whole and untouched in the
lasso MUST go with it as exact, and a lasso of such objects alone is read by the server (R-101 in
`2-page/typed-text-and-keys.md`). There is no
separate recogniser and no question about a disagreement between two readings: one model reads the image and sorts
what it reads, and the rule that its reading is the record, shown for checking, guards against a model that silently
corrects what it reads. A reading that fails MUST end the region's wait with its reason.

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

### R-43 · All mathematics on the page is typeset

Every text on the page that may hold mathematics (readings, claims and other rows, read-backs, audits, questions,
answers, the Critic's breakdown) MUST be typeset. The models MUST be asked for LaTeX between dollars, and text with
LaTeX markup between words and outside dollars SHOULD still be typeset. A Lean name in such a text (in backticks, or
bare, such as `Nat.Prime.sq_add_sq` or `s3_aux`) MUST be shown in code font and MUST NOT be typeset as mathematics: its
underscores are not subscripts. A qualified name whose namespace is not the page's own SHOULD link to Mathlib's
documentation of it, opened in a new tab; the documentation is Mathlib's latest, which may differ from the pinned
Mathlib, and the link's title says so. A verbatim passage MUST be typeset when its source is written in LaTeX (an entry
of the index of named theorems, a review, or a page's paper read from its LaTeX source or from a Word file, whose
mathematics the parser writes as LaTeX), and MUST be shown as it stands when it is a PDF's text, which is not LaTeX.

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
