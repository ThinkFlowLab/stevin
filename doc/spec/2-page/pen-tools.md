---
title: What the pen and the shape tools do to ink
order: 20
---
# What the pen and the shape tools do to ink

The pen is the main way the mathematician talks to the agents, so what it can do to ink has to be complete: draw a
straight line or a circle, move, copy and recolour what is written, make room in the middle of a page, and strike
something out. This module specifies those: straightening, the shape tools, the rectangular lasso, the lasso's bar,
insert space and scratch-out. Each of them leaves ordinary ink and ordinary events in the page's log
(`2-page/canvas-and-ink.md`), so the eraser, the lasso, moves and undo treat their results like any stroke.

## Design

Two of these are how the pen behaves, not tools, and are settings in the pen's popover: straightening (R-86), which
makes a stroke held still at its end into the shape it resembles, and scratch-out (R-89), which lets a scribble over
ink erase it. With a mouse or a trackpad a freehand shape or loop is slow and unsteady, so four shape tools draw a
shape outright by one drag and a rectangular lasso encloses by a drag from corner to corner (R-119). A lasso opens a
small bar beside the ink (R-87); the insert-space tool makes room in the middle of a page (R-88). Every drawing tool and
variant has a key (talk has none); the table of keys is shown in `2-page/typed-text-and-keys.md`.

## Requirements

### R-86 · Straighten: a stroke held still becomes the shape it resembles

A stroke held still at its end for half a second MAY become the shape it resembles: a line, an arrow (a line whose
end turns back in a short hook), a polyline, a polygon, a circle, an ellipse or an arc. It MUST NOT become one unless
a shape fits it closely and it is at least 60 screen px long, so that handwriting does not qualify and a pause at the
end of a letter leaves it a letter. A line within 5° of horizontal or vertical becomes exact, and a quadrilateral
with nearly square corners becomes a rectangle. An end that lands within a set distance of another shape's end,
corner or centre joins it. While the pen stays down the shape follows it (a line's end, a circle's radius, a
polyline's last corner); lifting keeps it.

A straightened stroke MUST keep the points as drawn beside the shape's own points and geometry, and MUST be ink like
any other stroke: erased whole, undone in one step, read as drawn on the page from its points. Straightening and
joining ends to other shapes MUST each be possible to switch off; they and the joining distance are settings of the
pen. A shape MAY also be drawn outright with a shape tool (R-119); its stroke is the one a straightened stroke would
be.

### R-87 · The lasso's bar: move, duplicate, recolour, delete

Lassoed ink MUST be possible to move (the next drag of the pen moves it), duplicate, recolour within the palette's
five colours and delete from a bar that appears with the lasso, beside the ink on the side away from the writing hand
or above the ink when that side has no room, without waiting for the reading. Each of these MUST be one event in the
record that one undo takes back. A duplicate is placed just below the ink and MUST be new ink, not a region, until it
is lassoed; the bar then acts on the copy. A straightened stroke moves and is copied with its shape and with what was
drawn. The bar closes at the next touch of the page; with a keyboard, Delete erases the lassoed ink and Escape closes
the bar.

### R-88 · Insert space

A tool MUST insert vertical space: the pen comes down on a line and drags. The ink wholly below the line, across the
whole page, and the regions whose ink all lies below it move with the pen, in one move event, which names the regions
it shifts and which one undo takes back. A region with no ink left moves when it lies wholly below the line. The move
goes down, or up to close a gap but not past that ink. A stroke that crosses the line stays, and so does a region
whose ink it cuts.

### R-89 · Scratch-out erases what a scribble covers

A pen stroke that scribbles over ink MAY erase that ink; it MUST then erase only strokes it runs over and mostly
covers, MUST NOT be kept, MUST be one erase event, marked as made by a scratch, that one undo takes back, and MUST
NOT erase anything when it lies over empty paper, where it is ink like any other, so that writing an m or drawing a
zigzag loses nothing. It MUST be possible to switch off, in the pen's popover.

The thresholds, judged when the pen lifts: a stroke is a scribble if it goes back and forth at least three times, is
dense (its path at least 2.5 times as long as the width of the box around it) and is at least 15 screen px across; it erases the strokes that lie
mostly (60%) inside its outline and that it runs over, provided they fill at least a quarter of its box.

### R-119 · Rectangular lasso, shape tools and the list of every key

The client MUST offer a rectangular lasso, which encloses what a free loop of the same outline would and is read
exactly as that loop (`2-page/regions-and-reading.md`), and shape tools for a box, an arrow, a circle or ellipse, and
a line, each drawn by one drag: from corner to corner, or from end to end. Shift MUST make a box a square and an
ellipse a circle, and turn a line or an arrow in steps of 15°. A shape tool's stroke MUST be the stroke a
straightened one is (R-86): the shape's points, its geometry and the pointer's path as drawn, its ends joining other
shapes' ends, corners and centres when joining is on. Variants of one tool MUST share one button, which shows the
last one picked (a setting of the browser) and, by its chevron or a second click on it, lists all of them with their
keys. Every key of the page MUST be listed on `?` and from the toolbar (Keys, at its right) or the settings; the list
is built from the same table the keys are read from, so the two cannot disagree.

