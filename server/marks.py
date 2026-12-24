"""The four marks, computed from a claim's records by fixed rules (R-5 to R-8, R-14, R-28;
doc/spec/3-statements/marks.md).

Pure: no I/O, no imports beyond the standard library, server/negation.py, pure itself, and the permitted axioms'
list (kernel/certificate.py). No event carries a
mark; this module is the only place a mark comes from, and it runs inside the page fold (server/store.py). An agent
can append a certificate event, but only one whose steps all passed, for the statement the mathematician signed,
followed by a breakdown, yields `proved`; or for that statement's negation as server/negation.py derives it, `refuted`.
Before the certificate answers, a file the kernel compiled against the signed statement with the permitted axioms (a
`search` event of status `compiled`) yields `proved` drawn dashed, "certificate pending" (R-272); a refusal of that
file takes it back.
"""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field

from corpus import reference
from kernel.certificate import PERMITTED_AXIOM_SET
from server.negation import derivations
from server.tutor import RESULT_LABELS, withholds
from agents.research_report import REPORT_CHARS as REPORT_KEPT

@dataclass
class Mark:
    marks: list[str]                 # subset of proved, refuted, known; or ["open"]; on an exercise row ["answered"] or ["open"]
    small_print: str
    complete: bool = True            # False for proved without the Critic's breakdown (R-8) or before its certificate (R-272)
    kernel_seconds: float | None = None
    evidence: dict = field(default_factory=dict)
    progress: dict | None = None     # the agent note now in force for the claim, if any; the newest of `notes`
    notes: list = field(default_factory=list)    # one note in force per lane: the driver's lanes work a claim at the same time
    preprint: bool = False           # `known` from a preprint: drawn dashed, "(preprint)" beside it
    suspect: bool = False            # a tutor's row the Critic refused or whose proof did not close: a warning sign (R-153)

    def as_dict(self) -> dict:
        return asdict(self)


def certificate_accepted(cert: dict) -> bool:
    """Re-derived from the steps, never read from the event."""
    steps = cert.get("steps") or []
    if not steps or not all(s.get("ok") is True for s in steps):
        return False
    axioms = cert.get("axioms")
    if isinstance(axioms, list) and not set(axioms) <= PERMITTED_AXIOM_SET:
        return False
    return True


# where a compiled proof's certificate check stands: no task of a job, which it outlives, so no Stop ends it (`check_of`)
CHECK_TASK = "certificate"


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


def pending_proofs(cid: str, by_type: dict[str, list[dict]]) -> list[dict]:
    """A row's tentative proofs (R-272): the files the kernel compiled clean for one of its statements, with the permitted
    axioms only (a `search` event of status `compiled`), that no certificate has answered yet (`compiledId`), oldest
    first, each marked `pending`. A refused certificate takes its file out; an accepted one stands in its place. A check
    that ended without a verdict (`noVerdict`) does neither: the file carries what it ended on (`gaveUp`) until a Prove
    asks for the check again or the check waits or runs again."""
    certs = [c for c in by_type.get("certificate", []) if c.get("compiledId")]
    answered = {c["compiledId"] for c in certs if not c.get("noVerdict")}
    without = {c["compiledId"]: c for c in sorted((c for c in certs if c.get("noVerdict")), key=_order)}
    taps = [_order(r) for r in by_type.get("request", []) if r.get("claimId") == cid and r.get("verb") == "prove" and not r.get("stop")]

    def ended_on(e: dict) -> dict:
        c = without.get(e.get("id"))
        if c is None or any(t > _order(c) for t in taps) or check_of(e.get("id"), by_type):
            return {}
        f = c.get("failure") or {}
        return {"gaveUp": {"id": c.get("id"), "kind": f.get("kind"), "why": str(f.get("message") or "")[:300], "t0": c.get("t0"),
                           "memoryGib": c.get("memoryGib")}}
    return [{**e, "pending": True, **ended_on(e)} for e in by_type.get("search", [])
            if e.get("claimId") == cid and e.get("status") == "compiled" and e.get("id") not in answered and e.get("solution")
            and isinstance(e.get("axioms"), list) and set(e["axioms"]) <= PERMITTED_AXIOM_SET]


def pending_print(proof: dict) -> str:
    """The small print of a tentative proof: its certificate pending, or what its check ended on without a verdict."""
    gave = proof.get("gaveUp")
    if not gave:
        return "compiled · certificate pending"
    return "compiled · " + ("the certificate check needs more time or memory than this machine has" if gave.get("kind") == "runtime"
                            else "the certificate check could not run") + " · Prove checks again"


def proof_ids(cert: dict | None) -> set[str]:
    """The ids a proof is named by: its certificate's, and the compiled file's it answered (R-272), which a breakdown or
    a comparison written before the certificate names."""
    return {i for i in ((cert or {}).get("id"), (cert or {}).get("compiledId")) if i}


def axioms_said(cert: dict) -> str:
    """A certificate's axioms in words: the list as measured, "none" for a measured empty list. Without a list (a proof
    offered from outside, R-262: `/certify` checks the axioms in its `axioms` step and lists none), "within the permitted
    ones, not listed" when that step passed, else "not listed"."""
    axioms = cert.get("axioms")
    if isinstance(axioms, list):
        return ", ".join(axioms) or "none"
    if any(s.get("name") == "axioms" and s.get("ok") is True for s in cert.get("steps") or []):
        return "within the permitted ones, not listed"
    return "not listed"


def literature_key(citation: dict) -> str:
    """One row per passage of the literature, whoever tapped for it and however often: the key of that row."""
    import hashlib
    loc = citation.get("locator") or {}
    return hashlib.sha1(f"{citation.get('paperId')}|{loc.get('page')}|{loc.get('paragraph')}".encode()).hexdigest()[:10]


def literature_row_due(citation: dict) -> bool:
    """A passage found on a Literature tap becomes a `known` row of its own when the server verified it verbatim and the
    second reader accepted the restatement that will be the row's prose (a written case)."""
    if not citation.get("requestId") or citation.get("verified") is not True:
        return False
    if citation.get("sourceKind") == "reference":       # the server copies the entry's own text: no model's words, nothing to accept
        return True
    return bool(isinstance(citation.get("restated"), str) and citation["restated"].strip()
                and (citation.get("restatedSense") or {}).get("agreed") is True)


ARXIV_PAPER = re.compile(r"^(\d{4}\.\d{4,5}|[a-z-]+(\.[A-Z]{2})?/\d{7})(v\d+)?$")


def standing(c: dict) -> str | None:
    """What the source of a citation is, for the `known` mark it may give:
    "published", "preprint", or None (a reference entry, a zbMATH review, a source of no standing to say). A page's paper
    says what corpus/identify.py found, as the server wrote it on the citation; a paper on the Librarian's shelf is an arXiv
    paper, a preprint unless arXiv names a journal for it. Applies to every page on re-fold: a `known` on an arXiv paper
    without a journal is drawn dashed."""
    ident = c.get("identified")
    if isinstance(ident, dict) and ident.get("status") in ("published", "preprint"):
        return ident["status"]
    if c.get("sourceKind") == "public-domain":     # an old work's scan, found as the record of the reference
        return "published"
    if c.get("sourceKind") in ("reference", "review") or not ARXIV_PAPER.match(str(c.get("paperId") or "")):
        return None
    return "published" if (c.get("shelf") or {}).get("journalRef") else "preprint"


def source_print(c: dict) -> str:
    """The citation's standing in the small print: which version, whose copy, and how it was matched."""
    ident = c.get("identified") if isinstance(c.get("identified"), dict) else None
    out = []
    st = standing(c)
    if ident:
        if st == "published":
            out.append(f"published in {ident.get('journalRef') or ident.get('doi') or 'a journal'}"
                       + (" (as its authors say on arXiv)" if ident.get("selfReported") else ""))
        elif st == "preprint":
            out.append(f"(preprint) arXiv:{ident.get('arxiv')}{ident.get('version') or ''}")
        out.append(f"your copy, {c.get('paperRef') or 'a paper on this page'}")
    elif st == "preprint":
        ver = (c.get("shelf") or {}).get("version")
        out.append(f"(preprint) arXiv:{c.get('paperId')}{ver or ''}")
    elif st == "published" and c.get("sourceKind") == "public-domain":
        loc = c.get("locator") or {}
        out.append(f"a scan out of copyright, as its OCR text reads" + (f", printed p. {loc['printed']}" if loc.get("printed") else "")
                   + (f" · {c['licence']}" if c.get("licence") else "") + (f" · {c['url']}" if c.get("url") else ""))
    elif st == "published" and (c.get("shelf") or {}).get("journalRef"):
        out.append(f"{c['shelf']['journalRef']} (as its authors say on arXiv)")
    if c.get("matched") == "reading":
        out.append("(as read: the passage matches the page's reading by a model, not the document's own text)")
    return " · ".join(out)


def cite_label(c: dict) -> str:
    """The small-print label of a citation: authors and year, else the paper id; a reference entry by its source and title."""
    if c.get("sourceKind") == "reference":
        return f"{c.get('authors') or 'reference'} · {c.get('title') or c.get('paperId')}"
    if c.get("sourceKind") == "review":         # the words are zbMATH's reviewer's, about the paper: say so
        return f"zbMATH review of {c.get('authors') or '?'}" + (f" {c.get('year')}" if c.get("year") else "")
    who = c.get("authors") or c.get("paperId") or "?"
    year = c.get("year")
    return f"{who} {year}" if year else str(who)


def _order(e: dict) -> tuple:
    """Log order of an event: its seq when the store assigned one, else its client clock."""
    return (int(e.get("seq") or 0), int(e.get("t0") or 0))


FORMAL_VERBS = ("formalise", "prove", "reformalise")             # the Formaliser's; only on what can be formalised
GENIUS_VERBS = ("ideas", "try harder")       # "ideas" on any row (R-61); "try harder" beside a quick answer: the thorough stage
EXPERIMENTER_VERBS = ("test examples", "check my example", "more examples")     # what they find is evidence (R-7)
LIBRARIAN_VERBS = ("literature",)            # on any row; nothing is searched for unasked
# the research task (agents/research.py): a long search under a budget target, on a lane of its own so that a quick
# Literature tap does not wait behind it; it ends in a `literature` event of kind "research", as a Literature tap does
RESEARCH_VERBS = ("research",)
FIGURE_VERBS = ("redraw",)                   # on a diagram row: the ink read again and drawn again by whoever drew it
# On the row a Genius reply answers (R-90): every claim step of that reply adopted and formalised in one call of
# the Formaliser, consistently, with the row itself when it is a claim. The row may be a question: the verb is the plan's.
PLAN_VERBS = ("formalise plan",)
# The Critic's own verb: try to break a claim or an example as written — a counterexample, a missing hypothesis,
# an edge case. Its result is a `reply` of mode "attack" under the row, open like any; a counterexample in it counts only
# after a second program confirmed it, and only the kernel may make the row `refuted`.
CRITIC_VERBS = ("attack",)
# "answer": a question is answered unasked, but one whose answer was cancelled (at a hold) offers it as a tap
ANSWER_VERBS = ("answer",)
# An exercise's (doc/spec/5-agents/tutor.md): Check answer, a job on a lane of its own (the statement, the Critic's
# reading of it, the proof from the answer, the Critic's comparison); and Hints, the Genius's next nudge, one per tap.
EXERCISE_VERBS = ("check",)
HINT_VERBS = ("hint",)
# A tutor's derived result proved (R-153): its statement, the Critic's reading of it in place of a signature, the
# proof from what the tutor's reply says under its heading, and the breakdown; on the `exercise` lane, started by code after
# the reply is shown, never by a model.
VERIFY_VERBS = ("verify",)
REQUEST_VERBS_WORKED = (FORMAL_VERBS + GENIUS_VERBS + EXPERIMENTER_VERBS + LIBRARIAN_VERBS + RESEARCH_VERBS + FIGURE_VERBS + PLAN_VERBS + CRITIC_VERBS + ANSWER_VERBS
                        + EXERCISE_VERBS + HINT_VERBS + VERIFY_VERBS)    # the verbs the agents act on
STEP_LABELS = ("derived", "remembered", "assumed", "defined")
# Every step of an answer, and every idea beside it, has one kind of row: the kind the row gets when it is adopted.
# A step that defined a notion and asserted something about it could only be adopted as a claim, and a definition that later
# steps use could not be adopted as one. A step is a claim, a definition or an example, never a question (a question belongs
# in "further"); "defined" is the label of a notion the answer introduces, a standard one being "remembered" with its source.
# A reply logged before has no kind on its steps: they are claims, as they were adopted.
STEP_KINDS = ("claim", "definition", "example")
FURTHER_KINDS = ("claim", "definition", "example", "question")
# A definition row carries Lean of its own, signed once and shared by every statement of the page (R-155): it is
# formalised and re-formalised, never proved, attacked or tested. A question has no statement until an answer is
# proposed, a diagram describes the picture.
FORMALISABLE_KINDS = ("claim", "example", "definition", "assumption")     # an assumption's binders
PROVABLE_KINDS = ("claim", "example")


def formalisable(claim: dict) -> bool:
    return (claim.get("kind") or "claim") in FORMALISABLE_KINDS


def provable(claim: dict) -> bool:
    return (claim.get("kind") or "claim") in PROVABLE_KINDS


def worked(claim: dict, verb: str) -> bool:
    """Whether the agents act on this verb for this claim: the Formaliser's and the Critic's verbs need something
    formalisable (an attack breaks a statement, and a question or a definition asserts none), a Redraw a drawing. An
    exercise takes Check answer and Hints and nothing else (an idea or an answer from the Genius would be its solution); a
    syllabus takes no verb."""
    kind = claim.get("kind")
    if kind == "exercise" or verb in EXERCISE_VERBS + HINT_VERBS:
        return kind == "exercise" and verb in EXERCISE_VERBS + HINT_VERBS
    if verb in VERIFY_VERBS:
        return tutor_result(claim) == "derived"
    if kind == "syllabus":
        return False
    if kind in ("definition", "assumption") and verb in FORMAL_VERBS:
        return verb != "prove"
    if kind == "assumption":
        return False
    return (verb in REQUEST_VERBS_WORKED and (verb not in FORMAL_VERBS + CRITIC_VERBS or provable(claim))
            and (verb not in ANSWER_VERBS or claim.get("kind") == "question")
            and (verb not in FIGURE_VERBS or claim.get("kind") == "diagram"))


def item_name(item: str) -> str:
    """'s3' -> 'step 3', 'fb' -> 'idea b': how an adopted part of a reply is named in the small print."""
    return f"step {item[1:]}" if item[:1] == "s" else f"idea {item[1:]}"


PLACES = {"zbmath mirror": "the zbMATH mirror", "zbmath": "zbMATH", "crossref": "Crossref", "arxiv": "arXiv"}


def not_found_in(quick: bool, references: list[dict], *, hint: bool = True) -> str:
    """Where a remembered result was looked for and not found, from the `reference` events of its step (or of the reply):
    "not found in the local index" said nothing of where nobody looked, and under a quick answer's Euler and do Carmo it
    read as if the books did not exist. A quick answer looks in the index of named theorems by
    name and its references up in the zbMATH mirror; a thorough one also in the papers here, and outside on a tap."""
    places = ["the index of named theorems"] + ([] if quick else ["the papers here", "the zbMATH mirror"])
    queries = [q for r in references for q in r.get("queries") or []]
    for q in queries:
        if (p := PLACES.get(q.get("where"), q.get("where"))) and p not in places:
            places.append(p)
    line = "not found in " + (places[0] if len(places) == 1 else ", ".join(places[:-1]) + " or " + places[-1])
    if queries:
        line += f" ({len(queries)} quer{'y' if len(queries) == 1 else 'ies'})"
    note = next((r["note"] for r in references if r.get("note")), None)
    if note:
        line += f" · {note}"
    return line + (" · Try harder looks further" if quick and hint else "")


def provenance(reply: dict, evidence: list[dict], citations: list[dict], lookups: list[dict], references: list[dict] | None = None) -> str:
    """What was done for an answer of the Genius, in place of a confidence figure (R-58). Computed
    here from the records, like a mark: the model does not write its own provenance."""
    if reply.get("mode") == "attack":
        return attack_provenance(reply, evidence)
    quick = reply.get("stage") == "quick"
    parts = [{"unanswered": "Genius could not answer", "ill-posed": "Genius: the question is ill-posed"}.get(
        reply.get("outcome"), "Genius · quick answer, without reasoning" if quick else "Genius")]
    rounds = int(reply.get("rounds") or 0)
    if quick:                           # one quick reading is not the verification loop, and the line must not read as if it were
        parts.append("Critic agrees on one quick reading · try harder for the thorough answer")
        rounds = None
    if rounds:
        parts.append(f"{rounds} round{'s' if rounds != 1 else ''}")
    n_open = sum(1 for o in reply.get("objections") or [] if o.get("status") == "open")
    if rounds is None:
        pass
    elif rounds:
        parts.append(f"Critic: {n_open} objection{'s' if n_open != 1 else ''} open" if n_open else "Critic: no objection open")
    else:
        parts.append("not verified")
    steps = reply.get("steps") or []
    if steps:
        counts = {lab: sum(1 for s in steps if s.get("label") == lab) for lab in STEP_LABELS}
        if any(counts.values()):            # a plan's lemmas carry no label and are not counted
            parts.append(", ".join(f"{n} {lab}" for lab, n in counts.items() if lab != "defined" or n))
    mine_ev = [e for e in evidence if e.get("replyId") == reply.get("id")]
    if mine_ev:
        parts.append(mine_ev[-1].get("text") or "tested")
    found = [c for c in citations if c.get("replyId") == reply.get("id") and c.get("verified") is True]
    # a passage found under the name a step gives and read differently by the Critic vouches for nothing, but it was
    # found: saying "not found in the local index" sent the mathematician looking for an index that already held the
    # entry. The two are counted apart, and neither gives a mark here.
    confirmed = [c for c in found if (c.get("sense") or {}).get("agreed") is not False]
    disputed = [c for c in found if (c.get("sense") or {}).get("agreed") is False]
    looked = [l for l in lookups if l.get("replyId") == reply.get("id")]
    remembered = sum(1 for s in steps if s.get("label") == "remembered")
    # a publication found for a step, part by part, and no passage of it read (R-150): it exists, nothing more
    cited = {c.get("step") for c in found}
    exist = [f for r in references or [] if r.get("replyId") == reply.get("id") and r.get("step") not in cited
             and (f := reference.folded(r))["exists"]]
    if confirmed:
        parts.append(f"Librarian: {len(confirmed)} passage{'s' if len(confirmed) != 1 else ''}")
    if exist:
        off = sum(1 for f in exist if f["differs"])
        parts.append(f"Librarian: {len(exist)} reference{'s' if len(exist) != 1 else ''} found, passage not checked"
                     + (f" ({off} with parts that differ)" if off else ""))
    if disputed:
        parts.append(f"Librarian: {len(disputed)} passage{'s' if len(disputed) != 1 else ''} found under the name given, "
                     f"{'their' if len(disputed) != 1 else 'its'} sense read differently by the Critic")
    elif not confirmed and not exist and remembered:
        mine = [r for r in references or [] if r.get("replyId") == reply.get("id")]
        parts.append("Librarian: remembered steps " + not_found_in(quick, mine, hint=False)
                     + (f" ({len(looked)} lookup{'s' if len(looked) != 1 else ''} outside)" if looked else ""))
    if reply.get("note"):
        parts.append(str(reply["note"]))
    return " · ".join(parts)


def lane_of(verb: str) -> str:
    """Which kind of work a verb is. A claim has one job at a time per lane, so "ideas" or "test examples" does not wait
    behind a proof search on the same claim (invariant 8)."""
    if verb in LIBRARIAN_VERBS:
        return "librarian"
    if verb in RESEARCH_VERBS:
        return "research"
    if verb in EXERCISE_VERBS + VERIFY_VERBS:     # its own lane: a Check answer runs while a hint is written
        return "exercise"
    if verb in HINT_VERBS:
        return "genius"
    if verb in CRITIC_VERBS:            # its own lane: an attack does not wait behind "ideas", nor is a tap on one an undo of the other
        return "critic"
    if verb == "section":               # an editing note's section, the Chair's, started by the driver (R-282)
        return "section"
    if verb == "review":                # the work of a reviewed change (agents/review.py), started by the driver
        return "review"
    # a Redraw is on the genius lane whoever draws it: the lane of the row's pictures and answers
    return ("genius" if verb in GENIUS_VERBS + FIGURE_VERBS or verb == "answer" else "experimenter" if verb in EXPERIMENTER_VERBS
            else "formal")


def ended_after(cid: str, by_type: dict[str, list[dict]], tap: dict, lane: str = "formal") -> dict | None:
    """The note that ended the job this tap started, when it ended without what was asked and said why (`reason`):
    the row says the reason instead of "requested · waiting for the agents", which would stand for good after a job
    that ended with nothing waiting."""
    notes = [e for e in by_type.get("progress", []) if e.get("claimId") == cid and (e.get("lane") or "") == lane
             and e.get("done") and e.get("reason") and _order(e) > _order(tap)]
    return max(notes, key=_order) if notes else None


def fault_of(cid: str, by_type: dict[str, list[dict]]) -> dict | None:
    """The row's warning sign: a lane whose last note ended on an `error` (a failed call anywhere in the job's
    chain, agents/faults.py), and no tap on that lane since. The newest such lane's note, or None. Not a mark: the marks
    are computed as ever and stand beside it (R-28)."""
    last: dict[str, dict] = {}
    for e in sorted((e for e in by_type.get("progress", []) if e.get("claimId") == cid), key=_order):
        last[e.get("lane") or ""] = e
    out = None
    for lane, note in last.items():
        if not (note.get("done") and note.get("error")):
            continue
        if any(_order(r) > _order(note) and lane_of(str(r.get("verb"))) == lane
               for r in by_type.get("request", []) if r.get("claimId") == cid):
            continue
        # the review's lane has no tap of its own: its fault ends with the row's next statement or signature, or
        # "stopped: the driver ended" would stay on rows signed since and the change accepted
        if lane == "review" and any(_order(e) > _order(note) for t in ("statement", "signature")
                                    for e in by_type.get(t, []) if e.get("claimId") == cid):
            continue
        if out is None or _order(note) > _order(out):
            out = note
    return out


# What ends a lane's note besides its next note: the record the lane was working towards. A record of another lane ends
# nothing here (a Librarian's lookup must not wipe the Genius's "thinking" and leave the row reading as idle). A note
# without a lane, from an older log, ends at any record, as it always did.
# a withdraw ends the formal lane's note: the statement that ended it is taken back, and without
# this its "reading the definition back" stood again, the row busy for good
LANE_ENDS = {"formal": ("statement", "gap", "search", "certificate", "breakdown", "agreement", "citation", "lemmas", "cancel", "withdraw"), "genius": ("reply", "hint", "cancel"),
             "exercise": ("cancel",),         # its note ends when the job says done: a statement or a certificate is a stage of it
             "experimenter": ("evidence", "cancel"), "librarian": ("literature", "citation", "cancel"), "critic": ("reply", "cancel"),
             "research": ("literature", "citation", "cancel")}


def reply_lane(e: dict) -> str:
    """The lane a reply belongs to, by its mode: two lanes write replies, and neither's reply may end the other's
    note, nor an undo on one take back the other's."""
    return "critic" if e.get("mode") == "attack" else "formal" if e.get("mode") == "plan" else "genius"
ANY_RECORD = ("statement", "gap", "search", "certificate", "breakdown", "citation", "agreement", "reply", "evidence", "lookup", "literature", "lemmas", "cancel")


def left_print(left: list[dict]) -> str:
    """What a search was not given: the rows whose signed statements define a
    name this row's file defines in other words, so `agents/assemble.compatible` left them out of the stubs; the
    row says so, since a search without them takes longer or fails. Three rows at most, then how many more."""
    named = [f"{l.get('ref')} ({', '.join(l.get('names') or [])})" for l in left[:3]]
    more = f" and {len(left) - 3} more" if len(left) > 3 else ""
    if len(left) == 1:
        names = left[0].get("names") or []
        return f"{left[0].get('ref')} not used: its {', '.join(names)} {'is' if len(names) == 1 else 'are'} worded otherwise than this row's"
    return f"{', '.join(named)}{more} not used: their definitions are worded otherwise than this row's"


def gap_print(gap: dict) -> str:
    """The small print of a claim whose newest formalisation is a gap (R-47): "not formalised: Mathlib lacks …".
    The model's text is meant to be a noun phrase, but it may write a sentence that starts the same way; one opening is
    folded in and the rest is cut to the width of a row. The full text is in the row's detail, from the record."""
    text = " ".join(str(gap.get("text") or "").split())
    text = re.sub(r"^(Mathlib\s+(lacks|has\s+no|has\s+nothing\s+(for|to\s+state))\s+)", "", text, flags=re.I).rstrip(".")
    if len(text) > 200:
        text = text[:199].rstrip() + "…"
    out = f"not formalised: Mathlib lacks {text}" if text else "not formalised: Mathlib lacks what the claim needs"
    # what was searched before the gap stood
    if gap.get("unchecked"):
        out += f" · unchecked: {str(gap['unchecked'])[:80]}"
    elif gap.get("found"):
        out += f" · searched {', '.join(gap.get('searched') or [])[:80]}; found {', '.join(gap['found'][:3])[:120]}, which the Formaliser says do not fit"
    elif gap.get("searched"):
        out += f" · searched {', '.join(gap['searched'])[:100]}: nothing found"
    return out


def active_notes(cid: str, by_type: dict[str, list[dict]]) -> list[dict]:
    """The progress notes in force for a claim, oldest first: per lane the last note, unless it says done or a record
    that ends the lane follows it. A record made for a reply (the Genius's test, a step's passage) ends no lane."""
    last: dict[str, dict] = {}
    for e in sorted((e for e in by_type.get("progress", []) if e.get("claimId") == cid), key=_order):
        last[e.get("lane") or ""] = e
    notes = []
    for lane, note in last.items():
        ends = LANE_ENDS.get(lane, ANY_RECORD) if lane else ANY_RECORD
        # a cancel ends the note of the lane it cancelled and of no other: the other lanes go on working (invariant 8)
        closed = any(_order(e) > _order(note) for t in ends for e in by_type.get(t, [])
                     if e.get("claimId") == cid and not (lane and e.get("replyId") and t in ("evidence", "citation"))
                     and not (t == "cancel" and e.get("lane") != lane)
                     and not (t == "reply" and lane in ("genius", "critic") and reply_lane(e) != lane))
        if not note.get("done") and not closed:
            notes.append(note)
    return sorted(notes, key=_order)


def notes_print(notes: list[dict]) -> str:
    # what the job has spent so far, when it has (no ceiling per job, its cost in sight)
    return " · ".join(f"{n.get('agent', 'agent')}: {n.get('text', '')}" + (f" · ${n['cost']:.2f}" if n.get("cost") else "") for n in notes)


def mark_of(claim: dict, by_type: dict[str, list[dict]]) -> Mark:
    if claim.get("kind") == "exercise":
        notes = active_notes(claim["id"], by_type)
        active = {**notes[-1], "print": notes_print(notes)} if notes else None
        m = exercise_mark(claim, by_type, active)
        m.progress, m.notes = active, notes
        return m
    m, active = _mark_of(claim, by_type)
    m.progress = active
    m.notes = active_notes(claim["id"], by_type)
    if m.marks == ["open"]:
        m.small_print = _open_print(claim, by_type, m.small_print, active)
        draft = open_draft(claim["id"], by_type)
        if draft:                          # on the row as soon as it exists, unchecked (R-233); it changes no mark
            short = " ".join(str(draft.get("short") or "").split())
            state = "its checks failed" if draft_failed(claim["id"], draft, by_type) else "not yet checked"
            m.small_print = f"the Genius's draft, {state}: {short[:140] + ('…' if len(short) > 140 else '')} · {m.small_print}"
    if claim.get("proposedBy") == "external":   # a row a program wrote (R-259): never taken for the person's, whatever its mark
        m.small_print = f"written by the program {claim.get('client') or '?'} · {m.small_print}"
    return m


def draft_failed(cid: str, draft: dict, by_type: dict[str, list[dict]]) -> bool:
    """Whether the Genius's job that wrote this draft ended without its reply: a failed `told` of the Genius's lane on
    the claim after the draft (a crash in the checks, say), so the row does not say the draft is still being checked."""
    after = draft.get("seq") or 0
    return any(t.get("claimId") == cid and t.get("lane") == "genius" and str(t.get("status") or "").startswith("failed")
               and (t.get("seq") or 0) > after for t in by_type.get("told", []))


def open_draft(cid: str, by_type: dict[str, list[dict]]) -> dict | None:
    """The newest draft of the Genius's on a claim whose reply is not on the record yet, or None."""
    answered = {r.get("id") for r in by_type.get("reply", []) if r.get("claimId") == cid}
    return next((d for d in reversed(by_type.get("draft", [])) if d.get("claimId") == cid and d.get("replyId") not in answered), None)


def _open_print(claim: dict, by_type: dict[str, list[dict]], sp: str, active: dict | None) -> str:
    """The small print of an open claim, completed: a tap the Genius or the Experimenter has not answered yet, the
    Genius's provenance where it replied, the Experimenter's evidence (R-7), and who proposed the claim. None of this
    can change the mark."""
    cid = claim["id"]
    mine = lambda t: [e for e in by_type.get(t, []) if e.get("claimId") == cid]
    replies, evidence, searches = mine("reply"), mine("evidence"), mine("literature")
    nothing = sp in ("no evidence yet", "Librarian searching", "no citation found")
    if not active:
        ended = {e.get("requestId") for e in mine("figure") + mine("told")}      # a Redraw ends in a figure, or in its job's record
        pending = [r for r in mine("request") if r.get("verb") in GENIUS_VERBS + EXPERIMENTER_VERBS + LIBRARIAN_VERBS + RESEARCH_VERBS + FIGURE_VERBS
                   and not _answered(r, replies, evidence, searches, ended)]
        if pending:
            sp, nothing = f"{pending[-1]['verb']} requested · waiting for the agents", False
        elif replies and nothing:
            answers = [r for r in replies if r.get("mode") == "answer"] or replies
            sp, nothing = provenance(answers[-1], evidence, by_type.get("citation", []), mine("lookup"), mine("reference")), False
    if searches:                # R-7: what the last Literature tap found, or where it looked when it found nothing
        found = [c for c in by_type.get("citation", []) if c.get("id") in (searches[-1].get("found") or []) and c.get("claimId") == cid]
        said = " · ".join(pointer_print(c, question=claim.get("kind") == "question") for c in found) or (
            research_print(searches[-1]) if searches[-1].get("kind") == "research" else literature_print(searches[-1]))
        sp, nothing = (said, False) if nothing else (f"{sp} · {said}", False)
    shown = [e for e in evidence if not e.get("replyId")]          # an answer's own test is already in its provenance
    if shown and shown[-1].get("text"):
        sp = shown[-1]["text"] if nothing else f"{sp} · {shown[-1]['text']}"
    if claim.get("figureId"):              # an agent's figure (server/figures.py): ink, which no evidence is about
        who = {"genius": "the Genius", "chair": "the tutor"}.get(claim.get("proposedBy"), "the Experimenter")
        return f"drawn by {who} · ink" + ("" if nothing else f" · {sp}")
    if claim.get("proposedBy") in ("genius", "critic"):        # the Critic's: a counterexample or a repair from an attack
        sp = f"proposed by the {claim['proposedBy'].capitalize()} · {item_name(str(claim.get('item') or ''))} · {sp}"
    return sp


ATTACK_HEADS = {"counterexample": "Critic: a counterexample, confirmed by a second program", "hole": "Critic: a hole in the statement",
                "stands": "Critic: no hole found", "unanswered": "Critic: the attack wrote nothing"}


def attack_provenance(reply: dict, evidence: list[dict]) -> str:
    """What an attack did, from the records: what it found, how its counterexample was checked, its programs.
    It never says the row is false: only the kernel may (invariant 1), and the line ends saying so when a counterexample stands."""
    parts = [ATTACK_HEADS.get(reply.get("outcome"), "Critic")]
    w = reply.get("witness") or {}
    if w.get("verdict") and reply.get("outcome") != "counterexample":
        parts.append(f"a reported counterexample was {w['verdict']} by a second program")
    runs = [e for e in evidence if e.get("replyId") == reply.get("id")]
    if runs:
        parts.append(f"{len(runs)} program{'s' if len(runs) != 1 else ''} run")
    if reply.get("outcome") == "counterexample":
        parts.append("not kernel-checked: adopt the counterexample and formalise it for refuted")
    if reply.get("note"):
        parts.append(str(reply["note"]))
    return " · ".join(parts)


LITERATURE_PLACES = {"names": "named theorems", "shelf": "your papers", "zbmath": "zbMATH", "crossref": "Crossref", "arxiv": "arXiv"}


def literature_print(search: dict) -> str:
    """What a Literature tap that found nothing says: where it looked, and its note when something stood in the way."""
    where = list(dict.fromkeys(LITERATURE_PLACES.get(s.get("where"), str(s.get("where"))) for s in search.get("searched") or []))
    said = "literature: nothing found" + (f" · searched {', '.join(where)}" if where else "")
    return said + (f" · {search['note']}" if search.get("note") else "")


RESEARCH_SAID = {"stated": "stated in a work", "related": "related works, none states it", "not found": "nothing found"}


def research_print(search: dict) -> str:
    """What a research task that made no row `known` says on the tapped row: when it searched, what its report concluded,
    how many queries it sent (R-65, §5.4 of the plan); its report and its queries are behind a tap on the row."""
    when = time.strftime("%-d %b", time.localtime(int(search.get("t0") or 0) / 1000)) if search.get("t0") else ""
    n = int((search.get("counts") or {}).get("queries") or 0)
    if str(search.get("note") or "").startswith("not started"):        # the gate (agents/research.gate): nothing was searched
        return f"research {search['note']}"
    parts = [f"research {when}".strip(), RESEARCH_SAID.get(search.get("verdict") or "", "no report") if not search.get("note")
             or search.get("report") else str(search["note"]), f"{n} quer{'y' if n == 1 else 'ies'}"]
    if search.get("cut"):                   # agents/research_report.cut_report: the stored report is not the whole
        parts.append(f"report cut at {REPORT_KEPT:,} of {int(search['cut']):,} characters")
    return " · ".join(parts)


def pointer_print(c: dict, *, question: bool = False) -> str:
    """What the tapped row says about a passage found for it. The passage's own row carries the `known` mark; this row keeps
    its mark and says how the two relate, as far as both readers agree on it."""
    if c.get("verified") is not True:
        return "literature: a passage was pointed to, but it is not verbatim"
    label = cite_label(c)
    if not literature_row_due(c):
        return f"literature: a passage in {label}, but its restatement did not pass the second reading"
    agreed = (c.get("sense") or {}).get("agreed") is not False
    if agreed and c.get("polarity") == "negates":
        return f"the literature says {'no' if question else 'this is false'}: {label}"
    if agreed:
        return f"{'answered in' if question else 'stated in'} the literature: {label}"
    return f"related in the literature: {label}"


def _answered(request: dict, replies: list[dict], evidence: list[dict], searches: list[dict] = (), ended: set = frozenset()) -> bool:
    if request.get("verb") in FIGURE_VERBS:
        return request.get("id") in ended
    if request.get("verb") in GENIUS_VERBS + CRITIC_VERBS:
        return any(r.get("requestId") == request.get("id") for r in replies)
    if request.get("verb") in LIBRARIAN_VERBS + RESEARCH_VERBS:
        return any(s.get("requestId") == request.get("id") for s in searches)
    return any(_order(e) > _order(request) for e in evidence)


def step_citations(claim: dict, by_type: dict[str, list[dict]]) -> list[dict]:
    """The passages that vouch for an adopted step (an adopted "remembered" step that the Librarian confirmed is
    `known`). The citation was filed for step n of reply r under the question; the adopted claim is the one
    with `replyId` r and `item` "s<n>". Verbatim, and both readers agree: the conditions of any `known`."""
    if claim.get("proposedBy") != "genius" or not claim.get("replyId") or not str(claim.get("item") or "").startswith("s"):
        return []
    return [e for e in by_type.get("stepCitation", []) if e.get("replyId") == claim["replyId"] and f"s{e.get('step')}" == claim["item"]
            and e.get("verified") is True and (e.get("sense") or {}).get("agreed") is not False]


def tutor_result(claim: dict) -> str | None:
    """How the tutor stands behind a result it stated (R-151): "derived", "remembered" or "assumed" on a chair
    claim, else None. The server copies the label onto the row only on a tutor page (server/app.asked_row), so a labelled
    chair claim is a tutor's result wherever the fold meets one."""
    if claim.get("proposedBy") == "chair" and claim.get("kind") == "claim" and claim.get("label") in RESULT_LABELS:
        return claim["label"]
    return None


def statement_readings(cid: str, by_type: dict[str, list[dict]]) -> dict[str, dict]:
    """statementId -> the newest of the Critic's readings of that statement against the row's words (a `check` of stage
    "statement"): an exercise's (R-148), and a tutor's derived result's (R-153)."""
    out: dict[str, dict] = {}
    for c in sorted((e for e in by_type.get("check", []) if e.get("claimId") == cid and e.get("stage") == "statement"), key=_order):
        out[c.get("statementId")] = c
    return out


from server.defs import read_by_critic       # noqa: E402  (pure, like this module)
from server.assumptions import print_of as assumption_print     # noqa: E402


def definition_print(claim: dict, by_type: dict[str, list[dict]], signed: str | None, newest: dict, requests: list[dict]) -> str:
    """A definition row's small print (R-155): its Lean name and whether it is signed; a definition carries no
    mark but `open`, and is never proved."""
    names = ", ".join(newest.get("decls") or []) or "its Lean"
    again = [r for r in requests if r.get("verb") in ("reformalise", "formalise") and not r.get("stop")]
    if again and _order(again[-1]) > _order(newest):
        done = ended_after(claim["id"], by_type, again[-1])
        return f"definition · {done['reason']}" if done else "definition · formalised again · waiting for the agents"
    if signed and newest.get("id") != signed:
        return f"definition · version {newest.get('version') or ''} awaits signature · replaces the signed one".replace("  ", " ")
    if signed:
        read = signed and not any(e.get("claimId") == claim["id"] for e in by_type.get("signature", []))
        return f"definition · {names} · " + ("Critic agrees with self-signed tutor definition" if read else "signed")
    if definition_refused(claim, by_type, newest):
        return f"definition · {names} · Critic rejects self-signed tutor definition."
    with_ = f" · proposed with {claim['proposedWith']}" if claim.get("proposedWith") else ""
    return f"definition · {names} · awaits signature{with_}"


def definition_refused(claim: dict, by_type: dict[str, list[dict]], newest: dict) -> bool:
    """On a tutor page: the Critic's newest reading of the definition row's newest statement against the tutor's words
    disagrees, so nothing stands in place of a signature (R-153)."""
    readings = [c for c in by_type.get("check", []) if c.get("claimId") == claim["id"] and c.get("stage") == "definition"
                and c.get("statementId") == newest.get("id")]
    return bool(readings) and max(readings, key=_order).get("agree") is False


def read_in_place(claim: dict, by_type: dict[str, list[dict]]) -> str | None:
    """The statement that stands in for a signature on a tutor's derived result (a written case amending
    invariants 2 and 3, R-153): the newest statement whose newest reading by the Critic agrees. Nobody signs it; the
    tutor's own proof is checked by the kernel against what the Critic read the Lean to say. None anywhere else."""
    if tutor_result(claim) != "derived":
        return None
    readings = statement_readings(claim["id"], by_type)
    agreed = [s for s in by_type.get("statement", []) if s.get("claimId") == claim["id"] and (readings.get(s["id"]) or {}).get("agree") is True]
    return agreed[-1]["id"] if agreed else None


def _mark_of(claim: dict, by_type: dict[str, list[dict]]) -> tuple[Mark, dict | None]:
    cid = claim["id"]
    sigs = [e for e in by_type.get("signature", []) if e.get("claimId") == cid]
    signed = sigs[-1].get("statementId") if sigs else (read_in_place(claim, by_type) if claim.get("kind") not in ("definition", "assumption")
                                                        else read_by_critic(cid, by_type) if claim.get("kind") == "definition" else None)
    statements = {e["id"]: e for e in by_type.get("statement", []) if e.get("claimId") == cid}
    if not sigs and claim.get("residueOf"):
        # a residue (R-180): its statement derived by code from the open leaves, never signed; it stands in
        # for a signature only when the mark rules derive the same Lean again (server/plans.residue_standing)
        from server.plans import residue_standing
        signed = residue_standing(claim, statements, by_type.get("subgoal", []))
    certs = [e for e in by_type.get("certificate", []) if e.get("claimId") == cid
             and signed is not None and e.get("statementId") == signed and certificate_accepted(e)]
    cert = certs[-1] if certs else None
    if cert is None and signed is not None:
        # compiled, its certificate not back yet: proved, dashed (R-272)
        tentative = [e for e in pending_proofs(cid, by_type) if e.get("statementId") == signed]
        cert = tentative[-1] if tentative else None
    if cert is None and signed in statements:
        # refuted (invariant 2): the kernel accepted a proof of the signed statement's negation, and that negation is
        # exactly what server/negation.py makes of the signed text, whoever wrote the event
        st = statements[signed]
        derived = derivations(st.get("lean") or "", st.get("theorem") or "")
        negs = {e["id"] for e in by_type.get("negation", []) if e.get("claimId") == cid and e.get("negationOf") == signed
                and e.get("lean") in derived and e.get("theorem") == f"{st.get('theorem')}_neg"}
        refuting = [e for e in by_type.get("certificate", []) if e.get("claimId") == cid and e.get("statementId") in negs
                    and certificate_accepted(e)]
        cert = refuting[-1] if refuting else None
    breakdowns = [e for e in by_type.get("breakdown", []) if cert and e.get("certificateId") in proof_ids(cert)]
    # a passage the Librarian found for one step of a reply is about that step, not about the claim (R-59)
    # and a passage whose sense the second reader disputes is found, not known (R-6 checks the words, not their sense)
    # and a passage found on a Literature tap marks the row the server wrote for it, not the row that was tapped:
    # the literature's statement and the mathematician's are never silently identified. Older citations carry no requestId.
    citations = [e for e in by_type.get("citation", []) if e.get("claimId") == cid and e.get("verified") is True and not e.get("replyId")
                 and not e.get("requestId") and (e.get("sense") or {}).get("agreed") is not False] + step_citations(claim, by_type)
    searches = [e for e in by_type.get("search", []) if e.get("claimId") == cid]
    requests = [e for e in by_type.get("request", []) if e.get("claimId") == cid and e.get("verb") in FORMAL_VERBS
                and formalisable(claim) and worked(claim, e["verb"])]   # a prove on a definition, or any on a question, waits for nothing
    # An agent's progress note is current until its lane's record follows it, or the agent says it is done.
    notes = active_notes(cid, by_type)
    active = {**notes[-1], "print": notes_print(notes)} if notes else None         # the newest note; its print names every lane at work
    return _rules(claim, by_type, cid, signed, statements, cert, breakdowns, citations, searches, requests, active), active


def _rules(claim, by_type, cid, signed, statements, cert, breakdowns, citations, searches, requests, active) -> Mark:
    def waiting(tap: dict, verb: str) -> Mark:
        """A tap the formal lane has not answered with a record: waiting, unless its job ended and said why."""
        done = ended_after(cid, by_type, tap)
        if done:
            return Mark(["open"], done["reason"], True, evidence={"progressId": done.get("id"), "outputs": done.get("outputs") or []})
        # what the tap wrote was withdrawn since: answered, and taken back; no agent is waiting
        took = [w for w in by_type.get("withdraw", []) if w.get("claimId") == cid and not w.get("undoes") and _order(w) > _order(tap)]
        if took:
            return Mark(["open"], f"its statement withdrawn · {'Re-formalize' if verb == 'reformalise' else 'Formalise'} writes one again", True,
                        evidence={"withdrawId": took[-1].get("id")})
        return Mark(["open"], f"{verb} requested · waiting for the agents", True, evidence={"requestId": tap.get("id")})

    marks: list[str] = []
    prints: list[str] = []
    complete = True
    kernel_s = None
    if cert:
        secs = cert.get("seconds") or {}
        kernel_s = round(sum(float(v) for v in secs.values() if isinstance(v, (int, float))), 1) if isinstance(secs, dict) else None
        negation = bool(statements.get(signed, {}).get("negation")) or cert.get("statementId") != signed
        marks.append("refuted" if negation else "proved")
        line = ("counterexample · " if negation else "") + (pending_print(cert) if cert.get("pending") else
                                                             f"kernel {kernel_s} s" if kernel_s is not None else "kernel")
        if cert.get("pending"):
            complete = False
        # what graded it, not where (the Lean toolchain is what counts, not the machine): the toolchain of the
        # certificate's environment (invariant 5); a record without one says nothing
        tc = (cert.get("env") or {}).get("toolchain") if isinstance(cert.get("env"), dict) else None
        if tc:
            line += f" · {str(tc).split(':')[-1]}"
        if claim.get("residueOf") and not any(e.get("claimId") == cid for e in by_type.get("signature", [])):
            line += " · derived by code, not signed" + (": this route is dead" if negation else "")
        if tutor_result(claim) == "derived" and not any(e.get("claimId") == cid for e in by_type.get("signature", [])):
            line += " · Critic agrees with self-signed tutor claim"
        if not breakdowns:
            complete = False
            line += " · breakdown pending"
        prints.append(line)
    if citations:
        marks.append("known")
        c = citations[-1]
        # for a question the passage answers it: "no" when it negates what was asked (the row `known`, and the answer no)
        question = claim.get("kind") == "question"
        sense = ("the answer is no · " if question else "false · ") if c.get("polarity") == "negates" else ("answered · " if question else "")
        shelf = (c.get("shelf") or {})
        sp = source_print(c)
        prints.append(("from the literature · " if claim.get("proposedBy") == "librarian" else
                       f"remembered by the Genius, confirmed · {item_name(str(claim.get('item') or ''))} · " if claim.get("proposedBy") == "genius" else
                       "remembered by the tutor, confirmed · " if tutor_result(claim) == "remembered" else "")
                      + sense + cite_label(c) + (f" · {sp}" if sp else "")
                      + (" · typeset by the Librarian" if c.get("typeset") else "")
                      + (" · fetched by the Librarian" if shelf.get("by") == "librarian" else ""))
    if marks:
        if active:
            prints.append(active["print"])
        return Mark(marks, " · ".join(prints), complete, kernel_s,
                    {"certificateId": cert["id"] if cert else None, "citationIds": [c["id"] for c in citations],
                     **({"pending": True} if cert and cert.get("pending") else {})},
                    preprint=bool(citations) and standing(citations[-1]) == "preprint")

    # open: say what evidence exists and what is being done (R-7)
    if active:
        return Mark(["open"], active["print"], True, evidence={"progressId": active.get("id")})
    # A tap after a stopped or skipped search supersedes it until the agents append a new search event.
    superseded = bool(requests and searches and searches[-1].get("status") in ("stopped", "skipped", "conditional")
                      and _order(requests[-1]) > _order(searches[-1]))
    if superseded:
        return waiting(requests[-1], requests[-1]['verb'])
    newest = ([e for e in by_type.get("statement", []) if e.get("claimId") == cid and not e.get("equivalence")] or [None])[-1]   # the log's order
    if claim.get("kind") == "definition" and newest:
        text = definition_print(claim, by_type, signed, newest, requests)
        return Mark(["open"], text, True, suspect=text.endswith("Critic rejects self-signed tutor definition."))
    if claim.get("kind") == "assumption" and newest:
        def again() -> str | None:
            taps = [r for r in requests if r.get("verb") in ("reformalise", "formalise") and not r.get("stop")]
            if taps and _order(taps[-1]) > _order(newest):
                done = ended_after(claim["id"], by_type, taps[-1])
                return done["reason"] if done else "formalised again · waiting for the agents"
            return None
        return Mark(["open"], assumption_print(claim, signed, newest, requests, again), True)
    if signed and newest and newest.get("id") != signed:
        # a re-formalization of a signed statement (R-44, version 7): the new version waits for its own signature
        return Mark(["open"], f"statement {newest.get('version') or ''} awaits signature · replaces the signed one".replace("  ", " "), True)
    searches = [e for e in searches if not e.get("statementId") or e.get("statementId") == signed]   # of the statement signed now
    if searches:
        s = searches[-1]
        status, turn, mx, note = s.get("status"), s.get("turn", 0), s.get("maxTurns", 0), (s.get("note") or "").strip()
        last = (s.get("lastMessage") or "").strip().splitlines()
        head = last[0][:60] if last else ""
        if status == "running":
            sp = f"proof search: turn {turn} of {mx}" + (f" · {head}" if head else "")
        elif status == "stopped":
            sp = f"search stopped after {turn} turns" + (f": {note}" if note else "")
        elif status == "skipped":
            sp = note or "search not run in this cut"
        elif status == "ready":
            sp = "signed · proof search queued"
        elif status == "conditional":           # R-91: a proof from the plan's earlier steps, open until they are proved
            sp = f"conditional: {note}" if note else "conditional proof"
        else:
            sp = note or "proof search"
        if s.get("leftOut"):
            sp += " · " + left_print(s["leftOut"])
        # the search on the negation ended on a decline: what the prover argued, one tap away
        declined = [e for e in by_type.get("search", []) if e.get("claimId") == cid and e.get("declined") and e.get("statementId") != signed
                    and _order(e) > _order(searches[0])]          # of the search on the statement signed now
        outputs = []
        if declined:
            d = declined[-1]
            sp += f" · negation search: declined at turn {d.get('turn', 0)}, the prover says: {d['declined'][:100]}"
            outputs = [d["file"]] if d.get("file") else []
        derived = tutor_result(claim) == "derived" and not any(e.get("claimId") == cid for e in by_type.get("signature", []))
        return Mark(["open"], ("Critic agrees with self-signed tutor claim · " if derived else "") + sp, True, None,
                    {"searchId": s.get("id"), **({"outputs": outputs} if outputs else {})},
                    suspect=derived and status == "stopped")
    if signed and tutor_result(claim) == "derived" and not any(e.get("claimId") == cid for e in by_type.get("signature", [])):
        return Mark(["open"], "Critic agrees with self-signed tutor claim · to be proved", True)
    if signed and claim.get("residueOf") and not any(e.get("claimId") == cid for e in by_type.get("signature", [])):
        # a residue's statement was frozen when the driver wrote it: nothing waits for a `search ready`
        return Mark(["open"], "residue · derived by code, not signed · tap Prove to search it", True)
    if signed:                                   # between the signature and the server's `search ready` (R-10)
        return Mark(["open"], "signed · freezing the statement", True)
    mine = [e for e in by_type.get("statement", []) if e.get("claimId") == cid]
    gaps = [e for e in by_type.get("gap", []) if e.get("claimId") == cid and formalisable(claim)]
    if gaps and (not mine or _order(gaps[-1]) > _order(mine[-1])):
        # The Formaliser's newest word is that Mathlib has nothing to state the claim with (R-47). It is a record,
        # so the tap that asked for it is answered, and the row says so until the next tap or a statement.
        if requests and _order(requests[-1]) > _order(gaps[-1]):
            verb = "re-formalization" if requests[-1]["verb"] == "reformalise" else requests[-1]["verb"]
            return waiting(requests[-1], verb)
        return Mark(["open"], gap_print(gaps[-1]), True, evidence={"gapId": gaps[-1].get("id")})
    again = [r for r in requests if r.get("verb") == "reformalise"]
    if mine and again and _order(again[-1]) > _order(mine[-1]):
        return waiting(again[-1], "re-formalization")
    if tutor_result(claim) == "derived" and not mine:      # proved by the workspace from the tutor's proof (R-153)
        taps = [r for r in by_type.get("request", []) if r.get("claimId") == cid and r.get("verb") in VERIFY_VERBS and not r.get("stop")]
        if taps:
            done = ended_after(cid, by_type, taps[-1], "exercise")
            return Mark(["open"], f"the tutor's result · {done['reason']}" if done else "the tutor's result · to be proved · waiting for the agents",
                        True, evidence={"requestId": taps[-1].get("id")}, suspect=bool(done))
        return Mark(["open"], "the tutor's result · not proved", True)
    if mine and tutor_result(claim) == "derived":      # the Critic reads it in place of a signature (R-153)
        reading = statement_readings(cid, by_type).get(mine[-1]["id"])
        if reading is None:
            return Mark(["open"], "the tutor's result · statement written · the Critic reads it", True)
        if reading.get("agree") is not False:      # agreed: read_in_place stands it in for a signature
            return Mark(["open"], "Critic agrees with self-signed tutor claim", True, evidence={"checkId": reading.get("id")})
        return Mark(["open"], "Critic rejects self-signed tutor claim.", True,
                    evidence={"checkId": reading.get("id")}, suspect=True)
    if mine:
        by = " · written by Sage" if mine[-1].get("pipeline") == "sage" else ""
        return Mark(["open"], "statement awaits signature" + by, True)
    if requests:                                 # a tap on a row
        return waiting(requests[-1], requests[-1]['verb'])
    tutor = tutor_result(claim)
    if tutor == "assumed":
        return Mark(["open"], "assumed by the tutor", True)
    librarian = [e for e in by_type.get("citation", []) if e.get("claimId") == cid and not e.get("replyId") and not e.get("requestId")]   # unverified attempts
    if tutor == "remembered" and not any(e.get("verified") is True for e in librarian):
        # what the Librarian found of the publication the tutor names (R-152), part by part (R-150)
        refs = [reference.folded(r) for r in by_type.get("reference", []) if r.get("claimId") == cid and not r.get("replyId")]
        if not refs:
            return Mark(["open"], "remembered by the tutor · not looked up", True)
        f = refs[-1]
        if not f["exists"]:
            return Mark(["open"], "remembered by the tutor · the reference was not found", True)
        return Mark(["open"], f"remembered by the tutor · the reference exists ({f['label']}), passage not checked"
                    + (f" · differs in {', '.join(f['differs'])}" if f["differs"] else ""), True)
    if any(e.get("verified") is True for e in librarian):
        return Mark(["open"], "a passage was found, but the Critic reads its sense differently", True)
    if librarian:
        return Mark(["open"], "no citation found", True)
    return Mark(["open"], "Librarian searching" if claim.get("librarianStarted") else "no evidence yet", True)


def exercise_mark(claim: dict, by_type: dict[str, list[dict]], active: dict | None = None) -> Mark:
    """The mark of an exercise row (written cases amending invariants 2 and 3; R-148): `answered`
    when, for one statement S of the exercise,
      - the newest of the Critic's readings of S against the exercise's words agrees (S is not signed: this reading takes
        the signature's place),
      - the kernel accepted a proof of S under the conditions of `proved` (certificate_accepted), and
      - the newest of the Critic's comparisons of the mathematician's answer with that proof lists no gap.
    A comparison made without a proof (`unproved`: the prover wrote none) names no certificate and so never counts; the
    small print shows it, saying it is not backed by a Lean proof. Nitpicks never withhold it; they are its remarks; a step that `holds` is neither. Otherwise `open`, the small print saying which part failed. A model's
    reading may withhold the mark, never grant it: every condition is a record, and the kernel's is re-derived here."""
    cid = claim["id"]
    mine = lambda t: sorted((e for e in by_type.get(t, []) if e.get("claimId") == cid), key=_order)
    checks = mine("check")
    hints = mine("hint")
    hint_note = f" · {len(hints)} hint{'s' if len(hints) != 1 else ''} taken" if hints else ""
    readings: dict[str, dict] = {}
    for c in checks:
        if c.get("stage") == "statement":
            readings[c.get("statementId")] = c          # the newest reading of each statement
    agreed = [s for s, c in readings.items() if c.get("agree") is True]
    # the accepted certificates, newest first, after them the files compiled whose certificate is not back (R-272)
    for cert in [*reversed(mine("certificate")), *reversed(pending_proofs(cid, by_type))]:
        if cert.get("statementId") not in agreed or not (cert.get("pending") or certificate_accepted(cert)):
            continue
        comps = [c for c in checks if c.get("stage") == "comparison" and c.get("certificateId") in proof_ids(cert)]
        secs = cert.get("seconds") or {}
        kernel_s = round(sum(float(v) for v in secs.values() if isinstance(v, (int, float))), 1) if isinstance(secs, dict) else None
        tc = (cert.get("env") or {}).get("toolchain") if isinstance(cert.get("env"), dict) else None
        line = (pending_print(cert).replace("Prove checks", "Check answer checks") if cert.get("pending") else
                (f"kernel {kernel_s} s" if kernel_s is not None else "kernel") + (f" · {str(tc).split(':')[-1]}" if tc else ""))
        if not comps:
            if active:
                return Mark(["open"], f"proved from your answer · {active['print']}", True, kernel_s, {"certificateId": cert["id"]})
            return Mark(["open"], f"proved from your answer · {line} · the comparison with your answer is missing; Check answer again" + hint_note,
                        True, kernel_s, {"certificateId": cert["id"]})
        items = comps[-1].get("items") or []
        gaps = [i for i in items if withholds(i, claim)]
        if gaps:
            more = f" (and {len(gaps) - 1} more)" if len(gaps) > 1 else ""
            g = gaps[0]       # its place and the kind of fault, never its missing step (kept until a reveal)
            at = (f' at "{str(g["where"])[:80]}"' + (f" ({g['note']})" if g.get("note") else "")) if g.get("where") else ""
            again = ("think again, Hints, or add to your answer and Check answer" if "step" in g or "where" in g
                     else "Hints, or add to your answer and Check answer")
            return Mark(["open"], f"a gap in your answer{at}: {str(g.get('text'))[:160]}{more} · {again}"
                        + hint_note, True, kernel_s, {"certificateId": cert["id"], "checkId": comps[-1].get("id")})
        nits = sum(1 for i in items if i.get("label") == "nitpick")      # a step that holds is no remark
        fuller = sum(1 for i in items if i.get("label") == "remark")     # here only on an exercise that asks for an object
        return Mark(["answered"], f"{line} · your answer holds" + (f" · {nits} remark{'s' if nits != 1 else ''}" if nits else "")
                    + (" · more in For a fuller answer" if fuller else "") + hint_note,
                    not cert.get("pending"), kernel_s, {"certificateId": cert["id"], "checkId": comps[-1].get("id")})
    if active:
        return Mark(["open"], active["print"], True, evidence={"progressId": active.get("id")})
    taps = [r for r in mine("request") if r.get("verb") in EXERCISE_VERBS and not r.get("stop")]
    last_tap = taps[-1] if taps else None
    bare = [c for c in checks if c.get("stage") == "comparison" and c.get("unproved") is True and c.get("statementId") in agreed
            and (last_tap is None or _order(c) > _order(last_tap))]
    if bare:
        items = bare[-1].get("items") or []
        gaps = [i for i in items if withholds(i, claim)]
        nits = sum(1 for i in items if i.get("label") == "nitpick")
        why = "not backed by a Lean proof: the prover could not write one, which says nothing against your answer"
        if gaps:
            more = f" (and {len(gaps) - 1} more)" if len(gaps) > 1 else ""
            g = gaps[0]
            at = (f' at "{str(g["where"])[:80]}"' + (f" ({g['note']})" if g.get("note") else "")) if g.get("where") else ""
            says = f"a gap in your answer{at}: {str(g.get('text'))[:160]}{more} · {why} · think again, Hints, or add to your answer and Check answer"
        else:
            says = ("no gap found in your answer" + (f" · {nits} remark{'s' if nits != 1 else ''}" if nits else "")
                    + f" · {why}; Check answer again may find a proof")
        return Mark(["open"], says + hint_note, True, evidence={"checkId": bare[-1].get("id")})
    done = ended_after(cid, by_type, last_tap, "exercise") if last_tap else None
    refused = [c for c in readings.values() if c.get("agree") is False and (last_tap is None or _order(c) > _order(last_tap))]
    if refused:
        return Mark(["open"], f"Check answer: the Critic refused the exercise's Lean statement: {str(refused[-1].get('why'))[:160]} · Check answer again"
                    + hint_note, True, evidence={"checkId": refused[-1].get("id")})
    if done:
        return Mark(["open"], f"Check answer: {done['reason']} · Hints" + hint_note, True, evidence={"progressId": done.get("id")})
    if last_tap and not any(_order(t) > _order(last_tap) for t in mine("told") if t.get("lane") == "exercise"):
        return Mark(["open"], "Check answer requested · waiting for the agents", True, evidence={"requestId": last_tap.get("id")})
    if any(t.get("lane") == "exercise" for t in mine("told")):
        return Mark(["open"], "not proved from your answer · Hints, or add to your answer and Check answer" + hint_note, True)
    return Mark(["open"], "exercise · Write a note and tap Check answer to answer this exercise" + hint_note, True)
