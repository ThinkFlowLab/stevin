"""Clients of the search services (search/vm/), wherever config/endpoints.toml puts them. Errors are values: a service that is down is an ordinary state,
and the Lemma retriever then works from this machine alone."""

from __future__ import annotations

from contextvars import ContextVar
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp

ROOT = Path(__file__).resolve().parent.parent

# Where a job's calls went (invariant 6): the job running in this task sets a callable
# (component, to, controlled), agents/driver.begin_told setting its `Told.went`, and every request that leaves is named
# in its told record. Unset (a script, a bench) nothing is recorded. search/ keeps no import of agents/.
WENT: ContextVar = ContextVar("search_went", default=None)

LABEL = {"loogle": "Loogle", "zbmath": "the zbMATH mirror", "leansearch": "LeanSearch"}
COMPONENT = {"loogle": "mathlib_search", "zbmath": "literature", "leansearch": "mathlib_search"}


def _went(name: str, cfg: dict) -> None:
    """One request to the service `name` about to go: named in the job's record, a label of its own per service (a bare
    "this machine" would merge with the kernel's entry, the record being keyed by its destination)."""
    hook = WENT.get()
    if hook is None:
        return
    where = cfg.get("machine") or urlsplit(str(cfg.get("url") or "")).netloc or str(cfg.get("url") or "")
    hook(COMPONENT[name], f"{LABEL[name]} on {where}", cfg.get("controlled") is True)


def config(name: str) -> dict:
    """The service's table; for a service outside without consent (invariant 6, server/consent.py) only `off`, the
    reason, so the call says why instead of going."""
    from server import consent
    from server.config import load_config
    table = (load_config(ROOT).get("search") or {}).get(name) or {}
    comp = COMPONENT.get(name, "mathlib_search")
    if table.get("url") and not consent.allowed(table, comp, consent.load()):
        return {"off": str(consent.Off(comp, "not allowed outside, and nothing on a machine you control is configured"))}
    return table


async def loogle(query: str, *, expect_rev: str | None, cfg: dict | None = None) -> dict:
    """{"hits": [{"name", "type", "module", "doc"}], …} or {"error": why}. Loogle takes full patterns, the page's formulas
    included: it is ours and nothing leaves machines the author controls. An index of another Mathlib revision is refused."""
    cfg = config("loogle") if cfg is None else cfg
    if not cfg.get("url"):
        return {"error": cfg.get("off") or "no Loogle configured"}
    _went("loogle", cfg)
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=float(cfg.get("timeout_s", 20)))) as s:
            async with s.get(cfg["url"].rstrip("/") + "/loogle", params={"q": query}) as r:
                d = await r.json(content_type=None)
    except Exception as e:  # noqa: BLE001
        return {"error": f"Loogle is not answering ({type(e).__name__})"}
    if not isinstance(d, dict):
        return {"error": "Loogle's answer could not be read"}
    if d.get("hits") is not None and expect_rev and d.get("mathlibRev") != expect_rev:
        return {"error": f"Loogle indexes Mathlib {str(d.get('mathlibRev'))[:8]}, the kernel here has {expect_rev[:8]}: deploy search/vm again"}
    return d


async def zbmath(*, au: str = "", ti: str = "", any_: str = "", py: str = "", n: int = 8, reviewed: bool = False, cfg: dict | None = None) -> dict:
    """The zbMATH Open mirror: {"hits": [record…], "licence"} or {"error": why}. Words that must occur among the
    authors, in the title, anywhere; a year or a range. No request leaves machines the author controls, so there is no rate to
    keep and no alphabet to fear; the live API through the egress gateway remains for when the mirror is down."""
    cfg = config("zbmath") if cfg is None else cfg
    if not cfg.get("url"):
        return {"error": cfg.get("off") or "no zbMATH mirror configured"}
    _went("zbmath", cfg)
    params = {k: v for k, v in (("au", au), ("ti", ti), ("any", any_), ("py", py), ("max", str(n)), ("reviewed", "1" if reviewed else "")) if v}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=float(cfg.get("timeout_s", 20)))) as s:
            async with s.get(cfg["url"].rstrip("/") + "/search", params=params) as r:
                d = await r.json(content_type=None)
    except Exception as e:  # noqa: BLE001
        return {"error": f"the zbMATH mirror is not answering ({type(e).__name__})"}
    return d if isinstance(d, dict) else {"error": "the mirror's answer could not be read"}


async def zbmath_record(zbl: str, *, cfg: dict | None = None) -> dict:
    """One record of the zbMATH Open mirror by its Zbl number: {"record"…} or {"error": why} (a remembered
    reference that names one)."""
    cfg = config("zbmath") if cfg is None else cfg
    if not cfg.get("url"):
        return {"error": cfg.get("off") or "no zbMATH mirror configured"}
    _went("zbmath", cfg)
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=float(cfg.get("timeout_s", 20)))) as s:
            async with s.get(cfg["url"].rstrip("/") + "/record", params={"zbl": zbl}) as r:
                d = await r.json(content_type=None)
    except Exception as e:  # noqa: BLE001
        return {"error": f"the zbMATH mirror is not answering ({type(e).__name__})"}
    return d if isinstance(d, dict) else {"error": "the mirror's answer could not be read"}


async def leansearch(query: str, *, expect_rev: str | None, k: int = 8, cfg: dict | None = None) -> dict:
    """The self-hosted LeanSearch: Mathlib declarations by an English sentence ({"hits": [{"name", "kind",
    "module", "sig", "informal_name", "informal_description", "source", "score"}]} or {"error": why}). The claim's own words
    may go there: it is ours. An index of another Mathlib revision is refused, as for Loogle. With `via = "egress"` it is the
    public leansearch.net instead (`public_leansearch`)."""
    cfg = config("leansearch") if cfg is None else cfg
    if not cfg.get("url"):
        return {"error": cfg.get("off") or "no LeanSearch configured"}
    if cfg.get("via") == "egress":
        return await public_leansearch(query, k=k)
    _went("leansearch", cfg)
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=float(cfg.get("timeout_s", 20)))) as s:
            async with s.get(cfg["url"].rstrip("/") + "/search", params={"q": query[:1200], "k": str(k)}) as r:
                d = await r.json(content_type=None)
    except Exception as e:  # noqa: BLE001
        return {"error": f"LeanSearch is not answering ({type(e).__name__})"}
    if not isinstance(d, dict):
        return {"error": "LeanSearch's answer could not be read"}
    if d.get("hits") is not None and expect_rev and d.get("mathlibRev") != expect_rev:
        return {"error": f"LeanSearch indexes Mathlib {str(d.get('mathlibRev'))[:8]}, the kernel here has {expect_rev[:8]}: deploy search/vm again"}
    return d


def public_hits(answer) -> list[dict]:
    """leansearch.net's answer ([[{"result": {...}, "distance"}]], one list per query) in the form of our own service's."""
    rows = answer[0] if isinstance(answer, list) and answer and isinstance(answer[0], list) else []
    hits = []
    for row in rows:
        r = (row or {}).get("result") or {}
        name = r.get("name")
        if not name:
            continue
        hits.append({"name": ".".join(name) if isinstance(name, list) else str(name), "kind": r.get("kind"),
                     "module": ".".join(r["module_name"]) if isinstance(r.get("module_name"), list) else r.get("module_name"),
                     "sig": r.get("signature"), "informal_name": r.get("informal_name"),
                     "informal_description": r.get("informal_description"),
                     "score": round(1 - float(row.get("distance") or 0), 4)})
    return hits


async def public_leansearch(query: str, *, k: int = 8) -> dict:
    """LeanSearch on the internet through the egress gateway: keywords of the query only, the
    formulas left here (corpus/sources.keywords), at the gateway's pace. Its Mathlib is not the pinned one; the callers keep
    a hit only when the index here has the name. `asked` is what left this machine."""
    import asyncio
    import json
    from corpus.egress import Egress
    from corpus.sources import keywords
    asked = keywords(query)
    if not asked:
        return {"error": "nothing in the query that may leave this machine (formulas stay)", "asked": ""}
    if (hook := WENT.get()) is not None:
        hook("mathlib_search", "the egress gateway: leansearch", False)
    r = await asyncio.to_thread(Egress().get, "/search", {"service": "leansearch", "q": asked, "max": str(min(k, 10))}, 60)
    if r.get("status") != 200:
        return {"error": f"LeanSearch on the internet: {r.get('error') or r.get('status')}", "asked": asked}
    try:
        return {"hits": public_hits(json.loads(r["body"])), "asked": asked, "public": True}
    except ValueError:
        return {"error": "LeanSearch's answer could not be read", "asked": asked}
