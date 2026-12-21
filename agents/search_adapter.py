"""The search adapter (R-276): every search of a research task goes through it.

A model writes these queries, so two things hold here that code's own queries never needed. A query is checked before it
leaves, and its length is the only ground to refuse it: at most `max_query_chars` of config/egress.toml. And the model is told
what became of each: `refused` (nothing was sent: the reason, the limit, the length), `failed` (it was asked and did not
answer, or does not hold what was asked for) and `answered`, with the hits or with none. Only the last says anything about the
literature, so the task's record keeps the three apart.

    a = Adapter(egress, llm)
    await a.search("theorems", "Every sum-free set of integers …")     one of SERVICES
    await a.cites("arXiv:math/0404188", "citations")                   or "references"; a DOI, or a Zbl number
    tell(answer)      what the model reads          listing(a.record)      the task's record, as text

The services are asked through the egress gateway, and the web through the metering proxy as a model call whose whole prompt is
the query (R-165). Which of them may be asked is the consent's, at the gateway and the proxy; a refusal there is passed on."""

from __future__ import annotations

import asyncio
import json
import re
import time

from corpus.egress import limits
from corpus.sources import (PARSERS, parse_s2_links, parse_zbmath_links, plain_words)

# name → (the gateway's service, what it is, what a query to it is)
SERVICES = {
    "theorems": ("theoremsearch", "TheoremSearch", "one sentence that states the theorem; finds theorems of arXiv papers by what they say"),
    "arxiv": ("arxiv", "arXiv", "a few keywords; finds preprints"),
    "zbmath": ("zbmath", "zbMATH Open", "a few keywords, or a field such as au:, ti: or py:; finds published mathematics"),
    "crossref": ("crossref", "Crossref", "a few keywords of a title or a reference; finds published works and their DOIs"),
    "s2": ("s2", "Semantic Scholar", "a few keywords; finds papers"),
    "web": (None, "the web search", "a few words or a question; finds pages of the web"),
}
WAYS = {"references": "what it cites", "citations": "what cites it"}
ARXIV = re.compile(r"^(?:arxiv:)?((?:\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?)$", re.I)
DOI = re.compile(r"^(?:doi:|https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/\S{1,200})$", re.I)
ZBL = re.compile(r"^(?:zbl\s*)(\d{4}\.\d{5})$", re.I)
SHOWN = 1200               # characters of a hit's statement or extract the model is shown


class Adapter:
    def __init__(self, egress, llm=None, *, max_results: int = 5, usd_left=None, on_entry=None):
        """`usd_left()`: the task's dollars left, for the web search, which is a model call; `on_entry(entry)`: each line of the
        record as it is written."""
        self.egress, self.llm, self.max_results = egress, llm, max_results
        self.usd_left, self.on_entry = usd_left, on_entry
        self.limit = limits()["max_query_chars"]
        self.record: list[dict] = []
        self.usd = 0.0

    def services(self) -> dict[str, str]:
        return {k: f"{name}: {what}" for k, (_, name, what) in SERVICES.items() if k != "web" or self.llm is not None}

    def _done(self, service: str, query: str, t0: float, outcome: str, **more) -> dict:
        out = {"service": service, "query": query, "outcome": outcome, "hits": [], **more}
        entry = {**{k: v for k, v in out.items() if k != "hits"}, "found": len(out["hits"]), "seconds": round(time.monotonic() - t0, 2)}
        self.record.append(entry)
        if self.on_entry:
            self.on_entry(entry)
        return out

    def _not_answered(self, service: str, query: str, t0: float, r: dict, **more) -> dict:
        """The gateway's answer without an answer: refused when it sent nothing, with the reason it gives; else failed."""
        typed = {k: r[k] for k in ("reason", "component", "limit", "length") if r.get(k) is not None}
        reason = typed.pop("reason", None) or ("paused" if r.get("paused") else "capped" if r.get("capped") else None)
        error = str(r.get("error") or f"HTTP {r.get('status')}")[:400]
        if reason:
            return self._done(service, query, t0, "refused", reason=reason, error=error, **typed, **more)
        return self._done(service, query, t0, "failed", error=error, **more)

    async def search(self, service: str, query: str, n: int | None = None) -> dict:
        t0, query = time.monotonic(), " ".join(str(query or "").split())
        if service not in self.services():
            raise ValueError(f"the services are {', '.join(self.services())}")
        if len(query) > self.limit:
            return self._done(service, query, t0, "refused", reason="length", limit=self.limit, length=len(query),
                              error=f"the query has {len(query)} characters and at most {self.limit} are sent")
        if not query:
            return self._done(service, query, t0, "refused", reason="empty", error="the query is empty")
        if service == "web":
            return await self._web(query, t0, n or self.max_results)
        sent = query if service == "theorems" else plain_words(query)          # keywords travel without formulas (R-64)
        changed = {"sent": sent} if sent != query else {}
        if not sent:
            return self._done(service, query, t0, "refused", reason="empty", error="nothing of the query is left without its formulas: this "
                              "service takes words")
        name = SERVICES[service][0]
        r = await asyncio.to_thread(self.egress.search, name, sent, n or self.max_results)
        if service == "zbmath" and r.get("status") == 404:              # how it answers a search that finds nothing
            return self._done(service, query, t0, "answered", **changed)
        if r.get("status") != 200:
            return self._not_answered(service, query, t0, r, **changed)
        return self._read(service, query, t0, r["body"], PARSERS[name], **changed)

    def _read(self, service: str, query: str, t0: float, body: bytes, parse, **more) -> dict:
        try:
            json.loads(body) if service != "arxiv" else None
        except ValueError:                                    # an error page is no empty list
            return self._done(service, query, t0, "failed", error="the answer could not be read", **more)
        return self._done(service, query, t0, "answered", **{**more, "hits": parse(body)})

    async def _web(self, query: str, t0: float, n: int) -> dict:
        from server import consent
        if not consent.load().get("web_research"):
            consent.refused("web_research")
            no = consent.refusal("web_research")
            return self._done("web", query, t0, "refused", reason=no["reason"], component="web_research", error=no["error"])
        left = {"usd_left": self.usd_left()} if self.usd_left else {}
        r = await self.llm.chat([{"role": "user", "content": query}], plugins=[{"id": "web", "max_results": n}], reasoning={"enabled": False},
                                temperature=0.0, tag="research.web", cache=False, **left)
        self.usd += r.get("cost") or 0.0
        money = {"cost": r["cost"]} if r.get("cost") else {}
        if r.get("content") is None:
            return self._done("web", query, t0, "failed", error=str(r.get("error"))[:400], **money)
        hits = [{"source": "web", "title": c.get("title"), "url": c.get("url"), "extract": c.get("content")} for c in r.get("citations") or []]
        return self._done("web", query, t0, "answered", hits=hits, **money)

    async def cites(self, work: str, way: str, n: int = 25) -> dict:
        """The works that `work` cites (`references`) or that cite it (`citations`): at Semantic Scholar by its arXiv identifier or
        DOI, at zbMATH Open by its Zbl number."""
        if way not in WAYS:
            raise ValueError(f"which way: {', '.join(f'{k} ({v})' for k, v in WAYS.items())}")
        t0, work = time.monotonic(), str(work or "").strip()
        query = f"{way} of {work}"[:260]
        arxiv, doi, zbl = ARXIV.match(work), DOI.match(work), ZBL.match(work)
        if zbl:
            return await self._zbmath_links(zbl.group(1), way, n, query, t0)
        if not arxiv and not doi:
            return self._done("s2", query, t0, "refused", reason="identifier", error="a work is named by its arXiv identifier (arXiv:2401.12345), "
                              "its DOI (10.1112/…) or its Zbl number (Zbl 1191.11025)")
        ident = "arXiv:" + re.sub(r"v\d+$", "", arxiv.group(1)) if arxiv else "DOI:" + doi.group(1)
        r = await asyncio.to_thread(self.egress.paper, "s2", ident, way, n)
        if r.get("status") == 404:
            return self._done("s2", query, t0, "failed", error="Semantic Scholar has no work with that identifier")
        if r.get("status") != 200:
            return self._not_answered("s2", query, t0, r)
        hits = parse_s2_links(r["body"])
        if hits is None:
            return self._done("s2", query, t0, "failed", error=f"Semantic Scholar does not give the {way} of this work")
        return self._done("s2", query, t0, "answered", hits=hits)

    async def _zbmath_links(self, zbl: str, way: str, n: int, query: str, t0: float) -> dict:
        r = await asyncio.to_thread(self.egress.search, "zbmath", f"an:{zbl}", 1)
        if r.get("status") not in (200, 404):
            return self._not_answered("zbmath", query, t0, r)
        doc = parse_zbmath_links(r["body"]) if r["status"] == 200 else None
        if doc is None:
            return self._done("zbmath", query, t0, "failed", error="zbMATH Open has no work with that number")
        if way == "references":
            if not doc["references"]:                 # it lists them for some works only: that says nothing of what the work cites
                return self._done("zbmath", query, t0, "failed", error="zbMATH Open holds no list of references for this work")
            return self._done("zbmath", query, t0, "answered", hits=doc["references"][:n])
        r = await asyncio.to_thread(self.egress.search, "zbmath", f"rf:{doc['id']}", n)
        if r.get("status") == 404:
            return self._done("zbmath", query, t0, "answered")
        if r.get("status") != 200:
            return self._not_answered("zbmath", query, t0, r)
        return self._read("zbmath", query, t0, r["body"], PARSERS["zbmath"])


# What a refusal's reader can do about it, by its reason; a reason without a line here speaks for itself.
ADVICE = {"length": "Ask again with fewer words.", "empty": "Ask again in words.",
          "consent": "The Chair's conversation tells the mathematician; do not ask this service again.",
          "zone": "Do not ask this service again.", "paused": "Use another service, or ask again later.",
          "capped": "Use another service; this one is not asked again today."}


def _clip(text: object) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= SHOWN else s[:SHOWN] + " …"


def hit_line(h: dict) -> str:
    who = ", ".join(a for a in (h.get("authors") or [])[:4] if a)
    where = next((f"{k}{h[f]}" for k, f in (("arXiv:", "arxiv"), ("doi:", "doi"), ("", "url"), ("", "id")) if h.get(f)), "")
    head = ". ".join(str(x) for x in (who, h.get("title"), h.get("venue"), h.get("year"), where) if x)
    body = h.get("statement") or h.get("extract")
    return f"{head}" + (f"\n   {h['theorem'] + ': ' if h.get('theorem') else ''}{_clip(body)}" if body else "")


def tell(answer: dict) -> str:
    """The answer as the model reads it. A refusal says that nothing was sent, why, and what to do."""
    name = SERVICES[answer["service"]][1]
    if answer["outcome"] == "refused":
        return f"Refused, and nothing was sent to {name}: {answer['error']}. {ADVICE.get(answer['reason'], '')}".replace("..", ".").strip()
    if answer["outcome"] == "failed":
        return f"No answer from {name}: {answer['error']}. This says nothing about what exists.".replace("..", ".")
    sent = f" (sent without its formulas, as “{answer['sent']}”)" if answer.get("sent") else ""
    if not answer["hits"]:
        return f"{name} was asked “{answer['query']}”{sent} and found nothing."
    return f"{name}, “{answer['query']}”{sent}:\n" + "\n".join(f"{i}. {hit_line(h)}" for i, h in enumerate(answer["hits"], 1))


def listing(record: list[dict]) -> str:
    """The task's record of its searches: what was found, what was asked and found nothing, what did not answer, what was refused."""
    def line(e: dict) -> str:
        return (f"- {SERVICES[e['service']][1]}: “{e['query']}”" + (f", sent as “{e['sent']}”" if e.get("sent") else "")
                + (f": {e['found']}" if e["found"] else "") + (f": {e['error']}" if e.get("error") else ""))
    groups = [("Found something", [e for e in record if e["outcome"] == "answered" and e["found"]]),
              ("Found nothing", [e for e in record if e["outcome"] == "answered" and not e["found"]]),
              ("Did not answer", [e for e in record if e["outcome"] == "failed"]),
              ("Refused, not sent", [e for e in record if e["outcome"] == "refused"])]
    return "\n".join(f"{title}:\n" + "\n".join(map(line, es)) for title, es in groups if es)
