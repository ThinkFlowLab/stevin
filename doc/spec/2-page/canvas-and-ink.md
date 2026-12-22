---
title: "The canvas: paper with a margin"
order: 10
---
# The canvas: paper with a margin

A page of Stevin is a sheet of paper with a margin beside it. The mathematician owns the paper and writes on it with a
pen, as on any sheet; the agents own the margin and answer there, in rows. This module says what the sheet is, which
input does what, how ink is kept, and what the page's record is. The other modules of this part say what the pen can
do to ink (`2-page/pen-tools.md`), how the page is used without a pen (`2-page/typed-text-and-keys.md`), where the
controls are (`2-page/toolbar-strip-and-gear.md`), how ink reaches the agents (`2-page/regions-and-reading.md`) and
what stands in the margin (`2-page/rows-and-margin.md`).

## Design

A page is an unbounded sheet with a dot grid, seen through a viewport (R-32). By default the paper takes 70% of the
screen and the margin 30%; the margin's width, its side and whether it is collapsed are view settings of the browser
(R-81 in `2-page/toolbar-strip-and-gear.md`). A board holds several pages; the page menu lists them. The page's file
operations stand at the left of the toolbar: the boards, the page menu, the history
(`3-statements/page-history-and-review.md`), new page, delete page (two deliberate taps, R-85), export and Fit.

<figure class="shot-taken"><img src="../figures/fig-1-page.webp" alt="Figure 1"><figcaption><b>Figure 1.</b> A page: the mathematician's ink on the paper, the agents' rows in the margin, the toolbar at
the top and the status strip at the bottom. <i>Shown: Calculus page 10. The page was served without its kernel, sandbox or agents, so the status strip, where it shows, reads them as unreachable.</i></figcaption></figure>

The pen draws; every other input navigates (R-32, R-35). The keys pick tools, move the view and edit
(`2-page/typed-text-and-keys.md`). A tool is what decides what the next pen-down does (R-3):

| Tool | What the next pen-down does | Specified in |
|---|---|---|
| pen | draws a stroke | this module; `2-page/pen-tools.md` for straightening and scratch-out |
| eraser | erases the strokes it touches, and from a typeset object what it passes over | this module, R-99 |
| lasso, free or rectangular | encloses ink, which makes a region and opens the lasso's bar | `2-page/regions-and-reading.md`, `2-page/pen-tools.md` |
| shapes: box, arrow, circle or ellipse, line | draws the shape by one drag | `2-page/pen-tools.md` |
| text | opens a box to type in; what is typed becomes ink | `2-page/typed-text-and-keys.md` |
| insert space | moves everything below a line down or up | `2-page/pen-tools.md` |
| talk | records speech for the Chair | `2-page/voice.md` |

Ink is stored as strokes and stays on the page, editable (R-1, R-2): whatever the agents read out of it lives in the
margin and in the rows' records, each with a link back to the strokes it was read from (R-9 in
`2-page/regions-and-reading.md`). The page's record is an append-only log and every state of the page a fold over it
(R-34 in `6-runtime/the-record.md`), undo and redo included (R-33). A recorded page can therefore be folded again after a rule changes, without
any model, and the same log is the shape a shared document needs (`2-page/collaboration.md`).

## How it works

The browser sends each finished stroke (its points, the pointer's id, the page) to the workspace server over a
WebSocket; rendering does not wait for the server. The server appends the stroke to the page's log with its own
timestamp and sends the event to every browser on the page; the fold over the log gives the ink, the regions, the
rows and their order, and the marks (`3-statements/marks.md`). The tablet talks only to the machine the workspace
runs on (`7-platform/machines-and-processes.md`).

## Requirements

### R-1 · Pen strokes through Pointer Events, ink rendered within one frame

The client MUST capture pen strokes with position, time, pressure and tilt, and the pointer that made them, through
W3C Pointer Events, including coalesced events, and MUST render ink locally, as paths of variable width, within one
frame of input. Each stroke MUST keep the colour, the width and the response to pressure it was drawn with, so that a
new choice of pen changes no ink already on the page; the record keeps the raw pressure. A stroke's colour is
one of the palette's five (R-85 in `2-page/toolbar-strip-and-gear.md`).

### R-2 · Ink stays editable; what was read never replaces strokes

Ink MUST remain editable after it has been read. Text read from ink MUST NOT replace strokes on the page.

### R-3 · The set of tools, each addition by a written case

The client MUST offer exactly these tools: pen, eraser, lasso (free or rectangular), the shape tools (box, arrow,
circle or ellipse, line), text, insert space, and talk. A further tool MAY be added only after a written case that
shows it changes what the next pen-down does and that nothing else could do the same. View navigation, undo and redo,
page operations, the pen's colour, width and response to pressure, and the margin's width are not tools, since none
changes what the next pen-down does (R-32, R-33, R-81). Variants of one tool share one button, which shows the last
one picked and lists the others, so that a variant adds no button (R-119).

### R-32 · Unbounded sheet with zoom and pan; the pen draws, everything else navigates

The sheet MUST be unbounded and seen through a viewport with zoom and pan. The pen draws and every other input
navigates; fingers MUST NOT draw: one finger pans and two pinch. A touch while the pen is down, or while the pen was
on or just above the glass within the last 0.8 s, is the resting hand and MUST do nothing; a touch that was already
panning when the pen appears MUST have its pan undone. Strokes MUST stay in page coordinates, thresholds meant in
screen size (the eraser's radius, the smallest loop that counts as a lasso) MUST scale with the zoom, and one action,
Fit, MUST bring all ink into view, so that a page cannot get lost. The mouse's primary button MUST act as the pen,
and a drag with its right button MUST lasso whatever the tool; the wheel, a middle-button drag and a drag with Space
held navigate. A key MUST NOT act on the page while a text box, a field or an input method's composition has it.

### R-33 · Undo and redo are appended events; each person undoes their own actions

Undo and redo MUST be appended events (an erasure, a restoration, an inverse move) and MUST NOT rewrite the log. Each
person undoes only their own actions. Retyping a text is one action, and so is one pass of the eraser, whatever strokes
it took and objects it masked (R-99). Reordering the rows and adopting a row (a
step of an answer, or a row the Chair proposed) MUST each be one action: the undo of an order appends the order that
stood before it, the undo of an adopt forgets the rows it wrote, and redo appends the inverse. Page operations (the
page menu, new, delete, export) MAY stand in the toolbar; deleting a page MUST move its record to a trash, never
destroying it, and MUST tell every browser and agent on the page.

### R-35 · Only the primary pen button draws

Only the primary pen button MUST draw. The barrel button is reserved for talk (`2-page/voice.md`), and an eraser end
MUST erase whatever tool is selected.

