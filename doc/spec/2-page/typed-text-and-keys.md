---
title: Keyboard, mouse and typed text
order: 30
---
# Keyboard, mouse and typed text

The workspace is usable without a pen: on a laptop or a workstation with a keyboard and a mouse or trackpad, or on a
tablet with a keyboard. Typed text is put on the page as a typeset object, set as mathematics is set in print, that
keeps its source: the lasso, move, recolour, the eraser and undo work on it as on handwriting, and it is read exactly,
without a model, until the eraser touches it. This module specifies the text tool, the input method, how a typeset
object is read, and the keys.

## Design

A tap with the text tool opens a box; what is typed there, with Lean's input method (R-100), becomes a typeset object
the page lays out (R-99), and a lasso of untouched typeset objects is read without a model (R-101). That is also the
way to put mathematics on a page whose model reads text only (R-222 in `6-runtime/models.md`): type it and lasso the
typed text alone. A formula in a row or in the Chair's conversation is put on the sheet the same way, by a tap on it
(R-99).

The page lays the source out with MathJax and its New Computer Modern font, vendored in the client, and sends the
outline it drew as vector paths with the source; the server checks the outline's shape and logs it, and never lays the
source out again, so that no later version of MathJax or of its font moves an object on an old page, and every renderer
(the page, the archive's image, the report's figures, the recogniser's image) draws the same outline. Prose is set in
the font's roman and `$…$` as mathematics; a formula that does not set is set as it was typed, and a character the font
cannot draw is set as a box, its source kept. The eraser takes from an object what it passes over, by a mask kept on it
that moves with it, so that the ink beneath or over it stays; an object the eraser took from, or written over, is read as an image. Typed
text of an older page stays the glyph strokes it was laid out in, and a double tap on it retypes it as a typeset object. For the mouse, see R-32 in `2-page/canvas-and-ink.md` and the rectangular lasso and the shape tools in
`2-page/pen-tools.md`.

Keys never act while a text box, a field or an input method's composition has the focus (R-32). `?` lists every key,
from the table the keys are read from (R-119 in `2-page/pen-tools.md`). The table today:

| For | Key | What it does |
|---|---|---|
| Tools | `p` `e` `l` `m` | pen, eraser, lasso, rectangular lasso |
| | `t` `s` | text, insert space |
| | `r` `a` `o` `i` | box, arrow, circle or ellipse, line; with Shift a square, a circle, or steps of 15° |
| | right drag | lasso, whatever the tool |
| View | `+` `−` | zoom in, out |
| | `0` | reset the view |
| | `f` | fit all ink |
| | arrows, Space with a drag | move the view |
| | Ctrl with the wheel | zoom at the cursor |
| Edit | Ctrl+Z | undo |
| | Ctrl+Y, Ctrl+Shift+Z | redo |
| | Delete | erase the lassoed ink |
| | Escape | close the bar or a popover; cancel a drag |
| | `?` | this list |

## Requirements

### R-99 · The text tool: typed text as a typeset object

A tool MUST put typed text on the page as a typeset object. A tap with it opens a box there; Enter on an empty line,
Escape, a tap elsewhere or another tool MUST commit it, and an empty box leaves nothing. The page MUST lay the source
out, prose in roman and `$…$` as mathematics, and send its outline as vector paths with the source, the size, the
colour and the engine that laid it out; the server MUST log the outline as sent with the box it fills and MUST NOT
lay it out again, so that a later change of the engine never moves an object. The server MUST refuse an outline that
draws outside its box or with a number it cannot draw, and one larger than its source can need; it cannot lay the
source out to compare, so what an agent is given as exact is the source the page recorded with the outline. An object
MUST NOT be a raster image (R-83). A formula that does not set MUST be set as typed, and a character the engine cannot draw as a box, kept in the
source. Only the mathematician's page MAY send one; an agent MUST NOT (R-83). The lasso, move, recolour and undo MUST
work on an object as on handwriting, the lasso taking it whole. The eraser MUST take from an object what it passes over
and nothing else, as a mask that stays on the object, moves with it and is undone and redone as a stroke is; a pass
that takes nothing of it leaves no mask, and a mask the server refuses MUST come off the page with the reason said. A double
tap on an object with the tool MUST reopen its source for editing; the commit replaces the object, and one undo takes
the edit back with the masks it had. Typed ink of an older page, laid out in single-stroke glyphs, MUST stay as it is;
a double tap on it MUST reopen its source as it stands, and the commit replaces it with a typeset object.

A formula the agents wrote, as it is set in a row, a reply or the Chair's conversation, MUST open a small menu on a tap,
"Put on the sheet" and "Copy LaTeX", in place of what a tap on the row does. Only a formula that set MUST be offered,
and only one written between delimiters (`$…$`, `$$…$$`, `\(…\)`, `\[…\]`): one shown as its source because it did
not set, notation the page typesets on its own guess without delimiters, prose, and a formula inside a button or a link
are not. "Copy LaTeX"
puts its source on the clipboard between dollars. "Put on the sheet" MUST be offered only for a formula the sheet's
engine sets too, a displayed formula or environment written over several lines being set as one displayed formula; it
MUST wait for the next tap on the sheet, saying
so, and put there a typeset object of it in the text tool's size and the pen's colour, its source the formula's, the
margin's macros known; Escape cancels the wait, and one undo takes the object away.

### R-100 · Typing follows Lean's input method

Typing MUST follow Lean's input method, with the table of Lean's editors used as it stands: a backslash starts an
abbreviation (`\forall` becomes ∀, `\N` becomes ℕ), replaced by its character as soon as no longer abbreviation
in the table begins with what was typed, or when a space, a Tab or a character that continues none ends it. Inside `$…$` nothing MUST be
expanded, so that LaTeX can be typed as LaTeX, and pasted text MUST be kept as it is. The source is kept as Unicode,
which the models read and write as Lean does.

### R-101 · A lasso of untouched typeset objects is read without a model

A lasso whose strokes are all typeset objects that no eraser has taken from and no other ink lies on, or typed texts of
an older page that are intact (no character partly erased, no part moved apart from the rest) and wholly inside it,
MUST be read without a model: its reading is their sources in reading order, an older text's characters erased taken
out. An object erased in part or written over MUST be read as ink, since its source no longer says what the page shows.
Any other lasso is read as ink (R-29 in `2-page/regions-and-reading.md`); the untouched objects and intact texts wholly
inside it MUST go with the image as text known to be exact.
