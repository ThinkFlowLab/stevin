"""The Chair: the page's conversation (doc/spec/5-agents/chair.md). The one agent that reads the page's whole history
(server/timeline.py) and how the workspace works (agents/workspace.md); it answers in the thread and says where things
are stuck. It writes the rows it is asked to write, starts read-or-answer jobs as a tap of its own and proposes the rest
as taps (R-104); it sets no mark.
The Critic reads a reply when the mathematician asks, in a fresh context on the Critic's model.

What it does is tools inside the turn, each answering at once: it writes a row, asks a question, hints the rows a job
will work on, starts a job, reads the outcome and tries again. A turn that has acted is a task: it runs until it is
done, Stop, or cancel all at a hold; the money is the one daily limit's, and the hold holds it with all other agent
work. A message sent during a task goes in as context at its next step; one sent during a turn that has not acted stops
it and starts a new one with both messages (agents/driver.py). Every turn ends in a `told` record (R-80) on the page's
`chair` lane, with the model's raw reply."""

from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

from agents.bus import new_id
from agents.context import _signed, assumed, row_text
from agents.genius import Spent
from agents.prompts import CHAIR, CHAIR_ASIDE, CHAIR_CRITIC, CHAIR_FOLLOWUP, CHAIR_REGISTER, CHAIR_SCOPE, TUTOR_CRITIC, TUTOR_REVISE, page_tools_block
from agents.schemas import extract_json, loads_tex, name_too_long
from agents import librarian, records_copy
from corpus import reference
from agents.lean_tools import config as lean_config, lean_tools
from server import lessons
from agents.context import TAP_ANSWERS, at_work_lines, row_busy
from agents.tools import Tool, page_tools, params, run_with_tools
from agents.views import Out, limit, marked
from server.marks import cite_label, lane_of, tutor_result
from server.refs import refs_of
from server.store import SAY_MAX, asked_tap_id
from server.typed import SOURCE_MAX
from server.timeline import lines_of, timeline
from server import tutor as tutor_page

WORKSPACE = (Path(__file__).parent / "workspace.md").read_text(encoding="utf-8")
SKILLS = Path(__file__).parent / "skills"
JOBS = ("ideas", "literature", "test examples", "attack", "formalise")   # what the Chair may start without asking (formalise waits for a signature)
ATTACKABLE = ("claim", "example")
ROW_KINDS = ("definition", "assumption", "claim", "question", "note", "example")
MAX_JOBS = 2
MAX_ASKS = 2
MAX_WRITES = 3
WRITE_KINDS = ("definition", "assumption", "claim", "example", "note", "question")
TUTOR_WRITE_KINDS = WRITE_KINDS + ("exercise",)        # on a tutor page; the syllabus by page.syllabus
STATED = re.compile(r"\b(Theorem|Proposition|Lemma|Corollary)\b")     # a tutor reply stating a result is read by the Critic first (R-145)
_ACTIONS = re.compile(r"```actions\s*(.*?)```", re.S)
_REF = re.compile(r"(?<![A-Za-z0-9_/\\])([acdqenfywm][1-9][0-9]*)(?![A-Za-z0-9_])")     # a row of this page, as the thread links it
# a task: limits of shape, like the prover's turns; no money or time of its own
TASK_STEPS = 16                         # tool calls that act (write, ask, hint, do, wait) in one task
TASK_JOBS = 6                           # jobs one task may start
FETCHES = 3                         # page.fetch proposals in one reply (R-289)
REVIEWS = 3                         # page.review proposals in one reply (R-290)
TASK_WRITES = 6                         # rows one task may write
# a tutor's reply at pace "step" (R-145): one step, held in code; [tutor] in config/budgets.toml sets them. One result
# may take several rows, one per part (the skill's Register), hence three claims
STEP_LIMITS = {"definition": 1, "claim": 3, "exercise": 1, "example": 2}
STEP_WORDS = {"definition": "definition", "claim": "result", "exercise": "exercise", "example": "examples"}
STEP_KEYS = {"definition": "definitions_per_reply", "claim": "results_per_reply", "exercise": "exercises_per_reply",
             "example": "examples_per_reply"}
TUTOR_PROPOSALS = 3                     # the next step first, then at most two alternatives (R-145)
REVIEW_UNBOUNDED = 10 ** 6              # in a reviewed change: no count (doc/spec/3-statements/page-history-and-review.md)
# what page.do may start: prove too, on a row whose current statement the mathematician signed; the Chair never signs,
# and a statement it has formalised waits for the signature
DO_VERBS = JOBS + ("reformalise", "prove", "report")        # report: the page written up, no row
RESEARCH_QUESTION_MAX = 2000            # a research proposal's question (server/store.py, a request's question)


def actions(text: str, claims: list[dict]) -> tuple[str, list[dict], list[dict], list[str]]:
    """The reply without its ```actions block, the jobs to start (a question to ask is a job with verb "ask") and the
    proposals to show, each checked against the page's rows: an action naming a row that is not there, or of a shape the
    rules do not allow, is dropped."""
    m = _ACTIONS.search(text or "")
    if not m:
        return (text or "").strip(), [], [], []
    shown = (text[: m.start()] + text[m.end():]).strip()
    try:
        raw = loads_tex(m.group(1).strip() or "[]")        # LaTeX in a proposal with single backslashes (the escaping audit)
    except ValueError:
        return shown, [], [], ["the actions could not be read"]
    by_ref = {c.get("ref"): c for c in claims if c.get("ref")}
    row = lambda r: by_ref.get(str(r or "").strip().lower())
    jobs, props, dropped = [], [], []
    asks = 0

    def fits(what: str, t: str, cap: int) -> bool:
        # never cut, as the write tool: a text longer than what it becomes holds is dropped, and the reply says so, so
        # that the Chair writes a shorter one next turn
        if len(t) <= cap:
            return True
        dropped.append(f"{what}: it is {len(t)} characters, more than the {cap} it may be; write a shorter one")
        return False
    for a in raw if isinstance(raw, list) else []:
        if not isinstance(a, dict):
            continue
        if isinstance(a.get("ask"), str) and a["ask"].strip() and asks < MAX_ASKS:
            asks += 1
            if fits("ask a question", a["ask"].strip(), SOURCE_MAX):
                jobs.append({"verb": "ask", "text": a["ask"].strip(), "kind": "question"})
        elif a.get("write") in WRITE_KINDS and isinstance(a.get("text"), str) and a["text"].strip():
            if sum(1 for j in jobs if j["verb"] == "ask") >= MAX_ASKS + MAX_WRITES:
                dropped.append(f"writing more than {MAX_WRITES} rows at once")
                continue
            about = [row(x)["ref"] for x in (a.get("about") or []) if row(x)] if a["write"] == "note" else []
            if fits(f"write a {a['write']}", a["text"].strip(), SOURCE_MAX):
                jobs.append({"verb": "ask", "text": a["text"].strip(), "kind": a["write"], **({"about": about} if about else {})})
        elif a.get("do") in JOBS and row(a.get("row")):
            c = row(a["row"])
            if a["do"] in ("attack", "formalise") and (c.get("kind") or "claim") not in ATTACKABLE:
                dropped.append(f"{'attack' if a['do'] == 'attack' else 'formalise'} {c['ref']} (only a claim or an example can be)")
                continue
            if c.get("kind") == "note":
                dropped.append(f"start {a['do']} on {c['ref']} (a note is not worked on)")
                continue
            if sum(1 for j in jobs if j["verb"] != "ask") >= MAX_JOBS:
                dropped.append(f"start {a['do']} on {c['ref']} (at most {MAX_JOBS} jobs at a time)")
                continue
            jobs.append({"verb": a["do"], "row": c["ref"], "claimId": c["id"]})
        elif a.get("propose") == "forget" and row(a.get("row")):
            props.append({"kind": "forget", "row": row(a["row"])["ref"]})
        elif a.get("propose") == "row" and a.get("kind") in ROW_KINDS and isinstance(a.get("text"), str) and a["text"].strip() \
                and row(a.get("beside") or a.get("replaces") or next(iter(a.get("about") or []), None)):
            if not fits(f"propose a {a['kind']}", a["text"].strip(), SOURCE_MAX):
                continue
            # a replacement goes with the row it replaces when no other is named, rather than being dropped
            p = {"kind": "row", "rowKind": a["kind"], "text": a["text"].strip(),
                 "beside": row(a.get("beside") or a.get("replaces") or next(iter(a.get("about") or []), None))["ref"]}
            if row(a.get("replaces")):
                p["replaces"] = row(a["replaces"])["ref"]
            if a["kind"] == "note":
                p["about"] = [row(x)["ref"] for x in (a.get("about") or []) if row(x)] or [p["beside"]]
            props.append(p)
        elif a.get("propose") == "task" and isinstance(a.get("text"), str) and a["text"].strip():
            # an offer is a button, never an action: a tap starts a task with this text as the request
            # an offer's words become the mathematician's message when tapped: whole, never cut
            if fits("offer a task", a["text"].strip(), SAY_MAX):        # tapped, it is the mathematician's message
                props.append({"kind": "task", "text": a["text"].strip()})
        elif a.get("propose") == "research" and row(a.get("row")) and row(a["row"]).get("kind") not in ("note", "syllabus", "exercise"):
            # a research task: long, and $2 of the day's money as its target; it starts only on the mathematician's tap
            # (R-65, decision 19), which writes the request as theirs. The question is the row's words unless one is given.
            q = " ".join(str(a.get("question") or "").split())
            if q and not fits("propose a research task's question", q, RESEARCH_QUESTION_MAX):
                continue
            from agents.research import budget_of
            usd, minutes = budget_of()
            props.append({"kind": "research", "row": row(a["row"])["ref"], "usd": usd, "minutes": minutes, **({"question": q} if q else {})})
        elif a.get("propose") == "tutor" and isinstance(a.get("subject"), str) and a["subject"].strip():
            if not fits("offer a tutor page", " ".join(a["subject"].split()), tutor_page.SUBJECT_MAX):
                continue
            # a tutor page on a subject the mathematician wants to learn (R-144): opened by their tap, never by a reply
            props.append({"kind": "tutor", "subject": " ".join(a["subject"].split())})
        elif a.get("propose") == "lesson" and isinstance(a.get("summary"), str) and a["summary"].strip() \
                and a.get("agent") in lessons.AGENTS and a.get("kind") in lessons.KINDS:
            if not (fits("propose a lesson's summary", " ".join(a["summary"].split()), lessons.SUMMARY_MAX)
                    and fits("propose a lesson", str(a.get("body") or "").strip(), lessons.BODY_MAX)):
                continue
            # a lesson, kept on a tap (server/lessons.py): the summary one line, the body as long as it needs
            props.append({"kind": "lesson", "summary": " ".join(a["summary"].split()),
                          "body": str(a.get("body") or "").strip(), "agent": a["agent"], "lessonKind": a["kind"],
                          "mathematics": a.get("mathematics") is True,
                          "seqs": [int(x) for x in (a.get("seqs") or []) if isinstance(x, int) or (isinstance(x, str) and x.isdigit())]})
        elif a.get("propose") == "answer" and row(a.get("row")) and row(a["row"]).get("kind") == "exercise":
            # the learner's message as their answer to an exercise (R-285): a tap puts their own words down as a note on
            # it and starts Check answer; which message is the turn's, set by code (turn)
            if not any(p.get("kind") == "answer" for p in props):
                props.append({"kind": "answer", "row": row(a["row"])["ref"]})
        elif a.get("propose") == "order" and isinstance(a.get("rows"), list) and a["rows"] and all(row(r) for r in a["rows"]):
            props.append({"kind": "order", "rows": [row(r)["ref"] for r in a["rows"]]})
        else:                                   # said so in the reply, in plain words, never a silent "On it"
            what = a.get("do") or a.get("propose") or ("write" if "write" in a else "ask" if "ask" in a else "")
            target = a.get("row") or a.get("beside") or a.get("replaces")
            phrase = {"row": "propose that row", "forget": "propose forgetting it", "research": "propose that research task", "answer": "offer to check that as the answer", "tutor": "offer a tutor page", "lesson": "propose that lesson", "ink": "put text on the sheet", "order": "propose that order",
                      "task": "offer that",
                      "write": "write that on the page", "ask": "put that question on the page", "sign": "sign it"}.get(what, f"{what}" if what else "do that")
            why = (f"{target} is not on the page" if target and not row(target) else "it does not say which row it goes with" if what == "row"
                   else "that is yours to do" if what == "sign" else "it is not something I may do" if what and what not in ("write", "ask", "lesson")
                   else "it was incomplete")
            dropped.append(f"{phrase}{f' for {target}' if target and row(target) else ''} ({why})")
    for i, p in enumerate(props, 1):            # every one the reply makes (R-111)
        p["id"] = f"p{i}"
    return shown, jobs, props, dropped


def _clip(s, n: int) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


class Ticker:
    """The live count of a turn's tokens and money, over all its calls and the jobs its task started, and the steps it has
    taken, to the page's browsers (`ticker`, passed on by the server and never logged)."""

    def __init__(self, bus, say_ids: list[str], steps: list[str] | None = None, aside: bool = False):
        self.notify = getattr(bus, "notify", None)
        self.say_ids, self.steps = say_ids, steps if steps is not None else []
        self.aside = aside                      # the Chair's turn beside a lesson: its count shows in that conversation (R-284)
        self.done = {"in": 0, "thinking": 0, "answer": 0, "usd": 0.0, "calls": 0}
        self.now = {"in": 0, "thinking": 0, "answer": 0, "usd": 0.0}
        self.jobs_usd = 0.0

    async def send(self) -> None:
        if self.notify is not None:
            await self.notify({"type": "ticker", "sayIds": self.say_ids, **{k: self.now[k] for k in ("in", "thinking", "answer")},
                               "usd": round(self.now["usd"] + self.jobs_usd, 5), "calls": self.done["calls"] + 1,
                               **({"steps": self.steps[-12:]} if self.steps else {}), **({"aside": True} if self.aside else {})})

    async def tick(self, c: dict) -> None:
        self.now = {k: self.done[k] + int(c.get(k) or 0) for k in ("in", "thinking", "answer")}
        self.now["usd"] = self.done["usd"] + float(c.get("usd") or 0)
        await self.send()
        if c.get("final"):
            for k in ("in", "thinking", "answer"):
                self.done[k] += int(c.get(k) or 0)
            self.done["usd"] += float(c.get("usd") or 0)
            self.done["calls"] += 1

    async def step(self, line: str) -> None:
        self.steps.append(line)                 # whole (R-111); the live strip shows the last few
        await self.send()


def ticker(bus, say_ids: list[str]):
    """The live count of a turn (Ticker.tick); None where the bus cannot send one."""
    return Ticker(bus, say_ids).tick if getattr(bus, "notify", None) is not None else None


class Task:
    """What a turn and the driver share while it runs: the messages that came meanwhile, to be read at the
    next step; the jobs it started, which Stop ends with it; whether it has acted (a turn that has is a task, which a new
    message does not stop)."""

    def __init__(self):
        self.inbox: list[dict] = []
        self.read: list[dict] = []
        self.started: list[dict] = []
        self.followed: list[dict] = []          # a follow-up's: the jobs of the reply it follows up, which ended
        self.steps: list[str] = []
        self.acting = False
        self.rewrites: dict[str, int] = {}      # rows written again in this task, until the mathematician writes
        self.reviewing = False                  # a reviewed change is open: no count of rows, steps or jobs
        # a tutor's reply is being written again on the Critic's objection (R-145): at pace "step" the corrected result
        # rows are counted afresh, neither against the rows nor against the step the first attempt wrote
        self.correcting = False
        self.fetches: list[dict] = []           # page.fetch's proposals, on the reply for the mathematician to tap (R-289)
        self.reviews: list[dict] = []           # page.review's proposals, likewise (R-290)

    def between(self) -> str | None:
        if not self.inbox:
            return None
        news, self.inbox = self.inbox, []
        self.read += news
        self.rewrites = {}                      # a message in between: a row may be written again
        return ("The mathematician wrote meanwhile (it does not stop your task; take it into account at this step):\n"
                + "\n".join(said(s) for s in news))


def _refs(v) -> list[str]:
    if isinstance(v, str):
        v = re.split(r"[,\s]+", v)
    return [str(x).strip().lower() for x in (v if isinstance(v, list) else []) if str(x).strip()]


def task_tools(bus, task: Task, reply_id: str, tick: Ticker, *, log=print, tutoring: bool = False, writes: int = TASK_WRITES,
               jobs: int = TASK_JOBS, fixing: bool = False, step_limits: dict | None = None,
               corrected_results: int = STEP_LIMITS["claim"], by_message: bool = False) -> list[Tool]:
    """The Chair's actions as tools, each answering at once in the model's terms: a refusal
    says what would do instead, so the model can repair it; the mathematician never reads one. The rows and the jobs go on
    the page as now (a row the server writes, with no ink; a request marked as the Chair's). `step_limits`: on a tutor
    page at pace "step", the rows of each kind one reply may write (R-145). `corrected_results`: where
    `step_limits` hold, the result rows a reply written again on the Critic's objection (`task.correcting`) may write
    corrected, whatever the first attempt used; where they do not (pace "section", a Fix, a reviewed change), such a
    reply's rows are counted as any other's, so a Fix's stay uncounted (R-265). `by_message`: the turn answers a message of
    the mathematician's, so a question it writes is their request, and its answer a job they asked for (R-65)."""
    counts = {"jobs": 0, "writes": 0}
    by_kind: dict[str, list[str]] = {}
    corrected: list[str] = []                   # the result rows written again on the Critic's objection

    async def put(kind: str, text: str, about: list[str] | None = None, extra: dict | None = None) -> str:
        if task.correcting and step_limits and kind == "claim":
            # a corrected result at pace "step": counted on its own, so that the correction is a row
            if len(corrected) >= corrected_results:
                return (f"refused: this reply has written {corrected_results} corrected results ({', '.join(corrected)}), as "
                        "many as a reply may write; say what is left in your reply")
            return await written(kind, text, about, extra, corrected)
        if counts["writes"] >= writes:
            return f"refused: this task has written {writes} rows, the most it may; say what is left in your reply"
        cap = (step_limits or {}).get(kind)
        if cap is not None and len(by_kind.get(kind, [])) >= cap:
            return (f"refused: one step per reply; this reply has written its {STEP_WORDS.get(kind, kind)} already "
                    f"({', '.join(by_kind[kind])}). Stop here: end the reply with a short check question on what you "
                    "taught, and the next step as your first proposal")
        return await written(kind, text, about, extra, by_kind.setdefault(kind, []))

    async def rows():
        st = await bus.state()
        return st, {c.get("ref"): c for c in st.get("claims") or [] if c.get("ref")}

    async def written(kind: str, text: str, about: list[str] | None, extra: dict | None, count: list[str]) -> str:
        # a row's whole text, up to what a typed text holds (server/typed.py SOURCE_MAX); longer is refused, never cut: a row
        # cut mid-formula would be formalised as cut
        if len(text) > SOURCE_MAX:
            return (f"refused: the row is {len(text)} characters, more than the {SOURCE_MAX} a row holds; write a shorter row, "
                    "and put the rest in a note on it")
        tid = new_id("t")
        tap = kind == "question" and (by_message or bool(task.read))      # a message read during a follow-up counts too
        try:
            await bus.append({"type": "text", "id": tid, "via": "chair-ask", "chairId": reply_id, "author": "chair", "source": text,
                              "rowKind": kind, **({"asked": True} if tap else {}), **({"about": about} if about else {}), **(extra or {})})
        except RuntimeError as e:               # the server's refusal is an answer to the Chair, not the end of its turn
            return f"refused by the page: {str(e).split(': ', 1)[-1]}"
        row = None
        for _ in range(10):                     # the server stores the row before its ack; a moment's grace all the same
            st = await bus.state()
            row = next((c for c in st.get("claims") or [] if c["id"] == f"c-{tid}"), None)
            if row is not None:
                break
            await asyncio.sleep(0.1)
        if row is None:
            return "refused: the row could not be written"
        counts["writes"] += 1
        count.append(row["ref"])
        task.acting = True
        task.started.append({"verb": "ask" if kind == "question" else "write", "row": row["ref"], "claimId": row["id"],
                             "text": started_text(text, row["ref"]), **({"requestId": asked_tap_id(tid)} if tap else {}),
                             **({"wrote": True} if kind != "question" else {})})
        return row["ref"]

    kinds = TUTOR_WRITE_KINDS if tutoring else WRITE_KINDS

    async def write(args: dict) -> str:
        kind, text = args.get("kind"), args.get("text")
        if kind not in kinds:
            return f"refused: kind must be one of {', '.join(kinds)}"
        if not isinstance(text, str) or not text.strip():
            return "refused: the call needs the row's text"
        extra = None
        if kind == "exercise":                  # its place in the syllabus and its level
            sec, level = args.get("section"), args.get("level")
            if isinstance(sec, str) and sec.strip().isdigit():
                sec = int(sec)
            extra = {**({"section": sec} if isinstance(sec, int) and 1 <= sec <= tutor_page.SECTIONS_MAX else {}),
                     **({"level": level} if level in tutor_page.LEVELS else {}),
                     # what it asks for (R-286): the Critic judges the answer against it
                     **({"asks": args["asks"]} if args.get("asks") in tutor_page.EXERCISE_ASKS else {})}
        if kind == "definition" and isinstance(args.get("defines"), str) and args["defines"].strip():
            extra = {"defines": " ".join(args["defines"].split())}           # the notion's name: its Lean name by rule (R-155)
            if why := name_too_long("defines", extra["defines"]):           # a name is refused, never cut (R-111)
                return f"refused: {why}"
        if kind == "assumption" and isinstance(args.get("fixes"), list):     # what it fixes, as written
            extra = {"fixes": [" ".join(str(f).split()) for f in args["fixes"] if str(f).strip()]}
            if why := next((w for f in extra["fixes"] if (w := name_too_long("fixes", f))), None):
                return f"refused: {why}"
        if tutoring and kind == "claim":        # a result the tutor states (R-151): how it stands behind it
            label = args.get("label")
            if label not in tutor_page.RESULT_LABELS:
                return ("refused: on this page a claim is a result you state, and needs label: derived (you prove it in the reply), "
                        "remembered (a standard result, with source and ref) or assumed")
            cites = " ".join(str(args.get("source") or "").split())
            ref = reference.clean(args.get("ref"))
            if label == "remembered" and not (cites or ref):
                return ("refused: a remembered result needs where it is found: source (a book or paper and where in it) and ref "
                        "{authors, title, venue, volume, pages, year, arxiv, doi, zbl}, so that the Librarian can look it up")
            if len(cites) > tutor_page.SOURCE_CHARS:
                return f"refused: source is at most {tutor_page.SOURCE_CHARS} characters"
            extra = {"label": label, **({"cites": cites} if cites and label == "remembered" else {}),
                     **({"publication": ref} if ref and label == "remembered" else {})}
        st_now, by_ref = await rows()
        syl = next((c for c in st_now.get("claims") or [] if c.get("kind") == "syllabus"), None) if tutoring else None
        if syl is not None and kind in tutor_page.TAUGHT_KINDS:
            # a teaching row names its section, so that the syllabus knows what was taught when the tutor leads (R-146)
            sec, n = args.get("section"), len(syl.get("sections") or [])
            if isinstance(sec, str) and sec.strip().isdigit():
                sec = int(sec)
            if isinstance(sec, int) and not isinstance(sec, bool) and 1 <= sec <= n:
                extra = {**(extra or {}), "section": sec}
            elif not (isinstance(sec, str) and sec.strip().lower() == "none"):
                return (f"refused: name the section of the syllabus ({syl.get('ref')}) this row teaches: section, its number "
                        f"from 1 to {n}; or section \"none\" for a row outside the syllabus")
        if task.reviewing:                      # a runaway by its shape: a row identical to one already there
            same = next((c for c in st_now.get("claims") or [] if " ".join((c.get("prose") or "").split()) == " ".join(text.split())), None)
            if same is not None:
                return f"refused: {same.get('ref')} says exactly this already; change it, or write what is new"
        about = _refs(args.get("about")) if kind == "note" else []      # only a note is about rows; elsewhere ignored
        missing = [r for r in about if r not in by_ref]
        if missing:
            return f"refused: {', '.join(missing)} not on this page"
        ref = await put(kind, text.strip(), about if kind == "note" else None, extra)
        if ref.startswith("refused"):
            return ref
        await tick.step(f"wrote {ref}" if kind != "question" else f"asked {ref}")
        if kind == "exercise":
            return (f"{ref} written: an exercise; the mathematician answers it in notes on it, Hints and Check answer are its "
                    "buttons. Do not give its solution unless they ask for it in so many words")
        if tutoring and kind == "claim":
            return (f"{ref} written: name it in the result's heading, e.g. **Proposition 1.2** ({ref})"
                    + ("; the Librarian looks up its reference before your reply is shown" if extra["label"] == "remembered" else
                       "; the workspace formalises and proves it after your reply, from the proof you give under that heading"
                       if extra["label"] == "derived" else ""))
        return f"{ref} written" + (" (a question: the Genius answers it; you follow up when it has)" if kind == "question" else "")

    async def ask(args: dict) -> str:
        return await write({"kind": "question", "text": args.get("text")})

    async def fetch(args: dict) -> str:
        # nothing is fetched here: the reply carries the URL and what a tap fetches, and the mathematician's tap fetches it
        # (R-289); a page the Chair read cannot make it fetch another unasked. The page never waits for the tap.
        from proxy.egress import load_config as egress_config
        from server import page_sources
        url = str(args.get("url") or "").strip()
        r = page_sources.resolve(egress_config(), url)
        if isinstance(r, str):
            return f"refused: {r}"
        if any(f["url"] == url for f in task.fetches):
            return "already proposed in this reply"
        if len(task.fetches) >= FETCHES:
            return f"refused: this reply proposes {FETCHES} fetches already, as many as one may; say what else you would fetch"
        why = " ".join(str(args.get("why") or "").split())[:300]
        task.fetches.append({"kind": "fetch", "url": url, "what": page_sources.describe(r), **({"why": why} if why else {})})
        await tick.step(f"proposed fetching {url[:120]}")
        return (f"proposed: {page_sources.describe(r)}. The mathematician sees it under your reply and taps to fetch it; "
                "once fetched it is a source of the page, which every job reads with source.list, source.get and source.grep. "
                "Do not wait for it, and do not try to read it in this reply: say in a sentence what you will do with it. "
                "Once it is fetched, or fails, you are given a turn of your own to go on; they need not ask")

    async def review(args: dict) -> str:
        # nothing runs here: the reply carries what a tap reviews, and the mathematician's tap starts it (R-290)
        from agents.context import page_sources
        ref = str(args.get("source") or "").strip()
        src = next((s for s in page_sources() if ref in (s.get("ref"), s.get("id"))), None)
        if src is None:
            return f"refused: {ref or 'no source'} is not a fetched source of the page; propose fetching it first with page.fetch"
        path, theorem = str(args.get("path") or "").strip().lstrip("/"), str(args.get("theorem") or "").strip()
        if not path.endswith(".lean") or not theorem or any(c.isspace() for c in theorem):
            return "refused: give the Lean file's path in the source (source.list lists them) and the theorem's Lean name"
        if any(r["sourceId"] == src["id"] and r["path"] == path and r["theorem"] == theorem for r in task.reviews):
            return "already proposed in this reply"
        if len(task.reviews) >= REVIEWS:
            return f"refused: this reply proposes {REVIEWS} reviews already, as many as one may"
        against = str(args.get("against") or "").strip()[:4000]
        task.reviews.append({"kind": "review", "sourceId": src["id"], "source": src["ref"], "path": path[:1000], "theorem": theorem[:300],
                             **({"against": against} if against else {})})
        await tick.step(f"proposed reviewing {theorem[:80]} in {src['ref']}")
        return ("proposed. The mathematician sees it under your reply and taps to start it. The workspace then decides whether "
                "the source is simple enough to check here; if it is, the prover puts the theorem into one file that our "
                "kernel compiles, and the result comes as a notice: what was checked, the statement read back, and the "
                "differences from the source. Otherwise the notice says why and gives a brief for their own coding agent. "
                "Do not wait for it: say in a sentence what the review checks and what it does not (whether the source "
                "builds as published).")

    async def hint(args: dict) -> str:
        text = args.get("text")
        targets = _refs(args.get("rows"))
        if not isinstance(text, str) or not text.strip() or not targets:
            return "refused: the call needs rows (identifiers) and the text of the hint"
        _, by_ref = await rows()
        missing = [r for r in targets if r not in by_ref]
        if missing:
            return f"refused: {', '.join(missing)} not on this page"
        ref = await put("note", text.strip(), targets)
        if ref.startswith("refused"):
            return ref
        await tick.step(f"note {ref} on {', '.join(targets)}")
        return f"{ref} on {', '.join(targets)}: every later job on them is shown it"

    async def section(args: dict) -> str:
        """A section of the margin, asked for in the conversation (R-279): the Chair's title and text, the rows named by
        identifier and set in by the server's fold with their own statements; the server refuses a row another section
        holds (R-280)."""
        title = args.get("title")
        st, by_ref = await rows()
        held = {s["ref"]: s for s in st.get("sections") or []}
        again = str(args.get("replaces") or "").strip().lower().removeprefix("section").strip()
        if again and again not in held:
            return f"refused: no section {again} on this page"
        body = []
        for part in args.get("parts") or []:
            if isinstance(part, str):
                part = {"row": part} if part.strip().lower() in by_ref else {"text": part}
            if not isinstance(part, dict):
                continue
            # a part with both is read in the order of the page: the sentence, then the row it leads into
            if isinstance(part.get("text"), str) and part["text"].strip():
                body.append({"text": part["text"].strip()})
            if isinstance(part.get("row"), str) and part["row"].strip():
                c = by_ref.get(part["row"].strip().lower())
                if c is None:
                    return f"refused: no row {part['row']} on this page"
                body.append({"row": c["id"]})
        if not isinstance(title, str) or not title.strip() or not any("row" in p for p in body):
            return "refused: a section needs a title and parts naming at least one row ({\"row\": \"d6\"}), with your text between them"
        try:
            ev = await bus.append({"type": "section", "id": new_id("sec"), "author": "chair", "chairId": reply_id, "title": title.strip(),
                                   "body": body, **({"replaces": held[again]["id"]} if again else {}),
                                   # written again in the conversation, a section still stands on its editing notes (R-282)
                                   **({"notes": held[again]["notes"]} if again and held[again].get("notes") else {})})
        except RuntimeError as e:               # a row another section holds: the model writes it again or leaves it out
            return f"refused by the page: {str(e).split(': ', 1)[-1]}"
        after = await bus.state()
        made = next((s for s in after.get("sections") or [] if s["id"] == ev.get("id")), None)
        ref = made["ref"] if made else "the section"
        await tick.step(f"section {ref}: {title.strip()}")
        return f"{ref} written: its rows stand in it in this order, each with its own statement and mark; the mathematician removes it by its button"

    async def do(args: dict) -> str:
        verb, ref = args.get("verb"), str(args.get("row") or "").strip().lower()
        verbs = DO_VERBS + (("verify",) if fixing else ())
        if verb == "research":          # R-65: long and costly, so the mathematician's own tap starts it
            return ("refused: a research task starts only on the mathematician's tap. Propose it in your reply's actions: "
                    '{"propose": "research", "row": "<ref>", "question": "<what to find, optional>"}')
        if verb not in verbs:
            return f"refused: verb must be one of {', '.join(verbs)}"
        if verb == "report":
            return await report(args)
        st, by_ref = await rows()
        c = by_ref.get(ref)
        if c is None:
            return f"refused: no row {ref or '(none named)'} on this page"
        kind = c.get("kind") or "claim"
        if verb == "verify" and not (c.get("proposedBy") == "chair" and kind == "claim" and c.get("label") == "derived"):
            return f"refused: {ref} is not a derived result of the tutor's; verify checks those only"
        if kind == "note":
            return f"refused: {ref} is a note; a note is not worked on, it steers the jobs on the rows it is about"
        if kind in ("syllabus", "exercise"):
            return (f"refused: {ref} is {'the syllabus' if kind == 'syllabus' else 'an exercise'}; "
                    + ("its buttons are the mathematician's" if kind == "syllabus" else "Check answer and Hints are the mathematician's taps, on their answer"))
        if verb in ("formalise", "reformalise") and kind == "definition":
            pass                                # a definition row's own Lean (R-155)
        elif verb in ("formalise", "reformalise", "attack") and kind not in ATTACKABLE:
            return (f"refused: {ref} is a {kind}; only a claim or an example can be {'attacked' if verb == 'attack' else 'formalised'}. "
                    f"Write it as a claim first (page.write) and {verb} that")
        rec = c.get("record") or {}
        par = next((x for x in st["claims"] if x["id"] == c.get("planOf")), None) if verb == "formalise" and not rec.get("statement") else None
        if par and not (par.get("record") or {}).get("statement") and ((par.get("record") or {}).get("plan") or {}).get("replyId") == c.get("replyId"):
            # a plan's step goes through its parent, in one call that gives every step the same names (step by step,
            # each formalisation would bring its own definitions)
            if any(n.get("lane") == "formal" for n in (par.get("record") or {}).get("notes") or []):
                return f"{ref} is being formalised with its plan, on {par.get('ref')}; you follow up when that has ended"
            c, ref, rec = par, par.get("ref") or ref, par.get("record") or {}
        if verb == "formalise" and rec.get("statement"):
            return f"refused: {ref} already has a statement; read it (page.get) and reformalise with a hint (page.hint) if it misses"
        if verb == "reformalise" and not rec.get("statement"):
            return f"refused: {ref} has no statement yet; formalise it"
        if verb in ("formalise", "reformalise") and _signed(c) and kind != "definition":
            return f"refused: {ref}'s statement is signed; only the mathematician changes a signed statement"
        if verb == "reformalise":               # a runaway shows by its shape, not its number: a third rewrite of one row
            n = task.rewrites.get(c["id"], 0)
            if n >= 2:
                return (f"refused: you have written {ref} again twice in this task; say what still differs and let the "
                        "mathematician answer before a third")
            task.rewrites[c["id"]] = n + 1
        if verb == "prove" and not _signed(c):
            return (f"refused: {ref}'s current statement is not signed; a proof search follows the mathematician's signature. "
                    "End the task with the statement for them to read and sign")
        lane = lane_of(verb)
        if any(n.get("lane") == lane for n in rec.get("notes") or []):
            return f"refused: {ref} is already being worked on there; say so, and that you will follow up"
        if (running := row_busy({c["id"]}, lane)):
            return f"refused: {ref} is already being worked on ({running}); say so, and that you will follow up"
        if counts["jobs"] >= jobs:
            return f"refused: this task has started {jobs} jobs, the most it may; say what is left in your reply"
        t0 = int(time.time() * 1000)
        rid = new_id("rq")
        waits = TAP_ANSWERS.get()
        answer = None
        if waits is not None:
            answer = waits[rid] = asyncio.get_running_loop().create_future()
        try:
            req = await bus.append({"type": "request", "id": rid, "claimId": c["id"], "verb": verb, "author": "chair",
                                    "by": "chair", "chairId": reply_id, **({"fresh": True} if verb == "verify" else {})})
        except RuntimeError as e:                # the server's refusal is the Chair's to read, not the end of its turn
            if waits is not None:
                waits.pop(rid, None)
            return f"refused by the page: {str(e).split(': ', 1)[-1]}"     # e.g. a held row
        if answer is not None:
            # "started" only on the driver's word: a lane that became busy leaves the tap undone
            try:
                said = await asyncio.wait_for(asyncio.shield(answer), TAP_ANSWER_S)
            except asyncio.TimeoutError:
                said = "started"                # the driver is busy: the tap stands in the log, and it will read it
            finally:
                waits.pop(rid, None)
            if said == "left":
                return f"not started: {ref} became busy on that lane just now; its job goes on. Say so, and that you will follow up"
        counts["jobs"] += 1
        task.acting = True
        task.started.append({"verb": verb, "row": ref, "claimId": c["id"], "requestId": req["id"], "t0": t0,
                             "statementId": (rec.get("statement") or {}).get("id")})
        why = args.get("why") if isinstance(args.get("why"), str) and args["why"].strip() else ""
        doing = {"formalise": "formalising", "reformalise": "formalising again", "ideas": "ideas on", "literature": "looking up",
                 "test examples": "testing examples of", "attack": "attacking", "prove": "proving",
                 "verify": "checking again"}[verb]
        await tick.step(f"{doing} {ref}" + (f": {why.strip()}" if why else ""))
        return f"started: {verb} on {ref}; you follow up when it has ended"

    async def report(args: dict) -> str:
        """The page written up as a technical report (artifact mode): a job of its own on the lane `report`,
        which this Chair writes, the Critic reads and the server compiles; the Report button's tap, made by the Chair."""
        st = await bus.state()
        busy = next((r for r in st.get("reports") or [] if r.get("status") in ("requested", "running", "asking")), None)
        if busy:
            return f"refused: a report is already {busy['status']}; it ends on its own, the mathematician sees it on the strip"
        if counts["jobs"] >= jobs:
            return f"refused: this task has started {jobs} jobs, the most it may; say what is left in your reply"
        rid = new_id("rp")
        sources = args.get("sources") is True          # the bundle without its PDF, when the mathematician said yes to that
        try:
            await bus.append({"type": "report", "id": rid, "reportId": rid, "status": "requested", "author": "chair", "by": "chair",
                              **({"sources": True} if sources else {})})
        except RuntimeError as e:
            # no TeX (server/app.tex_missing): nothing was spent; the mathematician chooses to install it or to have the sources
            return (f"refused: {e}. Tell the mathematician, and offer the report's sources without a PDF "
                    "(page.do report with sources true) only if they want it now")
        counts["jobs"] += 1
        task.acting = True
        await tick.step("writing the page up as a report")
        return ("started: the report is written as a job of its own (an outline, then its sections, then the Critic's reading); "
                "it may ask the mathematician about the story first, in this conversation. The page's Report button shows it "
                "and downloads it when it is done")

    async def syllabus(args: dict) -> str:
        """The tutor's syllabus (R-146): a row of its own, once a page, which no job is told; each section has the
        mathematician's buttons, Teach me this and An exercise on this. With it, the learning plan the intake ended in,
        a `plan` event on the row."""
        plan = None
        if args.get("plan") is not None:
            plan, why = tutor_page.clean_plan(args["plan"])
            if why:
                return f"refused: {why}"
        secs = args.get("sections")
        if isinstance(secs, str):
            secs = [s for s in re.split(r"\n+", secs) if s.strip()]
        if not isinstance(secs, list) or not secs:
            return "refused: the call needs sections, a list of one-line sections in order"
        secs = [re.sub(r"^\s*(§?\d+[.)]\s*)", "", " ".join(str(s).split()))[:tutor_page.SECTION_CHARS] for s in secs if str(s).strip()]
        if not 1 <= len(secs) <= tutor_page.SECTIONS_MAX:
            return f"refused: a syllabus has 1 to {tutor_page.SECTIONS_MAX} sections"
        st, _ = await rows()
        old = next((c for c in st.get("claims") or [] if c.get("kind") == "syllabus"), None)
        if old is not None:
            return f"refused: the page has its syllabus, {old['ref']}; it is written once"
        text = "Syllabus\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(secs, 1))
        ref = await put("syllabus", text, None, {"sections": secs})
        if ref.startswith("refused"):
            return ref
        await tick.step(f"wrote the syllabus, {ref}")
        # "Just start" before any answer: the defaults, held here, not a plan the model filled from the subject (R-146)
        defaults = tutor_page.just_started(await bus.events())
        if defaults:
            plan = dict(tutor_page.DEFAULT_PLAN)
        if plan is not None:
            _, by_ref = await rows()
            await bus.append({"type": "plan", "id": new_id("pl"), "claimId": by_ref[ref]["id"], "author": "chair",
                              "chairId": reply_id, "plan": plan})
        return (f"{ref} written: the syllabus, {len(secs)} sections; no other agent is told it"
                + ("; the learner tapped Just start without answering: the default plan is recorded (no goal, "
                   "nothing left out, no prerequisites; pace step, proof sketches, exercises at the end of a section), "
                   "not the plan you gave; say so in one line, with how to change it (tell you a goal, or ask slower, "
                   "full proofs, more exercises)" if defaults else
                   "; the learning plan is recorded on it" if plan is not None else
                   "; no plan given: the defaults hold (page.plan records one)"))

    async def set_plan(args: dict) -> str:
        """The learning plan changed (R-146): a new `plan` event on the syllabus row; the older stays in the log."""
        st, _ = await rows()
        syl = next((c for c in st.get("claims") or [] if c.get("kind") == "syllabus"), None)
        if syl is None:
            return "refused: the page has no syllabus yet; give the plan with page.syllabus"
        raw = args.get("plan") if isinstance(args.get("plan"), dict) else {k: v for k, v in args.items() if k != "plan"}
        plan, why = tutor_page.clean_plan({**(syl.get("plan") or {}), **raw})
        if why:
            return f"refused: {why}"
        await bus.append({"type": "plan", "id": new_id("pl"), "claimId": syl["id"], "author": "chair", "chairId": reply_id,
                          "plan": plan})
        await tick.step("changed the learning plan")
        return f"the plan on {syl['ref']} is now: {tutor_page.plan_lines(plan)}"

    latex = "LaTeX between dollars, written as LaTeX is written"
    plan_doc = ("object", "The learning plan: {goal: one line, out: [what is left out], prerequisites: [{name, state: solid | "
                "rusty | new}], pace: step | section, proofs: full | sketch | statement, exercises: each | section | asked}.")
    tutor_tools = [Tool("page.syllabus", syllabus, description="The syllabus of this tutor page, once: a row of its own with a button "
                        "per section; no other agent is told it. With it, the learning plan the intake ended in.",
                        parameters=params(("sections",), sections=("array", "The sections in order, each one line; a refresher "
                                                                     f"section begins with \"{tutor_page.REFRESHER}\"."),
                                          plan=plan_doc)),
                   Tool("page.plan", set_plan, description="Change the learning plan on the syllabus row, when the learner asks: "
                        "the fields given replace the plan's, the rest stay.",
                        parameters=params(("plan",), plan=plan_doc))] if tutoring else []
    return tutor_tools + [Tool("page.write", write, description="Write a row on the page at once, in the margin; "
                 "answers with its identifier.",
                 parameters=params(("kind", "text"), kind="definition, assumption, claim, example, note or question" + (", or exercise" if tutoring else ""),
                                   text=f"The row, {latex}.",
                                   about=("array", "For a note: the identifiers of the rows it steers."),
                                   defines="For a definition: the name of the notion it defines, as written ($r$, fractal dimension).",
                                   fixes=("array", "For an assumption: the objects it fixes, as written ($a$, $p$); none when it "
                                          "only assumes something of objects fixed earlier."),
                                   **({"section": "For an exercise, and once the syllabus is written for a definition, example, "
                                                  "claim or note: the number of the syllabus section it belongs to, from 1; "
                                                  "\"none\" for a row outside the syllabus.",
                                       "level": "For an exercise: easy, medium or hard.",
                                       "asks": "For an exercise: object when it asks for an object or a value (give, compute, "
                                               "which, find), argument when it asks for an argument (show, prove, explain why).",
                                       "label": "For a claim, a result you state: derived (you prove it in the reply), remembered "
                                                "(a standard result) or assumed.",
                                       "source": "For a remembered result: the book or paper and where in it, e.g. Ireland-Rosen, Ch. 3, Prop. 3.4.1.",
                                       "ref": ("object", "For a remembered result: the publication's parts {authors, title, venue, "
                                               "volume, pages, year, arxiv, doi, zbl}, as many as you know.")} if tutoring else {}))),
            Tool("page.ask", ask, description="Write the mathematician's request on the page as a question row, which the Genius answers "
                 "and, with the Experimenter, draws.", parameters=params(("text",), text=f"The request as a question, in their words, {latex}.")),
            Tool("page.fetch", fetch, description="Propose fetching a URL as a source of the page: a file, a directory or a "
                 "whole repository on a repository host (at a fixed commit), an archive, or any other page or file. Nothing is "
                 "fetched until the mathematician taps it; use it when they point you at material on the web that is not a paper.",
                 parameters=params(("url",), url="The URL as the mathematician gave it, or as you found it.",
                                   why="Optional: a few words on what you will do with it.")),
            Tool("page.review", review, description="Propose reviewing a theorem of a fetched Lean source: whether a single-file "
                 "version of it compiles on our kernel, with its statement read back. Nothing runs until the mathematician taps it.",
                 parameters=params(("source", "path", "theorem"), source="The source, s1, s2 …", path="The Lean file the theorem is in, "
                                   "as source.list gives it.", theorem="The theorem's Lean name, as the file declares it.",
                                   against="Optional: the statement as a paper of the page gives it, to compare with.")),
            Tool("page.hint", hint, description="A note on rows, shown to every later job on them and to the mathematician.",
                 parameters=params(("rows", "text"), rows=("array", "The identifiers of the rows."), text="What a job on these rows must take into account.")),
            Tool("page.section", section, description="Group rows of the margin into a section, when the mathematician "
                 "asks for it (never on your own): a title, then the parts in order, each a row by its identifier or a sentence of yours "
                 "that connects them. The server sets each row in with its own statement and mark, so do not restate a row in your "
                 "text. A row stands in one section; to change a section, write it again with replaces.",
                 parameters=section_params(latex)),
            Tool("page.do", do, description="Start a job on a row at once, as a tap of yours; or write the page up as a report (verb report, no row).",
                 parameters=params(("verb",), verb="formalise, reformalise, ideas, literature, test examples, attack, prove (a signed statement only), "
                                   + ("verify (during Fix: a derived result of the tutor's stated again, read by the Critic and proved, on the page's current models), " if fixing else "")
                                   + "or report (the whole page written up as a technical report with its programs and proofs; no row)",
                                   row="The row's identifier, such as c6 (not for report).",
                                   sources=("boolean", "For report only: true for the report's sources without a PDF, when "
                                            "there is no TeX and the mathematician wants them anyway."),
                                   why="Optional: a few words for the mathematician on why, e.g. the read-back dropped uniqueness."))]
    # no page.wait: the Chair never waits on a job it started; it replies,
    # stays free for the conversation, and follows up when the work has ended (follow_up)


def failure_words(why: str | None) -> str:
    """What the thread says when no answer came: plain words, the technical reason (such as a reply that was all
    reasoning) left to the log, and which limit it was."""
    w = (why or "").lower()
    if "reasoning" in w:
        return "I thought about that for too long and wrote no answer. Ask again, perhaps about one row at a time."
    if "ceiling" in w and "$" in w:
        return f"That reached the money one answer may spend ({why.split('ceiling reached: ', 1)[-1]}). Ask again more narrowly."
    if "ceiling" in w:
        return "That took longer than one answer may. Ask again more narrowly."
    return "No answer came this time (the model did not reply). Please ask again."


def section_params(latex: str) -> dict:
    """page.section's parameters: its parts are objects, a row by identifier or a sentence of the Chair's."""
    p = params(("title", "parts"), title="The section's title, a few words.",
               parts=("array", f"In order: {{\"row\": \"d6\"}} for a row, {{\"text\": \"...\"}} for your connecting text ({latex})."),
               replaces="Optional: the section written again, such as s1.")
    p["properties"]["parts"]["items"] = {"type": "object", "properties": {"row": {"type": "string"}, "text": {"type": "string"}}}
    return p


def started_text(text: str, ref: str) -> str:
    """What a follow-up is told a row the Chair wrote said: its start, the cut naming the row, which `page.get` reads
    whole (R-111)."""
    return marked(text, 500, f"page.get {ref} reads it whole")


def rows_block(state: dict) -> str:
    """The rows as they stand, in the margin's order, with their marks, small print, warning signs, flags and notes."""
    out = []
    for c in sorted(state.get("claims") or [], key=lambda c: c.get("place", 0)):
        r = c.get("record") or {}
        line = f"{c.get('ref')} [{assumed(c) or ' + '.join(c.get('marks') or ['open'])}] {c.get('kind') or 'claim'}: {_clip(c.get('prose'), 300)} · {c.get('smallPrint') or ''}"
        if c.get("kind") == "syllabus" and c.get("sections"):
            done = set(c.get("taught") or [])
            line += " · sections: " + "; ".join(f"{i + 1}. {s}{' (taught)' if i in done else ''}" for i, s in enumerate(c["sections"]))
            line += " · the learning plan: " + tutor_page.plan_lines(c.get("plan")).replace("\n", " ")
        if c.get("kind") == "note":
            line += f" · applies to {c.get('appliesTo') if isinstance(c.get('appliesTo'), str) else ', '.join(c.get('appliesTo') or [])}"
        if r.get("fault"):
            line += f" · ⚠ {r['fault'].get('agent')} failed: {_clip(r['fault'].get('error') or r['fault'].get('text'), 100)}"
        for b in r.get("blamed") or []:
            line += f" · ⚑ {b['ref']}'s answer finds this row at fault"
        out.append(line)
    secs = state.get("sections") or []
    if secs:                            # the margin's sections as they stand, so that a new one does not take their rows
        by_id = {c["id"]: c.get("ref") for c in state.get("claims") or []}
        out.append("Sections of the margin (page.section writes one; a row stands in one section):")
        # named "section s1" here and in the timeline: a timeline line (s<seq>) and a plan's step (s2) share the letter
        out += [f"section {s['ref']} \"{s['title']}\": {', '.join(by_id.get(r, '?') for r in s['rows'])}" for s in secs]
    return "\n".join(out) or "(no rows)"


def said(s: dict) -> str:
    """A message as the Chair reads it: a spoken one is the speech recogniser's transcript, marked as such (no
    condensing; an older spoken message's condensed text is set aside for its transcript)."""
    if s.get("source") == "voice" and (s.get("transcript") or s.get("text")):
        return "(spoken) " + (s.get("transcript") or s["text"])
    return s.get("text") or ""


def thread_block(thread: list[dict], *, chair: str = "Chair", mine: bool = True) -> str:
    """The conversation before the messages of this turn, every turn whole (R-111: the Chair has no tool that reads an
    older turn); a turn the mathematician stopped, and why, said as such. `chair` names who replied in it and `mine`
    whether that was the reader: the Chair beside a lesson reads the tutor's conversation as another's (R-284)."""
    def who(e):
        if e["type"] == "stop":
            return "(The mathematician stopped your answer to this)" if mine else f"(The mathematician stopped the {chair.lower()}'s answer to this)"
        if e["type"] == "say" and e.get("stopReason"):
            return "Mathematician, on why they stopped you" if mine else f"Mathematician, on why they stopped the {chair.lower()}"
        if e.get("role") == "notice":
            return "(A notice of the workspace's, not yours)"
        return "Mathematician" if e["type"] == "say" else ("Critic" if e.get("role") == "critic" else chair)
    lines = []
    for e in thread:
        text = said(e) if e["type"] == "say" else e.get("text")
        lines.append(who(e) if e["type"] == "stop" else f"{who(e)}: {text}")
    return "\n".join(lines) or "(this is the first message)"


def task_budget(steps: int, writes: int, jobs: int, reviewing: bool = False) -> tuple[str, str]:
    """The task's counts as the Chair is told them, (in the text form, in the native form): the steps, and the rows
    written and the jobs started among them (`task_tools`); nothing in a reviewed change, which counts none of them."""
    if reviewing:
        return "", ""
    of = f"of them at most {writes} rows written and {jobs} jobs started"
    return f"; at most {steps} in all, {of}", f", at most {steps} calls in all, {of}"


def turn_messages(events: list[dict], state: dict, earlier: list[dict], says: list[dict], *, page_calls: int,
                  task_steps: int = TASK_STEPS, task_writes: int = TASK_WRITES, task_jobs: int = TASK_JOBS,
                  reviewing: bool = False, aside: bool = False) -> list[dict]:
    """What a turn is given: how the workspace works, the timeline, the rows, the conversation, the messages. On a tutor
    page the skill's register and scope take the place of the Chair's own, and the conversation is the lesson's. An
    `aside` there (R-284) is the Chair's own turn beside the lesson: its own register and scope, the lesson given as the
    tutor's conversation, and its own conversation with the mathematician."""
    on_tutor = tutor_page.is_tutor(state)
    aside = aside and on_tutor
    sk = skill() if on_tutor and not aside else None
    told, told_native = task_budget(task_steps, task_writes, task_jobs, reviewing)
    system = CHAIR.format(page_tools=page_tools_block(page_calls), task_budget=told, task_budget_native=told_native,
                          register=sk["register"] if sk else CHAIR_REGISTER, scope=sk["scope"] if sk else CHAIR_SCOPE)
    if aside:
        system += "\n\n" + CHAIR_ASIDE.format(subject=(state.get("page") or {}).get("subject"))
    if sk:
        page = state.get("page") or {}
        system += (f"\n\nThis tutor page's subject: {page.get('subject')}."
                   + (f" It was opened from page {page['origin']['page']} of this board" + (f" (its paper {page['origin']['paper']})" if page["origin"].get("paper") else "")
                      + "; page.get p<page>/<row> reads that page's rows." if page.get("origin") else ""))
    system += "\n\n# The text on how the workspace works\n\n" + WORKSPACE
    kept = lessons.fold(lessons.load())
    if kept["feed"] and (mine := lessons.active(kept, "Chair")):
        system += "\n\n" + lessons.block(mine)      # the Chair's own kept lessons
    stopped = any(s.get("stopReason") for s in says)
    now = "\n".join(("(why they stopped your last answer) " if s.get("stopReason") else "") + said(s) for s in says)
    if stopped:
        now += "\n(They stopped your previous answer; take their reason into account.)"
    from agents.context import papers_block
    from server.papers import live
    from agents.context import sources_block
    papers = "\n\n".join(x for x in (papers_block(live(state.get("papers") or [])), sources_block(state.get("sources") or [])) if x)
    from server.review import brief
    change = brief(state, events)
    running = "\n".join(at_work_lines(others_only=False)) or "(nothing)"
    off = off_line()
    user = (f"The page's history:\n{timeline(events, cap_chars=limit('timeline'))}\n\nThe rows as they stand now:\n{rows_block(state)}\n\n"
            f"At work on this page right now:\n{running}\n\n"
            + (f"The change under review, as code reads it:\n{change}\n\n" if change else "")
            + (f"{papers}\n\n" if papers else "")
            + (f"{off}\n\n" if off else "")
            + (f"The lesson so far, the tutor's conversation with the mathematician:\n"
               f"{thread_block(tutor_page.lesson(state.get('thread') or []), chair='Tutor', mine=False)}\n\n"
               f"Your conversation with the mathematician beside the lesson, so far:\n{thread_block(earlier)}\n\n" if aside
               else f"The conversation so far:\n{thread_block(earlier)}\n\n")
            + ("Now, not from the mathematician:\n" if any(s.get("followup") for s in says) else "The mathematician says now:\n") + now)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


async def _told(bus, *, verb: str, status: str, state: dict, prompt: str, used: list[dict], spent: Spent, calls: int, model: str,
                reply: str | None = None, skill_of: dict | None = None) -> None:
    claims = state.get("claims") or []
    await bus.append({"type": "told", "id": new_id("td"), "claimId": "", "author": "driver", "lane": "chair", "agent": "Chair", "verb": verb,
                      "status": status[:200], "told": {"index": [c["ref"] for c in claims if c.get("ref")][:200], "definitions": [
                          c["ref"] for c in claims if c.get("kind") == "definition"][:200], "notes": [c["ref"] for c in claims if c.get("kind") == "note"][:200],
                          "chars": len(prompt), **({"papers": refs} if (refs := [p["ref"] for p in state.get("papers") or []
                                                                                 if p.get("ref") and not p.get("forgotten") and p.get("state") in ("reading", "ready")]) else {})},
                      # the reply's whole size (not the summary's), what was read of it and its handle
                      "pulled": [{"tool": u["tool"], "args": u["asked"], "chars": u.get("chars", len(u.get("summary") or "")),
                                  **{k: u[k] for k in ("read", "handle", "kind") if u.get(k) is not None}} for u in used],
                      "calls": calls, "cost": round(spent.usd, 5), "seconds": round(spent.seconds, 1), "models": model[:300], "prompt": prompt,
                      **({"reply": reply} if reply is not None else {}),
                      **({"skill": {"name": skill_of["name"], "sha": skill_of["sha"]}} if skill_of else {})})


def missing_rows(text: str, state: dict, asked: str = "", events: list[dict] | None = None) -> list[str]:
    """Rows a reply names that were never written on the page, mathematics between dollars and the ```actions block left
    out: a reply must not say a row is up when nothing was written. A row forgotten since is not one of them: the Chair is
    given the history and rightly speaks of it, and being sent back for naming one makes it write defensive asides.
    Identifiers are never reused (server/refs.py), so every one the page ever gave counts as written."""
    prose = re.sub(r"\$\$.*?\$\$|\$[^$]*\$|```.*?```", " ", text or "", flags=re.S)
    here = {c.get("ref") for c in state.get("claims") or []} | set(_REF.findall(asked))     # a row the message itself names
    here |= set(refs_of(events or []).values())
    out = []
    for r in _REF.findall(prose):
        if r not in here and r not in out:
            out.append(r)
    return out


_HEADING = re.compile(r"(?m)^[ \t>]*\*\*(?:Theorem|Proposition|Lemma|Corollary)\b[^\n]*")   # a result stated as a textbook heads it
# where what is said under a result's heading ends: the next result, definition, example or section; a **Proof.** is not one
_NEXT_HEADING = re.compile(r"(?m)^[ \t>]*(?:#|\*{1,2}(?:Theorem|Proposition|Lemma|Corollary|Definition|Examples?|Non-examples?|Remarks?|"
                           r"Exercises?|Notation|What comes next)\b)")


def results_of(state: dict) -> dict[str, dict]:
    """The rows of the tutor's stated results (R-151), by identifier: chair claims carrying a label."""
    return {c["ref"]: c for c in state.get("claims") or [] if c.get("ref") and c.get("proposedBy") == "chair"
            and c.get("kind") == "claim" and c.get("label")}


def bound_results(text: str, state: dict) -> tuple[list[dict], list[str]]:
    """Each Theorem, Proposition, Lemma or Corollary heading of a tutor reply and the rows it names (R-151): a result in
    several parts names a row for each, **Proposition 2.3** (c4, c5, c6). The rows named, in the reply's order, and the
    headings that name none, as the reply calls them ("Proposition 2.2"). Checked in code, so that nothing the tutor
    states goes unchecked by being left off the page as prose only."""
    rows = results_of(state)
    named, unbound = [], []
    for m in _HEADING.finditer(text or ""):
        line = m.group(0)
        hits = [rows[r] for r in _REF.findall(line) if r in rows]
        for h in hits:
            if h not in named:
                named.append(h)
        if not hits:
            head = re.match(r"[ \t>]*\*\*([^*]+)\*\*", line)
            unbound.append(" ".join((head.group(1) if head else line.strip("*> \t")).split()).rstrip(".:")[:80])
    return named, unbound


def result_section(text: str, ref: str) -> str:
    """What a reply says under the heading that names row `ref`, up to the next heading: the tutor's proof of a derived
    result as the mathematician read it, which the prover is briefed with (R-153)."""
    for m in _HEADING.finditer(text or ""):
        if ref in _REF.findall(m.group(0)):
            rest = text[m.end():]
            nxt = _NEXT_HEADING.search(rest)
            return (m.group(0).strip() + "\n" + (rest[: nxt.start()] if nxt else rest)).strip()      # whole: the prover reads it
    return ""


def to_sign(task: Task, state: dict) -> list[dict]:
    """A task that formalised ends with the statement and a button to it: the signature is the mathematician's."""
    by_id = {c["id"]: c for c in state.get("claims") or []}
    out, seen = [], set()
    for s in task.followed + task.started:
        c = by_id.get(s.get("claimId"))
        if s.get("verb") in ("formalise", "reformalise") and c and (c.get("record") or {}).get("statement") and not _signed(c) \
                and c["ref"] not in seen:
            seen.add(c["ref"])
            out.append({"kind": "show", "row": c["ref"]})
    return out


def skill(name: str = "tutor") -> dict:
    """A skill's two sections (agents/skills/<name>.md): `register` and `scope`, which take the place of
    CHAIR_REGISTER and CHAIR_SCOPE on the pages it is for, and its name and hash for the told record."""
    import hashlib
    text = (SKILLS / f"{name}.md").read_text(encoding="utf-8")
    parts = dict(re.findall(r"^## (\w+)\n(.*?)(?=^## |\Z)", text, re.S | re.M))
    return {"name": name, "sha": hashlib.sha256(text.encode()).hexdigest()[:12],
            "register": parts["Register"].strip(), "scope": parts["Scope"].strip()}


def named_tools(db=None) -> list[Tool]:
    """`named.search` and `named.get` (the tutor's): the Librarian's index of named theorems (ProofWiki via
    NaturalProofs, corpus/names.py), read-only, each entry with its url and licence, which a quotation must carry."""
    from corpus import names

    def entry(e: dict, full: bool) -> str:
        head = f"{e['title']} ({e.get('kind') or 'entry'}) · {e.get('url') or ''} · licence: {e.get('licence') or names.LICENCE['pw']}"
        return head + ("\n" + (e.get("text") or "") if full else "\n" + _clip(e.get("text"), 240))

    async def search(args: dict):
        q = str(args.get("query") or "").strip()
        if not q:
            raise ValueError("the call needs query, words or a theorem's name")
        if not names.available(db):
            return "The index of named theorems is not on this machine."
        hits = names.search(q, k=8, db=db)
        return Out("\n\n".join(entry(e, False) for e in hits) or "Nothing in the index matches.", "other")

    async def get(args: dict):
        title = str(args.get("title") or "").strip()
        if not title:
            raise ValueError("the call needs title, an entry's exact title as named.search gave it")
        if not names.available(db):
            return "The index of named theorems is not on this machine."
        hits = names.find(title, db=db)
        return Out(entry(hits[0], True), "other") if hits else f"No entry titled {title!r}; named.search finds titles."

    return [Tool("named.search", search, counted=False, kind="other", description="The index of named theorems (ProofWiki): titles "
                 "with their source and licence.", parameters=params(("query",), query="Words, or a theorem's name.")),
            Tool("named.get", get, counted=False, kind="other", description="One entry of the index of named theorems in full, with "
                 "its url and licence, which a quotation of it must carry.", parameters=params(("title",), title="The entry's exact title."))]


def drawing_tools(bus, sandbox, llm, experimenter_llm, figure_kw: dict | None = None, *, log=print) -> list[Tool]:
    """`draw` and `experimenter.plot` for the tutor: a figure as ink beside a row it wrote, placed by the server
    (R-83); the diagram on the Chair's model, the plot on the Experimenter's. It carries no mark."""
    from agents import figure

    def tool(kind: str, author: str, model):
        async def run(args: dict) -> str:
            ref, task = str(args.get("row") or "").strip().lower(), str(args.get("task") or "").strip()
            if not task:
                raise ValueError("the call needs task, what the figure shows")
            if sandbox is None or model is None:
                return "No sandbox or no model is configured to draw on this machine."
            st = await bus.state()
            c = next((c for c in st.get("claims") or [] if c.get("ref") == ref), None)
            if c is None:
                return f"refused: no row {ref or '(none named)'} on this page; write the row first (page.write), then draw beside it"
            res = await figure.make_figure(model, sandbox, task, kind=kind, log=log, **(figure_kw or {}))
            if res["figure"] is None:
                return f"No figure: {res['problem']}"
            fref, why = await figure.put_on_page(bus, c["id"], res, author=author, log=log, task=task)
            return f"refused by the page: {why}" if fref is None else f"Drawn as {fref} beside {ref}: “{res['figure']['caption']}”."
        return run

    return [Tool("draw", tool("diagram", "chair", llm), description="A diagram drawn as ink beside a row you wrote.",
                 parameters=params(("row", "task"), row="The row it goes with.", task="What the diagram shows, precisely.")),
            Tool("experimenter.plot", tool("plot", "experimenter", experimenter_llm), description="A plot computed and drawn as ink "
                 "beside a row you wrote.", parameters=params(("row", "task"), row="The row it goes with.", task="What to plot, precisely."))]


def lessons_tool(path=None) -> Tool:
    """`lessons.search {query}` (server/lessons.py): the lessons the mathematician kept, on every board, active
    ones only. Read-only: the server alone writes the store."""
    async def run(args: dict):
        query = str(args.get("query") or "").strip()
        state = lessons.fold(lessons.load(path))
        hits = lessons.search(state, query)
        if not hits:
            return "No kept lesson matches." if lessons.active(state) else "No lessons are kept yet."
        return Out("\n\n".join(f"{lessons.line(l)}\n{l['body']}" for l in hits), "other")
    return Tool("lessons.search", run, counted=False, kind="other", description="Lessons the mathematician kept from earlier "
                "sessions, on every board: what fell short before, and how it was got round.",
                parameters=params((), query="Words to look for; empty lists the newest."))


def python_tool(bus, sandbox, *, wall_s: float = 60, log=print) -> Tool:
    """`page.python {code}`: a program over a read-only copy of the page's
    records, in the sandbox on a machine the author controls (agents/records_copy.py). `sandbox` is None when the only
    sandbox allowed is outside those machines: the records stay where the workspace runs (invariant 6), and the tool says so.
    The copy is made once per turn, at the first call."""
    copy: dict = {}

    async def run(args: dict):
        code = args.get("code")
        if not isinstance(code, str) or not code.strip():
            raise ValueError("the call needs code, a Python program that prints what it finds")
        if sandbox is None:
            return ("Python over the records is off: no sandbox on a machine you control is configured, and the page's records "
                    "do not leave those machines.")
        if not copy:
            st = await bus.state()
            copy.update(records_copy.files(await bus.events(), st, board=getattr(bus, "board", ""), page=getattr(bus, "page", "")))
        rep = await sandbox.run(code, language="python", wall_s=wall_s, files=copy)
        if rep.get("exit") is None:
            return f"The program did not run: {rep.get('error') or 'the sandbox refused it'}."
        out = (rep.get("stdout") or "") + (f"\n--- stderr ---\n{rep['stderr']}" if (rep.get("stderr") or "").strip() else "")
        killed = {"timeout": f"killed at the wall clock ({int(wall_s)} s)", "oom": "killed at the memory cap", "disk": "killed: it wrote too much"}.get(rep.get("killed"))
        head = f"exit {rep.get('exit')}" + (f", {killed}" if killed else "") + "\n"
        return Out(head + (out or "(it printed nothing)"), "python")

    return Tool("page.python", run, counted=False, kind="python", description="Run a Python program over read-only copies of this "
                "page's records and print what you find. " + records_copy.HELP,
                parameters=params(("code",), code="The program; it prints what it finds."))


def costs_tool(bus) -> Tool:
    """`page.costs {ref?}`: what a row cost and why, from the records (agents/context.cost_lines): its jobs,
    stopped and failed ones included, the money by purpose, the searches' turns, the Lean errors they kept hitting, its
    hidden steps and what a stop cut; without a row, the page's money by row and what was spent on none."""
    async def run(args: dict):
        from agents.context import cost_lines
        ref = str(args.get("ref") or "").strip() or None
        return Out(cost_lines(await bus.events(), await bus.state(), ref), "other")
    return Tool("page.costs", run, counted=False, kind="other", description="What a row cost and why: each of its jobs with its "
                "status, calls, money and seconds (stopped and failed ones too), the money by purpose (the prover's turns, the "
                "planner's sheets and toolkits, the Critic's attacks, …), its proof searches, the Lean errors that kept coming "
                "back and the names Lean did not find with the names near them in Mathlib, each hidden step with its searches "
                "and whether it ended by itself or a stop cut it, doing what. Without a row: the page's money by row, and what "
                "was spent on no row.",
                parameters=params((), ref="The row, such as c3; empty for the whole page."))


def consent_tool(bus) -> Tool:
    """`settings.consent {component}`: what the mathematician asked for needs a component that is off, so the notice with the
    link to its check-mark goes into the conversation (agents/notices.py, R-107). It never turns anything on."""
    from agents import notices
    from server import consent
    names = [c for c in consent.COMPONENTS if c not in ("telemetry", "updates", "mcp")]

    async def run(args: dict) -> str:
        c = str(args.get("component") or "").strip()
        if c not in names:
            raise ValueError(f"the call needs component, one of {', '.join(names)}")
        label = consent.COMPONENTS[c]["label"]
        if consent.load().get(c):
            return f"{label}: the check-mark is on already. If something is not possible, it is for another reason."
        new = await notices.write(bus, c)
        return (f"{consent.off(c)}\n" + ("A notice that says so" if new else "An earlier notice in the conversation says so")
                + ("" if consent.off(c).reason else ", with a link to the check-mark") + ". Say in one sentence that it is off; only the "
                "mathematician can allow it, so do not try it another way.")
    return Tool("settings.consent", run, counted=False, kind="other", description="When what the mathematician asks for needs a "
                "component that is off (the check-marks that are off are listed with the page), such as a web search: puts a notice "
                "with a link to its check-mark in the conversation. It does not turn it on.",
                parameters=params(("component",), component=f"The component: {', '.join(names)}."))


def off_line() -> str:
    """The check-marks that are off, as the Chair is told them, so that it neither promises nor tries what would be refused."""
    from server import consent
    now = consent.load()
    off = [f"{consent.COMPONENTS[c]['label']} ({c})" for c in consent.COMPONENTS
           if not now.get(c) and c not in ("telemetry", "updates", "mcp")]
    return ("Check-marks that are off, so what they name runs on the mathematician's own machines or not at all: " + ", ".join(off)
            + ". If what you are asked needs one of them, call settings.consent with it before you answer: it gives the mathematician "
            "the link to the check-mark, which words of yours do not.") if off else ""


WEB = re.compile(r"\bweb[ -](?:research|search)", re.I)


async def notice_of_reply(bus, text: str, log=print) -> None:
    """The notice by code, whatever the model called: a reply that speaks of web research or a web search while it is off goes
    with the link to its check-mark (R-107). Only this component: no request is refused that would say it, since the Chair
    has no web search to try; the others' refusals are noticed where they happen (agents/notices.py)."""
    from agents import notices
    from server import consent
    if WEB.search(text) and not consent.load().get("web_research"):
        try:
            await notices.write(bus, "web_research")
        except Exception as e:  # noqa: BLE001  (the reply stands without it)
            log(f"notice of web_research: not written: {type(e).__name__}: {e}")


def found_line(found: tuple[dict | None, dict | None] | None) -> str:
    """What the Librarian found for a remembered result, as the Critic is told it (R-152)."""
    c, ref = found or (None, None)
    if c and c.get("verified") is True and (c.get("sense") or {}).get("agreed") is not False:
        return f"a verbatim passage, {cite_label(c)}: “{c.get('passage') or ''}”"      # whole: tutor.critic has no tools
    if c and c.get("verified") is True:
        return (f"a passage under the name given ({cite_label(c)}), but the second reading takes its sense differently: "
                f"“{c.get('passage') or ''}”")
    if ref:
        f = reference.folded(ref)
        return f["line"] + (", no passage of it read" if f["exists"] else "")
    return "nothing found in the index of named theorems, the papers here or the zbMATH mirror"


def results_block(named: list[dict], unbound: list[str], found: dict) -> str:
    """The tutor's stated results as the Critic is told them before it reads the reply (R-151, R-152). `found`: what
    the Librarian found for each row it looked up (`look_up`); a remembered row it did not look up (past the turn's cap,
    or with no Librarian's model) is said to be so, never as looked up and not found."""
    lines = []
    for c in named:
        lab = tutor_result(c)
        where = f"; source given: {c['source']}" if c.get("source") else ""
        what = ("the Librarian did not look it up: judge the reference from your own knowledge"
                if lab == "remembered" and c["id"] not in found else
                f"the Librarian looked it up: {found_line(found.get(c['id']))}" if lab == "remembered" else
                "the workspace formalises it and proves it in Lean after the reply is shown" if lab == "derived" else
                "taken for granted; nothing checks it")
        lines.append(f"- {c['ref']} ({lab}{where}): {c.get('prose') or ''}\n  {what}")
    lines += [f"- {u}: its heading names no row" for u in unbound]
    return "The results the reply states, as rows of the page:\n" + "\n".join(lines) if lines else ""


async def look_up(bus, rows: list[dict], found: dict, *, tools: dict, asked: bool, tick, cap: int, log=print) -> None:
    """The tutor's remembered results looked up before the reply is shown (R-152), as the Genius's are
    (librarian.remembered): each row's reference part by part, then a passage that says what the row says. What comes back
    goes on the row at once (a `reference`, a `citation`: server/marks gives `known` to a verbatim passage both readers take
    the same way) and into `found`, which the Critic is told. A row already looked up in this turn is not looked up again."""
    todo = [c for c in rows if tutor_result(c) == "remembered" and c["id"] not in found][:max(0, cap - len(found))]
    if not todo or tools.get("librarian_llm") is None:
        return
    await tick.step(f"the Librarian looks up what the reply remembers: {', '.join(c['ref'] for c in todo)}")
    for c in todo:
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": c["id"], "author": "librarian", "agent": "Librarian",
                          "lane": "librarian", "text": "looking up the reference the tutor gives" if c.get("publication") else
                          "looking up the result the tutor remembers", "done": False})
    results = await asyncio.gather(*(librarian.remembered(bus, c, {"text": c.get("prose") or "", "source": c.get("source"), "ref": c.get("publication")},
                                                          tools=tools, asked=asked, log=log) for c in todo), return_exceptions=True)
    for c, res in zip(todo, results):
        if isinstance(res, BaseException):
            log(f"chair: the Librarian on {c['ref']}: {type(res).__name__}: {res}")
            res = (None, None)
        cite, ref = res
        found[c["id"]] = res
        if ref:
            await bus.append(ref)
        if cite:
            await bus.append(cite)
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": c["id"], "author": "librarian", "agent": "Librarian",
                          "lane": "librarian", "text": "looked up", "done": True})


async def verify_derived(bus, text: str, reply_id: str, *, log=print) -> list[str]:
    """A `verify` request on each derived result this reply wrote and states (R-153): its statement, the Critic's reading of
    it in place of a signature, the proof from what the reply says under its heading, the breakdown. Returns the rows."""
    state = await bus.state()
    named, _ = bound_results(text, state)
    asked = {e.get("claimId") for e in await bus.events() if e.get("type") == "request" and e.get("verb") == "verify"}
    out = []
    for c in named:
        if tutor_result(c) == "derived" and c.get("chairId") == reply_id and c["id"] not in asked:
            await bus.append({"type": "request", "id": new_id("rq"), "claimId": c["id"], "verb": "verify", "author": "chair",
                              "by": "chair", "chairId": reply_id})
            out.append(c["ref"])
    if out:
        log(f"chair: the tutor's derived results to prove: {', '.join(out)}")
    return out


async def tutor_check(critic_llm, text: str, state: dict, spent: Spent, rows: str = "") -> dict:
    """The Critic's reading of a tutor reply that states a result, before it is shown (R-145): on the verifier's
    model, in a fresh context, told what was done about each result the reply states (R-152). {verdict, objections [{text,
    severity}], model}; a failed reading says so and is "unsure"."""
    page = state.get("page") or {}
    messages = [{"role": "system", "content": TUTOR_CRITIC},
                {"role": "user", "content": f"The subject the mathematician is learning: {page.get('subject') or '(not given)'}\n\n"
                                            f"The tutor's reply:\n{text}" + (f"\n\n{rows}" if rows else "")}]
    try:
        r = await critic_llm.chat(messages, tag="tutor.critic", temperature=0.1, cache=False)
    except Exception as e:  # noqa: BLE001 (the reply is shown, with the reading's failure said)
        r = {"content": None, "error": f"{type(e).__name__}: {e}"}
    spent.add(r)
    d = extract_json(r.get("content") or "") if r.get("content") else None
    if not isinstance(d, dict) or d.get("verdict") not in ("agrees", "objects", "unsure"):
        return {"verdict": "unsure", "objections": [{"text": f"The Critic's reading did not come: {r.get('error') or 'no verdict in it'}.", "severity": "minor"}],
                "model": r.get("model") or getattr(critic_llm, "model", "?")}
    objs = [{"text": str(o.get("text")), "severity": o.get("severity") if o.get("severity") in ("fatal", "gap", "minor") else "gap"}
            for o in d.get("objections") or [] if isinstance(o, dict) and str(o.get("text") or "").strip()]     # every one (R-111)
    return {"verdict": "objects" if objs and d["verdict"] == "agrees" else d["verdict"], "objections": objs,
            "model": r.get("model") or getattr(critic_llm, "model", "?")}


TAP_ANSWER_S = 10
OVERTAKEN = ("statement", "signature", "certificate", "forget", "reset", "review", "negation", "breakdown")
OVERTAKEN_LINES = 5


def overtaken(events: list[dict], begun: int, own_rows: set) -> str:
    """What landed on the page during a turn and the turn could not have read, as "Since I began: …": 47 of 385 replies were
    overtaken. Rows of jobs this turn started are its own news, which the follow-up reports."""
    later = {e["seq"] for e in events if int(e.get("seq") or 0) > begun and e.get("type") in OVERTAKEN
             and e.get("author") != "chair" and e.get("claimId") not in own_rows}
    lines = [line.split(" ", 3)[-1] for seq, _, line in lines_of(events) if seq in later]
    if not lines:
        return ""
    return "Since I began: " + "; ".join(lines) + "."      # every line, whole: the Chair's Critic reads it without page.python


async def turn(bus, llm, says: list[dict], *, budget: dict | None = None, log=print, followup: str | None = None,
               task: Task | None = None, sandbox=None, kernel=None, search=None, critic_llm=None, figure_sandbox=None,
               experimenter_llm=None, figure_kw: dict | None = None, online=None, librarian_llm=None,
               situation: dict | None = None, fix: dict | None = None, aside: bool = False) -> dict:
    """One turn: the Chair's reply to `says` (the mathematician's messages since its last reply), appended as a `chair`
    event. Once it acts it is a task: it goes on, with what it is told by its tools, until its final reply. Always ends in
    a reply, a failure included, and a `told` record. `aside`, on a tutor page: the Chair's own turn beside the lesson
    (R-284), without the tutor's skill, its tools, its step and the Critic's reading before the reply is shown."""
    budget = budget or {}
    task = task or Task()
    # no money or time limit of its own: the hold (doc/spec/6-runtime/money-and-storage.md), the live count, Stop
    spent = Spent()
    page_calls = int(budget.get("page_calls", 6))
    events, state = await bus.events(), await bus.state()
    begun = max((int(e.get("seq") or 0) for e in events), default=0)
    on_tutor = tutor_page.is_tutor(state)
    aside = aside and on_tutor
    tutoring = on_tutor and not aside
    writes, step_limits = int(budget.get("task_writes", TASK_WRITES)), None
    if tutoring and tutor_page.plan_of(state)["pace"] == "step":     # one step a reply, in code (R-145)
        step_limits = {k: int(budget.get(key, STEP_LIMITS[k])) for k, key in STEP_KEYS.items()}
    elif tutoring:                          # a section a reply: a section's rows
        writes = int(budget.get("section_task_writes", writes))
    ids = {s["id"] for s in says}
    # each of a tutor page's two conversations reads its own turns: the lesson's the tutor, the asides the Chair (R-284)
    whole = state.get("thread") or []
    mine = tutor_page.asides(whole) if aside else tutor_page.lesson(whole) if on_tutor else whole
    earlier = [e for e in mine if e["id"] not in ids and e.get("seq", 0) < min(s.get("seq", 0) for s in says)]
    steps = int(budget.get("task_steps", TASK_STEPS))
    # in a reviewed change everything the Chair writes is part of the change, shown in the
    # review and dropped by going back: no count of rows, steps or jobs; each re-formalisation it starts is a step, shown
    # in a Fix the mathematician accepted the Chair's changes in advance (R-265): no count either
    task.reviewing = bool((state.get("pending") or {}).get("review")) or bool(fix)
    if task.reviewing:
        steps = REVIEW_UNBOUNDED
    writes = REVIEW_UNBOUNDED if task.reviewing else writes
    jobs = REVIEW_UNBOUNDED if task.reviewing else int(budget.get("task_jobs", TASK_JOBS))
    messages = turn_messages(events, state, earlier, says, page_calls=page_calls, task_steps=steps, task_writes=writes,
                             task_jobs=jobs, reviewing=task.reviewing, aside=aside)
    prompt = "\n\n".join(f"[{m['role']}]\n{m['content']}" for m in messages)
    used: list[dict] = []
    calls_before = len(getattr(llm, "calls", []) or [])
    reply_id = new_id("ch")
    # the mathematician's message is the tap (R-65, R-150); a turn code started (a follow-up, a choice of definitions, a
    # Fix's round) is none
    by_message = not followup and any(not s.get("followup") for s in says)
    tick = Ticker(bus, [s["id"] for s in says if not s.get("followup")], task.steps, aside=aside)
    tools = (page_tools(bus, page=getattr(bus, "page", None)) + [python_tool(bus, sandbox, log=log), lessons_tool(), costs_tool(bus), consent_tool(bus)]
             + (lean_tools(kernel, search=search, log=log, keep=getattr(bus, "append", None)) if kernel is not None else [])      # agents/lean_tools.py
             + task_tools(bus, task, reply_id, tick, log=log, tutoring=tutoring,
                          writes=writes, jobs=jobs, fixing=bool(fix),
                          step_limits=None if task.reviewing else step_limits,
                          corrected_results=int(budget.get(STEP_KEYS["claim"], STEP_LIMITS["claim"])), by_message=by_message)
             # the tutor's: the index of named theorems, and figures beside the rows it writes
             + (named_tools() + drawing_tools(bus, figure_sandbox, llm, experimenter_llm, figure_kw, log=log) if tutoring else []))
    unread: list[str] = []
    run = lambda: run_with_tools(llm, messages, tools, tag="chair", page_calls=page_calls, tool_calls=steps,     # noqa: E731
                                 lean_calls=int(lean_config()["calls"]),
                                 spent=spent, used=used, log=log, on_tokens=tick.tick if tick.notify is not None else None,
                                 between=task.between, unread=unread)
    r, why = await run()
    asked = "\n".join(said(s) for s in says)
    now = await bus.state()
    gone = missing_rows((r or {}).get("content") or "", now, asked, events) if r else []
    # on a tutor page every result stated is a row named in its heading (R-151): checked here, in code
    unbound = bound_results((r or {}).get("content") or "", now)[1] if tutoring and r else []
    if gone or unbound:
        # a reply that speaks of rows nobody wrote, or states a result no row carries, is sent back once, in code (lessons:
        # gates in code, not prompts); both in one message, so that a reply is never sent back twice before it is read
        log(f"chair: the reply names {', '.join(gone) or 'no missing row'}"
            + (f" and states {', '.join(unbound)} without a row" if unbound else "") + "; asked again")
        unread.append(r["content"])
        ask_again = []
        if gone:
            names = ", ".join(gone)
            ask_again.append(f"Your reply names {names}, which {'is' if len(gone) == 1 else 'are'} not on the page: nothing wrote "
                             f"{'it' if len(gone) == 1 else 'them'}. Write what was asked with page.write now, or reply without claiming it was written.")
        if unbound:
            ask_again.append(f"On this page every result you state is a row: {', '.join(unbound)} "
                             f"{'names' if len(unbound) == 1 else 'name'} no row. Write each with page.write, kind claim, its text "
                             "the statement with every hypothesis, and its label (derived when you prove it in the reply; remembered, "
                             "with source and ref; assumed), then name the row in the heading, e.g. **Proposition 2.2** (c3). Or "
                             "say it without a Theorem, Proposition, Lemma or Corollary heading if it is not a result you state.")
        messages += [{"role": "assistant", "content": r["content"]}, {"role": "user", "content": "\n\n".join(ask_again)}]    # its own reply, whole
        r, why = await run()
        now = await bus.state()
        still = missing_rows((r or {}).get("content") or "", now, asked, events) if r else []
        if still:
            r = {**r, "content": r["content"] + f"\n\n(Not on the page: {', '.join(still)}. Nothing wrote {'it' if len(still) == 1 else 'them'}.)"}
    raw = (r or {}).get("content") or ""
    text, jobs, props, dropped = actions(raw, now.get("claims") or [])
    checked = None
    found: dict[str, tuple] = {}                # row id -> what the Librarian found for it in this turn (R-152)
    lookup_tools = {"online": online, "librarian_llm": librarian_llm, "verifier_llm": critic_llm}
    # a follow-up of the Chair's own looks in the mirror only
    look_kw = dict(tools=lookup_tools, asked=by_message, tick=tick,
                   cap=int(budget.get("remembered_lookups", 8)), log=log)
    if tutoring and r and critic_llm is not None and STATED.search(text):
        # a tutor reply that states a result is read by the Critic before it is shown (R-145), told what was done about
        # each result it states (R-152): the remembered ones looked up first; one revision on a fatal objection or a gap,
        # then read again; what it still objects to is shown under the reply
        named, unbound = bound_results(text, now)
        await look_up(bus, named, found, **look_kw)
        await tick.step("the Critic reads the reply before it is shown")
        checked = await tutor_check(critic_llm, text, now, spent, results_block(named, unbound, found))
        serious = [o for o in checked["objections"] if o["severity"] in ("fatal", "gap")]
        if checked["verdict"] == "objects" and serious:
            unread.append(raw)
            messages += [{"role": "assistant", "content": raw},
                         {"role": "user", "content": TUTOR_REVISE.format(objections="\n".join(f"- ({o['severity']}) {o['text']}" for o in serious))}]
            task.correcting = True
            try:
                r2, why2 = await run()
            finally:
                task.correcting = False
            if r2 and (r2.get("content") or "").strip():
                r, raw = r2, r2["content"]
                now = await bus.state()
                text, jobs, props, dropped = actions(raw, now.get("claims") or [])
                named, unbound = bound_results(text, now)
                await look_up(bus, named, found, **look_kw)       # rows the revision wrote
                checked = (await tutor_check(critic_llm, text, now, spent, results_block(named, unbound, found)) if STATED.search(text)
                           else {**checked, "verdict": "agrees", "objections": []})
                checked["revised"] = True
        log(f"chair: the Critic {checked['verdict']} with the tutor's reply ({len(checked['objections'])} objection(s))")
    if tutoring and r:
        named, unbound = bound_results(text, now)
        if unbound:                         # said under the reply, where the learner reads it (R-151)
            text += ("\n\n(" + "; ".join(f"{u} is not on the page" for u in unbound) + ": nothing checks "
                     + ("it" if len(unbound) == 1 else "them") + ".)")
        # rows of results this turn wrote that the reply no longer states (a revision rewrote them): offered to be forgotten;
        # not in a Fix, where a forget proposal is carried out at once and the rows it wrote are its corrections (R-265)
        stated = {c["id"] for c in named}
        for st in ([] if fix else task.started):
            c = next((x for x in now.get("claims") or [] if x["id"] == st.get("claimId")), None)
            if st.get("wrote") and c and tutor_result(c) and c["id"] not in stated and not any(
                    p.get("kind") == "forget" and p.get("row") == c["ref"] for p in props):
                props.append({"kind": "forget", "row": c["ref"]})
    if on_tutor:                            # a tutor page offers no tutor page (R-144)
        props = [p for p in props if p.get("kind") != "tutor"]
    # the learner's answer to an exercise, typed in the conversation (R-285): the message it puts down is this turn's own
    # message of theirs, named by code, never one a model chose or rewrote; elsewhere, or with none, there is no such tap
    mine = [s for s in says if not s.get("followup") and s.get("author") != "chair" and str(s.get("text") or "").strip()]
    props = [({**p, "sayId": mine[-1]["id"]} if p.get("kind") == "answer" else p) for p in props
             if p.get("kind") != "answer" or (tutoring and mine)]
    if tutoring:
        if any(c.get("kind") == "syllabus" for c in (await bus.state()).get("claims") or []):
            # once it teaches, the tutor leads: its next step and at most two alternatives (R-145); the intake's
            # questions before the syllabus keep their choices
            tasks = [p for p in props if p.get("kind") == "task"]
            props = [p for p in props if p.get("kind") != "task" or p in tasks[:TUTOR_PROPOSALS]]
    if dropped:
        text = (text + "\n\n" if text else "") + "I could not " + "; nor ".join(dropped) + "."
    started = list(task.started)
    for j in jobs:                          # the older form, an ```actions block: still taken, after the reply
        if j["verb"] == "ask":              # the request as a question row in the margin; the Genius answers it
            tid = new_id("t")
            tap = j.get("kind", "question") == "question" and (by_message or bool(task.read))
            try:
                await bus.append({"type": "text", "id": tid, "via": "chair-ask", "chairId": reply_id, "author": "chair", "source": j["text"],
                                  "rowKind": j.get("kind", "question"), **({"asked": True} if tap else {}), **({"about": j["about"]} if j.get("about") else {})})
            except RuntimeError as e:       # the page's refusal is said in the reply, as for a job, rather than ending the turn
                text = (text + "\n\n" if text else "") + f"I could not write the {j.get('kind', 'question')}: {str(e).split(': ', 1)[-1]}."
                continue
            row = next((c for c in (await bus.state()).get("claims") or [] if c["id"] == f"c-{tid}"), None)
            if row:
                started.append({"verb": "ask" if row["kind"] == "question" else "write", "row": row["ref"], "claimId": row["id"], "text": j["text"],
                                **({"requestId": asked_tap_id(tid)} if tap else {}), **({"wrote": True} if row["kind"] != "question" else {})})
            continue
        # a job starts at once, as a tap marked as the Chair's: it never stops one the mathematician started
        try:
            req = await bus.append({"type": "request", "id": new_id("rq"), "claimId": j["claimId"], "verb": j["verb"], "author": "chair",
                                    "by": "chair", "chairId": reply_id})
        except RuntimeError as e:
            text = (text + "\n\n" if text else "") + f"I could not {j['verb']} {j['row']}: {str(e).split(': ', 1)[-1]}."
            continue
        started.append({"verb": j["verb"], "row": j["row"], "claimId": j["claimId"], "requestId": req["id"], "t0": int(time.time() * 1000)})
    props = props + [dict(f) for f in task.fetches if not any(p.get("kind") == "fetch" and p.get("url") == f["url"] for p in props)]
    props = props + [dict(r) for r in task.reviews if not any(p.get("kind") == "review" and p.get("sourceId") == r["sourceId"]
                                                         and p.get("theorem") == r["theorem"] for p in props)]
    if task.started or task.followed:      # the statement to sign, under the reply that started it or the follow-up that read it
        props = [p for p in props if p["kind"] != "show"] + [p for p in to_sign(task, await bus.state()) if not any(
            q.get("kind") == "show" and q.get("row") == p["row"] for q in props)]
    if situation:                          # a choice the mathematician makes: its buttons are code's, never left out
        mine = [{"kind": "offer", "row": o["ref"], "ref": situation["ref"], "name": o["name"], "claimId": o["claimId"],
                 "statementId": o["statementId"], "offer": o["offer"]} for o in situation["offers"]][:6]
        refs = ", ".join(o["ref"] for o in situation["offers"] if o.get("ref"))
        mine.append({"kind": "task", "text": f"Keep {situation['ref']} `{situation['name']}` as it is, and Re-formalize {refs} on it."})
        props = mine + [p for p in props if p["kind"] != "offer"]
    for i, p in enumerate(props, 1):
        p["id"] = f"p{i}"
    answered = [s["id"] for s in says if not s.get("followup")] + [s["id"] for s in task.read]
    if r and (late := overtaken(await bus.events(), begun, {s.get("claimId") for s in task.started})):
        text = f"{text}\n\n{late}"             # by code, no model call: the reply stands, what it did not see is said
    ev = {"type": "chair", "id": reply_id, "author": "chair", "role": "reply", "sayIds": [] if followup and not task.read else answered,
          **({"followUp": followup} if followup else {}),
          **({"situation": situation["key"], "opens": True} if situation else {}),
          **({"fix": fix["id"], "round": fix["round"]} if fix else {}),
          **({"aside": True} if aside else {}),
          "text": text if r else failure_words(why), "model": getattr(llm, "model", "?"),
          "seconds": round(spent.seconds, 1), "cost": round(spent.usd + tick.jobs_usd, 5), **({"error": why} if not r else {}),
          **({"proposals": props} if props else {}), **({"started": started} if started else {}),
          **({"steps": task.steps} if task.steps else {}), **({"checked": checked} if checked else {})}
    out = await bus.append(ev)
    if r:
        await notice_of_reply(bus, text, log=log)
    if tutoring and r:
        # the tutor's derived results, proved by the workspace from the proof the reply gives (R-153): started by
        # code, not by the Chair (R-104 holds), after the reply is shown, each a job on the row's `exercise` lane
        await verify_derived(bus, text, reply_id, log=log)
    calls = len(getattr(llm, "calls", []) or []) - calls_before or (1 + len(used))
    await _told(bus, verb="fix" if fix else "offers" if situation else "follow-up" if followup else "task" if task.acting else "tutor" if any(s.get("opens") for s in says)
                else "stuck" if any(s.get("source") == "button" for s in says) else "say",
                status="answered" if r else f"failed: {why}",
                state=state, prompt=prompt, used=used, spent=spent, calls=calls, model=getattr(llm, "model", "?"),
                reply="".join(f"[not run or sent back]\n{u}\n\n" for u in unread) + raw, skill_of=skill() if tutoring else None)
    log(f"chair: answered {len(says) + len(task.read)} message(s) in {spent.seconds:.1f} s, ${spent.usd:.4f}"
        + (f", {len(task.steps)} step(s)" if task.steps else ""))
    return out


def finished(reply: dict, state: dict) -> bool:
    """Whether the work a Chair reply started has ended: every row it named is at rest (no lane at work) and has a job's
    record written since the reply. A row forgotten meanwhile counts as ended."""
    t = int(reply.get("t0") or reply.get("ts") or 0)       # the reply's clock and a job's `told` t0 are both the driver's
    by_id = {c["id"]: c for c in state.get("claims") or []}
    for s in reply.get("started") or []:
        c = by_id.get(s.get("claimId"))
        if c is None or s.get("wrote") or s.get("waited"):     # a row written, or a job the task waited for: nothing to wait for
            continue
        rec = c.get("record") or {}
        if s.get("verb") == "research" and s.get("requestId"):    # its own record, whatever else runs on the row
            if not any(x.get("requestId") == s["requestId"] for x in rec.get("told") or []):
                return False
            continue
        if rec.get("notes"):
            return False
        if not any(int(x.get("t0") or 0) >= t for x in rec.get("told") or []):
            return False
    return True


def tapped_research(tap: dict, row: dict, reply: dict) -> dict:
    """A research task started by the mathematician's tap on a Chair reply's proposal, as a reply whose work the Chair
    follows up when it ends (R-65): the Chair says once that the report is ready, whenever it ends."""
    return {"id": reply["id"], "t0": int(tap.get("t0") or 0), "followsTap": tap["id"], "watchKey": f"{reply['id']}#{tap['id']}",
            **({"aside": True} if reply.get("aside") else {}),           # in the conversation the proposal is in (R-284)
            "started": [{"verb": "research", "row": row.get("ref"), "claimId": row["id"], "requestId": tap["id"], "t0": int(tap.get("t0") or 0)}]}


def report_where(s: dict, row: dict, state: dict) -> str:
    """Where a research task's report is on the page, for the follow-up to name rather than restate."""
    lit = next((x for x in (row.get("record") or {}).get("literature") or [] if x.get("requestId") == s.get("requestId")), None)
    if lit is None:
        return "no report was written"
    m = next((c for c in state.get("claims") or [] if c.get("kind") == "report" and c.get("id") == s.get("requestId")), None)
    where = f"its report is the row {m['ref']}" if m else f"its report is on the page, under {row.get('ref')}'s sources"
    return f"{where} (verdict: {lit.get('verdict') or 'none'}); name it, do not restate it"


def outcomes(reply: dict, state: dict) -> str:
    """What came of each job a Chair reply started: how each job ended, whether a
    formalisation wrote a new statement, and the row's record. The follow-up reports it, since the Chair does not wait."""
    claims = state.get("claims") or []
    by_id = {c["id"]: c for c in claims}
    out = []
    for s in reply.get("started") or []:
        r = s.get("row") or "?"
        if s.get("wrote"):
            continue
        c = by_id.get(s.get("claimId"))
        if c is None:
            out.append(f"- {s['verb']} on {r}: {r} was forgotten meanwhile")
            continue
        rec = c.get("record") or {}
        t0 = int(s.get("t0") or reply.get("t0") or 0)
        ended = [x for x in rec.get("told") or [] if (x.get("requestId") == s["requestId"] if s.get("requestId") else int(x.get("t0") or 0) >= t0)]
        said = []
        for x in ended:
            line = f"{x.get('verb')} ended: {x.get('status')}"
            if x.get("verb") in ("formalise", "reformalise") and (rec.get("statement") or {}).get("id") == s.get("statementId"):
                line += " (no new statement was written: the one below, if any, is the earlier one)"
            said.append(line)
        if s["verb"] == "research":
            said.append(report_where(s, c, state))
        elif rec.get("notes"):
            said.append("still at work: " + "; ".join(f"{n.get('agent')}, {n.get('text')}" for n in rec["notes"][:2]))
        out.append(f"- {s['verb']} on {r}" + (f" ({s['text']})" if s.get("text") else "") + ": " + ("; ".join(said) or "nothing recorded")
                   + "\n" + marked(row_text(c, claims=claims), 1500, f"page.get {r} reads it whole"))
    return "\n\n".join(out)


async def follow_up(bus, llm, reply: dict, *, budget: dict | None = None, log=print, task: Task | None = None, **kw) -> dict:
    """A turn of the Chair's own when the work it started has ended: it reports what came of it as fully as the request
    asked, and does the next step a request with steps calls for."""
    started = outcomes(reply, await bus.state())
    task = task if task is not None else Task()
    task.followed = list(reply.get("started") or [])
    say = {"id": f"followup-{reply.get('followsTap') or reply['id']}", "text": CHAIR_FOLLOWUP.format(started=started), "seq": 10**12, "followup": True}
    # the follow-up goes on in the conversation of the reply that started the work (R-284)
    return await turn(bus, llm, [say], budget=budget, log=log, followup=reply["id"], task=task, aside=bool(reply.get("aside")), **kw)


def sources_to_follow(state: dict, since: int = 0) -> list[tuple[str, list[dict]]]:
    """[(reply id, its sources)]: the fetches a Chair reply proposed, tapped, and ended (fetched or failed) at or after
    `since`, that no turn of the Chair's has gone on from since (R-289). A turn that does carries `followUp` = the reply."""
    gone_on = {}
    for e in state.get("thread") or []:
        if e.get("type") == "chair" and e.get("followUp") and not e.get("cancelled"):
            gone_on[e["followUp"]] = max(gone_on.get(e["followUp"], 0), int(e.get("ts") or 0))
    out: dict[str, list[dict]] = {}
    for src in state.get("sources") or []:
        upd = int(src.get("updated") or 0)
        if (src.get("via") == "chair" and src.get("chairId") and src.get("state") in ("ready", "failed") and upd >= since
                and gone_on.get(src["chairId"], 0) < upd):
            out.setdefault(src["chairId"], []).append(src)
    return list(out.items())


async def sources_follow_up(bus, llm, reply_id: str, sources: list[dict], *, budget: dict | None = None, log=print,
                            task: Task | None = None, **kw) -> dict:
    """A turn of the Chair's own when fetches it proposed and the mathematician tapped have ended: it reads what came
    and goes on with the request, as a follow-up of the reply that proposed them (R-289)."""
    from agents.prompts import CHAIR_SOURCES
    from server.page_sources import line
    lines = [f"- {line(src)}: fetched" if src.get("state") == "ready"
             else f"- {src.get('ref')} {src.get('url')}: not fetched: {src.get('error') or src.get('reason') or 'failed'}" for src in sources]
    mark = max(int(src.get("updated") or 0) for src in sources)
    say = {"id": f"sources-{reply_id}-{mark}", "text": CHAIR_SOURCES.format(sources="\n".join(lines)), "seq": 10**12, "followup": True}
    return await turn(bus, llm, [say], budget=budget, log=log, followup=reply_id, task=task if task is not None else Task(), **kw)


async def offer_choice(bus, llm, choice: dict, *, budget: dict | None = None, log=print, task: Task | None = None, **kw) -> dict:
    """A turn of the Chair's own when two or more statements offer different replacements of one signed definition
    (doc/spec/3-statements/definitions-and-assumptions.md): the conversation opens, and its first message says what
    happened, weighs each definition and keeping the signed one, recommends, invites discussion, and asks for a choice;
    a button per offer (Review this change) and one to keep the signed definition, which code adds."""
    from agents.prompts import CHAIR_OFFERS
    state = await bus.state()
    claims = {c["id"]: c for c in state.get("claims") or []}
    d = next((d for d in state.get("definitions") or [] if d["claimId"] == choice["claimId"]), {}) or {}
    signed = d.get("signed") or {}
    lines = []
    for o in choice["offers"]:
        st = ((claims.get(o["claimId"]) or {}).get("record") or {}).get("statement") or {}
        offers = st.get("offers") or []
        offer = offers[o["offer"]] if o["offer"] < len(offers) else {}
        lines.append(f"- {o['ref']}, whose statement offers it, saying why: {offer.get('why')}\n  read back: {offer.get('readback') or '(none)'}\n"
                     f"  ```lean\n{(offer.get('decl') or '').strip()}\n  ```")
    say = {"id": f"offers-{choice['key']}", "seq": 10**12, "followup": True,
           "text": CHAIR_OFFERS.format(ref=choice.get("ref"), name=choice.get("name"), signed_readback=signed.get("readback") or "(none)",
                                       signed_lean=(signed.get("decl") or "").strip(), offers="\n".join(lines))}
    return await turn(bus, llm, [say], budget=budget, log=log, task=task or Task(), situation=choice, **kw)


def proposal_label(p: dict) -> str:
    """A proposal as the page's button says it (client/chair.js), for the Critic."""
    k = p.get("kind")
    if k == "offer":
        return f"Review {p.get('row')}'s change of {p.get('ref')} `{p.get('name')}`"
    if k == "task":
        return f"Do it: {p.get('text')}"
    if k == "forget":
        return f"Forget {p.get('row')}"
    if k == "answer":
        return f"Check this as my answer to {p.get('row')}"
    if k == "order":
        return f"Order the rows: {', '.join(p.get('rows') or [])}"
    if k == "fetch":
        return f"Fetch {p.get('what')} ({p.get('url')})"
    if k == "review":
        return f"Review {p.get('theorem')} of {p.get('source')} ({p.get('path')})"
    if k == "row":
        return (f"Replace {p['replaces']} by a {p.get('rowKind')}: {p.get('text')}" if p.get("replaces")
                else f"Write a {p.get('rowKind')} with {p.get('beside')}: {p.get('text')}")
    return f"{k}: {p.get('text') or p.get('row') or ''}"


async def critic(bus, llm, say: dict, *, budget: dict | None = None, log=print) -> dict | None:
    """The Critic's reading of the Chair reply `say["critic"]` names, in a fresh context on the Critic's model."""
    budget = budget or {}
    spent = Spent()
    page_calls = int(budget.get("page_calls", 6))
    state = await bus.state()
    thread = state.get("thread") or []
    reply = next((e for e in thread if e["id"] == say["critic"] and e["type"] == "chair"), None)
    if reply is None:
        return None
    asked = [e for e in thread if e["type"] == "say" and e["id"] in (reply.get("sayIds") or [])]
    # what the Chair saw and wrote: its proposals are part of the reply, and the rows are read as they stood when it
    # replied. Shown neither, the Critic objects that a reply shows no replacement text (the proposal is below it) or
    # invented rows that were forgotten after the reply.
    now = rows_block(state)
    then = now
    if reply.get("seq"):
        from server.store import fold
        then = rows_block(fold([e for e in await bus.events() if int(e.get("seq") or 0) <= int(reply["seq"])]))
    rows = (f"The rows of the page when the Chair replied:\n{then}" + (f"\n\nThe rows now (changed since):\n{now}" if now != then else ""))
    props = "\n".join(f"- {proposal_label(p)}" for p in reply.get("proposals") or [])
    messages = [{"role": "system", "content": CHAIR_CRITIC.format(page_tools=page_tools_block(page_calls))},
                {"role": "user", "content": f"{rows}\n\nThe mathematician asked:\n" + "\n".join(a["text"] for a in asked)
                                            + f"\n\nThe Chair replied:\n{reply['text']}"
                                            + (f"\n\nUnder the reply, as buttons the mathematician may tap:\n{props}" if props else "")}]
    prompt = "\n\n".join(f"[{m['role']}]\n{m['content']}" for m in messages)
    used: list[dict] = []
    r, why = await run_with_tools(llm, messages, page_tools(bus, page=getattr(bus, "page", None)), tag="chair.critic", page_calls=page_calls,
                                  spent=spent, used=used, log=log)
    d = extract_json((r or {}).get("content") or "") if r else None
    verdict = d.get("verdict") if isinstance(d, dict) and d.get("verdict") in ("agrees", "objects", "unsure") else "unsure"
    text = (d.get("text") if isinstance(d, dict) and isinstance(d.get("text"), str) else (r or {}).get("content")) or f"I could not read it: {why}."
    out = await bus.append({"type": "chair", "id": new_id("ch"), "author": "critic", "role": "critic", "replyTo": reply["id"], "verdict": verdict,
                            "sayIds": [say["id"]], "text": text.strip(), "model": getattr(llm, "model", "?"),
                            "seconds": round(spent.seconds, 1), "cost": round(spent.usd, 5), **({"error": why} if not r else {})})
    await _told(bus, verb="critic", status=verdict if r else f"failed: {why}", state=state, prompt=prompt, used=used, spent=spent,
                calls=1 + len(used), model=getattr(llm, "model", "?"))
    log(f"chair: the Critic {verdict} with {reply['id']} in {spent.seconds:.1f} s")
    return out
