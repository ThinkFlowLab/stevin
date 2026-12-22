"""What an agent is told about the page besides the row it works on (doc/spec/5-agents/context.md): an index and not
the page: every definition in full, the mathematician's notes that apply to the row, and one line per other row
with its identifier, its mark, its kind, the start of its prose and a word for what stands behind it (signed, evidence,
answered). The full record of a row is pulled by the `page.get` tool (agents/tools.py), and `row_text` is what it returns.
Pure over the folded state."""

from __future__ import annotations

import json

import re
import time
from contextvars import ContextVar

from agents.views import Out, Section, marked
from server import report_rows
from server.marks import axioms_said

LINE = 160          # of a row's prose in the index
# A row's record is not cut here: `row_out` gives it in sections and the one cut (agents/views.py, `[view] row`) leaves
# out whole sections, the oldest answers first, and says so.


# A page's papers (doc/spec/5-agents/papers.md): set for each job by the driver (agents/driver.begin_told)
# from the fold, with the results the mathematician's notes name already fetched in full; read by page_context, note_block
# and the page tools, so that no agent's signature needs them. {"papers": [...], "named": {note id: [...]}}.
PAGE_PAPERS: ContextVar[dict] = ContextVar("page_papers", default={})
PAPERS_BLOCK = 3000          # characters of the papers block, past which it says it was cut
# A page's sources (R-289, server/page_sources.py): what a tap fetched from a URL, set for each job beside its papers
PAGE_SOURCES: ContextVar[list] = ContextVar("page_sources", default=[])
SOURCES_BLOCK = 2000
# The sandbox that renders a paper's page as an image for `paper.look` (agents/tools.paper_tools): the job's own, set by
# the driver with the job (agents/driver.begin_told), so that its calls are named in the job's record (invariant 6).
PAGE_RENDER: ContextVar[object | None] = ContextVar("page_render", default=None)


# The register of work (race-conditions W2, invariant 9: every job can see what is running): the driver's one record per
# running thing, in memory, since a restart ends the jobs as well. Set once in the driver's loop, so every task inherits it;
# MY_WORK is the running job's own key, set in its task.
AT_WORK: ContextVar[dict | None] = ContextVar("at_work", default=None)
MY_WORK: ContextVar[tuple | None] = ContextVar("my_work", default=None)
# a Chair's tap and the driver's word on it: request id -> a future the driver's dispatch sets
TAP_ANSWERS: ContextVar[dict | None] = ContextVar("tap_answers", default=None)
AT_WORK_BLOCK = 400          # characters; the list in full is page.at_work


def at_work_lines(*, others_only: bool = True) -> list[str]:
    """One line per running thing, the oldest first; a job leaves itself out."""
    reg, me = AT_WORK.get() or {}, MY_WORK.get()
    now = time.time()
    out = []
    for key, r in sorted(reg.items(), key=lambda kv: kv[1].get("since", 0)):
        if others_only and key == me:
            continue
        secs = int(now - r.get("since", now))
        out.append(f"- {r.get('ref') or '?'}: {r.get('agent')}, {r.get('verb')}, {secs} s" + (f", on {r['on']}" if r.get("on") else ""))
    return out


def at_work_block() -> str:
    """What else runs on this page, for a job's first prompt; empty when nothing else does, so it costs nothing then."""
    lines = at_work_lines()
    if not lines:
        return ""
    head = "At work on this page right now (they may change what you read here; page.at_work lists them as they stand later):"
    kept, used = [], len(head)
    for line in lines:
        if used + len(line) + 1 > AT_WORK_BLOCK:
            kept.append(f"… and {len(lines) - len(kept)} more")
            break
        kept.append(line)
        used += len(line) + 1
    return "\n".join([head, *kept])


def working_on(what: str) -> None:
    """What the running job is producing just now, for the others to see: a definition's row, a plan's steps."""
    r = (AT_WORK.get() or {}).get(MY_WORK.get())
    if r is not None:
        r["on"] = what


def row_busy(ids: set[str], lane: str | None = None) -> str | None:
    """Whether a running job works on one of these rows, in the register: its line, or None. By the register and not by a
    note on the row, which a job producing another row's definition does not write."""
    for key, r in (AT_WORK.get() or {}).items():
        if (key[0] in ids or set(r.get("rows") or ()) & ids) and (lane is None or len(key) < 2 or key[1] == lane):
            return f"{r.get('ref')}: {r.get('agent')}, {r.get('verb')}"
    return None


def page_papers() -> list[dict]:
    return list(PAGE_PAPERS.get().get("papers") or [])


def page_render():
    return PAGE_RENDER.get()


def set_page_render(sandbox) -> None:
    PAGE_RENDER.set(sandbox)


def set_page_papers(papers: list[dict], named: dict | None = None) -> None:
    PAGE_PAPERS.set({"papers": list(papers or []), "named": dict(named or {})})


def page_sources() -> list[dict]:
    return list(PAGE_SOURCES.get())


def set_page_sources(sources: list[dict] | None) -> None:
    """The page's ready sources, as folded (server/page_sources.fold)."""
    PAGE_SOURCES.set([s for s in sources or [] if s.get("state") == "ready"])


def sources_block(sources: list[dict] | None = None) -> str:
    """One line per source fetched for the page: what it is, at which commit, its size and licence files; read them with
    source.list, source.get and source.grep. Empty when the page has none."""
    from server.page_sources import line
    sources = page_sources() if sources is None else [s for s in sources if s.get("state") == "ready"]
    if not sources:
        return ""
    text = ("Sources fetched for this page on the mathematician's tap (files to read, not facts; name them as s1 and the "
            "file's path; source.list lists a source's files, source.get reads one, source.grep finds lines):\n"
            + "\n".join(f"- {line(s)}" for s in sources))
    return marked(text, SOURCES_BLOCK, "source.list names every source's files")


def standing(p: dict) -> str:
    """What a paper is, in a few words: published, a preprint, or neither, with what identified it."""
    i = p.get("identified") or {}
    if i.get("status") == "published":
        return "published" + (f" in {i['journalRef']}" if i.get("journalRef") else "") + (" (as its authors say)" if i.get("selfReported") else "")
    if i.get("status") == "preprint":
        return f"preprint, arXiv:{i.get('arxiv')}{i.get('version') or ''}"
    return "not identified as a publication" if i else "being identified"


def paper_line(p: dict, whole: bool = False) -> str:
    title = p.get("title") or p.get("name") or "untitled"
    authors = ", ".join((p.get("authors") or [])[:None if whole else 4])
    results = ((p.get("outline") or {}).get("results") or [])
    res = ", ".join(f"{r['label']} (p. {r['page']})" for r in results[:None if whole else 40])
    state = "" if p.get("state") == "ready" else f" · still being read ({p.get('pagesRead') or 0} of {p.get('pagesTotal') or '?'} pages)"
    return (f"- {p.get('ref')} “{title if whole else _clip(title, 160)}”" + (f" — {authors}" if authors else "") + f" · {standing(p)}{state}"
            + (f"\n  results: {res}" if res else ""))


def papers_block(papers: list[dict] | None = None, *, whole: bool = False) -> str:
    """One line per paper the mathematician attached to the page, its numbered results after it; read them with
    paper.search and paper.get. Empty when the page has none. `whole`: for a reader without the paper tools, the prover
    in its compile turns."""
    papers = page_papers() if papers is None else papers
    if not papers:
        return ""
    text = ("Papers the mathematician attached to this page (sources to read, not facts; cite them as r1, Lemma 4.1):\n"
            + "\n".join(paper_line(p, whole) for p in papers))
    return text if whole else marked(text, PAPERS_BLOCK, "paper.get reads a paper's part in full")


def ref(c: dict) -> str:
    """The row's identifier as the page shows it (c3, d1), computed by the server's fold; a raw claim event has none yet."""
    return c.get("ref") or "?"


def _symbols(c: dict) -> str:
    return "; ".join(f"{k}: {v}" for k, v in (c.get("symbols") or {}).items())


def _clip(text, n: int) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def _signed(c: dict) -> bool:
    rec = c.get("record") or {}
    st, sig = rec.get("statement"), rec.get("signature")
    return bool(st and sig and sig.get("statementId") == st.get("id"))


def flags(claim: dict, c: dict) -> list[str]:
    """What stands behind another row, in a word each; the mark itself is in the brackets before it."""
    rec = c.get("record") or {}
    out = []
    if _signed(c):
        out.append("signed")
    elif rec.get("statement"):
        out.append("statement unsigned")
    if rec.get("gap") and (not rec.get("statement") or (rec["gap"].get("t0") or 0) > (rec["statement"].get("t0") or 0)):
        out.append("Mathlib gap")
    if rec.get("evidence"):
        out.append("evidence")
    if (rec.get("replies") or {}).get("answer"):
        out.append("answered")
    if (rec.get("replies") or {}).get("ideas"):
        out.append("ideas")
    deps = c.get("dependsOn") or []
    if claim.get("short") in deps or (claim.get("ref") and claim["ref"] in deps):
        out.append("depends on this row")
    return out


def definitions(claim: dict, claims: list[dict]) -> list[dict]:
    return [c for c in claims if c["id"] != claim["id"] and c.get("kind") == "definition"]


def notes_for(claim: dict, claims: list[dict]) -> list[dict]:
    """The mathematician's notes that apply to this row, as the fold attached them (`record.brief`)."""
    by_id = {c["id"]: c for c in claims}
    row = claim if "record" in claim else by_id.get(claim.get("id"), claim)     # a raw claim event has no record: the fold's row has
    brief = ((row.get("record") or {}).get("brief")) or []
    return [dict(n, kind="note", **({"prose": by_id[n["id"]]["prose"]} if n.get("id") in by_id else {})) for n in brief]


def note_block(claim: dict, claims: list[dict]) -> str:
    notes = notes_for(claim, claims)
    if not notes:
        return ""
    out = "The mathematician's notes for this row (instructions to you; they prove nothing and unlock nothing):\n" + "\n".join(
        f"- {n.get('ref') or '?'} (applies to {n.get('appliesTo') or 'this row'}): {n.get('prose')}" for n in notes)
    named = PAGE_PAPERS.get().get("named") or {}
    parts = []
    for n in notes:                       # a note that names a paper's result: the result in full
        for r in named.get(n.get("id")) or []:
            if r.get("text"):
                parts.append(f"{r['ref']}, {r['label']} (named in {n.get('ref') or 'a note'}), as the paper states it"
                             f"{' (as read from its page)' if r.get('source') == 'reading' else ''}:\n{r['text']}")
            else:
                parts.append(f"{n.get('ref') or 'A note'} names {r['ref']}, {r['label']}: {r.get('why') or 'not found in that paper'}.")
    return out + ("\n\n" + "\n\n".join(parts) if parts else "")


def assumed(c: dict) -> str:
    """An assumption row's state where a claim's mark stands: it is assumed, never open, since nothing about
    it is to be proved; a research report's, its verdict in words, since a report has no mark (R-288); "" for any
    other row."""
    if c.get("kind") == "report":
        rep = (c.get("record") or {}).get("report")
        return "no mark, at work" if rep is None else f"no mark, {report_rows.VERDICT_WORDS.get(c.get('verdict') or '', 'no verdict')}"
    if c.get("kind") != "assumption":
        return ""
    return "assumed" if (((c.get("record") or {}).get("assumption") or {}).get("signed")) else "assumed, not signed"


def index_line(claim: dict, c: dict, *, whole: bool = False) -> str:
    """One other row in the index: the start of its prose for a call that can `page.get` the rest, all of it when
    `whole` (a call without the page tools, R-111)."""
    marks = assumed(c) or " + ".join(c.get("marks") or ["open"])
    words = flags(claim, c)
    prose = " ".join(str(c.get("prose") or "").split()) if whole else _clip(c.get("prose"), LINE)
    return f"- {ref(c)} [{marks}] ({c.get('kind') or 'claim'}) {prose}" + (f" · {' · '.join(words)}" if words else "")


def definition_line(d: dict) -> str:
    """A definition row as every job is told it (R-155): its prose, and its signed Lean with the read-back, or
    the Lean name it is to be declared under when it has no Lean yet."""
    line = f"- {ref(d)} {d['short']}: {d['prose']}" + (f" (symbols: {_symbols(d)})" if d.get("symbols") else "")
    names = d.get("leanNames") or ([d["leanName"]] if d.get("leanName") else [])
    if names and str(d.get("defines") or "").strip():   # the page's notation is the mathematician's, Lean's name the rule's
        line += (f"\n  notation on the page: {str(d['defines']).strip()}; in Lean: {', '.join(f'`{n}`' for n in names)} "
                 "(write the notation in prose and the Lean name in Lean)")
    view = (d.get("record") or {}).get("definition") or {}
    signed = view.get("signed") or {}
    if view.get("pendingReplaces"):          # a change pending: both definitions are told, the new one so labelled
        st = (d.get("record") or {}).get("statement") or {}
        line += (f"\n  its Lean, pending, replaces {view['pendingReplaces']} (not signed; the page is pending until the change is "
                 f"reviewed):\n```lean\n{(st.get('decl') or '').strip()}\n```")
    elif signed.get("decl"):
        line += (f"\n  its Lean (signed; namespace Page), defining {', '.join(signed.get('decls') or [])}:\n```lean\n"
                 f"{signed['decl'].strip()}\n```")
    elif view.get("latest"):
        line += f"\n  its Lean is written, not signed yet, defining {', '.join(view['latest'].get('decls') or [])}"
    elif d.get("leanName"):
        line += f"\n  no Lean yet; its Lean name: `{d['leanName']}`"
    return line


def assumption_line(a: dict) -> str:
    """An assumption row as every job is told it: its prose, and its signed binders with the read-back."""
    line = f"- {ref(a)} {a['short']}: {a['prose']}"
    view = (a.get("record") or {}).get("assumption") or {}
    signed = view.get("signed") or {}
    if signed.get("binders"):
        fixes = ", ".join(v["name"] for v in signed.get("vars") or []) or "nothing new"
        line += f"\n  its Lean (signed), fixing {fixes}: `{' '.join(signed['binders'].split())}`"
    elif view.get("latest"):
        line += "\n  its Lean is written, not signed yet: no claim is put under it until it is signed"
    else:
        line += "\n  no Lean yet: no claim is put under it until it is formalised and signed"
    return line


def assumptions_part(claim: dict, others: list[dict]) -> str:
    """The page's assumptions, and what they are to this row: a claim is under each signed one whose variables it uses,
    a step states its own hypotheses (agents/assumptions.py)."""
    rows = [c for c in others if c.get("kind") == "assumption"]
    if not rows or claim.get("kind") in ("assumption", "definition"):
        return ""
    from agents.assumptions import self_contained
    head = "Assumptions on the page, in the page's order (top to bottom):\n" + "\n".join(assumption_line(a) for a in rows)
    if self_contained(claim):
        return head + ("\nThis row is a step that states its own hypotheses: bind every variable it uses and state every "
                       "hypothesis it needs in the theorem itself. Where it assumes what an assumption above assumes, use the "
                       "same names and the same Lean; the row's detail shows where it assumes more or less.")
    aside = [ref(a) for a in rows if a["id"] in (claim.get("setAside") or [])]
    return head + ("\nThis claim is under each signed assumption above whose variables it uses: code puts their binders "
                   "before your theorem's own. Use those variables by name; bind them again or restate their hypotheses "
                   "and nothing is gained" + (f". Set aside on this row by the mathematician: {', '.join(aside)}; bind "
                                              "and assume what you need of those yourself." if aside else "."))


def page_context(claim: dict, claims: list[dict], *, limit: int = 6000, tools: bool = False, told=None) -> str:
    """The index of the page for a job on `claim`: definitions in full, the notes that apply, one line per other row.
    With `tools`, the last line says how to pull a row in full, and past `limit` the index is cut, the cut naming page.get;
    without, the index is whole, every row's prose included (R-111: a call without the page tools cannot read past a
    cut). `told`, a Told, is
    filled with what was listed."""
    # in the page's reading order (the fold's `place`, the margin's order), not the log's: a definition
    # written above the rows that use it is listed before them, whenever it was read
    others = sorted((c for c in claims if c["id"] != claim["id"]), key=lambda c: c.get("place", float("inf")))
    parts = []
    busy = at_work_block()
    if busy:                                    # first, so that the limit below never cuts it
        parts.append(busy)
    defs = [c for c in others if c.get("kind") == "definition"]
    parts.append("Definitions on the page, in the page's order (top to bottom):\n" + ("\n".join(definition_line(d) for d in defs) or "(none)"))
    hidden = sorted({n for d in defs for n in ((((d.get("record") or {}).get("definition") or {}).get("signed") or {}).get("shadows") or [])})
    if hidden:
        parts.append(f"Page names that hide Mathlib's of the same name: {', '.join(hidden)}. In the page's Lean a bare "
                     f"`{hidden[0]}` is the page's; Mathlib's is written in full (`_root_.{hidden[0]}`, `Nat.{hidden[0]}`).")
    ap = assumptions_part(claim, others)
    if ap:
        parts.append(ap)
    nb = note_block(claim, claims)
    if nb:
        parts.append(nb)
    rows = [c for c in others if c.get("kind") not in ("definition", "note", "syllabus") and not (ap and c.get("kind") == "assumption")]   # a syllabus steers no job (R-146)
    parts.append("Other rows on the page (identifier, mark in brackets, kind; only `proved`, `refuted` and `known` are established; "
                 "a Genius answer is open until proved):\n" + ("\n".join(index_line(claim, c, whole=not tools) for c in rows) or "(none)"))
    pb = papers_block()
    if pb:
        parts.append(pb)
    sb = sources_block()
    if sb:
        parts.append(sb)
    if tools:
        parts.append("For the full record of a row (its Lean statement and read-back, its evidence, the steps of an answer, the cited "
                     "passages) call page.get with its identifier; page.search finds rows on every page of this board."
                     + (" For the page's papers, paper.search and paper.get" + (", and paper.look for the image of a page (a figure, a "
                        "map, a table: paper.get has a figure's caption only)" if page_render() is not None else "") + "." if pb else ""))
    if told is not None:
        told.papers = [p.get("ref") for p in page_papers() if p.get("ref")]
        told.sources = [s.get("ref") for s in page_sources() if s.get("ref")]
        told.index = [ref(c) for c in rows]
        told.definitions = [ref(d) for d in defs]
        told.notes = [n.get("ref") or "?" for n in notes_for(claim, claims)]
    text = "\n\n".join(parts)
    return text if not tools or len(text) <= limit else text[:limit] + "\n… (the page holds more)"


def _whole(v) -> str:
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def evidence_line(e: dict) -> str:
    """An Experimenter result as a model reads it: the summary the margin shows (cut to the server's 160 characters,
    agents/schemas.evidence_text), then whole what the summary cuts: the counterexample, a withdrawn one, the bound, the
    value and the notes, and the handle of the program's whole output when it was kept (R-111)."""
    out = " ".join(str(e.get("text") or "").split())
    for key, word in (("counterexample", "counterexample"), ("withdrawn", "withdrawn counterexample"), ("bound", "bound"),
                      ("value", "value"), ("notes", "notes")):
        if e.get(key) not in (None, "", [], {}):
            out += f" · {word} {_whole(e[key])}"
    if e.get("outputId"):
        out += f' · the program\'s whole output: more("{e["outputId"]}")'
    return out


def row_text(c: dict, *, page: str | None = None, claims: list[dict] | None = None) -> str:
    """The full record of one row, as `page.get` reads it: everything the margin shows behind the mark, in text."""
    return row_out(c, page=page, claims=claims).text


def row_out(c: dict, *, page: str | None = None, claims: list[dict] | None = None) -> Out:
    """A row's record in named sections (agents/views.Section): what it is, its statement, the kernel's word, the
    breakdown and what its proof relies on are kept; answers, tests, passages and taps may be left out, the oldest first."""
    rec = c.get("record") or {}
    where = f"p{page}/" if page else ""
    secs: list[Section] = []
    add = lambda name, text, keep=False, rank=0: secs.append(Section(name, text, keep, rank))   # noqa: E731
    head = [f"{where}{ref(c)} ({c.get('kind') or 'claim'}) [{assumed(c) or ' + '.join(c.get('marks') or ['open'])}]: {c.get('prose')}"]
    if c.get("smallPrint"):
        head.append(f"small print: {c['smallPrint']}")
        kept = (c.get("evidence") or {}).get("outputs") or []
        if kept:                    # why the last job ended, whole: each refused attempt's Lean and errors
            head.append("what the last job tried, each refused attempt with its Lean and errors (more or grep with a handle): " + ", ".join(kept))
    if c.get("symbols"):
        head.append("symbols: " + _symbols(c))
    if c.get("dependsOn"):
        head.append("depends on: " + ", ".join(map(str, c["dependsOn"])))
    add("the row", "\n".join(head), keep=True)
    if c.get("reading"):
        add("the Conjecturer's reading", f"the Conjecturer's reading of the ink: {c['reading']}", rank=3)
    for n in notes_for(c, claims or []):
        add("notes", f"note {n.get('ref')}: {n.get('prose')}", keep=True)
    st = rec.get("statement")
    if st:
        head = "signed statement" if _signed(c) else f"statement v{st.get('version') or 1}, not signed"
        lines = [f"{head}, read back: {st.get('readback')}"]
        if st.get("lean"):
            lines.append("Lean (the frozen statement; the proof is not here, page.proof reads it):\n" + st["lean"].rstrip()
                         if "proved" in (c.get("marks") or []) else "Lean:\n" + st["lean"].rstrip())
        add("the statement", "\n".join(lines), keep=True)
        if st.get("audit"):
            add("the definitions audit", "audit: " + "; ".join(f"{a.get('notion')}: {a.get('meaning')}" for a in st["audit"] if isinstance(a, dict)), rank=2)
        if st.get("gaps"):
            add("the statement", "gaps: " + "; ".join(map(str, st["gaps"])), keep=True)
    if rec.get("gap") and (not st or (rec["gap"].get("t0") or 0) > (st.get("t0") or 0)):
        add("the Mathlib gap", f"not formalised: Mathlib lacks {rec['gap'].get('text')}", keep=True)
    cert = rec.get("certificate")
    marks = c.get("marks") or []
    if cert and "refuted" in marks:
        # said in words, with the proof: "kernel: accepted" under the signed Lean reads as a proof of it, and a new row
        # restating the refuted one then copies its flaw
        proof = (cert.get("solution") or "").strip()
        add("the kernel's word", f"kernel: refuted — the signed statement above is false; the kernel proved its negation, axioms "
                                 f"{axioms_said(cert)}" + (f":\n```lean\n{proof}\n```" if proof else ""), keep=True)
    elif cert and "proved" in marks:
        add("the kernel's word", f"kernel: accepted, axioms {axioms_said(cert)}", keep=True)
    if cert and ("proved" in marks or "refuted" in marks):
        # which rows the proof rests on, which the proof itself does not show
        by_id = {x.get("id"): x for x in claims or []}
        used = [ref(by_id[a]) if a in by_id else "a row no longer on the page" for a in cert.get("assumes") or []]
        add("what the proof relies on", "the proof relies on " + (", ".join(used) + ", each proved on its own" if used else "no other row"), keep=True)
        if rec.get("breakdown"):
            add("the breakdown", f"breakdown by the Critic: {rec['breakdown'].get('text')}", keep=True)
    if rec.get("evidenceEarlier"):          # page.get reads them from the log; said so when it could not
        add("evidence", f"and {rec['evidenceEarlier']} earlier Experimenter results, not read here", keep=True)
    for e in rec.get("evidence") or []:
        add("evidence", f"evidence ({e.get('purpose')}, {e.get('status')}): {evidence_line(e)}", rank=1)
    for mode, view in (rec.get("replies") or {}).items():
        lines = [f"the Genius's {mode} ({view.get('outcome')}, open, unproved): {view.get('short') or ''}"]
        for s in view.get("steps") or []:
            kind = f"{s['kind']}, " if s.get("kind", "claim") != "claim" else ""
            lines.append(f"  {s.get('item')} [{kind}{s.get('label') or 'lemma'}] {s.get('text')}" + (f" (source: {s['source']})" if s.get("source") else ""))
        for f in view.get("further") or []:
            lines.append(f"  {f.get('item')} further {f.get('kind')}: {f.get('text')}")
        for o in view.get("objections") or []:
            lines.append(f"  open objection on step {o.get('step')}: {o.get('text')}")
        if view.get("outdated"):
            lines.append("  (outdated: written with " + "; ".join(f"{g.get('ref')} {g.get('why')}" for g in view["outdated"]) + " since)")
        add(f"the Genius's {mode}", "\n".join(lines), rank=0 if view.get("outdated") else 1)
    for mode, view in (rec.get("drafts") or {}).items():       # written, its checks still running (R-233)
        lines = [f"the Genius's {mode}, a draft NOT YET CHECKED by the Critic (round {view.get('round')}, {view.get('outcome')}): {view.get('short') or ''}"]
        for s in view.get("steps") or []:
            lines.append(f"  {s.get('item')} [{s.get('label')}] {s.get('text')}")
        add(f"the Genius's unchecked {mode}", "\n".join(lines), rank=1)
    for lit in rec.get("literature") or []:      # a research task's report: its bottom line and sources; the whole is in the record
        if lit.get("kind") == "research" and lit.get("summary"):
            n = (lit.get("counts") or {}).get("queries")
            add("the research report", f"research task ({lit.get('verdict') or 'no verdict'}, {n} queries); its report's bottom line "
                f"and sources (the whole report is the row's literature event {lit.get('id')}):\n{lit['summary']}", keep=True)
    for ci in rec.get("citations") or []:
        add("cited passages", f"cited passage, {ci.get('label')} ({'states the claim is false' if ci.get('polarity') == 'negates' else 'verbatim'}): “{ci.get('passage') or ''}”", rank=2)     # whole: a verbatim passage is read whole
    if rec.get("requests"):
        verbs: dict[str, int] = {}
        for r in rec["requests"]:
            verbs[r.get("verb")] = verbs.get(r.get("verb"), 0) + 1
        add("taps", "tapped: " + ", ".join(f"{v} ×{n}" if n > 1 else v for v, n in verbs.items()), rank=0)
    return Out("\n".join(x.text for x in secs), "row", secs)


_ROW_REF = __import__("re").compile(r"(?<![A-Za-z0-9_/\\])([acdqenfywm][1-9][0-9]*)(?![A-Za-z0-9_])")


def named_rows(c: dict, claims: list[dict]) -> list[str]:
    """The ids of the rows this row names, in order: the refs in its prose and its notes (such as "use c17"), then its
    dependencies. A search is given these first (agents/search.split_proved)."""
    by_ref = {x.get("ref"): x["id"] for x in claims if x.get("ref")}
    known = {x["id"]: x["id"] for x in claims} | {x.get("short"): x["id"] for x in claims if x.get("short")}
    words = " ".join([c.get("prose") or ""] + [n.get("prose") or "" for n in notes_for(c, claims)])
    ids = [by_ref[r] for r in _ROW_REF.findall(words) if r in by_ref] + [known[d] for d in c.get("dependsOn") or [] if d in known]
    return [i for i in dict.fromkeys(ids) if i != c.get("id")]


def named_block(c: dict, claims: list[dict], *, room: int = 3000) -> str:
    """The rows this row names, each in full (row_text), for a stage that cannot be trusted to pull them: from a
    row's clipped index line a model guesses what the row asks. A floor under the page tools, not instead of them.
    Whole: Sage's Rater and Corrector read it without the page tools; `room` is not a cut."""
    by_id = {x["id"]: x for x in claims}
    rows = [by_id[i] for i in named_rows(c, claims) if i in by_id]
    if not rows:
        return ""
    return "The rows this claim names, in full:\n" + "\n\n".join(
        row_text(x, claims=claims) for x in rows)


def answer_views(row: dict) -> list[dict]:
    """Every answer view of a row the fold keeps: all of its answers and ideas, and its other replies."""
    rec = row.get("record") or {}
    out = {v["id"]: v for v in rec.get("answers") or [] if v.get("id")}
    for v in (rec.get("replies") or {}).values():
        if v.get("id"):
            out.setdefault(v["id"], v)
    return list(out.values())


def selected_view(row: dict) -> dict | None:
    rec = row.get("record") or {}
    return next((a for a in rec.get("answers") or [] if a.get("id") == rec.get("selected")), None)


def objections_on(view: dict, n: int) -> list[dict]:
    """The Critic's open objections on step n of an answer."""
    return [o for o in view.get("objections") or [] if o.get("step") == n]


def outcome_block(c: dict, claims: list[dict], nodes: list[dict] | None = None, *, room: int | None = None,
                  evidence: list[dict] = (), search: dict | None = None, failed: list[str] = ()) -> str:
    """What became of the row's plans: per step of every answer a tree ran on, and of the selected
    one, adopted (with its row's mark), hidden (with its node's state: proved, false with the counterexample, turns
    spent), and the Critic's objections still standing; then what the next plan can build on and must avoid: the hidden
    steps the kernel closed, to use by name; what failed, a false step said to be wrong in itself or only as stated; the
    steps too big for one step; what was stopped when the plan died; the Experimenter's checks; the row's own search;
    where the turns and money went. One block, told to the next Ideas and to the Genius asked again after a residue too
    big or a dead plan. Also on a row without a selected answer whose tree came from the planner (the adopted answer
    of a question), so that its closed nodes are not lost; `failed`: the titles the driver's request named.
    "" when there is neither a selected answer nor a tree."""
    from agents.views import limit, marked
    asked_open = [str(x) for x in failed or []]
    rec = c.get("record") or {}
    nodes = [n for n in nodes or [] if n.get("state") != "superseded"]
    v = selected_view(c)
    if not v or not v.get("steps"):
        if not nodes and not asked_open:
            return ""
        v = {}
    by_id = {x["id"]: x for x in claims}
    tried = {n.get("replyId") for n in nodes if n.get("level") == 1}
    # every answer on the row, oldest first, so that the objection that ended an earlier route is not dropped and the
    # next Ideas does not go round the same routes again; in full those a tree ran on and the selected one, the others by
    # their route, the Critic's objections and its suggestions
    answers = [a for a in rec.get("answers") or [] if a.get("steps")]
    lines: list[str] = []
    for a in answers:
        if a.get("id") != v.get("id") and a.get("id") not in tried:
            lines.append(f"Your earlier answer on {ref(c)} (not tried): {a.get('short') or ''}")     # whole: no tool reads it (R-111)
            if a.get("since"):
                lines.append(f"    {a['since']}")
            lines += [f"    the Critic objected" + (f" to step {o['step']}" if o.get("step") else "") + f": {o.get('text')}"
                      for o in a.get("objections") or []]
            lines += [f"    the Critic suggested" + (f" for step {x['step']}" if x.get("step") else "") + f": {x.get('text')}"
                      for x in a.get("suggestions") or []]
            continue
        adopted = {x.get("item"): x for x in claims if x.get("replyId") == a["id"]}
        node_of = {(n.get("item"), n.get("replyId")): n for n in nodes if n.get("level") == 1}
        lines.append(f"Your earlier answer on {ref(c)} (" + ("selected as its plan" if a.get("id") == v.get("id") else "a plan tried before")
                     + f"): {a.get('short') or ''}")
        if a.get("since"):          # the rows it and its objections name, then and now (agents/since.py, R-221)
            lines.append(f"    {a['since']}")
        fc = a.get("forecast") or {}
        if fc.get("verdict"):
            # its last forecast, and the steps facts showed costly (doc/spec/4-proof/forecast.md: the next Ideas learns from it)
            sign = {"cross": " (red cross)", "warn": " (warning sign)"}.get(fc.get("sign") or "", "")
            ended = fc.get("ended") or {}
            lines.append(f"    its last forecast{sign}: {fc['verdict']}, ${fc.get('p50', 0):.2f} likely to come"
                         + (f"; it ended {ended.get('band')} at ${ended.get('cost', 0):.2f}" if ended else ""))
            for i, s_ in enumerate(a.get("steps") or [], 1):
                k = s_.get("costly")
                if k:
                    lines.append(f"    costly: {ref(c)}.{i} {s_.get('title') or ''}: {k.get('why')}, ${float(k.get('cost') or 0):.2f}"
                                 + (" (predicted)" if k.get("predicted") else ""))
        for i, s in enumerate(a.get("steps") or [], 1):
            item = f"s{i}"
            row = adopted.get(item)
            node = node_of.get((item, a["id"]))
            if row is not None:
                what = f"adopted as {ref(row)}, " + " + ".join(by_id.get(row["id"], row).get("marks") or ["open"])
            elif node is not None:
                what = node_state_words(node)
            elif s.get("kind") in ("claim", "definition"):
                what = "hidden, not searched yet"
            else:
                what = s.get("kind") or "step"
            lines.append(f"- {ref(c)}.{i} [{s.get('label') or 'lemma'}{', hard' if s.get('hard') else ''}] {s.get('text') or ''} → {what}")
            lines += [f"    the Critic objects, still: {o.get('text')}" for o in objections_on(a, i)]
            lines += [f"    the Critic suggested: {x.get('text')}" for x in a.get("suggestions") or [] if x.get("step") == i]
    def tt(n: dict) -> str:
        return n.get("title") or n.get("theorem") or n.get("node") or "?"
    title = {n.get("node"): tt(n) for n in nodes if n.get("node")}
    # each fact once, the plan's own steps first: a tree's closed nodes often state one fact again
    closed, seen_ = [], set()
    for n in sorted((n for n in nodes if n.get("state") == "closed" and n.get("lean")), key=lambda n: int(n.get("level") or 1)):
        key = n.get("typeHash") or " ".join(theorem_part(n["lean"]).replace(n.get("theorem") or "", "").split())
        if key not in seen_:
            seen_.add(key)
            closed.append(n)
    if closed:
        lines.append("Proved by the kernel and kept (hidden steps and lemmas of earlier trees): a new plan may use each by its "
                     "theorem name, and never states one of them again:")
        lines += [f"- {tt(n)}:\n  ```lean\n  {theorem_part(n['lean'])}\n  ```" for n in closed]
    failed = [n for n in nodes if n.get("state") in ("false", "open", "dead")]
    if failed:
        lines.append("What failed in the tree:")
        lines += [f"- {n.get('title') or n.get('node')}: {node_state_words(n)}" + false_reading(n)
                  + f"\n  ```lean\n  {theorem_part(n.get('lean') or '')}\n  ```" for n in failed]
    big = [(n, [k for k in nodes if k.get("parentNode") == n.get("node")]) for n in nodes if n.get("level") == 1]
    big = [(n, kids) for n, kids in big if kids]
    if big:
        lines.append("Steps too big for one step (each had to be planned into lemmas): split them in the new plan, the lemmas "
                     "below as hints:")
        for n, kids in big:
            done = sum(1 for k in kids if k.get("state") == "closed")
            lines.append(f"- {tt(n)}: needed a plan of {len(kids)} lemmas, {done} proved: "
                         + "; ".join(f"{tt(k)} ({k.get('state')})" for k in kids))
    if asked_open:
        lines.append("The steps the last tree left open, which the residue could not hold: " + "; ".join(asked_open))
    stopped = [n for n in nodes if n.get("state") == "stopped"]
    if stopped:
        lines.append(f"Stopped when the plan could not close ({len(stopped)}): " + "; ".join(tt(n) for n in stopped))
    checks = [e for e in evidence if e.get("node") in title and e.get("purpose") != "refute"]
    if checks:
        lines.append("The Experimenter's checks on the steps (programs, not proofs):")
        lines += [f"- {title[e['node']]}: {evidence_line(e)}" for e in checks]
    if search and search.get("note"):
        lines.append(f"The row's own search: {search.get('status')} after {search.get('turn')} turns: {search.get('note')}"
                     + (f" (its last message: {search.get('lastMessage')})" if search.get("lastMessage") else ""))
    spent = [n for n in nodes if n.get("level") == 1 and n.get("cost")]
    if spent:
        lines.append("Where the money went, per hidden step: " + "; ".join(f"{tt(n)} ${float(n['cost']):.2f}" for n in spent))
    # whole: page.get does not hold a tree's nodes, so there is nothing to read on with; `room` only when
    # a caller gives one, cut with a marker that names nothing to read on with
    text = "\n".join(lines)
    return marked(text, room) if room else text


def theorem_part(lean: str) -> str:
    """A node's theorem as stated, without its file's imports, its notions of its own and its `sorry`. A rule on text
    (R-237): it only shows a model a node's statement in a prompt, and the prompt is built where no kernel is at hand
    (a tree's nodes are folded from records); a node's identity is its `typeHash`, which Lean reported when it was
    stated, and this text is the key only for a node stated before hashes were kept. Tests: tests/test_context_text.py."""
    i = lean.find("theorem ")
    text = lean[i:] if i >= 0 else lean
    text = re.sub(r":=\s*(?:by\s+)?sorry\s*(?:end\s+Page\s*)?$", "", text.strip()).strip()
    return "\n  ".join(text.splitlines())


def false_reading(n: dict) -> str:
    """How a false step reads (its Lean may say less than the step means): its counterexample
    tried against the row by a second program (`rowCheck`)."""
    if n.get("state") != "false":
        return ""
    restated = " (stated again once, refuted again)" if n.get("restated") else ""
    if n.get("rowCheck") == "confirmed":
        return restated + " · the counterexample breaks the claim itself"
    if n.get("rowCheck"):
        return restated + " · the counterexample does not break the claim: the step, or its Lean, is wrong, not the claim"
    return restated


def node_state_words(n: dict) -> str:
    """A node's state in words (agents/tree.py states)."""
    st = n.get("state")
    if st == "closed":
        return "proved by the kernel (compiles, in the tree)"
    if st == "false":
        return f"false: counterexample {n.get('counterexample') or '(none given)'}"
    if st == "open":
        return f"open: {n.get('why') or 'turns spent'}"
    if st == "dead":
        return f"dead: {n.get('why') or ''}".rstrip(": ")
    return st or "?"


def route_block(c: dict, claims: list[dict], *, room: int | None = None) -> str:
    """The argument behind a row, in words, for the prover: the row's own text, and the steps of the answers
    it came from or names (an adopted step's answer; the rows its prose and its notes cite, such as q4). With only the
    frozen Lean and the row's notes, a prover searching a row written from another row's argument writes `sorry` turn
    after turn. A route, not a proof: fed once, at each fresh context. Whole (the prover has no tools and practically one
    look); `room`, when a caller gives one,
    cuts by whole steps with a marker."""
    by_ref = {x.get("ref"): x for x in claims if x.get("ref")}
    views = {v["id"]: (x, v) for x in claims for v in answer_views(x) if v.get("id")}
    sources: list[tuple[str, dict]] = []                 # (whose, the answer's view)
    own = selected_view(c)
    if own and own.get("steps"):
        # the row's own selected answer is its plan
        sources.append(("the answer selected on this row, its plan", own))
    if c.get("replyId") and c["replyId"] in views:
        owner, view = views[c["replyId"]]
        sources.append((f"the answer on {ref(owner)} this row was adopted from (as step {c.get('item')})", view))
    words = " ".join([c.get("prose") or ""] + [n.get("prose") or "" for n in notes_for(c, claims)])
    for r in dict.fromkeys(_ROW_REF.findall(words)):
        x = by_ref.get(r)
        if not x or x.get("id") == c.get("id"):
            continue
        for mode in ("answer", "ideas"):
            v = ((x.get("record") or {}).get("replies") or {}).get(mode)
            if v and v.get("steps") and all(v is not s for _, s in sources):
                sources.append((f"{r}'s {mode} ({v.get('outcome')}), which this row cites", v))
    if not sources:
        return ""
    head = ("The argument behind this statement, in words: a route to follow, not a proof (only the kernel checks, and only "
            "the Lean). Turn its steps into lemmas you prove, in order.\n"
            f"The row {ref(c)}: {' '.join(str(c.get('prose') or '').split())}")
    parts, left = [head], []
    used = len(head)
    for whose, v in sources:
        lines = [f"From {whose}: {v.get('short') or ''}"]
        if v.get("since"):          # the rows it names, then and now (agents/since.py, R-221): before the steps, never cut
            lines.append(f"  {v['since']}")
        for i, s in enumerate(v.get("steps") or []):
            lines.append(f"  {s.get('item') or i + 1} [{s.get('label') or 'lemma'}] {s.get('text')}")
            # what the Critic still holds against the step: where page 16 went wrong twice (p = 0)
            lines += [f"    the Critic objects ({o.get('severity') or 'open'}): {o.get('text')}" for o in objections_on(v, i + 1)]
        block = []
        for line in lines:
            if room and (left or used + len(line) + 1 > room):     # in order: once a step is left out, so is every later one
                left.append(line.split("]", 1)[0].strip() + "]" if "[" in line else line[:40])
                continue
            block.append(line)
            used += len(line) + 1
        if block:
            parts.append("\n".join(block))
    if left:
        parts.append(f"… [cut: {len(left)} step{'s' if len(left) != 1 else ''} of the route left out, at {room} characters]")
    return "\n\n".join(parts)


def _first_error(msg) -> str:
    """The first line of a Lean message that says what was wrong, without its position: `unknown identifier 'x'`."""
    for line in str(msg or "").splitlines():
        line = re.sub(r"^\S*:\d+:\d+:\s*", "", line.strip())
        line = re.sub(r"^error:\s*", "", line)
        if line:
            return line[:160]
    return ""


# what each ledger tag paid for, in the page's words (page.costs), so that the planner's sheets and toolkits do not read
# as the search on the steps; a tag not listed is shown as it is
PURPOSES = {
    "prover": "the prover's compile turns", "planner.sheet": "cheat sheets for the prover, by the planner",
    "planner.toolkit": "toolkits for the prover, by the planner", "planner": "planning (a row's or a step's plan, with Lean)",
    "planner.adapt": "adapting a plan's proof to a restated step", "formaliser.tree": "stating the hidden steps and compiling the plan",
    "formaliser": "statements and read-backs", "readback": "read-backs", "critic.attack": "the Critic's attacks",
    "critic.attack.revise": "the Critic's attacks (revisions)", "critic": "the Critic's breakdowns",
    "verifier.steps": "the Critic reading a plan", "experimenter.confirm": "second programs checking a counterexample",
    "genius.ideas": "the Genius's Ideas", "librarian": "the Lemma retriever's candidates",
    "coverage": "looking up each stated step in Mathlib (the forecast's coverage call)",
}
_UNKNOWN = re.compile(r"^Unknown (?:constant|identifier) `([^`]+)`")


def _purposes(tolds: list[dict]) -> tuple[list[tuple[str, float, int, str]], int]:
    """The money of `tolds` by ledger tag, largest first, with its tokens in a few words when recorded, and how many
    of them carry no split (older records)."""
    by: dict[str, list] = {}
    missing = 0
    for t in tolds:
        bp = t.get("byPurpose")
        if not isinstance(bp, dict):
            missing += bool(float(t.get("cost") or 0))
            continue
        for k, v in bp.items():
            x = by.setdefault(k, [0.0, 0, 0, 0, 0])
            v = v or {}
            x[0] += float(v.get("cost") or 0)
            x[1] += int(v.get("calls") or 0)
            x[2] += int(v.get("in") or 0) - int(v.get("cached") or 0)
            x[3] += int(v.get("cached") or 0)
            x[4] += int(v.get("out") or 0)

    def toks(fresh: int, cached: int, out: int) -> str:
        k = lambda n: f"{n / 1000:.0f}k" if n >= 1000 else str(n)
        return f"; {k(fresh)} in, {k(cached)} cached, {k(out)} out" if fresh or cached or out else ""
    return sorted(((k, c, n, toks(*r)) for k, (c, n, *r) in by.items()), key=lambda r: -r[1]), missing


def _step_lines(events: list[dict], tolds: list[dict], cid: str) -> list[str]:
    """Each hidden step of a row: its name, its searches' own ends, how it ended (closed, by itself, or cut by a stop and
    doing what), its money. From the records only, so an older page's records read the same way."""
    from agents import tree
    subs: dict[str, list[dict]] = {}
    for e in events:
        if e.get("type") == "subgoal" and e.get("claimId") == cid and e.get("node"):
            subs.setdefault(e["node"], []).append(e)
    ends: dict[str, list[dict]] = {}
    for e in events:
        if e.get("type") == "search" and e.get("claimId") == cid and e.get("node") and e.get("status") not in ("running",):
            ends.setdefault(e["node"], []).append(e)
    money = {t["node"]: t for t in tolds if t.get("node")}
    rows = []
    for nid, evs in subs.items():
        last = evs[-1]
        t = money.get(nid) or {}
        cost = float(t.get("cost") or 0)
        told_cut = ": stopped" in str(t.get("status") or "")       # its job ended at a stop, whatever its last state says
        name = last.get("item") or str(last.get("theorem") or nid).rsplit("_answer_", 1)[-1]
        title = f" ({_clip(last.get('title'), 60)})" if last.get("title") else ""
        mine = ends.get(nid, [])
        if last.get("state") == "closed":
            how = "closed"
        elif tree.is_stopped(last.get("why")) or told_cut:
            how = "cut by a stop"
            said = str(last.get("why") or "")
            status = str(t.get("status") or "")
            if said.startswith("stopped while"):
                how += f", {said[len('stopped '):]}"
            elif "stopped while" in status:
                how += ", " + status.split("stopped ", 1)[1]
            else:                           # an older record: what it was doing is its state before the stop
                before = [e for e in evs if e.get("state") in tree.LIVE + ("planned",)]
                if before:
                    b = before[-1]
                    ended_before = sum(1 for e in mine if int(e.get("ts") or 0) <= int(b.get("ts") or 0) + 1000)
                    how += ", " + tree.cut_why(b["state"], 2 if ended_before else 1)[len("stopped "):]
        else:
            how = f"ended by itself: {last.get('state')}" + (f", {_clip(last.get('why'), 100)}" if last.get("why") else "")
        searched = "; ".join(f"{e.get('status')}" + (f" after {e.get('turn', '?')} of {e['maxTurns']} turns" if e.get("maxTurns") else "")
                             + (f" ({_clip(e.get('note'), 90)})" if e.get("note") and e.get("status") != "closed" else "") for e in mine)
        rows.append((cost, f"- {name}{title}: {how} · ${cost:.2f}, {t.get('calls', 0)} calls"
                           + (f" · its searches: {searched}" if searched else " · no search of its own ended")))
    rows.sort(key=lambda r: -r[0])
    return [r[1] for r in rows[:20]] + ([f"- and {len(rows) - 20} more"] if len(rows) > 20 else [])


def _unknown_names(errors: dict[str, int], near=None) -> list[str]:
    """The dotted names Lean did not find, each with the names near it in the pinned Mathlib (by code, as the prover's name
    check does): a name the prover guessed is not a fact Mathlib lacks (`LinearMap.det_one` is no gap in Mathlib when
    `LinearMap.det_id` exists). A local name (`ha`, `g`) is the file's own and is left out."""
    names = list(dict.fromkeys(m.group(1).lstrip("@") for k in errors for m in [_UNKNOWN.match(k)] if m and "." in m.group(1)))
    if not names:
        return []
    if near is None:
        from kernel import mathlib_index as mi
        near = mi.near if mi.available() else None
    out = ["Names Lean did not find are the prover's guesses, not a sign that Mathlib lacks the fact; "
           "mathlib.search or mathlib.get says whether it has it under another name:"]
    for n in names[:8]:
        found = []
        if near is not None:
            try:
                found = [d["name"] for d in near(n)][:3]
            except Exception:  # noqa: BLE001  (the index unreadable: the name alone)
                found = []
        out.append(f"- `{n}`" + (f": near it in the pinned Mathlib, {', '.join(found)}" if found else ""))
    return out


def cost_lines(events: list[dict], state: dict, ref: str | None = None, *, near=None) -> str:
    """What a row cost and why (for the Chair's `page.costs`): every job on the row from its `told`, stopped and
    failed ones included, with its status, calls and money, and the money by purpose (the ledger's tags); the proof
    searches' turns and the Lean errors they kept hitting, counted, the names Lean did not find with those near them in
    the pinned Mathlib (`near`, the index by default); each hidden step with its searches' own ends and whether it ended
    by itself or a stop cut it, doing what; the stop; the failures its progress notes recorded. Without `ref`, the page's
    money by row, and what was spent on no row (the Chair's own turns, readings). Read from the records only."""
    claims = [c for c in state.get("claims") or [] if not c.get("helper") or c.get("ref")]
    by_id = {c["id"]: c for c in claims}
    tolds = [e for e in events if e.get("type") == "told"]
    money = lambda x: f"${float(x or 0):.2f}"
    if not ref:
        rows: dict[str, list[dict]] = {}
        other: list[dict] = []
        for t in tolds:
            if t.get("node"):
                continue                     # a node's money is inside its row's job
            (rows.setdefault(t["claimId"], []) if t.get("claimId") in by_id else other).append(t)
        total = sum(float(t.get("cost") or 0) for t in tolds if not t.get("node"))
        out = [f"This page: {money(total)} over {sum(1 for t in tolds if not t.get('node'))} jobs."]
        for cid, ts in sorted(rows.items(), key=lambda kv: -sum(float(t.get("cost") or 0) for t in kv[1])):
            c = by_id[cid]
            stopped = sum(1 for t in ts if str(t.get("status") or "").startswith("cancelled"))
            failed = sum(1 for t in ts if str(t.get("status") or "").startswith("failed"))
            out.append(f"- {c.get('ref') or c.get('short')} {c.get('short', '')}: {money(sum(float(t.get('cost') or 0) for t in ts))}, "
                       f"{len(ts)} job{'s' if len(ts) != 1 else ''}, {sum(int(t.get('calls') or 0) for t in ts)} calls"
                       + (f", {stopped} stopped" if stopped else "") + (f", {failed} failed" if failed else ""))
        if other:
            by: dict[str, float] = {}
            for t in other:
                k = f"{t.get('agent') or '?'} {t.get('verb') or ''}".strip()
                by[k] = by.get(k, 0.0) + float(t.get("cost") or 0)
            out.append("On no row: " + "; ".join(f"{k} {money(v)}" for k, v in sorted(by.items(), key=lambda kv: -kv[1])))
        out.append("Older records count a stopped call's money only from 2026-11-04 on.")
        return "\n".join(out)
    c = next((x for x in claims if x.get("ref") == ref), None)
    if c is None:
        return f"No row {ref} on this page."
    cid = c["id"]
    mine = [t for t in tolds if t.get("claimId") == cid and not t.get("node")]
    total = sum(float(t.get("cost") or 0) for t in mine)
    out = [f"{ref} {c.get('short', '')}: {money(total)} over {len(mine)} jobs, {sum(int(t.get('calls') or 0) for t in mine)} calls"
           + (f", the hidden steps' jobs inside them" if any(t.get("node") and t.get("claimId") == cid for t in tolds) else "") + "."]
    out.append("Jobs, oldest first, each with the time it ended:")
    for t in mine:
        when = time.strftime("%Y-%m-%d %H:%M", time.gmtime(int(t.get("t0") or 0) / 1000))
        out.append(f"- {when} UTC · {t.get('agent')} {t.get('verb')} ({t.get('lane')}): {t.get('status')} · {t.get('calls')} calls"
                   + (f", {t['stopped']} cut by a stop" if t.get("stopped") else "") + f" · {money(t.get('cost'))} · {t.get('seconds')} s")
    split, missing = _purposes(mine)
    if split:
        out.append("Where the money went, by purpose (the hidden steps' calls included):")
        out += [f"- {money(c)} {PURPOSES.get(k, k)} ({n} calls{tk})" for k, c, n, tk in split[:12]]
    if missing:
        out.append(f"By purpose: not recorded for {missing} of its jobs (written before 2026-11-04).")
    searches = [e for e in events if e.get("type") == "search" and e.get("claimId") == cid]
    ends = [e for e in searches if e.get("status") not in ("running",) and not e.get("node")]
    if ends:
        out.append("Proof searches of the row:")
        out += [f"- {e.get('status')}" + (f" after {e.get('turn', '?')} of {e['maxTurns']} turns" if e.get("maxTurns") else "")
                + (f": {_clip(e.get('note'), 240)}" if e.get("note") else "")
                for e in ends[-8:]]
    errors: dict[str, int] = {}
    for e in searches:
        k = _first_error(e.get("lastMessage"))
        if k and not k.startswith("compiles"):
            errors[k] = errors.get(k, 0) + 1
    if errors:
        out.append("What Lean said, the first line of each error, with how many turns it came back (hidden steps included):")
        out += [f"- ×{n} {k}" for k, n in sorted(errors.items(), key=lambda kv: -kv[1])[:12]]
        out += _unknown_names(errors, near)
    nodes = [t for t in tolds if t.get("node") and t.get("claimId") == cid]
    if nodes or any(e.get("type") == "subgoal" and e.get("claimId") == cid for e in events):
        out.append("Hidden steps, each its own job (its money is inside the row's job above), costliest first:")
        out += _step_lines(events, tolds, cid)
    for e in events:
        if e.get("type") == "cancel" and e.get("claimId") == cid:
            at = int(e.get("ts") or e.get("t0") or 0)
            halt = next((h for h in events if h.get("type") == "halt" and abs(int(h.get("ts") or h.get("t0") or 0) - at) < 60_000), None)
            out.append(f"Stopped {time.strftime('%Y-%m-%d %H:%M', time.gmtime(at / 1000))} UTC, the {e.get('lane')} lane: "
                       + (str(halt.get("reason")) if halt and halt.get("reason") else "by a Stop") + ".")
    faults = [e for e in events if e.get("type") == "progress" and e.get("claimId") == cid and e.get("error")]
    if faults:
        out.append("Failures its jobs recorded:")
        out += [f"- {e.get('agent') or '?'}: {_clip(e.get('error'), 200)}" for e in faults[-8:]]
    return "\n".join(out)
