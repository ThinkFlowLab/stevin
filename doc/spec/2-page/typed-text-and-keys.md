---
title: Keyboard, mouse and typed text
order: 30
---
# Keyboard, mouse and typed text

The workspace is usable without a pen: on a laptop or a workstation with a keyboard and a mouse or trackpad, or on a
tablet with a keyboard. Typed text is put on the page as ink, so that everything that works on handwriting works on it,
and it is read exactly, without a model. This module specifies the text tool, the input method, how typed ink is read,
and the keys.

## Design

A tap with the text tool opens a box; what is typed there, with Lean's input method (R-100), becomes ink the server
draws (R-99), and a lasso of intact typed text is read without a model (R-101). That is also the way to put
mathematics on a page whose model reads text only (R-222 in `6-runtime/models.md`): type it and lasso the typed text
alone. For the mouse, see R-32 in `2-page/canvas-and-ink.md` and the rectangular lasso and the shape tools in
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

### R-99 · The text tool: typed text as ink

A tool MUST put typed text on the page as ink. A tap with it opens a box there; Enter on an empty line, Escape, a tap
elsewhere or another tool MUST commit it, and an empty box leaves nothing. The client sends what was typed and where;
the server MUST lay it out in single-stroke glyphs, the same glyphs a figure's labels are drawn with
(`5-agents/experimenter-and-figures.md`), and log it with its strokes, ignoring any strokes a client sent, so that a
later change to the glyphs never moves old ink. Each stroke MUST name its text and the character it draws, in the
writer's colour; an agent MUST NOT send typed text (R-83). A character with no glyph is drawn as a box and kept in
the source. Typed ink is ink: the lasso, move, recolour and undo work on it as on handwriting, and the eraser takes
typed strokes as it takes handwriting, part of a character included (one bar of a + erased leaves a −). A double tap
on typed ink with the tool MUST reopen its source as it stands for editing; the commit replaces the old ink and one
undo takes the edit back.

### R-100 · Typing follows Lean's input method

Typing MUST follow Lean's input method, with the table of Lean's editors used as it stands: a backslash starts an
abbreviation (`\forall` becomes ∀, `\N` becomes ℕ), replaced by its character as soon as no longer abbreviation
in the table begins with what was typed, or when a space, a Tab or a character that continues none ends it. Inside `$…$` nothing MUST be
expanded, so that LaTeX can be typed as LaTeX, and pasted text MUST be kept as it is. The source is kept as Unicode,
which the models read and write as Lean does.

### R-101 · A lasso of intact typed text is read without a model

A lasso whose strokes all belong to typed texts that are intact (no character partly erased, no part moved apart from
the rest) and wholly inside it MUST be read without a model: its reading is the texts' sources as they stand,
characters erased taken out, in reading order. Any other lasso is read as ink (R-29 in
`2-page/regions-and-reading.md`); the intact typed texts wholly inside it MUST go with the image as text known to be
exact.

