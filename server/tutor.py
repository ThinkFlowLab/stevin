"""The tutor's records (doc/spec/5-agents/tutor.md, R-144 to R-149): a tutor page, its syllabus and its
exercises, the events that carry them, their schema and their fold. Pure, standard library only; imported by the store.

    page    written by the server only. On a tutor page it is the first event, `{kind: "tutor", subject, origin: {page,
            paper?}}`; on the page that motivated one it is the back-pointer `{tutorPage: {page, subject}}`. A model's
            reply never sets a page's kind: the mathematician's tap does, on the Tutor button or on the Chair's offer.
    check   the `exercise` lane's record of one Check answer: `stage: "statement"`, the Critic's reading of the exercise's
            Lean against its words (`statementId`, `agree`, `why`); `stage: "comparison"`, the Critic's comparison of the
            mathematician's answer with the proof the kernel accepted (`certificateId`), or, when the prover wrote no proof,
            with the exercise and its statement alone (`unproved: true`, `statementId`; never `answered`), and `items`: each step of the answer in
            its order, `holds`, `nitpick` or `gap`, then any step missing altogether, a `gap`; on an exercise that asks for
            an object or a value, a justification the learner did not give is a `remark`, which withholds nothing there). An item quotes the place in
            the answer (`where`, kept only when a note holds it, `note` that note's name), says the kind of fault (`text`),
            may give an instance on which the inference fails (`counterexample`), and holds back the missing step itself
            (`step`) and how to mend the answer (`improve`) until a `reveal` (R-227). From these, the certificate and
            the statement, server/marks.py computes `answered`. `stage:
            "definition"`: the Critic's reading of a definition row's Lean on a tutor page, in place of a
            signature (server/defs.read_by_critic).
    hint    the Genius's next nudge on an exercise (`text`, `n`), one per tap, never a solution.
    reveal  the mathematician's tap on Show the missing step: one gap of one comparison (`checkId`, `item`, its index)
            shown whole from then on. Written only by the mathematician; it changes no mark (`redacted`).
    plan    the learning plan the intake ended in (R-146), on the syllabus row (`claimId`): `plan: {goal, out,
            prerequisites, pace, proofs, exercises}`, written by the Chair with the syllabus and again at each change, so
            the record says which plan was in force when. The newest is the row's; a page without one has DEFAULT_PLAN.

A say may carry `syllabus: {claimId, section, ask}`, a tap on a section of the syllabus row ("teach" or "exercise"). A
row the tutor writes while teaching (TAUGHT_KINDS) names its section of the syllabus (`section`, from 1), as an exercise
does. A section is taught once a Chair reply answers a "teach" tap on it, or once a row of the tutor's on the page names
it (R-146)."""

from __future__ import annotations

import re

PAGE_KINDS = ("tutor",)
SUBJECT_MAX = 300
CHECK_STAGES = ("statement", "comparison", "definition")    # definition: a tutor's definition row read
CHECK_LABELS = ("gap", "nitpick", "holds", "remark")   # holds: a step of the answer that stands as written; remark: R-286
EXERCISE_ASKS = ("object", "argument")           # what an exercise asks for (R-286); a row without it asks for an argument


def asks_object(claim: dict) -> bool:
    """An exercise that asks for an object or a value ("give", "compute", "which"), as the tutor said when it wrote it;
    every other one, a row written without the field included, asks for an argument (R-286)."""
    return claim.get("asks") == "object"


def withholds(item: dict, claim: dict) -> bool:
    """Whether a comparison's item withholds `answered` (R-148, R-286), by a fixed rule: a gap always; a remark, what a
    fuller answer would add, only on an exercise that asks for an argument, where nothing the argument needs is a mere
    remark; a nitpick or a step that holds never."""
    return item.get("label") == "gap" or (item.get("label") == "remark" and not asks_object(claim))
ITEMS_MAX = 40                                   # a comparison's items: every step of the answer, then the missing ones
ITEM_FIELDS = ("where", "note", "counterexample", "step", "improve")
HIDDEN_FIELDS = ("step", "improve")              # a gap's solution, held back until a reveal
SYLLABUS_ASKS = ("teach", "exercise")
SECTIONS_MAX = 12
SECTION_CHARS = 300
LEVELS = ("easy", "medium", "hard")
TAUGHT_KINDS = ("definition", "example", "claim", "note")     # the tutor's teaching rows: each names its section (R-146)
RESULT_LABELS = ("derived", "remembered", "assumed")     # a stated result's row (R-151), as a Genius step is labelled
SOURCE_CHARS = 200
# the learning plan (R-146): what the intake recorded, told to every agent on the page by plan_lines
PLAN_PACES = ("step", "section")                # step: one definition, result or exercise a reply (R-145)
PLAN_PROOFS = ("full", "sketch", "statement")
PLAN_EXERCISES = ("each", "section", "asked")   # after every definition, at the end of a section, only when asked
PREREQ_STATES = ("solid", "rusty", "new")
PLAN_LINE = 300                                 # the goal, a boundary, a prerequisite: one line each
PLAN_ITEMS = 8                                  # boundaries and prerequisites, each
DEFAULT_PLAN = {"goal": None, "out": [], "prerequisites": [], "pace": "step", "proofs": "sketch", "exercises": "section"}
REFRESHER = "Refresher:"                        # a syllabus section that refreshes a prerequisite begins so
JUST_START = "just start"                       # the intake's last choice at every question, tapped or typed (R-146)


def _short(v, n: int) -> bool:
    return isinstance(v, str) and 0 < len(v.strip()) and len(v) <= n


def _text(v) -> bool:
    """A model's text: any length, never cut."""
    return isinstance(v, str) and bool(v.strip())


def validate_page(ev: dict) -> str | None:
    if ev.get("author") != "server":
        return "a page's kind and links are the server's to write"
    if "kind" in ev:
        if ev["kind"] not in PAGE_KINDS:
            return f"a page's kind is one of {PAGE_KINDS}"
        if not _short(ev.get("subject"), SUBJECT_MAX):
            return f"a tutor page needs its subject, at most {SUBJECT_MAX} characters"
        o = ev.get("origin")
        if o is not None and not (isinstance(o, dict) and _short(o.get("page"), 64)
                                  and (o.get("paper") is None or _short(o["paper"], 64))):
            return "a tutor page's origin is {page, paper?}"
        return None
    t = ev.get("tutorPage")
    if isinstance(t, dict) and _short(t.get("page"), 64) and _short(t.get("subject"), SUBJECT_MAX):
        return None
    return "a page event is a tutor page's kind or the back-pointer tutorPage {page, subject}"


def validate_check(ev: dict) -> str | None:
    st = ev.get("stage")
    if st not in CHECK_STAGES:
        return f"check stage is one of {CHECK_STAGES}"
    if st in ("statement", "definition"):
        if not (isinstance(ev.get("statementId"), str) and isinstance(ev.get("agree"), bool) and isinstance(ev.get("why"), str)):
            return "a statement check needs statementId, agree and why"
        return None
    items = ev.get("items")
    # with a proof the kernel accepted (certificateId), or, when the prover wrote none, against the statement alone
    # (unproved, statementId): never both, and an unproved comparison never counts towards `answered` (server/marks)
    backed = isinstance(ev.get("certificateId"), str) and not ev.get("unproved")
    bare = ev.get("unproved") is True and isinstance(ev.get("statementId"), str) and ev.get("certificateId") is None
    if not (backed or bare) or not isinstance(items, list) or len(items) > ITEMS_MAX or not all(
            isinstance(i, dict) and i.get("label") in CHECK_LABELS and (_text(i.get("text")) or (i["label"] == "holds" and _text(i.get("where"))))
            and all(i.get(k) is None or isinstance(i[k], str) for k in ITEM_FIELDS) for i in items):
        return (f"a comparison needs certificateId, or unproved: true and statementId, and at most {ITEMS_MAX} items, each a label in {CHECK_LABELS} and a text "
                f"(a step that holds: its place), and {ITEM_FIELDS} strings when given")
    return None


def validate_reveal(ev: dict) -> str | None:
    if not (isinstance(ev.get("claimId"), str) and isinstance(ev.get("checkId"), str) and isinstance(ev.get("item"), int)
            and not isinstance(ev["item"], bool) and 0 <= ev["item"] < ITEMS_MAX):
        return f"a reveal names its row, the comparison (checkId) and the gap's index (item, 0 to {ITEMS_MAX - 1})"
    return None


def revealed(reveals: list[dict]) -> set[tuple[str, int]]:
    """The gaps the mathematician asked to see whole: (checkId, item)."""
    return {(r["checkId"], r["item"]) for r in reveals if isinstance(r.get("checkId"), str) and isinstance(r.get("item"), int)}


def redacted(check: dict, shown: set[tuple[str, int]]) -> dict:
    """A comparison as every reader but the log sees it (the row's detail, the small print, the Chair, the report, the Genius's
    hint): a gap's `step` and `improve` dropped until a reveal names it, `hidden` saying that they are there. A gap written
    before R-227 (no `where`, no `step`) carries its remedy in `text` and is shown as it was. Pure."""
    if check.get("stage") != "comparison" or not isinstance(check.get("items"), list):
        return check
    items = []
    for n, i in enumerate(check["items"]):
        if not isinstance(i, dict) or i.get("label") != "gap" or not ("step" in i or "where" in i):
            items.append(i)
        elif (check.get("id"), n) in shown:
            items.append({**i, "revealed": True})
        else:
            items.append({**{k: v for k, v in i.items() if k not in HIDDEN_FIELDS}, "hidden": True})
    return {**check, "items": items}


def validate_hint(ev: dict) -> str | None:
    if not _text(ev.get("text")) or not isinstance(ev.get("n"), int) or ev["n"] < 1:
        return "a hint needs its text and its number n"
    return None


def validate_say(ev: dict) -> str | None:
    s = ev.get("syllabus")
    if s is None:
        return None
    if not (isinstance(s, dict) and isinstance(s.get("claimId"), str) and isinstance(s.get("section"), int)
            and 0 <= s["section"] < SECTIONS_MAX and s.get("ask") in SYLLABUS_ASKS):
        return f"a say's syllabus is {{claimId, section, ask in {SYLLABUS_ASKS}}}"
    return None


def clean_plan(raw) -> tuple[dict | None, str | None]:
    """A plan as a model or a record gives it, checked: (the plan with every field, None) or (None, why). A field left out
    keeps DEFAULT_PLAN's; a value outside its choices, or a line too long, is refused, never cut."""
    if not isinstance(raw, dict):
        return None, "a plan is an object {goal, out, prerequisites, pace, proofs, exercises}"
    out = dict(DEFAULT_PLAN)
    goal = raw.get("goal")
    if goal not in (None, ""):
        if not _short(goal, PLAN_LINE):
            return None, f"a plan's goal is one line of at most {PLAN_LINE} characters"
        out["goal"] = " ".join(goal.split())
    outs = raw.get("out") or []
    if isinstance(outs, str):
        outs = [outs]
    if not (isinstance(outs, list) and len(outs) <= PLAN_ITEMS and all(_short(x, PLAN_LINE) for x in outs)):
        return None, f"a plan's out is at most {PLAN_ITEMS} lines, each at most {PLAN_LINE} characters"
    out["out"] = [" ".join(x.split()) for x in outs]
    pre = raw.get("prerequisites") or []
    if not (isinstance(pre, list) and len(pre) <= PLAN_ITEMS and all(
            isinstance(p, dict) and _short(p.get("name"), PLAN_LINE) and p.get("state") in PREREQ_STATES for p in pre)):
        return None, (f"a plan's prerequisites are at most {PLAN_ITEMS} of {{name, state}}, the name one line, the state one "
                      f"of {PREREQ_STATES}")
    out["prerequisites"] = [{"name": " ".join(p["name"].split()), "state": p["state"]} for p in pre]
    for key, allowed in (("pace", PLAN_PACES), ("proofs", PLAN_PROOFS), ("exercises", PLAN_EXERCISES)):
        v = raw.get(key)
        if v is not None:
            if v not in allowed:
                return None, f"a plan's {key} is one of {allowed}"
            out[key] = v
    return out, None


def validate_plan(ev: dict) -> str | None:
    if not isinstance(ev.get("claimId"), str):
        return "a plan names the syllabus row it belongs to (claimId)"
    plan, why = clean_plan(ev.get("plan"))
    if why:
        return why
    if plan != ev["plan"]:
        return "a plan is recorded whole and as clean_plan writes it"
    return None


def _words(text) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(text or "")).lower().split())


def just_started(events) -> bool:
    """Whether the learner tapped or typed "Just start" before answering any intake question (R-146): the page's says
    after its first (the subject, the server's), every one of them "Just start", case and punctuation ignored. Then the
    plan recorded is DEFAULT_PLAN, whatever plan a model gives: no goal or prerequisite the learner never stated."""
    says = [e for e in events or [] if e.get("type") == "say" and not e.get("aside")]     # an aside to the Chair answers no intake question
    answers = [_words(e.get("text")) for e in says[1:]]
    return bool(answers) and all(a == JUST_START for a in answers)


def plan_of(state: dict) -> dict:
    """The learning plan in force on the page: the syllabus row's newest, else DEFAULT_PLAN (every page before R-146's
    intake, and the intake's own turns)."""
    syl = next((c for c in (state or {}).get("claims") or [] if c.get("kind") == "syllabus"), None)
    return (syl or {}).get("plan") or dict(DEFAULT_PLAN)


PACE_WORDS = {"step": "one step a reply (a definition with its example and non-example, or one result, or one exercise), "
                      "then a short check question", "section": "a section a reply"}
PROOF_WORDS = {"full": "full proofs", "sketch": "proof sketches, labelled as such", "statement": "statements only, no proofs"}
EXERCISE_WORDS = {"each": "an exercise after every definition", "section": "exercises at the end of a section",
                  "asked": "exercises only when asked"}


def plan_lines(plan: dict | None, taught_sections: list[str] | None = None) -> str:
    """The plan as the sentences every agent on the page is told: the Chair, the Genius's hint, the Critic's comparison,
    the learning report. Pure."""
    p = {**DEFAULT_PLAN, **(plan or {})}
    lines = [f"The learner's goal: {p['goal']}." if p.get("goal") else "The learner stated no goal."]
    if p["out"]:
        lines.append("Left out on purpose: " + "; ".join(p["out"]) + ".")
    by = {s: [x["name"] for x in p["prerequisites"] if x["state"] == s] for s in PREREQ_STATES}
    if by["solid"]:
        lines.append("Solid already: " + "; ".join(by["solid"]) + ".")
    if by["rusty"] or by["new"]:
        lines.append("Rusty or new to them: " + "; ".join(by["rusty"] + by["new"]) + ".")
    lines.append(f"Pace: {PACE_WORDS[p['pace']]}; {PROOF_WORDS[p['proofs']]}; {EXERCISE_WORDS[p['exercises']]}.")
    if taught_sections is not None:
        lines.append("Taught so far: " + ("; ".join(taught_sections) if taught_sections else "nothing yet") + ".")
    return "\n".join(lines)


def plan_context(claims: list[dict]) -> str:
    """plan_lines for the page these rows are on, with the sections taught; a page with no syllabus yet: the defaults."""
    syl = next((c for c in claims or [] if c.get("kind") == "syllabus"), None)
    if syl is None:
        return plan_lines(None)
    secs = syl.get("sections") or []
    return plan_lines(syl.get("plan"), [secs[i] for i in syl.get("taught") or [] if 0 <= i < len(secs)])


def validate_sections(ev: dict) -> str | None:
    """A tutor page's rows, on the Chair's text event and on the row the server writes on it: a syllabus's sections, an
    exercise's or a teaching row's section (its place in the syllabus, from 1), an exercise's level."""
    s = ev.get("sections")
    if s is not None and not (isinstance(s, list) and 0 < len(s) <= SECTIONS_MAX and all(_short(x, SECTION_CHARS) for x in s)):
        return f"a syllabus has 1 to {SECTIONS_MAX} sections of at most {SECTION_CHARS} characters"
    if ev.get("section") is not None and not (isinstance(ev["section"], int) and not isinstance(ev["section"], bool)
                                              and 1 <= ev["section"] <= SECTIONS_MAX):
        return f"a row's section is its place in the syllabus, 1 to {SECTIONS_MAX}"
    if ev.get("level") is not None and ev["level"] not in LEVELS:
        return f"an exercise's level is one of {LEVELS}"
    return None


def validate_result(ev: dict) -> str | None:
    """A result the tutor states (R-151): its row carries how the tutor stands behind it, `label` derived,
    remembered or assumed, and for a remembered one where it is found (`source` on the row, `cites` on the Chair's text,
    whose `source` is the typed text itself) and the publication's parts (`publication`, corpus/reference.clean's shape;
    not `ref`, which the fold gives every row as its identifier)."""
    from corpus import reference
    label = ev.get("label")
    if label is None or (ev.get("type") == "claim" and ev.get("proposedBy") != "chair"):     # a Genius step's label is its own
        return None
    if label not in RESULT_LABELS:
        return f"a tutor's result is labelled one of {RESULT_LABELS}"
    where = ev.get("cites") if ev.get("type") == "text" else ev.get("source")
    if where is not None and not _short(where, SOURCE_CHARS):
        return f"where a remembered result is found is at most {SOURCE_CHARS} characters"
    ref = ev.get("publication")
    if ref is not None and (not isinstance(ref, dict) or reference.clean(ref) != ref):
        return "a result's ref is a publication's parts: authors, title, venue, volume, pages, year, arxiv, doi, zbl"
    return None


def fold(events: list[dict]) -> dict:
    """The page's kind and links: `{kind, subject, origin, tutorPages}`; a page without a `page` event is a research page."""
    out = {"kind": "research", "subject": None, "origin": None, "tutorPages": []}
    for e in events:
        if e.get("type") != "page":
            continue
        if e.get("kind"):
            out.update(kind=e["kind"], subject=e.get("subject"), origin=e.get("origin"))
        elif isinstance(e.get("tutorPage"), dict) and not any(t["page"] == e["tutorPage"]["page"] for t in out["tutorPages"]):
            out["tutorPages"].append({"page": e["tutorPage"]["page"], "subject": e["tutorPage"].get("subject")})
    return out


def is_tutor(state: dict) -> bool:
    return ((state or {}).get("page") or {}).get("kind") == "tutor"


def aside(e: dict, thread: list[dict]) -> bool:
    """Whether an item of a tutor page's thread belongs to the conversation with the Chair beside the lesson (R-284)
    and not to the lesson: a message, a reply or a stop that says so, the Critic's reading of such a reply, with the
    message that asked for it, and a notice of the workspace's (R-107), which is about the installation and not the
    lesson."""
    if e.get("aside") or e.get("role") == "notice":
        return True
    of = e.get("replyTo") if e.get("role") == "critic" else e.get("critic") if e.get("type") == "say" else None
    return bool(of) and any(r.get("id") == of and r.get("aside") for r in thread)


def lesson(thread: list[dict]) -> list[dict]:
    """A thread's lesson: every item that is not an aside. A page recorded before asides has nothing else."""
    return [e for e in thread or [] if not aside(e, thread)]


def asides(thread: list[dict]) -> list[dict]:
    return [e for e in thread or [] if aside(e, thread)]


def taught(thread: list[dict], claim_id: str, rows: list[dict] | None = None) -> list[int]:
    """The sections of a syllabus taught, from 0 as the syllabus's buttons count them, in order: those a Chair reply has
    answered a "teach" tap on, and those a teaching row of the tutor's on the page (`rows`, the fold's) names, from 1."""
    asked: dict[str, int] = {}
    for e in thread:
        s = e.get("syllabus") if e.get("type") == "say" else None
        if isinstance(s, dict) and s.get("claimId") == claim_id and s.get("ask") == "teach":
            asked[e["id"]] = s["section"]
    out = set()
    for e in thread:
        if e.get("type") == "chair" and (e.get("role") or "reply") == "reply" and not e.get("cancelled") and not e.get("error"):
            out.update(asked[i] for i in e.get("sayIds") or [] if i in asked)
    for c in rows or []:
        sec = c.get("section")
        if (c.get("proposedBy") == "chair" and c.get("kind") in TAUGHT_KINDS and isinstance(sec, int)
                and not isinstance(sec, bool) and 1 <= sec <= SECTIONS_MAX):
            out.add(sec - 1)
    return sorted(out)
