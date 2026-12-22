"""The Librarian: a verbatim passage from a local copy, or nothing (doc/spec/5-agents/librarian.md, R-6). It searches
when the mathematician taps Literature on a row and when the Genius names a result, never unasked: over the pages so
far, unasked searches found something on one topic only, the one whose papers the mathematician had shelved. The
substring check is code; the model only points."""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field

from agents.views import marked
from agents.bus import PageBus, new_id
from agents.faults import fault
from agents.context import note_block
from agents.prompts import LIBRARIAN, LIBRARIAN_FULL_TEXT, LIBRARIAN_NAMES, LIBRARIAN_SAME_WORK, LIBRARIAN_TERMS
from agents.schemas import extract_json, parse_pick
from corpus import fetch, names
from corpus.egress import Egress
from corpus.index import available, load, normalise, search, shelf, verify_passage
from corpus.identify import family_names
from corpus import reference as refs
from corpus.public_domain import out_of_copyright
from corpus.reference import closeness, compare, describe, record_label, same_author_year, same_work, title_words
from corpus.sources import PARSERS, keywords, parse_archive, parse_archive_item, parse_crossref_work
from search import client as services


@dataclass
class Online:
    """The Librarian's way out, when the configuration allows one: the egress gateway for keyword searches and arXiv
    papers, the sandbox for parsing what comes back. Without it the Librarian knows the local index only."""
    egress: Egress
    sandbox_url: str
    services: tuple[str, ...] = ("arxiv", "zbmath")
    max_fetch: int = 2
    max_lookups: int = 50          # every remembered reference is checked (check_reference)
    max_per_page: int = 500
    used: dict = field(default_factory=dict)          # claim id -> lookups made, so one claim cannot ask for ever


async def may_look_outside(bus: PageBus, online: "Online | None", asked: bool, component: str = "literature") -> tuple[bool, str]:
    """The installation's consent to literature search decides whether anything may go outside (invariant 6, the gear's
    panel; the page has no setting of its own), and then only inside a job the mathematician started
    by a tap. The one place every outside query passes, the Genius's tool calls included."""
    from server import consent
    if online is None:
        return False, "the Librarian is offline in this configuration"
    if not asked:
        return False, "the Librarian asks outside only on a tap"
    if not consent.load().get(component):       # refused: the agent is told why, and the Chair's conversation has the notice (R-107)
        if component == "web_research":
            consent.refused(component, "The Librarian did not look for the full text of a work out of copyright.")
            return False, str(consent.off(component))
        consent.refused(component, "The Librarian looked only at what is on this computer.")
        return False, f"{consent.off(component)} The local papers, the index and the zbMATH mirror only"
    state = await bus.state()
    if int(state.get("lookupCount") or 0) >= online.max_per_page:
        return False, f"this page has reached its {online.max_per_page} lookups"
    return True, "tap"


async def lookup(bus: PageBus, claim_id: str, text: str, online: Online, *, asked: bool, reply_id: str | None = None, step: int | None = None,
                 request_id: str | None = None, searched: list | None = None, skip: tuple[str, ...] = (), log=print) -> list[str]:
    """Ask the scholarly services for `text` as keywords, fetch the first arXiv papers found into the local index, and
    put on the page exactly what was asked (a `lookup` event per service). Returns the ids of the papers now indexed."""
    ok, why = await may_look_outside(bus, online, asked)
    if not ok:
        log(f"librarian: not looked up outside: {why}")
        return []
    if online.used.get(claim_id, 0) >= online.max_lookups:
        log(f"librarian: lookup ceiling reached for {claim_id}")
        return []
    online.used[claim_id] = online.used.get(claim_id, 0) + 1
    q = keywords(text)
    if not q:
        return []
    have: list[str] = []
    for service in [s for s in online.services if s not in skip]:
        t0 = time.monotonic()
        asked_kw = q
        r = await asyncio.to_thread(online.egress.search, service, asked_kw, 5)
        hits = PARSERS[service](r["body"]) if r.get("status") == 200 else []
        if not hits and r.get("status") in (200, 404) and len(q.split()) > 4:     # zbMATH wants every word matched: the names alone
            asked_kw = " ".join(q.split()[:4])
            r = await asyncio.to_thread(online.egress.search, service, asked_kw, 5)
            hits = PARSERS[service](r["body"]) if r.get("status") == 200 else []
        wanted = [h["arxiv"] for h in hits if h.get("arxiv")][:online.max_fetch]
        asked_q = asked_kw
        fetched = []
        for pid in wanted:
            if pid in have:
                continue
            # onto the Librarian's shelf, with why it is there: nobody chose this paper, a keyword search did
            added = {"by": "librarian", "board": bus.board, "page": bus.page, "claimId": claim_id, "query": asked_q, "service": service}
            idx, why = await asyncio.to_thread(lambda: fetch.add(pid, egress=online.egress, sandbox=online.sandbox_url, log=log, added=added))
            if idx:
                fetched.append(pid)
            else:
                log(f"librarian: {pid}: {why}")
        have += fetched
        ev = {"type": "lookup", "id": new_id("lk"), "claimId": claim_id, "author": "librarian", "service": service, "query": asked_kw,
              "url": r.get("url"), "fetched": fetched, "seconds": round(time.monotonic() - t0, 2),
              "hits": [{k: h.get(k) for k in ("source", "id", "title", "authors", "year", "arxiv")} for h in hits[:5]]}
        if r.get("status") not in (200, 404):
            ev["error"] = str(r.get("error") or r.get("status"))[:160]
            if not (r.get("paused") or r.get("capped")):        # the gateway's own traffic control is not a failure
                fault(f"Librarian lookup ({service}, through the egress gateway)", ev["error"], cls="service")
        for flag in ("cached", "paused", "capped"):         # the gateway's traffic control: answered from its cache, or not sent at all
            if r.get(flag):
                ev[flag] = True
        if reply_id:
            ev.update(replyId=reply_id, step=step)
        if request_id:
            ev["requestId"] = request_id
        if searched is not None:
            searched.append({"where": service, "query": asked_kw[:200], "hits": len(hits)})
        await bus.append(ev)
        log(f"librarian: {service} “{asked_kw}”: {len(hits)} hits, fetched {fetched or 'none'}")
        if fetched:
            break               # papers to read; the next service is asked only when this one gave nothing to fetch
    return have


async def _pick(llm, statement: str, cands: list[dict], *, log=print) -> tuple[dict, dict, dict] | None:
    # whole: the quote must be verbatim from a paragraph the model saw whole; the call has no tools
    numbered = "\n\n".join(f"[{i}] ({c['paperId']}, page {c['page']})\n{c['text']}" for i, c in enumerate(cands))
    r = await llm.chat([{"role": "system", "content": LIBRARIAN}, {"role": "user", "content": f"Claim: {statement}\n\nParagraphs:\n{numbered}"}],
                       tag="librarian", cache=False)
    if r.get("content") is None:
        log(f"librarian: {r.get('error')}")
        return None
    pick = parse_pick(r["content"])
    if not pick or not (0 <= pick["paragraph"] < len(cands)):
        return None
    return cands[pick["paragraph"]], pick, r


# Words that say only that the Genius cannot place the reference. A comma- or semicolon-separated piece made of nothing
# else is the model hedging, not a name: it must not reach the index, and it must never go out as a search keyword.
# Otherwise "Schur's inequality, classical; exact year not recalled" goes to arXiv as five of those words.
_HEDGE = frozenset("""a an and any as at about approximately around c ca can cannot century centuries circa classic
classical common commonly could date dates do does don dont early eighteenth exact exactly folklore folkloric from
hand i in is it late literature mid my nd nineteenth no none not of or precise presumably probably recall recalled
reference references remember remembered result results roughly rd source sources st standard statement statements
sure t textbook textbooks th the to twentieth uncertain unknown unsure version versions we well known
wording year years""".split())
_YEAR = r"\b(1[6-9]\d\d|20\d\d)\b"


def source_name(source: str) -> str:
    """The name a remembered step gives its result, without the Genius's hedging about a reference it cannot place. The
    model strings its qualifiers together with commas and semicolons, so each piece is weighed on its own and a piece
    that says only that it is unsure is dropped; a piece carrying a year, an author or any word of its own is kept, so
    "Alon and Kleitman 1990, Sum-free subsets" comes back whole and "Schur\'s inequality, classical; exact year not
    recalled" comes back as "Schur\'s inequality" — which is what `names.find` is filed under. Empty when the source was
    hedging throughout; the caller then falls back to the step\'s own words."""
    pieces = []
    for piece in re.split(r"[;,]", source or ""):
        words = re.findall(r"[^\W\d_]+", piece, re.UNICODE)
        if not piece.strip() or not words:
            continue
        if all(w.lower() in _HEDGE for w in words) and not re.search(_YEAR, piece):
            continue
        pieces.append(" ".join(piece.split()))
    return ", ".join(pieces).strip(" ,;")


def source_query(source: str) -> dict:
    """"Alon and Kleitman 1990, Sum-free subsets" as the mirror's fields: the capitalised words are names or title words, a
    four-digit number is the year. Built in code; the mirror takes words only."""
    year = re.search(_YEAR, source or "")
    caps = [w for w in re.findall(r"[^\W\d_]{3,}", source or "", re.UNICODE) if w[0].isupper() and w.lower() not in ("theorem", "lemma", "inequality", "the", "and", "journal", "math")]
    return {"au": " ".join(caps[:2]), "py": year.group(1) if year else ""}


async def mirror_reviews(bus: PageBus, text: str, *, claim_id: str, fields: dict | None = None, searched: list | None = None, log=print) -> list[str]:
    """The zbMATH mirror (search/vm/): the reviews of what it finds become local documents (`corpus.fetch.add_review`),
    whose ids are returned for the reading. It is a machine the author controls, so this is no outside lookup (invariant
    6) and needs no leave of the page; a box that is down is said in `searched` and the search goes on without it."""
    words = keywords(text).split()
    tries = [f for f in ({k: v for k, v in (fields or {}).items() if v}, {"any_": " ".join(words[:6])}, {"any_": " ".join(words[:3])}) if f and any(f.values())]
    ans, hits, fields = {}, [], tries[0] if tries else {}
    for fields in tries:                # every word must occur, so: the authors and the year a step remembers, else six words, else three
        ans = await services.zbmath(**fields, n=6, reviewed=True)         # only what can be quoted: records whose review text the mirror has
        hits = ans.get("hits") or []
        if hits or ans.get("hits") is None:
            break
    if ans.get("hits") is None and "configured" in str(ans.get("error")):
        return []                       # no mirror in this installation: it was not searched, and `searched` does not say it was
    added = {"board": bus.board, "page": bus.page, "claimId": claim_id, "query": " ".join(str(v) for v in fields.values())[:160], "service": "zbmath mirror"}
    ids = [pid for h in hits if (pid := await asyncio.to_thread(fetch.add_review, h, added=added, licence=ans.get("licence")))]
    if ans.get("hits") is None:
        fault("Librarian (zbMATH mirror)", str(ans.get("error") or "unreachable"), cls="service")
    if searched is not None:
        searched.append({"where": "zbmath", "query": " ".join(str(v) for v in fields.values())[:200], "hits": len(hits),
                         **({"note": "the zbMATH mirror is unreachable"} if ans.get("hits") is None else {})})
    log(f"librarian: zbMATH mirror “{' '.join(str(v) for v in fields.values())[:80]}”: " + (ans.get("error") or f"{len(hits)} records, {len(ids)} with a review"))
    return ids


def _as_record(hit: dict, service: str) -> dict:
    """A hit of the mirror, Crossref, arXiv or zbMATH's API as one shape (corpus/reference.compare reads it)."""
    if service == "zbmath mirror":
        return {"service": "zbmath", "id": f"Zbl {hit.get('zbl')}", "url": hit.get("url"), "title": hit.get("title"), "authors": hit.get("authors") or [],
                "year": hit.get("year"), "venue": hit.get("source"), "doi": hit.get("doi"), "arxiv": hit.get("arxiv"),
                **({"review": " ".join(str(hit["review"].get("text") or "").split())} if isinstance(hit.get("review"), dict) else {})}
    if service == "arxiv":
        return {"service": "arxiv", "id": hit.get("arxiv"), "url": f"https://arxiv.org/abs/{hit.get('arxiv')}", "title": hit.get("title"),
                "authors": hit.get("authors") or [], "year": hit.get("year"), "venue": hit.get("journalRef"), "doi": hit.get("doi"), "arxiv": hit.get("arxiv")}
    if service == "crossref":
        return {"service": "crossref", "id": hit.get("doi"), "url": f"https://doi.org/{hit.get('doi')}", "title": hit.get("title"),
                "authors": hit.get("authors") or [], "year": hit.get("year"), "venue": hit.get("venue"), "venues": hit.get("venues") or [],
                "volume": hit.get("volume"), "pages": hit.get("pages"), "doi": hit.get("doi"), "arxiv": None}
    return {"service": "zbmath", "id": hit.get("id"), "url": None, "title": hit.get("title"), "authors": hit.get("authors") or [],
            "year": hit.get("year"), "venue": hit.get("venue"), "doi": hit.get("doi"), "arxiv": hit.get("arxiv")}


def _completed(rec: dict, more: dict) -> dict:
    """A record with what a second one adds where the first is silent: the mirror has no volume and no pages, Crossref has
    them for the same DOI. The first record's own values stand."""
    out = dict(rec)
    for k in ("venue", "volume", "pages", "doi", "arxiv", "year"):
        if out.get(k) in (None, "") and more.get(k) not in (None, ""):
            out[k] = more[k]
    out["venues"] = list(dict.fromkeys([v for v in [rec.get("venue"), *(rec.get("venues") or []), more.get("venue"), *(more.get("venues") or [])] if v]))
    out["completedBy"] = record_label(more)
    return out


async def same_work_reading(llm, second, given: dict, recs: list[dict], *, prompt: str = LIBRARIAN_SAME_WORK,
                            intro: str = "Records by the same authors in the same year", log=print) -> tuple[dict | None, dict]:
    """Of records by the remembered authors in the remembered year, is one the work under another title?
    The Librarian and the Critic, on another model family, each name one or none, neither seeing the other's answer; a
    record is taken only when both name it, and the fold checks the authors and the year again (reference.translated)."""
    authors = ", ".join(given.get("authors") or []) or "authors not remembered"
    user = (f"The work as remembered: {authors}, “{given.get('title')}”, {given.get('year')}.\n\n{intro}:\n"
            + "\n".join(f"{i}. “{r.get('title')}”" + (f" ({'a few words of it' if prompt is LIBRARIAN_FULL_TEXT else 'from its review'}: {r['review']})" if r.get("review") else "")
                        + (f" ({r['where']})" if r.get("where") else "") for i, r in enumerate(recs, 1)))

    async def ask(model, tag: str) -> tuple[int | None, str, str | None]:
        r = await model.chat([{"role": "system", "content": prompt}, {"role": "user", "content": user}],
                             reasoning={"enabled": False}, temperature=0.0, tag=tag, cache=False)
        d = extract_json(r.get("content") or "")
        n = d.get("record") if isinstance(d, dict) else None
        n = n if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(recs) else None
        return n, " ".join(str((d or {}).get("why") or "").split()) if isinstance(d, dict) else "", r.get("model")   # whole (R-111)

    (a, why_a, ma), (b, why_b, mb) = await asyncio.gather(ask(llm, "librarian.work"), ask(second, "verifier.work"))
    t = {"first": a, "second": b, "agreed": a is not None and a == b, "why": why_a, "whySecond": why_b, "models": [ma, mb],
         "candidates": [r.get("title") for r in recs]}
    log(f"librarian: under another title? {[r.get('title') for r in recs]}: the Librarian {a}, the Critic {b}")
    return (recs[a - 1] if t["agreed"] else None), t


async def check_reference(bus: PageBus, claim_id: str, given: dict, *, online: Online | None = None, asked: bool = False,
                          reply_id: str | None = None, mirror_only: bool = False, llm=None, second=None, log=print) -> dict:
    """Does the publication a remembered step names exist, and does every part of it agree (R-150)?
    The identifiers it gives first; then the zbMATH mirror, always, by queries that loosen step by step (authors, title
    words and year; without the year; the title alone; …); then, under the consent to literature search and inside a
    tapped job, Crossref, zbMATH's API and arXiv the same way, each request a `lookup` event and one of the claim's lookups.
    A record with a DOI is completed from Crossref, which has the volume and the pages the mirror lacks. Which record names
    the work is code (corpus/reference.same_work), and so is the comparison. Returns a `reference` event, not yet
    appended: the Genius may still renumber its steps. `mirror_only`: a quick answer's reference, the
    identifiers and the mirror on this machine and nothing outside, whatever the consent: it stays quick and asks nothing.
    `llm`, `second`: the Librarian's and the Critic's models; with both, a remembered title found nowhere is asked for by
    the authors and the year alone, and the two read the records' titles for the work in another language."""
    translation: dict | None = None
    queries: list[dict] = []
    refused: list[str] = []
    asked_out: set[tuple] = set()

    async def outside(service: str, arg: str, what: str = "search") -> list[dict]:
        if mirror_only or (service, what, arg) in asked_out or refused:
            return []
        asked_out.add((service, what, arg))
        ok, why = await may_look_outside(bus, online, asked)
        if ok and online.used.get(claim_id, 0) >= online.max_lookups:
            ok, why = False, f"this claim has had its {online.max_lookups} lookups"
        if not ok:
            refused.append(why)
            return []
        online.used[claim_id] = online.used.get(claim_id, 0) + 1
        t0 = time.monotonic()
        r = await asyncio.to_thread(online.egress.search, service, arg, 5) if what == "search" else await asyncio.to_thread(online.egress.paper, service, arg, what)
        body = r.get("body") if r.get("status") == 200 else None
        hits = (parse_crossref_work(body) if what == "work" else PARSERS[service](body)) if body else []
        ev = {"type": "lookup", "id": new_id("lk"), "claimId": claim_id, "author": "librarian", "service": service, "query": arg[:200], "url": r.get("url"),
              "fetched": [], "seconds": round(time.monotonic() - t0, 2), "purpose": "reference",
              "hits": [{k: h.get(k) for k in ("source", "id", "title", "authors", "year", "arxiv")} for h in hits[:5]]}
        if r.get("status") not in (200, 404):
            ev["error"] = str(r.get("error") or r.get("status"))[:160]
        for flag in ("cached", "paused", "capped"):
            if r.get(flag):
                ev[flag] = True
        if reply_id:
            ev["replyId"] = reply_id
        await bus.append(ev)
        queries.append({"where": service, "query": arg[:200], "hits": len(hits), **({"error": ev["error"]} if ev.get("error") else {})})
        return [_as_record(h, service) for h in hits]

    async def mirror(**fields) -> list[dict]:
        fields = {k: v for k, v in fields.items() if v}
        if not fields:
            return []
        ans = await services.zbmath(**fields, n=8)
        if ans.get("hits") is None:
            if "configured" not in str(ans.get("error")):
                queries.append({"where": "zbmath mirror", "query": " ".join(map(str, fields.values()))[:200], "hits": 0, "error": str(ans.get("error"))[:160]})
            return []
        queries.append({"where": "zbmath mirror", "query": " · ".join(f"{k}: {v}" for k, v in fields.items())[:200], "hits": len(ans["hits"])})
        return [_as_record(h, "zbmath mirror") for h in ans["hits"]]

    def pick(recs: list[dict], *, by_id: bool = False) -> dict | None:
        # the work, and of several records of it the one closest to the reference (Gauss's Disquisitiones: a 1995
        # translation comes first)
        works = [rec for rec in recs if same_work(given, rec) or (by_id and not given.get("title"))]
        return max(works, key=lambda rec: closeness(given, rec)) if works else None

    record = None
    if given.get("zbl"):
        ans = await services.zbmath_record(re.sub(r"^\s*Zbl\s*", "", given["zbl"]))
        record = pick([_as_record(ans, "zbmath mirror")] if ans.get("title") else [], by_id=True)
    if record is None and given.get("doi"):
        record = pick(await outside("crossref", given["doi"], "work"), by_id=True)
    if record is None and given.get("arxiv"):
        record = pick(await outside("arxiv", given["arxiv"], "abstract"), by_id=True)
    surnames = " ".join(sorted(family_names(given.get("authors") or []))[:3])
    words = title_words(given.get("title") or "")
    year = str(given.get("year") or "")
    if record is None:
        # the mirror, loosening: a remembered year or a word of the title may be wrong, so each try drops something
        ti, ti3 = " ".join(words), " ".join(words[:3])
        tries = ([{"au": surnames, "ti": ti, "py": year}, {"au": surnames, "ti": ti}, {"ti": ti} if len(words) >= 2 else {},
                  {"au": surnames, "ti": ti3}, {"ti": ti3, "py": year} if len(words) >= 2 else {}] if words else
                 [{"au": surnames, "py": year}] if surnames and year else [])
        seen: list[dict] = []
        for f in tries:
            f = {k: v for k, v in f.items() if v}
            if not f or f in seen:
                continue
            seen.append(f)
            record = pick(await mirror(**f))
            if record:
                break
        if record is None and words and surnames and year:
            # by the authors and the year alone: a work of before 1950 is in its author's language or in Latin, and zbMATH
            # files it under an English or German title (Plateau 1873); two readers decide, code checks
            recs = [rec for rec in await mirror(au=surnames, py=year) if same_author_year(given, rec)]
            record = pick(recs)
            if record is None and recs and llm is not None and second is not None:
                record, translation = await same_work_reading(llm, second, given, recs[:6], log=log)
    if record is None and online is not None and not mirror_only and (words or surnames):
        # outside, the same way: Crossref by the whole reference first (its bibliographic search weighs every part), then
        # the authors and the title words at zbMATH's API, arXiv and Crossref
        bib = keywords(" ".join(filter(None, [surnames, given.get("title"), given.get("venue"), year])), max_words=12)
        short = keywords(" ".join(filter(None, [surnames, " ".join(words)])))
        for service, q in (("crossref", bib), ("zbmath", short), ("arxiv", short), ("crossref", short)):
            if not q or service not in (*online.services, "crossref"):
                continue
            record = pick(await outside(service, q))
            if record or refused:
                break
    if record is not None and record.get("doi") and record.get("service") != "crossref" and (
            any(given.get(k) for k in ("venue", "volume", "pages")) or not record.get("venue")):
        more = pick(await outside("crossref", record["doi"], "work"), by_id=True)
        if more:
            record = _completed(record, more)
    elements = compare(given, record) if record else {}
    exists = record is not None
    log(f"librarian: reference {given.get('title') or given.get('doi') or given.get('arxiv')!r}: "
        + (describe(given, record, elements) if exists else f"no record after {len(queries)} queries"))
    return {"type": "reference", "id": new_id("rf"), "claimId": claim_id, "author": "librarian", "given": given,
            "record": record, "exists": exists, "elements": elements, "queries": queries[:24], **({"translation": translation} if translation else {}),
            **({"note": refused[0][:200]} if refused and not exists else {})}


async def _names_for(llm, claim: dict, *, log=print) -> list[str]:
    """What the statement is called. A claim written in symbols shares no telling word with the entry that states it ("f
    continuous on [a,b], differentiable on (a,b) …" retrieves pages about continuity and not the Mean Value Theorem).
    The model only names; the entry found under a name is quoted, verified and read like any passage."""
    return (await names_and_notions(llm, claim, log=log))[0]


async def names_and_notions(llm, claim: dict, *, definitions: str = "", log=print) -> tuple[list[str], list[str]]:
    """What the statement is called, and the notions it involves in plain words, from one small call: the Lemma
    retriever searches by the notions. By the claim's words, LaTeX included, "Prove that $T$ is unique." gives
    `Polynomial.existsUnique_…`, and `\\vec` every BitVec lemma; what T is lives in the page's definitions, which the
    call is shown."""
    notes = note_block(claim, [])                # a note may say what the claim is called ("this is Schur's inequality")
    user = f"({claim.get('kind') or 'claim'}) {claim['prose']}" + (f"\n\n{notes}" if notes else "") \
        + (f"\n\nDefinitions on the page:\n{definitions}" if definitions else "")
    r = await llm.chat([{"role": "system", "content": LIBRARIAN_NAMES}, {"role": "user", "content": user}],
                       tag="librarian.names", cache=False)
    d = extract_json(r.get("content") or "")

    def strings(key: str, n: int) -> list[str]:
        said = d.get(key) if isinstance(d, dict) else None
        return [" ".join(x.split())[:80] for x in said if isinstance(x, str) and x.strip()][:n] if isinstance(said, list) else []
    names, notions = strings("names", 3), strings("notions", 6)
    log(f"librarian: {claim['short']} goes by: {', '.join(names) or 'no name'}; notions: {', '.join(notions) or 'none'}")
    return names, notions


def _named_candidates(called: list[str], prose: str, k: int = 8) -> list[dict]:
    """Entries of the named-theorem index: those filed under a name the statement goes by first, then those its words find."""
    entries = [e for n in called for e in names.search(n, k=3)] + names.search(prose, k=k)
    seen, out = set(), []
    for e in entries:
        if e["text"] and e["id"] not in seen:
            seen.add(e["id"])
            out.append({"paperId": e["id"], "page": 1, "paragraph": 0, "text": e["text"]})
    return out[:k]


def _citation(claim_id: str, c: dict, pick: dict, r: dict) -> tuple[dict, bool]:
    if c["paperId"].startswith("page:"):        # a page's paper: its index is the server's, which checks again
        hay, needle = normalise(c["text"]), normalise(pick["quote"])
        pos = hay.find(needle)
        loc = {"page": c["page"], "paragraph": c["paragraph"]} if pos >= 0 and len(needle) >= 20 else None
        ev = {"type": "citation", "id": new_id("ci"), "claimId": claim_id, "author": "librarian", "paperId": c["paperId"],
              "title": c.get("title"), "locator": {"page": c["page"], "paragraph": c["paragraph"]}, "passage": pick["quote"],
              "polarity": pick["polarity"], "verified": loc is not None, "model": r.get("model"), "seconds": r["seconds"]}
        if pick.get("restated"):
            ev["restated"] = pick["restated"]
        return ev, loc is not None
    loc = verify_passage(c["paperId"], {"page": c["page"], "paragraph": c["paragraph"]}, pick["quote"])
    meta = load(c["paperId"]) or {}
    ev = {"type": "citation", "id": new_id("ci"), "claimId": claim_id, "author": "librarian", "paperId": c["paperId"],
          "title": meta.get("title"), "authors": meta.get("authors"), "year": meta.get("year"), "venue": meta.get("venue"),
          "locator": loc or {"page": c["page"], "paragraph": c["paragraph"]}, "passage": pick["quote"],
          "polarity": pick["polarity"], "verified": loc is not None, "model": r.get("model"), "seconds": r["seconds"],
          "shelf": shelf(c["paperId"])}         # whose judgement put the local copy there, as it stood when the passage was found
    if meta.get("kind") == "reference":         # an entry of the named-theorem index: its own text is clean, nothing is restated
        ev.update(sourceKind="reference", url=meta.get("url"), licence=meta.get("licence"))
    elif meta.get("kind") == "public-domain":   # an old work's scan: its OCR text quoted, restated in English
        ev.update(sourceKind="public-domain", url=meta.get("url"), licence=meta.get("licence"))
        if pick.get("restated"):
            ev["restated"] = pick["restated"]
    elif pick.get("restated"):
        ev["restated"] = pick["restated"]       # what the passage asserts, typeset; a second reader checks it against the passage
    return ev, loc is not None


async def _restatement_reading(ev: dict, second, *, log=print) -> dict:
    """The Critic reads the Librarian's restatement against the verbatim passage. Only a restatement it accepts may stand as
    a `known` row of its own (server/app.literature_rows): it is the one place where a model's words stand under that mark."""
    if second is None or not ev.get("verified") or not ev.get("restated"):
        return ev
    from agents import critic
    verdict, _ = await critic.sense_check(second, ev["restated"], ev["passage"], restatement=True)
    ev["restatedSense"] = {"second": verdict["sense"], "agreed": verdict["sense"] == "states", "why": verdict["why"]}
    log(f"librarian: the restatement {'passes' if ev['restatedSense']['agreed'] else 'DOES NOT pass'} the second reading ({verdict['sense']}) {verdict['why'][:120]}")
    return ev


async def _second_reading(ev: dict, second, statement: str, *, question: bool, named: bool = False, checked: dict | None = None,
                          read: str | None = None, log=print) -> dict:
    """The Critic, on another model family where one is configured, reads the verbatim passage against the statement. Only a
    passage both readers take the same way counts towards `known` (server/marks.py); the other stays on the record as found.
    `named`: the passage is the canonical statement of the very theorem the text says it is quoting, which is a different
    question from what a paragraph of a paper asserts (agents/prompts.SENSE_CHECK_NAMED)."""
    if second is None or not ev.get("verified"):
        return ev
    from agents import critic
    verdict, _ = await critic.sense_check(second, statement, ev["passage"], question=question, named=named, checked=checked)
    ev["sense"] = {"first": ev["polarity"], "second": verdict["sense"], "agreed": verdict["sense"] == ev["polarity"], "why": verdict["why"]}
    if read:
        ev["sense"]["read"] = read
    log(f"librarian: second reading of the passage: {verdict['sense']} ({'agrees' if ev['sense']['agreed'] else 'DISAGREES with ' + ev['polarity']}) {verdict['why'][:120]}")
    return ev


async def _named_reading(ev: dict, second, step_text: str, *, tools: dict | None = None, log=print) -> dict:
    """The second reading of an entry the index files under the very name the text gives its source. The plain reading is
    told "when in doubt, neither" and is right to be: that is a paragraph of somebody's paper. This one is the canonical
    statement of the result being quoted, so a specialisation of its parameter and an algebraic rearrangement of its
    conclusion are the same theorem and must read as "states".

    When the Critic still reads them as different results, the Experimenter puts both forms in the same variables and
    compares them by computer algebra, and the Critic reads once more with that in hand. The comparison grants nothing:
    no program may set a mark (invariant 1), and `known` still rests on the Critic agreeing here (invariant 2).
    ProofWiki\'s general-exponent Schur\'s Inequality, for one, can be read as a different result from a step quoting
    its t = 1 case."""
    ev = await _second_reading(ev, second, step_text, question=False, named=True, read="named", log=log)
    tools = tools or {}
    llm, sandbox = tools.get("experimenter_llm"), tools.get("sandbox")
    if (ev.get("sense") or {}).get("agreed") is not False or llm is None or sandbox is None:
        return ev
    from agents import experimenter
    kw = {k: v for k, v in (tools.get("experiment_kw") or {}).items() if k in ("wall_s",)}
    checked = await experimenter.same_result(llm, sandbox, ev["passage"], step_text, log=log, **kw)
    ev["sameResult"] = {"verdict": checked["verdict"], "why": checked["why"], "turns": checked["turns"],
                        "code": (checked["code"] or "")[:4000], "stdout": checked["stdout"][-600:]}
    if checked["verdict"] != "same":            # it agrees with the Critic, or it could not settle it: nothing to read again
        return ev
    return await _second_reading(ev, second, step_text, question=False, named=True, checked=checked,
                                 read="named, after the Experimenter compared the two forms", log=log)


async def _cite_from(llm, second, claim: dict, stated: str, cands: list[dict], *, named: bool = False, tools: dict | None = None,
                     log=print) -> tuple[dict | None, dict | None]:
    """(a citation both readers take the same way, the first one whose sense was disputed). A disputed paragraph is set aside
    and the rest is read once more: the sentence next to the right one is the usual mistake. `named`: the candidates are
    entries of the index of named theorems, filed under what the Librarian says the claim goes by, so the second reading
    asks whether that theorem covers the claim rather than whether a paragraph asserts it (_named_reading)."""
    disputed = None
    for _ in range(2):
        found = await _pick(llm, stated, cands, log=log) if cands else None
        if found is None:
            break
        c, pick, r = found
        ev, ok = _citation(claim["id"], c, pick, r)
        log(f"librarian: {claim['short']}: {'VERBATIM' if ok else 'not verbatim, no known mark'} from {c['paperId']} p{c['page']} ({pick['polarity']})")
        ev = (await _named_reading(ev, second, claim["prose"], tools=tools, log=log) if named and claim.get("kind") != "question" else
              await _second_reading(ev, second, claim["prose"], question=claim.get("kind") == "question", log=log))
        if (ev.get("sense") or {}).get("agreed") is not False:
            return ev, disputed
        disputed = disputed or ev
        cands = [x for x in cands if x is not c]
    return None, disputed


def identified_papers() -> list[dict]:
    """The page's papers that may back a `known` row: identified as published or as a preprint (corpus/identify.py)."""
    from agents.context import page_papers
    return [p for p in page_papers() if (p.get("identified") or {}).get("status") in ("published", "preprint")]


async def page_candidates(bus: PageBus, query: str, papers: list[dict], k: int = 8) -> list[dict]:
    """Paragraphs of the page's identified papers for the query, through the server, as candidates for a passage."""
    if not papers or not hasattr(bus, "session"):
        return []
    by_id = {p["id"]: p for p in papers}
    out = []
    for p in papers:
        try:
            async with bus.session.get(f"{bus.http}/api/pages/{bus.board}/{bus.page}/papers/search",
                                       params={"q": query[:500], "paper": p["ref"], "k": str(k)}) as r:
                hits = (await r.json()).get("hits") or [] if r.status == 200 else []
        except Exception:  # noqa: BLE001
            hits = []
        out += [{"paperId": "page:" + h["paperId"], "page": h["page"], "paragraph": h["paragraph"], "text": h["text"],
                 "title": by_id[h["paperId"]].get("title"), "score": h.get("score", 0)} for h in hits if h["paperId"] in by_id]
    return sorted(out, key=lambda c: -c["score"])[:k]


async def follow_references(bus: PageBus, claim_id: str, papers: list[dict], online: "Online | None", *, request_id: str | None,
                            searched: list | None = None, log=print) -> list[str]:
    """The works the page's papers cite, by arXiv id, fetched to the Librarian's own shelf, at most max_fetch on one tap:
    a page's paper names its sources, and those may give a `known` as any fetched paper does."""
    ok, why = await may_look_outside(bus, online, bool(request_id))
    if not ok or not papers:
        return []
    ids: list[str] = []
    for p in papers:
        try:
            async with bus.session.get(f"{bus.http}/api/pages/{bus.board}/{bus.page}/papers/{p['id']}/cites") as r:
                ids += [(i, p["ref"]) for i in ((await r.json()).get("arxiv") or [])] if r.status == 200 else []
        except Exception:  # noqa: BLE001
            continue
    have = set(available())
    fetched = []
    for pid, ref in [x for x in dict.fromkeys(ids) if x[0] not in have][:online.max_fetch]:
        added = {"by": "librarian", "board": bus.board, "page": bus.page, "claimId": claim_id, "query": f"cited by {ref}", "service": "arxiv"}
        idx, why = await asyncio.to_thread(lambda: fetch.add(pid, egress=online.egress, sandbox=online.sandbox_url, log=log, added=added))
        if idx:
            fetched.append(pid)
        else:
            log(f"librarian: {pid} (cited by {ref}): {why}")
    cited = [i for i, _ in dict.fromkeys(ids) if i in have] + fetched
    if searched is not None and ids:
        searched.append({"where": "references", "query": f"the works {', '.join(p['ref'] for p in papers)} cite"[:200], "hits": len(cited)})
    log(f"librarian: references of {', '.join(p['ref'] for p in papers)}: {len(ids)} arXiv ids, {len(fetched)} fetched")
    return cited


def claim_query(claim: dict) -> str:
    """What the local index is searched with for a row: its words and its symbols."""
    return claim["prose"] + " " + " ".join(f"{k} {v}" for k, v in (claim.get("symbols") or {}).items())


def stated_for(claim: dict) -> str:
    """What a passage is read against. A question is not a statement: a passage "states" it when it answers yes to what is
    asked, "negates" when it answers no."""
    return claim["prose"] if claim.get("kind") != "question" else (
        f"(a QUESTION) {claim['prose']}  — choose \"states\" if the paragraph answers it with yes, or asserts what it asks about; "
        f"\"negates\" if the paragraph answers no, or says it cannot be done or improved")


async def check_works(bus: PageBus, llm, second, claim: dict, ids: list[str], online: Online, *, request_id: str,
                      max_fetch: int = 3, tools: dict | None = None, log=print) -> tuple[dict | None, list[str], list[dict]]:
    """The works a research task's report cites (agents/research.py), by arXiv identifier: each fetched to the Librarian's
    shelf when it is not there yet (at most `max_fetch`), then read as a Literature tap reads its candidates. A passage is
    the paper's own words, verbatim (R-6), read by the Critic a second time; the report's quotation is never taken for it.
    Returns (the citation appended, or None; the identifiers fetched now; what became of each identifier)."""
    have = set(available())
    fetched, notes = [], []
    for pid in ids:
        if pid in have:
            notes.append({"id": pid, "outcome": "on the shelf"})
            continue
        if len(fetched) >= max_fetch:
            notes.append({"id": pid, "outcome": "not fetched: the task fetches at most " + str(max_fetch)})
            continue
        added = {"by": "librarian", "board": bus.board, "page": bus.page, "claimId": claim["id"], "query": f"research {request_id}"[:200],
                 "service": "arxiv"}
        idx, why = await asyncio.to_thread(lambda p=pid: fetch.add(p, egress=online.egress, sandbox=online.sandbox_url, log=log, added=added))
        if idx:
            fetched.append(pid)
            have.add(pid)
            notes.append({"id": pid, "outcome": "fetched"})
        else:
            notes.append({"id": pid, "outcome": f"not fetched: {why}"[:200]})
    papers = [i for i in ids if i in have]
    if not papers:
        return None, fetched, notes
    good, disputed = await _cite_from(llm, second, claim, stated_for(claim), search(claim_query(claim), k=8, papers=papers),
                                      tools=tools, log=log)
    ev = good or disputed
    if ev is None:
        return None, fetched, notes
    ev["requestId"] = request_id
    ev = await _restatement_reading(ev, second, log=log)
    return await bus.append(ev), fetched, notes


async def cite(bus: PageBus, llm, claim: dict, *, online: Online | None = None, asked: bool = True, second=None, log=print,
               request_id: str | None = None, searched: list | None = None, tools: dict | None = None) -> dict | None:
    """A verbatim passage for the claim from the local papers; when there is none and the Librarian may go out, one
    lookup, and then the papers it brought back are read the same way. The server repeats the verbatim check (R-6); the
    Critic reads the passage's sense a second time, and a passage the two read differently is recorded as found, not known."""
    query = claim_query(claim)
    stated = stated_for(claim)
    good = disputed = None
    mirrored = False
    called: list[str] = []
    if request_id and names.available():       # a Literature tap looks among the named theorems first: undergraduate mathematics is there, not on arXiv
        called = await _names_for(llm, claim, log=log)
        named = _named_candidates(called, claim["prose"])
        if searched is not None:
            searched.append({"where": "names", "query": ("; ".join(called) or keywords(claim["prose"]))[:200], "hits": len(named)})
        good, disputed = await _cite_from(llm, second, claim, stated, named, named=True, tools=tools, log=log)
    mine = identified_papers() if request_id else []
    if good is None and mine:                  # the papers the mathematician attached, identified
        on_page = await page_candidates(bus, query, mine)
        if searched is not None:
            searched.append({"where": "page", "query": keywords(claim["prose"])[:200], "hits": len(on_page)})
        good, d0 = await _cite_from(llm, second, claim, stated, on_page, log=log)
        disputed = disputed or d0
    local = search(query, k=8) if good is None else []
    if searched is not None and good is None:
        searched.append({"where": "shelf", "query": keywords(claim["prose"])[:200], "hits": len(local)})
    if good is None:
        good, d1 = await _cite_from(llm, second, claim, stated, local, log=log)
        disputed = disputed or d1
    if good is None and mine and online is not None:
        cited = await follow_references(bus, claim["id"], mine, online, request_id=request_id, searched=searched, log=log)
        if cited:
            good, d4 = await _cite_from(llm, second, claim, stated, search(query, k=8, papers=cited), log=log)
            disputed = disputed or d4
    if good is None and request_id:            # the mirror: reviews and summaries of four million publications, by their words
        # by the claim's own words: a name ("Sum-free set") is far too wide a net among four million records
        ids = await mirror_reviews(bus, claim["prose"], claim_id=claim["id"], searched=searched, log=log)
        mirrored = bool(searched) and searched[-1].get("where") == "zbmath" and "unreachable" not in str(searched[-1].get("note"))
        if ids:
            good, d3 = await _cite_from(llm, second, claim, stated, search(query, k=8, papers=ids), log=log)
            disputed = disputed or d3
    if good is None and online is not None:
        # outside, the name is the better query by far: the claim's own words gave "continuous differentiable point"
        # zbMATH is not asked outside for what its mirror has just answered; the live API is for when the mirror is down
        new = await lookup(bus, claim["id"], called[0] if called else claim["prose"], online, asked=asked, request_id=request_id, searched=searched,
                           skip=("zbmath",) if request_id and mirrored else (), log=log)
        if new:
            good, d2 = await _cite_from(llm, second, claim, stated, search(query, k=8, papers=new), log=log)
            disputed = disputed or d2
    ev = good or disputed
    if ev is None:
        log(f"librarian: nothing cited for {claim['short']}")
        return None
    if request_id:              # a tap: what was found becomes a row of its own, stated as the source states it
        ev["requestId"] = request_id
        ev = await _restatement_reading(ev, second, log=log)
    return await bus.append(ev)


async def literature(bus: PageBus, llm, claim: dict, *, request_id: str, online: Online | None = None, second=None,
                     tools: dict | None = None, log=print) -> dict:
    """A tap on Literature, on any row. Whatever happens, the job ends in one `literature` event that says where it looked
    and what it found: that event closes the request (a restarted driver does not search again) and gives the row its
    small print when nothing was found (R-7)."""
    searched: list[dict] = []
    found, note, failure = [], None, None
    try:
        ev = await cite(bus, llm, claim, online=online, asked=True, second=second, log=log, request_id=request_id, searched=searched, tools=tools)
        if ev is not None:
            found.append(ev["id"])
    except asyncio.CancelledError:          # the row was forgotten: nothing is owed to it
        raise
    except Exception as e:  # noqa: BLE001
        failure, note = e, f"the search stopped: {type(e).__name__}: {e}"[:200]
        log(f"librarian: {claim['short']}: {note}")
    summary = await bus.append({"type": "literature", "id": new_id("lt"), "claimId": claim["id"], "author": "librarian", "requestId": request_id,
                                "searched": searched[:12], "found": found, "note": note})
    return summary


async def confirm_step(bus: PageBus, llm, claim: dict, reply_id: str, step: dict, *, online: Online | None = None, asked: bool = False,
                       second=None, names_only: bool = False, tools: dict | None = None, record: dict | None = None,
                       checked: bool = False, papers: list[str] | None = None, terms: str | None = None, log=print) -> dict | None:
    """Does the result a "remembered" step names exist in the literature, saying what the step says (R-59)? The index of
    named theorems by the step's source, then the papers on the shelf, then outside if the page allows. Returns a citation
    that is verbatim, "states", and that the second reader takes the same way, **not yet appended**: the Genius may still
    renumber its steps, so it records the citation with the final step number.

    Where nothing passes both readings it returns the first passage that was found and whose sense the Critic disputed,
    carrying that disagreement, instead of None: the page then says what was found and why it gives
    no mark. It gives no mark either way — `marks.step_citations` counts only a citation both readers take the same way —
    but "not found in the local index" would be false and send the mathematician looking for an index that already holds
    the entry. None only when nothing was found at all. Lookups are recorded as they happen.

    `record`: the publication `check_reference` found for the step's `ref`; its arXiv copy, when it has one, is the paper
    read, and no other (the right paper need not be among a keyword search's first hits).
    `checked`: the reference was looked for outside already, so the keyword lookup is not made again.
    `papers`, `terms`: an old work downloaded for this step (`old_work`): only its text is read, searched by
    words in its own language."""
    source = source_name(step.get("source") or "")          # the name, without the Genius's hedges about the reference
    statement = step["text"] + (f" (source as remembered: {step['source']})" if step.get("source") else "")
    query = f"{step['text']} {source}"
    disputed: dict | None = None

    async def read(cands: list[dict], *, named: bool = False) -> dict | None:
        nonlocal disputed
        for _ in range(2):
            found = await _pick(llm, statement, cands, log=log) if cands else None
            if found is None:
                return None
            c, pick, r = found
            ev, ok = _citation(claim["id"], c, pick, r)
            if ok and pick["polarity"] == "states":
                ev = (await _named_reading(ev, second, step["text"], tools=tools, log=log) if named else
                      await _second_reading(ev, second, step["text"], question=False, log=log))
                if (ev.get("sense") or {}).get("agreed") is not False:
                    log(f"librarian: remembered result: VERBATIM from {c['paperId']} p{c['page']}")
                    return ev
                disputed = disputed or ev
            cands = [x for x in cands if x is not c]        # a nearby sentence is not the remembered result; read the rest once more
        return None
    if papers:
        hits = search(terms or query, k=8, papers=papers)
        if len(hits) < 8 and terms:                  # the words of the step too: a translation or an English edition
            hits += [h for h in search(query, k=8 - len(hits), papers=papers) if h not in hits]
        return await read(hits) or disputed
    if names.available():
        # filed under exactly the name the step gives: the entry's own statement is the quote, no model points at anything
        for e in [e for e in names.find(source) if e["text"]][:2]:
            ev, ok = _citation(claim["id"], {"paperId": e["id"], "page": 1, "paragraph": 0}, {"quote": e["text"], "polarity": "states"}, {"model": None, "seconds": 0.0})
            ev = await _named_reading(ev, second, step["text"], tools=tools, log=log) if ok else ev
            if ok and (ev.get("sense") or {}).get("agreed") is not False:
                log(f"librarian: remembered result: filed as “{e['title']}” ({e['id']})")
                return ev
            if ok:
                log(f"librarian: remembered result: filed as “{e['title']}” ({e['id']}), but the Critic reads its sense differently")
                disputed = disputed or ev
        if not names_only:
            ev = await read(_named_candidates([source] if source else [], step["text"], k=6), named=True)
            if ev:
                return ev
    if names_only:              # a quick answer stays quick: the index on this machine, by name, and nothing else
        return disputed
    ev = await read(search(query, k=8))
    if ev is None:              # the mirror, by the authors and the year the step remembers
        ids = await mirror_reviews(bus, query, claim_id=claim["id"], fields=source_query(source), log=log)
        ev = await read(search(query, k=8, papers=ids)) if ids else None
    if ev is None and record and record.get("arxiv"):
        pid = record["arxiv"]
        stem = pid.replace("/", "_")                 # the index files an old-style id (math/9811185) by this name
        have = await asyncio.to_thread(lambda: stem in available())
        if not have and online is not None and (await may_look_outside(bus, online, asked))[0]:
            have = await _fetch_one(bus, claim["id"], pid, online, reply_id=reply_id, log=log)
        ev = await read(search(query, k=8, papers=[stem])) if have else None
    if ev or online is None or checked:
        return ev or disputed
    new = await lookup(bus, claim["id"], source or query, online, asked=asked, reply_id=reply_id, log=log)
    return (await read(search(query, k=8, papers=new)) if new else None) or disputed


async def remembered(bus: PageBus, claim: dict, step: dict, *, tools: dict, asked: bool, reply_id: str | None = None,
                     log=print) -> tuple[dict | None, dict | None]:
    """A remembered result looked up (R-59, R-150): the publication its `ref` names first, part by part (zbMATH always, then
    Crossref and arXiv under consent inside a tapped job), then a passage that says what it says (`confirm_step`); the
    publication's arXiv copy, if any, is the paper read, and a reference looked for outside is not looked up by keywords
    again. Returns (citation or None, reference event or None), neither appended. The Genius's steps and
    the tutor's remembered results (R-152) both come here; `step` is {text, source, ref}."""
    ref = await check_reference(bus, claim["id"], step["ref"], online=tools.get("online"), asked=asked, reply_id=reply_id,
                                llm=tools.get("librarian_llm"), second=tools.get("verifier_llm"), log=log) if step.get("ref") else None
    checked = bool(ref) and (ref["exists"] or any(q["where"] != "zbmath mirror" for q in ref["queries"]))
    try:                # a passage search that fails does not lose the publication found
        c = await confirm_step(bus, tools["librarian_llm"], claim, reply_id, step, online=tools.get("online"), asked=asked,
                               second=tools.get("verifier_llm"), tools=tools, record=(ref or {}).get("record"), checked=checked, log=log)
    except Exception as e:  # noqa: BLE001
        log(f"librarian: {step.get('source') or step['text'][:40]}: {type(e).__name__}: {e}")
        c = None
    if c is None and asked and step.get("ref"):
        try:            # an old work: its scan found, downloaded when out of copyright, and read in its own language
            c = await old_work(bus, claim, step, ref, tools=tools, asked=asked, reply_id=reply_id, log=log)
        except Exception as e:  # noqa: BLE001
            log(f"librarian: old work {step.get('source') or step['text'][:40]}: {type(e).__name__}: {e}")
    return c, ref


# The languages the Internet Archive's items name, as words a prompt can use (its `language` field holds MARC codes or names)
LANGUAGES = {"fre": "French", "fra": "French", "french": "French", "lat": "Latin", "latin": "Latin", "ger": "German", "deu": "German",
             "german": "German", "ita": "Italian", "italian": "Italian", "dut": "Dutch", "nld": "Dutch", "dutch": "Dutch",
             "spa": "Spanish", "spanish": "Spanish", "rus": "Russian", "russian": "Russian", "swe": "Swedish", "dan": "Danish",
             "eng": "English", "english": "English"}
OLD_BEFORE = 1950          # a work this old is looked for as a scan


def language_name(code: object) -> str | None:
    return LANGUAGES.get(str(code or "").strip().lower()) if code else None


async def _asked(bus: PageBus, claim_id: str, online: Online, service: str, query: str, call, *, purpose: str, reply_id: str | None) -> dict | None:
    """One request of an old work's search through the gateway, counted as one of the claim's lookups and put on the page
    as a `lookup` event, like every other outside request of the Librarian. None when the claim has had its lookups."""
    if online.used.get(claim_id, 0) >= online.max_lookups:
        return None
    online.used[claim_id] = online.used.get(claim_id, 0) + 1
    t0 = time.monotonic()
    r = await asyncio.to_thread(call)
    ev = {"type": "lookup", "id": new_id("lk"), "claimId": claim_id, "author": "librarian", "service": service, "query": query[:200],
          "url": r.get("url"), "fetched": [], "seconds": round(time.monotonic() - t0, 2), "purpose": purpose, "hits": []}
    if r.get("status") not in (200, 404):
        ev["error"] = str(r.get("error") or r.get("status"))[:160]
    if reply_id:
        ev["replyId"] = reply_id
    r["_event"] = ev
    return r


async def old_work(bus: PageBus, claim: dict, step: dict, ref: dict | None, *, tools: dict, asked: bool, reply_id: str | None = None,
                   log=print) -> dict | None:
    """A remembered work of before 1950 whose passage nothing local holds: its scan at the Internet
    Archive, by the creator and the year (and the title's words, the remembered one and the record's), else a page that
    OpenRouter's web search finds; the item taken by code when its title is the work's, else by two readers who must name
    the same one (LIBRARIAN_FULL_TEXT); downloaded only when code finds it out of copyright (corpus/public_domain.py),
    parsed in the sandbox, and searched for the passage with words in its own language (LIBRARIAN_TERMS). The citation
    comes back unappended, like confirm_step's, and gives `known` only as any does: verbatim, and both readers agreeing.
    Only inside a tapped job and under the consent to web research."""
    online, llm, second = tools.get("online"), tools.get("librarian_llm"), tools.get("verifier_llm")
    given = refs.clean(step.get("ref"))
    if online is None or llm is None or second is None or not given:
        return None
    f = refs.folded(ref) if ref else {"exists": False, "record": None}
    rec = f["record"] if f["exists"] else None
    year = given.get("year") or (rec or {}).get("year")
    if not isinstance(year, int) or year >= OLD_BEFORE:
        return None
    ok, why = await may_look_outside(bus, online, asked, component="web_research")
    if not ok:
        log(f"librarian: old work not looked for: {why}")
        return None
    surnames = sorted(family_names(given.get("authors") or (rec or {}).get("authors") or []))
    if not surnames:
        return None
    titles = [t for t in dict.fromkeys([given.get("title"), (rec or {}).get("title")]) if t]
    work = {"authors": given.get("authors") or (rec or {}).get("authors"), "title": given.get("title"), "year": year}

    # 1. the Internet Archive: the creator and the year, with the title's words while they find something
    queries = [f"creator:({surnames[0]}) AND year:({year}) AND title:({' '.join(title_words(t, 3))})" for t in titles if title_words(t, 3)]
    queries.append(f"creator:({surnames[0]}) AND year:({year})")
    items: list[dict] = []
    for q in queries:
        r = await _asked(bus, claim["id"], online, "archive", q, lambda q=q: online.egress.search("archive", q, 10), purpose="old work", reply_id=reply_id)
        if r is None:
            break
        hits = parse_archive(r["body"]) if r.get("status") == 200 and r.get("body") else []
        r["_event"]["hits"] = [{k: h.get(k) for k in ("source", "id", "title", "authors", "year")} for h in hits[:5]]
        await bus.append(r["_event"])
        items += [h for h in hits if h["id"] not in {i["id"] for i in items}
                  and same_author_year({"authors": surnames, "year": year}, {"authors": h["authors"], "year": h["year"]})]
        if items:
            break
    # the items whose title is the work's, by code (a work in two volumes has two: Plateau 1873), else the one two readers name
    chosen = [h for h in items if any(same_work({"title": t, "authors": surnames}, h) for t in titles)][:3]
    if not chosen and items:
        pick, _ = await same_work_reading(llm, second, work, [{"title": h["title"], "where": "Internet Archive"} for h in items[:6]],
                                          prompt=LIBRARIAN_FULL_TEXT, intro="Scans found at the Internet Archive", log=log)
        chosen = [h for h in items if pick and h["title"] == pick["title"]][:3]
    for item in chosen:
        r = await _asked(bus, claim["id"], online, "archive", item["id"], lambda item=item: online.egress.paper("archive", item["id"], "abstract"),
                         purpose="old work", reply_id=reply_id)
        if r is None:
            break
        await bus.append(r["_event"])
        meta = parse_archive_item(r["body"]) if r.get("status") == 200 and r.get("body") else None
        if not meta:
            continue
        free, licence = out_of_copyright(meta.get("year") or year, meta.get("copyright"))
        if not free:
            log(f"librarian: {item['id']}: {licence}")
            continue
        pid = await _download(bus, claim["id"], online, "archive", item["id"], record={**meta, "title": meta.get("title") or item["title"]},
                              licence=licence, language=meta.get("language"), files=meta.get("files"), reply_id=reply_id, log=log)
        c = await _passage(bus, llm, second, claim, step, pid, language_name(meta.get("language")), tools=tools, reply_id=reply_id, log=log) if pid else None
        if c:
            return c
    if chosen:
        return None             # the scans were there and did not say it: the web holds nothing better

    # 2. the web, through OpenRouter's search (metered by the proxy): only for a work code finds out of copyright by its year
    free, licence = out_of_copyright(year)
    if not free:
        log(f"librarian: not looked for on the web: {licence}")
        return None
    who = ", ".join(given.get("authors") or surnames)
    q = f"{who}, {titles[0]}, {year}: the full text, a scan or a transcription"
    if online.used.get(claim["id"], 0) >= online.max_lookups:
        return None
    online.used[claim["id"]] = online.used.get(claim["id"], 0) + 1
    t0 = time.monotonic()
    r = await llm.chat([{"role": "system", "content": "Find where the full text of the work below can be read or downloaded: a scan "
                         "in a digital library, or a transcription. Name the pages you found, one line each."},
                        {"role": "user", "content": q}], plugins=[{"id": "web", "max_results": 5}], reasoning={"enabled": False},
                       temperature=0.0, tag="librarian.web", cache=False)
    cites = r.get("citations") or []
    await bus.append({"type": "lookup", "id": new_id("lk"), "claimId": claim["id"], "author": "librarian", "service": "web search",
                      "query": q[:200], "fetched": [], "seconds": round(time.monotonic() - t0, 2), "purpose": "old work",
                      "hits": [{"title": c["title"], "url": c["url"]} for c in cites[:5]], **({"replyId": reply_id} if reply_id else {}),
                      **({"error": str(r.get("error"))[:160]} if r.get("content") is None else {})})
    if not cites:
        return None
    pick, _ = await same_work_reading(llm, second, work, [{"title": c["title"], "where": c["url"], "review": c["content"]} for c in cites],
                                      prompt=LIBRARIAN_FULL_TEXT, intro="Pages a web search found", log=log)
    page = next((c for c in cites if pick and c["title"] == pick["title"]), None)
    if page is None:
        return None
    pid = await _download(bus, claim["id"], online, "web", page["url"], record={"title": titles[0], "authors": given.get("authors") or surnames,
                          "year": year}, licence=licence, language=None, files=None, reply_id=reply_id, log=log)
    if not pid:
        return None
    return await _passage(bus, llm, second, claim, step, pid, None, tools=tools, reply_id=reply_id, log=log)


async def _download(bus: PageBus, claim_id: str, online: Online, source: str, ident: str, *, record: dict, licence: str, language,
                    files, reply_id: str | None, log=print) -> str | None:
    """An old work downloaded into the local index (corpus/fetch.add_public_domain), a `lookup` event saying so."""
    if online.used.get(claim_id, 0) >= online.max_lookups:
        return None
    online.used[claim_id] = online.used.get(claim_id, 0) + 1
    t0 = time.monotonic()
    added = {"board": bus.board, "page": bus.page, "claimId": claim_id, "query": ident[:200], "service": source}
    idx, why = await asyncio.to_thread(lambda: fetch.add_public_domain(source, ident, record=record, licence=licence, egress=online.egress,
                                                                       sandbox=online.sandbox_url, language=language, files=files, log=log, added=added))
    if not idx:
        log(f"librarian: {ident}: {why}")
    await bus.append({"type": "lookup", "id": new_id("lk"), "claimId": claim_id, "author": "librarian", "service": source, "query": ident[:200],
                      "fetched": [idx["id"]] if idx else [], "seconds": round(time.monotonic() - t0, 2), "purpose": "old work", "hits": [],
                      **({"replyId": reply_id} if reply_id else {}), **({} if idx else {"error": str(why)[:160]})})
    return idx["id"] if idx else None


async def _passage(bus: PageBus, llm, second, claim: dict, step: dict, pid: str, language: str | None, *, tools: dict,
                   reply_id: str | None, log=print) -> dict | None:
    """The step's passage in the downloaded work: searched with words in the work's language when it is not English."""
    terms = None
    if language and language != "English":
        r = await llm.chat([{"role": "system", "content": LIBRARIAN_TERMS.replace("LANGUAGE", language)},
                            {"role": "user", "content": f"The result: {step['text']}\n\nThe work: {step.get('source') or ''}"}],
                           reasoning={"enabled": False}, temperature=0.0, tag="librarian.terms", cache=False)
        d = extract_json(r.get("content") or "")
        words = [w for w in (d.get("words") if isinstance(d, dict) else None) or [] if isinstance(w, str) and w.strip()][:10]
        terms = " ".join(" ".join(w.split()) for w in words) or None
        log(f"librarian: {pid}: searched in {language} for: {terms}")
    return await confirm_step(bus, llm, claim, reply_id, step, online=None, second=second, tools=tools, papers=[pid], terms=terms, log=log)


async def _fetch_one(bus: PageBus, claim_id: str, pid: str, online: Online, *, reply_id: str | None, log=print) -> bool:
    """The one arXiv paper a checked reference names, fetched into the local index; a `lookup` event says so."""
    if online.used.get(claim_id, 0) >= online.max_lookups:
        return False
    online.used[claim_id] = online.used.get(claim_id, 0) + 1
    t0 = time.monotonic()
    added = {"by": "librarian", "board": bus.board, "page": bus.page, "claimId": claim_id, "query": pid, "service": "arxiv"}
    idx, why = await asyncio.to_thread(lambda: fetch.add(pid, egress=online.egress, sandbox=online.sandbox_url, log=log, added=added))
    if not idx:
        log(f"librarian: {pid}: {why}")
    await bus.append({"type": "lookup", "id": new_id("lk"), "claimId": claim_id, "author": "librarian", "service": "arxiv", "query": pid,
                      "fetched": [pid] if idx else [], "seconds": round(time.monotonic() - t0, 2), "purpose": "reference", "hits": [],
                      **({"replyId": reply_id} if reply_id else {}), **({} if idx else {"error": str(why)[:160]})})
    return bool(idx)
