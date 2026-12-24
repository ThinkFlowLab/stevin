"""A program as a client of the workspace: the routes of the fourth class of writer (R-259 to R-261,
doc/spec/6-runtime/programs.md).

Beside the mathematician's page, the page drivers and the server itself, another program may work on a page: an MCP
server, a script, another system's agent. It is told apart from all three:

- it comes from this machine and carries a token of its own (`.run/external.token`, `server/bearer.py`), which opens
  these routes and nothing else: not the agents' socket, not the drivers' routes;
- it writes only the event types `server/schema.py` declares for `external` (a `text`, a `request`, an `adopt`), and
  each of them says so: `via: "external"` and the program's name in `client`, which `store.validate` requires and the
  WebSocket handler refuses from any socket. The row on a program's text is the server's own event, as the row on the
  Chair's ask is, with `proposedBy: "external"` and the same `client`;
- it never writes what a mark is computed from (a statement, a signature, a certificate, a citation), and no route here
  lifts a hold or changes consent, the daily limit or the storage budget. A proof it has is offered (`offer_proof`): the
  server asks the kernel for the certificate check and writes the certificate from the kernel's answer (R-262). What it does is not an action of the
  mathematician: it moves no checkpoint of the hold on unseen spending.

Board and page names from a program start with a letter or a digit, so that a mistyped argument (`--help`) names
nothing, and every route but the one that makes a page answers 404 for a page that does not exist: reading never
makes one.

Consent to MCP (`server/consent.py`, R-263) is decided here, at the door, for every program, read again at every
request: with the component off every route refuses; a board the mathematician has not opened to programs (ticked, or
"All boards") is answered exactly as a board that does not exist, so that nothing says which boards there are; the list
holds the open boards alone; a page on a board there is not yet needs "New boards", and that board is ticked from its
creation. A job a program started runs on when its board is closed; the program only reads nothing of it any more.

    GET  /api/external/status                                  version, kernel, consent (what MCP opens), money, hold
    GET  /api/external/mathlib?q=&mode=&k=                     the pinned Mathlib by name, words, pattern or meaning
    GET  /api/external/boards                                  the boards open to programs
    GET  /api/external/boards/{board}                          a board's pages
    POST /api/external/boards/{board}/pages                    a new page
    GET  /api/external/pages/{board}/{page}                    the rows as records
    GET  /api/external/pages/{board}/{page}/rows/{row}         one row in full
    POST /api/external/pages/{board}/{page}/rows               {kind, text, defines?, fixes?, about?}: a typed row
    POST /api/external/pages/{board}/{page}/rows/{row}/requests   {verb}: a job, at once
    POST /api/external/pages/{board}/{page}/rows/{row}/adopt   {reply, item}: a step or an idea becomes a row
    POST /api/external/pages/{board}/{page}/rows/{row}/proofs  {lean}: a proof offered for the signed statement (R-262)
    POST /api/external/pages/{board}/{page}/jobs/{job}/stop    the job is stopped
    GET  /api/external/pages/{board}/{page}/changes?since=&wait=   what happened since a point of the record
    GET  /api/external/pages/{board}/{page}/claims.md          the claims, readable
    GET  /api/external/pages/{board}/{page}/archive            the archive (R-20), as the page's Export gives it
    GET  /api/external/pages/{board}/{page}/report.zip         the quick report, as the page gives it

`{row}` is a row's identifier on its page (c3, d1) or its claim id. A row is returned as a record (`record`): its stable
identifier `stevin:<board>/<page>/<ref>`, what it says, its marks as the fold computed them, and `seq`, the point of the
record it was read at.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import time

from aiohttp import web

from agents.kernel_client import KernelClient
from server import app as srv
from server import bearer, consent, history, spending
from server import origin as page_origin
from server.paths import inside
from server import review as page_review
from server.archive import claims_markdown, sha16
from server.marks import certificate_accepted, lane_of, provable, worked
from server.plans import STEP_REF
from server.schema import external_refusal
from server.store import NAME_MAX, PageStore, program_name, validate

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")     # a board or a page a program names: never an option
CLIENT_HEADER = "X-Stevin-Client"
ROW_KINDS = ("claim", "definition", "assumption", "question", "note")
# the verbs a program asks for, by the name it uses and the verb of the page's own tap
VERBS = {"formalise": "formalise", "prove": "prove", "ideas": "ideas", "literature": "literature", "attack": "attack",
         "test": "test examples", "compute": "compute"}
WAIT_MAX_S = 10.0             # a read of the changes waits this long at most: a program's call has a clock of its own
WAIT_STEP_S = 0.2
CHANGES_MAX = 200             # events in one answer; the rest by asking again from `seq`
OFFER_CHARS = 1_000_000       # a proof a program offers, at most
OFFER_POLL_S = 1.0            # how often a running check looks for a Stop on the page
SOLUTION_CHARS = 400_000      # a certificate's proof in a row's record, cut beyond this; the archive has it whole


def valid_name(s: object) -> bool:
    return isinstance(s, str) and bool(NAME.match(s))


def _id(prefix: str) -> str:
    return f"{prefix}-{int(time.time() * 1000)}-{secrets.token_hex(6)}"


def _bad(reason: str, status: int = 400, **more) -> web.Response:
    return web.json_response({"error": reason, **more}, status=status)


def allowed(request: web.Request) -> bool:
    """A program that is a client: from this machine, with the token of its class."""
    return srv.loopback_peer(request) and page_origin.driver_token_ok(request.headers.get("Authorization"),
                                                                     request.app.get("external_token"))


def no_board(board: str) -> str:
    """What a program is told of a board it may not reach, the same whether the board exists or not."""
    return (f"no board {board} is open to programs: the mathematician ticks the boards a program may use in Stevin's "
            "settings (the gear, Services, MCP)")


def route(*, page: bool = True, exists: bool = True):
    """A handler of a program's route: refused without the token or the program's name, and with consent to MCP off;
    with `page`, the board and the page are named as a program may name them, the board is one open to programs and,
    with `exists`, the page is one of the board's. The handler gets the request and the program's name."""
    def wrap(handler):
        async def checked(request: web.Request) -> web.StreamResponse:
            if not allowed(request):
                return _bad("a program's routes take this machine's programs only, with the token in .run/external.token", 403)
            client = request.headers.get(CLIENT_HEADER, "")
            if not program_name(client, request.app["instance"].get("author")):
                return _bad(f"name the program in {CLIENT_HEADER}: lowercase letters, digits, . _ -, at most 40, and not the name of "
                            "an agent, of the server or of the mathematician (R-259)")
            acc = consent.access()
            if not acc["on"]:
                return _bad(consent.MCP_OFF, 403, consent={"mcp": False})
            board, name = request.match_info.get("board"), request.match_info.get("page")
            if board is not None and not valid_name(board):
                return _bad("a board's name starts with a letter or a digit, then letters, digits, . _ -, at most 64")
            if name is not None and not valid_name(name):
                return _bad("a page's name starts with a letter or a digit, then letters, digits, . _ -, at most 64")
            pages = request.app["pages"]
            if board is not None and exists and not consent.available(acc, board):
                return _bad(no_board(board), 404)
            if board is not None and page and exists and not inside(pages.root, board).is_dir():
                return _bad(no_board(board), 404)
            if name is not None and exists and name not in pages.page_names(board):
                return _bad(f"no page {name} on board {board}", 404)
            return await handler(request, client)
        return checked
    return wrap


async def _body(request: web.Request) -> dict | web.Response:
    if not request.can_read_body:
        return {}
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        return _bad("the body is not JSON")
    return body if isinstance(body, dict) else _bad("the body is an object")


def store_of(request: web.Request) -> PageStore:
    return request.app["pages"].store(request.match_info["board"], request.match_info["page"])


def row_of(state: dict, key: str) -> dict | None:
    """A row by its identifier on the page (c3) or its claim id."""
    return next((c for c in state["claims"] if key in (c.get("ref"), c["id"])), None)


def takes(c: dict, verb: str) -> bool:
    """Whether a row takes a verb from a program: what the agents work on it (server/marks.worked), and nothing on a
    note, which steers the agents and is offered no verb on the page either."""
    return c.get("kind") != "note" and worked(c, verb)


# ---- a row as a record -------------------------------------------------------------------------------------------------

def record_id(board: str, page: str, ref: str) -> str:
    return f"stevin:{board}/{page}/{ref}"


def written_by(c: dict) -> str:
    """Whose words a row is: a program's (`program:<name>`), an agent's, or the mathematician's own ink."""
    if c.get("proposedBy") == "external":
        return f"program:{c.get('client') or '?'}"
    return c.get("proposedBy") or "mathematician"


def record(c: dict, seq: int, address: str = "") -> dict:
    """A row as a record another system can cite: what it says, the marks the fold computed, who signed, what runs and
    what failed, and the point of the record it was read at. Pure."""
    r = c.get("record") or {}
    st, sig = r.get("statement") or {}, r.get("signature") or {}
    signed = bool(st) and c.get("signedStatementId") == st.get("id")
    fault = r.get("fault")
    return {"id": record_id(c["board"], c["page"], c["ref"]), "type": "stevin.row", "board": c["board"], "page": c["page"],
            "ref": c["ref"], "claimId": c["id"], "kind": c.get("kind") or "claim", "text": c.get("prose") or "",
            "marks": list(c.get("marks") or []), "smallPrint": c.get("smallPrint") or "", "complete": bool(c.get("complete")),
            "writtenBy": written_by(c),
            "statement": ({"id": st.get("id"), "theorem": st.get("theorem"), "lean": st.get("lean"), "readback": st.get("readback"),
                           "signed": signed} if st else None),
            "signer": sig.get("signer") if signed else None,
            "verbs": [name for name, v in VERBS.items() if takes(c, v)],
            "running": [{"lane": n.get("lane"), "agent": n.get("agent"), "text": n.get("text")} for n in r.get("notes") or []],
            "failed": ({k: fault.get(k) for k in ("lane", "agent", "text", "error") if fault.get(k) is not None} if fault else None),
            "seq": seq, **({"url": address} if address else {})}


PUBLIC_URL = re.compile(r"^https://[^/@\s]+/\S*$")     # a package's or a checker's origin anyone can fetch


def program_env(env: object) -> object:
    """The environment that graded a certificate, as a program reads it: every part a re-check compares, without an
    origin that is no public URL (a checker's checkout cloned from a path on this machine, or a URL with credentials).
    The record keeps it whole (invariant 5); the machine that checked is never in a program's view."""
    if not isinstance(env, dict):
        return env

    def origin(d: object) -> object:
        if isinstance(d, dict) and isinstance(d.get("url"), str) and not PUBLIC_URL.match(d["url"]):
            return {k: v for k, v in d.items() if k != "url"}
        return d
    out = dict(env)
    for part in ("tools", "packages"):
        if isinstance(env.get(part), dict):
            out[part] = {k: origin(v) for k, v in env[part].items()}
    return out


def certificate_of(c: dict, events: list[dict]) -> dict | None:
    """The certificate a row's record names, from the log: the kernel's verdict step by step, the axioms (null when
    the check listed none, as for an offered proof), the proof's hash and the environment that graded it, without the
    machine that checked (`program_env`). `accepted` is derived from the steps again, never read from the event."""
    cid = ((c.get("record") or {}).get("certificate") or {}).get("id")
    ce = next((e for e in events if e.get("type") == "certificate" and e.get("id") == cid), None) if cid else None
    if ce is None:
        return None
    sol = ce.get("solution") or ""
    return {"id": ce["id"], "statementId": ce.get("statementId"), "accepted": certificate_accepted(ce),
            "steps": [{"name": s.get("name"), "ok": s.get("ok")} for s in ce.get("steps") or []],
            "axioms": ce.get("axioms"), "seconds": ce.get("seconds"), "env": program_env(ce.get("env")),
            "solutionSha": ce.get("solutionSha") or (sha16(sol) if sol else None), "solutionChars": len(sol),
            "solution": sol[:SOLUTION_CHARS], **({"offeredBy": ce["client"]} if ce.get("client") else {}),
            "ts": ce.get("ts")}


def full(c: dict, store: PageStore, address: str = "") -> dict:
    """One row in full: its record, and behind it the statement, the signature, the answers, the evidence, the
    certificate with its environment, the citations, its jobs and what they cost."""
    r = c.get("record") or {}
    st = r.get("statement") or {}
    jobs = [{"id": q["id"], "verb": q.get("verb"), "by": q.get("author"), "t0": q.get("t0"), "ended": bool(q.get("ended")),
             **({"stops": q.get("cancels")} if q.get("stop") else {})} for q in r.get("requests") or []]
    return {**record(c, store.seq, address),
            "statementFull": ({k: st.get(k) for k in ("id", "name", "theorem", "lean", "readback", "gaps", "audit", "model") if st.get(k) is not None}
                              if st else None),
            "gap": (r.get("gap") or {}).get("text"),
            "signature": ({k: (r.get("signature") or {}).get(k) for k in ("id", "statementId", "signer", "ts")} if r.get("signature") else None),
            "search": ({k: r["search"].get(k) for k in ("status", "note", "turn", "maxTurns", "cost")} if r.get("search") else None),
            "certificate": certificate_of(c, store.events), "breakdown": (r.get("breakdown") or {}).get("text"),
            "answers": r.get("answers") or list((r.get("replies") or {}).values()),
            "evidence": store.evidence(c["id"]), "citations": r.get("citations") or [],
            "jobs": jobs, "costs": {"spent": r.get("spent"), "jobs": r.get("told") or []}}


def summary(ev: dict, refs: dict[str, str]) -> dict:
    """One event of the record in a few words, for a reader of the changes: never its ink, a prompt or a program."""
    keep = {"request": ("verb", "stop", "cancels"), "progress": ("agent", "lane", "text", "done"), "search": ("status", "note"),
            "statement": ("name", "theorem"), "signature": ("signer", "statementId"), "certificate": ("statementId",),
            "reply": ("mode", "outcome", "short"), "evidence": ("purpose", "status", "text"), "gap": ("text",),
            "cancel": ("lane", "requestIds"), "claim": ("kind", "prose"), "told": ("lane", "verb", "status", "cost", "seconds"),
            "adopt": ("replyId", "item"), "citation": ("verified", "polarity"), "breakdown": ("certificateId",),
            "offer": ("statementId", "sha"), "text": ("source",), "typeset": ("source",)}
    out = {"seq": ev.get("seq"), "ts": ev.get("ts"), "type": ev.get("type"), "id": ev.get("id"), "author": ev.get("author")}
    cid = ev["id"] if ev.get("type") == "claim" else ev.get("claimId")
    if cid in refs:
        out["ref"] = refs[cid]
    if ev.get("via") == "external":
        out["client"] = ev.get("client")
    for k in keep.get(ev.get("type"), ()):
        if ev.get(k) is not None:
            out[k] = ev[k][:300] if isinstance(ev[k], str) else ev[k]
    if ev.get("type") == "certificate":
        out["accepted"] = certificate_accepted(ev)
    return out


def changes(store: PageStore, since: int, address: str = "") -> dict:
    """What the record holds after `since`: its events in a few words (ink and the eraser's work, the page's clocks and the
    agents' kept outputs left out; typed text, laid out as glyphs or typeset, as its source), and the record of every row one of them touched. `seq` is where to ask from next."""
    state = store.state()
    refs = {c["id"]: c["ref"] for c in state["claims"]}
    news = [e for e in history.visible(store.events, history.MAIN) if int(e.get("seq") or 0) > since
            and e.get("type") not in ("stroke", "erase", "restore", "move", "recolour", "mask", "view", "timing", "output", "lasso", "order")]
    more = len(news) > CHANGES_MAX
    news = news[:CHANGES_MAX]
    upto = int(news[-1]["seq"]) if more else store.seq
    touched = {e["id"] if e.get("type") == "claim" else e.get("claimId") for e in news}
    return {"board": store.board, "page": store.page, "since": since, "seq": upto, "more": more,
            "events": [summary(e, refs) for e in news],
            "rows": [record(c, store.seq, address) for c in state["claims"] if c["id"] in touched]}


# ---- the routes --------------------------------------------------------------------------------------------------------

def address_of(request: web.Request) -> str:
    """The page's address for a browser on this machine."""
    return f"{request.scheme}://{request.host}/?board={request.match_info['board']}&page={request.match_info['page']}"


@route(page=False)
async def status(request: web.Request, client: str) -> web.Response:
    """What a program is told before it starts work: the version, the kernel and its Mathlib, what consent turns off,
    what was spent against the daily limit, and a hold. Read-only."""
    app = request.app
    info = await srv.kernel_info(await srv.current_kernel(app))
    off = consent.off_states(app["config"])
    hold = await app["spend_proxy"].hold() or {}
    spent = await srv.budget(app)
    acc = consent.access()
    open_now = [b["board"] for b in srv.board_list(app["pages"].root) if consent.available(acc, b["board"])]
    return web.json_response({
        "commit": app.get("commit"),
        "kernel": ({"available": True, **{k: info.get(k) for k in ("toolchain", "mathlib_rev")}} if info
                   else {"available": False}),
        # what the mathematician has opened to programs, naming no board: the calling model tells the person what to tick
        "consent": {"off": off, "verbsOff": consent.verbs_off(off),
                    "mcp": {"on": True, "allBoards": acc["allBoards"], "newBoards": acc["newBoards"], "boardsOpen": len(open_now),
                            "where": "the gear's Services tab in Stevin, section MCP"}},
        # this installation's agents against its daily limit, as the metering proxy counts them (the strip's numbers)
        "money": {"dailyUsd": spent.get("budget_usd", spending.load().get("daily_usd")), "spentTodayUsd": spent.get("spent_usd"),
                  "calls": spent.get("calls"), "leftBeforeHoldUsd": hold.get("left_before_hold")},
        "hold": hold.get("held"), "storage": app["storage"].report()})


MATHLIB_MODES = ("name", "words", "pattern", "meaning")


@route(page=False)
async def mathlib(request: web.Request, client: str) -> web.Response:
    """Declarations of the pinned Mathlib, as the agents' own search finds them (agents/lean_tools `lean.find`): by an
    exact name and those nearest to it, by words (the index of the pinned Mathlib), by a type pattern (Loogle), by
    meaning (LeanSearch). Every hit is one the index holds, so it exists in the Mathlib the kernel uses; a service
    that is off by consent or not answering is said in `notes`, never worked around by going elsewhere."""
    from kernel import mathlib_index as mi
    from search import client as services
    q, mode = request.query.get("q", "").strip(), request.query.get("mode", "words")
    try:
        k = min(max(int(request.query.get("k", "8")), 1), 30)
    except ValueError:
        return _bad("k is a number of hits, 1 to 30")
    if not q or len(q) > 1200 or mode not in MATHLIB_MODES:
        return _bad(f"q is the query, at most 1200 characters, and mode one of {', '.join(MATHLIB_MODES)}")
    rev = mi.status().get("rev")
    found: dict[str, tuple[str, dict]] = {}
    notes: list[str] = []
    if not mi.available():
        notes.append("the Mathlib index is not on this machine (./stevinctl retriever build): no hit can be checked against the pinned Mathlib")
    elif mode == "name":
        for d in ([mi.get(q)] if mi.get(q) else []) + mi.near(q, k=k):
            found.setdefault(d["name"], ("index", d))
    elif mode == "words":
        for d in mi.by_title(q) + mi.search(q, k=k):
            found.setdefault(d["name"], ("index", d))
    else:
        service, label = (services.loogle, "Loogle") if mode == "pattern" else (services.leansearch, "LeanSearch")
        ans = await (service(q, expect_rev=rev) if mode == "pattern" else service(q, expect_rev=rev, k=k))
        if ans.get("error"):
            notes.append(f"{label}: {ans['error']}")
        for h in ans.get("hits") or []:
            d = mi.get(str(h.get("name") or ""))
            if d:
                found.setdefault(d["name"], (label.lower(), d))
    hits = [{"name": n, "kind": d.get("kind"), "module": d.get("module"), "statement": (d.get("statement") or "")[:1500],
             "doc": (d.get("doc") or "")[:600], "source": src} for n, (src, d) in list(found.items())[:k]]
    return web.json_response({"mode": mode, "query": q, "mathlibRev": rev, "hits": hits, "notes": notes})


@route(page=False)
async def boards(request: web.Request, client: str) -> web.Response:
    """The boards open to programs, newest change first; never the archived ones."""
    acc = consent.access()
    return web.json_response({"boards": [b for b in srv.board_list(request.app["pages"].root) if consent.available(acc, b["board"])]})


@route()
async def board(request: web.Request, client: str) -> web.Response:
    return await srv.board_pages(request)


@route(exists=False)
async def new_page(request: web.Request, client: str) -> web.Response:
    """A new page of a board, the next free number; the board is made by its first page. A tutor page is the
    mathematician's to open. A board open to programs takes a page; a board there is not yet is made only with "New
    boards" and is ticked from its creation, else the program could not use what it made. A board there is that is not
    open is refused as one that is not there, unless "New boards" is on: then the name is said to be taken (R-263)."""
    body = await _body(request)
    if isinstance(body, web.Response):
        return body
    if body.get("kind") is not None or body.get("via") is not None:
        return _bad("a tutor page is opened by the mathematician")
    board = request.match_info["board"]
    acc = consent.access()                      # read again after the body: nothing is awaited from here to the write
    made_board = False
    if not consent.available(acc, board):
        if not acc["newBoards"]:
            return _bad(no_board(board) + "; a program makes a new board only with New boards ticked there", 404)
        if inside(request.app["pages"].root, board).exists():
            return _bad(f"a new board cannot be named {board}: choose another name", 409)
        made_board = True
    resp = await srv.new_page(request)
    if resp.status != 201:
        return resp
    if made_board:
        consent.save({}, who=f"made by the program {client}", mcp={"tick": board})
    made = json.loads(resp.body)
    srv.log.info("%s/%s made by the program %s", made["board"], made["page"], client)
    return web.json_response({**made, "url": f"{request.scheme}://{request.host}/?board={made['board']}&page={made['page']}"}, status=201)


@route()
async def page(request: web.Request, client: str) -> web.Response:
    """The page's rows as records, in the page's order."""
    store = store_of(request)
    state = store.state()
    return web.json_response({"board": store.board, "page": store.page, "seq": store.seq, "url": address_of(request),
                              "kind": state["page"]["kind"],
                              "rows": [record(c, store.seq, address_of(request)) for c in state["claims"]]})


@route()
async def row(request: web.Request, client: str) -> web.Response:
    store = store_of(request)
    c = row_of(store.state(), request.match_info["row"])
    if c is None:
        return _bad(f"no row {request.match_info['row']} on this page", 404)
    return web.json_response(full(c, store, address_of(request)))


async def _written(request: web.Request, store: PageStore, ev: dict, own: list[dict]) -> list[int] | web.Response:
    """A program's event and the server's own events of it, logged, sent to the page's sockets, the margin pushed:
    [the event's seq, its own events' seqs], or the refusal."""
    why = external_refusal(ev["type"]) or validate(ev) or next((w for w in map(validate, own) if w), None)
    if why:
        return _bad(why)
    app, pages = request.app, request.app["pages"]
    seqs = [store.append(ev)] + [store.append(mine) for mine in own]
    srv.log.info("%s/%s seq %d %s %s by the program %s", store.board, store.page, seqs[0], ev["type"], ev["id"], ev["client"])
    for e, seq in zip([ev] + own, seqs):
        await srv.broadcast(pages, store.board, store.page, dict(e, seq=seq), branch=history.MAIN)
    await srv.push_margin(app, store)
    return seqs


def _base(store: PageStore, client: str) -> dict:
    return {"board": store.board, "page": store.page, "author": client, "t0": int(time.time() * 1000), "via": "external", "client": client}


def row_names(kind: str, body: dict, state: dict) -> dict | str:
    """What a typed row names besides its text, each its kind's alone, as the Chair's own write takes it (agents/chair.py):
    a definition's `defines`, the name of the notion it defines (its Lean name comes from it, R-155); an assumption's
    `fixes`, the objects it fixes as written, whose names its binders take (agents/assumptions.fixes_of); a note's
    `about`, the rows of this page it steers the agents on, by identifier (c1), or a step of a row's answer (c1.3). A
    name too long is refused, never cut (R-111). The fields as the row takes them, or why not."""
    out: dict = {}
    d, f, a = body.get("defines"), body.get("fixes"), body.get("about")
    if d is not None:
        if kind != "definition" or not isinstance(d, str) or not d.strip() or len(" ".join(d.split())) > NAME_MAX["defines"]:
            return (f"defines is a definition's: the name of the notion it defines, as written, a string of at most "
                    f"{NAME_MAX['defines']} characters")
        out["defines"] = " ".join(d.split())
    if f is not None:
        if kind != "assumption" or not isinstance(f, list) or not all(isinstance(x, str) and x.strip() and len(" ".join(x.split())) <= NAME_MAX["fixes"]
                                                                        for x in f):
            return (f"fixes is an assumption's: a list of the objects it fixes, as written (\"n\", \"G\"), each a string of at most "
                    f"{NAME_MAX['fixes']} characters")
        if f:
            out["fixes"] = [" ".join(x.split()) for x in f]
    if a is not None:
        if kind != "note" or not isinstance(a, list) or not all(isinstance(x, str) for x in a):
            return "about is a note's: a list of the rows of this page it is about, by identifier (\"c1\"), or a step of a row's answer (\"c1.3\")"
        refs = list(dict.fromkeys(x.strip() for x in a))
        rows = {c.get("ref") for c in state["claims"]}
        missing = [r for r in refs if (m.group("row") if (m := STEP_REF.match(r)) else r) not in rows]
        if missing:
            return f"about names rows of this page: {', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not on it"
        if refs:
            out["about"] = refs
    return out


@route()
async def write_row(request: web.Request, client: str) -> web.Response:
    """A claim, a definition, an assumption, a question or a note: the server writes the row, with nothing placed on the
    sheet, as it does for the Chair's ask (R-104); no model reads anything."""
    body = await _body(request)
    if isinstance(body, web.Response):
        return body
    kind, text = body.get("kind"), body.get("text")
    if kind not in ROW_KINDS:
        return _bad(f"a row's kind is one of {', '.join(ROW_KINDS)}")
    if not isinstance(text, str) or not text.strip():
        return _bad("a row needs its text")
    store = store_of(request)
    state = store.state()
    if (state.get("pending") or {}).get("review"):
        return _bad("a review is open on this page: it is read-only until the mathematician accepts or cancels it", 409)
    extra = row_names(kind, body, state)
    if isinstance(extra, str):
        return _bad(extra)
    placed = srv.chair_ask(store, {"type": "text", "id": _id("tx"), **_base(store, client), "source": text.strip(), "rowKind": kind, **extra})
    if isinstance(placed, str):
        return _bad(placed.replace("an ask needs its question", "a row needs its text"))
    ev = placed
    state = store.state()
    claim = srv.asked_row(ev, state)
    claim.pop("chairId", None)
    taken = {c["short"] for c in state["claims"]}
    claim.update(proposedBy="external", client=client,
                 short=next(s for s in [f"ext-{kind}"] + [f"ext-{kind}-{i}" for i in range(2, 9999)] if s not in taken))
    got = await _written(request, store, ev, [claim])
    if isinstance(got, web.Response):
        return got
    if kind == "question":                   # a question is answered unasked, as on the page
        await srv.ensure_driver(request.app, store.board, store.page, int(store.events[-1].get("ts") or 0))
    c = row_of(store.state(), claim["id"])
    return web.json_response({"row": record(c, store.seq, address_of(request)), "seq": store.seq}, status=201)


@route()
async def request_verb(request: web.Request, client: str) -> web.Response:
    """A verb on a row. Answers at once with the job, which is the request's own event; the page's driver works it as it
    works a tap, and is started when none runs. Refused, never held back, when the row does not take the verb, consent
    turns it off, a hold is on, a review holds it, its lane is at work on the row already, or Prove is asked before the
    statement is signed (invariant 3)."""
    body = await _body(request)
    if isinstance(body, web.Response):
        return body
    verb = VERBS.get(body.get("verb"))
    if verb is None:
        return _bad(f"a verb is one of {', '.join(VERBS)}")
    app, store = request.app, store_of(request)
    # the hold is asked first: from the read of the page to the write of the request nothing is awaited, so the request
    # is decided on the page as it stands when it is written (invariant 9)
    held = (await app["spend_proxy"].hold() or {}).get("held")
    if held:
        return _bad("a hold is on: the mathematician lifts it on the page", 409, hold=held)
    state = store.state()
    c = row_of(state, request.match_info["row"])
    if c is None:
        return _bad(f"no row {request.match_info['row']} on this page", 404)
    rec = record(c, store.seq)
    if not takes(c, verb):
        return _bad(f"a {rec['kind']} row does not take {body['verb']}", 409, verbs=rec["verbs"])
    off = consent.verbs_off(consent.off_states(app["config"]))
    if verb in off:
        return _bad(f"{body['verb']} is off: {off[verb]}", 409)
    if verb == "prove" and not (rec["statement"] or {}).get("signed"):
        return _bad("the statement is not signed: the mathematician reads it back and signs it on the page before any proof search", 409,
                    url=address_of(request))
    lane = lane_of(verb)
    if any(n.get("lane") == lane for n in (c.get("record") or {}).get("notes") or []):
        # on the page a second tap on a lane at work is its Stop (R-76); a program stops a job by naming it, never so
        return _bad(f"the {lane} lane is at work on this row: ask again when its job has ended, or stop that job", 409, running=rec["running"])
    # what the request saw (R-201): the statement as it stands, and no job on its lane, so that a job started
    # meanwhile is never stopped by it
    ev = {"type": "request", "id": _id("rq"), **_base(store, client), "claimId": c["id"], "verb": verb,
          "seen": {"statementId": c.get("statementId"), "lanes": []}}
    why = page_review.held(state.get("pending"), ev) or (srv.derived_refusal(state, ev) if verb in srv.TUTOR_KEPT_VERBS else None)
    if why:
        return _bad(why, 409)
    got = await _written(request, store, ev, [])
    if isinstance(got, web.Response):
        return got
    await srv.ensure_driver(app, store.board, store.page, int(store.events[-1].get("ts") or 0))
    return web.json_response({"job": {"id": ev["id"], "verb": body["verb"], "row": rec["id"], "ref": c["ref"]}, "seq": got[0]}, status=202)


# ---- a proof offered from outside (R-262) ------------------------------------------------------------------------------

def _stopped_on_page(store: PageStore, offer: dict, since: int) -> bool:
    """A Stop on the offer's row since it was made: the row's own Stop, a halt of all work, or the Stop of the formal
    lane, as the page sends them."""
    for e in reversed(store.events):
        if int(e.get("seq") or 0) <= since:
            return False
        if e.get("type") == "halt" and e.get("claimId") in (None, offer["claimId"]):
            return True
        if e.get("type") == "request" and e.get("stop") and e.get("claimId") == offer["claimId"] and lane_of(str(e.get("verb"))) == "formal":
            return True
    return False


async def _server_event(app: web.Application, store: PageStore, ev: dict) -> dict:
    """An event of the server's own on the offer's page: logged, sent on, the margin pushed."""
    ev = {"board": store.board, "page": store.page, "t0": int(time.time() * 1000), **ev}
    ev = dict(ev, seq=store.append(ev))
    await srv.broadcast(app["pages"], store.board, store.page, ev, branch=history.MAIN)
    await srv.push_margin(app, store)
    return ev


async def certify_offer(app: web.Application, store: PageStore, offer: dict, lean: str, statement: dict, since: int) -> None:
    """The certificate check of an offered proof, asked of the kernel by the server and written by the server: the way
    the driver certifies a file it was handed (`KernelClient.certify` against the signed statement's frozen challenge),
    so the offered file passes every step of the check as any prover's does (invariant 4). Nothing the program said
    about its proof is read. The certificate holds no `axioms`: `/certify` checks them against the permitted ones in its
    `axioms` step and reports no list, and a certificate states only what was measured (invariant 5). Ends on the
    certificate, accepted or refused, or on a Stop, each said on the row. The offered text is kept once, as the
    certificate's `solution`; the offer holds its hash and length. An accepted certificate starts the page's driver,
    whose Critic writes the breakdown (invariant 7; agents/driver.offered_unexplained)."""
    note = {"type": "progress", "claimId": offer["claimId"], "author": "server", "agent": "Kernel", "lane": "formal", "offerId": offer["id"], "done": True}
    check = None
    try:
        url = await srv.current_kernel(app)
        kernel = KernelClient(url, headers=bearer.headers(app["kernel_cfg"]))
        check = asyncio.ensure_future(kernel.certify(statement["name"], lean, [statement["theorem"]], challenge=statement.get("lean")))
        while not check.done():
            await asyncio.wait({check}, timeout=OFFER_POLL_S)
            if not check.done() and _stopped_on_page(store, offer, since):
                check.cancel()
                await _server_event(app, store, {**note, "id": _id("pg"), "text": "stopped: the check of the offered proof, on the page"})
                return
        res = check.result()
        cert = await _server_event(app, store, {
            "type": "certificate", "id": _id("ce"), "claimId": offer["claimId"], "statementId": statement["id"], "author": "kernel",
            "accepted": bool(res.get("accepted")), "steps": res.get("steps", []), "seconds": res.get("seconds", {}),
            "sandbox": res.get("sandbox"), "solution": lean, "solutionSha": offer["sha"],
            "turns": 0, "offered": True, "offerId": offer["id"], "client": offer["client"], "machine": res.get("machine"),
            "env": res.get("env"), "log": (res.get("log") or "")[-3000:],
            **({"noVerdict": True, "failure": res.get("failure")} if res.get("noVerdict") else {})})
        srv.log.info("%s/%s: the proof offered by the program %s (%s): %s", store.board, store.page, offer["client"], offer["id"],
                     "accepted" if res.get("accepted") else "refused")
        if certificate_accepted(cert):          # the Critic's breakdown is the driver's (agents/driver.offered_unexplained)
            try:
                await srv.ensure_driver(app, store.board, store.page, int(cert.get("ts") or 0))
            except Exception as e:  # noqa: BLE001  (the certificate stands; the next tap or driver start writes the breakdown)
                srv.log.warning("%s/%s: no driver for the breakdown of %s: %s", store.board, store.page, cert["id"], e)
    except asyncio.CancelledError:              # the program's Stop, or the server's end
        if check is not None:
            check.cancel()
        why = app["offers_stopped"].pop(offer["id"], "the server stopped; offer it again")
        await _server_event(app, store, {**note, "id": _id("pg"), "text": f"stopped: the check of the offered proof ({why})"})
    except Exception as e:  # noqa: BLE001  (the kernel did not answer, or answered what is no certificate: said on the row)
        srv.log.exception("%s/%s: the check of the offered proof %s failed", store.board, store.page, offer["id"])
        why = f"{type(e).__name__}: {' '.join(str(e).split())[:120]}"
        await _server_event(app, store, {**note, "id": _id("pg"), "error": why, "text": f"the offered proof was not checked: {why}"})
    finally:
        app["offers"].pop(offer["id"], None)


@route()
async def offer_proof(request: web.Request, client: str) -> web.Response:
    """Lean text offered as a proof of a row's signed statement. Answers at once with the job; the check runs in the
    background. Refused when the row's newest statement is not the signed one (invariant 3), when the row is proved
    already, when a review holds it, while the formal lane is at work on the row (the agents' prover or another offer),
    while the storage hold is on (R-112), and when no kernel may be asked."""
    body = await _body(request)
    if isinstance(body, web.Response):
        return body
    lean = body.get("lean")
    if not isinstance(lean, str) or not lean.strip() or len(lean) > OFFER_CHARS:
        return _bad(f"a proof is Lean text, at most {OFFER_CHARS} characters")
    app, store = request.app, store_of(request)
    # the kernel is asked first: from the read of the page to the write of the offer and its note, and the offer's entry
    # in app["offers"], nothing is awaited, so a second offer or a tap sees this one at work (invariant 9)
    if not await srv.current_kernel(app):
        return _bad(f"no kernel may be asked. {consent.Off('kernel')}", 409)
    if app["storage"].held:                     # its Lean run would be frozen, and its text is written (R-112)
        return _bad("a hold is on: the mathematician lifts it on the page", 409, hold=app["storage"].held)
    state = store.state()
    c = row_of(state, request.match_info["row"])
    if c is None:
        return _bad(f"no row {request.match_info['row']} on this page", 404)
    if not provable(c):
        return _bad(f"a {c.get('kind')} row is not proved", 409)
    sig = ((c.get("record") or {}).get("signature") or {}).get("statementId")
    st = next((e for e in store.events if e.get("type") == "statement" and e.get("id") == sig and e.get("claimId") == c["id"]), None)
    if st is None or c.get("statementId") != sig or c.get("signedStatementId") != sig:
        return _bad("the statement is not signed: the mathematician reads it back and signs it on the page before any proof is taken", 409,
                    url=address_of(request))
    if "proved" in (c.get("marks") or []):
        return _bad("this row is proved already", 409)
    why = page_review.held(state.get("pending"), {"type": "request", "verb": "prove", "claimId": c["id"]})
    if why:
        return _bad(why, 409)
    if any(n.get("lane") == "formal" for n in (c.get("record") or {}).get("notes") or []) or any(
            o["claimId"] == c["id"] and o["page"] == (store.board, store.page) for o in app["offers"].values()):
        return _bad("the formal lane is at work on this row: ask again when its job has ended, or stop that job", 409,
                    running=record(c, store.seq)["running"])
    # the text is kept once, in the certificate; the offer holds its hash and length (R-262)
    ev = {"type": "offer", "id": _id("of"), **_base(store, client), "claimId": c["id"], "statementId": st["id"], "sha": sha16(lean), "chars": len(lean)}
    note = {"type": "progress", "id": _id("pg"), "board": store.board, "page": store.page, "author": "server", "t0": int(time.time() * 1000),
            "claimId": c["id"], "agent": "Kernel", "lane": "formal", "offerId": ev["id"],
            "text": f"the certificate check of a proof offered by the program {client}"}
    # registered before the first await: the task runs from the write's first await on, the offer and its note logged by then
    task = asyncio.create_task(certify_offer(app, store, ev, lean, st, store.seq))
    app["offers"][ev["id"]] = {"task": task, "claimId": c["id"], "page": (store.board, store.page)}
    got = await _written(request, store, ev, [note])
    if isinstance(got, web.Response):
        task.cancel()
        app["offers"].pop(ev["id"], None)
        return got
    return web.json_response({"job": {"id": ev["id"], "verb": "offer", "row": record_id(store.board, store.page, c["ref"]), "ref": c["ref"]},
                              "seq": got[0]}, status=202)


async def stop_offers(app: web.Application) -> None:
    """The server's end: every check under way is stopped and says so on its row."""
    tasks = [o["task"] for o in app["offers"].values()]
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


@route()
async def stop_job(request: web.Request, client: str) -> web.Response:
    """The Stop of a job this page holds: the request that started it is named, as the page's own Stop names it. The
    check of an offered proof is the server's own job and is stopped here."""
    store = store_of(request)
    jid = request.match_info["job"]
    held = request.app["offers"].get(jid)
    if held is not None and held["page"] == (store.board, store.page):
        request.app["offers_stopped"][jid] = f"by the program {client}"
        held["task"].cancel()
        ref = next((c["ref"] for c in store.state()["claims"] if c["id"] == held["claimId"]), "")
        return web.json_response({"stopped": jid, "row": record_id(store.board, store.page, ref), "seq": store.seq}, status=202)
    job = next((e for e in store.events if e.get("type") == "request" and e.get("id") == jid and not e.get("stop")), None)
    c = row_of(store.state(), job["claimId"]) if job else None
    if c is None:
        return _bad(f"no job {jid} on a row of this page", 404)
    ev = {"type": "request", "id": _id("rq"), **_base(store, client), "claimId": c["id"], "verb": job["verb"], "stop": True, "cancels": jid}
    got = await _written(request, store, ev, [])
    if isinstance(got, web.Response):
        return got
    await srv.ensure_driver(request.app, store.board, store.page, int(store.events[-1].get("ts") or 0))
    return web.json_response({"stopped": jid, "row": record_id(store.board, store.page, c["ref"]), "seq": got[0]}, status=202)


@route()
async def adopt(request: web.Request, client: str) -> web.Response:
    """A step or an idea of an answer becomes a row: the server writes it in the answer's own words, as for the tap."""
    body = await _body(request)
    if isinstance(body, web.Response):
        return body
    store = store_of(request)
    state = store.state()
    c = row_of(state, request.match_info["row"])
    if c is None:
        return _bad(f"no row {request.match_info['row']} on this page", 404)
    if (state.get("pending") or {}).get("review"):
        return _bad("a review is open on this page: it is read-only until the mathematician accepts or cancels it", 409)
    ev = {"type": "adopt", "id": _id("ad"), **_base(store, client), "claimId": c["id"], "replyId": body.get("reply"), "item": body.get("item")}
    why = validate(ev)
    if why:
        return _bad(why)
    claim = srv.adopted_claim(store, ev)
    if isinstance(claim, str):
        return _bad(claim, 409)
    got = await _written(request, store, ev, [claim])
    if isinstance(got, web.Response):
        return got
    await srv.ensure_driver(request.app, store.board, store.page, int(store.events[-1].get("ts") or 0))
    return web.json_response({"row": record(row_of(store.state(), claim["id"]), store.seq, address_of(request)), "seq": store.seq}, status=201)


@route()
async def page_changes(request: web.Request, client: str) -> web.Response:
    """What happened since `since` (a seq a read returned). With `wait`, the answer is held until something happens, for
    at most `WAIT_MAX_S` seconds; it never waits for a job to end."""
    store = store_of(request)
    try:
        since = int(request.query.get("since", "0"))
        wait = min(max(float(request.query.get("wait", "0")), 0.0), WAIT_MAX_S)
    except ValueError:
        return _bad("since is a seq and wait a number of seconds")
    if since < 0 or since > store.seq:
        return _bad(f"since is a point of this page's record, 0 to {store.seq}")
    until = time.monotonic() + wait
    while store.seq <= since and time.monotonic() < until and not store.closed:
        await asyncio.sleep(WAIT_STEP_S)
    return web.json_response(changes(store, since, address_of(request)))


@route()
async def claims_md(request: web.Request, client: str) -> web.Response:
    store = store_of(request)
    text = claims_markdown(store.board, store.page, store.state(), time.strftime("%Y-%m-%d %H:%M:%S"))
    return web.Response(text=text, content_type="text/markdown", charset="utf-8")


@route()
async def archive(request: web.Request, client: str) -> web.Response:
    return await srv.page_archive(request)


@route()
async def report(request: web.Request, client: str) -> web.Response:
    return await srv.page_report(request)


def add_routes(app: web.Application) -> None:
    app["offers"], app["offers_stopped"] = {}, {}          # the checks of offered proofs under way, by job; why one was stopped
    app.on_cleanup.insert(0, stop_offers)
    r, base = app.router, "/api/external"
    pg = base + "/pages/{board}/{page}"
    r.add_get(base + "/status", status)
    r.add_get(base + "/mathlib", mathlib)
    r.add_get(base + "/boards", boards)
    r.add_get(base + "/boards/{board}", board)
    r.add_post(base + "/boards/{board}/pages", new_page)
    r.add_get(pg, page)
    r.add_post(pg + "/rows", write_row)
    r.add_get(pg + "/rows/{row}", row)
    r.add_post(pg + "/rows/{row}/requests", request_verb)
    r.add_post(pg + "/rows/{row}/adopt", adopt)
    r.add_post(pg + "/rows/{row}/proofs", offer_proof)
    r.add_post(pg + "/jobs/{job}/stop", stop_job)
    r.add_get(pg + "/changes", page_changes)
    r.add_get(pg + "/claims.md", claims_md)
    r.add_get(pg + "/archive", archive)
    r.add_get(pg + "/report.zip", report)
