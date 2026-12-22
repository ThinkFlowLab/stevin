"""Writes Figure 9 of the specification, doc/spec/figures/agents-collaboration.svg: how the agents collaborate, as built.

    uv run python doc/agents-collaboration.py [<path>]

Regenerated whenever a call is added, removed or rerouted; where it and the modules of `doc/spec/5-agents/` differ, the
modules hold. It names roles, never the models an installation chose, and no number a module owns. Plain SVG written by hand-placed coordinates: boxes for the page, the driver's lanes, the agents and the services, arrows
for the calls between them, numbered per lane, and the numbered messages spelled out below. Check it by rendering it
(headless Chrome: see `./stevinctl shot`) before committing: labels are placed by eye."""
import sys
import textwrap
from html import escape as esc

W, H = 2100, 2260
OUT = sys.argv[1] if len(sys.argv) > 1 else "doc/spec/figures/agents-collaboration.svg"
INK, GREY, LINE, PAPER = "#1d1d1f", "#5f6368", "#9aa0a6", "#ffffff"
LANE = {"read": ("#455a64", "#eceff1"), "lib": ("#2e7d32", "#e8f5e9"), "gen": ("#6a3fb5", "#f1eafa"), "form": ("#1f5fbf", "#e7effb"), "exp": ("#b35300", "#fdf0e3"), "crit": ("#a0321a", "#fbeae6"), "box": ("#00695c", "#e0f2f1"), "chair": ("#ad1457", "#fce4ec"), "papers": ("#5d4037", "#efebe9"), "report": ("#37474f", "#eceff1"), "exer": ("#6a3d9a", "#f0e8f7"), "review": ("#8a5a00", "#fbf1df")}
out = []
A = out.append


def text(x, y, s, size=11.5, weight="normal", fill=INK, anchor="start", style=""):
    A(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{" font-style=" + chr(34) + style + chr(34) if style else ""}>{esc(s)}</text>')


def para(x, y, s, width, size=11.5, fill=INK, lh=None, weight="normal", style=""):
    """Wrapped text; returns the y after the last line."""
    lh = lh or size * 1.32
    for line in textwrap.wrap(s, width):
        text(x, y, line, size, weight, fill, style=style)
        y += lh
    return y


def chip(x, y, label, lane):
    c, bg = LANE[lane]
    w = 7 + len(label) * 6.1 + 7
    A(f'<rect x="{x}" y="{y - 11}" width="{w:.0f}" height="15" rx="7.5" fill="{c}"/>')
    text(x + w / 2, y, label, 10, "bold", "#ffffff", "middle")
    return x + w + 5


def box(x, y, w, h, title, sub=None, body=(), chips=(), dashed=False, fill="#fafafa", stroke=INK, wrap=None, title_fill=INK):
    A(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1.4"{" stroke-dasharray=" + chr(34) + "6 4" + chr(34) if dashed else ""}/>')
    text(x + 12, y + 22, title, 15, "bold", title_fill)
    cx = x + w - 12
    for label, lane in reversed(chips):
        cw = 14 + len(label) * 6.1
        chip(cx - cw, y + 21, label, lane)
        cx -= cw + 5
    yy = y + 38
    if sub:
        yy = para(x + 12, yy, sub, wrap or int((w - 24) / 5.0), 10.5, GREY, style="italic") + 3
    for kind, s in body:
        if kind == "p":
            yy = para(x + 12, yy, s, wrap or int((w - 24) / 5.35)) + 4
        else:                                   # a labelled line: ("appends", "claim, question")
            text(x + 12, yy, kind, 10.5, "bold", GREY)
            yy = para(x + 12 + len(kind) * 6.0 + 6, yy, s, int((w - 36 - len(kind) * 6) / 5.35), 11) + 3
    return yy


def arrow(pts, lane, both=False, dashed=False, width=1.8):
    c = LANE[lane][0] if lane in LANE else lane
    d = "M" + " L".join(f"{x},{y}" for x, y in pts)
    mid = lane if lane in LANE else "grey"
    A(f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{width}" marker-end="url(#a-{mid})"{" marker-start=" + chr(34) + "url(#s-" + mid + ")" + chr(34) if both else ""}{" stroke-dasharray=" + chr(34) + "5 4" + chr(34) if dashed else ""}/>')


def label(x, y, lines, lane, anchor="start", size=11):
    c = LANE[lane][0] if lane in LANE else lane
    n = max(len(l) for l in lines)
    w, h = n * size * 0.47 + 8, len(lines) * size * 1.3 + 5
    x0 = x - 5 if anchor == "start" else x - w + 5 if anchor == "end" else x - w / 2
    A(f'<rect x="{x0:.0f}" y="{y - size - 2:.0f}" width="{w:.0f}" height="{h:.0f}" rx="3" fill="{PAPER}" fill-opacity="0.93"/>')
    for i, l in enumerate(lines):
        text(x, y + i * size * 1.3, l, size, "bold" if i == 0 else "normal", c, anchor)


A(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="Inter, \'Segoe UI\', Helvetica, Arial, sans-serif">')
A("<title>Stevin: collaboration of the agents, as built</title>")
A("<defs>")
for k, c in [(k, v[0]) for k, v in LANE.items()] + [("grey", GREY)]:
    A(f'<marker id="a-{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7.5" markerHeight="7.5" orient="auto"><path d="M0,0.8 L10,5 L0,9.2 z" fill="{c}"/></marker>')
    A(f'<marker id="s-{k}" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="7.5" markerHeight="7.5" orient="auto"><path d="M10,0.8 L0,5 L10,9.2 z" fill="{c}"/></marker>')
A("</defs>")
A(f'<rect width="{W}" height="{H}" fill="{PAPER}"/>')

# ---- heading ----
text(40, 38, "Stevin · how the agents collaborate, as built", 22, "bold")
text(40, 60, "Sources: agents/driver.py, agents/*.py, agents/chair.py, server/marks.py, server/app.py, server/timeline.py, server/speech.py, "
             "server/spending.py, proxy/, search/. Where this figure and the modules of doc/spec/5-agents/ differ, the modules hold.", 12, fill=GREY)

X = [40, 450, 860, 1270, 1680]
BW = 300

# ---- the page: mathematician, server, speech, the proxy (no separate recogniser: the Conjecturer reads the lasso, R-29) ----
TY, TH = 84, 156
box(X[0], TY, BW, TH, "Mathematician · the page", "browser on the tablet or laptop; pen, eraser, lasso",
    [("p", "Taps: formalise · prove · Re-formalize · Sign · Literature · ideas · try harder · adopt · test examples · check my example · redraw · attack · forget · "
           "The gear: consent, the daily limit. The Chair's panel: a message by keyboard or the talk button, ?, stop, Critic. "
           "At a hold: continue | cancel all. Nothing is searched for unasked.")], fill="#fffdf5")
box(X[1], TY, 710, TH, "Server · the page's record, the fold, the mark rules", "server/store.py, server/marks.py, server/app.py · where the workspace runs",
    [("p", "An append-only log per page, folded to claims with marks and pushed to every socket. server/marks.py is the only source of a mark; an event that "
           "carries one is refused. The server itself freezes a signed statement as a kernel challenge, verifies every cited passage verbatim and says what kind "
           "of source it is, and WRITES claims of its own: an adopted step of the Genius, a row the Chair was asked to write (a row only, no ink), and a row for "
           "what the Librarian found on a Literature tap, with its own copy of the citation, so that row is `known` and the tapped row only points to it. An "
           "agent's figure it places in the mathematician's last view, cuts into short strokes and gives a `diagram` row of its own. The page's timeline, its "
           "whole history, is a pure function of the log.")], fill="#f5f7fa", wrap=122)
box(X[3], TY, BW, TH, "Speech to text", "server/speech.py · the talk button's recording, kept beside the page's log",
    [("p", "Transcribed through the metering proxy (with consent to speech), else by Whisper on a machine the mathematician controls, where one is configured. The text becomes a `say` to the Chair.")], fill="#f5f7fa")
box(X[4], TY, BW, TH, "Metering proxy :8402", "proxy/ · where the workspace runs · every model call of every agent",
    [("p", "One daily limit over all agents. Holds all agent work once they spent a set share of it since the mathematician last acted, "
           "until continue or cancel all. Outside models only with consent.")], fill="#f5f7fa")
arrow([(X[0] + BW + 4, TY + 56), (X[1] - 4, TY + 56)], GREY)
label(X[0] + BW + 55, TY + 28, ["ink, lasso, taps,", "signature →"], GREY, "middle", 10.5)
arrow([(X[1] - 4, TY + 110), (X[0] + BW + 4, TY + 110)], GREY)
label(X[0] + BW + 55, TY + 130, ["← margin: claims,", "marks, regions"], GREY, "middle", 10.5)
arrow([(X[1] + 714, TY + 56), (X[3] - 4, TY + 56)], "chair")
label(X[1] + 765, TY + 42, ["V1 recording →"], "chair", "middle", 10.5)
arrow([(X[3] - 4, TY + 110), (X[1] + 714, TY + 110)], "chair")
label(X[1] + 765, TY + 130, ["← V2 text: a say"], "chair", "middle", 10.5)
arrow([(X[3] + BW + 4, TY + 120), (X[4] - 4, TY + 120)], "chair", dashed=True)
label(X[3] + BW + 55, TY + 140, ["if consented"], "chair", "middle", 10.5)

# ---- the driver band ----
DY, DH = 276, 166
A(f'<rect x="{X[0]}" y="{DY}" width="{X[4] + BW - X[0]}" height="{DH}" rx="8" fill="#f3f3f0" stroke="{INK}" stroke-width="1.4"/>')
text(X[0] + 12, DY + 22, "Driver · agents/driver.py", 15, "bold")
text(X[0] + 200, DY + 22, "one process per page, a WebSocket client of the server. Every trigger is its own background job: one job per row and lane, rows worked concurrently (invariant 8); "
                          "each lane has its own progress note.", 11, fill=GREY)
lanes = [("read", "reading", "not a lane: every lasso → Conjecturer, at once: it reads the image of the ink itself"),
         ("lib", "librarian lane", "ONLY on a tap: Literature, on any row (claim, example, question, definition, diagram). Every job ends in a `literature` event"),
         ("gen", "genius lane", "unasked: every new question → answer, at once. Taps: ideas, try harder; redraw on a diagram, by whoever drew it"),
         ("form", "formal lane", "taps on claims, examples, definitions: formalise, prove, Re-formalize; a signature resumes. The Lemma retriever first, a closing attempt after"),
         ("exp", "experimenter lane", "taps on any row: test examples, check my example, more examples"),
         ("crit", "critic lane", "ONLY on a tap: attack, on a claim or an example; its own lane, so it never waits behind ideas"),
         ("chair", "chair lane", "a message or ? in the Chair's panel, typed or spoken; one turn at a time, stopped or joined by a new message. An editing note: its section, at once"),
         ("papers", "papers lane", "a paper attached to the page: parsed in the sandbox, each page's image read by the reader, outlined, identified by code"),
         ("report", "report lane", "the Report button, or the Chair's page.do report: the page written up as a technical report, a PDF with its programs and proofs"),
         ("exer", "exercise lane", "a tap: Check answer, on an exercise of a tutor page; and verify, started by code on each derived result a tutor reply states"),
         ("review", "review lane", "Revise on a page with a change of a signed definition pending: started by code when the review opens, once per opening")]
lw = (X[4] + BW - X[0] - 24 - (len(lanes) - 1) * 10) / len(lanes)
for i, (k, name, trig) in enumerate(lanes):
    lx = X[0] + 12 + i * (lw + 10)
    A(f'<rect x="{lx:.0f}" y="{DY + 34}" width="{lw:.0f}" height="{DH - 44}" rx="6" fill="{LANE[k][1]}" stroke="{LANE[k][0]}" stroke-width="1.2"/>')
    text(lx + 10, DY + 52, name, 12.5, "bold", LANE[k][0])
    para(lx + 10, DY + 68, trig, int((lw - 20) / 5.6), 10.4)
arrow([(X[1] + 355, TY + TH + 4), (X[1] + 355, DY - 4)], GREY, both=True)
label(X[1] + 367, TY + TH + 22, ["every event, both ways; the server starts the driver at the first lasso or tap"], GREY, "start", 10.5)

# ---- the agents ----
R1, R2, AH = 488, 846, 240
box(X[0], R1, BW, AH, "Conjecturer", "the page's Agents model · no reasoning · mark: open only",
    [("p", "Reads a lassoed region from the image of the ink itself, one call; its reading is the record, with no separate recogniser. Sorts what it "
           "finds into claim, definition, example, question, diagram; where the ink is ambiguous it asks (R-29, tap choices)."), ("appends", "reading, claim, question")], chips=[("C", "read")])
box(X[1], R1, BW, AH, "Critic", "the page's Critic model · as verifier: a model of another family, fresh context",
    [("p", "May withhold, never grant. The breakdown of an accepted proof (naming Mathlib's theorem when the retriever closed it); the second readings of a passage: "
           "its sense, and whether the Librarian's typeset restatement is faithful; the Genius: quick check, refutation plan, verification step by step, "
           "now shown what the Librarian found. On an attack tap it tries to break the row as written; reads a Chair reply when asked."), ("appends", "breakdown; reply (attack)")],
    chips=[("F", "form"), ("L", "lib"), ("G", "gen"), ("A", "crit"), ("H", "chair")])
box(X[2], R1, BW, AH, "Genius", "the page's Agents model · reasoning at the page's effort · mark: none, always open",
    [("p", "Answers in natural language: quick (no reasoning, gated in code), then thorough (tools, rounds of verification). What it remembers is looked up by the "
           "Librarian BEFORE the Critic reads; the citations are recorded after the final draft. A step becomes a claim only by an adopt tap; an adopted, "
           "confirmed recollection is `known`. Draws diagrams, asks for plots; tries Lean (lean.try, mathlib.*)."), ("appends", "reply, figure (ink, no mark)")], chips=[("G", "gen")])
A(f'<rect x="{X[3]}" y="{R1}" width="{BW}" height="{AH}" rx="8" fill="#fbfbf8" stroke="{LINE}" stroke-width="1.2"/>')
text(X[3] + 12, R1 + 22, "Marks are computed, never written", 14, "bold")
yy = R1 + 42
for m, s in [("proved / refuted", "the kernel accepted a proof of the signed statement and the certificate check passed; incomplete without the Critic's breakdown."),
             ("known", "a verbatim passage in a local copy (a paper, a reference entry, a zbMATH review, a page's paper identified as published) and the second "
                       "reading agrees; on the row the server wrote, or on an adopted step the Librarian confirmed. From a preprint: dashed."),
             ("open · answered", "open: everything else. answered: an exercise's, proved from the answer, no gap.")]:
    text(X[3] + 12, yy, m, 11, "bold", INK)
    yy = para(X[3] + 12, yy + 13, s, 56, 10.8, GREY, lh=13.4) + 2
box(X[0], R2, BW, AH, "Lemma retriever", "no model of its own (one naming call) · mark: none",
    [("p", "In a formal job, and as a tool of the Genius (R-60). Says what the statement is called, takes Mathlib's own lists of named theorems, the index of the pinned Mathlib, LeanSearch and Loogle: "
           "declarations that exist. After every signature: one compile turn, `exact D1 | … | exact?`; only Lean's \"Try this\" counts, then the certificate check."),
     ("appends", "lemmas; certificate (as the kernel returned it)")], chips=[("F", "form")])
box(X[1], R2, BW, AH, "Formaliser", "the page's Agents model · no reasoning · mark: proved, through the kernel only",
    [("p", "Prose → one Lean statement through Mathlib names (the retriever's candidates in its prompt), compiled with a copy that tries trivial tactics; read-back "
           "from the Lean; the definitions and assumptions before it first. A row and its adopted steps in one call; its hidden steps in another. After the signature, if Mathlib did not close it: proof search in short compile "
           "turns, the first (and after a restart) a briefing that looks names up; a name check by code after each compile."),
     ("appends", "statement, search, certificate")], chips=[("F", "form")])
box(X[2], R2, BW, AH, "Librarian", "the page's Agents model · no reasoning · mark: known only, on a row the server writes",
    [("p", "Never unasked. Names the result, then: the index of named theorems, the page's identified papers, its shelf, the works those papers cite, the zbMATH mirror, "
           "and outside with consent to literature search. The model points, code verifies the quote verbatim; text from a PDF or a review is restated in LaTeX "
           "and the Critic must accept the restatement. A work of before 1950: its scan at the "
           "Internet Archive or by a web search, downloaded when out of copyright."),
     ("appends", "citation, literature, lookup")], chips=[("L", "lib"), ("G", "gen"), ("F", "form")])
box(X[3], R2, BW, AH, "Experimenter", "the page's Agents model · no reasoning · mark: none",
    [("p", "Programs in the sandbox, in short turns; the page's text is composed in code from the program's last JSON line. "
           "A reported counterexample counts only after a second program, in a fresh context, evaluated the statement at it. Plots with stevindraw; redraws its own."), ("appends", "evidence, figure (never a mark)")],
    chips=[("E", "exp"), ("G", "gen"), ("A", "crit")])
box(X[4], R1, BW, AH, "Chair", "the model set in the page's settings · mark: none, it changes no mark",
    [("p", "The page's conversation, one turn at a time. Given the timeline (the whole history), the rows, the thread and how the workspace works. "
           "Asked to do something, works it as a task: tools write rows, ask, hint, start jobs as a tap of its own, and it follows up when they have ended, never waiting. "
           "Offers and the rest are taps. Streams with live counts and steps; Stop ends a task and its jobs."),
     ("appends", "chair (reply), its rows, its taps, sections")], chips=[("H", "chair")])
box(X[4], R2, BW, 150, "Page tools", "agents/tools.py · page.get, .search, .proof, more, grep; paper.search, paper.get",
    [("p", "Every agent pulls the rows and the page's papers it needs instead of being fed them (papers in a pool of their own). A long reply is kept "
           "whole in the page's log and read cut, the cut naming a handle for more and grep. Every job leaves a `told` record.")], fill="#f5f7fa")

GY = R1 + AH
# Genius <-> Critic
arrow([(X[2] - 4, R1 + 80), (X[1] + BW + 4, R1 + 80)], "gen")
label(X[1] + BW + 55, R1 + 44, ["G2 · G5 · G7", "check, plan, verify"], "gen", "middle", 10.5)
arrow([(X[1] + BW + 4, R1 + 136), (X[2] - 4, R1 + 136)], "gen", dashed=True)
label(X[1] + BW + 55, R1 + 158, ["objections →", "G8 revise"], "gen", "middle", 10.5)
# Formal lane -> Critic (F7)
arrow([(X[1] + 100, R2 - 4), (X[1] + 100, GY + 4)], "form")
label(X[1] + 88, GY + 46, ["F7 breakdown of the", "accepted proof"], "form", "end", 10.5)
# Librarian -> Critic (L4)
arrow([(X[2] + 40, R2 - 4), (X[1] + 262, GY + 4)], "lib")
label(X[1] + 250, GY + 92, ["L4 second readings:", "the sense, the restatement"], "lib", "start", 10.5)
# Genius -> Librarian (G3, G4)
arrow([(X[2] + 170, GY + 4), (X[2] + 170, R2 - 4)], "gen")
label(X[2] + 180, GY + 40, ["G4 confirm what it", "remembers · G3 tools"], "gen", "start", 10.5)
# Genius -> Experimenter (G3, G6)
arrow([(X[2] + 285, GY + 4), (X[3] + 30, R2 - 4)], "gen")
label(X[3] - 10, GY + 94, ["G3 run a program", "G6 test the answer"], "gen", "start", 10.5)
# Retriever -> Formaliser (F1, F5)
arrow([(X[0] + BW + 4, R2 + 78), (X[1] - 4, R2 + 78)], "form")
label(X[0] + BW + 55, R2 + 42, ["F1 candidates", "for the statement"], "form", "middle", 10.5)
arrow([(X[0] + BW + 4, R2 + 140), (X[1] - 4, R2 + 140)], "form", dashed=True)
label(X[0] + BW + 55, R2 + 162, ["F5 if not closed:", "lemmas that exist"], "form", "middle", 10.5)
# Experimenter self-loop (E2)
ex, ey = X[3] + BW, R2 + 70
A(f'<path d="M{ex + 2},{ey} C{ex + 62},{ey - 10} {ex + 62},{ey + 70} {ex + 5},{ey + 60}" fill="none" stroke="{LANE["exp"][0]}" stroke-width="1.8" marker-end="url(#a-exp)"/>')
label(ex + 50, ey + 96, ["E2 re-check a", "counterexample"], "exp", "middle", 10.5)

# Chair -> page tools (H1), -> the other lanes (H2), -> Critic on request (H4)
arrow([(X[4] + 150, R1 + AH + 4), (X[4] + 150, R2 - 4)], "chair")
label(X[4] + 160, R1 + AH + 40, ["H1 the rows it needs,", "the timeline"], "chair", "start", 10.5)
arrow([(X[4] + 230, R1 - 4), (X[4] + 230, R1 - 40), (X[4] - 120, R1 - 40), (X[4] - 120, DY + DH + 4)], "chair")
label(X[4] - 108, R1 - 44, ["H2 starts jobs in the other lanes, as a tap of its own; follows up when they end"], "chair", "start", 10.5)
arrow([(X[4] + 40, R1 - 4), (X[4] + 40, R1 - 14), (X[1] + 200, R1 - 14), (X[1] + 200, R1 - 4)], "chair", dashed=True)
label(X[2] + 150, R1 - 10, ["H4 on request (the Critic button): the Critic reads a reply, another family"], "chair", "middle", 10.5)

# ---- services: on the workspace's machine, then on a machine of its own with the memory and a GPU ----
SY, SH = 1146, 104
text(X[0], SY - 46, "where the workspace runs", 12.5, "bold", GREY)
box(X[0], SY, BW, SH, "Mathlib index", "kernel/mathlib_index.py · 451 000 declarations",
    [("p", "From the compiler's files and Lean's own list of what exists (add_comm is generated, not written); Mathlib's lists of named theorems joined.")], fill="#f5f7fa")
box(X[1], SY, BW, SH, "Kernel service :8600", "Lean 4 + Mathlib pinned · confined",
    [("p", "/compile · /challenges, write-once · /certify. Where it runs is configuration and consent; each certificate names the environment that graded it.")], fill="#f5f7fa")
box(X[2], SY, BW, SH, "Named theorems · the shelf", "corpus/names.py (ProofWiki, 27 000 entries) · corpus/index",
    [("p", "An entry, a paper, a stored review: local copies a passage is verified against.")], fill="#f5f7fa")
box(X[3], SY, BW, SH, "Sandbox service :8610", "systemd slice, namespaces, landrun · no network",
    [("p", "Runs every program a model wrote; parses each fetched PDF.")], fill="#f5f7fa")
arrow([(X[0] + 150, R2 + AH + 4), (X[0] + 150, SY - 4)], "form")
label(X[0] + 160, R2 + AH + 34, ["names that exist"], "form", "start", 10.5)
arrow([(X[1] + 150, R2 + AH + 4), (X[1] + 150, SY - 4)], "form")
label(X[1] + 160, R2 + AH + 26, ["F2 statement + trivial copy · F4 the", "closing turn · F6 search turns, certify"], "form", "start", 10.5)
arrow([(X[2] + 110, R2 + AH + 4), (X[2] + 110, SY - 4)], "lib")
label(X[2] + 100, R2 + AH + 34, ["L2 names, shelf"], "lib", "end", 10.5)
arrow([(X[3] + 150, R2 + AH + 4), (X[3] + 150, SY - 4)], "exp")
label(X[3] + 160, R2 + AH + 26, ["E1 program →", "← last line: JSON"], "exp", "start", 10.5)

BY, BH = 1318, 104
text(X[0] + 78, BY - 22, "on a machine the mathematician controls", 12.5, "bold", LANE["box"][0])
box(X[0], BY, BW, BH, "Loogle", "over the very Mathlib the kernel checks against · confined",
    [("p", "Full patterns, the page's formulas included: the service is the mathematician's own. Another revision is refused.")], fill=LANE["box"][1], stroke=LANE["box"][0])
box(X[1], BY, BW, BH, "LeanSearch", "by an English sentence · Qwen3-Embedding-8B · confined",
    [("p", "Published descriptions reused, the workspace's own for what is newer; each says which, so all can be redone.")], fill=LANE["box"][1], stroke=LANE["box"][0])
box(X[2], BY, BW, BH, "zbMATH Open mirror", "4.07 M publications · 1.24 M with review text · confined",
    [("p", "The published dump, indexed there: no request leaves per search. A review comes to the workspace as a local copy.")], fill=LANE["box"][1], stroke=LANE["box"][0])
box(X[3], BY, BW, BH, "Egress gateway :8404 → outside", "arXiv · zbMATH API · Crossref · Internet Archive · web · Zenodo",
    [("p", "Only with consent. Typed routes, keywords only. Retry-After, breaker, cache, daily cap. Every request on the page.")], fill="#f5f7fa")
arrow([(X[0] + 60, SY + SH + 4), (X[0] + 60, BY - 4)], "form", dashed=True)
arrow([(X[0] + 270, SY + SH + 4), (X[0] + 270, SY + SH + 14), (X[1] + 60, SY + SH + 14), (X[1] + 60, BY - 4)], "form", dashed=True)
label(X[1] + 70, SY + SH + 26, ["F1 by the claim's own English"], "form", "start", 10.5)
arrow([(X[2] + 60, SY + SH + 4), (X[2] + 60, BY - 4)], "lib", dashed=True)
label(X[2] + 70, SY + SH + 26, ["L3 by the claim's words"], "lib", "start", 10.5)
gx = X[2] + BW + 55
arrow([(X[2] + BW - 16, R2 + AH + 4), (X[2] + BW - 16, R2 + AH + 22), (gx, R2 + AH + 22), (gx, BY + 52), (X[3] - 4, BY + 52)], "lib", dashed=True)
label(gx + 8, SY + SH + 26, ["lookup, with consent"], "lib", "start", 10.5)

# ---- the numbered messages ----
LY = BY + BH + 40
text(X[0], LY, "The messages, by lane", 15, "bold")
cols = [("read", "Reading", ["C1  a lasso: the server cuts the ink out as an image → the Conjecturer, at once",
                             "C2  Conjecturer reads the image → reading, the record; claims by kind; an ambiguity becomes a tap question"]),
        ("lib", "Librarian lane · a Literature tap", ["L1  what is this called? the model only names",
                                   "L2  the named theorems, the page's identified papers, the shelf, then the works those papers cite",
                                   "L3  the zbMATH mirror, then outside with consent",
                                   "L4  the model points, code verifies verbatim; the Critic reads the sense, and the restatement where there is one",
                                   "L5  citation → the SERVER writes a known row of its own; the tapped row points to it",
                                   "L6  literature: where it looked, what it found; always"]),
        ("gen", "Genius lane", ["G1  quick: one call without reasoning, gated in code", "G2  Critic's quick check; only “agree” shows it, with Try harder",
                                "G3  thorough: generate, with tools (Librarian, Experimenter)", "G4  Librarian confirms what it remembers, beside G5 and G6",
                                "G5  Critic plans a refutation · G6  Experimenter runs it", "G7  Critic verifies step by step, shown what was found · G8  revise",
                                "G9  reply, then the citations with the final step numbers",
                                "adopt tap → the server writes the claim; a confirmed recollection is known"]),
        ("form", "Formal lane", ["F0  Formalise on a row: its adopted steps of the selected answer stated with it in one call; each signed in its own detail",
                                 "F1  Lemma retriever: candidates that exist (names, index, LeanSearch, Loogle) → lemmas", "F2  the theorem with the page's definition rows (namespace Page), trivial copy compiled → statement; a new notion → a definition row",
                                 "F2′  a definition row: its Lean under the name its words define → statement; the Critic looks for it under another name",
                                 "F3  the mathematician signs → the server freezes the challenge", "F4  the closing turn: is it already in Mathlib? → certificate",
                                 "F5  if not: the candidates go to the search · F6  short compile turns, certificate check; a file with sorry compiled, never certified, its complete helpers cached",
                                 "F6′  a plan's steps not yet closed as stubs → conditional; put together and certified once they have closed",
                                 "F7  Critic writes the breakdown → proved is complete",
                                 "F8  Prove with hidden steps: the plan as one file → conditional; each step attacked, searched, planned",
                                 "F9  a step false → its siblings stopped, Ideas again; open leaves → a residue row",
                                 "F10  cheaper prover: first rounds, then sheet and toolkit",
                                 "F11  the forecast; coverage lookup"]),
        ("exp", "Experimenter lane", ["E1  the mathematician's own examples first, then a search for a counterexample",
                                      "E2  a reported counterexample goes to a second program; unconfirmed → inconclusive",
                                      "E3  evidence → small print only"]),
        ("crit", "Critic lane · an attack tap", ["A1  Critic (another family): small and extreme cases, a search by program, a missing hypothesis, a reading that fails",
                                                 "A2  a counterexample goes to a second program (as E2); unconfirmed → back once, then not called one",
                                                 "A3  reply (attack): counterexample, hole, or nothing found; a repair to adopt",
                                                 "adopt the witness → formalise → only the kernel makes the row refuted"]),
        ("chair", "Chair lane · a message or ?", ["V1  the talk button: the recording → the server's speech endpoint → V2  its text, a say",
                                                 "H0  a say or ? → one turn: the timeline, the rows, the thread, how the workspace works",
                                                 "H1  page tools as it needs; page.costs: a row's jobs, money and errors; page.python: a program over a read-only copy of the records, in the sandbox on the workspace's machine; lean.try and mathlib.* on the kernel and the index",
                                                 "H2  writes the rows asked for (rows only, nothing on the sheet); starts jobs as a tap of its own: ideas, literature, test examples, attack, formalise",
                                                 "H3  proposes the rest as taps: forget, a row, an order; asked, writes a section (page.section)",
                                                 "H6  an editing note read by the Conjecturer → one call: the section it asks for, its rows set in by code; a row in another section → not applied, why",
                                                 "H4  the Critic button → the Critic reads the reply, another family, fresh context",
                                                 "it follows up when the work it started has ended; no mark",
                                                 "⚡ learn from this → lessons proposed; kept on a tap, searched, given to the agent at fault",
                                                 "H5  tutor page: each stated result a row; remembered → the Librarian, before the Critic reads; derived → verify; an answer typed to it → no verdict, the tap Check this as my answer"]),
        ("report", "Report lane · the Report button", ["R1  the Chair outlines it from the rows as code states them, the history, the conversation; or asks about the story there, and the next message answers",
                                                       "    the margin's sections, when a row stands in one, are its outline: the Chair may not add, drop, reorder or move a row",
                                                       "R2  a section per turn, the facts by macro → the server's gates and a compile; refused → again, ≤ 3, else the section is code's",
                                                       "R3  the Critic (another family) reads the draft, macros as what they say, against the record; objected → revised once, read again; open → a note",
                                                       "R4  the server draws the plots again by their programs, compiles in the sandbox, keeps the bundle; no mark"]),
        ("exer", "Exercise lane · Check answer", ["X1  the exercise stated (Sage or the Formaliser), its notes kept out → statement, frozen, unsigned",
                                                  "X2  the Critic (another family) reads the Lean against its words in place of a signature → check; refused → ends",
                                                  "X3  the Formaliser's prover, given the answer as its notes → certificate",
                                                  "X4  the Critic compares the answer with the proof, told what the exercise asks: gaps, nitpicks, remarks → check; no gap → answered",
                                                  "Hints: the Genius's next nudge → hint, never the solution",
                                                  "verify: a tutor's derived result → X1, X2, then Prove as F4 to F9, the tutor's proof as its notes → proved or refuted, read not signed"]),
        ("review", "Review lane · Revise", ["W1  each changed definition against the signed one, once per pair: Old beside new, rfl by the kernel → equivalence",
                                            "W2  else the Critic (another family): equivalent? its proposition → a search under [review] turns → certificate",
                                            "W3  every row it reaches stated again against the new definitions (code first, else the statement stage) → statement",
                                            "W4  each old proof certified against the new statement → certificate; Accept is the server's, on the kernel's word"])]
cw = (X[4] + BW - X[0] - (len(cols) - 1) * 14) / len(cols)
for i, (k, name, items) in enumerate(cols):
    cx = X[0] + i * (cw + 14)
    A(f'<rect x="{cx:.0f}" y="{LY + 12}" width="{cw:.0f}" height="4" fill="{LANE[k][0]}"/>')
    text(cx, LY + 36, name, 12.5, "bold", LANE[k][0])
    yy = LY + 54
    for it in items:
        lines = textwrap.wrap(it, int(cw / 5.2), subsequent_indent="      ")
        for l in lines:
            A(f'<text x="{cx:.0f}" y="{yy:.0f}" font-size="10.8" fill="{INK}" xml:space="preserve">{esc(l)}</text>')
            yy += 14
        yy += 3
text(X[0], H - 34, "Solid arrow: one agent's job calls another, or a service. Dashed: what comes back, or a path taken only when allowed or available. Letters in a box's corner: the lanes that agent works in.", 11, fill=GREY)
text(X[0], H - 16, "Every agent's model calls go through the metering proxy :8402 (top right: one daily limit, the hold), not drawn. Eight agents, ten lanes and the reading of a region. An LLM may propose; only the kernel may accept.", 11, fill=GREY)
A("</svg>")
open(OUT, "w", encoding="utf-8").write("\n".join(out) + "\n")
print("written", OUT, len("\n".join(out)), "bytes")
