---
title: The marks and what each means
order: 10
---
# The marks and what each means

A mark is the one word beside a row that says how far a claim has been checked: `proved`, `refuted`, `known` or `open`, and on an exercise row of a tutor page `answered`. The marks let a mathematician tell at a glance what a machine has checked from what a model has merely said. Each has one fixed meaning, each is computed from the page's records by rules in code, and no model, agent or browser can set one. The meanings are fixed by `8-invariants/invariant-1.md` and `8-invariants/invariant-2.md`; this module says what stands behind each and how it appears on the page.

## Design

A mark is computed in one place, the fold of the page's log (R-41); agents can only append events, so no agent can set one by any route. Ink that no agent has read has no mark, the normal state of most of a page. How a mark is drawn on each kind of row is in `2-page/rows-and-margin.md`. An assumption row never shows a mark (R-170).

| Mark | What stands behind it | Requirements |
|---|---|---|
| `proved` | The kernel accepted a proof of the *signed* statement, with no `sorry` and no axiom beyond `propext`, `Classical.choice` and `Quot.sound`; the elaborated statement is identical to the signed one; the certificate check passed. Before that check answers, a file the kernel compiled clean against the signed statement is `proved` drawn dashed, "certificate pending"; a refusal takes it back. A tap on the mark opens the Critic's breakdown. | R-5 in `3-statements/certificate-and-kernel.md`, R-8, R-272 |
| `refuted` | The same for the negation of the signed statement, which nobody writes or signs: code derives it from the signed Lean (the signed file with `<theorem>_neg : ¬ (type_of% @<theorem>)` added, R-93) and freezes it as a challenge of its own, and the fold accepts a certificate of exactly that text, or of the text an earlier derivation gave a `negation` event. | R-25, R-93 in `4-proof/proof-search.md` |
| `known` | A verbatim passage with its locator, from a local copy, on which the Librarian and the Critic's second reading agree. It stands on a row the server writes for what was found, not on the row that was tapped: what the mathematician wrote and what the literature says are never silently identified. | R-6, R-66 in `5-agents/librarian.md` |
| `open` | Everything else: claims tested to a bound, values a computer algebra system returned without a kernel check, analogies the Conjecturer proposed, and everything the Genius writes, whether or not the Critic approved it. The small print says what evidence exists. | R-7 |
| `answered` | On an exercise row of a tutor page and nowhere else: the kernel accepted a proof of the exercise's frozen statement under the conditions of `proved`; the Critic did not object that the Lean says less than the exercise; and the Critic's comparison of the learner's answer with that proof lists no gap (on an exercise that asks for an argument a remark counts as one; on one that asks for an object a remark, what a fuller answer would add, does not, R-286). A comparison made when the prover wrote no proof is shown, marked as not backed by Lean, and never counts. Nitpicks never withhold it; they are shown under it. Computed by the same fold from the same records; no event may carry it. | R-148 in `5-agents/tutor.md` |

A row may be `known` and `proved`: a `known` row is formalised, signed and proved like any other, and both marks are then shown. A step of the Genius that the mathematician adopted and the Librarian confirmed is `known` in the same way as a Literature find. A `known` row whose words are the Librarian's typeset restatement, accepted by the Critic as faithful to the passage beneath it, is the one place where a model's words stand under a mark (R-66).

### `proved` without a signature

Two kinds of row may be `proved` although nobody signed their statement, and each says so in its small print. Nothing else reaches `proved` unsigned.

- **A result the tutor states and proves itself**, on a tutor page: the Critic's reading of the Lean against the row's words, before any proof search, stands for the signature, and the small print says the statement was read, not signed (R-153 in `5-agents/tutor.md`).
- **A residue row**, whose statement code derives from the open leaves of a row's tree of hidden steps: the mark rules derive the same Lean from the leaves again before its certificate counts, as they derive a negation, and its `proved` says "derived by code, not signed" (R-180 in `4-proof/hidden-step-trees.md`). A proved residue proves only what its Lean says; the row it serves is `proved` only by its own assembled proof, certified against its own signed statement.

### The small print

Beside the mark, one line of small print says what the mark alone cannot.

- *Before a certificate*: "compiled · certificate pending" on a `proved` (or `answered`) drawn dashed, until the certificate check answers (R-272); after a check that ended without a verdict, that it needs more time or memory than this machine has, and that Prove checks again.
- *After a certificate*: the kernel's time and the Lean toolchain of the environment that graded the proof, for example "kernel 135.5 s · v4.34.1" (the numbers illustrative), never the machine that ran the kernel (R-92). A `proved` or `refuted` row also says which rows its proof relies on, or that it relies on none (R-111 in `5-agents/context.md`). A proof certified on another toolchain that no longer compiles on the kernel's keeps its mark, and the small print says that it is left out of other jobs and that Prove proves it again (R-220 in `4-proof/assembly-and-reuse.md`).
- *Between events*: what is happening, because a mark alone would look stuck: "signed · freezing the statement" between a signature and the kernel's frozen challenge, "prove requested" after a tap, "re-formalization requested" until the new statement lands, "not formalised: Mathlib lacks …" when the statement stage reports a gap (R-47), and the running agent with its stage and the seconds elapsed (`6-runtime/jobs-waits-and-failures.md`).
- *On an `open` row*: the evidence (R-7) and, where a search has run, how it ended.
- *Whatever the mark*: what a statement assumes beyond the page's signed assumptions (R-173).

A mark on a statement that rests on a definition or an assumption since forgotten or signed anew is shown as outdated; that is a remark on the row, not a change of mark by any agent.

## How it works

The fold reads the page's log from its first event and derives every row with its mark; it is pure, so a recorded page can be folded again after a rule changes, without any model or kernel. The rules live in one module (`server/marks.py`). A `proved` or `refuted` is derived only from a certificate event that names the row's frozen challenge (or the code-derived negation of it), carries the environment that graded it, and reports every part of the certificate check as passed (R-92), or, drawn dashed until the check answers, from a `search` event of status `compiled` that names the signed statement, carries the file and lists only permitted axioms, and that no certificate has answered (R-272). A `known` is derived from a citation record that passed the verbatim check in code and the Critic's second reading, on a row the server itself wrote. Everything a rule needs is in the log, which is why the archive of a page can be re-checked elsewhere (R-20).

## Requirements

### R-6 · `known` shows a verbatim passage with a locator, read a second time

A `known` mark MUST show a verbatim passage from a local copy of the cited work, with a locator. A paraphrase MUST NOT produce a `known` mark. The passage's sense MUST be read a second time by the Critic, on another model family where one is configured; a passage the two readers take differently (states, negates, or neither) MUST NOT produce a `known` mark and MUST be shown as found, with the disagreement, never as silence. A local copy is a paper on the workspace's machine, an entry of the index of named theorems, a stored review (R-67), or a paper attached to the page that code identified as published or as a preprint (R-124, R-126 in `5-agents/papers.md`); a `known` from a preprint MUST be drawn dashed with "(preprint)". An unidentified paper, such as a draft or a photograph of notes, is context for the agents and MUST NOT be the source of a mark. A passage from a paper that the Librarian fetched itself MUST say so. A passage found on a Literature tap MUST mark the row the server writes for it and MUST NOT mark the row that was tapped, which says how the passage bears on it ("stated in the literature", "the literature says no", "related") (R-66).

### R-7 · Evidence leaves a claim `open`

Evidence from the Experimenter or a computer algebra system MUST leave a claim `open` and MUST state the bound tested or the tool used in the mark's small print. A counterexample that no kernel has seen MUST be said to be just that, and MUST have passed the re-check by a second program (R-69 in `5-agents/experimenter-and-figures.md`).

### R-8 · Every `proved` opens to the Critic's breakdown

Every `proved` mark MUST open to a human-readable breakdown written by the Critic. A certificate without a breakdown MUST be shown as incomplete.

### R-272 · A compiled proof is `proved`, dashed, until its certificate answers

A file the kernel compiled clean for a row's signed statement, with no `sorry` and the permitted axioms only, from a proof search or the computed proof (R-271 in `4-proof/offloaded-tasks.md`), MUST end the search at once with a `search` record of status `compiled` carrying the file and its axioms, and MUST then go through the certificate check in the background. So MUST a proof found otherwise: a proof put together from its steps' proofs (R-91 in `4-proof/proof-search.md`) and the planner's file that proves the row outright (R-115 there), once Lean has said the file is well formed (R-219 in `4-proof/assembly-and-reuse.md`: a malformed one is refused at once, as before); the Lemma retriever's closing by a theorem of Mathlib and its deciding attempt, the statement decided as stated by a tactic (R-70 in `5-agents/lemma-retriever-and-lean-tools.md`); and a proof found on the page, a proved row or a closed step of a tree that the row follows from (R-188 in `4-proof/hidden-step-trees.md`). Each such record says where the file came from, as its certificate does. A refutation is not tentative: the negation's certificate is checked before the mark. Until the check answers, the fold MUST show the row `proved`, drawn dashed, with "compiled · certificate pending" in its small print, and an exercise's `answered` from such a file likewise (R-148 in `5-agents/tutor.md`). What builds on a proved row (the page's proved rows given to a search, a parent's assembled proof, Check answer's comparison, the Critic's breakdown, the report) MAY use the tentative proof at once; the report MUST say of it that the certificate check has not finished. A certificate of the file MUST name it (`compiledId`); accepted, it makes the mark final, and a breakdown written of the compiled file stands for it. Refused, the mark MUST be taken back, the row's search MUST be said to have stopped on it, and the Chair MUST tell the mathematician that something went wrong and that a bug report is worth filing; the compiled file MUST stay on the row, among the Formaliser's work, with why it was refused.

While the check waits, the row MUST say how many jobs are before it (R-292 in `2-page/rows-and-margin.md`).

A check that was cut (its clock, its memory) or died has given no verdict, and MUST NOT be taken for a refusal. It MUST be asked once more, queued as before, with the checker's kernels one at a time, so that each has the machine's memory to itself (R-5 in `3-statements/certificate-and-kernel.md`). When that try ends so too, or the kernel service answers no check, the mark MUST stay dashed, no search is said to have stopped, and the row MUST carry the warning sign with the whole reason: that the check needs more time or memory than this machine has, that the proof compiled and is not certified, that it can be checked on a machine with more memory from the page's archive (R-20), and that Prove checks it again. Prove on such a row MUST run the check again and no search. A driver started again checks it again only when a Prove asked for it since, or when its kernel has more memory than the one that gave up.

A proof assembled from other rows' files is certified as that whole file, so no final mark rests on another row's pending certificate. A driver started again MUST certify the compiled files no certificate answered. With `[session] certify_later` off, the check runs before the mark, as R-5 alone requires.

### R-25 · `refuted` needs the kernel

A `refuted` mark MUST be derived from a kernel-accepted proof of the negation of the signed statement, under the conditions of R-5, whatever the literature says. A statement of falsity in the literature MUST produce a `known` mark with "false" in its small print. The refuted claim stays on the page with its counterexample.

### R-26 · Repairs of a refuted claim as diffs

For a refuted claim the system SHOULD propose repairs, each shown as a diff against the signed statement with its own mark. A repair that changes a definition MUST be flagged in the definitions audit, and a repair MUST be read back and signed before it replaces the claim. Not built as a view of its own; see *Not built*.

### R-41 · Marks are computed in one place

Marks MUST be computed in one place, the fold of the page's log on the machine where the workspace runs. The server MUST refuse any event that carries a mark, the client MUST NOT compute one, and after every event on the claim side the server MUST push the folded rows to every browser on the page, the sender included.

## Not built

**Repairs as diffs (R-26).** When the kernel refutes a claim, a mathematician asks which nearby statement is true. The design: the Critic names the step or hypothesis the counterexample breaks, and the Conjecturer proposes repairs by the moves Lakatos describes in *Proofs and Refutations*, plus one more:

- *exception-barring*: add a hypothesis that excludes the counterexample (n ≥ 3, distinct elements, a bounded shift);
- *lemma-incorporation*: add as a hypothesis the hidden lemma that the counterexample violates;
- *monster-barring*: change a definition so that the counterexample no longer counts; this changes what the statement is about, so the definitions audit shows it and the mathematician signs it knowingly;
- *weaker conclusion*: a smaller constant, a non-strict inequality, an asymptotic form, a smaller set or interval.

The Experimenter screens each candidate against the counterexample and small cases before any proof search; the survivors go to the statement stage and the kernel; the margin lists each repair as a diff against the signed statement with its own mark, the smallest diff first (Figure 7); a repair becomes the mathematician's claim only after its own read-back and signature (R-10). The Librarian searches for the corrected statement as well, because the right version is often published.

What exists today in its place: Re-formalize on a refuted row writes a successor row, told the refutation, and every statement proposed anywhere on the page is tried against the counterexample of every refuted row (R-44 in `3-statements/sign-off.md`); an answer of the Genius that finds a row at fault points to the step that repairs it (`5-agents/genius.md`).

<figure class="fig" id="fig-g">
<div class="scroll"><div class="dev pad"><div class="ui">
  <div class="bar"><span class="m strong">Stevin</span><span class="m dim">sum-free.board · page 3 · shifted arc</span></div>
  <div class="body">
    <div class="paper">
      <svg class="sk" viewBox="0 0 200 200" style="left:2%;top:6%;width:25%">
        <circle cx="100" cy="100" r="78" fill="none" stroke="currentColor" stroke-width="1.6"/>
        <path d="M 32.5 139 A 78 78 0 0 0 167.5 139" fill="none" stroke="currentColor" stroke-width="5" stroke-linecap="round" opacity=".35"/>
        <path d="M 47.8 158 A 78 78 0 0 0 176.3 116.2" fill="none" stroke="var(--refuted)" stroke-width="3" stroke-dasharray="6 4" stroke-linecap="round"/>
        <circle cx="174.2" cy="124.1" r="3.6" fill="var(--refuted)"/>
        <circle cx="54.1" cy="163.1" r="3.6" fill="var(--refuted)"/>
        <text x="96" y="12" class="ht" font-size="11">0</text><text x="16" y="146" class="ht" font-size="11">⅓</text><text x="170" y="152" class="ht" font-size="11">⅔</text>
        <text x="138" y="116" class="ht" font-size="10" fill="var(--refuted)">x = y</text>
        <text x="30" y="182" class="ht" font-size="10" fill="var(--refuted)">x + y</text>
      </svg>
      <div class="ink" style="left:30%;top:5%">Shift the arc: is (⅓+δ, ⅔+δ) sum-free</div>
      <div class="ink" style="left:34%;top:12%">for small δ &gt; 0 ? More of A might land there.</div>
    </div>
    <div class="margin" style="width:62%">
      <div class="mh">Claims on this page</div>
      <div class="cl sel"><i class="mk r"></i><span>(⅓+δ, ⅔+δ) sum-free, small δ &gt; 0</span><small>refuted · kernel 0.6 s · counterexample on the page</small></div>
      <div class="dt">
        <div class="ch"><span>Refuted · kernel 0.6 s</span><span class="m dim">counterexample from the Experimenter</span></div>
        <p class="big">x = y = ⅔ + δ − ε with 0 &lt; 2ε &lt; δ gives x + y ≡ ⅓ + 2δ − 2ε, inside the arc.</p>
        <p class="note">Critic: two points just below the upper end add up past 1 and wrap into the arc. The shift breaks the step “x + y ∈ (⅔, 4/3)” on page 1.</p>
        <div class="res">
          <div class="rh">Nearest statements the kernel can prove · smallest change first</div>
          <div class="rep diff"><i class="mk p"></i><span>(⅓+δ, <del>⅔+δ</del> <ins>⅔+δ/2</ins>) is sum-free for 0 ≤ δ ≤ ⅓</span><span class="m">kernel 2.3 s</span><small>Weaker conclusion, a shorter arc. Its length is ⅓ − δ/2, so it gives |B| ≥ (⅓ − δ/2)n: no gain over n/3.</small></div>
          <div class="rep diff"><i class="mk p"></i><span>(⅓+δ, ⅔+δ) is sum-free <ins>only for δ = 0</ins></span><span class="m">kernel 1.7 s</span><small>Exception-barring, proved as a characterisation: (⅓, ⅔) is the only sum-free open arc of length ⅓ in ℝ/ℤ.</small></div>
          <div class="rep diff"><i class="mk r"></i><span>(⅓+δ, ⅔+δ) has no x + y = z <ins>with x ≠ y</ins></span><span class="m">kernel 0.5 s</span><small>Monster-barring: changes the definition of sum-free to the distinct reading. Refuted by x = ⅔+δ−ε, y = ⅔+δ−2ε with 0 &lt; 3ε &lt; δ.</small></div>
        </div>
        <div class="acts"><span class="btn on">Adopt repair 1: read back and sign</span><span class="btn">Adopt repair 2</span><span class="btn">More repairs</span></div>
      </div>
      <div class="cl"><i class="mk p"></i><span>(⅓+δ, ⅔+δ/2) sum-free, 0 ≤ δ ≤ ⅓</span><small>proved · repair 1 · not yet signed</small></div>
      <div class="cl"><i class="mk p"></i><span>open arc of length ⅓ sum-free ⇒ it is (⅓, ⅔)</span><small>proved · repair 2 · not yet signed</small></div>
      <div class="mf">A refuted claim stays on the page with its counterexample. Each repair is a separate claim, signed before use.</div>
      <b class="co" style="left:1%;top:12%">1</b>
      <b class="co" style="left:1%;top:38%">2</b>
      <b class="co" style="right:4%;top:2%">3</b>
    </div>
  </div>
</div></div></div>
<figcaption><b>Figure 7.</b> Not built: a refuted claim with its nearest provable variants. The dashed arc is the shifted one; the two marked points are the counterexample. Callouts: 1 the refuted row's detail: the kernel's refutation with the Experimenter's counterexample and the Critic's diagnosis; 2 repairs as diffs against the signed statement, each with its own mark, smallest change first; 3 the margin keeps the refuted claim beside its repairs. The mathematics is real; kernel times are illustrative; the toolbar and the status strip are left out.</figcaption>
</figure>
