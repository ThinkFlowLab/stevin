---
title: Collaboration (not built)
order: 80
---
# Collaboration (not built)

Mathematics is also done by several people at one board. This module records the direction for a page shared by
several people. None of it is built, and no date is attached to it. It is kept
because two parts of the page as built were shaped by it: each person undoes only their own actions (R-33 in
`2-page/canvas-and-ink.md`), and the page's record is an append-only log (R-34), which is the shape a shared document
needs.

## Design (not built)

The same page is shown on a board-sized touch screen for people in one room and on tablets for people elsewhere. It
adds pens and a shared list of claims to the page of one mathematician, and changes nothing else:

- each person has an ink colour;
- the list of rows is shared (R-23);
- voice is captioned per person;
- the agents behave exactly as on a page of one mathematician; the only new rule is that a signature on a statement
  names the signer.

<figure class="fig">
<div class="scroll"><div class="dev tv"><div class="ui">
  <div class="bar"><span class="m strong">Stevin</span><span class="m dim">sum-free.board · shared · 3 people</span><span class="chip">Lean 4 · Mathlib · on A's machine</span><span class="m dim">sync: LAN + 1 remote (210 ms)</span></div>
  <div class="tvbody">
    <div class="board">
      <svg class="sk" viewBox="0 0 200 200" style="left:2%;top:4%;width:30%">
        <circle cx="100" cy="100" r="78" fill="none" stroke="currentColor" stroke-width="1.6"/>
        <path d="M 32.5 139 A 78 78 0 0 0 167.5 139" fill="none" stroke="currentColor" stroke-width="5" stroke-linecap="round" opacity=".55"/>
        <path d="M 22 100 A 78 78 0 0 0 100 178" fill="none" stroke="var(--ink2)" stroke-width="3" stroke-dasharray="6 4" stroke-linecap="round"/>
        <text x="96" y="12" class="ht" font-size="11">0</text><text x="20" y="152" class="ht" font-size="11">⅓</text><text x="170" y="152" class="ht" font-size="11">⅔</text>
        <text x="6" y="96" class="ht" font-size="10" fill="var(--ink2)">⅓+δ</text>
      </svg>
      <div class="ink" style="left:35%;top:6%">B<sub>θ</sub> = { a : {aθ} ∈ (⅓, ⅔) }, E|B<sub>θ</sub>| = n/3</div>
      <div class="ink" style="left:35%;top:16%">Q: n/3 + c·n ? &nbsp;<span class="strike">no: EGM 2014</span></div>
      <div class="ink c2" style="left:35%;top:30%">B: shift the arc to (⅓+δ, ⅔+δ)?</div>
      <div class="ink c2" style="left:35%;top:40%">x = y = ⅔+δ−ε ⇒ x+y ≡ ⅓+2δ−2ε ∈ arc &nbsp;✗</div>
      <div class="ink c3" style="left:35%;top:54%">C: choose θ from good residues. Bourgain: (n+2)/3</div>
      <div class="ink c3" style="left:35%;top:64%">Bedert 2025: log log n, via L¹ norms of trig. series</div>
      <div class="ink" style="left:35%;top:78%">→ next: read Bedert §3, try n/3 + c log n on structured A</div>
      <div class="people"><span class="pp g">A · graphite · in room</span><span class="pp b">B · blue · in room</span><span class="pp v">C · purple · remote, tablet</span></div>
      <b class="co" style="left:31%;top:2%">1</b>
      <b class="co" style="left:31%;top:52%">2</b>
    </div>
    <div class="side">
      <div class="mh">Shared claims</div>
      <div class="cl"><i class="mk p"></i><span>B<sub>θ</sub> sum-free; E|B<sub>θ</sub>| = n/3</span><small>proved · A</small></div>
      <div class="cl"><i class="mk k"></i><span>n/3 + c·n impossible</span><small>known · EGM 2014 · Librarian</small></div>
      <div class="cl"><i class="mk r"></i><span>shifted arc (⅓+δ, ⅔+δ) is sum-free, δ &gt; 0</span><small>refuted · kernel 0.6 s · B's line · 2 repairs</small></div>
      <div class="cl"><i class="mk k"></i><span>(n+2)/3 by residue choice</span><small>known · Bourgain 1997 · C</small></div>
      <div class="cl"><i class="mk o"></i><span>n/3 + c log n for structured A?</span><small>open · A</small></div>
      <div class="mh" style="margin-top:1.2em">Captions</div>
      <div class="cap"><b class="b">B</b> what if we shift the arc a little?</div>
      <div class="cap"><b class="v">C</b> then two points just below the top end add up inside it</div>
      <div class="cap"><b class="a">Agent</b> refuted in 0.6 seconds. Shrinking the arc to (⅓+δ, ⅔+δ/2) repairs it.</div>
      <div class="cap"><b class="g">A</b> fine, back to choosing θ</div>
      <b class="co" style="right:3%;top:2%">3</b>
      <b class="co" style="right:3%;top:62%">4</b>
    </div>
  </div>
</div></div></div>
<figcaption><b>Figure 6.</b> Not built: a mockup. Collaboration on a board-sized screen (16:9) with two
people in the room, A and B, and one on a tablet elsewhere, C. Each person has an ink colour; anyone may edit anyone's
strokes. Callouts: 1 A's sketch and B's dashed shifted arc on the same diagram; 2 C's remote ink, synchronised; 3 the
shared list of claims, with the author of each and B's refuted line; 4 voice captions, with the agents' one spoken
line, which needs discussion mode (`2-page/voice.md`). The mathematics is real (the sum-free subset problem); the kernel time and the delay are illustrative.</figcaption>
</figure>

## Requirements

Both requirements are not built.

### R-23 · Shared mode: every stroke and claim records its author

In shared mode every stroke and claim MUST record its author, and any person MAY edit any stroke: erase or extend
it, as at a blackboard.

### R-24 · The shared document is a CRDT served from the workspace's machine

The shared document (strokes, the list of rows and the transcripts) MUST be a conflict-free replicated data type (a
CRDT) served from the machine the workspace runs on, to the board-sized screen and the tablets in the room over the
local network. Ink is append-mostly, so there is little to reconcile; the list of rows is a map keyed by the row's
identifier. For people elsewhere a relay outside the room is added; joining it MUST be consented as a component of its
own, added to those of R-107 (`7-platform/consent.md`).

