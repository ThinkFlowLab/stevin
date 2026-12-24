"""Append-only page store.

Every page of a board is one JSONL file under ``server/pages/<board>/<page>.jsonl``.
Each line is one event exactly as it arrived over the WebSocket, plus a ``seq``
assigned here. The current state of a page is a fold over its events: strokes
are kept by id, removed by ``erase`` events and brought back by ``restore`` events (undo and
redo are these two events, so the log stays append-only); ``recognition`` events (the recogniser's
text for a set of strokes) are kept while any of their strokes survive; ``lasso``
events become lassoed regions with a lifetime (recognising, conjecturing, done, stale; a ``move`` event drags
a region and its ink); ``forget`` tombstones a claim or a region, and ``order`` is the margin's row order. Claim records are ``claim`` events plus
the agents' ``question``/``answer``, ``statement``, ``signature``, ``search``, ``certificate``, ``breakdown``,
``citation`` and ``evidence`` events (and ``gap``, the Formaliser's word that Mathlib has nothing to state the claim
with), plus the mathematician's ``request`` (a verb tapped on a row); the fold attaches each claim's mark, computed by server/marks.py from those
records, and a ``record`` with what the margin shows behind the mark. No event carries a mark. Ink is append-mostly, so this is also
the shape a CRDT log would take.

Pure Python, no aiohttp import, so it can be tested and reused on its own.
"""

from __future__ import annotations

import bisect
import json
import logging
import os
import re
import time
from pathlib import Path

from stevin_ink.render import point_in_polygon
from stevin_ink.shapes import joined
from server.figures import FIGURE_AUTHORS, FIGURE_KINDS, PALETTE, WEIGHT_MAX, WEIGHT_MIN, stroke_events
from server.figures import loop as figure_loop
from server import typed
from server import typeset
from corpus import reference
from server.marks import (ANSWER_VERBS, lane_of, pending_proofs, proof_ids, REQUEST_VERBS_WORKED, FURTHER_KINDS, STEP_KINDS, STEP_LABELS, Mark, _order, cite_label, fault_of, literature_key, mark_of, not_found_in, provenance, reply_lane, step_citations,
                          tutor_result, read_in_place)
from server import papers as page_papers
from server import page_sources
from server import source_reviews
from server import reports as page_reports
from server import report_rows
from server import sections as page_sections
from server import tutor
from server import defs as page_defs
from server import assumptions as page_assumptions
from server import plans as page_plans
from server import history
from server.paths import inside
from server import review as page_review
from server import fix as page_fix
from kernel import leanid
from agents import research_report
from server.refs import applies_to, paper_refs, parse_ref, refs_of
from server.schema import SCHEMA, external_refusal, field_problem, reserved_author
from server.migrate import CURRENT as FORMAT, FormatError, header as format_header, is_header

log = logging.getLogger(__name__)

EVENT_TYPES = set(SCHEMA)                 # every type is declared once, in server/schema.py (R-238)
# `port` (agents/portable.py): a proved row's accepted proof compiled on the kernel's toolchain of today, when its
# certificate names another (a proof from an older Lean may break every step built on it). Information for reuse only:
# the mark stands on its certificate (invariant 5); a proof that does not compile is never reused, and Prove proves the
# row again
# `forecast` (agents/forecast.py): where a Prove of a plan will most likely end in
# money and time, written by the driver at the plan, at the Prove, after the first rounds, as the tree changes, and at the
# job's end with where it ended; folded onto its answer (`replyId`). Information only: it carries no mark and gates nothing
# `toolkit` (agents/toolkit.py): the capable model's theorems and tactic macros for a plan's cheaper prover
# `select` (server/plans.py): the mathematician selects one of a row's answers as its plan
# `scope` (server/assumptions.py): the mathematician sets an assumption row aside for one claim (`out: true`),
# or takes that back; the claim's next statement is put under the others only
# `withdraw`: the mathematician takes back the unsigned statements written on a row since its signed one
# (`statementIds`, the server's list), as a second tap during the job would have; `undoes` names a withdraw taken back
# `commit`, `tag`, `branch`, `reset` (server/history.py, R-156 to R-159): the page's history in git's words, events
# on top of the append-only log; `review` the reviewed change of a signed definition (server/review.py, R-160)
# `reference` (R-150): the publication a remembered step names, as zbMATH, Crossref or arXiv record it; the fold
# compares it with the step's reference part by part itself (corpus/reference.folded). It exists; it is no passage read.
# `page`, `check`, `hint`, `reveal`, `plan` (server/tutor.py): a tutor page's kind and its link to the page that motivated
# it, the record of a Check answer on an exercise, the Genius's hint on one, the mathematician's tap showing one gap's
# missing step (R-227), and the learning plan on the syllabus row (R-146)
# `report` (server/reports.py): the page written up as a report, a job of the driver on the lane `report`
# `paper` and `paperState` (server/papers.py): a paper attached to the page by the mathematician, and how its
# reading goes; context for the agents, never a mark.
# `lesson` (server/lessons.py): the mathematician's tap keeping a lesson the Chair proposed; the lesson itself
# goes into the installation's store, the tap stays in the page's log as the record of where it came from
# `output`: a tool's reply, a program's output or a proof an agent read, kept whole
# so that `more` and `grep` can read past the cut a model saw (agents/views.py). Its id is its hash (`out-<12 hex>`), so the
# same output is kept once; written by agents only, never folded, left out of the Chair's timeline, and archived with the
# log (R-20).
OUTPUT_KINDS = ("row", "search", "program", "compiler", "python", "proof", "prover", "other", "paper", "source")
# `source`: a file a model sent to lean.try or edited, kept whole once (agents/lean_tools.py)
OUTPUT_CHARS = 16 * 2**20 + 200
# `halt`: the mathematician cancelled all agent work at a hold; written by the server on
# every page with agents, whose driver undoes each running job as a second tap would.
# `stop`: the mathematician stopped the Chair's turn on these messages; a `say` with `stopReason` names the
# stop it explains, and goes to the next turn as context, starting none itself.
# `unforget`: undo of a forgotten row. The log keeps every record behind a
# forgotten row, so the fold honours the last of a row's `forget` and `unforget` and the row comes back with all of them.
# `say` and `chair`: the page's conversation. A `say` is what the
# mathematician typed (or, later, said) to the Chair; a `chair` is the Chair's reply, or the Critic's reading of one
# (`role: "critic"`). Both in the log, so the thread survives a reload, reaches every browser and goes into the archive.
# `text`: what the author typed with the text tool (server/typed.py), laid out by the server in the Hershey
# glyphs and logged with its strokes; the fold unpacks them as it unpacks a placed figure's. The author's ink: no region,
# no row.
# `negation`: the negation of a signed statement, derived in code (server/negation.py) when its proof search
# gets nowhere, frozen as a challenge of its own and searched in parallel; a kernel-accepted proof of it is `refuted`.
# Its own type, so that nothing reading a row's statement ever takes it for one.
# `figure`: a plot or a diagram an agent drew, made ink by the server (server/figures.py): placed in the
# mathematician's last `view`, cut into short strokes, a region of its own and a row of kind `diagram` the server writes.
# `question` and `answer` are the tap choices of R-31. What the Genius writes under a claim of kind "question" is a `reply`.
CLAIM_EVENTS = tuple(n for n, e in SCHEMA.items() if e.row)     # the types that belong to a row (claimId)
# `subgoal` (server/plans.py): a node of the tree of hidden steps under a row, a new event at every change of its
# state; the node's own search, attack and evidence carry `node` and are kept apart (by_type["node"]), not the row's
# `told`: what one job was told and what it pulled, written by the driver at the end of every job, the
# cancelled ones included. Evidence, so no cancel withdraws it, and it ends no lane's note. The prompt itself stays out
# of the margin push and is fetched by a tap (GET …/events/{id}).
TOLD_PROMPT_CHARS = OUTPUT_CHARS        # a prompt whole (R-80), bounded as an output is
# A name a model gives, at most so long: refused when longer, never cut (R-111). A definition's notion, an assumption's
# fixed object.
NAME_MAX = {"defines": 80, "fixes": 40}
# The verbs a margin row may offer; agents/schemas.BUTTONS draws from this set.
# "answer" is not among them: only the request beside a question the Chair wrote carries it (`asked_tap_id`).
REQUEST_VERBS = ("right", "wrong reading", "test examples", "formalise", "prove", "attack", "describe", "more",
                 "compute", "check my example", "more examples", "repairs", "reformalise", "ideas", "try harder", "literature", "research", "redraw",
                 "formalise plan", "check", "hint",      # check, hint: an exercise's
                 "verify")                               # a tutor's derived result proved, started by code (R-153)


def research_problem(ev: dict) -> str | None:
    """A research task's `literature` event (agents/research.py): its record of queries, its report and its verdict."""
    if ev.get("kind") != "research":
        return "literature kind is research or absent"
    if ev.get("verdict") is not None and ev["verdict"] not in RESEARCH_VERDICTS:
        return f"research verdict is one of {RESEARCH_VERDICTS} or null"
    for k, n in (("report", research_report.REPORT_CHARS), ("plan", 4_000), ("question", 2_000)):
        if ev.get(k) is not None and not (isinstance(ev[k], str) and len(ev[k]) <= n):
            return f"research {k} is text of at most {n} characters"
    if ev.get("cut") is not None and not (type(ev["cut"]) is int and ev["cut"] > research_report.REPORT_CHARS):
        return "research cut is the length of the report before it was cut, longer than the store keeps"
    for k, n in (("queries", 300), ("fetches", 200), ("checked", 20)):
        if ev.get(k) is not None and not (isinstance(ev[k], list) and len(ev[k]) <= n and all(isinstance(x, dict) for x in ev[k])):
            return f"research {k} is a list of at most {n} records"
    if not all(isinstance(q.get("query"), str) and len(q["query"]) <= 200 and q.get("outcome") in ("answered", "refused", "failed")
               for q in ev.get("queries") or []):
        return "a research query has its query (at most 200 characters) and its outcome: answered, refused or failed"
    if ev.get("counts") is not None and not (isinstance(ev["counts"], dict) and all(isinstance(v, int) for v in ev["counts"].values())):
        return "research counts are numbers"
    return None


def asked_tap_id(text_id: str) -> str:
    """The id of the request beside a question the Chair wrote as the typed text `text_id`: the server writes it, and the
    Chair knows which job answers its question."""
    return f"rq-{text_id}"


SAY_MAX = 4000                                              # a message to the Chair, typed or spoken
REPLY_MODES = ("answer", "ideas", "attack", "plan")         # plan: a stuck search's skeleton
REPLY_OUTCOMES = ("answered", "unanswered", "ill-posed")
# An attack (the Critic's) ends otherwise: a counterexample a second program confirmed, a hole (a hypothesis the
# statement lacks, an edge case, a reading under which it fails), nothing found, or nothing written.
ATTACK_OUTCOMES = ("counterexample", "hole", "stands", "unanswered")
EVIDENCE_PURPOSES = ("own-example", "examples", "refute", "value", "plot")
EVIDENCE_STATUS = ("agrees", "disagrees", "no counterexample", "counterexample", "value", "inconclusive", "failed")
_ITEM = re.compile(r"^(s[1-9][0-9]?|f[a-z]|answer)$")   # a step or a further idea of a reply, as `adopt` names it; or the answer itself
MARK_KEYS = ("marks", "mark", "smallPrint")
TREE_BEGAN = "conditional: proved from its planner's lemmas, hidden in the tree"     # agents/driver.work_tree's search
# A verb tapped on a lane that is already busy is an undo: the job stops and the row goes back to
# what it was before the tap that started it. The log is never rewritten, so a `cancel` event names the requests it
# withdraws and the fold leaves out what that job's own lane wrote in between. What it may take back is the agent's own
# work and nothing else: a `certificate` and its `breakdown` are the kernel's word, a `citation` is a verified passage,
# a `signature` is the mathematician's, and the server's `search ready` follows a signature, not a tap.
LANES = ("formal", "genius", "experimenter", "librarian", "research", "critic", "chair", "papers", "report", "exercise", "review", "section")   # section: an editing note's section (R-282)   # exercise: Check answer     # papers: a paper's reading
SAY_SOURCES = ("keyboard", "voice", "button")
PROPOSAL_KINDS = ("forget", "row", "ink", "order", "task", "show", "lesson", "tutor", "offer", "research", "answer", "fetch", "review")   # fetch: a URL fetched as a source (R-289); review: a Lean source reviewed (R-290)   # tutor: a tutor page, opened by the tap; answer: the learner's message as their answer to an exercise (R-285)   # what the Chair may propose for the mathematician to tap;
# `ink`: typed ink under a row, a kind older replies in the record carry; the Chair does not propose it and a tap on it is refused (R-104)
# `task` and `show`: an offer started as a task when tapped, the way to a statement to sign          # typed, spoken (its transcript; `condensed` only on older messages), or the ? button's fixed question
CRITIC_VERDICTS = ("agrees", "objects", "unsure")
# formal's reply: a stuck search's plan; a reply is taken back only by its own lane (marks.reply_lane)
# the Formaliser's tasks a `work` event names, and their states (agents/work.py keeps the same lists, R-291)
WORK_TASKS = ("formalise", "closing", "deciding", "page", "computed", "proof", "negation", "plan")     # in the overview's order
# where a compiled proof's certificate check stands: no task of a job, which it outlives, so no Stop ends it (`check_of`)
CHECK_TASK = "certificate"
# the Genius's answer job, stage by stage (agents/work.GENIUS_TASKS, R-294): shown in the order they ran
GENIUS_WORK_TASKS = ("quick", "quick-check", "draft", "lookup", "refute", "test", "reading", "revision")
WORK_STATES = ("waiting", "running", "done", "failed", "stopped")
CANCELS = {"formal": ("statement", "gap", "search", "lemmas", "agreement", "negation", "reply"), "genius": ("reply", "draft", "hint"),
           "exercise": ("statement", "gap", "search", "check"),
           "experimenter": ("evidence",), "librarian": ("lookup", "literature", "reference"), "research": ("literature",),
           "critic": ("reply",), "chair": ("chair",)}
# A page's standing settings, part of its record. `lookups` is withdrawn: whether the Librarian may
# ask outside is the installation's consent to literature search (server/consent.py), and it asks only on a tap; a page's
# old `lookups` events stay in its log and change nothing. `model`, `critic_model`, `effort`: the models this page's agents run on, the Critic's and the rest's, and the
# effort of the agents that reason at length (server/config.role_config says which role takes which). `prover_model`:
# the prover's compile turns and the Experimenter's programs, trial and error against a checker.
# vendor/name as OpenRouter names them, or a bare name as a vLLM server serves one (a restricted zone's model), either
# after an upstream's name and a colon when the model is reached through another upstream than the default
# (`local:Qwen/Qwen3-32B`, proxy/upstreams.py)
MODEL_ID = re.compile(r"^(?:[A-Za-z0-9][A-Za-z0-9._-]*:)?(?:[A-Za-z0-9][A-Za-z0-9._-]*/)?[A-Za-z0-9][A-Za-z0-9._:-]*$")
SETTINGS = {"model": MODEL_ID, "critic_model": MODEL_ID, "prover_model": MODEL_ID, "effort": ("off", "low", "medium", "high")}


def setting_ok(key, value) -> bool:
    allowed = SETTINGS.get(key)
    if allowed is None or not isinstance(value, str):
        return False
    if key == "prover_model" and value == "":          # unset again: the prover runs on the page's `model`
        return True
    return bool(allowed.match(value)) and len(value) <= 100 if isinstance(allowed, re.Pattern) else value in allowed
CONSENT_COMPONENTS = ("models", "speech", "mathlib_search", "literature", "web", "experiments", "kernel", "updates",
                      "telemetry", "mcp", "web_research")   # server/consent.COMPONENTS, and "web", which recorded logs name
# closed: a tree node's (agents/tree.py); compiled: a row's file the kernel compiled clean, its certificate pending (R-272)
SEARCH_STATUS = ("ready", "running", "stopped", "skipped", "conditional", "closed", "compiled")
SHAPE_KINDS = ("line", "arrow", "polyline", "polygon", "circle", "ellipse", "arc")      # client/shapes.js
# Where a Literature tap looked (the summary event `literature`): the index of named theorems, the papers on the
# shelf, the zbMATH mirror, and the outside services of config/egress.toml.
LITERATURE_WHERE = ("names", "shelf", "zbmath", "crossref", "arxiv", "page", "references",     # page, references: a page's papers
                    "theorems", "s2", "web", "fetch")     # a research task's (agents/research.py): its services, and the pages it read
RESEARCH_VERDICTS = ("stated", "related", "not found")
INSTALLS = ("research",)          # an optional part of Stevin a notice may say is not installed
# Where the Lemma retriever got a candidate from (event `lemmas`): Mathlib's own lists of named theorems, its local index of
# the pinned Mathlib, a notion of the statement's audit, `exact?` in a compile turn, and the search services.
LEMMA_SOURCES = ("named", "index", "audit", "exact?", "loogle", "leansearch", "goal")
_DECL = re.compile(r"^[A-Za-z_\u00a0-\uffff][\w.'!?\u00a0-\uffff]*\Z")
_MODULE = re.compile(r"^[A-Z][A-Za-z0-9_]*$")
RECOGNITION_KINDS = ("expression", "group", "diagram")
_NAME = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
CLIENT_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")     # the name a program that is a client gives itself (R-259)


def program_name(name: object, person: str | None = None) -> bool:
    """A name a program may give itself: of CLIENT_NAME's shape, and none of the record's own writers' (R-259)."""
    return isinstance(name, str) and bool(CLIENT_NAME.match(name)) and not reserved_author(name, person)


def valid_name(s: object) -> bool:
    """Board and page names become path components; keep them boring."""
    return isinstance(s, str) and bool(_NAME.match(s)) and s not in (".", "..")


def reading(rec: dict) -> str:
    """What a recognition read, as the record shows it: the writing, then any drawing described on its
    own line (stevin_ink.joined). One lasso may hold both and one prompt returns both (stevin_ink.prompts.UNIFIED), so
    nothing that shows or forwards a recognition may take just one of the two."""
    return joined(rec.get("text"), rec.get("description"))


def _carries_mark(x: object, depth: int = 0) -> str | None:
    if depth > 6:
        return None
    if isinstance(x, dict):
        for k, v in x.items():
            if k in MARK_KEYS:
                return k
            found = _carries_mark(v, depth + 1)
            if found:
                return found
    elif isinstance(x, list):
        for v in x:
            if isinstance(v, (dict, list)):
                found = _carries_mark(v, depth + 1)
                if found:
                    return found
    return None


def latest_lasso(events: list[dict], stroke_ids: list[str]) -> str | None:
    """The latest lasso over exactly these strokes: the region a reading asked for by its strokes reads. A recognition
    names it when it is written, so that the fold never has to find it."""
    ids = set(stroke_ids)
    return next((e["id"] for e in reversed(events) if e.get("type") == "lasso" and set(e.get("strokeIds") or []) == ids), None)


def item_of(reply: dict, item: str) -> dict | None:
    """The step ('s2') or further idea ('fb') of a reply, with its kind; None when there is none."""
    if item == "answer":
        # a question's answer, stated as a claim: the question as read and the short answer, the reply's
        # own words; only of an answered answer to a question
        if reply.get("mode") != "answer" or reply.get("outcome") != "answered":
            return None
        return {"kind": "claim", "text": f"{(reply.get('restated') or '').strip()} Answer: {(reply.get('short') or '').strip()}",
                "label": "derived"}
    if item[:1] == "s":
        steps = reply.get("steps") or []
        i = int(item[1:]) - 1
        return dict(steps[i]) if 0 <= i < len(steps) else None      # a copy: a caller may add to it, never to the event
    further = reply.get("further") or []
    i = ord(item[1:]) - ord("a")
    return further[i] if 0 <= i < len(further) else None


def validate(ev: object) -> str | None:
    """Return a reason the event is malformed, or None if it is acceptable."""
    if not isinstance(ev, dict):
        return "event is not an object"
    t = ev.get("type")
    if t not in EVENT_TYPES:
        return f"unknown type {t!r}"
    try:                                 # JSON has no NaN or Infinity: a page holding one could not be loaded by the browser
        json.dumps(ev, allow_nan=False)
    except ValueError:
        return "an event may not carry NaN or Infinity"
    except TypeError:
        return "an event must be plain JSON"
    if not isinstance(ev.get("id"), str) or not ev["id"]:
        return "missing id"
    if t == "work":                      # the Formaliser's tasks and their states (agents/work.py, R-291)
        tasks = GENIUS_WORK_TASKS if ev.get("author") == "genius" else (*WORK_TASKS, CHECK_TASK)
        if ev.get("task") not in tasks or ev.get("state") not in WORK_STATES:
            return f"work: unknown task or state ({ev.get('task')!r}, {ev.get('state')!r})"
    if t == "stroke":
        pts = ev.get("points")
        if not isinstance(pts, list) or not pts:
            return "stroke without points"
        if not all(isinstance(p, list) and len(p) == 6 for p in pts):
            return "each point must be [x, y, pressure, tiltX, tiltY, dt]"
        if ev.get("colour") is not None and ev["colour"] not in PALETTE:     # the pen has the five colours of the palette
            return f"a stroke's colour must be one of {PALETTE}"
        num = lambda k: isinstance(ev.get(k), (int, float)) and not isinstance(ev.get(k), bool)
        if ev.get("size") is not None and not (num("size") and 0.5 <= ev["size"] <= 40):       # the look it was drawn with
            return "a stroke's size is its width in page px, from 0.5 to 40"
        if ev.get("thinning") is not None and not (num("thinning") and 0 <= ev["thinning"] <= 0.95):
            return "a stroke's thinning is its response to pressure, from 0 to 0.95"
        # a stroke the pen straightened (client/shapes.js): its points are the shape, `shape` its geometry
        # and `drawn` the points as the hand drew them
        if ev.get("shape") is not None:
            sh = ev["shape"]
            if not (isinstance(sh, dict) and sh.get("kind") in SHAPE_KINDS):
                return f"a stroke's shape needs a kind in {SHAPE_KINDS}"
            if len(json.dumps(sh)) > 2000:
                return "a stroke's shape is at most 2000 characters"
            drawn = ev.get("drawn")
            if not (isinstance(drawn, list) and drawn and len(drawn) <= 20000 and all(isinstance(q, list) and len(q) == 6 for q in drawn)):
                return "a straightened stroke keeps what was drawn: drawn, a list of [x, y, pressure, tiltX, tiltY, dt]"
    if t in ("erase", "restore", "lasso", "recognition"):
        ids = ev.get("strokeIds")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            return f"{t} without strokeIds"
    if t == "restore" and not ev.get("strokeIds"):
        return "restore without strokeIds"
    if t == "recognition":
        if not ev.get("strokeIds"):
            return "recognition without strokeIds"
        if ev.get("kind") not in RECOGNITION_KINDS:
            return f"recognition kind must be one of {RECOGNITION_KINDS}"
        if not any(isinstance(ev.get(k), str) for k in ("text", "description", "error")):
            return "recognition needs text, description or error"
    if t == "lasso":
        poly = ev.get("polygon")
        if not isinstance(poly, list) or len(poly) < 3:
            return "lasso polygon needs at least three points"
    if t == "cancel":
        if not isinstance(ev.get("claimId"), str):
            return "cancel needs claimId"
        if ev.get("lane") not in LANES:
            return f"cancel lane must be one of {LANES}"
        if not isinstance(ev.get("requestIds"), list) or not all(isinstance(r, str) for r in ev["requestIds"]):
            return "cancel needs requestIds, a list of request ids"
        if ev.get("since") is not None and not isinstance(ev.get("since"), int):
            return "cancel since must be the wall clock at which the job started"
        if ev.get("job") is not None and not isinstance(ev.get("job"), str):
            return "cancel job names the job whose work it takes back"
    if t == "forget":
        if not any(isinstance(ev.get(k), str) and ev[k] for k in ("claimId", "lassoId", "paperId", "sectionId")):
            return "forget needs claimId, lassoId, paperId or sectionId"
    if t == "paper":
        why = page_papers.validate_paper(ev)
        if why:
            return why
    if t == "paperState":
        why = page_papers.validate_state(ev)
        if why:
            return why
    if t == "source":
        why = page_sources.validate_source(ev)
        if why:
            return why
    if t == "sourceState":
        why = page_sources.validate_state(ev)
        if why:
            return why
    if t == "sourceReview" and (why := source_reviews.validate_review(ev)):
        return why
    if t == "reviewState" and (why := source_reviews.validate_state(ev)):
        return why
    if t == "report":
        why = page_reports.validate(ev)
        if why:
            return why
    for kind, check in (("page", tutor.validate_page), ("check", tutor.validate_check), ("hint", tutor.validate_hint),
                        ("reveal", tutor.validate_reveal), ("plan", tutor.validate_plan),
                        ("say", tutor.validate_say), ("text", tutor.validate_sections), ("claim", tutor.validate_sections),
                        ("text", tutor.validate_result), ("claim", tutor.validate_result)):
        if t == kind and (why := check(ev)):
            return why
    if ev.get("via") == "chair-ask":
        if t != "text" or not isinstance(ev.get("chairId"), str):
            return "an ask is typed text naming the Chair's reply"
        if ev.get("asked") is not None and not (ev["asked"] is True and ev.get("rowKind", "question") == "question"):
            return "asked is true on a question the Chair wrote for the mathematician, or absent"
    elif ev.get("via") == "external":          # a program that is a client (server/external.py, R-259)
        if external_refusal(t) or not (isinstance(ev.get("client"), str) and CLIENT_NAME.match(ev["client"])):
            return "an event of a program is a text, a request, an adopt or an offer, and names the program (client)"
        if not program_name(ev["client"]) or ev.get("author", ev["client"]) != ev["client"]:
            return "a program's event is authored under the program's own name, never under an agent's, the server's or the mathematician's"
    elif ev.get("via") is not None and not (ev["via"] == "chair" and isinstance(ev.get("chairId"), str) and isinstance(ev.get("proposal"), str)):
        return "an event via the Chair names the chair reply and the proposal it takes"
    if t == "withdraw" and not (isinstance(ev.get("claimId"), str) and (ev.get("undoes") is None or isinstance(ev["undoes"], str))
                                 and (ev.get("statementIds") is None or (isinstance(ev["statementIds"], list) and all(isinstance(x, str) for x in ev["statementIds"])))):
        return "a withdraw names its row (the server lists the statements it takes back), or the withdraw it undoes"
    if t == "unforget" and not any(isinstance(ev.get(k), str) and ev[k] for k in ("claimId", "paperId", "sectionId")):
        return "unforget needs the claimId of a forgotten row, the paperId of a forgotten paper or the sectionId of a removed section"
    if t == "section":
        why = page_sections.validate(ev)
        if why:
            return why
    if t == "order":
        rows = ev.get("rows")
        if not isinstance(rows, list) or not all(isinstance(r, str) for r in rows):
            return "order needs rows: [str]"
    if t == "recolour":                  # lassoed ink given another of the palette's colours
        ids = ev.get("strokeIds")
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            return "recolour needs strokeIds"
        if ev.get("colour") not in PALETTE:
            return f"recolour needs a colour in {PALETTE}"
    if t == "move":
        ids = ev.get("strokeIds")
        num = lambda k: isinstance(ev.get(k), (int, float)) and not isinstance(ev.get(k), bool)
        if not isinstance(ev.get("lassoId"), str) or not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            return "move needs lassoId and strokeIds"
        if not (num("dx") and num("dy")):
            return "move needs dx and dy"
        # insert space: one move takes the ink below a line and every region that lies wholly there
        extra = ev.get("lassoIds")
        if extra is not None and not (isinstance(extra, list) and all(isinstance(i, str) for i in extra)):
            return "move lassoIds must list region ids"
    if t == "view":                      # where the mathematician looks, in page px; a figure is placed in the last one
        if not all(isinstance(ev.get(k), (int, float)) and not isinstance(ev.get(k), bool) for k in ("x0", "y0", "x1", "y1")) \
                or not (ev["x1"] > ev["x0"] and ev["y1"] > ev["y0"]):
            return "view needs x0 < x1 and y0 < y1"
    if t == "figure":
        if not isinstance(ev.get("claimId"), str) or not ev["claimId"]:
            return "figure needs the claimId of the row it was drawn for"
        if ev.get("kind") not in FIGURE_KINDS or ev.get("author") not in FIGURE_AUTHORS:
            return f"figure needs a kind in {FIGURE_KINDS} and an author in {FIGURE_AUTHORS}"
        if not isinstance(ev.get("caption"), str) or not ev["caption"].strip() or len(ev["caption"]) > 300:
            return "figure needs a caption of at most 300 characters"
        if ev.get("task") is not None and not isinstance(ev["task"], str):
            return "a figure's task is a string of at most 2000 characters"
        if ev.get("redraw") not in (None, True, False):
            return "a figure's redraw is true or false"
        if "strokes" in ev:                 # placed by the server: what the log holds
            at, sts = ev.get("at"), ev.get("strokes")
            if not isinstance(at, dict) or not all(isinstance(at.get(k), (int, float)) for k in ("x", "y", "w", "h", "scale")):
                return "a placed figure needs at {x, y, w, h, scale}"
            if not isinstance(sts, list) or not sts or not all(
                    isinstance(st, dict) and st.get("colour") in PALETTE and isinstance(st.get("points"), list) and len(st["points"]) >= 2
                    and (st.get("weight") is None or (isinstance(st["weight"], (int, float)) and WEIGHT_MIN <= st["weight"] <= WEIGHT_MAX))
                    and all(isinstance(q, list) and len(q) == 2 for q in st["points"]) for st in sts):
                return f"a placed figure's strokes need a colour in {PALETTE}, at least two [x, y] points and a weight, if any, from {WEIGHT_MIN} to {WEIGHT_MAX}"
        elif not isinstance(ev.get("polylines"), list):
            return "figure needs polylines (an agent's) or strokes (placed by the server)"
    if t == "say":
        if not isinstance(ev.get("text"), str) or not ev["text"].strip() or len(ev["text"]) > SAY_MAX:
            return f"say needs a text of 1 to {SAY_MAX} characters"
        if ev.get("source", "keyboard") not in SAY_SOURCES:
            return f"say source must be one of {SAY_SOURCES}"
        if ev.get("critic") is not None and not (isinstance(ev["critic"], str) and ev["critic"]):
            return "say critic names the chair reply the Critic is to read"
        for k in ("transcript", "condensed"):
            if ev.get(k) is not None and not (isinstance(ev[k], str) and len(ev[k]) <= 8000):
                return f"say {k} must be a string of at most 8000 characters"
        if ev.get("audio") is not None and not (isinstance(ev["audio"], str) and re.fullmatch(r"au-\d+-[0-9a-f]+", ev["audio"])):
            return "say audio names a recording kept beside the page (au-…)"
    if t == "halt" and not (isinstance(ev.get("reason", ""), str) and len(ev.get("reason", "")) <= 200):
        return "halt's reason must be a short string"
    if t == "halt" and ev.get("claimId") is not None and not (isinstance(ev["claimId"], str) and ev["claimId"]):
        return "a halt's claimId names the row whose Stop it is"
    if t in ("say", "chair", "stop") and ev.get("aside") is not None and ev["aside"] is not True:
        return "aside is true (a tutor page's conversation with the Chair beside the lesson, R-284) or absent"
    if t == "stop" and not (isinstance(ev.get("sayIds", []), list) and all(isinstance(i, str) for i in ev.get("sayIds", []))):
        return "stop names the messages whose answer it stops, sayIds"
    if t == "say" and ev.get("stopReason") is not None and not (isinstance(ev["stopReason"], str) and ev["stopReason"]):
        return "a say's stopReason names the stop it explains"
    if t == "chair":
        if not isinstance(ev.get("text"), str):
            return "chair needs a text"
        if ev.get("role", "reply") not in ("reply", "critic", "notice"):
            return "chair role is reply, critic or notice"
        if ev.get("role") == "notice" and not (ev.get("component") in CONSENT_COMPONENTS and ev.get("locked") in (None, True)
                                               or ev.get("install") in INSTALLS and ev.get("component") is None
                                               or isinstance(ev.get("sourceId"), str) and page_sources.ID.match(ev["sourceId"]) and ev.get("component") is None
                                               or isinstance(ev.get("reviewId"), str) and source_reviews.ID.match(ev["reviewId"]) and ev.get("component") is None):
            return "a notice names the component that is off, and locked is true or absent"      # R-107, server/consent.notice
        if not isinstance(ev.get("sayIds", []), list) or not all(isinstance(i, str) for i in ev.get("sayIds", [])):
            return "chair sayIds must list say ids"
        if ev.get("cancelled") is not None and ev["cancelled"] is not True:
            return "a chair event's cancelled is true or absent"
        if ev.get("role") == "critic" and (not isinstance(ev.get("replyTo"), str) or (ev.get("verdict") not in CRITIC_VERDICTS and not ev.get("cancelled"))):
            return f"a critic's chair needs replyTo and a verdict in {CRITIC_VERDICTS}"
        props = ev.get("proposals", [])
        if not isinstance(props, list) or not all(
                isinstance(p, dict) and isinstance(p.get("id"), str) and p.get("kind") in PROPOSAL_KINDS for p in props):
            return f"chair proposals: each with an id and a kind in {PROPOSAL_KINDS}"
        if any(p.get("kind") == "tutor" and not (isinstance(p.get("subject"), str) and 0 < len(p["subject"].strip()) <= tutor.SUBJECT_MAX)
               for p in props):
            return "a tutor proposal names its subject"
        if any(p.get("kind") == "fetch" and not (isinstance(p.get("url"), str) and 0 < len(p["url"]) <= page_sources.URL_MAX
                                                 and isinstance(p.get("what"), str) and len(p["what"]) <= 400) for p in props):
            return "a fetch proposal names its URL and what the tap fetches"
        if any(p.get("kind") == "review" and not source_reviews.proposal_ok(p) for p in props):
            return "a review proposal names the source, the file and the theorem the tap reviews"
        if ev.get("role") == "notice" and ev.get("handoff") is not None and not (isinstance(ev["handoff"], str) and 0 < len(ev["handoff"]) <= 6000):
            return "a notice's handoff is the brief for a coding agent, at most 6000 characters"
        if any(p.get("kind") == "offer" and not (isinstance(p.get("claimId"), str) and isinstance(p.get("statementId"), str)
                                                 and isinstance(p.get("offer"), int)) for p in props):
            return "an offer proposal names the claim, its statement and the offer's number"
        if any(p.get("kind") == "answer" and not (isinstance(p.get("row"), str) and isinstance(p.get("sayId"), str)) for p in props):
            return "an answer proposal names the exercise (row) and the learner's message (sayId)"
        if ev.get("situation") is not None and not (isinstance(ev["situation"], str) and ev["situation"]):
            return "a chair reply's situation names the choice it was asked about"
        if ev.get("opens") is not None and ev["opens"] is not True:
            return "a chair reply's opens is true or absent"
        chk = ev.get("checked")              # the Critic's reading of a tutor reply before it was shown (R-145)
        if chk is not None and not (isinstance(chk, dict) and chk.get("verdict") in CRITIC_VERDICTS and isinstance(chk.get("objections"), list)
                                    and all(isinstance(o, dict) and isinstance(o.get("text"), str) for o in chk["objections"])):
            return f"a chair reply's checked is {{verdict in {CRITIC_VERDICTS}, objections}}"
        steps = ev.get("steps", [])
        if not isinstance(steps, list) or not all(isinstance(x, str) for x in steps):
            return "chair steps: lines of text"
    if t == "text":
        why = typed.invalid(ev, PALETTE)
        if why:
            return why
    if t == "typeset":
        why = typeset.invalid(ev, PALETTE)
        if why:
            return why
    if t == "mask":
        why = typeset.mask_invalid(ev)
        if why:
            return why
    if t == "timing":                    # the client's own clocks, logged for the record; not folded
        num = lambda k: isinstance(ev.get(k), (int, float)) and not isinstance(ev.get(k), bool)
        if ev.get("kind") == "pen":
            if not all(num(k) for k in ("medianMs", "p90Ms", "samples")):
                return "timing pen needs medianMs, p90Ms and samples"
        elif ev.get("kind") == "lasso":
            if not isinstance(ev.get("lassoId"), str) or not num("lassoToRecognitionMs"):
                return "timing lasso needs lassoId and lassoToRecognitionMs"
        else:
            return "timing kind must be pen or lasso"
    if t == "claim":
        # the ink it was read from (R-9); a row the Chair or a program writes, and a row made from one, has none
        if not isinstance(ev.get("strokeIds"), list) or not all(isinstance(i, str) for i in ev["strokeIds"]):
            return "claim without strokeIds (R-9)"
        # a helper claim (R-115) has no words: a lemma of a stuck proof search's skeleton, its Lean only
        helper = isinstance(ev.get("helper"), str) and isinstance(ev.get("lean"), str) and ev["lean"].strip() and ev.get("author") == "server"
        if not isinstance(ev.get("prose"), str) or not (ev["prose"].strip() or helper):
            return "claim without prose"
        if not isinstance(ev.get("short"), str) or not re.match(r"^[a-z][a-z0-9-]{0,30}$", ev["short"]):
            return "claim short must be [a-z][a-z0-9-]*"
        if ev.get("proposedWith") is not None and not isinstance(ev["proposedWith"], str):
            return "proposedWith names the claim a definition was proposed with"
        if ev.get("proposedBy") == "external" and not program_name(ev.get("client")):
            return "a row a program wrote names the program (client), never an agent, the server or the mathematician"
        if ev.get("steps") is not None and not (isinstance(ev["steps"], list) and all(
                isinstance(x, dict) and all(isinstance(x.get(k), str) for k in ("ref", "claimId", "replyId", "item")) for x in ev["steps"])):
            return "a note's steps are the server's binding of its step refs: {ref, claimId, replyId, item}"
    if t in ("claim", "text"):             # what a row names, on the row and on the typed text it is written from
        if ev.get("defines") is not None and not (isinstance(ev["defines"], str) and len(ev["defines"]) <= NAME_MAX["defines"]):
            return "a definition's defines is the name of the notion it defines, as written"
        if ev.get("fixes") is not None and not (isinstance(ev["fixes"], list)
                                                and all(isinstance(f, str) and len(f) <= NAME_MAX["fixes"] for f in ev["fixes"])):
            return "an assumption's fixes lists the objects it fixes, as written"
        if ev.get("about") is not None and not (isinstance(ev["about"], list)
                                                and all(isinstance(a, str) and (parse_ref(a) or page_plans.is_step_ref(a)) for a in ev["about"])):
            return f"{t} about must list row identifiers such as c3 or p1/d1, or a step of an answer such as c1.3"
    if t != "stroke":                       # no event sets a mark, at any depth (R-28, R-41, R-55): marks come from the fold
        k = _carries_mark(ev)
        if k:
            return f"an event may not carry a mark ({k})"
    if t in CLAIM_EVENTS and not isinstance(ev.get("claimId"), str):
        return f"{t} without claimId"
    if t == "progress" and not (isinstance(ev.get("agent"), str) and isinstance(ev.get("text"), str)):
        return "progress needs agent and text"
    if t == "progress" and ev.get("cost") is not None and not (isinstance(ev["cost"], (int, float)) and ev["cost"] >= 0):
        return "a progress note's cost is what its job has spent so far, in dollars"
    if t == "progress" and "error" in ev and not (isinstance(ev["error"], str) and ev["error"].strip() and ev.get("done") is True):
        return "a progress error is a non-empty string on a note that ends its job (done)"
    if t == "agreement" and not (isinstance(ev.get("statementId"), str) and isinstance(ev.get("agree"), bool) and isinstance(ev.get("how"), str)):
        return "agreement needs statementId, agree and how"
    if t == "draft":
        # the Genius's answer before its checks end (R-233): an answer's or ideas' shape, the reply it becomes named
        if ev.get("mode") not in ("answer", "ideas"):
            return "a draft is an answer's or ideas'"
        if ev.get("author") != "genius":
            return "a draft is the Genius's"
        if not isinstance(ev.get("replyId"), str) or not ev["replyId"]:
            return "a draft names the reply that replaces it (replyId)"
        problem = answer_problem(ev, "draft")
        if problem:
            return problem
    if t == "reply":
        if not ev.get("claimId"):
            return "reply without claimId"
        problem = answer_problem(ev, "reply")
        if problem:
            return problem
        objections = ev.get("objections")
        if not isinstance(objections, list) or not all(isinstance(o, dict) and isinstance(o.get("text"), str)
                                                       and o.get("status") in ("open", "resolved") for o in objections):
            return "reply objections need a text and status open or resolved"
        if not isinstance(ev.get("rounds"), int):
            return "reply needs rounds"
        if ev.get("stage") not in (None, "quick", "full"):
            return "reply stage must be quick or full"
        if ev.get("mode") == "attack" and ev.get("witness") is not None and not (isinstance(ev["witness"], dict) and isinstance(ev["witness"].get("text"), str)):
            return "an attack's witness is {text, verdict, why}"
    if t == "evidence":
        if not ev.get("claimId"):
            return "evidence without claimId"
        if ev.get("purpose") not in EVIDENCE_PURPOSES or ev.get("status") not in EVIDENCE_STATUS:
            return f"evidence needs purpose in {EVIDENCE_PURPOSES} and status in {EVIDENCE_STATUS}"
        if not isinstance(ev.get("text"), str) or not ev["text"].strip() or len(ev["text"]) > 160:
            return "evidence needs a text of at most 160 characters"
    if t == "lookup":
        if not (isinstance(ev.get("service"), str) and isinstance(ev.get("query"), str) and len(ev["query"]) <= 200
                and isinstance(ev.get("hits"), list)):
            return "lookup needs service, a query of at most 200 characters and hits"
    if t == "reference":
        if not (isinstance(ev.get("given"), dict) and isinstance(ev.get("exists"), bool) and isinstance(ev.get("queries"), list)
                and (ev.get("record") is None or isinstance(ev.get("record"), dict))):
            return "reference needs given, exists, queries and a record or null"
    if t == "literature":               # what one Literature tap searched and found; every such job ends in one (R-7, R-49)
        searched, found = ev.get("searched"), ev.get("found")
        if not isinstance(ev.get("requestId"), str):
            return "literature needs the requestId of the tap it answers"
        if not isinstance(searched, list) or not all(isinstance(s, dict) and s.get("where") in LITERATURE_WHERE and isinstance(s.get("query"), str)
                                                     and len(s["query"]) <= 200 and isinstance(s.get("hits"), int) and not isinstance(s.get("hits"), bool)
                                                     for s in searched) or len(searched) > 12:
            return f"literature searched needs where in {LITERATURE_WHERE}, a query of at most 200 characters and hits"
        if not isinstance(found, list) or not all(isinstance(i, str) for i in found):
            return "literature found must list citation ids"
        if ev.get("note") is not None and not (isinstance(ev["note"], str) and len(ev["note"]) <= 200):
            return "literature note must be at most 200 characters"
        if ev.get("kind") is not None:
            why = research_problem(ev)
            if why:
                return why
    if t == "lemmas":                   # Mathlib declarations attached to a claim by the Lemma retriever; sets no mark
        cands = ev.get("candidates")
        if not isinstance(cands, list) or len(cands) > 12 or not all(
                isinstance(c, dict) and isinstance(c.get("decl"), str) and _DECL.match(c["decl"]) and c.get("source") in LEMMA_SOURCES
                and isinstance(c.get("statement", ""), str) and isinstance(c.get("doc") or "", str) for c in cands):
            return f"lemmas needs at most 12 candidates, each a declaration name with a source in {LEMMA_SOURCES}"
        closing = ev.get("closing")
        if closing is not None and not (isinstance(closing, dict) and isinstance(closing.get("closed"), bool)):
            return "lemmas closing needs closed: true or false"
    if t == "lesson" and not (ev.get("via") == "chair" and isinstance(ev.get("chairId"), str) and isinstance(ev.get("proposal"), str)):
        return "a lesson is kept by a tap on a Chair's proposal: via chair, its chairId and proposal"
    if t == "output":
        if not (isinstance(ev.get("id"), str) and re.fullmatch(r"out-[0-9a-f]{12}", ev["id"])):
            return "an output's id is out- and 12 hex digits of its hash"
        if ev.get("kind") not in OUTPUT_KINDS or not isinstance(ev.get("text"), str) or len(ev["text"]) > OUTPUT_CHARS:
            return f"an output needs a kind in {OUTPUT_KINDS} and its text, at most {OUTPUT_CHARS} characters"
    if t == "told":
        told, pulled = ev.get("told"), ev.get("pulled")
        if ev.get("lane") not in LANES or not isinstance(ev.get("agent"), str) or not isinstance(ev.get("status"), str):
            return f"told needs a lane in {LANES}, an agent and a status"
        if not isinstance(told, dict) or not all(isinstance(told.get(k), list) and len(told[k]) <= 200 and all(isinstance(x, str) for x in told[k])
                                                  for k in ("index", "definitions", "notes")) or not isinstance(told.get("chars"), int):
            return "told needs index, definitions and notes as lists of identifiers and chars"
        if not isinstance(pulled, list) or not all(isinstance(p, dict) and isinstance(p.get("tool"), str)
                                                   and isinstance(p.get("args"), str) and isinstance(p.get("chars"), int) for p in pulled):
            return "told pulled needs {tool, args (a string), chars} per tool call, every one (R-80)"
        if not isinstance(ev.get("calls"), int) or not isinstance(ev.get("cost"), (int, float)) or not isinstance(ev.get("seconds"), (int, float)):
            return "told needs calls, cost and seconds"
        if ev.get("stopped") is not None and not (isinstance(ev["stopped"], int) and not isinstance(ev["stopped"], bool) and ev["stopped"] >= 0):
            return "told stopped must be a count"
        if ev.get("models") is not None and not (isinstance(ev["models"], str) and len(ev["models"]) <= 300):
            return "told models must be a string of at most 300 characters"
        if not isinstance(ev.get("prompt"), str) or len(ev["prompt"]) > TOLD_PROMPT_CHARS:
            return f"told prompt must be a string of at most {TOLD_PROMPT_CHARS} characters"
        # the first prompt of each later kind of call (a hidden step's prover, not only its coverage lookup)
        ps = ev.get("prompts")
        if ps is not None and not (isinstance(ps, list) and len(ps) <= 3 and all(
                isinstance(x, dict) and isinstance(x.get("tag"), str) and len(x["tag"]) <= 60
                and isinstance(x.get("prompt"), str) and len(x["prompt"]) <= TOLD_PROMPT_CHARS for x in ps)):
            return f"told prompts must be at most 3 of {{tag, prompt}}, each prompt at most {TOLD_PROMPT_CHARS} characters"
        where = ev.get("where")              # invariant 6: where the job's calls went
        if where is not None and not (isinstance(where, list) and len(where) <= 16 and all(
                isinstance(w, dict) and isinstance(w.get("to"), str) and len(w["to"]) <= 120 and isinstance(w.get("controlled"), bool)
                and isinstance(w.get("calls"), int) and w.get("component") in CONSENT_COMPONENTS for w in where)):
            return "told where needs at most 16 of {to, component, controlled, calls}"
        if ev.get("consent") is not None and not (isinstance(ev["consent"], str) and len(ev["consent"]) <= 40):
            return "told consent must be a short string (the consent's time of change)"
        if ev.get("reply") is not None and not (isinstance(ev["reply"], str) and len(ev["reply"]) <= 20000):
            return "told reply (the model's raw reply) must be a string of at most 20000 characters"
    if t == "setting":
        if not setting_ok(ev.get("key"), ev.get("value")):
            return ("setting must be model, critic_model or prover_model (a model id, vendor/name, after its model service's name and a colon "
                    "when it is not the default's) "
                    "or effort (off, low, medium, high)")
    if t == "adopt" and ev.get("via") != "chair":     # a Chair proposal names its reply and proposal instead (checked above)
        if not ev.get("claimId") or not isinstance(ev.get("replyId"), str) or not isinstance(ev.get("item"), str) \
                or not _ITEM.match(ev["item"]):
            return "adopt needs claimId, replyId and item (s<n> or f<letter>)"
    if t == "request":
        if not ev.get("claimId"):
            return "request without claimId"
        if ev.get("stop") is not None and ev["stop"] is not True:
            return "request stop is true or absent"
        if ev.get("cancels") is not None and not (ev.get("stop") is True and isinstance(ev["cancels"], str) and ev["cancels"]):
            return "a request's cancels names the tap a Stop cancels, and only on a Stop"
        # a Stop names the verb of the job it stops, which may be one no tap starts: a question's own answer
        if ev.get("verb") in ANSWER_VERBS and not ev.get("stop"):
            # no button of the page: a question is answered without one, and the server writes this beside the Chair's
            if ev.get("by") != "chair" or not isinstance(ev.get("chairId"), str):
                return "a request to answer stands beside a question the Chair wrote, and names the Chair's reply"
        elif ev.get("verb") not in (REQUEST_VERBS_WORKED if ev.get("stop") else REQUEST_VERBS):
            return f"request verb must be one of {REQUEST_VERBS}"
        # a Stop names only the verb it stops: the reply was named by the tap that started the job
        if ev.get("seen") is not None and not isinstance(ev.get("seen"), dict):
            return "request seen says what the tap saw: {statementId, lanes}"
        if ev.get("verb") == "formalise plan" and not ev.get("stop") and not isinstance(ev.get("replyId"), str):
            return "formalise plan names the reply whose steps are the plan (replyId)"
        if ev.get("question") is not None and not (ev.get("verb") == "research" and isinstance(ev["question"], str)
                                                   and 0 < len(ev["question"]) <= 2000):
            return "a request's question is a Research tap's, at most 2000 characters"
    if t == "question":
        if not isinstance(ev.get("text"), str) or not isinstance(ev.get("options"), list) or len(ev["options"]) < 2:
            return "question needs text and at least two options (R-31)"
    if t == "answer":
        if not isinstance(ev.get("questionId"), str) or not isinstance(ev.get("choice"), int):
            return "answer needs questionId and an integer choice"
    if t in ("commit", "tag", "branch", "reset"):
        why = history.validate(ev)
        if why:
            return why
    if t == "fix":
        why = page_fix.validate(ev)
        if why:
            return why
    if t in ("review", "equivalence"):
        why = page_review.validate(ev)
        if why:
            return why
    if t == "select":
        why = page_plans.validate(ev)
        if why:
            return why
    if t == "forecast":
        if not (ev.get("claimId") and isinstance(ev.get("replyId"), str) and isinstance(ev.get("verdict"), str)
                and isinstance(ev.get("line"), str) and len(ev["line"]) <= 800) or "node" in ev:
            return "forecast needs claimId, replyId, verdict and a line of at most 800 characters, and names no node"
        if ev.get("sign") not in (None, "cross", "warn"):
            return "forecast sign is cross, warn or absent"
    if t == "port":
        if not (ev.get("claimId") and isinstance(ev.get("certificateId"), str) and isinstance(ev.get("toolchain"), str)
                and isinstance(ev.get("compiles"), bool) and isinstance(ev.get("error", ""), str) and len(ev.get("error", "")) <= 2000):
            return "port needs claimId, certificateId, toolchain, compiles (a boolean) and an error of at most 2000 characters"
    if t == "toolkit":
        # no bound on entries (agents/toolkit.py), only its ceiling: a capable model's toolkit may run past 20 000 characters
        # and 16 entries
        if not (ev.get("claimId") and isinstance(ev.get("file"), str) and len(ev["file"]) <= 400_000
                and isinstance(ev.get("entries"), list)
                and all(isinstance(e, dict) and isinstance(e.get("name"), str) for e in ev["entries"])):
            return "toolkit needs claimId, file (at most 400000 characters) and entries with a name"
    if t == "subgoal":
        why = page_plans.validate_subgoal(ev)
        if why:
            return why
    if t == "scope" or (t == "statement" and ev.get("assumption") is True):
        why = page_assumptions.validate(ev)
        if why:
            return why
        if t == "statement" and not _MODULE.match(str(ev.get("name", ""))):
            return "statement name must be a module name"
    if t == "statement" and ev.get("assumption") is True:
        pass                                # checked above (server/assumptions.py)
    elif t == "statement" and ev.get("definition") is True:
        # a definition row's Lean (server/defs.py): its declarations, no theorem, nothing to prove
        if not _MODULE.match(str(ev.get("name", ""))):
            return "statement name must be a module name"
        if not isinstance(ev.get("decl"), str) or not ev["decl"].strip() or not isinstance(ev.get("lean"), str):
            return "a definition's statement needs its declarations (decl) and the file they compiled in (lean)"
        if not page_defs.valid_names(ev.get("decls")) or not ev["decls"]:
            return "a definition's statement lists the names it declares (decls)"
        if not isinstance(ev.get("readback"), str):
            return "statement needs a readback"
        if not isinstance(ev.get("hashes"), dict) or not isinstance(ev.get("uses"), dict):
            return "a definition's statement carries the kernel's hashes and uses of each name"
    elif t == "statement":
        if not _MODULE.match(str(ev.get("name", ""))):
            return "statement name must be a module name"
        if not isinstance(ev.get("lean"), str) or "sorry" not in ev["lean"]:
            return "statement lean must be a theorem with sorry"
        if not isinstance(ev.get("theorem"), str) or not isinstance(ev.get("readback"), str):
            return "statement needs theorem and readback"
        if ev.get("defs") is not None and not (isinstance(ev["defs"], list) and all(
                isinstance(d, dict) and isinstance(d.get("claimId"), str) and isinstance(d.get("statementId"), str) for d in ev["defs"])):
            return "a statement's defs list the definition rows it was assembled from, {claimId, statementId}"
        if ev.get("offers") is not None and not (isinstance(ev["offers"], list) and len(ev["offers"]) <= 8 and all(
                isinstance(o, dict) and isinstance(o.get("name"), str) and isinstance(o.get("decl"), str) and isinstance(o.get("why"), str)
                and isinstance(o.get("hashes"), dict) and isinstance(o.get("replaces"), dict)
                and isinstance(o["replaces"].get("claimId"), str) and isinstance(o["replaces"].get("statementId"), str)
                for o in ev["offers"])):
            return ("a statement's offers are replacements of signed definitions, each {name, decl, why, hashes, replaces: "
                    "{claimId, statementId}} (2026-10-21)")
        if ev.get("assumptions") is not None and not (isinstance(ev["assumptions"], list) and all(
                isinstance(a, dict) and isinstance(a.get("claimId"), str) and isinstance(a.get("statementId"), str) for a in ev["assumptions"])):
            return "a statement's assumptions list the assumption rows it was put under, {claimId, statementId}"
        if ev.get("trivialBy") is not None and ev["trivialBy"] not in ("simp_all", "aesop"):
            return "trivialBy names the tactic that closed the statement from its hypotheses: simp_all or aesop"
        if ev.get("trivial") is not None and not (isinstance(ev["trivial"], dict) and isinstance(ev["trivial"].get("why"), str)):
            return "a trivial statement says why it is trivial: trivial {why} (R-293)"
    if t == "gap":                          # the Formaliser found nothing in Mathlib to state the claim with (R-47)
        if not isinstance(ev.get("claimId"), str) or not isinstance(ev.get("text"), str) or not ev["text"].strip():
            return "gap needs claimId and text"
    if t == "negation" and not (isinstance(ev.get("negationOf"), str) and _MODULE.match(str(ev.get("name", "")))
                                and isinstance(ev.get("lean"), str) and "sorry" in ev["lean"] and isinstance(ev.get("theorem"), str)):
        return "negation needs negationOf, a module name, its theorem and its Lean with sorry"
    if t == "signature" and not (isinstance(ev.get("statementId"), str) and isinstance(ev.get("signer"), str)):
        return "signature needs statementId and signer"
    if t == "search" and ev.get("status") not in SEARCH_STATUS:
        return f"search status must be one of {SEARCH_STATUS}"
    if t == "search" and ev.get("status") == "closed" and not ev.get("node"):
        return "only a node of a tree is closed; a row's search ends in a certificate"
    if t == "search" and ev.get("status") == "compiled" and not (isinstance(ev.get("solution"), str) and isinstance(ev.get("axioms"), list)):
        # what the mark rules read for a tentative proof, and what the certificate check is given (R-272)
        return "a compiled search carries its file (solution) and its axioms"
    if t == "offer" and not (ev.get("via") == "external" and isinstance(ev.get("statementId"), str) and isinstance(ev.get("sha"), str)):
        # the offered text is kept once, as its certificate's solution; an older offer carries it as `lean` (R-262)
        return "an offer is a program's: the hash of the Lean it offers as a proof, and the statement it is offered for"
    if t == "certificate":
        if not isinstance(ev.get("statementId"), str) or not isinstance(ev.get("steps"), list):
            return "certificate needs statementId and steps"
        env = ev.get("env")
        if ev.get("accepted") and not (isinstance(env, dict) and isinstance(env.get("toolchain"), str) and isinstance(env.get("mathlib"), str)):
            # invariant 5: an accepted proof names the environment that graded it, enough to grade it again
            return "an accepted certificate needs env: the toolchain and Mathlib revision that graded it (kernel/env.py)"
    if t == "breakdown" and not (isinstance(ev.get("certificateId"), str) and isinstance(ev.get("text"), str)):
        return "breakdown needs certificateId and text"
    if t == "citation":
        if not isinstance(ev.get("paperId"), str) or not isinstance(ev.get("passage"), str):
            return "citation needs paperId and passage"
        if ev.get("polarity") not in ("states", "negates"):
            return "citation polarity must be states or negates"
        if not isinstance(ev.get("verified"), bool):
            return "citation needs verified (set by the substring check)"
    return field_problem(ev)              # what the declaration says it must carry (server/schema.py)


def _pick(e: dict | None, keys: tuple) -> dict | None:
    return None if e is None else {k: e.get(k) for k in keys}


def _outdated_since(events: list[dict], by_type: dict[str, list[dict]], refs: dict[str, str], forgotten: set[str],
                    claims: list[dict], defs_now: list[str]):
    """outdated(claimId, output, lanes): what changed since `output` (an event of the job) among the definitions its job was
    told, as [{"ref", "why"}], empty when nothing did. The job's `told` is the one with the output's request, else the
    first on those lanes after the output (a statement's job writes its told after it)."""
    id_of_ref = {r: cid for cid, r in refs.items()}
    replaced = {c.get("replaces"): c for c in claims if c.get("replaces")}
    seq_of = {e.get("id"): int(e.get("seq") or 0) for e in events if e.get("type") == "claim"}
    last_forget: dict[str, int] = {}
    replaced_by: dict[str, str] = {}        # a definition forgotten in favour of another row (an accepted change)
    orders: list[int] = []
    for e in events:
        if e.get("type") == "forget" and e.get("claimId"):
            last_forget[e["claimId"]] = int(e.get("seq") or 0)
            if e.get("replacedBy"):
                replaced_by[e["claimId"]] = e["replacedBy"]
            else:
                replaced_by.pop(e["claimId"], None)
        elif e.get("type") == "order":
            orders.append(int(e.get("seq") or 0))
    tolds = by_type.get("told", [])

    def outdated(cid: str, output: dict, lanes: tuple[str, ...]) -> list[dict]:
        at = int(output.get("seq") or 0)
        rid = output.get("requestId")
        told = (next((t for t in tolds if rid and t.get("requestId") == rid and t.get("claimId") == cid), None)
                or next((t for t in tolds if t.get("claimId") == cid and t.get("lane") in lanes and int(t.get("seq") or 0) > at), None))
        defs = list(((told or {}).get("told") or {}).get("definitions") or [])
        gone = []
        uses = {d.get("claimId") for d in output.get("defs") or []}
        for ref in defs:
            did = id_of_ref.get(ref)
            if did in forgotten and last_forget.get(did, 0) > at:
                by = replaced_by.get(did)
                if by and (by == cid or by in uses):
                    # this row is what replaced it, or the output already uses what replaced it: a row is not outdated by
                    # the change that retired a definition in its favour
                    continue
                gone.append({"ref": ref, "why": f"replaced by {refs.get(by, '?')}" if by else "forgotten"})
            elif ref in replaced and seq_of.get(replaced[ref]["id"], 0) > at and replaced[ref]["id"] not in forgotten:
                gone.append({"ref": ref, "why": f"replaced by {refs.get(replaced[ref]['id'], '?')}"})
        # moved: the definitions it was told that still stand, now in another order (a later definition may rest on an earlier)
        kept = [r for r in defs if r in defs_now]
        if any(o > at for o in orders) and kept != [r for r in defs_now if r in kept]:
            gone.append({"ref": ", ".join(kept), "why": "reordered"})
        return gone
    return outdated



def spent_of(tolds: list[dict]) -> dict | None:
    """A row's money from its jobs' `told` records: dollars, calls, jobs, and how many jobs were stopped or failed and how many
    calls a stop cut (agents/told.py counts a stopped call's estimate; older records may undercount)."""
    if not tolds:
        return None
    status = [str(t.get("status") or "") for t in tolds]
    return {"cost": round(sum(float(t.get("cost") or 0) for t in tolds), 4), "calls": sum(int(t.get("calls") or 0) for t in tolds),
            "jobs": len(tolds), "stoppedJobs": sum(1 for s in status if s.startswith("cancelled")),
            "failedJobs": sum(1 for s in status if s.startswith("failed")),
            "stoppedCalls": sum(int(t.get("stopped") or 0) for t in tolds)}

def _version(toolchain: str | None) -> str:
    return str(toolchain or "?").rsplit(":", 1)[-1]


def port_line(claim: dict) -> str | None:
    """The small print of a `proved` or `refuted` row whose accepted proof does not compile on the kernel's toolchain of
    today (agents/portable.py), or None."""
    rec = claim.get("record") or {}
    port, cert = rec.get("port") or {}, rec.get("certificate") or {}
    if port.get("compiles") is not False or "proved" not in (claim.get("marks") or []):
        return None
    return (f"its proof, accepted on {_version(cert.get('toolchain') or port.get('from'))}, does not compile on "
            f"{_version(port.get('toolchain'))}: no job builds on it · Prove proves it again")


ROW_SENSE_READ = "against the row it was found for"


def source_format(c: dict, by_type: dict[str, list[dict]]) -> dict:
    """The format a page's paper was read from, for a passage quoted from it: `{"sourceFormat": "latex"}`, or nothing. A
    passage from LaTeX source (or from a Word file, whose Office Math the parser writes as LaTeX) is LaTeX, and the page
    typesets it; a PDF's text is not, and stays as it stands (client/math.passageEl)."""
    pid = str(c.get("paperId") or "")
    if not pid.startswith("page:"):
        return {}
    fmt = None
    for e in by_type.get("paper", []):
        if e.get("id") == pid[5:]:
            fmt = e.get("format") or fmt
    for e in by_type.get("paperState", []):
        if e.get("paperId") == pid[5:] and e.get("format"):
            fmt = e["format"]
    return {"sourceFormat": fmt} if fmt else {}


EVIDENCE_SHOWN = 5                  # a row's Experimenter results in its record, the latest; the rest by evidence_of


def evidence_view(e: dict) -> dict:
    """One evidence event as a row's record holds it."""
    return {**_pick(e, ("id", "replyId", "requestId", "exampleId", "purpose", "status", "text", "bound", "checked", "counterexample", "value", "notes",
                        "outputId", "withdrawn", "sandbox", "turns", "seconds", "model", "language", "t0", "statementId")),
            # a reported counterexample and what the second program made of it; the programs stay behind the tap
            **({"rechecks": [_pick(r, ("counterexample", "verdict", "why")) for r in e["rechecks"] if isinstance(r, dict)]}
               if isinstance(e.get("rechecks"), list) else {})}


def evidence_of(events: list[dict], claim_id: str) -> list[dict]:
    """Every Experimenter result of a row, oldest first, chosen as the fold chooses the row's (a tree node's own and a
    cancelled job's left out): what page.get reads when the record holds only the last few (R-111). Pure."""
    gone = withdrawn(events)
    return [evidence_view(e) for e in events if e.get("type") == "evidence" and e.get("claimId") == claim_id
            and not e.get("node") and e.get("id") not in gone]


def work_of(cid: str, by_type: dict[str, list[dict]]) -> list[dict] | None:
    """The Formaliser's tasks on a row, the newest state of each, in the order of the work (R-291): from the row's
    `work` events since its latest formalisation began (a new one starts the overview again), the formalisation with its
    stages in order (`steps`). A task still waiting or
    running when a Stop of the formal lane cancelled its job is "stopped"; when the page's driver ended or fell under it
    (the server's closing note on the lane), "stopped" by that. None when the row has no `work` event (a page
    recorded before them: the margin shows its search's line as before). Pure."""
    evs = [e for e in by_type.get("work", []) if e.get("claimId") == cid and e.get("author") != "genius"
           and e.get("task") != CHECK_TASK]
    if not evs:
        return None
    begun = [i for i, e in enumerate(evs) if e.get("task") == "formalise" and e.get("stage") == "begun"]
    evs = evs[begun[-1]:] if begun else evs
    stops = [c for c in by_type.get("cancel", []) if c.get("claimId") == cid and c.get("lane") == "formal"]
    # the server's note on a lane its driver left open (server/app.py driver_fell): no cancel is written then
    ended = [g for g in by_type.get("progress", []) if g.get("claimId") == cid and g.get("author") == "server" and g.get("done")
             and g.get("error") and g.get("lane") in ("formal", "")]
    order: list[str] = []
    newest: dict[str, dict] = {}
    for e in evs:
        if e.get("task") not in order:
            order.append(e.get("task"))
        newest[e.get("task")] = e
    out = []
    for task in sorted(order, key=lambda t: WORK_TASKS.index(t) if t in WORK_TASKS else len(WORK_TASKS)):
        e = newest[task]
        w = {k: v for k, v in e.items() if k not in ("type", "claimId", "author", "board", "page", "seq", "ts")}
        if w.get("state") in ("waiting", "running"):
            stop = next((c for c in stops if (c.get("job") and c.get("job") == e.get("job"))
                         or (not c.get("job") and int(c.get("t0") or 0) >= int(e.get("t0") or 0))), None)
            fell = next((g for g in ended if int(g.get("t0") or 0) >= int(e.get("t0") or 0)), None)
            if stop is not None:
                w.update(state="stopped", reason="never started: the row was stopped" if e.get("state") == "waiting"
                         else "stopped by the row's Stop", stoppedAt=stop.get("t0"))
            elif fell is not None:
                why = (fell.get("text") or "stopped: the driver ended").removeprefix("stopped: ")
                w.update(state="stopped", reason=f"never started: {why}" if e.get("state") == "waiting" else f"stopped: {why}",
                         stoppedAt=fell.get("t0"))
        if task == "formalise":
            # its stages in order (Sage's, each round's verdict among them), so the margin can say what it did and why
            # it took the rounds it took (R-292)
            w["steps"] = [{"stage": x["stage"], "t0": x.get("t0")} for x in evs
                          if x.get("task") == "formalise" and x.get("stage") and x.get("stage") != "begun"]
        out.append(w)
    return out


def check_of(compiled_id: str | None, by_type: dict[str, list[dict]]) -> dict | None:
    """Where the certificate check of a compiled file stands (R-292): waiting, with the jobs and the checks before it, or
    running, and whether it is the second try. None when nothing was said of it, or when a check of the file has ended or
    the page's driver has fallen since. Pure."""
    said = [e for e in by_type.get("work", []) if e.get("task") == CHECK_TASK and e.get("compiledId") == compiled_id]
    if not said:
        return None
    last = max(said, key=_order)
    ended = [c for c in by_type.get("certificate", []) if c.get("compiledId") == compiled_id]
    fell = [g for g in by_type.get("progress", []) if g.get("claimId") == last.get("claimId") and g.get("author") == "server" and g.get("error")]
    if any(_order(e) > _order(last) for e in (*ended, *fell)):
        return None
    return {k: last[k] for k in ("state", "jobs", "checks", "second") if last.get(k) is not None}


def genius_work_of(cid: str, by_type: dict[str, list[dict]]) -> dict | None:
    """The Genius's newest answer job on a row, stage by stage (R-294): {"reply": the id of the reply it writes, "tasks":
    the newest state of each stage, a round's reading and revision each a line of its own, in the order they began}. A
    stage still running when a Stop of the Genius's lane cancelled the job, or when the page's driver ended under it, is
    "stopped". None when the row has no such event. Pure."""
    evs = [e for e in by_type.get("work", []) if e.get("claimId") == cid and e.get("author") == "genius"]
    if not evs:
        return None
    reply = evs[-1].get("reply")
    evs = [e for e in evs if e.get("reply") == reply]
    t_first = int(evs[0].get("t0") or 0)
    stops = [c for c in by_type.get("cancel", []) if c.get("claimId") == cid and c.get("lane") == "genius" and int(c.get("t0") or 0) >= t_first]
    ended = [g for g in by_type.get("progress", []) if g.get("claimId") == cid and g.get("author") == "server" and g.get("done")
             and g.get("error") and g.get("lane") == "genius" and int(g.get("t0") or 0) >= t_first]
    order: list[tuple] = []
    newest: dict[tuple, dict] = {}
    for e in evs:
        key = (e.get("task"), e.get("round"))
        if key not in newest:
            order.append(key)
        newest[key] = e
    tasks = []
    for key in order:
        e = newest[key]
        w = {k: v for k, v in e.items() if k not in ("type", "claimId", "author", "board", "page", "seq", "ts", "reply")}
        if w.get("state") in ("waiting", "running"):
            if stops:
                w.update(state="stopped", reason="stopped by the row's Stop", stoppedAt=stops[0].get("t0"))
            elif ended:
                w.update(state="stopped", reason=f"stopped: {(ended[0].get('text') or 'the driver ended').removeprefix('stopped: ')}",
                         stoppedAt=ended[0].get("t0"))
        tasks.append(w)
    return {"reply": reply, "tasks": tasks}


def rejection(cert: dict) -> str:
    """Why the certificate check did not accept a file: the checker's classified failure, else its first failed step."""
    message = (cert.get("failure") or {}).get("message")
    step = next((s for s in cert.get("steps") or [] if isinstance(s, dict) and s.get("ok") is False), None)
    where = f"{step.get('name')}: " if step else ""
    return (where + str(message or (step or {}).get("detail") or "no step passed")).strip()[:300]


def record_of(claim: dict, mark: Mark, by_type: dict[str, list[dict]], gone_reports: frozenset[str] | set[str] = frozenset()) -> dict:
    """What the margin shows behind a claim's mark: the latest statement, signature and search,
    the certificate the mark rests on, its breakdown, the verified citations and every request, each
    trimmed to what the browser renders. Pure; the mark itself comes only from mark_of."""
    cid = claim["id"]
    mine = lambda t: [e for e in by_type.get(t, []) if e.get("claimId") == cid and not (t == "statement" and e.get("equivalence"))]
    # a job that left its `told` ended, whatever came of it; one cancelled (a driver stopped mid-job) is taken up again
    ended = {t.get("requestId") for t in mine("told") if t.get("requestId") and t.get("status") != "cancelled"}
    of_step = step_citations(claim, by_type)          # an adopted step: the passages found for it while it was a step of a reply
    statement = mine("statement")[-1] if mine("statement") else None
    gap = mine("gap")[-1] if mine("gap") else None                # the Formaliser's newest "Mathlib lacks …"; readers compare t0 with the statement's
    signature = mine("signature")[-1] if mine("signature") else None
    search = mine("search")[-1] if mine("search") else None
    certs = mine("certificate")
    wanted = (mark.evidence or {}).get("certificateId")
    if (mark.evidence or {}).get("pending"):
        # a tentative proof (R-272): the compiled file the mark rests on stands as the record's certificate, marked
        # pending, so that what reads a proved row's file (a parent's assembly, the page's proved rows, the report) reads it
        certs = [e for e in pending_proofs(cid, by_type) if e.get("id") == wanted]
    cert = next((c for c in certs if c.get("id") == wanted), certs[-1] if certs else None)
    breakdown = next((b for b in reversed(by_type.get("breakdown", [])) if cert and b.get("certificateId") in proof_ids(cert)), None)
    agreements = [a for a in by_type.get("agreement", []) if statement and a.get("statementId") == statement["id"]]
    out = {
        "statement": _pick(statement, ("id", "name", "theorem", "lean", "readback", "audit", "gaps", "agree", "agreeHow", "preambleDecls",
                                       "preambleList", "preambleLean", "pipeline", "rounds", "rater", "fromNote", "version", "temperature", "attempts", "compileSeconds", "model", "t0",
                                       # a definition row's Lean, and a claim's definitions (server/defs.py)
                                       "definition", "decl", "decls", "kinds", "uses", "shadows", "tokens", "defines", "defs", "reach", "proposedWith",
                                       "duplicates", "copiedFrom", "offers", "trivialBy", "offerOf", "why",
                                       # an assumption row's binders, and a claim's assumptions and drift
                                       "assumption", "binders", "vars", "hyps", "assumptions", "drift", "dropped")),
        "gap": _pick(gap, ("id", "text", "version", "temperature", "model", "t0")),
        "signature": _pick(signature, ("id", "statementId", "signer", "t0", "prove", "ts")),
        "search": _pick(search, ("id", "statementId", "status", "turn", "maxTurns", "note", "tokens", "cost", "assumes", "leftOut", "t0")),
        "certificate": (None if cert is None else {**_pick(cert, ("id", "statementId", "seconds", "axioms", "turns", "solution", "oracle", "machine",
                                                                 "assumes", "t0", "fromTree", "conditionalId")),
                                                   # a statement a deciding tactic closed as stated (R-70): which tactic
                                                   **({"decided": cert["decided"]} if cert.get("decided") else {}),
                                                   "toolchain": (cert.get("env") or {}).get("toolchain"),
                                                   # a namespaced file's parts: what a later assembly reuses the proof as
                                                   **({"parts": cert["parts"]} if cert.get("parts") else {}),
                                                   # a proof a program offered (R-262): its offer, whose breakdown the driver writes unasked
                                                   **({"offerId": cert["offerId"]} if cert.get("offerId") else {}),
                                                   # a tentative proof (R-272), and the compiled file a certificate answered
                                                   **{k: cert[k] for k in ("pending", "compiledId", "gaveUp") if cert.get(k)},
                                                   **({"check": now} if cert.get("pending") and (now := check_of(cert.get("id"), by_type)) else {})}),
        # the compiled proofs of the signed statement that the certificate check rejected, oldest first: their Lean is
        # fetched when it is opened (R-272)
        **({"rejectedProofs": rejected} if (rejected := [
            {**_pick(c, ("id", "t0", "seconds")), "why": rejection(c),
             "steps": [_pick(s, ("name", "ok")) for s in c["steps"] if isinstance(s, dict)]}
            for c in mine("certificate") if signature and c.get("statementId") == signature.get("statementId") and c.get("solution")
            and not c.get("accepted") and not c.get("noVerdict") and not c.get("precheck")]) else {}),
        "breakdown": _pick(breakdown, ("id", "text", "helpers", "t0")),
        # the certificate's proof compiled on today's toolchain (agents/portable.py), the newest such check of it
        "port": _pick(next((e for e in reversed(mine("port")) if cert and e.get("certificateId") == cert["id"]), None),
                      ("id", "certificateId", "toolchain", "from", "compiles", "error", "t0")),
        "citations": [{**_pick(c, ("id", "replyId", "requestId", "passage", "locator", "polarity", "paperId", "title", "authors", "year", "venue", "t0", "shelf", "sense",
                                   "identified", "matched", "paperRef",
                                   "restated", "restatedSense", "typeset", "fromCitationId", "sourceKind", "url", "licence")),
                       **source_format(c, by_type),
                       "label": cite_label(c), **({"ofStep": True} if c in of_step else {})}
                      for c in mine("citation") + of_step if c.get("verified") is True],
        # `ended`: its job left a `told`, so a job that ended without a statement is no longer shown at work
        "requests": [{**_pick(r, ("id", "verb", "author", "t0", "replyId")), **({"by": r["by"]} if r.get("by") else {}), **({"question": r["question"]} if r.get("question") else {}), **({"seen": r["seen"]} if r.get("seen") else {}),
                      **({"stop": True} if r.get("stop") is True else {}), **({"cancels": r["cancels"]} if r.get("cancels") else {}),
                      **({"ended": True} if r.get("id") in ended else {})} for r in mine("request")],
        # what the Lemma retriever attached: the candidates of the newest event, and the closing attempts by statement
        # what the Formaliser is doing on the row, task by task, kept through a Stop (R-291)
        **({"work": w} if (w := work_of(cid, by_type)) else {}),
        # what the Genius's newest answer job did, stage by stage, kept through a Stop (R-294)
        **({"geniusWork": g} if (g := genius_work_of(cid, by_type)) else {}),
        "lemmas": ({**_pick(mine("lemmas")[-1], ("id", "statementId", "query", "t0")),
                    "candidates": [_pick(c, ("decl", "statement", "doc", "module", "source")) for c in mine("lemmas")[-1].get("candidates") or []],
                    "closings": [{"statementId": l.get("statementId"), **_pick(l["closing"], ("closed", "decl", "seconds", "note")),
                                  **({"deciding": True, "decided": l["closing"].get("decided")} if l.get("query") == "deciding attempt" else {})}
                                 for l in mine("lemmas") if l.get("closing")]} if mine("lemmas") else None),
        "literature": [{**_pick(l, ("id", "requestId", "searched", "found", "note", "t0")),      # a research task's summary too
                        **{k: l[k] for k in ("kind", "verdict", "counts", "cut") if l.get(k) is not None},
                        # its bottom line and sources, taken whole from the report when the row is read: never a stored, cut copy
                        **({"summary": research_report.summary_of(l["report"])} if l.get("kind") == "research" and l.get("report") else {})}
                       # what each Literature tap searched; a research task whose report was forgotten is left out
                       for l in [l for l in mine("literature") if l.get("requestId") not in gone_reports][-3:]],
        "progress": _pick(mark.progress, ("id", "agent", "text", "t0")),
        "notes": [_pick(n, ("id", "agent", "text", "t0", "lane")) for n in mark.notes],       # every lane at work on the claim
        # what the last jobs on this row were told and pulled, in summary; the prompt itself is behind a tap
        "told": [{**_pick(t, ("id", "lane", "verb", "requestId", "agent", "calls", "cost", "seconds", "status", "t0")), **({"models": t["models"]} if t.get("models") else {}),
                  "index": len((t.get("told") or {}).get("index") or []), "definitions": list((t.get("told") or {}).get("definitions") or [])[:12],
                  "notes": list((t.get("told") or {}).get("notes") or [])[:12], "chars": (t.get("told") or {}).get("chars"),
                  # a pull the model read only part of says so: the rest is behind its handle
                  "pulled": [f"{p.get('tool')} {p.get('args')}"[:48] + (f" · cut, {p['read']} of {p['chars']}" if isinstance(p.get("read"), int) and p["read"] < (p.get("chars") or 0) else "")
                             for p in (t.get("pulled") or [])[:8]],
                  # where its calls went (invariant 6): the destinations outside first, those on the author's machines after
                  **({"where": [f"{w.get('to')} ×{w.get('calls')}{'' if w.get('controlled') else ' (outside)'}"[:80]
                                for w in sorted(t["where"], key=lambda w: bool(w.get("controlled")))[:8]]} if t.get("where") else {})}
                 for t in mine("told")[-3:]],
        # what the row has cost, every job of it, stopped and failed ones included; a tree's nodes are inside
        # their row's job (their own `told` is the node's, filed apart), so each dollar is added once
        "spent": spent_of(mine("told")),
        "librarianDone": any(p.get("agent") == "Librarian" and p.get("done") for p in mine("progress")),   # searched, nothing cited
        # the warning sign: a lane whose job ended on a failure in its chain; its time opens the central log
        "fault": _pick(fault_of(cid, by_type), ("id", "agent", "lane", "text", "error", "how", "whyNot", "errorTs", "ts", "seq")),
    }
    # What the Genius, the Experimenter and the Librarian's lookups left, only where there is something: programs and
    # their output stay out (GET …/events/{id} has them), since this record travels with every margin push.
    replies = mine("reply")
    if replies:
        out["replies"] = {}
        for mode in REPLY_MODES:
            of_mode = [r for r in replies if r.get("mode") == mode]
            if of_mode:
                out["replies"][mode] = _reply_view(of_mode[-1], by_type, cid)
        # every answer kept, one selected as the row's plan: an earlier plan was lost to the row's detail
        # (the tree below is put on the record after this block)
        plan_like = page_plans.answers_of(replies)
        if plan_like:
            out["answers"] = [out["replies"][r["mode"]] if r is of_last(replies, r["mode"]) else _reply_view(r, by_type, cid) for r in plan_like]
            out["selected"] = page_plans.selected(plan_like, mine("select"))
    tree = page_plans.tree_view(mine("subgoal"), [e for e in by_type.get("node", []) if e.get("claimId") == cid])
    if tree:
        out["tree"] = tree
        sid = next((e.get("statementId") for e in reversed(mine("subgoal")) if e.get("statementId")), None)
        tk = next((e for e in reversed(mine("toolkit")) if e.get("statementId") == sid), None)
        if tk:                                # the plan's toolkit, its entries without their Lean (GET …/events/{id} has it)
            tree["toolkit"] = {"id": tk["id"], "entries": [{k: e.get(k) for k in ("name", "kind", "use")} for e in tk["entries"]],
                               "dropped": tk.get("dropped") or [], "cost": tk.get("cost")}
        # a hidden step a failure left open is the row's warning sign too, until a tap on the formal lane
        since = max((int(r.get("ts") or 0) for r in mine("request") if lane_of(str(r.get("verb"))) == "formal"), default=0)
        tf = page_plans.tree_fault(tree, since)
        # it stands for the formal job's own: in a tree job that job's faults are its nodes'
        if tf and not (out["fault"] and out["fault"].get("lane") != "formal" and int(out["fault"].get("ts") or 0) > int(tf["ts"] or 0)):
            out["fault"] = tf
    # the Genius's draft, shown unchecked until the reply it names is on the record (R-233): the newest of each mode
    answered = {r.get("id") for r in replies}
    drafts = [d for d in mine("draft") if d.get("replyId") not in answered]
    if drafts:
        out["drafts"] = {d["mode"]: draft_view(d) for d in drafts}
    conds = [e for e in mine("search") if e.get("status") == "conditional"]
    if conds:                                   # the newest conditional proof stands whatever search came after it
        out["conditional"] = _pick(conds[-1], ("id", "statementId", "assumes", "t0"))
    runs = mine("evidence")
    if runs:
        # the last few, as the margin shows them; how many came before, which page.get reads from the log (evidence_of)
        out["evidence"] = [evidence_view(e) for e in runs[-EVIDENCE_SHOWN:]]
        if len(runs) > EVIDENCE_SHOWN:
            out["evidenceEarlier"] = len(runs) - EVIDENCE_SHOWN
    lookups = mine("lookup")
    if lookups:
        out["lookups"] = [{**_pick(l, ("id", "replyId", "step", "service", "query", "fetched", "error", "seconds", "t0")),
                           "hits": len(l.get("hits") or []), "titles": [h.get("title") for h in (l.get("hits") or [])[:3]]}
                          for l in lookups[-8:]]
    if claim.get("proposedBy"):
        out["proposed"] = {"by": claim["proposedBy"], "replyId": claim.get("replyId"), "item": claim.get("item"),
                           **({"client": claim["client"]} if claim.get("client") else {}),     # a program's row (R-259)
                           # a tutor's stated result (R-151): how it stands behind it, and where it is found
                           **({k: claim[k] for k in ("label", "source", "publication") if claim.get(k)} if tutor_result(claim) else {})}
    if claim.get("kind") == "exercise" or tutor_result(claim) == "derived":   # each Check answer, or the reading of a derived result
        # a gap's missing step held back until the mathematician's reveal (R-227): every reader of the record is redacted
        shown = tutor.revealed(mine("reveal"))
        out["checks"] = [tutor.redacted(_pick(c, ("id", "stage", "statementId", "agree", "why", "certificateId", "items", "model", "t0")), shown)
                         for c in mine("check")[-6:]]
    if claim.get("kind") == "exercise":       # the hints given
        out["hints"] = [_pick(h, ("id", "n", "text", "model", "requestId", "t0")) for h in mine("hint")]
    if tutor_result(claim) == "remembered":   # what the Librarian found of the publication it names (R-152), computed here
        refs = [r for r in mine("reference") if not r.get("replyId")]
        if refs:
            f = reference.folded(refs[-1])
            out["reference"] = {"exists": f["exists"], "label": f["label"], "line": f["line"], "differs": f["differs"],
                                "url": (f["record"] or {}).get("url")}
    if out["statement"] is not None:
        out["statement"]["second"] = {"readback": ((statement.get("second") or {}).get("readback") or "")}
        if agreements:                          # the check ran after the statement was written (R-12)
            out["statement"]["agree"], out["statement"]["agreeHow"] = agreements[-1]["agree"], agreements[-1]["how"]
        if statement.get("trivial"):            # the trivial step's statement (R-293); a page without one folds as before
            out["statement"]["trivial"] = statement["trivial"]
    if out["search"] is not None:
        head = (search.get("lastMessage") or "").strip().splitlines()
        out["search"]["lastMessage"] = head[0][:120] if head else ""
    if out["certificate"] is not None:
        out["certificate"]["steps"] = [{"name": st.get("name"), "ok": st.get("ok")} for st in (cert.get("steps") or [])]
    return out


def answer_problem(ev: dict, what: str) -> str | None:
    """What is wrong with the shape a reply and a draft share: mode, outcome, restated, short, the steps, further."""
    outcomes = ATTACK_OUTCOMES if ev.get("mode") == "attack" else REPLY_OUTCOMES
    if ev.get("mode") not in REPLY_MODES or ev.get("outcome") not in outcomes:
        return f"{what} needs mode in {REPLY_MODES} and outcome in {outcomes}"
    if not isinstance(ev.get("restated"), str) or not isinstance(ev.get("short"), str):
        return f"{what} needs restated and short"
    steps, further = ev.get("steps"), ev.get("further")
    plan = ev.get("mode") == "plan"         # a plan's lemmas carry no label; an answer's steps one of the four
    if not isinstance(steps, list) or not all(isinstance(s, dict) and (s.get("label") in STEP_LABELS or plan and "label" not in s)
                                              and isinstance(s.get("text"), str)
                                              and s["text"].strip() and s.get("kind") in STEP_KINDS for s in steps) or len(steps) > 40:
        return f"{what} steps need a label in {STEP_LABELS}, a text and a kind in {STEP_KINDS}"
    if not isinstance(further, list) or not all(isinstance(f, dict) and f.get("kind") in FURTHER_KINDS
                                                and isinstance(f.get("text"), str) and f["text"].strip() for f in further) or len(further) > 26:
        return f"{what} further ideas need a kind in {FURTHER_KINDS} and a text"
    return None


def draft_view(draft: dict) -> dict:
    """A draft as the margin shows it: its answer as written, nothing looked up or read yet, and no tap on it."""
    view = _pick(draft, ("id", "replyId", "mode", "outcome", "restated", "short", "round", "requestId", "seconds", "ts", "t0"))
    view["steps"] = [{"item": f"s{n}", **_pick(s, ("text", "hypotheses", "source")), "label": s.get("label"), "kind": s.get("kind"),
                      **{k: s[k] for k in ("name", "lean", "hard", "hardBy", "title", "uses") if s.get(k)}}
                     for n, s in enumerate(draft.get("steps") or [], 1)]
    view["further"] = [{"item": f"f{chr(ord('a') + k)}", **_pick(f, ("kind", "text"))} for k, f in enumerate(draft.get("further") or [])]
    return view


def of_last(replies: list[dict], mode: str) -> dict | None:
    """The newest reply of a mode."""
    return next((r for r in reversed(replies) if r.get("mode") == mode), None)


def _reply_view(reply: dict, by_type: dict[str, list[dict]], cid: str) -> dict:
    """A reply as the margin shows it: open objections in full, resolved ones counted, each remembered step with the
    passage the Librarian verified for it, and the provenance line computed here (R-58)."""
    mine = lambda t: [e for e in by_type.get(t, []) if e.get("claimId") == cid]
    cites = [c for c in mine("citation") if c.get("replyId") == reply["id"] and c.get("verified") is True]
    refs = [r for r in mine("reference") if r.get("replyId") == reply["id"]]
    view = _pick(reply, ("id", "mode", "stage", "critic", "requestId", "restated", "short", "outcome", "rounds", "note", "spent", "ceilings", "model",
                         "criticModel", "seconds", "t0", "author", "witness", "blames", "statementId", "claimFrom", "suggestions"))
    # asked by the workspace, not by a tap: why, and what failed (new ideas after a tree too big for a residue)
    asked = next((q for q in mine("request") if q.get("id") == reply.get("requestId") and q.get("why")
                  and str(q.get("author") or "").islower()), None)      # an agent's role, never a person's name
    if asked:
        view["asked"] = {"why": str(asked["why"])[:300], **({"failed": [str(x)[:120] for x in asked["failed"][:13]]}
                                                             if isinstance(asked.get("failed"), list) else {})}
    # the Prove forecast of this plan: the last one shown, every one kept on the record
    fcs = [f for f in mine("forecast") if f.get("replyId") == reply["id"]]
    if fcs:
        last = fcs[-1]
        view["forecast"] = {**_pick(last, ("verdict", "sign", "line", "p10", "p50", "p90", "stage", "calibrated", "ts", "ended", "minutes",
                                           "binding", "depends", "proofChance")), "count": len(fcs),
                            "verdicts": [_pick(f, ("stage", "verdict", "sign", "p50", "ts")) for f in fcs][-8:]}
    costly = (fcs[-1].get("costly") if fcs else None) or {}
    view["steps"] = []
    for n, s in enumerate(reply.get("steps") or [], 1):
        step = {"item": f"s{n}", **_pick(s, ("text", "hypotheses", "source")), "label": s.get("label"), "kind": s.get("kind"),
                **{k: s[k] for k in ("name", "lean", "status", "suggestion", "goal", "hard", "hardBy", "title", "uses") if s.get(k)}}      # a plan's lemma; hard and a title; the steps it uses
        c = next((c for c in reversed(cites) if c.get("step") == n), None)
        if c:
            # `sense` travels with it: a passage found under the name the step gave and read differently by the Critic is
            # shown as found, with why it gives no mark (client/reply.js senseNote), and never as silence. The
            # Experimenter's comparison of the two forms comes without its program, which stays out of the push as every
            # program does (GET /api/pages/{b}/{p}/events/{id} has the whole citation).
            same = c.get("sameResult")
            step["citation"] = {**_pick(c, ("id", "passage", "locator", "paperId", "shelf", "sourceKind", "url", "licence", "polarity", "sense",
                                            "identified", "matched", "paperRef")),
                                "label": cite_label(c),
                                **({"sameResult": {k: same.get(k) for k in ("verdict", "why", "turns")}} if isinstance(same, dict) else {})}
        r = next((r for r in reversed(refs) if r.get("step") == n), None)
        if r:
            # the publication, part by part, computed here (corpus/reference.folded); shown beside a passage, or alone as
            # "the reference exists, passage not checked" (R-150)
            f = reference.folded(r)
            rec = f["record"] or {}
            step["reference"] = {"exists": f["exists"], "label": f["label"], "url": rec.get("url"), "completedBy": rec.get("completedBy"),
                                 "differs": [{"part": k, "given": f["elements"][k]["given"], "record": f["elements"][k]["record"]} for k in f["differs"]],
                                 "agrees": [k for k, e in f["elements"].items() if e["status"] == "agrees"],
                                 "unknown": [k for k, e in f["elements"].items() if e["status"] == "not in the record"],
                                 "queries": len(r.get("queries") or []), "note": r.get("note"), "otherTitle": f["otherTitle"]}
        if step["label"] == "remembered" and not c and not (step.get("reference") or {}).get("exists"):
            step["notFound"] = not_found_in(reply.get("stage") == "quick", [r] if r else [])     # where it was looked for
        if isinstance(costly.get(step["item"]), dict):
            step["costly"] = _pick(costly[step["item"]], ("why", "cost", "predicted"))
        view["steps"].append(step)
    view["further"] = [{"item": f"f{chr(ord('a') + k)}", **_pick(f, ("kind", "text"))} for k, f in enumerate(reply.get("further") or [])]
    # a verdict the checks reversed stays readable as withdrawn (R-233): the first unchecked draft that said otherwise
    changed = next((d for d in mine("draft") if d.get("replyId") == reply["id"] and d.get("outcome") != reply.get("outcome")), None)
    if changed:
        view["drafted"] = _pick(changed, ("outcome", "short", "ts"))
    objections = reply.get("objections") or []
    view["objections"] = [_pick(o, ("id", "step", "text", "round")) for o in objections if o.get("status") == "open"]
    view["resolved"] = [_pick(o, ("id", "step", "text", "round")) for o in objections if o.get("status") == "resolved"][:3]
    view["provenance"] = provenance(reply, mine("evidence"), by_type.get("citation", []), mine("lookup"), refs)
    return view


REGION_STATES = ("recognising", "conjecturing", "done", "stale")


SHAPE_POINTS = ("a", "b", "c")          # the shape fields that are one [x, y] point; "v" is a list of them (client/shapes.js)


def shift_shape(shape: dict, dx: float, dy: float) -> dict:
    """A straightened stroke's geometry moved by (dx, dy): its points move, its sizes and angles stay."""
    out = dict(shape)
    for k in SHAPE_POINTS:
        if isinstance(out.get(k), list) and len(out[k]) == 2:
            out[k] = [out[k][0] + dx, out[k][1] + dy]
    if isinstance(out.get("v"), list):
        out["v"] = [[q[0] + dx, q[1] + dy] for q in out["v"]]
    return out


def _shift(ev: dict, dx: float, dy: float) -> dict:
    """A stroke moved by (dx, dy) in page space; a copy, the logged event is never touched. A straightened stroke's
    shape and the points it was drawn with move with it."""
    out = {**ev, "points": [[p[0] + dx, p[1] + dy, *p[2:]] for p in ev["points"]]}
    if ev.get("typeset"):                # a typeset object: its place and the eraser's masks on it
        out = typeset.shifted(out, dx, dy)
    if isinstance(ev.get("shape"), dict):
        out["shape"] = shift_shape(ev["shape"], dx, dy)
    if isinstance(ev.get("drawn"), list):
        out["drawn"] = [[p[0] + dx, p[1] + dy, *p[2:]] for p in ev["drawn"]]
    return out


def _box(points) -> tuple[float, float, float, float]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


# A stroke's box, kept between folds: the stale test asks it of every pen stroke for every region, about 10^5
# times a fold on a full page, and a stroke's points are never changed in place (a move or a recolour makes a copy).
# Keyed by the points' identity, the list itself kept so that the key cannot be reused.
_BOXES: dict[int, tuple[list, tuple]] = {}


def _stroke_box(points: list) -> tuple[float, float, float, float]:
    hit = _BOXES.get(id(points))
    if hit is not None and hit[0] is points:
        return hit[1]
    if len(_BOXES) > 400_000:
        _BOXES.clear()
    box = _box(points)
    _BOXES[id(points)] = (points, box)
    return box


STALE_VERTICES = 64      # the loop, thinned for the stale test: a lasso has hundreds of vertices, a point test is O(n)
STALE_STEP = 4.0         # page px between the stroke points tested; a pen point every px or two adds nothing


def _thin(polygon: list, n: int = STALE_VERTICES) -> list:
    k = max(1, len(polygon) // n)
    return polygon[::k]


def _touches(stroke: dict, box: tuple, loop: list) -> bool:
    """Any point of the stroke inside the region's loop (the rule for a region going stale). The stroke's
    points are sampled every STALE_STEP px and its ends always tested; the loop is thinned."""
    pts = stroke.get("points") or []
    if not pts:
        return False
    sx0, sy0, sx1, sy1 = _stroke_box(pts)
    rx0, ry0, rx1, ry1 = box
    if sx1 < rx0 or sx0 > rx1 or sy1 < ry0 or sy0 > ry1:
        return False
    last = None
    for i, q in enumerate(pts):
        if last is not None and i != len(pts) - 1 and abs(q[0] - last[0]) + abs(q[1] - last[1]) < STALE_STEP:
            continue
        last = q
        if rx0 <= q[0] <= rx1 and ry0 <= q[1] <= ry1 and point_in_polygon(q[0], q[1], loop):
            return True
    return False


def ink_top(claim: dict, strokes: dict[str, dict]) -> float | None:
    """The page-space top of a row's surviving ink (the margin's `top`), None when none of it is on the page."""
    ys = [_stroke_box(pts)[1] for sid in claim.get("strokeIds") or [] if sid in strokes
          for pts in [strokes[sid].get("points") or []] if pts and all(len(p) > 1 for p in pts[:1])]
    return min(ys) if ys else None


def reading_order(claims: list[dict], strokes: dict[str, dict], order: list[str]) -> list[dict]:
    """The rows as the margin shows them (client/margin.js `update`): those in `order` (an `order` event's claim ids)
    first, in that order, then by the top of their ink; a row without ink after every row with it, in log order. On a
    tie in the ink, a definition the statement stage proposed with a claim (`proposedWith`) comes before that claim
    (it is not put above its claim whatever the ink, so the margin follows the same order)."""
    import functools
    rank = {k: i for i, k in enumerate(order)}
    tops = [ink_top(c, strokes) for c in claims]

    def cmp(i: int, j: int) -> int:
        a = (rank.get(claims[i]["id"], len(rank)), tops[i] is None, tops[i] if tops[i] is not None else 0.0)
        b = (rank.get(claims[j]["id"], len(rank)), tops[j] is None, tops[j] if tops[j] is not None else 0.0)
        if a != b:
            return -1 if a < b else 1
        if claims[i].get("proposedWith") == claims[j]["id"]:
            return -1
        if claims[j].get("proposedWith") == claims[i]["id"]:
            return 1
        return i - j
    return [claims[i] for i in sorted(range(len(claims)), key=functools.cmp_to_key(cmp))]


def outdated_mark(claim: dict, by_type: dict[str, list[dict]], definitions: list[dict], gone: dict[str, str | None],
                  refs: dict[str, str], assumptions: list[dict] = ()) -> dict | None:
    """{mark, under: [{ref, why}], statementId, certificateId} when the row's `proved` or `refuted` rests on a signed
    statement assembled from a definition row that is gone (retired by an accepted change, or forgotten) or signed anew
    since; None otherwise. An older statement that lists no definitions is never outdated here (R-106's line covers
    it)."""
    marks = claim.get("marks") or []
    mark = "proved" if "proved" in marks else "refuted" if "refuted" in marks else "answered" if "answered" in marks else None
    if not mark:
        return None
    # the statement it rests on: signed; on a tutor page the one the Critic read in place of a signature, and an
    # answered exercise's, the statement of the proof its mark names (R-265)
    cert_sid = next((e.get("statementId") for e in by_type.get("certificate", [])
                     if e.get("id") == (claim.get("evidence") or {}).get("certificateId")), None) if mark == "answered" else None
    sid = claim.get("signedStatementId") or claim.get("readStatementId") or cert_sid
    st = next((e for e in by_type.get("statement", []) if e.get("id") == sid), None)
    if not st or not (st.get("defs") or st.get("assumptions")):
        return None
    now = {d["claimId"]: d for d in definitions}
    under = page_assumptions.outdated(st, list(assumptions), gone, refs)    # an assumption gone or signed anew
    for d in st.get("defs") or []:
        cid = d.get("claimId")
        if cid in gone:
            by = gone[cid]
            under.append({"ref": refs.get(cid, "?"), "why": f"replaced by {refs.get(by, '?')}" if by else "forgotten since"})
        elif cid in now and (now[cid].get("signed") or {}).get("statementId") not in (None, d.get("statementId")):
            under.append({"ref": refs.get(cid, "?"), "why": "signed anew since"})
    if not under:
        return None
    return {"mark": mark, "under": under, "statementId": sid, "certificateId": (claim.get("evidence") or {}).get("certificateId")}


def _lean_names_of(claim: dict, by_type: dict[str, list[dict]], taken: dict[str, str] | None = None) -> list[str]:
    """A definition row's Lean names: by rule from the names its reading says it defines (`defines`; a row may define
    several notions, `leanid.lean_names`), else from those its newest definition statement says (the Formaliser names
    them for an older row, or an adopted step's).

    Lean's record wins over the rule: a row whose newest definition statement does not declare the
    names the rule gives today keeps the names it was formalised under (a rule changed since, `$\\hat f$` was `hatf`).
    `taken` (name → the notation that owns it, the page's earlier definition rows): a row with no Lean yet whose rule
    name another notation owns takes the superscript's explicit form (`$A^{(M)}$` is `A_sup_M` beside `$A_M$`)."""
    sts = [s for s in by_type.get("statement", []) if s.get("claimId") == claim["id"] and s.get("definition") is True]
    decls = _recorded_decls(claim, by_type)
    if isinstance(claim.get("defines"), str) and claim["defines"].strip():
        names = leanid.lean_names(claim["defines"])
        if decls is not None:
            return names if set(names) <= set(decls) else decls
        mine = _owner(claim)
        if taken and any(taken.get(n, mine) != mine for n in names):
            return leanid.lean_names(claim["defines"], sup="_sup_")
        return names
    for st in reversed(sts):
        if isinstance(st.get("defines"), str) and (ns := leanid.lean_names(st["defines"])):
            return ns
    return []


def _recorded_decls(claim: dict, by_type: dict[str, list[dict]]) -> list[str] | None:
    """The names a definition row's newest definition statement declares, or None when it has no Lean yet."""
    sts = [s for s in by_type.get("statement", []) if s.get("claimId") == claim["id"] and s.get("definition") is True]
    return next((list(s["decls"]) for s in reversed(sts) if isinstance(s.get("decls"), list) and s["decls"]
                 and all(isinstance(n, str) for n in s["decls"])), None)


def _owner(claim: dict) -> str:
    """Who owns a name, for `taken`: the row's notation, or the row itself when it says none (a Chair's row)."""
    return _notation(claim["defines"]) if isinstance(claim.get("defines"), str) and claim["defines"].strip() else f"row:{claim['id']}"


def _notations_of(claim: dict, names: list[str], by_type: dict[str, list[dict]]) -> dict[str, str]:
    """{Lean name: the page's notation for it} of a definition row, for the read-backs and the audit:
    each notation its `defines` names (a row that names none, a Chair's, its newest definition statement's), paired with
    the names the row has (by the rule, the explicit form or as recorded) in order, in dollars where it is TeX (`A_M` is
    $A_M$). A name whose notation is the name itself and no TeX (`$r$` and `r`) is left out: nothing needs saying."""
    d = claim.get("defines")
    if not isinstance(d, str) or not d.strip():
        sts = [s for s in by_type.get("statement", []) if s.get("claimId") == claim["id"] and s.get("definition") is True]
        d = next((s["defines"] for s in reversed(sts) if isinstance(s.get("defines"), str) and s["defines"].strip()), "")
    if not d.strip() or not names:
        return {}
    parts = [x for x, _ in leanid.notations(d)]
    if len(parts) != len(names):
        parts = [d.strip()] if len(names) == 1 else []
    out = {}
    for n, x in zip(names, parts):
        tex = bool(re.search(r"[_^\\{]", x))
        if _notation(x) == n and not tex:
            continue
        out[n] = x if "$" in x or not tex else f"${x}$"
    return out


def _notation(defines: str) -> str:
    """A row's notation up to layout: `$A_M$` and `A_M` are one notation."""
    return re.sub(r"[\s$]", "", defines or "")


def withdrawn(events: list[dict]) -> set[str]:
    """Ids of the events a `cancel` took back: the taps it names, and what the cancelled job itself wrote.

    The window is the job's own life — `since`, the wall clock at which the driver started it — and not the span back to
    the oldest tap it withdraws, which may be half an hour of other work: a wider window would sweep up the server's
    `search ready` written after a signature, and leave the row awaiting a signature it already has.

    Three things are never taken back, whatever the window: an event the server wrote (a signature freezes a statement as
    a kernel challenge, and that is not the agent's doing), a type outside CANCELS for the lane — a certificate, its
    breakdown, a verified citation — and a residue's statement. A Stop writes the residue after its cancel, under the
    stopped job, and the residue's row is never taken back, so neither is the statement code derived for it, nor the
    stopped job's conditional proof that the residue finishes (R-180).
    The log itself is untouched, so a fold repaired here repairs every page."""
    out: set[str] = set()
    undone = {ev["undoes"] for ev in events if ev.get("type") == "withdraw" and ev.get("undoes")}
    for ev in events:                       # a Withdraw in a row's detail, unless ctrl+z took it back
        if ev.get("type") == "withdraw" and not ev.get("undoes") and ev.get("id") not in undone:
            out.update(ev.get("statementIds") or [])
    signed = {e.get("statementId") for e in events if e.get("type") == "signature"}
    # the row and the job of every residue: what a Stop's residue rests on stays with it
    residues = {(e.get("residueOf"), e.get("job")) for e in events if e.get("type") == "statement" and e.get("residue") and e.get("job")}
    for ev in events:
        if ev.get("type") != "cancel":
            continue
        out.update(ev.get("requestIds") or [])
        if isinstance(ev.get("withdraws"), list):       # the job's own work, listed (a migrated older cancel, server/migrate.py)
            listed = set(ev["withdraws"])
            out.update(e["id"] for e in events if e.get("id") in listed and e.get("author") != "server" and e["id"] not in signed)
            continue
        kinds, since = CANCELS.get(ev.get("lane"), ()), ev.get("since")
        if not kinds or (not isinstance(since, int) and not ev.get("job")):
            continue
        for e in events:
            if e.get("type") not in kinds or not e.get("id") or e.get("author") == "server" or e["id"] in signed:
                continue                    # what the mathematician signed is theirs
            if e.get("type") == "statement" and e.get("residue"):
                continue                    # a residue's statement, derived by code: its row stays, so it stays (R-180)
            if e.get("type") == "search" and e.get("status") == "conditional" and (e.get("claimId"), e.get("job")) in residues:
                continue                    # the conditional proof that residue finishes: the row is put together from both
            if e.get("type") == "reply" and reply_lane(e) != ev.get("lane"):
                continue
            # by the job that wrote it; an older log has only the row and the clock
            if (e.get("job") == ev["job"] if ev.get("job") and e.get("job")
                    else e.get("claimId") == ev.get("claimId") and isinstance(since, int) and since <= int(e.get("t0") or 0) <= int(ev.get("t0") or 0)):
                out.add(e["id"])
    return out


def fold(events: list[dict], *, branch: str = "main") -> dict:
    """Current state of a page from its event list, in order (a branch's events, server/history.visible)."""
    # A tombstone is absolute, wherever it stands in the log: the forgotten never come back.
    forgotten_claims: set[str] = set()      # a row's last forget or unforget decides (an unforget is the undo of a forget)
    for e in events:
        if e.get("type") == "forget" and e.get("claimId"):
            forgotten_claims.add(e["claimId"])
        elif e.get("type") == "unforget" and e.get("claimId"):
            forgotten_claims.discard(e["claimId"])
    gone = withdrawn(events)            # and a cancelled job's own work is left out, wherever the cancel stands
    forgotten_lassos = {e["lassoId"] for e in events if e.get("type") == "forget" and e.get("lassoId")}
    strokes: dict[str, dict] = {}
    seen: dict[str, dict] = {}          # every stroke ever logged, so a restore can bring one back
    mask_of: dict[str, str] = {}        # a mask's id: the typeset object it was drawn over (server/typeset.py)
    masks_logged: dict[str, dict] = {}  # a mask's id: the mask as logged, for its restore

    def set_masks(tid: str, ms: list[dict]) -> None:
        """A typeset object's masks, in every copy the fold holds; a move moves them with it (typeset.shifted)."""
        seen[tid] = {**seen[tid], "masks": ms}
        if tid in strokes:
            strokes[tid] = seen[tid]

    def placed_mask(mid: str) -> dict:
        """A mask where its object now lies: it was logged where the object lay then."""
        m, o = masks_logged[mid], seen[mask_of[mid]]
        return {"id": mid, "points": [[o["x"] + q[0], o["y"] + q[1]] for q in m["rel"]], "width": m["width"]}
    recognitions: list[dict] = []
    claims: list[dict] = []
    had_claims: set[str] = set()        # recognitions that ever had a claim, forgotten ones included
    lassos: dict[str, dict] = {}        # every lasso with ink, a region under construction
    texts: dict[str, dict] = {}         # typed text: its source and where it was typed, for the archive and the reading
    order: list[str] = []
    pen_log: list[tuple[int, dict]] = []    # (position in the log, stroke) for the stale test
    by_type: dict[str, list[dict]] = {}
    seq = 0
    for n, ev in enumerate(events):
        seq = max(seq, int(ev.get("seq", 0)))
        t = ev.get("type")
        if ev.get("node") and t != "subgoal":
            # a tree node's own records (its search, its attack, its evidence): the node's, never the row's (agents/tree.py)
            if ev.get("claimId") not in forgotten_claims:
                by_type.setdefault("node", []).append(ev)
        elif (t in CLAIM_EVENTS or t == "answer") and ev.get("claimId") not in forgotten_claims and ev.get("id") not in gone:
            by_type.setdefault(t, []).append(ev)
        elif t in ("paper", "paperState"):     # a page's paper: the format a passage from it was read from (source_format)
            by_type.setdefault(t, []).append(ev)
        # A passage found for a step of a reply also vouches for the claim that step became when it was adopted.
        # It is filed under the question's claimId, and must outlive the question being binned: kept aside, forgetting apart.
        if t == "citation" and ev.get("replyId") and ev.get("step"):
            by_type.setdefault("stepCitation", []).append(ev)
        if t == "claim":
            if ev.get("recognitionId"):
                had_claims.add(ev["recognitionId"])
            if ev.get("figureId"):
                had_claims.add(ev["figureId"])
            if ev["id"] not in forgotten_claims:
                claims.append(ev)
        elif t == "stroke":
            strokes[ev["id"]] = ev
            seen[ev["id"]] = ev
            pen_log.append((n, ev))
        elif t == "erase":
            for sid in ev.get("strokeIds", []):
                if sid in mask_of:          # a stroke of the eraser over a typeset object, taken back
                    set_masks(mask_of[sid], [m for m in seen[mask_of[sid]]["masks"] if m["id"] != sid])
                else:
                    strokes.pop(sid, None)
        elif t == "typeset":                # a typeset object: one stroke of the sheet, its outline as the client laid it out
            st = typeset.stroke_of(ev)
            strokes[ev["id"]] = seen[ev["id"]] = st
            pen_log.append((n, st))
        elif t == "mask":                   # the eraser over a typeset object: what it touched is taken out of the drawing
            tid = ev.get("target")
            if tid in seen and seen[tid].get("typeset") and ev["id"] not in mask_of:
                mask_of[ev["id"]] = tid
                ox, oy = seen[tid]["x"], seen[tid]["y"]
                masks_logged[ev["id"]] = {"id": ev["id"], "rel": [[q[0] - ox, q[1] - oy] for q in ev["points"]], "width": ev["width"]}
                set_masks(tid, seen[tid]["masks"] + [placed_mask(ev["id"])])
        elif t == "figure" and ev.get("strokes") and ev.get("at"):      # an agent's plot or diagram, placed by the server
            ids = []
            for st in stroke_events(ev):
                strokes[st["id"]] = st
                seen[st["id"]] = st
                pen_log.append((n, st))
                ids.append(st["id"])
            lassos[ev["id"]] = {"lassoId": ev["id"], "polygon": figure_loop(ev), "_ids": set(ids), "_since": n,
                                "strokeIds": ids, "seq": ev.get("seq"), "t0": ev.get("t0"), "ts": ev.get("ts"),
                                "author": ev.get("author"), "declared": True, "figure": {"kind": ev.get("kind"), "claimId": ev.get("claimId"),
                                                                             **({"redraw": True} if ev.get("redraw") else {})}}
        elif t == "text" and ev.get("strokes"):     # typed text, laid out by the server: the author's ink
            texts[ev["id"]] = ev
            ids = []
            for st in typed.stroke_events(ev):
                strokes[st["id"]] = st
                seen[st["id"]] = st
                pen_log.append((n, st))
                ids.append(st["id"])
            if (ev.get("via") in ("chair-ask", "external") or ev.get("answers")) and ids:
                # the Chair's typed row, a program's, or the learner's answer put down from the conversation, is a region of its own, read already, so that its ink can be moved: its row is the
                # one the server wrote on it, c-<text id>, as a figure's is; binning the row takes the region and leaves the ink
                pts = [q for st in typed.stroke_events(ev) for q in st["points"]]
                x0, y0 = min(q[0] for q in pts) - 6, min(q[1] for q in pts) - 6
                x1, y1 = max(q[0] for q in pts) + 6, max(q[1] for q in pts) + 6
                lassos[ev["id"]] = {"lassoId": ev["id"], "polygon": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], "_ids": set(ids), "_since": n,
                                    "strokeIds": ids, "seq": ev.get("seq"), "t0": ev.get("t0"), "ts": ev.get("ts"),
                                    "author": ev.get("author"), "declared": True, "typedRow": f"c-{ev['id']}"}
        elif t == "restore":                # undo of an erase (or redo of a stroke)
            for sid in ev.get("strokeIds", []):
                if sid in mask_of:          # a mask brought back where its object now lies
                    tid = mask_of[sid]
                    if not any(m["id"] == sid for m in seen[tid]["masks"]):
                        set_masks(tid, seen[tid]["masks"] + [placed_mask(sid)])
                elif sid in seen and sid not in strokes:
                    strokes[sid] = seen[sid]
        elif t == "lasso":
            ids, poly = ev.get("strokeIds") or [], ev.get("polygon") or []
            if ids and len(poly) >= 3:
                polygon = [[float(q[0]), float(q[1])] for q in poly]
                lassos[ev["id"]] = {"lassoId": ev["id"], "polygon": polygon, "_ids": set(ids), "_since": n,
                                    "strokeIds": list(ids), "seq": ev.get("seq"), "t0": ev.get("t0"), "ts": ev.get("ts"),
                                    "author": ev.get("author"), "declared": bool(ev.get("region"))}
        elif t == "move":                   # a region dragged with its ink
            dx, dy = float(ev.get("dx", 0)), float(ev.get("dy", 0))
            for sid in ev.get("strokeIds", []):
                if sid in seen:
                    moved = _shift(seen[sid], dx, dy)
                    seen[sid] = moved
                    if sid in strokes:
                        strokes[sid] = moved
            for lid in [ev.get("lassoId"), *(ev.get("lassoIds") or [])]:
                reg = lassos.get(lid)
                if reg:
                    reg["polygon"] = [[q[0] + dx, q[1] + dy] for q in reg["polygon"]]
                    reg["_since"] = n            # the stale test starts again where the region now lies
        elif t == "recolour":               # the ink keeps its place and changes colour, in every copy the fold holds
            for sid in ev.get("strokeIds", []):
                if sid in seen:
                    seen[sid] = {**seen[sid], "colour": ev["colour"]}
                    if sid in strokes:
                        strokes[sid] = seen[sid]
        elif t == "recognition":
            recognitions.append(ev)
        elif t == "order":
            order = list(ev.get("rows") or [])
        # timing: logged, not part of the folded state

    # Which lasso each recognition read: the one it names (its writer names it, server/app.py latest_lasso)
    rec_of: dict[str, dict] = {}             # lasso id -> its latest recognition
    lasso_of: dict[str, str] = {}            # recognition id -> lasso id
    for r in recognitions:
        lid = r.get("lassoId")
        if lid:
            lasso_of[r["id"]] = lid
            rec_of[lid] = r
    # a row whose ink is all erased goes with it (R-39); a row that never had ink stands until it is forgotten
    claims = [c for c in claims if not c.get("strokeIds") or any(sid in strokes for sid in c["strokeIds"])]
    dropped: set[str] = set()                # recognitions that go with their region
    regions: list[dict] = []
    # the stale test, once per fold: where each pen stroke was logged and its box
    pen_at = [i for i, _ in pen_log]
    pen_box = [_stroke_box(st.get("points") or [[0, 0]]) for _, st in pen_log]
    for lid, reg in lassos.items():
        rec = rec_of.get(lid)
        live_ink = [sid for sid in reg["strokeIds"] if sid in strokes]
        fig = reg.get("figure")
        # A figure's region is read already: its row is the one the server wrote with it (figureId), and binning that
        # row takes the region and leaves the ink, as binning a lasso's rows does.
        row_of = reg.get("typedRow")
        mine = [c for c in claims if (rec and c.get("recognitionId") == rec["id"]) or (fig and c.get("figureId") == lid)
                or (row_of and c["id"] == row_of)]
        # A lasso logged before regions existed is a region only when claims stand on it: nothing else will
        # ever finish reading it, and an old page must not fill with regions spinning forever.
        if not (reg["declared"] or mine):
            continue
        if lid in forgotten_lassos or not live_ink or (rec and rec["id"] in had_claims and not mine) or (fig and lid in had_claims and not mine) \
                or (row_of and not mine):
            if rec:
                dropped.add(rec["id"])
            continue
        # Stale: a pen stroke logged after the lasso (or after the region's last move) touches the loop and is
        # still on the page; undoing or erasing that stroke makes the region fresh again, redoing it stale again.
        # A stale region cannot be moved, so the loop as it lies now is the one every such stroke met.
        box, loop = _box(reg["polygon"]), _thin(reg["polygon"])
        stale_by = None
        rx0, ry0, rx1, ry1 = box
        for j in range(bisect.bisect_right(pen_at, reg["_since"]), len(pen_log)):     # only strokes logged after the lasso
            sx0, sy0, sx1, sy1 = pen_box[j]
            if sx1 < rx0 or sx0 > rx1 or sy1 < ry0 or sy0 > ry1:                     # nowhere near: most of the page's ink
                continue
            st = pen_log[j][1]
            if st["id"] in strokes and st["id"] not in reg["_ids"] and _touches(st, box, loop):
                stale_by = st["id"]
                break
        ended = [p for p in by_type.get("progress", []) if rec and p.get("done") and p.get("recognitionId") == rec["id"]]
        finished = bool(rec and (rec.get("error") or mine or ended))
        # why the region has no row but itself: the recogniser failed, or the Conjecturer's chain did
        failed_by = ("recogniser" if rec and rec.get("error") else "conjecturer" if ended and ended[-1].get("error") else None)
        failure = rec.get("error") if failed_by == "recogniser" else ended[-1]["error"] if failed_by else None
        state = "stale" if stale_by else "done" if (fig or row_of) and rec is None else "recognising" if rec is None else "done" if finished else "conjecturing"
        regions.append({"lassoId": lid, "polygon": reg["polygon"], "strokeIds": live_ink, "seq": reg["seq"], "t0": reg["t0"],
                        "ts": reg["ts"], "author": reg["author"], "state": state, "staleBy": stale_by,
                        "recognitionId": rec["id"] if rec else None, "recognitionTs": rec.get("ts") if rec else None,
                        "error": failure, "errorBy": failed_by,
                        "errorTs": (rec.get("ts") if failed_by == "recogniser" else ended[-1].get("ts")) if failed_by and not mine else None,
                        "claimIds": [c["id"] for c in mine],
                        "placeholder": bool(finished and not mine and rec["id"] not in had_claims),
                        **({"figure": fig} if fig else {})})
    claims = [c for c in claims if c.get("recognitionId") not in dropped]
    # A recognition whose strokes were all erased goes with them; the text is the record of ink that is gone.
    # A failed one only marks its region; nothing reads it.
    recognitions = [dict(r, lassoId=lasso_of.get(r["id"]))
                    for r in recognitions
                    if not r.get("error") and r["id"] not in dropped and any(sid in strokes for sid in r.get("strokeIds", []))]
    answered = {a.get("questionId") for a in by_type.get("answer", [])}
    for r in recognitions:                  # the R-29 question stands on the recognition, before any claim exists
        qs = [q for q in by_type.get("question", []) if q.get("recognitionId") == r["id"] and q["id"] not in answered]
        r["openQuestion"] = qs[-1] if qs else None
        r["claimIds"] = [c["id"] for c in claims if c.get("recognitionId") == r["id"]]
        # the Conjecturer's note while it reads the ink, until a claim or a question for the recognition follows
        pgs = [p for p in by_type.get("progress", []) if p.get("recognitionId") == r["id"]]
        after = max((_order(e) for e in claims + by_type.get("question", []) if e.get("recognitionId") == r["id"]), default=(0, 0))
        r["progress"] = (_pick(pgs[-1], ("id", "agent", "text", "t0")) if pgs and not pgs[-1].get("done") and _order(pgs[-1]) > after else None)
    refs = refs_of(events)                 # c3, d1, q2: the fold is the one authority for a row's identifier (server/refs.py)
    # a research report forgotten (R-288) leaves the margin, and the row it was asked on neither names it nor tells its
    # summary to a later job
    gone_reports = report_rows.forgotten_reports(by_type, forgotten_claims)
    out_claims = []
    # a Lean name → who owns it: first every definition row with Lean, whatever its place, then rows by the rule in order
    taken: dict[str, str] = {n: _owner(c) for c in claims if c.get("kind") == "definition"
                             for n in (_recorded_decls(c, by_type) or [])}
    for c in claims:
        cid = c["id"]
        if c.get("kind") == "definition":   # the Lean name its prose defines, by rule (server/defs.py, kernel/leanid.lean_name)
            names = _lean_names_of(c, by_type, taken)
            for n in names:
                taken.setdefault(n, _owner(c))
            notation = _notations_of(c, names, by_type)
            c = {**c, "leanName": names[0] if names else None, **({"leanNames": names} if len(names) > 1 else {}),
                 **({"notations": notation} if notation else {})}
        mark = mark_of(c, by_type)          # the only source of a mark (R-28)
        sts = [e for e in by_type.get("statement", []) if e.get("claimId") == cid and not e.get("equivalence")]
        sigs = [e for e in by_type.get("signature", []) if e.get("claimId") == cid]
        open_qs = [q for q in by_type.get("question", []) if q.get("claimId") == cid and q["id"] not in answered]
        out_claims.append({**c, "ref": refs[cid], "marks": mark.marks, "smallPrint": mark.small_print, "complete": mark.complete,
                           **({"suspect": True} if mark.suspect else {}),
                           **({"knownPreprint": True} if mark.preprint and "known" in mark.marks else {}),
                           "kernelSeconds": mark.kernel_seconds, "evidence": mark.evidence,
                           "record": record_of(c, mark, by_type, gone_reports),
                           "statementId": sts[-1]["id"] if sts else None,
                           "signedStatementId": sigs[-1].get("statementId") if sigs else None,
                           # a tutor's derived result: the statement the Critic read in place of a signature (R-153)
                           **({"readStatementId": rs} if not sigs and (rs := read_in_place(c, by_type)) else {}),
                           # a residue: its statement derived by code stands in for a signature
                           **({"residueStatementId": rz} if not sigs and c.get("residueOf") and (rz := page_plans.residue_standing(
                               c, {e["id"]: e for e in sts}, by_type.get("subgoal", []))) else {}),
                           "openQuestion": open_qs[-1] if open_qs else None,
                           "citations": [e["id"] for e in by_type.get("citation", []) if e.get("claimId") == cid and e.get("verified")
                                         and not e.get("replyId")]})
    # The page's definitions with Lean (server/defs.py): signed and latest, for the gates, the rows' detail and every job
    # the last accepted change: a signature given in a review counts as the row's own only after it
    accepted_seq = max((int(e.get("seq") or 0) for e in events if e.get("type") == "commit" and e.get("auto")
                        and (e.get("accepted") or str(e.get("reason") or "").startswith("accepted the change"))), default=0)
    definitions = page_defs.table(out_claims, by_type, accepted_seq)
    # The page's assumptions with Lean (server/assumptions.py), in the page's order (set once `place` is known)
    assumption_rows = page_assumptions.table(out_claims, by_type)
    # A mark that rests on a statement whose definitions the page has since retired, forgotten or signed anew is the old
    # page's, not this one's: the row is `open`, the old result its evidence, and
    # Bring up to date states it again and proves it, the old proof the prover's first file
    gone_rows = {e["claimId"]: e.get("replacedBy") for e in events if e.get("type") == "forget" and e.get("claimId") in forgotten_claims}
    for c in out_claims:
        was = outdated_mark(c, by_type, definitions, gone_rows, refs, assumption_rows)
        if was:
            c["outdated"] = was
            c["marks"] = ["open"]
            c["complete"] = True
            # what brings it up to date: Check answer for an exercise, Fix for a tutor's result (R-265), else the tap
            again = ("Check answer again" if c.get("kind") == "exercise" else "Fix checks it again" if c.get("readStatementId")
                     else "Bring up to date")
            c["smallPrint"] = (f"{was['mark']} under {', '.join(u['ref'] for u in was['under'])}, "
                               + "; ".join(u["why"] for u in was["under"]) + f" · {again}")
            c["evidence"] = {"outdatedCertificateId": was.get("certificateId")}
    # What a statement assumes beyond the page's assumptions (an assumption row says continuous, the signed claim
    # `ContDiff ℝ 1`): kept in the small print beside whatever mark it gets, the signed statement's, else the newest's
    st_by_id = {e["id"]: e for e in by_type.get("statement", [])}
    for c in out_claims:
        st = st_by_id.get(c.get("signedStatementId") or "") or st_by_id.get(c.get("statementId") or "")
        line = page_assumptions.drift_line((st or {}).get("drift"), adds_only=True)
        if line:
            c["smallPrint"] = f"{c['smallPrint']} · {line}" if c.get("smallPrint") else line
    # A proved row whose proof does not compile on today's toolchain: no job builds on it until Prove proves
    # it again; its mark stands on its certificate (invariant 5)
    for c in out_claims:
        line = port_line(c)
        if line:
            c["smallPrint"] = f"{c['smallPrint']} · {line}" if c.get("smallPrint") else line
    # A refuted row formalised again as a new row points to it, and the new row says what it replaces.
    by_id = {c["id"]: c for c in out_claims}
    for c in out_claims:
        old = by_id.get(c.get("reformulates") or "")
        if old:
            old["smallPrint"] += f" · formalised again as {c['ref']}"
            if c["smallPrint"] in ("no evidence yet", "formalise requested · waiting for the agents") or c["smallPrint"].startswith("formalise requested"):
                c["smallPrint"] = f"formalises {old['ref']} again · " + c["smallPrint"]
    # How a row's tree stands: in its small print beside whatever mark it has, in place of the
    # conditional search the tree began from, which said nothing of how it ended
    ideas_by_row: dict[str, list[dict]] = {}
    for r in by_type.get("request", []):
        if r.get("verb") == "ideas" and r.get("why"):
            ideas_by_row.setdefault(r.get("claimId"), []).append(r)
    for c in out_claims:
        line = page_plans.tree_outcome(c, out_claims, ideas_by_row.get(c["id"], [])) if (c.get("record") or {}).get("tree") else None
        if not line:
            continue
        sp = c.get("smallPrint") or ""
        if not sp or sp.startswith(TREE_BEGAN) or sp == "no evidence yet":
            c["smallPrint"] = line
        elif "open" in (c.get("marks") or ["open"]):
            c["smallPrint"] = f"{sp} · {line}"
        else:                                   # a `known` row proved by its tree as well: its proof's own line
            c["smallPrint"] = f"{sp} · its proof: {line}"
    for c in out_claims:                        # a residue names the row it finishes
        of = by_id.get(c.get("residueOf") or "")
        if of and (c.get("smallPrint") or "").startswith("residue · "):
            c["smallPrint"] = f"residue of {of['ref']} · proving it proves {of['ref']}" + c["smallPrint"][len("residue"):]
    # A research task's report is a row of its own, m<n> (server/report_rows.py, R-288): a note may name it, a section
    # may hold it, and the row it was asked on names it under its sources
    report_refs = report_rows.refs_of(events)
    refs = {**refs, **report_refs}
    out_claims.extend(report_rows.rows(events, by_type, out_claims, refs, spent_of, gone_reports))
    # A note (kind `note`) is attached to the rows it is about by a rule in code (server/refs.applies_to): the
    # rows it names, else the rows of its lasso, else the whole page. Those rows carry it as `record.brief`, distinct from
    # `record.notes`, the lanes at work; the note's own small print says where it applies. It sets no mark and offers no verb.
    notes = [c for c in out_claims if c.get("kind") == "note"]
    for n in notes:
        to = applies_to(n, out_claims, refs)
        n["appliesTo"] = to
        n["smallPrint"] = "note · " + ("applies to the whole page" if to == "page" else "applies to " + ", ".join(to))
    for c in out_claims:
        if c.get("kind") == "note":
            continue
        # a note on a step (c1.3) goes first to that step's own row when the step was adopted
        on_step = [n for n in notes if any(b["replyId"] == c.get("replyId") and b["item"] == c.get("item") for b in n.get("steps") or [])]
        c["record"]["brief"] = [{"id": n["id"], "ref": n["ref"], "prose": n["prose"], "t0": n.get("t0"),
                                 "appliesTo": "the whole page" if n["appliesTo"] == "page" else ", ".join(n["appliesTo"]),
                                 **({"steps": n["steps"]} if n.get("steps") else {})}
                                for n in on_step + [n for n in notes if n not in on_step and (n["appliesTo"] == "page" or c["ref"] in n["appliesTo"])]]
        # and is shown on the step in the row's detail: followed under the answer it was written on, said otherwise under another
        sel = c["record"].get("selected")
        for view in c["record"].get("answers") or []:
            for k, part in enumerate(view["steps"], 1):
                here = [n for n in notes for b in n.get("steps") or [] if b["claimId"] == c["id"] and b["replyId"] == view["id"] and b["item"] == f"s{k}"]
                if here:
                    part["notes"] = [{"ref": n["ref"], "prose": n["prose"], "followed": view["id"] == sel} for n in here]
    # A Literature tap points to the rows the server wrote for what was found, with their marks (the tapped row keeps its own).
    rows = {c.get("litKey"): c for c in out_claims if c.get("proposedBy") == "librarian"}
    cites = {e["id"]: e for e in by_type.get("citation", [])}
    for c in out_claims:
        for lit in c["record"].get("literature") or []:
            found = [rows.get(literature_key(cites[i])) for i in lit.get("found") or [] if i in cites]
            lit["rows"] = [{"claimId": r["id"], "ref": r["ref"], "short": r["short"], "marks": r["marks"], "smallPrint": r["smallPrint"]} for r in found if r]
            if lit.get("kind") == "research" and lit.get("requestId") in report_refs:
                lit["reportRow"] = {"claimId": lit["requestId"], "ref": report_refs[lit["requestId"]]}
    # A row an agent drew a figure for points to the figure's own row (f<n>); the figure's row points back with `from`.
    for c in out_claims:
        c["record"]["figures"] = [{"claimId": f["id"], "ref": f["ref"], "caption": f["prose"], "figureId": f.get("figureId"),
                                   "replyId": f.get("replyId"), "evidenceId": f.get("evidenceId"), "requestId": f.get("requestId"),
                                   "redraw": bool(f.get("redraw"))}
                                  for f in out_claims if f.get("figureId") and f.get("from") == c["id"]]
    # A row an ill-posed answer finds at fault says so, with the answer to go to for the repair; not a mark.
    by_ref = {c["ref"]: c for c in out_claims}
    for q in out_claims:
        view = (q["record"].get("replies") or {}).get("answer")
        if not view or view.get("outcome") != "ill-posed":
            continue
        for ref in view.get("blames") or []:
            row = by_ref.get(ref.lower()) if "/" not in ref else None        # a row of this page; another page's is not shown here
            if row and row is not q:
                row["record"].setdefault("blamed", []).append({"replyId": view["id"], "claimId": q["id"], "ref": q["ref"], "short": view.get("short", ""),
                                                               "repairs": [i + 1 for i, st in enumerate(view.get("steps") or []) if st.get("kind") == row.get("kind")]})
    # An adopted step shows the mark of the claim it became (R-55); the reply as a whole never has one.
    adopted = {(c.get("replyId"), c.get("item")): c for c in out_claims if c.get("proposedBy")}
    for c in out_claims:
        views = {id(v): v for v in list((c["record"].get("replies") or {}).values()) + list(c["record"].get("answers") or [])}
        for view in views.values():
            for part in view["steps"] + view["further"]:
                a = adopted.get((view["id"], part["item"]))
                if a:
                    part["adopted"] = {"claimId": a["id"], "ref": a["ref"], "marks": a["marks"], "smallPrint": a["smallPrint"]}
    # each row's plan: the selected answer's adopted claim steps, its conditions, and the rest, its hidden steps (B, C)
    replies_by_id = {r["id"]: r for r in by_type.get("reply", [])}
    for c in out_claims:
        rec = c["record"]
        for e in rec.get("evidence") or []:     # about a statement the row has since replaced
            if e.get("statementId") and e["statementId"] != c.get("statementId"):
                e["earlier"] = True
        for r in (rec.get("replies") or {}).values():
            if isinstance(r, dict) and r.get("statementId") and r["statementId"] != c.get("statementId"):
                r["earlier"] = True
        sel = next((a for a in rec.get("answers") or [] if a["id"] == rec.get("selected")), None)
        pv = page_plans.plan_view(c, sel, out_claims)
        if pv and (pv["conditions"] or pv["hidden"]):
            rec["plan"] = pv
        if c.get("replyId") and (parent := page_plans.parent_of(c, replies_by_id)):
            c["planOf"] = parent
    # a change of signed meaning, pending from its first clash (server/review.py)
    pending = page_review.fold(events, out_claims, definitions, by_type)
    replaces = {c["claimId"]: c for c in (pending or {}).get("clashes") or []}
    for c in out_claims:
        d = next((d for d in definitions if d["claimId"] == c["id"]), None)
        if d:
            c["record"]["definition"] = {"name": d["name"], "signed": _pick(d["signed"], ("statementId", "decls", "version", "decl", "readback",
                                                                                         "shadows", "tokens")),
                                         "latest": _pick(d["latest"], ("statementId", "decls", "version")),
                                         **({"readByCritic": True} if d.get("readByCritic") else {}),
                                         **({"pendingReplaces": replaces[c["id"]]["signedRef"]} if c["id"] in replaces else {})}
        if pending and c["id"] in pending["reach"]:
            c["record"]["held"] = f"held: the change of {', '.join(pending['names'])} is pending"
        st = c["record"].get("statement") or {}
        if st.get("offers"):                         # where each offered replacement stands (server/review.offer_state)
            st["offers"] = [{**o, "state": page_review.offer_state(o, st["id"], definitions)} for o in st["offers"]]
    # The page's reading order, as the margin shows it (client/margin.js `update`): the rows the mathematician ordered
    # first, in that order, the rest by the top of their ink. The agents list rows in this order, not the log's, so that a
    # definition written above the rows that use it is read before them. A row with no ink left comes last. It is a place, not an id.
    for i, c in enumerate(reading_order(out_claims, strokes, order)):
        c["place"] = i
    # the assumptions in the page's reading order, each on its row; a claim's assumptions set aside
    place = {c["id"]: c["place"] for c in out_claims}
    assumption_rows.sort(key=lambda a: place.get(a["claimId"], 10 ** 6))
    for c in out_claims:
        a = next((a for a in assumption_rows if a["claimId"] == c["id"]), None)
        if a:
            c["record"]["assumption"] = {"signed": _pick(a["signed"], ("statementId", "binders", "vars", "hyps", "version", "readback")),
                                         "latest": _pick(a["latest"], ("statementId", "version"))}
        if c.get("kind") not in ("assumption", "definition") and (aside := page_assumptions.set_aside(c["id"], by_type)):
            c["setAside"] = aside
    # What an agent wrote with definitions the page has changed since: a definition the job was told was forgotten, replaced by an adopted row, or the definitions it was told now
    # stand in another order. Not a mark (the signed statement is self-contained, and a mark is about its Lean); the row
    # says so, and the output is shown as outdated until its verb is tapped again.
    outdated = _outdated_since(events, by_type, refs, forgotten_claims, claims,
                               [c["ref"] for c in sorted(out_claims, key=lambda c: c["place"]) if c.get("kind") == "definition"])
    for c in out_claims:
        rec = c["record"]
        st = [e for e in by_type.get("statement", []) if e.get("claimId") == c["id"]]
        if st and (gone := outdated(c["id"], st[-1], ("formal",))):
            rec["stale"] = gone
            formal = [t for t in by_type.get("told", []) if t.get("claimId") == c["id"] and t.get("lane") == "formal"
                      and int(t.get("seq") or 0) > int(st[-1].get("seq") or 0)]
            failed = [t for t in formal[1:] if t.get("verb") == "reformalise" and t.get("status") != "cancelled"]   # [0]: the statement's own
            if failed:                   # a Re-formalize since that wrote nothing: said, so that the flag does not seem ignored
                rec["staleTried"] = failed[-1].get("status")
        for view in (rec.get("replies") or {}).values():
            ev = next((e for e in by_type.get("reply", []) if e.get("id") == view.get("id")), None)
            if ev and (gone := outdated(c["id"], ev, ("genius", "critic"))):
                view["outdated"] = gone
        for item in rec.get("evidence") or []:
            ev = next((e for e in by_type.get("evidence", []) if e.get("id") == item.get("id")), None)
            if ev and (gone := outdated(c["id"], ev, ("experimenter",))):
                item["outdated"] = gone
    # the page's conversation with the Chair, in order; a turn the mathematician stopped by writing again is withdrawn
    taken: dict[str, list[str]] = {}       # a proposal is taken once the mathematician's tap on it is in the log
    for e in events:
        if e.get("via") == "chair" and e.get("chairId") and e.get("proposal"):
            taken.setdefault(e["chairId"], []).append(e["proposal"])
    thread = [{**_pick(e, ("type", "id", "text", "source", "critic", "transcript", "condensed", "audio", "role", "replyTo", "verdict", "sayIds", "stopReason",
                           "model", "seconds", "cost", "error", "seq", "ts", "author", "proposals", "started", "steps", "followUp", "cancelled", "reportId",
                           "syllabus", "checked", "opens")),
               **({"component": e.get("component"), "locked": e.get("locked") is True, **({"install": e["install"]} if e.get("install") else {}),
                                                                    **({"sourceId": e["sourceId"]} if e.get("sourceId") else {}),
                                                                    **({"reviewId": e["reviewId"]} if e.get("reviewId") else {}),
                                                                    **({"handoff": e["handoff"]} if e.get("handoff") else {})} if e.get("role") == "notice" else {}),
               **({"taken": taken[e["id"]]} if e.get("id") in taken else {}),
               # which of a tutor page's two conversations (R-284): said only where it is the Chair's beside the lesson
               **({"aside": True} if e.get("aside") else {})}
              for e in events if e.get("type") in ("say", "chair", "stop") and e.get("id") not in gone]
    for c in out_claims:                # a syllabus row says which of its sections the tutor has taught (R-146)
        if c.get("kind") == "syllabus":
            c["taught"] = [i for i in tutor.taught(thread, c["id"], out_claims) if i < len(c.get("sections") or [])]
            plans = [e for e in by_type.get("plan", []) if e.get("claimId") == c["id"]]
            if plans:                   # the newest is in force; the earlier ones stay in the log
                c["plan"], c["planSince"] = plans[-1]["plan"], plans[-1].get("ts")
            c["smallPrint"] = (f"syllabus · {len(c.get('sections') or [])} sections, {len(c['taught'])} taught · told to no other agent"
                               + (f" · {c['smallPrint']}" if c.get("smallPrint") not in (None, "", "no evidence yet") else ""))
    # The margin's sections, and what became of each editing note (R-282): applied in a section, not applied and why,
    # or its section given way to one written later; a note not yet read by the Chair is being written
    secs, edited = page_sections.fold_all(events, out_claims, refs)
    on_tutor = (tutor.fold(events) or {}).get("kind") == "tutor"
    for c in out_claims:
        if c.get("kind") == "note" and c.get("editing") and on_tutor:
            del c["editing"]            # a tutor page's sections are its syllabus's: there an editing note is a note
        elif c.get("kind") == "note" and c.get("editing"):
            c["editing"] = edited.get(c["id"]) or {"writing": True}
            c["smallPrint"] = "editing note · " + (f"applied in {c['editing']['section']}" if "section" in c["editing"]
                                                   else f"not applied: {c['editing']['refused']}" if "refused" in c["editing"]
                                                   else f"its rows are in {c['editing']['shadowed']} now" if "shadowed" in c["editing"]
                                                   else "the Chair writes its section")
    text_rows = []                      # typed text as its ink stands: the archive's sources, and what a lasso reads exactly
    for tid, tev in texts.items():
        st = typed.status(tev, strokes)
        if st:
            text_rows.append({**{k: tev[k] for k in ("id", "source", "x", "y", "size", "colour", "box", "seq", "wrap") if k in tev}, **st})
    return {"seq": seq, "strokes": list(strokes.values()), "recognitions": recognitions, "claims": out_claims,
            "regions": regions, "order": order,
            # the margin's sections (R-279); no key on a page that has none, which a recorded page's state keeps
            **({"sections": secs} if secs else {}),
            "texts": text_rows,
            "thread": thread,
            "papers": page_papers.fold(events, paper_refs(events)),
            # a page's sources (R-289), only where it has one: an older page's state stays as it was (server/migrate.py)
            **({"sources": got} if (got := page_sources.fold(events)) else {}),
            **({"reviews": got} if (got := source_reviews.fold(events)) else {}),
            "reports": page_reports.fold(events),
            "page": (kind := tutor.fold(events)),
            # a tutor page's Fix (R-265); no key on any other page
            **({"fix": page_fix.fold(events, out_claims, pending, True)} if kind["kind"] == "tutor" else {}),
            "definitions": definitions,
            "assumptions": assumption_rows,
            "pending": pending,
            "offerChoices": offer_choices(out_claims, definitions),
            "history": history.fold(events, branch),
            "settings": {e["key"]: e["value"] for e in events if e.get("type") == "setting" and e.get("key") in SETTINGS},   # the last of each key stands; a withdrawn key (lookups) changes nothing
            "lookupCount": sum(1 for e in events if e.get("type") == "lookup")}


def offer_choices(claims: list[dict], definitions: list[dict]) -> list[dict]:
    """The signed definitions two or more statements offer to replace, with different terms: a choice for the mathematician, which the Chair explains in a turn of its own (agents/
    chair.offer_choice). {key, claimId, ref, name, offers: [{claimId, ref, statementId, offer, name, why}]}; `key` names
    the set, so the Chair is asked once per set."""
    by_row: dict[str, list[dict]] = {}
    for c in claims:
        st = (c.get("record") or {}).get("statement") or {}
        for i, o in enumerate(st.get("offers") or []):
            if o.get("state") == "offered":
                by_row.setdefault(o["replaces"]["claimId"], []).append(
                    {"claimId": c["id"], "ref": c.get("ref"), "statementId": st["id"], "offer": i, "name": o["name"], "why": o.get("why"),
                     "_term": tuple(sorted((o.get("hashes") or {}).items())) or (o.get("decl"),)})
    out = []
    for rid, offers in by_row.items():
        if len({o["_term"] for o in offers}) < 2:
            continue
        d = next((d for d in definitions if d["claimId"] == rid), {})
        out.append({"key": "offers:" + ",".join(sorted(o["statementId"] for o in offers)), "claimId": rid, "ref": d.get("ref"),
                    "name": offers[0]["name"], "offers": [{k: v for k, v in o.items() if k != "_term"} for o in offers]})
    return out


def parse_log(text: str) -> list[dict]:
    """A page's log as text (the export route's body) to its events, an unreadable line skipped as PageStore._load skips
    it: after a power cut a line of zero bytes would make every reader of the export fail. The log's format line is no
    event (server/migrate.py)."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(ev, dict) and not (is_header(ev) and not out):
            out.append(ev)
    return out


def fsync_dir(path: Path) -> None:
    """A directory's entries to disk, so that a file just created in it survives a power cut."""
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class PageStore:
    """One page's event log on disk."""

    def __init__(self, root: Path, board: str, page: str):
        if not (valid_name(board) and valid_name(page)):
            raise ValueError("bad board or page name")
        self.board, self.page = board, page
        self.path = inside(root, board, f"{page}.jsonl")
        self.events: list[dict] = []
        self.seq = 0
        self.format: int | None = None                 # the log's format (server/migrate.py); None while it is empty
        self.closed = False
        self.seqs: dict[str, int] = {}                      # event id -> its seq: a replay is acknowledged, not applied
        self._states: dict[str, tuple[int, dict]] = {}     # branch -> (events folded, state)
        self._commits: dict[str, dict] = {}                 # commit id -> its state, folded once
        self._hist: list[dict] = []
        self._hist_at = -1
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        with self.path.open("r", encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    log.warning("%s line %d: unreadable, skipped", self.path, n)
                    continue
                if is_header(ev) and not self.events:  # the log's format (server/migrate.py): not an event of the page
                    self.format = int(ev.get("version") or 0)
                    continue
                if not self.events and self.format is None:
                    self.format = 0                     # a log without the line is format 0
                self.events.append(ev)
                if ev.get("id"):
                    self.seqs.setdefault(ev["id"], ev.get("seq", 0))
                self.seq = max(self.seq, int(ev.get("seq", 0)))

    def append(self, ev: dict) -> int:
        """Assign the next seq and the server's clock (ts, ms), persist, return the seq. Every event is validated here,
        the server's own included (R-238): an invalid one raises and is not logged. Events carry the sender's own t0; ts
        puts browser, agents and server on one clock for the record."""
        if self.closed:                     # deleted or archived while a task held it: no file comes back under the page's name
            log.warning("%s/%s: a late %s on a page that is gone was dropped", self.board, self.page, ev.get("type"))
            return self.seq
        why = validate({k: v for k, v in ev.items() if k not in ("seq", "ts")})
        if why:
            raise ValueError(f"{self.board}/{self.page}: not logged, an invalid {ev.get('type')} event: {why}")
        if self.format not in (None, FORMAT):
            raise FormatError(f"{self.board}/{self.page}: format {self.format}, not {FORMAT}: ./stevinctl records migrate")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.seq += 1
        ev = dict(ev, seq=self.seq, ts=int(time.time() * 1000))
        new = not self.path.exists()
        with self.path.open("a+b") as f:
            # A crash mid-write leaves a partial last line; start this event on a fresh line.
            f.seek(0, 2)
            if f.tell() > 0:
                f.seek(-1, 2)
                if f.read(1) != b"\n":
                    f.write(b"\n")
            else:                               # a new log names its format first (R-240)
                f.write((json.dumps(format_header(), separators=(",", ":")) + "\n").encode("utf-8"))
                self.format = FORMAT
            f.write((json.dumps(ev, separators=(",", ":")) + "\n").encode("utf-8"))
            f.flush()
            # On disk before the event is sent on: a power cut can leave the last kilobyte of a page as zeros, the file's
            # length written and its data not. A new page's name is made durable with it.
            os.fsync(f.fileno())
        if new:
            fsync_dir(self.path.parent)
        self.events.append(ev)
        if ev.get("id"):
            self.seqs.setdefault(ev["id"], self.seq)
        return self.seq

    def evidence(self, claim_id: str, branch: str = history.MAIN) -> list[dict]:
        """Every Experimenter result of a row on a branch (evidence_of)."""
        return evidence_of(history.visible(self.events, branch), claim_id)

    def state(self, branch: str = history.MAIN) -> dict:
        """The fold of a branch's working copy (`main` unless named), cached until the next append: a stroke folds the
        page once to see whether it made a region stale, and the margin push after it must not fold again. Callers read
        it, never write it."""
        if branch == history.MAIN and not any(e.get("type") in ("branch", "reset") for e in self._history_events()):
            key = None                          # a page without branches or resets folds its whole log, as before
        else:
            key = branch
        got = self._states.get(branch)
        if got is None or got[0] != len(self.events):
            events = self.events if key is None else history.visible(self.events, branch)
            got = (len(self.events), {"board": self.board, "page": self.page, **fold(events, branch=branch)})
            self._states[branch] = got
        return got[1]

    def state_at(self, commit_id: str) -> dict | None:
        """The state of a commit: its branch's events folded up to the seq it fixes. A commit never changes, so it
        is folded once."""
        if commit_id in self._commits:
            return self._commits[commit_id]
        c = history.commit_of(self.events, commit_id)
        if c is None:
            return None
        b = history.branch_of(c)
        st = {"board": self.board, "page": self.page, "commit": c["id"],
              **fold(history.visible(self.events, b, upto=int(c["upTo"])), branch=b)}
        self._commits[commit_id] = st
        return st

    def _history_events(self) -> list[dict]:
        if self._hist_at != len(self.events):
            self._hist = [e for e in self.events if e.get("type") in ("commit", "tag", "branch", "reset")]
            self._hist_at = len(self.events)
        return self._hist

    def raw(self) -> str:
        return self.path.read_text(encoding="utf-8") if self.path.exists() else ""


def withdraw_plan(events: list[dict], ev: dict) -> list[str] | str:
    """What a Withdraw on a row takes back, or why it may not (a way back from an unwanted Re-formalize other than a reset
    that discards other work): every statement of the row written
    after its signed one and not signed, so the signed statement stands again; on a row never signed, its newest
    statement, so the one before stands again, or none. A job still writing is stopped by a
    second tap on its verb instead."""
    gone = withdrawn(events)
    cid = ev.get("claimId")
    sts = [e for e in events if e.get("type") == "statement" and e.get("claimId") == cid and e.get("id") not in gone
           and not e.get("equivalence")]
    sigs = [e for e in events if e.get("type") == "signature" and e.get("claimId") == cid]
    if not sts:
        return "this row has no statement to withdraw"
    signed = {s.get("statementId") for s in sigs}
    last = max((i for i, s in enumerate(sts) if s["id"] in signed), default=None)
    out = [sts[-1]["id"]] if last is None else [s["id"] for s in sts[last + 1:] if s["id"] not in signed]
    if not out:
        return "its newest statement is the signed one: nothing to withdraw"
    reqs = [e for e in events if e.get("type") == "request" and e.get("claimId") == cid and e.get("verb") in ("formalise", "reformalise")]
    told = {t.get("requestId") for t in events if t.get("type") == "told" and t.get("claimId") == cid}
    if reqs and reqs[-1]["id"] not in told and reqs[-1]["id"] not in gone and not reqs[-1].get("stop"):
        return "it is being formalised again now: a second tap on Re-formalize stops it and takes back what it wrote"
    return out

