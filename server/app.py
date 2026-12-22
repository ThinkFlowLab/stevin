"""Laptop server for the pen workspace.

One aiohttp process:
  /                       the client page (client/)
  /probe/                 the pointer probe, kept for re-measurement
  POST /probe/results     stores a probe run as a measurement file
  GET  /api/boards/{board}                the board's pages with counts
  POST /api/boards/{board}/pages          a new page: the next free number
  GET  /api/pages/{board}/{page}          folded page state (strokes minus erasures)
  DELETE /api/pages/{board}/{page}        the page's log moves to <board>/.trash/; its sockets get `closed`
  GET  /api/pages/{board}/{page}/export   the raw event log (first piece of R-20)
  GET  /api/pages/{board}/{page}/archive  the page as one zip: record, fold, claims, ink, Lean files, manifest (R-20)
  POST /api/pages/{board}/{page}/recognise {strokeIds, kind?}: group, render, ask the one recogniser
                                          with the one prompt, append a `recognition` event
  POST /api/pages/{board}/{page}/render   {strokeIds} -> PNG of those strokes (what the Conjecturer sees)
  GET  /api/budget                        the agents' spend today, via the metering proxy
  GET  /api/status[?board=&page=]         kernel /info, the machine each model runs on (with that page's choice of
                                          models), the budget (R-4, R-19), and what the gear offers (`choice`)
  GET  /api/models/catalogue              OpenRouter's models, through the metering proxy, trimmed
  GET  /api/log?board=&page=&at=|before=|after=   the page's part of the central log, logs/stevin.jsonl
  PUT  /api/models/quick {quick: [1-10 ids]} the gear's shortlist, written to config/models.local.toml
  PUT  /api/models/edits {cheap: bool}      the gear's "Allow cheap models to edit", written there too
  GET  /api/providers                       each model's providers in use and left out, per kind of call, with reasons
  PUT  /api/providers {model, provider, kind}   "probe again": a provider left out is checked now; passed, it is used again
  PUT  /api/providers {probes: bool}        the hourly probes of providers on or off (server/providers.py)
  WS   /ws?board=..&page=..               event stream: hello, then ack/error per event,
                                          accepted events broadcast to other sockets on the page;
                                          after any claim-side event a `margin` message with the folded
                                          claims and recognitions goes to every socket

Listens on the host and port of [server] in config/endpoints.toml, with
config/endpoints.local.toml merged over it (an installation's own settings, never committed).
The tablet reaches the page over the computer's own hotspot, plain HTTP: nothing on the
page needs a secure context until voice (getUserMedia) is built, and then the tablet
phase adds TLS (scripts/tablet.sh).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import signal
import socket
import sys
import time
import unicodedata
from pathlib import Path
from urllib import parse as urllib_parse

from aiohttp import WSMsgType, web

from corpus.egress import Egress
from corpus import fetch as corpus_fetch
from corpus import index as corpus_index
from corpus.index import available, load as load_paper, shelf, verify_passage
from recog.client import health, recognise
from stevin_ink.group import group
from stevin_ink.prompts import PROMPTS
from stevin_ink.render import render
from server import plans as page_plans
from server import sections as page_sections
from server import capture, consent, figures, indexes, stevinlog, lessons, pipeline, speech, spending, storage, typed, typeset, updates
from server import releases, update as release_update
from server import papers as page_papers
from server import page_sources
from server import tutor
from server import bearer as server_bearer
from server import origin as page_origin
from server import door as page_door
from server import about
from server.archive import checker_of
from server import defs as page_defs
from server import history
from server import review as page_review
from server import fix as page_fix
from server import copy as page_copy
from kernel import leanid
from server import reports as page_reports
from server import report_build
from server.archive import build_archive, zip_files
from server.config import choose_kernel, kernel_urls, load_config, mathlib_rev, merge_config  # noqa: F401  (server.app.load_config is the old name)
from server.config import cheap_edits, model_defaults, quick_models, role_config, save_cheap_edits, save_quick_models
from server.config import kernel_info as config_kernel_info
from server.config import upstream as upstream_of
from server.marks import literature_key, literature_row_due, tutor_result
from server.paths import inside
from server.schema import socket_refusal
from server import migrate as page_format
from server.catalogue import trim as trim_catalogue
from server.store import CLAIM_EVENTS, MODEL_ID, ROW_SENSE_READ, PageStore, asked_tap_id, item_of, latest_lasso, reading, valid_name, validate, withdraw_plan, withdrawn

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ROOT / "client"
PAGES = ROOT / "server" / "pages"
MEASUREMENTS = ROOT / "doc" / "measurements"
log = logging.getLogger("stevin.server")
MARGIN_TRIGGERS = set(CLAIM_EVENTS) | {"claim", "answer", "recognition", "lasso", "forget", "unforget", "order", "section", "move", "setting", "figure", "report", "page",
                                       "commit", "tag", "branch", "reset", "review", "withdraw", "fix", "chair", "sourceReview", "reviewState"}
INK_EVENTS = ("stroke", "erase", "restore", "text", "typeset", "mask")   # push the margin only when they change the regions or the claims


def regions_view(state: dict) -> tuple:
    """What an ink event can change on the margin: each region's state and claims, and which claims stand."""
    return (tuple((g["lassoId"], g["state"], tuple(g["claimIds"])) for g in state["regions"]),
            tuple(c["id"] for c in state["claims"]))


class Pages:
    """Open page stores and the sockets watching each one."""

    def __init__(self, root: Path):
        self.root = root
        self.stores: dict[tuple[str, str], PageStore] = {}
        self.sockets: dict[tuple[str, str], set[web.WebSocketResponse]] = {}
        self.agents: dict[tuple[str, str], dict[web.WebSocketResponse, web.Request]] = {}   # ?author=agents sockets per page
        self.drivers: dict[tuple[str, str], asyncio.subprocess.Process] = {}   # drivers this server started
        self.rechecks: set[asyncio.Task] = set()           # second looks at a driver that may be on its way out
        self.starting: set[tuple[str, str]] = set()         # pages whose driver is being spawned right now
        self.branch_of: dict[web.WebSocketResponse, str] = {}   # the branch each socket's working copy is

    def agent_count(self, board: str, page: str, branch: str = "main") -> int:
        """The agent sockets whose connection is still up, on one branch's working copy (`main` unless named). Counted
        from the connections themselves, not kept as a number: a handler that dies before its finally would leave the
        page counted with no driver behind it, and no driver would be started there again."""
        live = self.agents.get((board, page), {})
        for ws in [ws for ws, r in live.items() if r.transport is None or r.transport.is_closing()]:
            del live[ws]
        return sum(1 for ws in live if self.branch_of.get(ws, "main") == branch)

    def page_names(self, board: str) -> list[str]:
        """Pages of a board: the logs on disk (never .trash) plus any store opened in memory; numbers in order."""
        try:
            folder = inside(self.root, board)
        except ValueError:          # not a board's name: no logs on disk, only what a store holds
            folder = None
        names = {p.stem for p in folder.glob("*.jsonl")} if folder is not None and folder.is_dir() else set()
        names |= {pg for (b, pg) in self.stores if b == board}
        return sorted(names, key=lambda n: (0, int(n)) if n.isdigit() else (1, n))

    async def close_page(self, board: str, page: str, reason: str) -> None:
        """Tell every socket on the page and close it; forget the store and the agent count."""
        key = (board, page)
        for peer in list(self.sockets.pop(key, set())):
            try:
                await peer.send_json({"type": "closed", "board": board, "page": page, "reason": reason})
                await peer.close(code=1000, message=reason.encode())
            except Exception:  # noqa: BLE001
                pass
        if key in self.stores:
            self.stores.pop(key).closed = True  # a task still holding it writes nothing: the page's file stays gone
        self.agents.pop(key, None)

    def store(self, board: str, page: str) -> PageStore:
        key = (board, page)
        if key not in self.stores:
            self.stores[key] = PageStore(self.root, board, page)
        return self.stores[key]


def models_from_config(cfg: dict, settings: dict | None = None) -> list[dict]:
    """Every model and the machine it runs on, for the status strip (R-4). Agents name their machine in
    config; without it the upstream's host stands in, since every agent call is a cloud call in this cut.
    With a page's settings, each role's model as that page's jobs run it (server/config.role_config)."""
    from urllib.parse import urlparse
    try:
        upstream = urlparse(upstream_of(cfg)["url"]).hostname
    except ValueError:
        upstream = None
    out = []
    agents = cfg.get("agents") or {}
    for role, a in agents.items():
        if not isinstance(a, dict):           # [agents] carries autostart and idle_s beside the per-agent tables
            continue
        a = role_config(agents, role, settings, upstreams=cfg.get("upstream"))
        if not a.get("model"):                # a table of settings, not a role: [agents.efforts]
            continue
        out.append({"role": role, "model": a["model"], "machine": a.get("machine") or (f"{upstream} (cloud, via proxy)" if upstream else "?")})
    r = cfg.get("recogniser") or {}
    if r:
        out.append({"role": "recogniser", "model": r.get("model", "?"), "machine": r.get("machine", "?")})
    return out


def _commit() -> str | None:
    import subprocess
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out if re.fullmatch(r"[0-9a-f]{7,40}", out) else None


def _bad(reason: str, status: int = 400) -> web.Response:
    return web.json_response({"error": reason}, status=status)


def _failed(what: str, board: str, page: str, e: BaseException) -> web.Response:
    """A build of the workspace's own that failed (an archive, a report): logged with its traceback and the page, and
    answered with the reason in one line, which the page puts on the strip (a bare 500 says nothing)."""
    log.exception("%s/%s %s failed", board, page, what)
    return _bad(f"{what} failed: {type(e).__name__}: {' '.join(str(e).split())[:200]}", 500)


async def page_state(request: web.Request) -> web.Response:
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    pages = request.app["pages"]
    store = pages.store(board, page)
    if request.query.get("commit"):                   # a commit's state, read-only (server/history.py, R-157)
        state = store.state_at(request.query["commit"])
        if state is None:
            return web.json_response({"error": "no such commit on this page"}, status=404)
    else:
        branch = request.query.get("branch") or history.MAIN
        if branch not in history.branches(store.events):
            return web.json_response({"error": f"no branch {branch} on this page"}, status=404)
        state = store.state(branch)
    if request.query.get("strokes") == "0":           # the agents' reads: the ink is most of a long page (agents/bus.py)
        state = {k: v for k, v in state.items() if k != "strokes"}
    return web.json_response({**state, "agents": pages.agent_count(board, page)})


async def row_evidence(request: web.Request) -> web.Response:
    """Every Experimenter result of a row, oldest first (store.evidence_of): what page.get reads when the row's record
    holds only the last few. Read-only."""
    board, page, cid = request.match_info["board"], request.match_info["page"], request.match_info["claimId"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    store = request.app["pages"].store(board, page)
    branch = request.query.get("branch") or history.MAIN
    if branch not in history.branches(store.events):
        return web.json_response({"error": f"no branch {branch} on this page"}, status=404)
    return web.json_response({"evidence": store.evidence(cid, branch)})


async def reset_preview(request: web.Request) -> web.Response:
    """What going back to a commit would drop, said before it goes ahead: rows, strokes and marks."""
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    store = request.app["pages"].store(board, page)
    d = history.dropped_by_reset(store.events, request.query.get("branch") or history.MAIN, request.query.get("to") or "")
    return web.json_response({**d, "line": history.drops_line(d)})


async def copy_rows(request: web.Request) -> web.Response:
    """Rows copied to this page (or one of its branches) from another page or branch (server/copy.py, R-163):
    {from: {page, branch?, commit?}, rows: [claim ids], renames?: {old: new}, at?: [x, y], branch?}. 409 with the diff of
    each clash when the target defines a name otherwise; the copy then goes ahead only renamed."""
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    body = await request.json()
    src = body.get("from") or {}
    if not valid_name(str(src.get("page") or "")):
        return _bad("from.page names a page of this board")
    pages: Pages = request.app["pages"]
    source_store = pages.store(board, src["page"])
    if src.get("commit"):
        source = source_store.state_at(src["commit"])
        if source is None:
            return web.json_response({"error": "no such commit"}, status=404)
        c = history.commit_of(source_store.events, src["commit"])
        source_events = history.visible(source_store.events, history.branch_of(c), upto=int(c["upTo"]))
    else:
        sb = src.get("branch") or history.MAIN
        source, source_events = source_store.state(sb), history.visible(source_store.events, sb)
    store = pages.store(board, page)
    tb = body.get("branch") or history.MAIN
    if tb not in history.branches(store.events):
        return web.json_response({"error": f"no branch {tb} on the target page"}, status=404)
    target = store.state(tb)
    if (target.get("pending") or {}).get("review"):
        return web.json_response({"refused": "a review is open on the target page: accept or cancel it first"}, status=409)
    at = body.get("at")
    got = page_copy.plan(source, source_events, target, [r for r in body.get("rows") or [] if isinstance(r, str)],
                         renames={str(k): str(v) for k, v in (body.get("renames") or {}).items() if leanid.valid(str(v))},
                         at=(float(at[0]), float(at[1])) if isinstance(at, list) and len(at) == 2 else None,
                         origin={"page": src["page"], "branch": src.get("branch") or history.MAIN, **({"commit": src["commit"]} if src.get("commit") else {})},
                         tutor=tutor.is_tutor(target), new_id=lambda p: f"{p}-{int(time.time() * 1000)}-{random_hex(6)}")
    if "refused" in got:
        return web.json_response(got, status=409)
    here = None if tb == history.MAIN else tb
    for ev in got["events"]:
        ev = {"board": board, "page": page, "author": body.get("author") or "copy", "t0": int(time.time() * 1000), **ev,
              **({"branch": tb} if here else {})}
        if ev["type"] == "typeset":
            ev = typeset.materialise(ev)
        why = validate(ev)
        if why:
            log.warning("copy %s/%s: %s refused: %s", board, page, ev.get("id"), why)
            continue
        await broadcast(pages, board, page, dict(ev, seq=store.append(ev)), branch=here)
    await push_margin(request.app, store)
    return web.json_response({"copied": got["mapped"]})


async def board_pages(request: web.Request) -> web.Response:
    board = request.match_info["board"]
    if not valid_name(board):
        return _bad("bad board name")
    pages: Pages = request.app["pages"]
    out = []
    for name in pages.page_names(board):
        store = pages.store(board, name)
        s = store.state()
        st = store.path.stat() if store.path.exists() else None
        out.append({"page": name, "seq": s["seq"], "strokes": len(s["strokes"]), "claims": len(s["claims"]), "kind": s["page"]["kind"],
                    **({"subject": s["page"]["subject"]} if s["page"].get("subject") else {}),
                    "bytes": st.st_size if st else 0, "modified": int(st.st_mtime * 1000) if st else None})
    return web.json_response({"board": board, "pages": out})


ARCHIVE_ID = re.compile(r"^([A-Za-z0-9._-]{1,64})@(\d{8}-\d{6})(?:-\d{1,3})?$")       # <board>@<when it was archived>[-n]


def archived_boards(root: Path) -> list[dict]:
    """The boards archived from the welcome page: kept whole under <pages root>/.archive/<board>@<stamp>, out of the
    list, still there for analysis."""
    out = []
    arch = root / ".archive"
    for d in (arch.iterdir() if arch.is_dir() else ()):
        m = ARCHIVE_ID.match(d.name)
        if d.is_dir() and m and valid_name(m.group(1)):
            out.append({"id": d.name, "board": m.group(1), "pages": len(list(d.glob("*.jsonl"))),
                        "archived": int(time.mktime(time.strptime(m.group(2), "%Y%m%d-%H%M%S")) * 1000)})
    return sorted(out, key=lambda b: -b["archived"])


def board_list(root: Path) -> list[dict]:
    """Every board under the pages root, newest change first. A board is a directory of page logs; dot-directories, names
    that are not valid and directories without a page are not."""
    out = []
    for d in (root.iterdir() if root.is_dir() else ()):
        if not d.is_dir() or not valid_name(d.name) or d.name.startswith("."):
            continue
        logs = list(d.glob("*.jsonl"))
        if not logs:
            continue
        latest = max(logs, key=lambda p: p.stat().st_mtime, default=None)
        out.append({"board": d.name, "pages": len(logs), "latest": latest.stem,
                    "modified": int(latest.stat().st_mtime * 1000)})
    out.sort(key=lambda b: -b["modified"])
    return out


def operator_notice(inst: dict) -> str | None:
    """The operator's notice for the welcome page (R-117): the HTML fragment in the file `[instance] notice` names
    (relative to the repository, or absolute), read at each request so that an edit shows without a restart. The
    operator writes it and the page shows it as it is. None without the setting; an unreadable file is logged and shows
    nothing."""
    name = inst.get("notice")
    if not name:
        return None
    path = Path(name) if Path(name).is_absolute() else ROOT / name
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        log.warning("the welcome page's notice %s cannot be read: %s", path, e)
        return None


async def boards_route(request: web.Request) -> web.Response:
    """Every board, for the welcome page (`board_list`), with the operator's notice where one is configured
    (`operator_notice`). With ?archived=1, the archived boards instead."""
    root: Path = request.app["pages"].root
    if request.query.get("archived"):
        return web.json_response({"archived": archived_boards(root)})
    out = board_list(root)
    inst = request.app["instance"]
    return web.json_response({"boards": out, "author": inst.get("author"), "notice": operator_notice(inst)})


async def archive_board(request: web.Request) -> web.Response:
    """The board leaves the welcome page's list: its open pages are closed, its drivers stopped, and its directory moves
    whole to <pages root>/.archive/<board>@<stamp>. Nothing is deleted; restore_board brings it back."""
    board = request.match_info["board"]
    pages: Pages = request.app["pages"]
    if not valid_name(board) or board.startswith("."):
        return _bad("bad board name")
    src = inside(pages.root, board)
    if not src.is_dir():
        return _bad("no such board", 404)
    for (b, pg) in [k for k in list(pages.stores) + list(pages.sockets) if k[0] == board]:
        await pages.close_page(b, pg, "board archived")
    for key, proc in list(pages.drivers.items()):
        if key[0] == board and proc.returncode is None:
            proc.terminate()
    stamp = time.strftime('%Y%m%d-%H%M%S')
    dest = inside(pages.root, ".archive", f"{board}@{stamp}")
    n = 1
    while dest.exists():                    # the same name archived twice within a second
        dest, n = inside(pages.root, ".archive", f"{board}@{stamp}-{n}"), n + 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    src.rename(dest)
    if board in consent.programs()["boards"]:     # a ticked board that is gone is no longer ticked for MCP (R-263)
        consent.save({}, who="archive", mcp={"untick": board})
    log.info("board %s archived -> %s", board, dest.relative_to(pages.root))
    return web.json_response({"board": board, "archived": dest.name})


async def restore_board(request: web.Request) -> web.Response:
    """An archived board back into the list, under its own name, unless a board of that name exists meanwhile."""
    aid = request.match_info["id"]
    m = ARCHIVE_ID.match(aid)
    pages: Pages = request.app["pages"]
    if not m or not valid_name(m.group(1)):
        return _bad("bad archive name")
    src, dest = pages.root / ".archive" / aid, pages.root / m.group(1)
    if not src.is_dir():
        return _bad("no such archived board", 404)
    if dest.exists():
        return _bad(f"a board named {m.group(1)} exists; archive or rename it first", 409)
    src.rename(dest)
    log.info("board %s restored from %s", m.group(1), aid)
    return web.json_response({"board": m.group(1)})


async def me_route(request: web.Request) -> web.Response:
    """Who works in this installation, for the events the page writes (R-23); none outside a hosted box. Over the door,
    the device's CSRF token too, which the page sends with every request that changes something (server/door.py)."""
    out = {"author": request.app["instance"].get("author")}
    did, door = request.get("device"), request.app.get("door")
    if did and door is not None:
        out["csrf"] = door.csrf(did)
    return web.json_response(out)


def copied_settings(state: dict) -> list[tuple[str, str]]:
    """The settings a new page takes from the page it was made from (R-94): each key in force there, in a fixed order; a
    `prover_model` unset again ("") is the default already and is not copied."""
    return [(k, v) for k, v in sorted((state.get("settings") or {}).items()) if not (k == "prover_model" and v == "")]


async def new_page(request: web.Request) -> web.Response:
    """A new page of the board; with `{kind: "tutor", subject, origin: {page, paper?}, via?}` a tutor page (R-144):
    the mathematician's tap on the Tutor button, or on the Chair's offer (`via`: {chairId, proposal} on the origin page). The
    server writes the page's kind as its first event, the back-pointer on the origin page, and the tap's words as the first
    message to the Chair, which starts the tutor's first turn. With `origin` (the page open in the tab the tap was on), the
    new page starts with that page's settings, copied once as its own `setting` events (R-94); a tutor page's come after
    its first event and before its first message."""
    board = request.match_info["board"]
    if not valid_name(board):
        return _bad("bad board name")
    body = {}
    if request.can_read_body:
        try:
            body = await request.json()
        except (json.JSONDecodeError, ValueError):
            return _bad("the body is not JSON")
    if not isinstance(body, dict):
        return _bad("the body is an object")
    pages: Pages = request.app["pages"]
    tutoring = body.get("kind") == "tutor"
    subject = " ".join(str(body.get("subject") or "").split())
    origin = body.get("origin") if isinstance(body.get("origin"), dict) else None
    if body.get("kind") is not None and not tutoring:
        return _bad("a page's kind is tutor or none")
    if tutoring and not (0 < len(subject) <= tutor.SUBJECT_MAX):
        return _bad(f"a tutor page needs its subject, at most {tutor.SUBJECT_MAX} characters")
    via = body.get("via") if isinstance(body.get("via"), dict) else None
    if origin is not None and (not valid_name(str(origin.get("page") or "")) or str(origin["page"]) not in pages.page_names(board)):
        return _bad("the origin is a page of this board")
    settings = copied_settings(pages.store(board, str(origin["page"])).state()) if origin is not None else []
    if tutoring and origin is not None:
        if pages.store(board, str(origin["page"])).state()["page"]["kind"] == "tutor":
            return _bad("a tutor page is opened from a research page")       # R-144: no tutor on a tutor page's own tutor
        if via is not None:
            got = chair_proposal(pages.store(board, str(origin["page"])), {"chairId": via.get("chairId"), "proposal": via.get("proposal")}, "tutor")
            if isinstance(got, str):
                return _bad(got)
    numbers = [int(n) for n in pages.page_names(board) if n.isdigit()]
    name = str(max(numbers, default=0) + 1)
    store = pages.store(board, name)
    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.path.touch()                      # an empty log, so the page lists before its first stroke
    log.info("%s/%s created%s", board, name, f" (tutor: {subject})" if tutoring else "")
    author = request.app["instance"].get("author") or "mathematician"

    async def copy_settings() -> None:
        for key, value in settings:
            await append_server(request.app, board, name, {"type": "setting", "id": f"st-{name}-{key}", "author": author,
                                                           "key": key, "value": value})
    if not tutoring:
        await copy_settings()
    else:
        request.app["checkpoints"].touch()
        acted(request.app)
        o = {"page": str(origin["page"]), **({"paper": str(origin["paper"])[:64]} if origin.get("paper") else {})} if origin else None
        await append_server(request.app, board, name, {"type": "page", "id": f"pg-{name}", "kind": "tutor", "subject": subject,
                                                       **({"origin": o} if o else {})})
        await copy_settings()                       # after the page's kind, its first event (R-144); before the tutor's first turn
        if o:
            await append_server(request.app, board, o["page"], {"type": "page", "id": f"pg-{o['page']}-to-{name}",
                                                                 "tutorPage": {"page": name, "subject": subject},
                                                                 **({"via": "chair", "chairId": via["chairId"], "proposal": via["proposal"]} if via else {})})
        await append_server(request.app, board, name, {"type": "say", "id": f"say-{name}-0", "author": author, "source": "button",
                                                       "text": f"Teach me {subject}.", "opens": "tutor"})
        await ensure_driver(request.app, board, name, store.events[-1].get("ts") or 0)
    return web.json_response({"board": board, "page": name, **({"kind": "tutor"} if tutoring else {})}, status=201)


async def delete_page(request: web.Request) -> web.Response:
    """The log moves to <board>/.trash/<page>-<stamp>.jsonl: recoverable by hand, the number is free again."""
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    pages: Pages = request.app["pages"]
    path = inside(pages.root, board, f"{page}.jsonl")
    if not path.exists() and (board, page) not in pages.stores:
        return _bad("no such page", 404)
    await pages.close_page(board, page, "page deleted")
    trash = None
    if path.exists():
        dest = inside(pages.root, board, ".trash", f"{page}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl")
        dest.parent.mkdir(parents=True, exist_ok=True)
        path.rename(dest)
        trash = str(dest.relative_to(pages.root))
        papers_dir = page_papers.papers_dir(pages.root, board, page)
        if papers_dir.exists():             # the page's papers go with it: a new page of the same number starts without them
            papers_dir.rename(dest.with_suffix(".papers"))
        sources_dir = page_sources.sources_dir(pages.root, board, page)
        if sources_dir.exists():            # and its sources
            sources_dir.rename(dest.with_suffix(".sources"))
    log.info("%s/%s deleted -> %s", board, page, trash)
    return web.json_response({"board": board, "page": page, "trash": trash})


async def page_archive(request: web.Request) -> web.Response:
    """The R-20 archive. Built in a thread over a snapshot of the log: rendering the ink takes seconds and the
    WebSocket handler shares this loop (invariant 8)."""
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    store = request.app["pages"].store(board, page)
    events = list(store.events)
    if not events:
        return _bad("empty page", 404)
    info = await kernel_info(await current_kernel(request.app))
    kcfg = request.app.get("kernel_cfg") or {}
    tc = ROOT / "kernel" / "lean" / "lean-toolchain"
    fallback = {"toolchain": tc.read_text().strip() if tc.exists() else None, "permitted_axioms": kcfg.get("permitted_axioms"),
                "machine": socket.gethostname()}
    try:
        data = await asyncio.to_thread(build_archive, board, page, events, info, fallback)
    except Exception as e:                       # said on the strip by the Export button (client/download.js), and logged
        return _failed("archive", board, page, e)
    name = f"{board}-{page}-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    log.info("%s/%s archive: %d events, %d bytes", board, page, len(events), len(data))
    return web.Response(body=data, content_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})


def report_sandbox(app: web.Application):
    """The sandbox a report is compiled in: this installation's own, never one elsewhere (the record goes into it)."""
    if app.get("sandbox_url") and load_config().get("sandbox", {}).get("controlled") is True:
        from sandbox.client import SandboxClient
        return SandboxClient(app["sandbox_url"])
    return None


NO_TEX = "no TeX on this computer, so a report would have no PDF: ./stevinctl setup tex installs it"


async def tex_missing(app: web.Application) -> str | None:
    """Why a report would come without its PDF, asked before anything is spent on it (R-137): the sandbox that compiles it
    says it has no pdflatex. A sandbox that does not answer, or does not say, is not held against the report."""
    if report_sandbox(app) is None:
        return None
    info = await kernel_info(app["sandbox_url"])
    return NO_TEX if info and info.get("tex") is False else None


async def report_versions(app: web.Application) -> tuple[dict | None, dict]:
    info = await kernel_info(await current_kernel(app))
    kcfg = app.get("kernel_cfg") or {}
    tc = ROOT / "kernel" / "lean" / "lean-toolchain"
    return info, {"toolchain": tc.read_text().strip() if tc.exists() else None, "permitted_axioms": kcfg.get("permitted_axioms"),
                  "machine": socket.gethostname()}


async def build_report(app: web.Application, board: str, page: str, events: list[dict], *, prose: dict | None = None,
                       title: str | None = None, notes: dict | None = None, camera: bool = True, final: bool = True,
                       objections: list | None = None) -> dict:
    """The report of a page, compiled in this installation's own sandbox (the records stay where the workspace runs,
    invariant 6): {files (with the PDF and the manifest when `final`), got (the compile), built, why_plots}. Prose that
    fails a gate raises ValueError. Without a sandbox or TeX there is no PDF, and the manifest says why."""
    info, fallback = await report_versions(app) if final else (None, {})
    sandbox = report_sandbox(app)
    plots, why_plots = await report_build.camera_ready(events, sandbox) if sandbox and camera else ({}, {})
    built = await asyncio.to_thread(report_build.build_files, board, page, events, info=info, fallback=fallback, prose=prose, title=title,
                                    notes=notes, objections=objections, author=app["instance"].get("author"), plots=plots)
    if sandbox:
        got = await report_build.compile_pdf(built["tex_inputs"], sandbox)
    else:
        got = {"pdf": None, "errors": [], "why": "no sandbox on a machine this installation controls", "seconds": 0}
    files = report_build.finish(built, got["pdf"], compile_note={k: got.get(k) for k in ("pages", "errors", "why", "seconds")}) if final else None
    return {"files": files, "got": got, "built": built, "why_plots": why_plots}


async def page_report(request: web.Request) -> web.Response:
    """The page as a report whose prose is code's alone, at once
    (`./stevinctl artifact`); the Report button asks for the Chair's written one (`reports_route`)."""
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    events = list(request.app["pages"].store(board, page).events)
    if not events:
        return _bad("empty page", 404)
    try:
        out = await build_report(request.app, board, page, events)
        data = await asyncio.to_thread(zip_files, f"{board}-{page}-report", out["files"])
    except Exception as e:
        return _failed("report", board, page, e)
    got = out["got"]
    name = f"{board}-{page}-report-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    log.info("%s/%s report: %s pages, %d TeX errors, %s s, %d bytes%s", board, page, got.get("pages"), len(got.get("errors") or []),
             got.get("seconds"), len(data), f" ({got['why']})" if got.get("why") else "")
    return web.Response(body=data, content_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{name}"', **report_said(got)})


def report_said(got: dict) -> dict:
    """What the page says on the strip once a report is in (client/report.js), as headers."""
    said = {"X-Report-Pages": str(got["pages"]) if got.get("pdf") and got.get("pages") else "",
            "X-Report-Errors": str(len(got.get("errors") or [])),
            "X-Report-Why": " ".join((got.get("why") or "").split()).encode("ascii", "replace").decode()[:200]}
    return {k: v for k, v in said.items() if v}


def from_driver(request: web.Request) -> bool:
    """A page driver of this installation: from this machine, with the drivers' token (server/origin.py). The
    mathematician's browser on this computer is a loopback peer too, so the address alone says nothing."""
    return loopback_peer(request) and page_origin.driver_token_ok(request.headers.get("Authorization"), request.app.get("agent_token"))


async def reports_route(request: web.Request) -> web.Response:
    """The Report button: POST {action: write | stop | go}. `write` asks the page's driver for a
    report the Chair writes (a `report` event, server/reports.py); a second tap while it runs is `stop` (R-76); a tap
    while the Chair is asking about the narrative is `go`, write with what there is. GET lists the page's reports."""
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    app = request.app
    store = app["pages"].store(board, page)
    if request.method == "GET":
        return web.json_response({"reports": store.state()["reports"]})
    if from_driver(request):
        return _bad("a report is the mathematician's to ask for; the Chair asks with page.do report", 403)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    action = (body or {}).get("action", "write")
    author = app["instance"].get("author") or "the mathematician"
    reports = store.state()["reports"]
    current = page_reports.latest_open(reports)
    app["checkpoints"].touch()                 # a tap is the mathematician's act (R-108)
    acted(app)
    app["storage"].checkpoint()
    if action == "write":
        if not store.events:
            return _bad("empty page", 404)
        if current:
            return web.json_response({"error": "a report is being written", "id": current["id"], "status": current["status"]}, status=409)
        sources = (body or {}).get("sources") is True        # the bundle without its PDF, asked for knowingly
        if not sources and (why := await tex_missing(app)):
            return web.json_response({"error": why, "noTex": True}, status=409)
        rid = f"rp-{int(time.time() * 1000)}-{random_hex(6)}"
        await append_server(app, board, page, {"type": "report", "id": rid, "reportId": rid, "status": "requested", "author": author,
                                               **({"sources": True} if sources else {})})
        await ensure_driver(app, board, page, int(time.time() * 1000))
        return web.json_response({"id": rid}, status=201)
    if action in ("stop", "go"):
        if not current or (action == "go" and current["status"] != "asking"):
            return _bad(f"no report to {action}", 404)
        await append_server(app, board, page, {"type": "report", "id": f"rq-{int(time.time() * 1000)}-{random_hex(6)}", "reportId": current["id"],
                                               "status": action, "author": author})
        if action == "go" or current["status"] == "asking":
            await ensure_driver(app, board, page, int(time.time() * 1000))
        return web.json_response({"id": current["id"]})
    return _bad("action is write, stop or go")


def report_of(request: web.Request):
    board, page, rid = request.match_info["board"], request.match_info["page"], request.match_info["id"]
    if not (valid_name(board) and valid_name(page) and re.fullmatch(r"rp-\d+-[0-9a-z]+", rid)):
        return _bad("bad board, page or report")
    rep = next((r for r in request.app["pages"].store(board, page).state()["reports"] if r["id"] == rid), None)
    if rep is None:
        return _bad("no such report", 404)
    return board, page, rep


def as_of(events: list[dict], body: dict) -> list[dict]:
    """The page as the report's writer read it (`asOf`, a seq): its facts and its prose are one moment's."""
    seq = body.get("asOf")
    return [e for e in events if int(e.get("seq") or 0) <= seq] if isinstance(seq, int) else list(events)


async def report_draft(request: web.Request) -> web.Response:
    """POST …/reports/{id}/try {prose, title?}, the writer's draft (from this machine's driver only): the gates, then a
    compile of the whole report with it, no plots re-run; {gates: [...]} or {errors, why, pages}."""
    if not from_driver(request):
        return _bad("a draft is the page's driver's", 403)
    got = report_of(request)
    if isinstance(got, web.Response):
        return got
    board, page, _ = got
    body = await request.json()
    events = as_of(request.app["pages"].store(board, page).events, body)
    try:
        out = await build_report(request.app, board, page, events, prose=body.get("prose") or {}, title=body.get("title"),
                                 notes=body.get("notes"), camera=False, final=False)
    except report_build.ProseRefused as e:
        return web.json_response({"gates": str(e).split("; ")})
    except Exception as e:
        return _failed("report draft", board, page, e)
    g = out["got"]
    return web.json_response({"gates": [], "errors": g.get("errors") or [], "why": g.get("why"), "pages": g.get("pages"),
                              "pdf": bool(g.get("pdf")), "seconds": g.get("seconds")})


async def report_final(request: web.Request) -> web.Response:
    """PUT …/reports/{id} {prose, title, notes, objections}: the written report (the Critic's open objections each a
    footnote on the sentence it quotes), built with the plots drawn again, compiled and kept
    beside the page's log (server/reports.report_dir). From this machine's driver only; the driver writes `done`."""
    if not from_driver(request):
        return _bad("a report is written by the page's driver", 403)
    got = report_of(request)
    if isinstance(got, web.Response):
        return got
    board, page, rep = got
    body = await request.json()
    events = as_of(request.app["pages"].store(board, page).events, body)
    try:
        out = await build_report(request.app, board, page, events, prose=body.get("prose"), title=body.get("title"), notes=body.get("notes"),
                                 objections=[o for o in body.get("objections") or [] if isinstance(o, dict)])
    except report_build.ProseRefused as e:
        return web.json_response({"gates": str(e).split("; ")}, status=422)
    except Exception as e:
        return _failed("report", board, page, e)
    data = await asyncio.to_thread(zip_files, f"{board}-{page}-report", out["files"])
    folder = page_reports.report_dir(request.app["pages"].root, board, page, rep["id"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "bundle.zip").write_bytes(data)
    g = out["got"]
    if g.get("pdf"):
        (folder / "report.pdf").write_bytes(g["pdf"])
    log.info("%s/%s report %s: %s pages, %d TeX errors, %d bytes%s", board, page, rep["id"], g.get("pages"), len(g.get("errors") or []),
             len(data), f" ({g['why']})" if g.get("why") else "")
    return web.json_response({"pages": g.get("pages") or 0, "pdf": bool(g.get("pdf")), "bytes": len(data), "errors": g.get("errors") or [],
                              "why": g.get("why"), "plots": {"drawn": sorted(k for k in out["built"]["files"] if "/plot-" in k), "kept_ink": out["why_plots"]}})


async def report_file(request: web.Request) -> web.Response:
    """GET …/reports/{id}/bundle.zip or …/report.pdf: a written report's files."""
    got = report_of(request)
    if isinstance(got, web.Response):
        return got
    board, page, rep = got
    name = request.match_info["file"]
    path = inside(page_reports.report_dir(request.app["pages"].root, board, page, rep["id"]), name)
    if not path.is_file():
        return _bad("not written", 404)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime((rep.get("ts") or 0) / 1000))
    out = f"{board}-{page}-report-{stamp}.{'zip' if name.endswith('.zip') else 'pdf'}"
    disp = "attachment" if name.endswith(".zip") else "inline"
    return web.FileResponse(path, headers={"Content-Disposition": f'{disp}; filename="{out}"',
                                           "X-Report-Pages": str(rep.get("pages") or "")})


async def page_export(request: web.Request) -> web.Response:
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    store = request.app["pages"].store(board, page)
    branch = request.query.get("branch")
    if branch and branch != history.MAIN:             # a branch's events: its parent's to the fork, then its own
        body = "".join(json.dumps(e, separators=(",", ":")) + "\n" for e in history.visible(store.events, branch))
    else:
        body = store.raw()
    return web.Response(text=body, content_type="application/x-ndjson")


async def broadcast(pages: "Pages", board: str, page: str, ev: dict, *, exclude=None, branch: str | None = None) -> None:
    """To every socket on the page; with `branch`, to those on that branch's working copy only."""
    if capture.unlogged(ev) and ev.get("type") != "margin":
        capture.note(pages.root, board, page, "server", ev)     # a page's film (server/capture.py); off, a file's existence
    peers = pages.sockets.get((board, page), set())
    stale = []
    for peer in list(peers):             # a copy: a socket opening or closing during a send must not end this loop
        if peer is exclude or peer.closed:
            continue
        if branch is not None and pages.branch_of.get(peer, history.MAIN) != branch:
            continue
        try:
            await peer.send_json(ev)
        except ConnectionError:
            stale.append(peer)
    for peer in stale:
        peers.discard(peer)


async def recognise_selection(app: web.Application, store: PageStore, ids: list[str], *, lasso_id: str | None = None,
                              kind: str | None = None) -> tuple[int, dict]:
    """A lasso's reading: typed text alone is read here, exactly; handwriting is left to the Conjecturer, which reads the
    image (the page's driver, agents/conjecturer.read_ink). Without a lasso (the bench's route), the strokes are grouped,
    rendered and read by the recogniser, if one is configured, and the `recognition` event appended and the margin pushed. Returns (HTTP status, body). A failure is recorded too when a lasso asked for it, so its region
    stops showing work in progress and ends as a placeholder instead of spinning for ever."""
    board, page = store.board, store.page
    state = store.state()
    present = {s["id"]: s for s in state["strokes"]}
    strokes = [present[i] for i in ids if i in present]
    if not strokes:
        return 404, {"error": "none of those strokes exist on this page"}
    # Typed ink is read exactly, with no model, when the lasso holds intact typed text and nothing else (server/typed.py);
    # otherwise the intact typed text it holds whole goes with the reading as `known`, so the agents read it as exact.
    tr = typed.lasso_reading(state, [s["id"] for s in strokes])
    if tr.get("text") is not None:
        ev = {"type": "recognition", "id": f"r-{int(time.time() * 1000)}-{len(store.events):04d}", "board": board, "page": page,
              "author": strokes[0].get("author", "?"), "strokeIds": [s["id"] for s in strokes],
              "kind": "group" if "\n" in tr["text"] else "expression", "prompt": "typed", "t0": int(time.time() * 1000),
              "text": tr["text"], "latex": "", "description": "", "model": "typed", "machine": "laptop", "seconds": 0.0,
              "typed": tr["typed"], **({"lassoId": lid} if (lid := lasso_id or latest_lasso(store.events, [s["id"] for s in strokes])) else {})}
        ev["seq"] = store.append(ev)
        await ensure_driver(app, board, page, store.events[-1].get("ts") or 0)
        log.info("%s/%s seq %d recognition typed %s strokes of %s: %r", board, page, ev["seq"], len(strokes), tr["typed"], tr["text"][:80])
        await broadcast(app["pages"], board, page, ev)
        await push_margin(app, store)
        return 200, ev
    known = tr.get("known") or []
    if lasso_id is not None:
        # Handwriting is read by the Conjecturer from the image itself (R-29): its
        # reading is the record. The page's driver takes the region up; the recogniser below answers only the bench's route.
        await ensure_driver(app, board, page, store.events[-1].get("ts") or 0)
        return 202, {"reader": "conjecturer", **({"known": known} if known else {})}
    cfg = app["recogniser"]
    # One prompt for every selection, whatever is in it: the grouping still says what the ink looks
    # like, but it does not pick a model: a three-way split costs about four times as long and loses the
    # writing beside a drawing, where one prompt returns both.
    prompt_kind = (cfg or {}).get("prompt", "unified")
    t_all = time.monotonic()
    g = group(strokes, [s["id"] for s in strokes], kind)
    t_group = time.monotonic()
    stages = {"queue_ms": 0.0, "group_ms": round((t_group - t_all) * 1000, 1), "render_ms": 0.0}
    base = {"type": "recognition", "id": f"r-{int(time.time() * 1000)}-{len(store.events):04d}", "board": board, "page": page,
            "author": strokes[0].get("author", "?"), "strokeIds": g.ids, "kind": g.kind, "prompt": prompt_kind,
            **({"known": known} if known else {})}
    if lasso_id or (lasso_id := latest_lasso(store.events, g.ids)):      # the reading names its lasso (server/migrate.py, format 2)
        base["lassoId"] = lasso_id
    if not cfg:
        r = {"error": "no recogniser configured ([recogniser] in config/endpoints.toml)", "seconds": 0.0}
        status = 503
    else:
        # A recogniser that does not answer yet (a model server still loading its weights after a boot, the
        # tunnel just opened) is waited for while the region stays recognising, and the status strip says
        # it is not answering; only after wait_s does the reading end as a failure.
        deadline = time.monotonic() + float(cfg.get("wait_s", 300))
        while True:
            async with app["recog_lock"]:
                t_lock = time.monotonic()         # one recognition at a time: the wait is part of what the mathematician waited
                png, tf = render(typeset.render_strokes([present[i] for i in g.ids]), g.row_height)
                t_render = time.monotonic()
                r = await recognise(prompt_kind, png, cfg)
            if not r.get("unreachable") or time.monotonic() >= deadline:
                break
            log.info("recognise %s/%s: %s; waiting for it to answer", board, page, r["error"])
            await wait_for_recogniser(cfg, deadline, app.get("recog_poll_s", 5.0))
        if r.get("unreachable"):
            r["error"] = f"not answering after {cfg.get('wait_s', 300)} s: {r['error']}"
        stages = {"queue_ms": round((t_lock - t_group) * 1000, 1), "group_ms": stages["group_ms"],
                  "render_ms": round((t_render - t_lock) * 1000, 1)}
        status = 502 if "error" in r else 200
    if "error" in r:
        log.warning("recognise %s/%s %s: %s", board, page, g.kind, r["error"])
        body = {**base, "t0": int(time.time() * 1000), "error": r["error"], "seconds": round(r.get("seconds", 0), 3),
                **stages, "total_seconds": round(time.monotonic() - t_all, 3)}
        if lasso_id:                              # the region must learn that nothing is coming
            body["seq"] = store.append(body)
            await broadcast(app["pages"], board, page, body)
            await push_margin(app, store)
        return status, body
    ev = {**base, "t0": int(time.time() * 1000), "latex": r["latex"], "text": r["text"], "description": r["description"],
          "model": r["model"], "machine": r["machine"], "seconds": r["seconds"], "rows": len(g.rows), "render": tf,
          "image_bytes": len(png), **stages, "total_seconds": round(time.monotonic() - t_all, 3)}
    seq = store.append(ev)
    ev["seq"] = seq
    await ensure_driver(app, board, page, store.events[-1].get("ts") or 0)
    log.info("%s/%s seq %d recognition %s (%s prompt) %s strokes via %s in %.2f s (%.2f total): %r", board, page, seq, g.kind,
             prompt_kind, len(g.ids), r["model"], r["seconds"], ev["total_seconds"], reading(ev)[:80])
    await broadcast(app["pages"], board, page, ev)
    await push_margin(app, store)
    return 200, ev


async def wait_for_recogniser(cfg: dict, deadline: float, poll_s: float) -> None:
    """Until the recogniser lists its models or the deadline passes."""
    while time.monotonic() < deadline:
        if (await health(cfg)).get("ok"):
            return
        await asyncio.sleep(min(poll_s, max(0.0, deadline - time.monotonic())))


async def reread_text(app: web.Application, store: PageStore, text: dict, branch: str, here: str | None) -> dict:
    """The lasso of a retyped editing note's new text, as the mathematician's own, appended and sent: the text is read
    at once, its note takes the old one's place and its section the old section's (R-282). One undo of the retype
    takes the new ink, and the region and the rows on it go with it."""
    ids = [text["id"]] if text["type"] == "typeset" else [st["id"] for st in typed.stroke_events(text)]
    b, pad = text.get("box") or {}, 6
    if not ids or not b:
        return text
    now = int(time.time() * 1000)
    las = {"type": "lasso", "id": f"l-{now}-{len(store.events):04d}", "board": store.board, "page": store.page,
           "author": text.get("author"), "t0": now, "region": True, "retyped": text["id"], "strokeIds": ids,
           "polygon": [[b["x0"] - pad, b["y0"] - pad], [b["x1"] + pad, b["y0"] - pad], [b["x1"] + pad, b["y1"] + pad], [b["x0"] - pad, b["y1"] + pad]],
           **({"branch": branch} if branch != history.MAIN else {})}
    seq = store.append(las)
    log.info("%s/%s seq %d lasso %s of the retyped editing note %s", store.board, store.page, seq, las["id"], text["id"])
    await broadcast(app["pages"], store.board, store.page, dict(las, seq=seq), branch=here)
    return dict(las, seq=seq)


def start_recognition(app: web.Application, store: PageStore, lasso_id: str, ids: list[str]) -> None:
    """A lasso's recognition as a background job (invariant 8): nothing waits on it, and each lasso is read once."""
    running: set = app["recognising"]
    key = (store.board, store.page, lasso_id)
    if key in running:
        return
    running.add(key)

    async def job() -> None:
        try:
            await recognise_selection(app, store, ids, lasso_id=lasso_id)
        except Exception:  # noqa: BLE001
            log.exception("recognition of lasso %s failed", lasso_id)
        finally:
            running.discard(key)
    asyncio.create_task(job())


def resume_recognitions(app: web.Application, store: PageStore) -> None:
    """Regions still marked recognising with no job behind them (the server restarted mid-read) are read again."""
    for reg in store.state()["regions"]:
        if reg["state"] == "recognising":
            start_recognition(app, store, reg["lassoId"], reg["strokeIds"])


async def speech_route(request: web.Request) -> web.Response:
    """A recording from the page's talk button: kept beside the page's log and transcribed by `[speech]`, not
    condensed. The answer goes back to the browser, which sends it as a `say`; nothing is logged here."""
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    cfg = request.app["speech"]
    if not cfg:
        return web.json_response({"error": "no speech endpoint configured ([speech] in config/endpoints.toml)"}, status=503)
    cfg = consent.speech_table(cfg)              # [speech], or Whisper on the author's server without consent (invariant 6)
    if isinstance(cfg, consent.Off):
        return web.json_response({"error": str(cfg), "off": "speech"}, status=503)
    wav = await request.read()
    if len(wav) < 44 or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE" or len(wav) > speech.MAX_BYTES:
        return _bad(f"need a WAV recording of at most {speech.MAX_BYTES} bytes")
    pages: Pages = request.app["pages"]
    audio_id = f"au-{int(time.time() * 1000)}-{random_hex(6)}"
    folder = speech.audio_dir(pages.root, board, page)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{audio_id}.wav").write_bytes(wav)
    state = pages.store(board, page).state()
    tr = await speech.transcribe(cfg, request.app["proxy_cfg"], wav, prompt=speech.vocabulary(state))
    if "error" not in tr and not tr["text"].strip():         # nothing said: nothing to send (the model heard silence)
        return web.json_response({"audioId": audio_id, "error": "nothing was heard"}, status=422)
    if "error" in tr:
        log.warning("speech %s/%s: %s", board, page, tr["error"])
        return web.json_response({"audioId": audio_id, "error": tr["error"]}, status=502)
    out = {"audioId": audio_id, "transcript": tr["text"], "model": tr["model"], "seconds": {"transcribe": tr["seconds"]}}
    (folder / f"{audio_id}.json").write_text(json.dumps({**out, "cost": tr.get("cost", 0)}, ensure_ascii=False))
    log.info("speech %s/%s %s: %.2f s: %r", board, page, audio_id, tr["seconds"], out["transcript"][:80])
    return web.json_response(out)


# ---- a page's papers (server/papers.py) ----

def papers_limits(root: Path = ROOT) -> dict:
    import tomllib
    try:
        return tomllib.loads((root / "config" / "budgets.toml").read_text()).get("papers", {})
    except (OSError, ValueError):
        return {}


async def read_capped(request: web.Request, cap: int) -> bytes | None:
    """The body, read as it streams, or None past `cap` bytes: the app's 8 MB cap stays for every other route."""
    if request.content_length is not None and request.content_length > cap:
        return None
    buf = bytearray()
    async for chunk in request.content.iter_chunked(1 << 16):
        buf += chunk
        if len(buf) > cap:
            return None
    return bytes(buf)


async def append_server(app: web.Application, board: str, page: str, ev: dict) -> dict:
    """An event the server writes on a page: validated, logged, broadcast, the margin pushed."""
    store = app["pages"].store(board, page)
    ev = {"board": board, "page": page, "author": "server", "t0": int(time.time() * 1000), **ev}
    why = validate(ev)
    if why:
        raise ValueError(why)
    ev = dict(ev, seq=store.append(ev))
    await broadcast(app["pages"], board, page, ev)
    await push_margin(app, store)
    return ev


def new_paper_id() -> str:
    return f"pa-{int(time.time() * 1000)}-{random_hex(6)}"


async def attach_file(app: web.Application, board: str, page: str, data: bytes, name: str, source: dict) -> tuple[dict, int]:
    """Store the original beside the page's log and append its `paper` event; the same file twice on one page is the same
    paper (a forgotten one comes back). Returns (answer, status)."""
    fmt = page_papers.sniff(data, name)
    if fmt is None:
        return {"error": "not a PDF, PostScript, HTML, DOCX, LaTeX, JPEG or PNG file"}, 415
    digest = page_papers.sha256(data)
    store = app["pages"].store(board, page)
    have = next((p for p in store.state()["papers"] if p.get("sha256") == digest), None)
    if have:
        if have.get("forgotten"):
            await append_server(app, board, page, {"type": "unforget", "id": f"uf-{int(time.time() * 1000)}-{random_hex(6)}", "paperId": have["id"]})
        return {"paperId": have["id"], "ref": have["ref"], "duplicate": True}, 200
    ext = page_papers.EXT_OF[fmt]
    folder = page_papers.papers_dir(app["pages"].root, board, page)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{digest}.{ext}").write_bytes(data)
    ev = await append_server(app, board, page, {"type": "paper", "id": new_paper_id(), "sha256": digest, "ext": ext, "format": fmt,
                                                "name": (name or f"paper.{ext}")[:300], "bytes": len(data), "source": source})
    ref = next((p["ref"] for p in store.state()["papers"] if p["id"] == ev["id"]), None)
    return {"paperId": ev["id"], "ref": ref, "format": fmt, "bytes": len(data)}, 201


async def papers_route(request: web.Request) -> web.Response:
    """POST: a file in the body (its name in `?name=`), or JSON {arxiv} / {url} to fetch (server/papers.py). GET: the page's papers."""
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    app = request.app
    if request.method == "GET":
        return web.json_response({"papers": app["pages"].store(board, page).state()["papers"]})
    if from_driver(request):
        return _bad("a paper is the mathematician's to attach", 403)
    app["checkpoints"].touch()              # an upload is the mathematician's act (R-108)
    acted(app)
    app["storage"].checkpoint()
    cap = int(papers_limits().get("max_mb", 50)) * 2**20
    if request.content_type == "application/json":
        return await fetch_paper_route(request, board, page)
    data = await read_capped(request, cap)
    if data is None:
        return _bad(f"a paper is at most {cap // 2**20} MB", 413)
    if not data:
        return _bad("an empty file")
    answer, status = await attach_file(app, board, page, data, request.query.get("name", ""), {"kind": "upload", "value": request.query.get("name", "")[:300]})
    if status in (200, 201):
        await ensure_driver(app, board, page, int(time.time() * 1000))
    return web.json_response(answer, status=status)


async def fetch_paper_route(request: web.Request, board: str, page: str) -> web.Response:
    """{arxiv: "2502.08624"} or {url: "https://…"}: fetched by the server through the egress gateway, under the literature
    consent, a URL only from a host the author allowed (409 with `ask` names the host to ask about). The `paper` event is
    appended at once, without its file; the fetch runs in the background and its file arrives in a `paperState`."""
    try:
        body = await request.json()
    except ValueError:
        return _bad("the body is not JSON")
    if not consent.load().get("literature"):
        return web.json_response({"error": "literature search is off: a paper is not fetched from outside; turn it on in the gear, "
                                           "or download the file and drop it here", "off": "literature"}, status=403)
    from proxy.egress import url_problem
    arxiv, url = str(body.get("arxiv") or "").strip(), str(body.get("url") or "").strip()
    if arxiv:
        m = page_papers.ARXIV_ID.match(arxiv)
        if not m:
            return _bad("an arXiv identifier such as 2502.08624 or math/0601001")
        source = {"kind": "arxiv", "value": m.group(1)}
        name = f"arXiv:{m.group(1)}"
    elif url:
        why = url_problem(url)
        if why:
            return _bad(why)
        host = (urllib_parse.urlsplit(url).hostname or "").lower()
        if host not in consent.paper_domains():
            return web.json_response({"error": f"papers are not fetched from {host} unless you allow it", "ask": host}, status=409)
        source, name = {"kind": "url", "value": url[:500]}, url.rsplit("/", 1)[-1][:300] or host
    else:
        return _bad("give arxiv or url")
    ev = await append_server(request.app, board, page, {"type": "paper", "id": new_paper_id(), "name": name, "source": source})
    ref = next((p["ref"] for p in request.app["pages"].store(board, page).state()["papers"] if p["id"] == ev["id"]), None)
    start_fetch(request.app, board, page, ev["id"], source)
    return web.json_response({"paperId": ev["id"], "ref": ref, "state": "fetching"}, status=202)


def start_fetch(app: web.Application, board: str, page: str, paper_id: str, source: dict) -> None:
    task = asyncio.create_task(fetch_paper(app, board, page, paper_id, source))
    app["papers_io"]["fetches"].add(task)
    task.add_done_callback(app["papers_io"]["fetches"].discard)


REDIRECTED = re.compile(r"redirect to a host outside the service: ([A-Za-z0-9.-]+)")


async def fetch_paper(app: web.Application, board: str, page: str, paper_id: str, source: dict) -> None:
    """The fetch itself: arXiv's source, else its PDF; or the URL. Then stored as an upload is; the same file already on
    the page makes this one a duplicate of it."""
    eg = app["papers_io"].get("egress") or Egress()

    def state(**kw):
        return append_server(app, board, page, {"type": "paperState", "id": f"ps-{int(time.time() * 1000)}-{random_hex(6)}", "paperId": paper_id, **kw})
    try:
        if source["kind"] == "arxiv":
            r = await asyncio.to_thread(eg.paper, "arxiv", source["value"], "source")
            if r.get("status") != 200 or page_papers.sniff(r.get("body") or b"") is None:
                r = await asyncio.to_thread(eg.paper, "arxiv", source["value"], "pdf")
        else:
            r = await asyncio.to_thread(eg.fetch_url, source["value"])
        if r.get("status") != 200:
            err = r.get("error") or f"status {r.get('status')}"
            m = REDIRECTED.search(err)
            if m:
                err = f"the site sent it on to {m.group(1)}, which you have not allowed; allow it in the gear (Literature search) and tap Retry"
            raise RuntimeError(err)
        data = r["body"]
        fmt = page_papers.sniff(data, source["value"])
        if fmt is None:
            raise RuntimeError(f"what came back is not a paper the workspace reads ({r.get('type') or 'unknown type'})")
        digest = page_papers.sha256(data)
        have = next((p for p in app["pages"].store(board, page).state()["papers"] if p.get("sha256") == digest and p["id"] != paper_id), None)
        if have:
            await state(state="duplicate", of=have["id"])
            return
        ext = page_papers.EXT_OF[fmt]
        folder = page_papers.papers_dir(app["pages"].root, board, page)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{digest}.{ext}").write_bytes(data)
        await state(state="queued", sha256=digest, ext=ext, format=fmt, bytes=len(data))
        await ensure_driver(app, board, page, int(time.time() * 1000))
    except Exception as e:  # noqa: BLE001
        log.warning("%s/%s paper %s: fetch failed: %s", board, page, paper_id, e)
        with contextlib.suppress(Exception):
            await state(state="failed", error=f"not fetched: {e}"[:600])


async def fail_cut_fetches(app: web.Application) -> None:
    """At startup: a fetch the last server was running when it stopped ends failed, with Retry, instead of fetching for good
    (a job a restart cut off ends on the row's warning sign)."""
    pages: Pages = app["pages"]
    for d in sorted(pages.root.glob("*/*.papers")):
        board, page = d.parent.name, d.name.removesuffix(".papers")
        if not (valid_name(board) and valid_name(page)) or not (d.parent / f"{page}.jsonl").exists():
            continue
        for p in pages.store(board, page).state().get("papers", []):
            if p.get("state") == "fetching":
                with contextlib.suppress(Exception):
                    await append_server(app, board, page, {"type": "paperState", "id": f"ps-{int(time.time() * 1000)}-{random_hex(6)}",
                                                           "paperId": p["id"], "state": "failed",
                                                           "error": "the workspace restarted while it was being fetched; tap Retry"})


# ---- a page's sources (server/page_sources.py, R-289) ----

def sources_limits(root: Path = ROOT) -> dict:
    import tomllib
    try:
        got = tomllib.loads((root / "config" / "budgets.toml").read_text()).get("sources", {})
    except (OSError, ValueError):
        got = {}
    return {"max_members": int(got.get("max_members", 20_000)), "max_bytes": int(got.get("unpacked_mb", 200)) * 2**20,
            "max_packed": int(got.get("packed_mb", 7.5) * 10**6)}


class SourceFailed(Exception):
    def __init__(self, reason: str, words: str):
        super().__init__(words)
        self.reason = reason


def start_source(app: web.Application, board: str, page: str, ev: dict) -> None:
    task = asyncio.create_task(fetch_source(app, board, page, ev))
    app["papers_io"]["fetches"].add(task)
    task.add_done_callback(app["papers_io"]["fetches"].discard)


async def unpack_source(app: web.Application, data: bytes, under: str, limits: dict) -> tuple[bytes, dict]:
    """The archive unpacked in this installation's own sandbox (corpus/parsers/unpack.py): (its checked files repacked,
    the manifest), or SourceFailed. Fail closed: no sandbox, no unpacking."""
    import base64
    from corpus.parse import program
    sb = app["papers_io"].get("sandbox") or report_sandbox(app)
    if sb is None:
        raise SourceFailed("sandbox", "an archive is unpacked only in this computer's sandbox, and it is not running")
    job = json.dumps({**limits, "under": under}).encode()
    rep = await sb.run(program("unpack"), wall_s=180, files={"archive": data, "job.json": job})
    files = rep.get("files") or {}
    try:
        made = json.loads(base64.b64decode(files["manifest.json"])) if files.get("manifest.json") else None
    except ValueError:
        made = None
    if made is None:
        why = (rep.get("stderr") or rep.get("error") or "").strip().splitlines()
        raise SourceFailed("unpack", f"the sandbox did not unpack it: exit {rep.get('exit')}, killed {rep.get('killed')}: {(why[-1] if why else '')[-200:]}")
    if made.get("refused"):
        raise SourceFailed("refused-archive", f"the archive was refused: {made['refused']}")
    if not files.get("checked.tar.gz"):
        raise SourceFailed("unpack", "the sandbox handed back no files")
    return base64.b64decode(files["checked.tar.gz"]), made


async def fetch_source(app: web.Application, board: str, page: str, ev: dict) -> None:
    """The fetch a tap asked for (R-289): the commit a ref is at, then the file or the archive at that commit from the
    repository host, or the URL through the research fetch route; an archive unpacked in the sandbox; the files kept
    under the page's sources. Every failure is said on the source with its reason, never a source without files."""
    from proxy.egress import load_config as egress_config
    eg = app["papers_io"].get("egress") or Egress()
    limits = sources_limits()
    store = app["pages"].store(board, page)
    d = page_sources.source_dir(app["pages"].root, board, page, ev["id"])

    def state(**kw):
        return append_server(app, board, page, {"type": "sourceState", "id": f"ss-{int(time.time() * 1000)}-{random_hex(6)}",
                                                "sourceId": ev["id"], **kw})
    commit = None
    try:
        cfg = egress_config()
        r = page_sources.resolve(cfg, ev["url"])
        if isinstance(r, str):
            raise SourceFailed("url", r)
        if r["route"] == "repository":
            svc = page_sources.repositories(cfg)[r["service"]]
            what = f"{r['owner']}/{r['repo']} on {r['machine']}"
            if r.get("ref") and page_sources.COMMIT.match(r["ref"]):
                commit = r["ref"]
            else:
                h = await asyncio.to_thread(eg.repo, r["service"], "head", r["owner"], r["repo"], ref=r.get("ref") or "HEAD")
                if h.get("status") != 200:
                    reason, words = page_sources.failure(h, f"the commit of {r.get('ref') or 'the default branch'} of {what}")
                    if reason == "not-found" and r.get("ref"):
                        words += "; a branch whose name holds a / is not read from a link: give the link at a commit"
                    raise SourceFailed(reason, words)
                commit = page_sources.head_commit(h["body"], svc.get("head_sha", "sha"))
                if commit is None:
                    raise SourceFailed("head", f"{r['machine']} did not say which commit {r.get('ref') or 'the default branch'} is at")
            got, under = None, None
            if r["kind"] in ("file", "either"):
                f = await asyncio.to_thread(eg.repo, r["service"], "file", r["owner"], r["repo"], commit=commit, path=r["path"])
                if f.get("status") == 200:
                    got = (posixpath_name(r["path"]), f["body"])
                elif not (f.get("status") == 404 and r["kind"] == "either"):
                    raise SourceFailed(*page_sources.failure(f, f"the file {r['path']} of {what}"))
            if got is None:
                under = r.get("path") or ""
                await state(state="unpacking", commit=commit)
                a = await asyncio.to_thread(eg.repo, r["service"], "archive", r["owner"], r["repo"], commit=commit)
                if a.get("status") != 200:
                    raise SourceFailed(*page_sources.failure(a, f"the archive of {what}"))
                packed, made = await unpack_source(app, a["body"], under, limits)
                await asyncio.to_thread(page_sources.keep, d, packed, made, max_members=limits["max_members"], max_bytes=limits["max_bytes"])
            else:
                made = await asyncio.to_thread(keep_one, d, got[0], got[1])
        else:
            res = await asyncio.to_thread(eg.fetch_page, ev["url"])
            if res.get("status") != 200:
                raise SourceFailed(*page_sources.failure(res, f"the page at {ev['url'][:200]}"))
            body = res["body"]
            if page_sources.is_archive(body):
                await state(state="unpacking")
                packed, made = await unpack_source(app, body, "", limits)
                await asyncio.to_thread(page_sources.keep, d, packed, made, max_members=limits["max_members"], max_bytes=limits["max_bytes"])
            elif (res.get("type") or "").startswith("text/html") and page_sources.GO_IMPORT.search(body[:200_000]):
                raise SourceFailed("repository-page", "this is a repository's web page on a host the workspace has no entry for: "
                                   "it would fetch the page, not the files. Ask for the link of its archive (often …/archive/<branch>.tar.gz "
                                   "or a .zip) or of the file itself")
            else:
                made = await asyncio.to_thread(keep_one, d, page_sources.file_name(res.get("url") or ev["url"], res.get("type") or ""), body)
        files = made.get("files") or []
        lic = [{"path": x["path"], "line": next((ln.strip() for ln in (x.get("text") or "").splitlines() if ln.strip()), "")[:200]}
               for x in made.get("licences") or []]
        ended = int(time.time() * 1000)
        await state(state="ready", **({"commit": commit} if commit else {}), files=len(files), bytes=sum(f["bytes"] for f in files),
                    leftOut=int(made.get("leftOutCount") or 0), **({"licences": lic} if lic else {}))
        await wake_for_source(app, board, page, ev, ended)
    except Exception as e:  # noqa: BLE001
        reason = e.reason if isinstance(e, SourceFailed) else "error"
        if not isinstance(e, SourceFailed):
            log.warning("%s/%s source %s: fetch failed: %s", board, page, ev["id"], e)
        with contextlib.suppress(Exception):
            await state(state="failed", reason=reason, error=f"not fetched: {e}"[:600], **({"commit": commit} if commit else {}))
        with contextlib.suppress(Exception):
            await wake_for_source(app, board, page, ev, int(time.time() * 1000) - 5000)
        if reason in ("consent", "zone"):
            with contextlib.suppress(Exception):
                await consent_notice(app, store, ev, "web_research", "A source was not fetched.")
        elif reason == "repository-page":
            with contextlib.suppress(Exception):
                await source_notice(app, store, ev, f"The link {ev['url'][:300]} is a repository's web page on a host the workspace "
                                    "has no entry for, so it was not fetched: it would have been the page, not the files. Give me the "
                                    "link of its archive (often ending in /archive/<branch>.tar.gz or .zip), or of the file itself.")


async def wake_for_source(app: web.Application, board: str, page: str, ev: dict, ended: int) -> None:
    """A fetch the Chair proposed has ended, fetched or not: the page's driver goes on with the Chair's task, as when the
    jobs a reply started have ended (R-289); the mathematician does not have to ask it to."""
    if ev.get("via") == "chair":
        await ensure_driver(app, board, page, ended)


def posixpath_name(path: str) -> str:
    return path.strip("/") or "file"


def keep_one(d: Path, name: str, data: bytes) -> dict:
    """One fetched file kept as a source of one file, with its manifest."""
    import hashlib
    f = (d / "files" / name).resolve()
    if not str(f).startswith(str((d / "files").resolve()) + "/"):
        raise SourceFailed("url", f"the file's path leaves the source: {name[:100]}")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data)
    made = {"files": [{"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}], "leftOut": [], "leftOutCount": 0,
            "licences": []}
    (d / "manifest.json").write_text(json.dumps(made))
    return made


async def source_notice(app: web.Application, store, ev: dict, text: str) -> None:
    """The Chair's notice about a source the workspace did not fetch (R-289): written by code, once per source."""
    said = {"id": f"notice-source-{ev['id']}", "type": "chair", "author": "chair", "role": "notice", "sourceId": ev["id"], "text": text,
            "board": ev["board"], "page": ev["page"], "t0": int(time.time() * 1000)}
    if said["id"] in store.seqs:
        return
    seq = store.append(said)
    await broadcast(app["pages"], ev["board"], ev["page"], dict(said, seq=seq))


async def fail_cut_sources(app: web.Application) -> None:
    """At startup: a source the last server was fetching when it stopped ends failed, as a paper's fetch does."""
    pages: Pages = app["pages"]
    for d in sorted(pages.root.glob("*/*.sources")):
        board, page = d.parent.name, d.name.removesuffix(".sources")
        if not (valid_name(board) and valid_name(page)) or not (d.parent / f"{page}.jsonl").exists():
            continue
        for s in pages.store(board, page).state().get("sources", []):
            if s.get("state") in ("fetching", "unpacking"):
                with contextlib.suppress(Exception):
                    await append_server(app, board, page, {"type": "sourceState", "id": f"ss-{int(time.time() * 1000)}-{random_hex(6)}",
                                                           "sourceId": s["id"], "state": "failed", "reason": "restart",
                                                           "error": "the workspace restarted while it was being fetched; ask the Chair again"})


def source_of(request: web.Request) -> tuple[str, str, dict, Path] | web.Response:
    board, page, sid = request.match_info["board"], request.match_info["page"], request.match_info["id"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    src = next((s for s in request.app["pages"].store(board, page).state().get("sources", []) if s["id"] == sid or s.get("ref") == sid), None)
    if src is None:
        return _bad("no such source on this page", 404)
    return board, page, src, page_sources.source_dir(request.app["pages"].root, board, page, src["id"])


async def sources_route(request: web.Request) -> web.Response:
    """GET: the page's sources, as folded."""
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    return web.json_response({"sources": request.app["pages"].store(board, page).state().get("sources", [])})


async def source_files(request: web.Request) -> web.Response:
    """GET: a ready source's files (path, bytes, sha256), those under `under` when given, and what was left out."""
    got = source_of(request)
    if isinstance(got, web.Response):
        return got
    _, _, src, d = got
    made = page_sources.manifest(d)
    under = (request.query.get("under") or "").strip("/")
    files = [f for f in made.get("files") or [] if not under or f["path"] == under or f["path"].startswith(under + "/")]
    return web.json_response({"source": {k: src.get(k) for k in ("id", "ref", "url", "commit", "state", "error")}, "files": files,
                              "leftOut": made.get("leftOut") or [], "licences": [x.get("path") for x in made.get("licences") or []]})


async def source_file(request: web.Request) -> web.Response:
    """GET ?path=: one kept file's text (a binary or a file over page_sources.FILE_TEXT_MAX is said, not sent)."""
    got = source_of(request)
    if isinstance(got, web.Response):
        return got
    _, _, src, d = got
    data = page_sources.read(d, request.query.get("path", ""))
    if data is None:
        return _bad(f"{src['ref']} has no file {request.query.get('path', '')[:200]!r}; source.list names its files", 404)
    txt = page_sources.text_of(data)
    if txt is None:
        return web.json_response({"path": request.query["path"], "bytes": len(data), "text": None,
                                  "why": "not text, or more than 2 MB: it is listed, not read"})
    return web.json_response({"path": request.query["path"], "bytes": len(data), "text": txt})


async def source_grep(request: web.Request) -> web.Response:
    """GET ?text=&under=: the lines of a source's text files that contain the text (plain text, any case)."""
    got = source_of(request)
    if isinstance(got, web.Response):
        return got
    _, _, _, d = got
    needle = request.query.get("text", "")
    if not needle.strip() or len(needle) > 200:
        return _bad("the text to look for: one to 200 characters")
    lines, n = await asyncio.to_thread(page_sources.grep, d, needle, request.query.get("under", ""))
    return web.json_response({"lines": lines, "matches": n})


def paper_of(request: web.Request) -> tuple[str, str, dict] | web.Response:
    board, page, pid = request.match_info["board"], request.match_info["page"], request.match_info["id"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    paper = next((p for p in request.app["pages"].store(board, page).state()["papers"] if p["id"] == pid or p.get("ref") == pid), None)
    if paper is None:
        return _bad("no such paper on this page", 404)
    return board, page, paper


MIME = {"pdf": "application/pdf", "ps": "application/postscript", "html": "text/html", "docx":
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "tar": "application/octet-stream",
        "jpg": "image/jpeg", "png": "image/png"}


async def paper_file(request: web.Request) -> web.StreamResponse:
    """The original, as an attachment that cannot run in the page's origin: an HTML paper must never open the page's socket."""
    got = paper_of(request)
    if isinstance(got, web.Response):
        return got
    board, page, paper = got
    f = page_papers.file_of(request.app["pages"].root, board, page, paper)
    if f is None or not f.exists():
        return _bad("the paper's file is not here (still being fetched?)", 404)
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", paper.get("name") or f.name)[:120] or f.name
    return web.FileResponse(f, headers={"Content-Type": MIME.get(paper.get("ext"), "application/octet-stream"),
                                        "Content-Disposition": f'attachment; filename="{name}"',
                                        "Content-Security-Policy": "sandbox", "X-Content-Type-Options": "nosniff"})


async def paper_retry(request: web.Request) -> web.Response:
    got = paper_of(request)
    if isinstance(got, web.Response):
        return got
    board, page, paper = got
    request.app["checkpoints"].touch()
    acted(request.app)
    fetched = bool(paper.get("sha256"))
    await append_server(request.app, board, page, {"type": "paperState", "id": f"ps-{int(time.time() * 1000)}-{random_hex(6)}",
                                                    "paperId": paper["id"], "state": "queued" if fetched else "fetching"})
    if fetched:
        await ensure_driver(request.app, board, page, int(time.time() * 1000))
    else:
        start_fetch(request.app, board, page, paper["id"], paper["source"])
    return web.json_response({"paperId": paper["id"], "state": "queued" if fetched else "fetching"})


async def paper_pages(request: web.Request) -> web.Response:
    """The driver hands over a paper's parsed pages (and its reading, page by page): the server writes the index file the
    page's search and the passage check read (corpus/index.py with the page's root). From this machine's agents only."""
    if not from_driver(request):
        return _bad("a paper's pages are written by the page's driver", 403)
    got = paper_of(request)
    if isinstance(got, web.Response):
        return got
    board, page, paper = got
    data = await read_capped(request, 64 * 2**20)
    try:
        body = json.loads(data or b"")
    except ValueError:
        return _bad("the body is not JSON")
    pages_ = body.get("pages") if isinstance(body, dict) else None
    if not (isinstance(pages_, list) and all(isinstance(p, dict) and isinstance(p.get("page"), int) and isinstance(p.get("text"), str)
                                             and isinstance(p.get("paragraphs"), list) for p in pages_)):
        return _bad("pages: [{page, text, paragraphs}]")
    folder = page_papers.index_dir(request.app["pages"].root, board, page)
    folder.mkdir(parents=True, exist_ok=True)
    out = inside(folder, f"{paper['id']}.json")
    doc = {"id": paper["id"], "title": body.get("title") or paper.get("name"), "authors": body.get("authors") or [],
           "meta": body.get("meta") or {}, "pages": pages_}
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False))
    tmp.replace(out)
    corpus_index.forget(paper["id"], folder)
    return web.json_response({"paperId": paper["id"], "pages": len(pages_)})


async def papers_search(request: web.Request) -> web.Response:
    """Paragraphs of the page's papers (BM25 of corpus/index.py on the page's root): what `paper.search` reads."""
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    st = request.app["pages"].store(board, page).state()
    live = {p["id"]: p for p in page_papers.live(st["papers"])}
    want = request.query.get("paper")
    if want:
        p = page_papers.by_ref(st["papers"], want)
        if p is None or p["id"] not in live:
            return _bad(f"no paper {want} to read on this page", 404)
        ids = [p["id"]]
    else:
        ids = list(live)
    root = page_papers.index_dir(request.app["pages"].root, board, page)
    hits = corpus_index.search(request.query.get("q", ""), k=min(int(request.query.get("k", "8") or 8), 20), papers=ids, root=root) if ids else []
    for h in hits:
        h["ref"] = live[h["paperId"]]["ref"]
    return web.json_response({"hits": hits})


async def paper_cites(request: web.Request) -> web.Response:
    """The arXiv ids a page's paper cites (its references, its text): what the Librarian may fetch to its own shelf on a
    Literature tap."""
    got = paper_of(request)
    if isinstance(got, web.Response):
        return got
    board, page, paper = got
    idx = corpus_index.load(paper["id"], page_papers.index_dir(request.app["pages"].root, board, page)) or {}
    own = ((paper.get("identified") or {}).get("arxiv") or "").split("v")[0]
    text = "\n".join(p.get("text", "") for p in idx.get("pages") or []) + "\n" + "\n".join((idx.get("meta") or {}).get("references") or [])
    ids = list(dict.fromkeys(m.group(1) for m in re.finditer(r"(?:arXiv:\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5})", text, re.I)))
    return web.json_response({"ref": paper.get("ref"), "arxiv": [i for i in ids if i != own][:40]})


async def paper_at(request: web.Request) -> web.Response:
    """A part of one paper in full: a result by its label ("Lemma 4.1"), a section ("§2" or "Section 2"), or a page
    ("p. 7"); what `paper.get` reads."""
    got = paper_of(request)
    if isinstance(got, web.Response):
        return got
    board, page, paper = got
    idx = corpus_index.load(paper["id"], page_papers.index_dir(request.app["pages"].root, board, page))
    if not idx:
        return _bad("this paper has not been read yet", 404)
    part = page_papers.part_of(idx, request.query.get("at", ""), outline=paper.get("outline"))
    if part is None:
        return _bad(f"no {request.query.get('at')!r} in {paper.get('ref')}; ask for a result by its label, a section or a page", 404)
    return web.json_response({"ref": paper.get("ref"), **part})


async def paper_results(request: web.Request) -> web.Response:
    """A paper's numbered results, each statement in full (client/results.html)."""
    got = paper_of(request)
    if isinstance(got, web.Response):
        return got
    board, page, paper = got
    outline = paper.get("outline") or {}
    idx = corpus_index.load(paper["id"], page_papers.index_dir(request.app["pages"].root, board, page)) or {}
    results = page_papers.results_of(idx, outline)
    return web.json_response({"ref": paper.get("ref"), "name": paper.get("name"), "title": paper.get("title") or idx.get("title"),
                              "authors": paper.get("authors") or idx.get("authors") or [], "results": results,
                              "notFound": outline.get("notFound") or []})


def random_hex(n: int) -> str:
    import secrets
    return secrets.token_hex(n)


async def recognise_route(request: web.Request) -> web.Response:
    """The same reading on demand, without a region (the bench and the tests); the browser's lasso goes over
    the WebSocket and the server starts the reading itself."""
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    body = await request.json()
    ids, kind = body.get("strokeIds"), body.get("kind")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        return _bad("need strokeIds: [str]")
    if kind is not None and kind not in ("expression", "group", "diagram"):
        return _bad("kind must be expression, group or diagram")
    store = request.app["pages"].store(board, page)
    status, out = await recognise_selection(request.app, store, ids, kind=kind)
    return web.json_response(out, status=status)


async def render_route(request: web.Request) -> web.Response:
    """PNG of the given strokes, the image the Conjecturer sees together with the recognised text (R-29)."""
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    body = await request.json()
    ids = body.get("strokeIds")
    if not isinstance(ids, list) or not ids:
        return _bad("need strokeIds")
    present = {s["id"]: s for s in request.app["pages"].store(board, page).state()["strokes"]}
    strokes = [present[i] for i in ids if i in present]
    if not strokes:
        return _bad("none of those strokes exist", 404)
    g = group(strokes, [s["id"] for s in strokes])
    png, _ = render(typeset.render_strokes([present[i] for i in g.ids]), g.row_height)
    return web.Response(body=png, content_type="image/png")


async def spawn_driver(app: web.Application, board: str, page: str, since: int, branch: str = history.MAIN) -> asyncio.subprocess.Process:
    """One driver process for the page (for a branch's working copy, one of its own), logged and pid-filed like
    `stevinctl agents start` does, so `stevinctl agents` sees it. `since` (server ms) is the event that called for it: the driver reads
    lassos from then on, not a page's history."""
    idle = str(int(app.get("agents_idle_s", 1800)))
    (ROOT / "logs").mkdir(exist_ok=True)
    (ROOT / ".run").mkdir(exist_ok=True)
    tag = page if branch == history.MAIN else f"{page}@{re.sub(r'[^A-Za-z0-9_-]+', '-', branch)[:40]}"
    logf = open(ROOT / "logs" / f"agents-{board}-{tag}.log", "ab")     # noqa: SIM115  (the process keeps it)
    proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "agents.driver", "--board", board, "--page", page, "--idle", idle,
                                                "--since", str(int(since)), *(["--branch", branch] if branch != history.MAIN else []),
                                                cwd=str(ROOT), stdout=logf, stderr=asyncio.subprocess.STDOUT)
    (ROOT / ".run" / f"agents-{board}-{tag}.pid").write_text(str(proc.pid))
    log.info("%s/%s driver started (pid %d, idle %s s%s)", board, page, proc.pid, idle, "" if branch == history.MAIN else f", branch {branch}")
    t = asyncio.create_task(watch_driver(app, board, page, proc, branch))
    app["pages"].rechecks.add(t)
    t.add_done_callback(app["pages"].rechecks.discard)
    return proc


DRIVER_STOPPED_ON_PURPOSE = (0, -signal.SIGTERM, -signal.SIGINT)      # idle, a session over, stevinctl stop, restart.sh


async def watch_driver(app: web.Application, board: str, page: str, proc, branch: str = history.MAIN) -> None:
    """A driver that fell: every lane still at work on the page and every region still being read ends on an
    error note, so their rows show the warning sign instead of blinking for good, and the log view opens where it fell."""
    rc = await proc.wait()
    if rc not in DRIVER_STOPPED_ON_PURPOSE:
        await driver_fell(app, board, page, f"the page's driver stopped (exit {rc}); its own log is logs/agents-{board}-{page}.log", branch=branch)
    elif left_open(app["pages"].store(board, page).state(branch)):
        # a stop on purpose leaves nothing at work, unless its socket was dropped under it (the server missed the
        # heartbeat and the driver ended cleanly, its searches and queued rows still open)
        await driver_fell(app, board, page, f"the page's driver ended (exit {rc}) with work still open, its socket to the server lost; "
                          f"its own log is logs/agents-{board}-{page}.log", text="stopped: the driver ended", branch=branch)


async def driver_fell(app: web.Application, board: str, page: str, why: str, text: str = "stopped: the driver fell",
                      branch: str = history.MAIN) -> int:
    """Close what the fallen driver left open, with `why` as the error. Returns how many notes were written."""
    stevinlog.write(why, level="error", board=board, page=page)
    store = app["pages"].store(board, page)
    st = store.state(branch)
    base = {"type": "progress", "board": board, "page": page, "author": "server", "text": text, "done": True, "error": why}
    notes = [{**base, "id": f"pg-{int(time.time() * 1000)}-{i}", "t0": int(time.time() * 1000), "claimId": c["id"], "lane": n.get("lane") or "",
              "agent": n.get("agent") or "agent"}
             for i, (c, n) in enumerate((c, n) for c in st["claims"] for n in (c.get("record") or {}).get("notes") or [])]
    notes += [{**base, "id": f"pg-{int(time.time() * 1000)}-r{i}", "t0": int(time.time() * 1000), "claimId": "", "recognitionId": r["recognitionId"],
               "agent": "Conjecturer"}
              for i, r in enumerate(r for r in st.get("regions", []) if r.get("state") == "conjecturing" and r.get("recognitionId"))]
    notes += [{**base, "id": f"pg-{int(time.time() * 1000)}-p{i}", "t0": int(time.time() * 1000), "claimId": "", "paperId": p["id"],
               "lane": "papers", "agent": "Librarian"}
              for i, p in enumerate(p for p in st.get("papers", []) if p.get("state") == "reading" and not p.get("forgotten"))]
    for ev in notes:
        if not ev.get("lane"):
            ev.pop("lane", None)
        await broadcast(app["pages"], board, page, dict(ev, seq=store.append(ev)))
    for r in st.get("reports") or []:          # a report being written ends failed, and says why
        if r.get("status") == "running":
            ev = {"type": "report", "id": f"rs-{int(time.time() * 1000)}-{random_hex(6)}", "board": board, "page": page, "author": "server",
                  "t0": int(time.time() * 1000), "reportId": r["id"], "status": "failed", "error": f"{why}; tap Report again"[:600]}
            await broadcast(app["pages"], board, page, dict(ev, seq=store.append(ev)))
            notes.append(ev)
    if notes:
        await push_margin(app, store)
    return len(notes)


def left_open(st: dict) -> bool:
    """A lane at work on a claim, or a region being read: what a driver that went leaves open."""
    return (any((c.get("record") or {}).get("notes") for c in st["claims"])
            or any(r.get("state") == "conjecturing" and r.get("recognitionId") for r in st.get("regions", []))
            or any(p.get("state") == "reading" and not p.get("forgotten") for p in st.get("papers", []))
            or any(r.get("status") == "running" for r in st.get("reports", [])))


def driver_alive(pid_file: Path) -> bool:
    """The pid file names a driver that is still running: the process exists, is agents.driver (after a boot the
    number may belong to anything) and runs in this checkout (a worktree slot's driver has the same command line)."""
    try:
        pid = int(pid_file.read_text().strip())
    except (OSError, ValueError):
        return False
    try:
        return (b"agents.driver" in Path(f"/proc/{pid}/cmdline").read_bytes()
                and Path(f"/proc/{pid}/cwd").resolve() == ROOT.resolve())
    except OSError:
        return False


def pid_file_page(pages_root: Path, pid_file: Path) -> tuple[str, str] | None:
    """agents-<board>-<page>.pid as (board, page), the split that names a page on disk (a board may hold hyphens)."""
    name = pid_file.stem.removeprefix("agents-")
    for i in [i for i, ch in enumerate(name) if ch == "-"][::-1]:
        board, page = name[:i], name[i + 1:]
        if valid_name(board) and valid_name(page) and inside(pages_root, board, f"{page}.jsonl").is_file():
            return board, page
    return None


async def close_orphans(app: web.Application, run_dir: Path) -> int:
    """At startup: a page whose driver's pid file names no running driver had its driver stopped with the last
    server, by a power cut, a crash or a kill, and nothing wrote its end. Every lane it left at work ends on an error note,
    as driver_fell does for a driver that falls under a running server, so the row shows its warning sign instead of a
    wait that counts up for good (invariant 8). The pid file goes with it. Returns how many notes were written."""
    pages: Pages = app["pages"]
    written = 0
    for f in sorted(run_dir.glob("agents-*.pid")):
        if driver_alive(f):
            continue
        key = pid_file_page(pages.root, f)
        if key is not None and left_open(pages.store(*key).state()):
            try:
                written += await driver_fell(app, *key, "the page's driver was gone when the workspace server started (a power cut, a crash or a kill); "
                                             f"its own log is logs/agents-{key[0]}-{key[1]}.log", text="stopped: the workspace restarted")
            except Exception as e:  # noqa: BLE001  (one damaged page must not keep the others open)
                log.warning("%s/%s: closing what its driver left open failed: %s", *key, e)
                continue
        f.unlink(missing_ok=True)
    return written


def acted(app: web.Application) -> None:
    """The mathematician acted now (R-143): what /api/idle counts from, beside the spending and storage checkpoints."""
    app["last_action"][0] = time.time()


def busy_pages(app: web.Application) -> list[dict]:
    """The pages with a job at work: a running driver, and a lane, a reading, a report or a Chair answer still open. Only
    those pages are folded; a driver idling until its own timeout is no job."""
    pages: Pages = app["pages"]
    out = []
    for f in sorted(app["run_dir"].glob("agents-*.pid")):
        if not driver_alive(f):
            continue
        key = pid_file_page(pages.root, f)
        if key is None:
            continue
        st = pages.store(*key).state()
        why = [w for w, on in (("work", left_open(st)), ("chair", updates.chair_pending(st))) if on]
        if why:
            out.append({"board": key[0], "page": key[1], "why": why})
    return out


async def idle_route(request: web.Request) -> web.Response:
    """Whether this installation may be updated now (R-143, hosted/update.sh --when-idle): seconds since the mathematician
    last acted (since the server started, before any action), and the pages with a job at work."""
    app = request.app
    return web.json_response({"commit": app.get("commit"), "idleS": round(time.time() - app["last_action"][0]),
                              "busy": busy_pages(app)})


async def changes_route(request: web.Request) -> web.Response:
    """GET what changed since the notice was last dismissed (R-143); POST {"commit"} dismisses it, for the version
    running now only, so a notice read before a later update cannot hide that update."""
    app = request.app
    head = app.get("commit")
    if request.method == "POST":
        try:
            body = await request.json()
        except ValueError:
            body = {}
        if not head or (body or {}).get("commit") != head:
            return _bad("only the version running now can be marked as seen", 409)
        updates.write_seen(app["run_dir"], head)
    seen = updates.read_seen(app["run_dir"])
    return web.json_response({"commit": head, "seen": seen, **updates.changes(app["git_root"], seen, head),
                              "release": updates.release_at(app["git_root"], head)})


def releases_on(app: web.Application) -> bool:
    """The check for updates runs here (R-268): not on a hosted account, and only under its consent, read every time."""
    return not releases.hosted(app["config"]) and consent.load().get("updates") is True


def check_releases(app: web.Application, now: float | None = None) -> None:
    """Asks the gateway for Stevin's releases when a day has passed since the last answer (an hour after a failure)."""
    if not releases_on(app):
        return
    now = time.time() if now is None else now
    if not releases.due(releases.read_state(app["run_dir"]), now):
        return
    repo = release_update.repository(app["git_root"])
    if repo:
        releases.write_state(app["run_dir"], releases.ask(app.get("release_egress") or Egress(), repo, now))


async def watch_releases(app: web.Application) -> None:
    await asyncio.sleep(30)                    # after the start's own work
    while True:
        try:
            await asyncio.to_thread(check_releases, app)
        except Exception as e:  # noqa: BLE001
            log.warning("releases: the check failed: %s: %s", type(e).__name__, e)
        await asyncio.sleep(600)


async def release_route(request: web.Request) -> web.Response:
    """GET the notice of a release after this installation's (R-268): {} when there is none, or the check is not on here;
    POST {"tag"} dismisses that release's notice, on the server, so that every device shows it once."""
    app = request.app
    if not releases_on(app):
        return web.json_response({})
    def now_notice() -> dict:
        return releases.notice(app["run_dir"], release_update.version(app["git_root"]), app["git_root"], app["wsl"])
    if request.method == "POST":
        try:
            body = await request.json()
        except ValueError:
            body = {}
        n = now_notice()
        if not n or (body or {}).get("tag") != n["tag"]:
            return _bad("only the release the notice names can be dismissed", 409)
        releases.write_seen(app["run_dir"], n["tag"])
    return web.json_response(now_notice())


async def ensure_driver(app: web.Application, board: str, page: str, since: int, *, recheck: bool = True,
                        branch: str = history.MAIN) -> None:
    """The first lasso or tap on a page without a driver starts one (invariant 8: the agents are there when the
    mathematician asks), and again after a driver went idle. Not on merely opening a page: a driver reads and
    spends, and an old page's history is not re-read; `since` is the event's server clock."""
    if not app.get("autostart"):
        return
    pages: Pages = app["pages"]
    key = (board, page) if branch == history.MAIN else (board, page, branch)    # one driver per branch's working copy
    proc = pages.drivers.get(key)
    if key in pages.starting:
        # Two triggers at once, one driver: a lasso and its reading call this together, since typed text is read at once
        # (two drivers would start 1 ms apart and the Conjecturer write every row twice).
        return
    if pages.agent_count(board, page, branch) > 0 or (proc is not None and proc.returncode is None):
        # A driver whose session is just over may be on its way out while this trigger arrives: look once more, shortly, and
        # start a fresh one for this very trigger if it went (the driver retires between triggers, agents/driver.py).
        if not recheck:
            return
        async def again() -> None:
            await asyncio.sleep(app.get("driver_recheck_s", 4.0))
            await ensure_driver(app, board, page, since, recheck=False, branch=branch)
        t = asyncio.create_task(again())
        pages.rechecks.add(t)
        t.add_done_callback(pages.rechecks.discard)
        return
    pages.starting.add(key)
    try:
        pages.drivers[key] = await app["spawn_driver"](app, board, page, since, **({"branch": branch} if branch != history.MAIN else {}))
    except Exception as e:  # noqa: BLE001
        log.warning("%s/%s driver could not start: %s", board, page, e)
    finally:
        pages.starting.discard(key)


async def stop_drivers(app: web.Application) -> None:
    """Server shutdown: each driver gets SIGTERM and writes its report."""
    for t in list(app["pages"].rechecks):
        t.cancel()
    for key, proc in list(app["pages"].drivers.items()):
        if proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 10)
            except asyncio.TimeoutError:
                proc.kill()


async def push_margin(app: web.Application, store: PageStore) -> None:
    """The folded claims and recognitions to every socket on the page, the sender included, after any
    claim-side event: marks come out of the fold, so no client ever computes one (R-28). Each branch's sockets get that
    branch's fold."""
    pages = app["pages"]
    on = {pages.branch_of.get(ws, history.MAIN) for ws in pages.sockets.get((store.board, store.page), set())} or {history.MAIN}
    known = history.branches(store.events)
    for branch in sorted(b for b in on if b in known):
        s = store.state(branch)
        await broadcast(pages, store.board, store.page,
                        {"type": "margin", "board": store.board, "seq": s["seq"], "branch": branch,
                         "claims": s["claims"], "recognitions": s["recognitions"], "regions": s["regions"], "order": s["order"], "sections": s.get("sections") or [],
                         "settings": s["settings"], "lookupCount": s["lookupCount"], "papers": s["papers"], "sources": s.get("sources", []), "reviews": s.get("reviews", []), "reports": s["reports"], "page": s["page"],
                         "definitions": s["definitions"], "history": s["history"], **({"pending": s["pending"]} if s.get("pending") else {}),
                         **({"fix": s["fix"]} if s.get("fix") else {}),
                         "agents": pages.agent_count(store.board, store.page, branch)}, branch=branch)


async def kernel_info(url: str) -> dict | None:
    """A service's /info, or None when it does not answer within two seconds."""
    return await config_kernel_info(url, timeout_s=2.0)


async def current_kernel(app: web.Application) -> str:
    """The kernel service this server uses now: the first of [kernel] url and fallback_url that answers with this
    machine's Mathlib revision and walls that passed (server.config.choose_kernel), chosen again every 20 s, so a box
    that goes down is replaced by the workspace's own kernel at the next signature and comes back when it answers again."""
    urls = app["kernel_urls"]
    if app.get("kernel_by_consent"):           # from the configuration: the kernels consent allows now (invariant 6)
        urls = consent.allowed_urls(app["config"], "kernel") or [""]
    if len(urls) == 1:
        return urls[0]
    now = time.monotonic()
    pick = app["kernel_pick"]                   # [url, when]: a holder made with the app, changed in place once it runs
    if pick[0] and now - pick[1] < 20:
        return pick[0]
    url, passed = await choose_kernel(urls, app["mathlib_rev"])
    if pick[0] != url:
        log.info("kernel: %s%s", url, "".join(f" · passed over {p}" for p in passed))
    pick[:] = [url, now]
    return url


async def spending_view(app: web.Application) -> dict:
    """The gear's "Spending": the settings in force and the proxy's count and hold."""
    return {"settings": spending.load(), "hold": await app["spend_proxy"].hold()}


async def spending_route(request: web.Request) -> web.Response:
    """GET the daily limit, the hold's share and whether it is on, with what was spent; PUT a change of them. A change
    is written at once, the limit sent to the proxy, and it is an action of the mathematician (a checkpoint)."""
    if request.method == "PUT":
        try:
            body = await request.json()
        except ValueError:
            return _bad("need a JSON object")
        why = spending.valid_change(body)
        if why:
            return _bad(why)
        now = spending.save(body, who="gear")
        if "daily_usd" in body:
            await request.app["spend_proxy"].set_daily(now["daily_usd"])
        await request.app["spend_proxy"].checkpoint()
        acted(request.app)
        log.info("spending: %s", ", ".join(f"{k} {v}" for k, v in body.items()))
    return web.json_response(await spending_view(request.app))


async def formaliser_route(request: web.Request) -> web.Response:
    """GET which pipeline writes statements, PUT a change (server/pipeline.py): the Formaliser, or Sage
    (the default). For the whole installation, from the next formalisation."""
    if request.method == "PUT":
        try:
            body = await request.json()
            pipeline.save(str(body.get("pipeline")))
        except (ValueError, AttributeError) as e:
            return _bad(str(e) or "need a JSON object with pipeline")
        log.info("formaliser: %s", body.get("pipeline"))
    now = pipeline.load()
    return web.json_response({"pipeline": now, "choices": [{"value": c, "label": pipeline.LABELS[c]} for c in pipeline.CHOICES]})


async def halt_all(app: web.Application, reason: str) -> int:
    """Cancel all: a `halt` on every page with agents, whose drivers undo every running job (R-76's path)."""
    pages: Pages = app["pages"]
    n = 0
    for (board, page) in [k for k in pages.agents if pages.agent_count(*k)]:
        store = pages.store(board, page)
        ev = {"type": "halt", "id": f"ha-{int(time.time() * 1000)}-{random_hex(6)}", "board": board, "page": page,
              "author": "server", "t0": int(time.time() * 1000), "reason": reason}
        seq = store.append(ev)
        await broadcast(pages, board, page, dict(ev, seq=seq))
        n += 1
    return n


async def hold_route(request: web.Request) -> web.Response:
    """The answer to a hold: {"choice": "continue" | "cancel", "raise_to"?: dollars}. Continue lifts the hold (and raises
    today's limit first, when asked); cancel stops every agent job on every page, then lifts it. Either way the count
    starts from zero: the answer is itself an action."""
    try:
        body = await request.json()
    except ValueError:
        return _bad("need a JSON object")
    choice, raise_to, take = (body or {}).get("choice"), (body or {}).get("raise_to"), (body or {}).get("take_usd")
    if choice not in ("continue", "cancel"):
        return _bad("choice must be continue or cancel")
    if take is not None and not (isinstance(take, (int, float)) and not isinstance(take, bool) and 0 < take <= 10_000):
        return _bad("take_usd must be dollars, more than 0")
    proxy: spending.Proxy = request.app["spend_proxy"]
    if take is not None and choice == "continue":       # the weekly key budget: more for this part, from the rest of the week
        await proxy.take(float(take))
    if raise_to is not None:
        why = spending.valid_change({"daily_usd": raise_to})
        if why:
            return _bad(why)
        spending.save({"daily_usd": raise_to}, who="hold: raise")
        await proxy.set_daily(float(raise_to))
    raise_gb = (body or {}).get("raise_gb")
    if raise_gb is not None:
        why = storage.valid_change({"budget_gb": raise_gb})
        if why:
            return _bad(why)
        storage.save({"budget_gb": raise_gb}, who="hold: raise")
    halted = await halt_all(request.app, "cancelled at a hold") if choice == "cancel" else 0
    acted(request.app)
    await proxy.release()
    await release_storage(request.app)
    log.info("hold: %s%s%s%s", choice, f", limit raised to ${raise_to}" if raise_to is not None else "",
             f", ${take} taken from the rest of the week" if take is not None else "", f", {halted} page(s) halted" if halted else "")
    view = await spending_view(request.app)
    await push_hold(request.app, view.get("hold"))
    return web.json_response({**view, "storage": request.app["storage"].report(), "halted": halted})


async def push_hold(app: web.Application, report: dict | None) -> None:
    """The hold to every open page at once: a message, not an event (it is the installation's, not a page's). It carries
    the storage's report too: one hold, two reasons."""
    msg = {"type": "hold", "hold": report, "storage": app["storage"].report() if "storage" in app else None}
    pages: Pages = app["pages"]
    for (board, page) in list(pages.sockets):
        await broadcast(pages, board, page, msg)


async def watch_hold(app: web.Application) -> None:
    """Asks the proxy every two seconds while a page is open, and tells the pages when a hold begins or ends."""
    last = None
    while True:
        await asyncio.sleep(2)
        if not any(app["pages"].sockets.values()):
            continue
        rep = await app["spend_proxy"].hold()
        held = (rep or {}).get("held")
        key = json.dumps(held, sort_keys=True)
        if key != last:
            last = key
            await push_hold(app, rep)


# ---- the storage budget (R-112) ----

def local_services(cfg: dict) -> list[tuple[str, dict]]:
    """The sandbox and the kernel this machine runs (`./stevinctl start`), each with its token's header: a storage hold freezes
    their runs. A server's kernel writes to its own disk and is not held."""
    from server import bearer
    out = []
    for name in ("sandbox", "kernel"):
        c = cfg.get(name) or {}
        if c.get("host") and c.get("port"):
            out.append((f"http://{c['host']}:{c['port']}", bearer.headers(c)))
    return out


async def _post_services(app: web.Application, verb: str) -> None:
    import aiohttp
    for url, headers in app.get("local_services") or []:
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s, \
                    s.post(f"{url}/{verb}", headers=headers) as r:
                log.info("storage: %s %s: %s", verb, url, r.status)
        except Exception as e:  # noqa: BLE001  (a service that is down runs nothing to hold)
            log.info("storage: %s %s: %s", verb, url, type(e).__name__)


async def hold_storage(app: web.Application, held: dict) -> None:
    """A storage hold begins: model calls held at the proxy, running programs and Lean runs frozen, every page told."""
    log.warning("storage: hold (%s): %.2f GB used, %.2f GB since your last action", held["reason"], held["used"] / storage.GB,
                held["since_checkpoint"] / storage.GB)
    await app["spend_proxy"].hold_for("storage")
    await _post_services(app, "hold")
    await push_hold(app, await app["spend_proxy"].hold())


async def release_storage(app: web.Application) -> None:
    was = app["storage"].held
    app["storage"].release()
    if was:
        await _post_services(app, "release")


async def watch_storage(app: web.Application) -> None:
    """Measures the workspace's data every second (some hundreds of files, a few milliseconds) and holds all agent work
    when the rule says so."""
    while True:
        await asyncio.sleep(1)
        try:
            held = await asyncio.to_thread(app["storage"].tick)
            if held:
                await hold_storage(app, held)
        except Exception as e:  # noqa: BLE001
            log.warning("storage: measure failed: %s: %s", type(e).__name__, e)


async def storage_route(request: web.Request) -> web.Response:
    """GET the storage budget, its hold and what is used, by part; PUT a change. A change is an action (a checkpoint)."""
    if request.method == "PUT":
        try:
            body = await request.json()
        except ValueError:
            return _bad("need a JSON object")
        why = storage.valid_change(body)
        if why:
            return _bad(why)
        storage.save(body, who="gear")
        request.app["storage"].checkpoint()
        acted(request.app)
        log.info("storage: %s", ", ".join(f"{k} {v}" for k, v in body.items()))
    return web.json_response(request.app["storage"].report())


def consent_panel(app: web.Application) -> dict:
    """The gear's consent, with the boards there are now for its MCP section."""
    return consent.panel(app["config"], boards=[b["board"] for b in board_list(app["pages"].root)])


async def consent_mcp_route(request: web.Request) -> web.Response:
    """PUT the MCP section of the gear (R-263): {board, on} ticks or unticks one board, {allBoards: bool} or {newBoards:
    bool} sets that one. Written at once, logged with the consent's changes, and in force from a program's next request.
    A ticked board that no longer exists is dropped with the change. From a paired device only what narrows is taken:
    what opens a board to a program is done on the computer itself, as turning a component on is."""
    try:
        body = await request.json()
    except ValueError:
        body = None
    names = {b["board"] for b in board_list(request.app["pages"].root)}
    change: dict = {}
    if isinstance(body, dict) and set(body) == {"board", "on"} and isinstance(body["on"], bool) and body["board"] in names:
        change = {"tick" if body["on"] else "untick": body["board"]}
        widens = body["on"]
    elif isinstance(body, dict) and len(body) == 1 and next(iter(body)) in ("allBoards", "newBoards") and isinstance(next(iter(body.values())), bool):
        change, widens = dict(body), next(iter(body.values()))
    else:
        return _bad("need {board, on} for a board there is, or {allBoards: true|false}, or {newBoards: true|false}")
    if widens and request.get("device") and not loopback_peer(request):
        return web.Response(status=403, text="a board is opened to programs on the computer itself")
    had = consent.programs()["boards"]
    change["boards"] = [b for b in had if b in names]       # a ticked board that is gone is dropped
    consent.save({}, who=f"gear on device {request['device']}" if request.get("device") else "gear", mcp=change)
    log.info("mcp boards: %s", json.dumps({k: v for k, v in change.items() if k != "boards"}))
    return web.json_response(consent_panel(request.app))


def mcp_config(app: web.Application) -> dict:
    """`[mcp]` with its defaults: the port (moved by the installation's offset in `load_config`) and the token's file."""
    return {"port": 8620, "token_file": ".run/mcp.token", **(app["config"].get("mcp") or {})}


def on_the_computer(request: web.Request) -> bool:
    """Whether this browser is the computer's own: on the loopback address and not a paired device (`7-platform/door.md`)."""
    return loopback_peer(request) and not request.get("device")


async def mcp_route(request: web.Request) -> web.Response:
    """GET what the gear's MCP section shows of stevin-mcp (R-263): whether it runs (its open `/info` answers), the
    address a client is given, and whether this browser is the computer's own, the only one that may copy the token."""
    cfg = mcp_config(request.app)
    port = int(cfg["port"])
    running = False
    try:
        import aiohttp
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=1)) as s:
            async with s.get(f"http://127.0.0.1:{port}/info") as r:
                running = r.status == 200
    except Exception:  # noqa: BLE001 — not listening, refused or slow: not running, as far as the gear can tell
        running = False
    return web.json_response({"running": running, "url": f"http://127.0.0.1:{port}/mcp", "here": on_the_computer(request)})


async def mcp_token_route(request: web.Request) -> web.Response:
    """GET stevin-mcp's token for the gear's Copy (R-263): to the computer's own browser only, since the token opens what
    MCP opens and what opens a board to a program is done on the computer itself (R-264); 404 while the server has not
    written it yet. Never cached."""
    if not on_the_computer(request):
        return web.Response(status=403, text="the MCP token is copied on the computer itself")
    t = server_bearer.token(mcp_config(request.app), request.app["config_root"])
    if not t:
        return web.Response(status=404, text="stevin-mcp has not written its token yet: it writes it when it starts")
    return web.Response(text=t, headers={"Cache-Control": "no-store"})


async def consent_route(request: web.Request) -> web.Response:
    """The gear's "Outside this computer" (invariant 6, server/consent.py): GET the check-marks and what is off; PUT
    {component: true|false} to change them, written at once and in force from the next request of every process."""
    if request.method == "PUT":
        try:
            body = await request.json()
        except ValueError:
            return _bad("need a JSON object of components")
        if not isinstance(body, dict) or not body or any(k not in consent.COMPONENTS or not isinstance(v, bool) for k, v in body.items()):
            return _bad(f"need {{component: true|false}} for components among {', '.join(consent.COMPONENTS)}")
        did = request.get("device")
        if did and not loopback_peer(request):
            # from a device over the door: what turns a component off is done at once; what turns one on waits for the
            # mathematician on this computer (`./stevinctl consent confirm`, or the gear here), since a script injected
            # into the page could complete any confirmation on the device itself (server/door.py)
            off = {k: v for k, v in body.items() if not v}
            on = sorted(k for k, v in body.items() if v)
            if off:
                consent.save(off, who=f"gear on device {did}")
            if on:
                request.app["consent_pending"][:] = [{"components": on, "device": did, "at": time.time()}]
                log.info("consent: %s asked on device %s, waiting for confirmation on the computer", ", ".join(on), did)
            out = consent_panel(request.app)
            return web.json_response({**out, **({"pending": on} if on else {})}, status=202 if on else 200)
        consent.save(body, who="gear")
        request.app["consent_pending"].clear()
        log.info("consent: %s", ", ".join(f"{k} {'on' if v else 'off'}" for k, v in body.items()))
    out = consent_panel(request.app)
    pending = request.app["consent_pending"]
    return web.json_response({**out, **({"pending": pending[0]["components"]} if pending else {})})


async def consent_confirm_route(request: web.Request) -> web.Response:
    """POST, on this computer only: a consent a device asked to turn on, confirmed (or {"refuse": true}, dropped)."""
    if not loopback_peer(request) or request.get("device"):
        return web.Response(status=403, text="a consent asked on a device is confirmed on the computer itself")
    if not request.app["consent_pending"]:
        return _bad("no consent is waiting")
    pending = request.app["consent_pending"].pop()
    body = await request.json() if request.can_read_body else {}
    if not (isinstance(body, dict) and body.get("refuse")):
        consent.save({k: True for k in pending["components"]}, who=f"confirmed on the computer, asked on device {pending['device']}")
        log.info("consent: %s on, confirmed on the computer", ", ".join(pending["components"]))
    return web.json_response(consent_panel(request.app))


# ---- the door (server/door.py) ----

async def door_pairing_route(request: web.Request) -> web.Response:
    """POST {via?}, on this computer only: a pairing link for one device, good for five minutes and once, through one
    of the door's addresses (`door.pairing_host`), with the address Stevin is opened at once paired and the others the
    link could go through."""
    door = request.app.get("door")
    if door is None:
        return _bad("the door is off: ./stevinctl door on")
    if not loopback_peer(request) or request.get("device"):
        return web.Response(status=403, text="a device is paired from the computer itself")
    try:
        body = await request.json() if request.can_read_body else {}
    except ValueError:
        body = {}
    via = str((body if isinstance(body, dict) else {}).get("via") or "").strip() or None
    host, others, why = page_door.pairing_host(sorted(request.app.get("door_names") or []), via)
    if host is None:
        return _bad(f"no pairing link: {why}")
    port = request.app.get("door_port") or 0
    home = f"https://{host}:{port}/"
    secret, secs = door.new_link()
    return web.json_response({"url": f"{home}pair#{secret}", "home": home, "others": others, "port": port,
                              "seconds": secs, "wsl": page_door.wsl_mode(), "ca": str(page_door.TLS / "ca.crt")})


async def door_claim_route(request: web.Request) -> web.Response:
    """POST {secret, label} from the pairing page: the device's cookie for a good link."""
    door = request.app.get("door")
    if door is None:
        return web.Response(status=404, text="the door is off")
    try:
        body = await request.json()
    except ValueError:
        body = {}
    peer = (request.transport.get_extra_info("peername") or ("?",))[0] if request.transport else "?"
    value, did = door.claim(str((body or {}).get("secret") or ""), str((body or {}).get("label") or ""), str(peer))
    if value is None:
        return web.json_response({"error": did}, status=403)
    log.info("door: device %s paired (%s)", did, door.devices[did]["label"])
    return web.json_response({"device": did}, headers={"Set-Cookie": page_door.cookie_header(value)})


async def door_route(request: web.Request) -> web.Response:
    """GET the door: on or off, its addresses and names, the devices (this computer, or an admitted device)."""
    door = request.app.get("door")
    return web.json_response({"on": door is not None, "addresses": page_door.addresses(), "names": sorted(request.app.get("door_names") or []),
                              "port": request.app.get("door_port"),
                              "devices": door.listing(request.get("device")) if door is not None else []})


async def door_revoke_route(request: web.Request) -> web.Response:
    """DELETE a device: its cookie admits nothing from now on (this computer, or any admitted device)."""
    door = request.app.get("door")
    did = request.match_info["id"]
    ok = door is not None and door.revoke(did)
    if ok:
        log.info("door: device %s revoked", did)
    return web.json_response({"revoked": ok})


async def pair_page(request: web.Request) -> web.Response:
    return web.FileResponse(CLIENT / "pair.html")


async def consent_domains_route(request: web.Request) -> web.Response:
    """PUT {add: host} or {remove: host}: the hosts a paper may be fetched from by its URL, each allowed by the
    author by name; written at once and logged with the consent's changes (logs/consent.jsonl)."""
    try:
        body = await request.json()
    except ValueError:
        return _bad("need {add: host} or {remove: host}")
    add, remove = str((body or {}).get("add") or "").strip().lower(), str((body or {}).get("remove") or "").strip().lower()
    host = add or remove
    if not consent.HOST.match(host):
        return _bad("a host name such as www.example.org")
    have = consent.paper_domains()
    domains = sorted(set(have) | {host}) if add else [d for d in have if d != host]
    consent.save({}, who="gear", domains=domains)
    log.info("paper domains: %s %s", "added" if add else "removed", host)
    return web.json_response(consent_panel(request.app))


def local_kernel_starting(run_dir: Path, url: str) -> bool:
    """Whether the kernel this installation started itself is alive but not answering yet: it sends the escapes through
    its walls before it listens (R-63), a minute or more on a fresh install, so the strip says it is starting rather
    than unreachable. Only a kernel on this computer (loopback) with a live process in .run/kernel.pid."""
    if urllib_parse.urlsplit(url or "").hostname not in ("127.0.0.1", "localhost", "::1"):
        return False
    try:
        pid = int((run_dir / "kernel.pid").read_text().strip())
        import os
        os.kill(pid, 0)
    except (OSError, ValueError):
        return False
    return True


async def status_route(request: web.Request) -> web.Response:
    """What the status strip shows at all times (R-4): the kernel and its Mathlib, the machine each model
    runs on, and the agents' spend and cloud-call count (R-19)."""
    kernel_url = await current_kernel(request.app)
    info = await kernel_info(kernel_url)
    if info:
        kernel = {"available": True, "kernel": info.get("kernel", "Lean 4"), "toolchain": info.get("toolchain"),
                  "mathlib_rev": info.get("mathlib_rev"), "machine": info.get("machine"), "where": info.get("where"),
                  **checker_of(info),
                  "nanoda": bool((info.get("nanoda") or {}).get("enabled")), "landrun": bool((info.get("landrun") or {}).get("real")),
                  "walls": info.get("sandbox")}       # every Lean run confined, and the verdict of the service's own escape probe
    elif not kernel_url:
        kernel = {"available": False, "off": True, "reason": str(consent.Off("kernel"))}
    elif local_kernel_starting(request.app["run_dir"], kernel_url):
        kernel = {"available": False, "starting": True, "reason": "starting: it tests its own walls first", "url": kernel_url}
    else:
        kernel = {"available": False, "reason": "kernel service not answering", "url": kernel_url}
    cfg = request.app["recogniser"]
    if cfg:
        h = await health(cfg)
        recogniser = {"available": bool(h.get("ok")), "model": cfg.get("model"), "machine": cfg.get("machine"), "url": cfg.get("url")}
        if not h.get("ok"):
            recogniser["reason"] = h.get("error") or "no models listed"
    else:
        recogniser = {"available": False, "reason": "no recogniser configured"}
    sb = await kernel_info(request.app["sandbox_url"]) if request.app.get("sandbox_url") else None
    if sb:
        test = sb.get("selfTest") or {}
        sandbox = {"available": True, "safe": test.get("ok") is True, "python": sb.get("python"), "cores": sb.get("cores"),
                   "limits": sb.get("limits"), "languages": sb.get("languages"), "where": sb.get("where"), "runs": sb.get("runs"),
                   "tex": sb.get("tex"),
                   "failed": [k for k, v in (test.get("checks") or {}).items() if v is not True] or test.get("error")}
    else:
        sandbox = {"available": False, "reason": "sandbox service not answering", "url": request.app.get("sandbox_url")}
    lookups = await asyncio.to_thread(request.app["egress"].stats) if request.app.get("egress") else {"error": "no gateway configured"}
    # the page's own models (a `setting` event) when the strip names its page and a tab has it open
    board, page = request.query.get("board", ""), request.query.get("page", "")
    pages: Pages = request.app["pages"]
    settings = pages.stores[(board, page)].state().get("settings") if (board, page) in pages.stores else None
    cfg = request.app["config"]
    models = models_from_config(cfg, settings) if settings else request.app["models"]
    agents = cfg.get("agents") or {}
    choice = {"quick": quick_models(request.app["config_root"]), "cheapEdits": cheap_edits(request.app["config_root"]),
              **(model_defaults(agents) if agents else {})}
    return web.json_response({"kernel": kernel, "models": models, "choice": choice, "recogniser": recogniser, "sandbox": sandbox,
                              "lookups": lookups,
                              # invariant 6: what is off now and why, for the strip, the talk button and the margin's buttons
                              "off": (off := consent.off_states(request.app["config"])), "verbsOff": consent.verbs_off(off),
                              # the check-marks and a consent a device asked for (R-231), so that an open page follows a
                              # change made elsewhere; `here`: this page is on the computer, where it is confirmed
                              "consent": {"marks": consent.load(),
                                          "pending": (p[0]["components"] if (p := request.app["consent_pending"]) else []),
                                          "here": loopback_peer(request) and not request.get("device")},
                              "budget": await budget(request.app),
                              "hold": await request.app["spend_proxy"].hold(), "spending": spending.load(),
                              "storage": request.app["storage"].report(),
                              "agents_autostart": bool(request.app.get("autostart")),
                              # an index the agents read and no service reports, missing or of another Mathlib
                              "indexes": await asyncio.to_thread(indexes.problems, kernel.get("mathlib_rev")),
                              "author": request.app["instance"].get("author")})


TICKER_KEYS = ("type", "sayIds", "in", "thinking", "answer", "usd", "calls", "final", "steps", "waiting",
               "claimId", "lane", "verb", "agent", "tag", "seconds", "rate", "reportId", "call")
CATALOGUE_S = 3600          # a model service's list changes by the week; an hour spares the proxy a request per dialog


async def catalogue_route(request: web.Request) -> web.Response:
    """Every upstream's models for the gear's second dialog, fetched through the metering proxy (the one process holding
    the keys and the one way out to the model services, invariant 6), trimmed to what the dialog shows, kept for an hour;
    with them the upstreams and what each takes (proxy/upstreams.py), for the dialog to say what a model lacks there."""
    app = request.app
    cached = app["catalogue"]
    if cached and time.time() - cached["at"] < CATALOGUE_S:
        return web.json_response(cached["out"])
    cfg = app["proxy_cfg"]
    if not cfg:
        return web.json_response({"error": "no proxy configured"})
    from agents.llm import app_token
    url = f"{cfg.get('url', 'http://127.0.0.1:8402').rstrip('/')}/{cfg.get('application', 'agents')}/v1/models"
    try:
        import aiohttp
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
            async with s.get(url, headers={"Authorization": f"Bearer {app_token(cfg)}"}) as r:
                if r.status != 200:
                    return web.json_response({"error": f"the proxy answered HTTP {r.status}: {(await r.text())[:160]}"})
                data = await r.json(content_type=None)
            async with s.get(url.rsplit("/models", 1)[0] + "/stevin/upstreams", headers={"Authorization": f"Bearer {app_token(cfg)}"}) as r:
                upstreams = (await r.json(content_type=None)).get("data") if r.status == 200 else []
    except Exception as e:  # noqa: BLE001
        return web.json_response({"error": f"proxy unreachable: {type(e).__name__}"})
    out = {"models": trim_catalogue(data), "upstreams": [u for u in upstreams or [] if isinstance(u, dict)]}
    cached.update(at=time.time(), out=out)
    return web.json_response(out)


async def log_route(request: web.Request) -> web.Response:
    """The page's part of the central log for the view a warning sign opens: `at` (server ms, the failed note's `ts`), or
    `before` / `after` (a line's offset) to scroll further. Every text in it was redacted when it was written."""
    q = request.query
    board, page = q.get("board", ""), q.get("page", "")
    if not (valid_name(board) and valid_name(page)):
        return web.json_response({"error": "board and page"}, status=400)
    def num(k):
        try:
            return int(q[k]) if k in q else None
        except ValueError:
            return None
    out = await asyncio.to_thread(stevinlog.around, board, page, at=num("at"), before=num("before"), after=num("after"),
                                  n=min(500, num("n") or 200))
    return web.json_response(out)


QUICK_MAX = 10              # the shortlist's length


async def quick_route(request: web.Request) -> web.Response:
    """The shortlist the toolbar's model buttons offer, one to ten models, an installation's own
    choice (config/models.local.toml), not a page's."""
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return _bad("a JSON body {quick: [one to ten model ids]}")
    q = body.get("quick") if isinstance(body, dict) else None
    if not (isinstance(q, list) and 1 <= len(q) <= QUICK_MAX and len(set(q)) == len(q)
            and all(isinstance(m, str) and len(m) <= 100 and MODEL_ID.match(m) for m in q)):
        return _bad(f"quick must be one to {QUICK_MAX} different model ids (vendor/name, after its model service's name and a colon when not the default's)")
    await asyncio.to_thread(save_quick_models, q, request.app["config_root"])
    return web.json_response({"quick": q})


async def providers_route(request: web.Request) -> web.Response:
    """The gear's "Providers" (server/providers.py, doc/spec/6-runtime/providers.md). GET: for each model scanned or
    learned about, the providers in use, most trusted first, and those left out per kind of call, each with its reason,
    its source and its dates, a probe in progress with what it has asked, whether probes are asked while the
    installation is used, and the most tokens a probe's reply may write. PUT {model, provider, kind}: "probe again", the
    provider's whole probe asked now, beside this request; passed, it is used again. PUT {probes: bool}: the hourly
    probes on or off."""
    from agents import provider_scan, serving
    from server import providers
    from server.config import provider_probes, save_provider_probes
    running: dict = request.app["provider_probes"]
    if request.method == "PUT":
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return _bad("a JSON body {model, provider, kind} or {probes: true|false}")
        if isinstance(body, dict) and isinstance(body.get("probes"), bool):
            await asyncio.to_thread(save_provider_probes, body["probes"], request.app["config_root"])
            log.info("providers: the hourly probes are %s (the gear)", "on" if body["probes"] else "off")
        else:
            model, provider, kind = (body.get(k) if isinstance(body, dict) else None for k in ("model", "provider", "kind"))
            if not (isinstance(model, str) and MODEL_ID.match(model) and isinstance(provider, str) and 0 < len(provider) <= 60
                    and kind in providers.KINDS):
                return _bad("model: a model id; provider: its name; kind: text or image")
            key = (model, providers.slug(provider), kind)
            if key[1] not in providers.excluded(model, kind):
                return _bad(f"{provider} is not left out of {model}'s {kind} calls", 409)
            if key in running and not running[key].done():
                return _bad(f"{provider} is being probed", 409)
            plan = provider_scan.probe_plan(model, provider, kind, providers.ROOT)
            if not plan:
                return _bad(f"there is no probe for {model}'s {kind} calls", 409)
            log.info("providers: %s is probed again for %s's %s calls, %d askings (the gear)", key[1], model, kind, len(plan))
            running[key] = asyncio.create_task(provider_scan.ask_probe(model, provider, kind, len(plan), root=providers.ROOT, who="gear",
                                                                       say=lambda line: log.info("providers: %s", line)))
            await asyncio.sleep(0)               # the probe begins before this request answers
    out = await asyncio.to_thread(providers.view)
    for m in out["models"]:
        for kind, k in m["kinds"].items():
            for x in k["excluded"]:
                t = running.get((m["model"], x["provider"], kind))
                if t is not None and not t.done():
                    x["probing"] = True
    return web.json_response({**out, "probes": provider_probes(request.app["config_root"]), "cap": serving.CAP_TOKENS})


async def edits_route(request: web.Request) -> web.Response:
    """The gear's "Allow cheap models (< $1 / M out tokens) to edit", the installation's own: {cheap: bool}."""
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return _bad("a JSON body {cheap: true|false}")
    on = body.get("cheap") if isinstance(body, dict) else None
    if not isinstance(on, bool):
        return _bad("cheap must be true or false")
    await asyncio.to_thread(save_cheap_edits, on, request.app["config_root"])
    return web.json_response({"cheapEdits": on})


async def budget_route(request: web.Request) -> web.Response:
    return web.json_response(await budget(request.app))


async def budget(app: web.Application) -> dict:
    """The agents' spend today, from the proxy's admin API (the browser never holds the admin token)."""
    cfg = app["proxy_cfg"]
    token_path = Path(cfg.get("admin_token_file", "proxy/.admin-token"))
    token_path = token_path if token_path.is_absolute() else ROOT / token_path
    if not cfg or not token_path.exists():
        return {"available": False, "reason": "proxy not configured"}
    try:
        import aiohttp
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3)) as s:
            async with s.get(cfg.get("admin_url", "http://127.0.0.1:8403").rstrip("/") + "/api/state",
                             headers={"Authorization": f"Bearer {token_path.read_text().strip()}"}) as r:
                data = await r.json()
    except Exception as e:  # noqa: BLE001
        return {"available": False, "reason": f"proxy unreachable: {type(e).__name__}"}
    a = (data.get("apps") or {}).get(cfg.get("application", "agents"))
    if not a:
        return {"available": False, "reason": "no application"}
    u = a.get("used", {})
    return {"available": True, "spent_usd": round(float(u.get("cost", 0.0)), 4),
            "budget_usd": float(a.get("budget_usd", 0.0)), "calls": int(u.get("requests", 0)),
            "blocked": int(u.get("blocked", 0)), "tokens_in": u.get("input", 0), "tokens_out": u.get("output", 0),
            "period_start": a.get("period_start"),
            # a model service that answered that the account has no credit, until it next answers a call
            "noCredit": data.get("noCredit") or {}}


async def on_signature(app: web.Application, store: PageStore, ev: dict) -> None:
    """R-10 and R-14 in code: the server, not the agent, sends the signed statement to the kernel as a
    read-only challenge, then announces that a proof search may start."""
    sts = {e["id"]: e for e in store.events if e.get("type") == "statement"}
    st = sts.get(ev.get("statementId"))
    if not st:
        log.warning("signature %s names no statement", ev.get("id"))
        return
    if st.get("definition") is True or st.get("assumption") is True:   # signed, never frozen as a challenge (R-155)
        await push_margin(app, store)
        return
    kernel = await current_kernel(app)
    note = ""
    try:
        if not kernel:                         # no kernel consent allows (invariant 6): the row says so and nothing waits
            raise consent.NotAllowed(consent.Off("kernel"))
        import aiohttp
        from agents.kernel_client import held_by_other, own_name
        from server import bearer
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=400)) as s:
            async def freeze(name: str) -> tuple[int, dict]:
                async with s.post(kernel + "/challenges", json={"name": name, "source": st["lean"]},
                                  headers=bearer.headers(app["kernel_cfg"])) as r:
                    text = await r.text()
                    try:
                        return r.status, json.loads(text)
                    except json.JSONDecodeError:
                        return r.status, {"error": text[:200]}
            status, d = await freeze(st["name"])
            other = held_by_other(status, d, st["lean"])
            if other:       # the name was given by another kernel (a page replayed, restored or imported): this text
                # is frozen under the name made from it, which the certificate check finds the same way (agents/kernel_client.py)
                status, d = await freeze(own_name(st["name"], st["lean"]))
                log.warning("challenge %s holds another text in this kernel; the signed statement goes under %s",
                            st["name"], own_name(st["name"], st["lean"]))
        own = " under a name of its own: this kernel holds another text by its name" if other else ""
        if status == 409:
            note = f"challenge {st['name']} already frozen{own}"
        elif status != 200 or not d.get("built"):
            note = f"challenge build failed: {str(d)[:200]}"
            log.warning("challenge %s: %s", st["name"], note)
        else:
            note = f"challenge {st['name']} frozen in {d.get('seconds')} s{own}"
    except consent.NotAllowed as e:
        note = str(e)
        await consent_notice(app, store, ev, "kernel", "Lean did not check the signed statement.")
    except Exception as e:  # noqa: BLE001
        note = f"kernel unreachable: {type(e).__name__}"
    ready = {"type": "search", "id": f"se-{int(time.time() * 1000)}-ready", "board": ev["board"], "page": ev["page"],
             "author": "server", "t0": int(time.time() * 1000), "claimId": ev["claimId"], "statementId": st["id"],
             "status": "ready" if "frozen" in note else "stopped", "turn": 0, "maxTurns": 0, "note": note}
    seq = store.append(ready)
    await broadcast(app["pages"], ev["board"], ev["page"], dict(ready, seq=seq))
    await push_margin(app, store)


async def consent_notice(app: web.Application, store, ev: dict, component: str, what: str) -> None:
    """The Chair's notice of a request of the server's own refused for want of consent (R-107), once per page and component,
    as a driver writes it (agents/notices.py)."""
    if any(e.get("role") == "notice" and e.get("component") == component for e in store.state().get("thread") or []):
        return
    said = {"id": f"notice-{component}", "board": ev["board"], "page": ev["page"], "t0": int(time.time() * 1000),
            **consent.notice(component, what)}
    if said["id"] in store.seqs:
        return
    seq = store.append(said)
    await broadcast(app["pages"], ev["board"], ev["page"], dict(said, seq=seq))


# The verbs of a row adopted from a reply, by the kind the step or idea has: a definition or a question is not
# formalised, a worked example is checked and may be formalised (agents/schemas.BUTTONS, as far as the agents act on them).
# the taps a tutor's derived result does not take from the mathematician (R-153): the workspace states and proves it, and
# the Critic's reading of its Lean, not a signature, says it is the result the tutor wrote
TUTOR_KEPT_VERBS = ("formalise", "reformalise", "prove")


def derived_refusal(state: dict, ev: dict) -> str | None:
    """Why the mathematician may not sign, formalise or prove a tutor's derived result (R-153), or None. The learner cannot
    judge a formalisation of what they are learning, so a signature would take the place of the Critic's reading, even
    over a refusal; the `verify` job that code starts is the result's only way to `proved`."""
    row = next((c for c in state.get("claims") or [] if c["id"] == ev.get("claimId")), None)
    if row is None or tutor_result(row) != "derived":
        return None
    return ("a result the tutor proved in its reply is checked by the workspace on its own: the Critic reads its Lean "
            "against the tutor's words in place of a signature, and the prover proves it; nothing here is yours to sign")


ADOPTED_BUTTONS = {"claim": ["formalise", "prove", "test examples", "attack", "ideas", "literature"],
                   "definition": ["formalise", "ideas", "literature"],
                   "example": ["check my example", "formalise", "prove", "attack", "ideas", "literature"]}


HELPER_BUTTONS = ["prove", "attack", "test examples"]


def helper_rows(store: PageStore, ev: dict) -> list[dict]:
    """The helper claims of a planning stage (R-115): one row per lemma of a stuck search's skeleton, under the stuck
    row and on its ink, with no words of its own (the mathematician assigns them meaning), its Lean on the row. The server writes them, as it writes an adopted step, joined
    to the plan by reply and item, so that the plan's detail signs them together and their searches take the earlier ones
    as stubs (R-90, R-91)."""
    state = store.state(ev.get("branch") or history.MAIN)
    stuck = next((c for c in state["claims"] if c["id"] == ev.get("claimId")), None)
    if stuck is None:
        return []
    written = {e.get("id") for e in store.events if e.get("type") == "claim"}
    taken = {c["short"] for c in state["claims"]}
    rows = []
    for n, step in enumerate(ev.get("steps") or [], 1):
        item = f"s{n}"
        base = f"c-{ev['id']}-{item}"
        cid = next(i for i in [base] + [f"{base}-{k}" for k in range(2, 999)] if i not in written)
        stem = re.sub(r"-+$", "", f"{stuck['short'][:22]}-h{n}")
        short = next(x for x in [stem] + [f"{stem[:27]}-{k}" for k in range(2, 99)] if x not in taken)
        taken.add(short)
        rows.append({"type": "claim", "id": cid, "board": ev["board"], "page": ev["page"], "author": "server", "t0": int(time.time() * 1000),
                     "strokeIds": stuck["strokeIds"], "short": short, "prose": "", "symbols": {}, "dependsOn": [], "kind": "claim",
                     "buttons": HELPER_BUTTONS, "proposedBy": "formaliser", "replyId": ev["id"], "item": item,
                     "helper": stuck["id"], "lean": step.get("lean") or step.get("text") or ""})
    return rows


def keep_lesson(app: web.Application, store: PageStore, ev: dict) -> dict | str:
    """A lesson the Chair proposed, kept on the mathematician's tap (R-116): into the installation's store with
    its evidence (the page, the Chair's reply, the seqs it named) and the repository's revision it was made under."""
    got = chair_proposal(store, ev, "lesson")
    if isinstance(got, str):
        return got
    reply, prop = got
    lesson = "ls-" + re.sub(r"[^0-9a-z-]", "", str(ev.get("id") or "").lower())[-24:]
    try:
        return lessons.append({"action": "keep", "lesson": lesson, "summary": prop["summary"], "body": prop.get("body") or "",
                               "agent": prop["agent"], "kind": prop["lessonKind"], "mathematics": bool(prop.get("mathematics")),
                               "evidence": {"board": ev["board"], "page": ev["page"], "chairId": reply["id"], "proposal": prop["id"],
                                            "seqs": prop.get("seqs") or []},
                               **({"mathlib": app["mathlib_rev"]} if app.get("mathlib_rev") else {}),
                               **({"commit": app["commit"]} if app.get("commit") else {})}, lessons.path_of(app["pages"].root))
    except ValueError as e:
        return str(e)


async def lessons_route(request: web.Request) -> web.Response:
    """GET the installation's lessons and whether they are given to the agents; POST {action: strike|unstrike|retire|feed,
    lesson?, commit?, on?}. An action of the mathematician (a checkpoint)."""
    path = lessons.path_of(request.app["pages"].root)
    if request.method == "POST":
        try:
            body = await request.json()
        except ValueError:
            return _bad("need a JSON object")
        if not isinstance(body, dict) or body.get("action") not in ("strike", "unstrike", "retire", "feed"):
            return _bad("action is strike, unstrike, retire or feed")
        if body["action"] != "feed" and body.get("lesson") not in {l["lesson"] for l in lessons.fold(lessons.load(path))["lessons"]}:
            return _bad("no such lesson")
        try:
            lessons.append({k: body[k] for k in ("action", "lesson", "commit", "on") if k in body}, path)
        except ValueError as e:
            return _bad(str(e))
        request.app["checkpoints"].touch()
        acted(request.app)
        log.info("lessons: %s %s", body["action"], body.get("lesson") or body.get("on"))
    return web.json_response(lessons.fold(lessons.load(path)))


def chair_proposal(store: PageStore, ev: dict, kind: str) -> tuple[dict, dict] | str:
    """The Chair's reply and the proposal a tap via the Chair takes, from the log, or why not."""
    reply = next((e for e in store.events if e.get("type") == "chair" and e.get("id") == ev.get("chairId")), None)
    prop = next((p for p in (reply or {}).get("proposals") or [] if p.get("id") == ev.get("proposal")), None)
    if prop is None or prop.get("kind") != kind:
        return f"no {kind} proposal {ev.get('proposal')} in that reply of the Chair"
    if any(e.get("via") == "chair" and e.get("chairId") == reply["id"] and e.get("proposal") == prop["id"] for e in store.events):
        return "already taken"
    return reply, prop


def source_of_tap(store: PageStore, ev: dict) -> dict | str:
    """The `source` event a tap on a fetch proposal makes: its id and page from the client, the rest from the proposal."""
    from proxy.egress import load_config as egress_config
    if ev.get("via") != "chair":
        return "a source is fetched on the mathematician's tap on the Chair's proposal"
    got = chair_proposal(store, ev, "fetch")
    if isinstance(got, str):
        return got
    r = page_sources.resolve(egress_config(), got[1].get("url"))
    if isinstance(r, str):
        return r
    return {"type": "source", "id": ev.get("id"), "board": ev.get("board"), "page": ev.get("page"), "author": ev.get("author") or "mathematician", "via": "chair",
            "chairId": ev.get("chairId"), "proposal": ev.get("proposal"), "t0": int(time.time() * 1000), "what": page_sources.describe(r),
            **{k: r[k] for k in ("url", "kind", "service", "owner", "repo", "ref", "path") if r.get(k) not in (None, "")}}


def review_of_tap(store: PageStore, ev: dict) -> dict | str:
    """The `sourceReview` event a tap on a review proposal makes (R-290): its id and page from the client, what is reviewed
    from the proposal; the source must be on the page and fetched."""
    if ev.get("via") != "chair":
        return "a source is reviewed on the mathematician's tap on the Chair's proposal"
    got = chair_proposal(store, ev, "review")
    if isinstance(got, str):
        return got
    prop = got[1]
    src = next((s for s in store.state().get("sources") or [] if s["id"] == prop.get("sourceId")), None)
    if src is None or src.get("state") != "ready":
        return "that source is not a fetched source of the page"
    return {"type": "sourceReview", "id": ev.get("id"), "board": ev.get("board"), "page": ev.get("page"),
            "author": ev.get("author") or "mathematician", "via": "chair", "chairId": ev.get("chairId"), "proposal": ev.get("proposal"),
            "t0": int(time.time() * 1000), **{k: prop[k] for k in ("sourceId", "path", "theorem", "against") if prop.get(k)}}


def chair_row(store: PageStore, ev: dict) -> dict | str:
    """The row a Chair proposal writes when the mathematician taps it, through the adopt path (R-29): the server
    writes it, in the Chair's words as the reply holds them, with the ink of the row it goes with, open like any."""
    got = chair_proposal(store, ev, "row")
    if isinstance(got, str):
        return got
    reply, prop = got
    state = store.state(ev.get("branch") or history.MAIN)
    by_ref = {c["ref"]: c for c in state["claims"]}
    beside = by_ref.get(prop["beside"])
    if beside is None:
        return f"{prop['beside']} is no longer on the page"
    written = {e.get("id") for e in store.events if e.get("type") == "claim"}
    base = f"c-{reply['id']}-{prop['id']}"
    cid = next(i for i in [base] + [f"{base}-{n}" for n in range(2, 99)] if i not in written)
    taken = {c["short"] for c in state["claims"]}
    stem = f"chair-{prop['id']}"
    short = next(s for s in [stem] + [f"{stem}-{i}" for i in range(2, 99)] if s not in taken)
    kind = prop["rowKind"]
    return {"type": "claim", "id": cid, "board": ev["board"], "page": ev["page"], "author": "server", "t0": int(time.time() * 1000),
            "strokeIds": beside["strokeIds"], "short": short, "prose": prop["text"], "symbols": {}, "dependsOn": [],
            "kind": kind, "buttons": ADOPTED_BUTTONS.get(kind, ["ideas", "literature"]) if kind != "note" else [],
            "proposedBy": "chair", "chairId": reply["id"], "item": prop["id"], "adoptedBy": ev.get("author"),
            **({"replaces": prop["replaces"]} if prop.get("replaces") else {}), **({"about": prop["about"]} if kind == "note" else {})}


def on_rows_ink(state: dict, about) -> list[str]:
    """The ink of the rows a note is about, in their order: a note in rows' detail carries it, so that it goes when all
    their ink is erased (R-9). A note stands while any row it is about stands, so when one of them has no ink (a row the
    Chair or a program wrote, which stands until it is forgotten) the note has none either."""
    refs = [r for r in about or [] if isinstance(r, str)]
    out = []
    for c in state.get("claims") or []:
        if c.get("ref") in refs:
            if not c.get("strokeIds"):
                return []
            out += [s for s in c["strokeIds"] if s not in out]
    return out


def chair_ask(store: PageStore, ev: dict) -> dict | str:
    """The Chair's `ask` or `write`, or a program's row: the row's text, with nothing placed on the sheet (R-104). The
    event keeps the text event's fields, with no strokes; a note on rows is in their detail (`onCards`)."""
    # as long as a typed text may be (a shorter limit cuts the Chair's rows mid-formula)
    if not isinstance(ev.get("source"), str) or not ev["source"].strip() or len(ev["source"]) > typed.SOURCE_MAX:
        return f"an ask needs its question, at most {typed.SOURCE_MAX} characters"
    on_rows = ev.get("rowKind") == "note" and any(isinstance(r, str) for r in ev.get("about") or [])
    return {**ev, "x": 0, "y": 0, "size": 22, "colour": "graphite", "strokes": [], **({"onCards": True} if on_rows else {})}


# what the mathematician cannot do on the page while a review is open: every edit of the ink and the rows; a
# signature, a Re-formalize of a row of the change, the conversation with the Chair and the review's own taps go on
REVIEW_LOCKED = ("stroke", "erase", "restore", "lasso", "move", "recolour", "text", "typeset", "mask", "forget", "unforget", "order", "adopt", "lesson")


def review_refusal(pending: dict | None, ev: dict, is_agent: bool, definitions: list[dict] | None = None) -> str | None:
    """Revise, Cancel and Accept are the mathematician's taps, on a page with a change pending."""
    if is_agent:
        return "a review is opened, cancelled and accepted by the mathematician"
    if ev["action"] == "offer":                  # Review this change, on an offer: the tap makes the clash
        return "a review is open: accept or cancel it first" if pending and pending.get("review") else None
    if not pending:
        return "no change of a signed definition is pending on this page"
    if ev["action"] in ("cancel", "accept") and not pending.get("review"):
        return "no review is open"
    if ev["action"] == "accept":
        return page_review.accept_refusal(pending, definitions)
    return None


CLASH_MAKERS = ("statement", "signature", "unforget")


async def after_append(app: web.Application, store: PageStore, ev: dict, branch: str, before: dict | None) -> None:
    """What the server writes after an event (server/review.py): the commit at the first clash of a change of
    meaning, fixing the log before the clashing row's Formalise request; and Accept's own events."""
    pages = app["pages"]
    here = None if branch == history.MAIN else branch
    opened = ev.get("type") == "review" and ev.get("action") == "open"
    if (ev.get("type") in CLASH_MAKERS and not before) or opened:
        # a clash comes with a definition's statement, or with the signature of a row another row already declares
        # otherwise, or back with an unforgotten row; a change without its commit (a log written
        # before this) gets one when its review opens, so that the review never compares against an empty page
        st = store.state(branch)
        p = st.get("pending")
        if p and not p.get("commitId") and (opened or ev.get("type") != "statement" or any(c["statementId"] == ev["id"] for c in p["clashes"])):
            maker = ev if not opened else next((e for e in store.events if int(e.get("seq") or 0) == int(p.get("born") or 0)), ev)
            asked = [e for e in store.events if e.get("type") == "request" and e.get("claimId") == maker.get("claimId")
                     and e.get("verb") in ("formalise", "reformalise") and int(e.get("seq") or 0) < int(maker.get("seq") or store.seq)]
            ask = maker.get("type") == "statement" and asked
            up = (int(asked[-1]["seq"]) - 1) if ask else int(maker.get("seq") or store.seq) - 1
            names = ", ".join(f"`{n}`" for n in p["names"])
            k = {"type": "commit", "id": f"k-{int(time.time() * 1000)}-{random_hex(6)}", "board": store.board, "page": store.page,
                 "author": "server", "t0": int(time.time() * 1000), "upTo": max(0, up), "auto": True, "clash": True, "by": "the workspace",
                 "reason": f"before the change of {names}", **({"branch": branch} if here else {})}
            await broadcast(pages, store.board, store.page, dict(k, seq=store.append(k)))
            await push_margin(app, store)
    if ev.get("type") == "review" and ev.get("action") == "offer":
        # the offered Lean on the replaced row, by the server, then the review opened (server/review.offer_events): the
        # statement folds a clash, and the commit before it is written as for any clash
        made = page_review.offer_events(store.state(branch), {e["id"]: e for e in store.events if e.get("type") == "statement"}, ev)
        if isinstance(made, str):
            log.warning("%s/%s: the offer of %s was not opened: %s", store.board, store.page, ev.get("statementId"), made)
            return
        for out in made:
            out = {"board": store.board, "page": store.page, "t0": int(time.time() * 1000), **out, **({"branch": branch} if here else {})}
            prior = store.state(branch).get("pending") if out["type"] == "statement" else None
            out = dict(out, seq=store.append(out))
            await broadcast(pages, store.board, store.page, out, branch=here)
            if out["type"] in ("statement", "review"):
                await after_append(app, store, out, branch, prior)
        await push_margin(app, store)
        return


async def fix_forgets(app: web.Application, store: PageStore, reply: dict, branch: str) -> None:
    """A Fix round's reply (R-265): the rows it proposes to forget are forgotten by the server at once, since the Fix tap
    accepted the Chair's changes in advance; one the page refuses to forget (a definition others rest on) stays, logged."""
    here = None if branch == history.MAIN else branch
    for out in page_fix.applied_forgets(store.state(branch), reply):
        why = page_review.forget_refusal(store.state(branch), out)
        if why:
            log.warning("%s/%s: Fix did not forget %s: %s", store.board, store.page, out["claimId"], why)
            continue
        out = {"id": f"f-{int(time.time() * 1000)}-{random_hex(6)}", "board": store.board, "page": store.page,
               "t0": int(time.time() * 1000), **out, **({"branch": branch} if here else {})}
        await broadcast(app["pages"], store.board, store.page, dict(out, seq=store.append(out)), branch=here)
    await push_margin(app, store)


def accept_effect(store: PageStore, ev: dict, branch: str) -> list[dict]:
    """Accept's own events, written in the step that wrote the accept: nothing is awaited between the tap's gate and here, so
    no tap lands between them and the page cannot have moved. A carried signature passes the same gates as any, on
    the page Accept has made. The caller sends them on (`accept_sent`)."""
    here = None if branch == history.MAIN else branch
    written = []
    for out in page_review.accept_events(store.state(branch), store.events, branch=branch, author=ev.get("author") or "mathematician"):
        out = {"board": store.board, "page": store.page, "t0": int(time.time() * 1000), **out}
        if here and out.get("type") not in history.PAGE_LEVEL:
            out["branch"] = branch
        if out["type"] == "signature":
            why = page_defs.sign_refusal(store.state(branch), out, {e["id"]: e for e in store.events if e.get("type") == "statement"})
            if why:
                log.warning("%s/%s: %s's signature not carried: %s", store.board, store.page, out.get("claimId"), why)
                continue
        written.append(dict(out, seq=store.append(out)))
    return written


async def accept_sent(app: web.Application, store: PageStore, written: list[dict], branch: str) -> None:
    here = None if branch == history.MAIN else branch
    for out in written:
        await broadcast(app["pages"], store.board, store.page, out, branch=here if out.get("type") not in history.PAGE_LEVEL else None)
        if out["type"] == "signature":           # a carried signature freezes its statement as any does (R-10, R-14)
            asyncio.create_task(on_signature(app, store, out))
    await push_margin(app, store)


def history_event(store: PageStore, ev: dict) -> dict | str:
    """A commit, tag, branch or reset from a tap, completed and checked by the server (server/history.py): a
    commit fixes the log as it stands (`upTo`, the server's word, never the sender's); a tag names a commit of this page;
    a branch starts from one under a free name; a reset goes back to a commit of its branch."""
    cs = {c["id"]: c for c in history.commits(store.events)}
    bs = history.branches(store.events)
    if ev["type"] == "commit":
        b = ev.get("branch") or history.MAIN
        if b not in bs:
            return f"no branch {b} on this page"
        return {**ev, "upTo": store.seq, "by": ev.get("author") or "mathematician"}
    if ev["type"] == "tag":
        return ev if ev["commitId"] in cs else "a tag names a commit of this page"
    if ev["type"] == "branch":
        if ev["fromCommit"] not in cs:
            return "a branch starts from a commit of this page"
        if ev["name"].strip() in bs:
            return f"a branch {ev['name'].strip()} exists already: another name"
        return {**ev, "name": ev["name"].strip()}
    if ev["type"] == "reset":
        c = cs.get(ev["toCommit"])
        b = ev.get("branch") or history.MAIN
        if c is None or history.branch_of(c) != b:
            return f"a reset goes back to a commit of its own branch ({b})"
        return {**ev, "drops": history.dropped_by_reset(store.events, b, c["id"])}
    return ev


def asked_row(ev: dict, state: dict) -> dict:
    """The row the server writes on the ink of a Chair's `ask` or `write`: a question (answered by the Genius unasked), or
    the definition, claim, example or note the mathematician asked for; open like any."""
    kind = ev.get("rowKind") if ev.get("rowKind") in ("definition", "assumption", "claim", "example", "note", "question", "syllabus", "exercise") else "question"
    taken = {c["short"] for c in state["claims"]}
    stem = f"chair-{kind}"
    short = next(s for s in [stem] + [f"{stem}-{i}" for i in range(2, 999)] if s not in taken)
    return {"type": "claim", "id": f"c-{ev['id']}", "board": ev["board"], "page": ev["page"], "author": "server", "t0": int(time.time() * 1000),
            # a row the Chair or a program writes has no ink of its own (R-9, R-104); a note on rows carries theirs
            "strokeIds": on_rows_ink(state, ev.get("about")) if ev.get("onCards") else [],
            "short": short, "prose": ev["source"], **({"onCards": True} if ev.get("onCards") else {}),
            "symbols": {}, "dependsOn": [], "kind": kind, "proposedBy": "chair", "chairId": ev.get("chairId"), "reading": ev["source"],
            "buttons": [] if kind in ("note", "syllabus") else ["check", "hint"] if kind == "exercise" else ["formalise"] if kind == "assumption"
                       # a tutor's derived result: the workspace formalises and proves it, not the mathematician (R-153)
                       else [v for v in ADOPTED_BUTTONS["claim"] if v not in TUTOR_KEPT_VERBS]
                       if kind == "claim" and ev.get("label") == "derived" and tutor.is_tutor(state)
                       else ADOPTED_BUTTONS.get(kind, ["ideas", "literature"]),
            # what an assumption fixes, as written: its binders take these names
            **({"fixes": [f for f in ev.get("fixes") or [] if isinstance(f, str)]} if kind == "assumption" and ev.get("fixes") else {}),
            **({"about": [r for r in ev.get("about") or [] if isinstance(r, str)]} if kind == "note" else {}),
            # a definition's notion, by name: its Lean name comes from it by rule (R-155)
            # as given: a name too long was refused where it was written, never cut here (R-111)
            **({"defines": ev["defines"]} if kind == "definition" and isinstance(ev.get("defines"), str) and ev["defines"].strip() else {}),
            # a tutor page's rows: a syllabus's sections; an exercise's section and level; a teaching row's section
            **({"sections": ev["sections"]} if kind == "syllabus" and ev.get("sections") else {}),
            **({k: ev[k] for k in ("section", "level") if ev.get(k) is not None} if kind == "exercise" else {}),
            # what it asks for (R-286): an object or a value, or an argument; a row without it asks for an argument
            **({"asks": ev["asks"]} if kind == "exercise" and ev.get("asks") in tutor.EXERCISE_ASKS else {}),
            **({"section": ev["section"]} if kind in tutor.TAUGHT_KINDS and ev.get("section") is not None else {}),
            # a result the tutor states (R-151): how it stands behind it, on a tutor page only, so that a chair
            # claim labelled derived (proved without a signature, R-153) exists nowhere else
            **({"label": ev["label"], **({"source": ev["cites"]} if ev.get("cites") else {}), **({"publication": ev["publication"]} if ev.get("publication") else {})}
               if kind == "claim" and ev.get("label") and tutor.is_tutor(state) else {})}


def asked_tap(ev: dict, row: dict) -> list[dict]:
    """The request beside a question the Chair wrote for the mathematician (`asked`), else nothing: what they ask
    through the Chair is their own request, so its answer may look outside as a tapped job may (R-65). The server writes
    it with the row, so that the driver never sees the question without it and starts the answer as an unasked one."""
    if ev.get("asked") is not True or row.get("kind") != "question":
        return []
    return [{"type": "request", "id": asked_tap_id(ev["id"]), "board": ev["board"], "page": ev["page"], "author": "chair", "by": "chair",
             "t0": row["t0"], "claimId": row["id"], "verb": "answer", "chairId": ev.get("chairId")}]


def chair_answer(store: PageStore, ev: dict) -> dict | str:
    """The learner's message put down as their answer to an exercise, when they tap the tutor's "Check this as my answer
    to w1" (R-285): a typeset object in the learner's own name, as the text tool writes one, whose source must be the
    words of the `say` the proposal names as the log holds them (never a model's rewording). The page lays it out; the
    server puts it under the exercise's ink, or where the view is empty when it has none (an agent's row has none)."""
    got = chair_proposal(store, ev, "answer")
    if isinstance(got, str):
        return got
    _, prop = got
    say = next((e for e in store.events if e.get("type") == "say" and e.get("id") == prop.get("sayId")), None)
    words = str((say or {}).get("text") or "").strip()
    if not words or (say or {}).get("author") == "chair":
        return "the proposal names no message of yours"
    if len(words) > typeset.SOURCE_MAX:
        return f"your message is longer than the {typeset.SOURCE_MAX} characters a note holds; write the answer in a note"
    if ev.get("source") != words:
        return "the answer put down is the words of your message, as you wrote them"
    outline = ev.get("outline") if isinstance(ev.get("outline"), dict) else {}
    w, h = outline.get("w"), outline.get("h")
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < typeset.EXTENT_MAX for v in (w, h)):
        return "the answer's outline has no width or height"
    state = store.state(ev.get("branch") or history.MAIN)
    row = next((c for c in state["claims"] if c["ref"] == prop["row"]), None)
    if row is None or row.get("kind") != "exercise":
        return f"{prop['row']} is no longer an exercise on the page"
    size = ev.get("size") if isinstance(ev.get("size"), (int, float)) and not isinstance(ev.get("size"), bool) else 22
    present = {s["id"]: s for s in state["strokes"]}
    pts = [q for sid in row.get("strokeIds", []) if sid in present for q in present[sid]["points"]]
    if pts:
        x, y = round(min(q[0] for q in pts), 1), round(max(q[1] for q in pts) + size * 0.6, 1)
    else:
        boxes = figures.occupied(state)
        x, y = figures.place(w + 8, h, figures.view_of(store.events) or figures.default_view(boxes), boxes)
    return {**ev, "x": x, "y": y, "size": size, "answers": row["id"], "sayId": say["id"]}


def answer_rows(ev: dict, state: dict) -> list[dict]:
    """What the tap on "Check this as my answer" writes with the typeset answer (R-285): the note on the exercise, the
    learner's words as they typed them, on that object; and the learner's Check answer, as their tap on its button would."""
    now = int(time.time() * 1000)
    ex = next((c for c in state["claims"] if c["id"] == ev["answers"]), None)
    taken = {c["short"] for c in state["claims"]}
    short = next(s for s in ["answer"] + [f"answer-{i}" for i in range(2, 999)] if s not in taken)
    note = {"type": "claim", "id": f"c-{ev['id']}", "board": ev["board"], "page": ev["page"], "author": "server", "t0": now,
            "strokeIds": [ev["id"]], "short": short, "prose": ev["source"],
            "reading": ev["source"], "symbols": {}, "dependsOn": [], "kind": "note", "buttons": [], "about": [ex["ref"]] if ex else [],
            "sayId": ev["sayId"]}
    tap = {"type": "request", "id": f"rq-{ev['id']}", "board": ev["board"], "page": ev["page"], "author": ev.get("author") or "server",
           "t0": now, "claimId": ev["answers"], "verb": "check"}
    return [note, tap]


def adopted_claim(store: PageStore, ev: dict) -> dict | str:
    """The claim an `adopt` tap makes of a step or an idea of a reply (R-55), or why it cannot. The server
    writes it, as it writes `search ready`: the text is the reply's own, no model is asked, and the claim is open like any."""
    state = store.state(ev.get("branch") or history.MAIN)
    question = next((c for c in state["claims"] if c["id"] == ev["claimId"]), None)
    reply = next((e for e in store.events if e.get("type") == "reply" and e.get("id") == ev["replyId"]
                  and e.get("claimId") == ev["claimId"]), None)
    if question is None or reply is None:
        return "adopt names no reply on a claim of this page"
    if ev["item"] == "answer" and question.get("kind") != "question":
        return "only a question's answer is formalised as a claim"
    part = item_of(reply, ev["item"])
    if part is None:
        return f"the reply has no {ev['item']}"
    if any(c.get("replyId") == reply["id"] and c.get("item") == ev["item"] for c in state["claims"]):
        return "already adopted"
    # An adopted claim that was binned may be adopted again: a forget is a tombstone on its id for good, so the new claim takes
    # the next free one, as a row from the literature does (the first id would be refused as "already adopted"
    # although no such row stands). The fold joins a step to its claim by reply and item, not by id.
    written = {e.get("id") for e in store.events if e.get("type") == "claim"}
    base = f"c-{reply['id']}-{ev['item']}"
    cid = next(i for i in [base] + [f"{base}-{n}" for n in range(2, 999)] if i not in written)
    taken = {c["short"] for c in state["claims"]}
    stem = f"{question['short'][:24]}-{ev['item']}"
    short = next(s for s in [stem] + [f"{stem[:27]}-{i}" for i in range(2, 99)] if s not in taken)
    kind = part["kind"]
    steps = "\n".join(f"{n}. ({s['kind'] + ', ' if s.get('kind', 'claim') != 'claim' else ''}{s.get('label') or 'lemma'}) {s.get('text')}"
                      for n, s in enumerate(reply.get("steps") or [], 1))
    return {"type": "claim", "id": cid, "board": ev["board"], "page": ev["page"], "author": "server", "t0": int(time.time() * 1000),
            "strokeIds": question["strokeIds"], "short": short, "prose": part["text"], "symbols": {}, "dependsOn": [],
            "kind": kind, "buttons": ADOPTED_BUTTONS.get(kind, ["ideas", "literature"]),
            "reading": reply.get("restated") or question.get("prose"), "proposedBy": "critic" if reply.get("mode") == "attack" else "genius", "replyId": reply["id"],
            "item": ev["item"], "adoptedBy": ev.get("author"), "label": part.get("label"), "source": part.get("source"),
            **({"answerOf": question["id"]} if ev["item"] == "answer" else {}),
            # the Genius's argument travels with the step as the informal sketch for the blueprint
            "sketch": {"question": reply.get("restated"), "hypotheses": part.get("hypotheses"), "label": part.get("label"), "argument": steps}}


def reformulated_row(store: PageStore, ev: dict) -> dict | str | None:
    """Re-formalize on a refuted row: the refuted row stays as the record of what was refuted, and a
    new row with the same prose and ink is formalised in its place. The server writes it, as it writes an adopted step:
    no model's words, the mathematician's own. None when the row is not refuted (the ordinary Re-formalize); a sentence
    when a successor that is not refuted already stands."""
    state = store.state(ev.get("branch") or history.MAIN)
    old = next((c for c in state["claims"] if c["id"] == ev.get("claimId")), None)
    if old is None or "refuted" not in (old.get("marks") or []):
        return None
    after = next((c for c in state["claims"] if c.get("reformulates") == old["id"] and "refuted" not in (c.get("marks") or [])), None)
    if after:                                   # one successor at a time: a second tap would write a second row
        return f"{old.get('ref')} is already formalised again as {after.get('ref')}"
    written = {e.get("id") for e in store.events if e.get("type") == "claim"}
    cid = next(i for i in [f"{old['id']}-r{n}" for n in range(2, 999)] if i not in written)
    taken = {c["short"] for c in state["claims"]}
    short = next(x for x in [f"{old['short'][:24]}-r{n}" for n in range(2, 99)] if x not in taken)
    return {"type": "claim", "id": cid, "board": ev["board"], "page": ev["page"], "author": "server", "t0": int(time.time() * 1000),
            "strokeIds": old.get("strokeIds") or [], "short": short, "prose": old["prose"], "symbols": old.get("symbols") or {},
            "dependsOn": old.get("dependsOn") or [], "kind": old.get("kind") or "claim", "buttons": old.get("buttons") or [],
            "reading": old.get("reading"), "reformulates": old["id"], "sketch": old.get("sketch")}


def plan_rows(store: PageStore, ev: dict) -> list[dict] | str:
    """What a "formalise plan" tap on a reply adopts first (R-90): every claim and definition step of the reply
    not adopted yet, in the reply's order, each exactly as an `adopt` tap on it would write it (adopted_claim). The
    definitions come along because the Formaliser is given every definition on the page in full. Or why there is no plan:
    a plan is a reply with at least two claim steps."""
    reply = next((e for e in store.events if e.get("type") == "reply" and e.get("id") == ev.get("replyId")
                  and e.get("claimId") == ev.get("claimId")), None)
    if reply is None:
        return "formalise plan names no reply on this row"
    steps = reply.get("steps") or []
    if sum(1 for s in steps if s.get("kind") == "claim") < 2:
        return "a plan is a reply with at least two claim steps"
    rows = []
    for i, s in enumerate(steps, 1):
        if s.get("kind") not in ("claim", "definition"):
            continue
        row = adopted_claim(store, {**ev, "type": "adopt", "item": f"s{i}"})
        if isinstance(row, dict):               # "already adopted" is the usual reason for a string, and it is fine
            rows.append(row)
    return rows


def literature_rows(store: PageStore, ev: dict) -> list[dict]:
    """What the server writes when the Librarian, on a Literature tap, found a passage: a claim of its own that states what
    the source states, and the server's copy of the citation on that claim, so that the unchanged rule marks it `known`.
    The tapped row keeps its own mark: the literature's statement and the mathematician's are never
    silently identified. One row per passage: a second tap that finds it again only points to the row that stands; a row
    that was forgotten does not come back, its successor gets the next id. Call with `verified` already set by the server."""
    if not literature_row_due(ev):
        return []
    state = store.state(ev.get("branch") or history.MAIN)
    tapped = next((c for c in state["claims"] if c["id"] == ev["claimId"]), None)
    key = literature_key(ev)
    if tapped is None or any(c.get("litKey") == key for c in state["claims"]):
        return []
    used = {e["id"] for e in store.events if e.get("type") == "claim"}           # the forgotten included: they never come back
    cid = next(i for i in [f"c-lit-{key}"] + [f"c-lit-{key}-{n}" for n in range(2, 999)] if i not in used)
    authors = ev.get("authors") if isinstance(ev.get("authors"), str) else " ".join(ev.get("authors") or [])
    authors = str(ev.get("title") or "") if ev.get("sourceKind") == "reference" else authors        # a reference row is named after its theorem
    name = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", authors.split(",")[0]).encode("ascii", "ignore").decode().lower()).strip("-")
    stem = f"lit-{name or key[:6]}"[:24].rstrip("-") + (f"-{ev['year']}" if ev.get("year") else "")
    taken = {c["short"] for c in state["claims"]}
    short = next(s for s in [stem] + [f"{stem[:27]}-{i}" for i in range(2, 99)] if s not in taken)
    kind = "definition" if tapped.get("kind") == "definition" else "claim"
    reference = ev.get("sourceKind") == "reference"
    # a reference entry's own text is the row's prose, copied here by the server: no model's words stand under the mark
    prose = (load_paper(ev["paperId"]) or {}).get("pages", [{}])[0].get("text") if reference else ev["restated"].strip()
    if not prose:
        return []
    base = {"board": ev["board"], "page": ev["page"], "author": "server", "t0": int(time.time() * 1000)}
    claim = {**base, "type": "claim", "id": cid, "strokeIds": tapped["strokeIds"], "short": short, "prose": prose,
             "symbols": {}, "dependsOn": [], "kind": kind,
             "buttons": ["formalise", "prove", "test examples", "ideas"] if kind == "claim" else ["ideas"],
             "proposedBy": "librarian", "litKey": key, "citationId": ev["id"], "sourceClaimId": tapped["id"]}
    rs = ev.get("restatedSense") or {}
    # the Critic's reading of the restatement; a reference row restates nothing, so its reading is the passage's against
    # the tapped row, which is what the mark rests on; the copy carries it, so every reader finds it on the row's citation
    sense = ({"first": "states", "second": rs.get("second"), "agreed": True, "why": rs.get("why")} if rs else
             {**(ev.get("sense") or {}), "read": ROW_SENSE_READ})
    copy = {**base, "type": "citation", "id": f"{ev['id']}-row", "claimId": cid, "fromCitationId": ev["id"], "polarity": "states", "verified": True,
            "sense": sense, "typeset": not reference,
            **{k: ev.get(k) for k in ("paperId", "title", "authors", "year", "venue", "locator", "passage", "shelf", "sourceKind", "url", "licence",
                                      "identified", "matched", "paperRef") if k in ev}}
    return [claim, copy]


async def corpus_route(request: web.Request) -> web.Response:
    """The library's two shelves: what the mathematician chose and what the Librarian fetched after a keyword search."""
    out = []
    for pid in available():
        m = load_paper(pid) or {}
        out.append({"id": pid, "title": m.get("title"), "authors": m.get("authors"), "year": m.get("year"), "shelf": shelf(pid)})
    return web.json_response({"papers": out})



def reveal_refusal(events: list[dict], ev: dict, is_agent: bool) -> str | None:
    """Why a reveal cannot be logged, or None: it is the mathematician's tap, on a gap of a comparison of that row whose
    step is held back (server/tutor.redacted)."""
    if is_agent:
        return "showing a gap's missing step is the mathematician's tap"
    ck = next((e for e in events if e.get("type") == "check" and e.get("id") == ev["checkId"]), None)
    if ck is None or ck.get("claimId") != ev["claimId"] or ck.get("stage") != "comparison":
        return "no such comparison on this row"
    items = ck.get("items") or []
    if ev["item"] >= len(items) or not tutor.redacted(ck, set())["items"][ev["item"]].get("hidden"):
        return "that item holds no missing step to show"
    return None


async def event_route(request: web.Request) -> web.Response:
    """One event of the page's log, whole: a program and its output stay out of the margin push and are fetched by a tap."""
    board, page = request.match_info["board"], request.match_info["page"]
    if not (valid_name(board) and valid_name(page)):
        return _bad("bad board or page name")
    store = request.app["pages"].store(board, page)
    ev = next((e for e in store.events if e.get("id") == request.match_info["id"]), None)
    if ev is None:
        raise web.HTTPNotFound(text="no such event")
    if ev.get("type") == "check":      # a gap's missing step stays behind its reveal here too
        ev = tutor.redacted(ev, tutor.revealed([e for e in store.events if e.get("type") == "reveal" and e.get("claimId") == ev.get("claimId")]))
    return web.json_response(ev)


async def probe_results(request: web.Request) -> web.Response:
    data = await request.json()
    MEASUREMENTS.mkdir(parents=True, exist_ok=True)
    p = MEASUREMENTS / f"m0-pointer-probe-{time.strftime('%Y%m%d-%H%M%S')}.json"
    p.write_text(json.dumps(data, indent=1))
    return web.Response(text=str(p.relative_to(ROOT)))


def loopback_peer(request: web.Request) -> bool:
    """Whether the connection comes from this machine: the page drivers do; a browser through the front does not."""
    peer = request.transport.get_extra_info("peername") if request.transport else None
    host = str(peer[0]) if peer else ""
    return host == "::1" or host.startswith("127.")


async def ws_handler(request: web.Request) -> web.WebSocketResponse:
    board = request.query.get("board", "")
    page = request.query.get("page", "")
    # a browser's socket only from the page this server served (the same_origin middleware, server/origin.py);
    # the agents' only from this machine's drivers, which hold the drivers' token
    proto = page_origin.driver_protocol(request.headers.get("Sec-WebSocket-Protocol"), request.app.get("agent_token")) \
        if loopback_peer(request) else None
    if request.query.get("author") == "agents" and not (from_driver(request) or proto):
        return web.Response(status=403, text="the agents' socket is this installation's page drivers' only")
    # a driver's socket takes its largest event, an output kept whole (`origin.DRIVER_MSG_MAX`); a page's keeps the
    # library's own limit
    ws = web.WebSocketResponse(heartbeat=20, protocols=(proto,) if proto else (),
                               **({"max_msg_size": page_origin.DRIVER_MSG_MAX} if from_driver(request) or proto else {}))
    await ws.prepare(request)
    if not (valid_name(board) and valid_name(page)):
        await ws.send_json({"type": "error", "id": None, "reason": "bad board or page name"})
        await ws.close()
        return ws

    pages: Pages = request.app["pages"]
    store = pages.store(board, page)
    branch = request.query.get("branch") or history.MAIN    # the working copy this socket writes to
    if branch not in history.branches(store.events):
        await ws.send_json({"type": "error", "id": None, "reason": f"no branch {branch} on this page"})
        await ws.close()
        return ws
    peers = pages.sockets.setdefault((board, page), set())
    peers.add(ws)
    pages.branch_of[ws] = branch
    is_agent = request.query.get("author") == "agents"       # the strip says whether the agents are on the page
    if is_agent:
        pages.agents.setdefault((board, page), {})[ws] = request
    try:                                 # from here on the finally undoes the two lines above, whatever fails
        await ws.send_json({"type": "hello", "board": board, "page": page, "seq": store.seq,
                            **({"commit": request.app["commit"]} if request.app.get("commit") else {})})   # a page reloads on another (R-143)
        resume_recognitions(request.app, store)
        log.info("ws open %s/%s (%d sockets%s)", board, page, len(peers), ", agents" if is_agent else "")
        if is_agent:
            await push_margin(request.app, store)
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                ev = json.loads(msg.data)
            except json.JSONDecodeError:
                await ws.send_json({"type": "error", "id": None, "reason": "not JSON"})
                continue
            if isinstance(ev, dict) and ev.get("type") == "capture":
                capture.note(pages.root, board, page, "browser", {"items": ev.get("items") or []})      # never logged, never acknowledged
                continue
            if isinstance(ev, dict) and ev.get("type") == "ticker" and is_agent:
                # the Chair's live token counts, and every job's on its row: to the page's
                # browsers only, never logged, never acknowledged
                await broadcast(pages, board, page, {k: v for k, v in ev.items() if k in TICKER_KEYS}, exclude=ws)
                continue
            if isinstance(ev, dict) and branch != history.MAIN and ev.get("type") not in history.PAGE_LEVEL:
                ev["branch"] = branch           # before any gate reads the page: the gates read this branch's fold
            if isinstance(ev, dict) and ev.get("type") != "output" and ev.get("id") in store.seqs:
                # a lost ack sent again: acknowledged, and not applied a second time
                await ws.send_json({"type": "ack", "id": ev["id"], "seq": store.seqs[ev["id"]], "kept": True})
                continue
            if isinstance(ev, dict) and ev.get("type") == "text" and ev.get("via") in ("chair", "chair-ask"):    # a row the Chair writes
                if ev.get("via") == "chair" or not is_agent:
                    await ws.send_json({"type": "error", "id": ev.get("id"), "reason": "a row the Chair writes is the Chair's; the Chair puts no text on the sheet (R-104)"})
                    continue
                placed = chair_ask(store, ev)
                if isinstance(placed, str):
                    await ws.send_json({"type": "error", "id": ev.get("id"), "reason": placed})
                    continue
                ev = placed
            if isinstance(ev, dict) and ev.get("type") == "source":
                # a tap on the Chair's proposal to fetch a URL (R-289): the mathematician's only, taken once; the URL and
                # what it fetches are the proposal's, never the client's, read again against the repository hosts' entries
                placed = source_of_tap(store, ev) if not is_agent else "a source is fetched on the mathematician's tap on the Chair's proposal"
                if isinstance(placed, str):
                    await ws.send_json({"type": "error", "id": ev.get("id"), "reason": placed})
                    continue
                ev = placed
            elif isinstance(ev, dict) and ev.get("type") == "sourceReview":
                # a tap on the Chair's proposal to review a theorem of a Lean source (R-290): the mathematician's, once
                placed = review_of_tap(store, ev) if not is_agent else "a source is reviewed on the mathematician's tap on the Chair's proposal"
                if isinstance(placed, str):
                    await ws.send_json({"type": "error", "id": ev.get("id"), "reason": placed})
                    continue
                ev = placed
            elif isinstance(ev, dict) and ev.get("type") == "typeset" and ev.get("via") == "chair":    # the learner's answer (R-285)
                placed = chair_answer(store, ev) if not is_agent else "an agent puts nothing on the sheet (R-104)"
                if isinstance(placed, str):
                    await ws.send_json({"type": "error", "id": ev.get("id"), "reason": placed})
                    continue
                ev = placed
            elif isinstance(ev, dict) and ev.get("type") == "typeset":
                ev = {k: v for k, v in ev.items() if k not in ("answers", "sayId")}     # only the server says what answers what
            if isinstance(ev, dict) and ev.get("type") == "claim" and ev.get("kind") == "note" and ev.get("about"):
                ev = page_plans.bind_note_steps(store.state(), ev)     # a note on c1.3, bound to c1's selected answer
            reason = validate(ev)
            if reason is None and (ev.get("board", board) != board or ev.get("page", page) != page):
                reason = "event addressed to another page"
            if reason is None and ev.get("via") == "external":
                reason = "an event of a program comes over the program's routes, never from a socket (R-259)"
            if reason is None and is_agent and ev["type"] in ("say", "stop"):
                reason = "a say or a stop is the mathematician's; the Chair writes chair events"
            if reason is None and not is_agent and ev["type"] == "chair":
                reason = "a chair event is the Chair's"
            if reason is None and ev["type"] == "halt" and (is_agent or not ev.get("claimId")):
                # a halt from a socket is a row's Stop, the mathematician's; cancel all at a hold is the server's (/api/hold)
                reason = "a halt from the page names its row (the row's Stop); cancel all is the hold's"
            if reason is None and ev["type"] == "page":
                reason = "a page's kind and links are the server's (POST /api/boards/…/pages)"
            if reason is None and not is_agent and ev["type"] in ("check", "hint"):
                reason = "a check or a hint is an agent's record"
            if reason is None and ev.get("aside") and ev["type"] in ("say", "chair", "stop") and not tutor.is_tutor(store.state(branch)):
                reason = "an aside is a tutor page's: the conversation with the Chair beside the lesson (R-284)"
            if reason is None and ev["type"] == "say" and ev.get("opens"):
                reason = "a tutor page's first message is the server's, written when the page is opened"
            if reason is None and ev["type"] == "paper":
                reason = "a paper is attached through POST /api/pages/…/papers, which stores its file"
            if reason is None and ev["type"] == "report" and not is_agent:
                reason = "a report is asked for through POST /api/pages/…/reports"
            if reason is None and ev["type"] == "report" and is_agent and ev.get("status") in ("stop", "go"):
                reason = "stop and go are the mathematician's taps"
            if reason is None and ev["type"] == "report" and is_agent and ev.get("status") == "requested" and ev.get("author") != "chair":
                reason = "the driver asks for a report only as the Chair's tap (page.do report)"
            if (reason is None and ev["type"] == "report" and is_agent and ev.get("status") == "requested"
                    and ev.get("sources") is not True):
                reason = await tex_missing(request.app)
            if reason is None and not is_agent and ev["type"] == "paperState":
                reason = "a paper's state is its reading's; Retry is POST …/papers/{id}/retry"
            if reason is None and not is_agent and ev["type"] == "output":
                reason = "an output is what an agent read; the agents keep it"
            if reason is None and ev["type"] == "output" and any(e.get("id") == ev["id"] for e in store.events if e.get("type") == "output"):
                await ws.send_json({"type": "ack", "id": ev["id"], "seq": 0, "kept": True})     # kept already: once is enough
                continue
            if reason is None and is_agent and ev["type"] == "text" and ev.get("via") != "chair-ask":
                reason = "typed text is the author's ink; an agent's ink is a figure the server places (R-83)"
            if reason is None:
                reason = socket_refusal(ev["type"], is_agent)       # who may write what (server/schema.py, R-239)
            if reason is None and ev["type"] == "mask" and not any(s["id"] == ev["target"] and s.get("typeset") for s in store.state(branch)["strokes"]):
                reason = "a mask erases from a typeset object on the page"
            if reason is None and ev["type"] in ("commit", "tag", "branch", "reset", "review") and is_agent and ev.get("via") != "chair":
                reason = "the page's history is the mathematician's taps, or the Chair's on their word (page.history)"
            if reason is None and ev["type"] in ("commit", "tag", "reset", "branch"):
                got = history_event(store, ev)
                if isinstance(got, str):
                    reason = got
                else:
                    ev = got
            if reason is None and ev["type"] in ("signature", "request", "forget", "review") or (reason is None and not is_agent
                                                                                                 and ev["type"] in REVIEW_LOCKED):
                here_state = store.state(branch)
                pend = here_state.get("pending")
                if ev["type"] == "review":
                    reason = review_refusal(pend, ev, is_agent, here_state.get("definitions") or [])
                    if reason is None and ev["action"] == "offer":      # an outdated or unknown offer is refused before it is logged
                        made = page_review.offer_events(here_state, {e["id"]: e for e in store.events if e.get("type") == "statement"}, ev)
                        reason = made if isinstance(made, str) else None
                elif not is_agent and pend and pend.get("review") and ev["type"] in REVIEW_LOCKED and not (
                        # a new definition of the change may be forgotten in the review: one of two for a name
                        ev["type"] == "forget" and ev.get("claimId") in {c["claimId"] for c in pend["clashes"] if c["claimId"] != c["signedClaimId"]}):
                    # the review is open: the page is read-only for the mathematician until Accept or Cancel
                    reason = "a review is open: the page is read-only until you accept or cancel it"
                else:
                    # a change pending: Prove, Formalise, Re-formalize held on the rows it reaches
                    reason = page_review.held(pend, ev) or (page_review.forget_refusal(here_state, ev) if ev["type"] == "forget" else None)
            if reason is None and (ev["type"] == "section" or (ev["type"] in ("forget", "unforget") and ev.get("sectionId"))):
                # a row stands in one section, decided at the write (R-280, invariant 9); a section written from notes
                # that take the place of fallen ones continues that section, with its identifier (R-282)
                ev = page_sections.settle(store.state(branch), history.visible(store.events, branch), ev)
                reason = page_sections.write_refusal(store.state(branch), history.visible(store.events, branch), ev)
            if reason is None and ev["type"] == "fix":           # Fix (R-265): the mathematician starts it, the agents end it
                reason = ("the agents only end a Fix" if ev.get("action") != "end" else None) if is_agent \
                    else page_fix.start_refusal(store.state(branch), ev)
            if reason is None and ev["type"] == "reveal":        # Show the missing step (R-227): the mathematician's only
                reason = reveal_refusal(store.events, ev, is_agent)
            if reason is None and ev["type"] == "select" and is_agent:
                reason = "selecting a row's answer is the mathematician's tap"
            if reason is None and ev["type"] == "scope" and is_agent:
                reason = "setting an assumption aside is the mathematician's tap"      # server/assumptions.py
            if reason is None and ev["type"] == "withdraw":     # the mathematician's, on the server's list
                if is_agent:
                    reason = "a withdraw is the mathematician's tap"
                elif ev.get("undoes"):
                    if not any(e.get("type") == "withdraw" and e.get("id") == ev["undoes"] and e.get("claimId") == ev["claimId"] for e in store.events):
                        reason = "no such withdraw on this row"
                else:
                    got = withdraw_plan(history.visible(store.events, branch), ev)
                    if isinstance(got, str):
                        reason = got
                    else:
                        ev["statementIds"] = got
            if reason is None and ev["type"] == "request" and not is_agent and not ev.get("stop"):
                # a tap on what has since changed is refused, never acted on (invariant 9): Prove on a statement replaced
                saw = (ev.get("seen") or {}).get("statementId")
                row = next((c for c in store.state(branch)["claims"] if c["id"] == ev.get("claimId")), None)
                if saw and ev.get("verb") == "prove" and row and row.get("statementId") not in (None, saw):
                    reason = "this row was stated again since you saw it: read the new statement first"
            if reason is None and not is_agent and (ev["type"] == "signature" or (ev["type"] == "request" and not ev.get("stop")
                                                                                and ev.get("verb") in TUTOR_KEPT_VERBS)):
                reason = derived_refusal(store.state(branch), ev)
            if reason is None and ev["type"] == "signature" and ev.get("statementId") in withdrawn(store.events):
                reason = "that statement was withdrawn"
            if reason is None and ev["type"] == "signature" and not is_agent and (store.state(branch).get("pending") or {}).get("review"):
                ev["inReview"] = True            # counts as the row's own on Accept (server/defs.table)
            if reason is None and ev["type"] == "signature":
                # gates 1 and 3 (server/defs.py): one name, one signed definition; a statement on signed ones only
                reason = page_defs.sign_refusal(store.state(branch), ev, {e["id"]: e for e in store.events if e.get("type") == "statement"})
            if reason is None and ev["type"] == "say" and ev.get("via") == "chair":
                # a tap on an offer of the Chair's: a message with the offer's words, which starts a task
                got = chair_proposal(store, ev, "task")
                if isinstance(got, str):
                    reason = got
                else:
                    ev["text"] = got[1]["text"]
                    # the tap goes on in the conversation of the reply that offered it (R-284)
                    ev.pop("aside", None)
                    if got[0].get("aside"):
                        ev["aside"] = True
            if reason is None and ev["type"] == "request" and ev.get("via") == "chair" and not is_agent and not ev.get("stop"):
                # a tap on the Chair's proposal of a research task (R-65): the mathematician's request, for the row and with
                # the question the proposal names, taken once
                got = chair_proposal(store, ev, "research")
                if isinstance(got, str):
                    reason = got
                else:
                    row = next((c for c in store.state(branch)["claims"] if c.get("ref") == got[1].get("row")), None)
                    if row is None or row["id"] != ev.get("claimId") or ev.get("verb") != "research":
                        reason = f"that proposal is a research task on {got[1].get('row')}"
                    else:
                        ev.pop("question", None)
                        if got[1].get("question"):
                            ev["question"] = got[1]["question"]
            if reason:
                await ws.send_json({"type": "error", "id": ev.get("id") if isinstance(ev, dict) else None, "reason": reason})
                continue
            ev.setdefault("board", board)
            ev.setdefault("page", page)
            if ev["type"] not in history.PAGE_LEVEL:     # what this socket writes belongs to its branch's working copy
                if branch == history.MAIN:
                    ev.pop("branch", None)
                else:
                    ev["branch"] = branch
            if not is_agent:                     # every action of the mathematician is a checkpoint (R-108)
                request.app["checkpoints"].touch()
                acted(request.app)
                request.app["storage"].checkpoint()
            claim, own = None, []
            if ev["type"] == "adopt":            # checked against the page, like a citation against the corpus
                claim = chair_row(store, ev) if ev.get("via") == "chair" else adopted_claim(store, ev)
                if isinstance(claim, str):
                    await ws.send_json({"type": "error", "id": ev["id"], "reason": claim})
                    continue
                own = [claim]
                # Replace replaces: the button says "Replace n1 by a claim", so n1 does not stand on beside its replacement, a
                # note still steering every job. The old row is forgotten with the adopt; ctrl+z takes both back (the ack names it).
                if ev.get("via") == "chair" and claim.get("replaces"):
                    old = next((c for c in store.state()["claims"] if c.get("ref") == claim["replaces"]), None)
                    if old is not None:
                        own.append({"type": "forget", "id": f"f-{int(time.time() * 1000)}-{random_hex(6)}", "board": claim["board"],
                                    "page": claim["page"], "author": ev.get("author") or "server", "t0": int(time.time() * 1000),
                                    "claimId": old["id"], "replacedBy": claim["id"]})
            first = []                           # the server's own events that must stand before this one
            if ev["type"] == "request" and ev.get("verb") == "reformalise":
                row = reformulated_row(store, ev)
                if isinstance(row, str):
                    await ws.send_json({"type": "error", "id": ev["id"], "reason": row})
                    continue
                if row:                          # a refuted row is kept; the tap formalises a new row in its place
                    first = [row]
                    ev.update(claimId=row["id"], verb="formalise", reformulates=row["reformulates"])
            if ev["type"] == "request" and ev.get("verb") == "formalise plan" and not ev.get("stop"):
                # a Stop adopts nothing: it would bring back the steps just forgotten
                rows = plan_rows(store, ev)
                if isinstance(rows, str):
                    await ws.send_json({"type": "error", "id": ev["id"], "reason": rows})
                    continue
                first = rows                     # the steps are rows before the driver reads the request
            if ev["type"] == "citation":         # R-6: the server repeats the verbatim check against the corpus
                for k in ("fromCitationId", "typeset", "sourceKind", "url", "licence", "identified", "matched", "paperRef", "shelf"):
                    ev.pop(k, None)                      # the server's own words; nobody else may say them
                pid = ev.get("paperId", "")
                if pid.startswith("page:"):              # a page's paper: verified in the page's index, its standing the fold's
                    paper = next((p for p in store.state()["papers"] if p["id"] == pid[5:]), None)
                    root = page_papers.index_dir(request.app["pages"].root, board, page)
                    loc = verify_passage(pid[5:], ev.get("locator") or {}, ev.get("passage", ""), root=root) if paper else None
                    ident = (paper or {}).get("identified") or {}
                    ev["verified"] = loc is not None and ident.get("status") in ("published", "preprint")    # an unidentified paper is context only
                    if paper:
                        ev.update(identified=ident or {"status": "unidentified"}, paperRef=paper.get("ref"),
                                  title=paper.get("title") or paper.get("name"), authors=", ".join(paper.get("authors") or []) or None,
                                  shelf={"by": "mathematician", "paper": paper.get("ref")})
                    if loc:
                        ev["matched"] = loc.get("source") or "text"
                        ev["locator"] = {k: v for k, v in loc.items() if k != "source"}
                else:
                    loc = verify_passage(pid, ev.get("locator") or {}, ev.get("passage", ""))
                    ev["verified"] = loc is not None
                    if loc:
                        ev["locator"] = {k: v for k, v in loc.items() if k != "source"}
                    ev["shelf"] = shelf(pid) if load_paper(pid) else {}
                    source = load_paper(pid) or {}
                    if source.get("kind") in ("reference", "review", "public-domain"):    # an entry of the named-theorem index, a zbMATH review,
                        # or a work out of copyright downloaded whole: the kind, the licence, the url, as the local copy says
                        ev.update(sourceKind=source["kind"], url=source.get("url"), licence=source.get("licence"))
                    if loc and source.get("kind") == "public-domain":       # the book's own page number, where the scan has it
                        pg = next((p for p in source.get("pages") or [] if p.get("page") == loc["page"]), {})
                        if pg.get("printed"):
                            ev["locator"]["printed"] = pg["printed"]
                own = literature_rows(store, ev)         # a passage found on a Literature tap becomes a row of its own
            if ev["type"] == "figure" and "strokes" not in ev:     # an agent's plot or diagram: placed, cut, and a row of its own
                state = store.state()
                fig = figures.placed(ev, store.events, state)
                if isinstance(fig, str):
                    await ws.send_json({"type": "error", "id": ev["id"], "reason": fig})
                    continue
                ev = fig
                own = [figures.row(ev, state, {e.get("id") for e in store.events if e.get("type") == "claim"})]
            if ev["type"] == "lesson":            # a tap keeping a lesson the Chair proposed (server/lessons.py)
                kept = keep_lesson(request.app, store, ev) if not is_agent else "a lesson is kept by the mathematician's tap"
                if isinstance(kept, str):
                    await ws.send_json({"type": "error", "id": ev["id"], "reason": kept})
                    continue
                ev["lesson"] = kept["lesson"]
            if ev["type"] == "reply" and ev.get("mode") == "plan" and is_agent:
                own = helper_rows(store, ev)     # the lemmas of a stuck search's skeleton become rows
            if ev["type"] == "text":             # typed text: the server lays it out, whatever strokes the client sent
                ev = ev if ev.get("via") == "chair-ask" else typed.materialise(ev)     # the Chair's row has no ink (R-104)
                if ev.get("via") == "chair-ask":    # and the question row on it, written by the server
                    row = asked_row(ev, store.state())
                    own = [row, *asked_tap(ev, row)]
            if ev["type"] == "typeset":          # a typeset object: logged with the box its outline fills, never laid out again
                ev = typeset.materialise(ev)
                if ev.get("answers"):            # the learner's answer: its note on the exercise and Check answer
                    own = answer_rows(ev, store.state(branch))
            for mine in first + own:             # the server's own events of this tap, on the tap's branch
                if branch != history.MAIN and mine.get("type") not in history.PAGE_LEVEL:
                    mine["branch"] = branch
            here = None if ev["type"] in history.PAGE_LEVEL else branch
            pending_before = (store.state(branch).get("pending") if (ev["type"] == "statement" and ev.get("definition"))
                              or ev["type"] in ("signature", "unforget") else None)
            before = regions_view(store.state(branch)) if ev["type"] in INK_EVENTS else None
            # retyping an editing note's text reads the new text at once, as a lasso of it would (R-282)
            reread = ev["type"] in ("text", "typeset") and not is_agent and page_sections.retyped_note(history.visible(store.events, branch), ev)
            for mine in first:
                await broadcast(pages, board, page, dict(mine, seq=store.append(mine)), branch=here)
            seq = store.append(ev)
            # this event's own clock, for a driver it starts: by the end of this handler `store.events[-1]` may be a later
            # event (on_signature's `ready`), and a driver given that clock would never take the signature
            ev_ts = int(store.events[-1].get("ts") or 0) if store.events and store.events[-1].get("id") == ev["id"] else int(time.time() * 1000)
            accepted = accept_effect(store, ev, branch) if ev["type"] == "review" and ev.get("action") == "accept" else None
            # the server's own events (the row on a Chair's ask, an adopted row) are stored before the ack, so that whoever
            # reads the page after the ack finds them (else the Chair, reading too early, is told its row was not written
            # and writes it twice); they are broadcast after the event
            own_seqs = [store.append(mine) for mine in own]
            detail = (f" points={len(ev['points'])}" if ev["type"] == "stroke"
                      else f" strokes={len(ev['strokes'])} at={ev['at']}" if ev["type"] == "figure"
                      else f" strokes={len(ev['strokes'])} chars={len(ev['source'])}" if ev["type"] == "text"
                      else f" strokeIds={ev['strokeIds']}" if "strokeIds" in ev
                      else f" claimId={ev.get('claimId', '')}")
            log.info("%s/%s seq %d %s %s%s", board, page, seq, ev["type"], ev["id"], detail)
            # the sender of typed text gets the laid-out event back, to draw it; every other socket gets it in the broadcast
            # an adopt's sender gets the row it wrote, so that ctrl+z can take that row back
            await ws.send_json({"type": "ack", "id": ev["id"], "seq": seq, **({"event": dict(ev, seq=seq)} if ev["type"] == "text" or ev.get("answers") else {}),   # a typeset object's outline is the sender's already; an answer's place is the server's
                                **({"claimIds": [m["id"] for m in own if m.get("type") == "claim"],
                                    "replaced": [m["claimId"] for m in own if m.get("type") == "forget"]} if ev["type"] == "adopt" else {})})
            if ev["type"] == "signature":
                asyncio.create_task(on_signature(request.app, store, ev))
            if ev["type"] in ("statement", "review", "signature", "unforget"):
                await after_append(request.app, store, dict(ev, seq=seq), branch, pending_before)
            if ev["type"] == "source":
                start_source(request.app, board, page, dict(ev, seq=seq))
            if ev["type"] == "chair" and ev.get("fix"):
                await fix_forgets(request.app, store, dict(ev, seq=seq), branch)
            if accepted is not None:
                await accept_sent(request.app, store, accepted, branch)
            out = dict(ev, seq=seq)
            if ev["type"] == "restore":     # other clients need the strokes themselves to redraw them, and a mask its object
                present = {s["id"]: s for s in store.state()["strokes"]}
                out["strokes"] = [present[i] for i in ev["strokeIds"] if i in present]
                masks = {m["id"]: {"type": "mask", **m, "target": s["id"]} for s in present.values() for m in s.get("masks") or []}
                if any(i in masks for i in ev["strokeIds"]):
                    out["masks"] = [masks[i] for i in ev["strokeIds"] if i in masks]
            await broadcast(pages, board, page, out, exclude=ws, branch=here)
            for mine, own_seq in zip(own, own_seqs):     # the server's own events go to every socket, the agents' driver included
                await broadcast(pages, board, page, dict(mine, seq=own_seq), branch=here)
            if reread:
                ev = await reread_text(request.app, store, dict(ev, seq=seq), branch, here)
            if ev["type"] == "lasso" and ev.get("region") and ev.get("strokeIds"):
                start_recognition(request.app, store, ev["id"], ev["strokeIds"])
                if not is_agent:
                    await ensure_driver(request.app, board, page, store.events[-1].get("ts") or 0, branch=branch)
            if ev["type"] in MARGIN_TRIGGERS or (before is not None and regions_view(store.state(branch)) != before):
                await push_margin(request.app, store)       # an ink event pushes only when a region or a claim changed
            # a review's tap (R-290) may come long after the page's driver went idle: it starts one, as a request does
            if (ev["type"] in ("request", "signature", "answer", "adopt", "say", "stop", "fix", "sourceReview") or ev.get("answers")) and not is_agent:
                await ensure_driver(request.app, board, page, ev_ts, branch=branch)
    finally:
        peers.discard(ws)
        pages.branch_of.pop(ws, None)
        if is_agent:
            pages.agents.get((board, page), {}).pop(ws, None)
            await push_margin(request.app, store)
        log.info("ws closed %s/%s (%d sockets)", board, page, len(peers))
    return ws


async def index(request: web.Request) -> web.FileResponse:
    """A board's page when the address names one; otherwise the welcome page with the list of boards."""
    return web.FileResponse(CLIENT / ("index.html" if request.query.get("board") else "welcome.html"))


async def about_route(request: web.Request) -> web.Response:
    """The About page: the commit running and the acknowledgements (server/about.py)."""
    return web.Response(text=about.page(request.app["acknowledgements"], request.app.get("commit")), content_type="text/html")


async def probe_index(request: web.Request) -> web.FileResponse:
    return web.FileResponse(CLIENT / "probe" / "index.html")


PING_HOLD_MAX_MS = 1000   # a driver's poll holds 25 ms; the cap keeps a stray ?hold from tying up a request for long


async def probe_ping(request: web.Request) -> web.Response:
    """The smallest answer the server gives: the probe measures the round trip from the tablet on it. `?hold=<ms>`
    answers that much later (at most PING_HOLD_MAX_MS): the page's drivers poll with it, so that each poll lasts as
    long in real time as it advances headless Chrome's virtual time (client/probe/drive.js, waitFor)."""
    try:
        hold = min(max(int(request.query.get("hold", "0")), 0), PING_HOLD_MAX_MS)
    except ValueError:
        hold = 0
    if hold:
        await asyncio.sleep(hold / 1000)
    return web.Response(text="ok", headers={"Cache-Control": "no-store"})


def origin_names(app: web.Application) -> frozenset[str]:
    """The DNS names this server answers to (server/origin.py): [server] names, the hosted front's, and the door's
    (server/door.py) when it is on."""
    names = page_origin.allowed_names((app.get("config") or {}).get("server"), app.get("instance"))
    return names | frozenset(app.get("door_names") or ())


@web.middleware
async def no_cache(request: web.Request, handler):
    """Static files revalidate on every load: a stale module next to a fresh one breaks the page."""
    resp = await handler(request)
    if request.method in ("GET", "HEAD") and not request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


def make_app(pages_root: Path = PAGES, recogniser: dict | None = None, kernel_url: str | None = None, *,
             autostart: bool = False, speech_cfg: dict | None = None, orphans_in: Path | None = None,
             agent_token: str | None = None, external_token: str | None = None) -> web.Application:
    """`autostart` (drivers started by the server) is off unless main() reads it from the config: a test app must
    never start a real process. `orphans_in` (the drivers' pid files, main() passes .run) closes at startup what a driver
    gone with the last server left open. `agent_token` is the page drivers' secret; without one, the one in
    .run/agents.token (server/bearer.py), written when missing. `external_token` is the secret of a program that is a
    client (server/external.py), likewise from .run/external.token."""
    # the Host and Origin check first, then the door's gate and every page's security headers (server/door.py)
    app = web.Application(client_max_size=8 * 1024 * 1024,
                          middlewares=[page_origin.middleware(origin_names), page_door.middleware(loopback_peer), no_cache])
    app["agent_token"] = agent_token or server_bearer.ensure(server_bearer.AGENTS_TOKEN)
    app["external_token"] = external_token or server_bearer.ensure(server_bearer.EXTERNAL_TOKEN)
    app["pages"] = Pages(pages_root)
    cfg = load_config() if recogniser is None else {}
    app["recogniser"] = recogniser if recogniser is not None else cfg.get("recogniser", {})
    prompt = (app["recogniser"] or {}).get("prompt", "unified")
    if app["recogniser"] and prompt not in PROMPTS:       # a typo here would surface only at the first lasso
        raise ValueError(f"[recogniser] prompt {prompt!r} is not one of {', '.join(PROMPTS)}")
    app["proxy_cfg"] = cfg.get("proxy", {})
    app["speech"] = speech_cfg if speech_cfg is not None else cfg.get("speech", {})    # voice; a test app passes its own
    app["config"] = {**cfg, "speech": app["speech"]} if app["speech"] else cfg     # the speech a test app passes, for consent's off-states
    app["config_root"] = ROOT
    app["provider_probes"] = {}                  # (model, provider, kind) -> the task of a probe the gear asked for
    app["catalogue"] = {}                  # OpenRouter's models, kept for CATALOGUE_S
    app["models"] = models_from_config(cfg)
    app["kernel_urls"] = [kernel_url.rstrip("/")] if kernel_url else kernel_urls(cfg)
    app["kernel_by_consent"] = not kernel_url
    app["mathlib_rev"] = mathlib_rev(cfg)
    app["commit"] = _commit()              # the revision a lesson is made under, as a certificate names its environment
    app["git_root"] = ROOT
    app["acknowledgements"] = ROOT / "ACKNOWLEDGEMENTS.md"   # the About page's credit, read on every request
    app["run_dir"] = orphans_in if orphans_in is not None else ROOT / ".run"     # the drivers' pid files and update-seen (R-143)
    app["last_action"] = [time.time()]     # a start counts as an action: an update waits its full idle time after another
    app["kernel_pick"] = [None, 0.0]
    app["sandbox_url"] = (cfg.get("sandbox", {}).get("url") or "").rstrip("/")
    app["egress"] = Egress() if cfg.get("librarian", {}).get("online") else None       # for the strip's count of lookups
    app["kernel_cfg"] = cfg.get("kernel", {})
    app["instance"] = cfg.get("instance", {})       # who works here and the public address, on a hosted box
    app["wsl"] = releases.under_wsl()               # the notice of a new release says where to type the command
    app["consent_pending"] = []                     # a consent a paired device asked to turn on, until confirmed here
    agents_cfg = cfg.get("agents", {})
    app["autostart"] = bool(autostart)
    app["agents_idle_s"] = agents_cfg.get("idle_s", 1800)
    app["spawn_driver"] = spawn_driver
    app.on_cleanup.append(stop_drivers)
    # one daily limit and a hold on spending the mathematician has not seen (R-108): the proxy counts
    app["spend_proxy"] = spending.Proxy(app["proxy_cfg"])
    app["checkpoints"] = spending.Checkpoints(app["spend_proxy"])
    # and one storage budget with a hold of its own reason (R-112): the server measures
    app["storage"] = storage.Storage(pages_root)
    app["local_services"] = local_services(cfg)

    async def start_hold_watch(app_):
        app_["hold_watch"] = asyncio.create_task(watch_hold(app_))
        app_["storage_watch"] = asyncio.create_task(watch_storage(app_))

    async def stop_hold_watch(app_):
        for k in ("hold_watch", "storage_watch", "release_watch"):
            t = app_.get(k)
            if t:
                t.cancel()
    if orphans_in is not None:
        async def start_orphan_sweep(app_):
            app_["orphan_sweep"] = asyncio.create_task(close_orphans(app_, orphans_in))
        app.on_startup.append(start_orphan_sweep)
    app.on_startup.append(start_hold_watch)
    app.on_startup.append(fail_cut_fetches)
    app.on_startup.append(fail_cut_sources)

    async def keep_first_seen(app_):
        updates.first_seen(app_["run_dir"], app_["commit"])

    async def start_release_watch(app_):
        app_["release_watch"] = asyncio.create_task(watch_releases(app_))
    if orphans_in is not None:                 # the real server only (main() passes .run): a test app writes no file of the checkout
        app.on_startup.append(keep_first_seen)
        app.on_startup.append(start_release_watch)       # nor asks GitHub
    app.on_cleanup.append(stop_hold_watch)
    app["papers_io"] = {"egress": None, "fetches": set()}     # the fetches of papers under way; tests put a fake gateway here
    app["recog_lock"] = asyncio.Semaphore(1)
    app["recognising"] = set()              # (board, page, lasso id) with a reading under way
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/api/boards", boards_route)
    app.router.add_get("/api/me", me_route)
    app.router.add_post("/api/boards/{board}/archive", archive_board)
    app.router.add_post("/api/archive/{id}/restore", restore_board)
    app.router.add_get("/api/boards/{board}", board_pages)
    app.router.add_post("/api/boards/{board}/pages", new_page)
    app.router.add_get("/api/pages/{board}/{page}", page_state)
    app.router.add_delete("/api/pages/{board}/{page}", delete_page)
    app.router.add_get("/api/pages/{board}/{page}/export", page_export)
    app.router.add_get("/api/pages/{board}/{page}/reset", reset_preview)
    app.router.add_post("/api/pages/{board}/{page}/copy", copy_rows)
    app.router.add_get("/api/pages/{board}/{page}/events/{id}", event_route)
    app.router.add_get("/api/pages/{board}/{page}/evidence/{claimId}", row_evidence)
    app.router.add_get("/api/pages/{board}/{page}/archive", page_archive)
    app.router.add_get("/api/pages/{board}/{page}/report.zip", page_report)
    app.router.add_route("*", "/api/pages/{board}/{page}/reports", reports_route)
    app.router.add_post("/api/pages/{board}/{page}/reports/{id}/try", report_draft)
    app.router.add_put("/api/pages/{board}/{page}/reports/{id}", report_final)
    app.router.add_get("/api/pages/{board}/{page}/reports/{id}/{file:bundle\\.zip|report\\.pdf}", report_file)
    app.router.add_post("/api/pages/{board}/{page}/recognise", recognise_route)
    app.router.add_post("/api/pages/{board}/{page}/render", render_route)
    app.router.add_post("/api/pages/{board}/{page}/speech", speech_route)
    app.router.add_route("*", "/api/pages/{board}/{page}/papers", papers_route)
    app.router.add_get("/api/pages/{board}/{page}/sources", sources_route)
    app.router.add_get("/api/pages/{board}/{page}/sources/{id}/files", source_files)
    app.router.add_get("/api/pages/{board}/{page}/sources/{id}/file", source_file)
    app.router.add_get("/api/pages/{board}/{page}/sources/{id}/grep", source_grep)
    app.router.add_get("/api/pages/{board}/{page}/papers/search", papers_search)
    app.router.add_get("/api/pages/{board}/{page}/papers/{id}/file", paper_file)
    app.router.add_get("/api/pages/{board}/{page}/papers/{id}/at", paper_at)
    app.router.add_get("/api/pages/{board}/{page}/papers/{id}/results", paper_results)
    app.router.add_get("/api/pages/{board}/{page}/papers/{id}/cites", paper_cites)
    app.router.add_post("/api/pages/{board}/{page}/papers/{id}/retry", paper_retry)
    app.router.add_put("/api/pages/{board}/{page}/papers/{id}/pages", paper_pages)
    app.router.add_get("/api/corpus", corpus_route)
    app.router.add_get("/api/budget", budget_route)
    app.router.add_get("/api/status", status_route)
    app.router.add_get("/api/consent", consent_route)
    app.router.add_get("/api/spending", spending_route)
    app.router.add_get("/api/formaliser", formaliser_route)
    app.router.add_put("/api/formaliser", formaliser_route)
    app.router.add_put("/api/spending", spending_route)
    app.router.add_post("/api/hold", hold_route)
    app.router.add_get("/api/idle", idle_route)
    app.router.add_route("GET", "/api/changes", changes_route)
    app.router.add_route("POST", "/api/changes", changes_route)
    app.router.add_route("GET", "/api/release", release_route)
    app.router.add_route("POST", "/api/release", release_route)
    app.router.add_route("*", "/api/storage", storage_route)
    app.router.add_route("*", "/api/lessons", lessons_route)
    app.router.add_put("/api/consent", consent_route)
    app.router.add_post("/api/consent/confirm", consent_confirm_route)
    app.router.add_get("/pair", pair_page)
    app.router.add_post("/api/door/pairing", door_pairing_route)
    app.router.add_post("/api/door/claim", door_claim_route)
    app.router.add_get("/api/door", door_route)
    app.router.add_delete("/api/door/devices/{id}", door_revoke_route)
    app.router.add_put("/api/consent/domains", consent_domains_route)
    app.router.add_put("/api/consent/mcp", consent_mcp_route)
    app.router.add_get("/api/mcp", mcp_route)
    app.router.add_get("/api/mcp/token", mcp_token_route)
    app.router.add_get("/api/models/catalogue", catalogue_route)
    app.router.add_get("/api/log", log_route)
    app.router.add_put("/api/models/quick", quick_route)
    app.router.add_put("/api/models/edits", edits_route)
    app.router.add_get("/api/providers", providers_route)
    app.router.add_put("/api/providers", providers_route)
    from server import external         # here: it reads this module's helpers
    external.add_routes(app)
    app.router.add_post("/probe/results", probe_results)
    app.router.add_get("/", index)
    app.router.add_get("/about", about_route)
    app.router.add_get("/probe/", probe_index)
    app.router.add_get("/probe/ping", probe_ping)
    app.router.add_get("/tablet/ca.crt", tablet_ca)
    app.router.add_static("/", CLIENT, show_index=False)
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    stevinlog.install("server")                 # its own lines, not the access log, into the central log too
    server = load_config().get("server", {})
    host, port = server.get("host", "127.0.0.1"), int(server.get("port", 8765))
    if len(sys.argv) > 1:
        port = int(sys.argv[1])
    cfg = load_config()
    consent.require_stated(cfg, consent.egress_config(), who="server")
    old = page_format.outdated(PAGES)           # a page in another format is migrated first, offline (R-241)
    if old:
        log.error("%d page(s) not in format %d, such as %s: ./stevinctl records migrate (./stevinctl start migrates; "
                  "./stevinctl records restore takes the last migration back, for an older checkout)",
                  len(old), page_format.CURRENT, old[0].relative_to(PAGES))
        sys.exit(1)
    autostart = bool((cfg.get("agents") or {}).get("autostart", False))
    log.info("serving %s on http://%s:%d/  pages -> %s  drivers %s", CLIENT, host, port, PAGES, "on demand" if autostart else "by hand")
    # HTTPS beside HTTP for the tablet: its browser lends the microphone only to a secure page. On when the
    # certificates of scripts/tablet/certs.py exist; the computer's own browser keeps http://localhost.
    ssl_ctx = tls_context(server)
    hosts = host if isinstance(host, list) else [host]
    app = make_app(autostart=autostart, orphans_in=ROOT / ".run")
    door_state = page_door.load()
    if door_state["on"]:
        # The door (server/door.py): plain HTTP on loopback alone, HTTPS on the network, the gate on every request
        # from the network. Not for an installation whose server already listens beyond loopback (a hosted worker's,
        # whose front holds the door).
        if any(h not in ("127.0.0.1", "::1", "localhost") for h in hosts):
            log.error("door: [server] host is %s, not loopback; the door stays off (a hosted installation has its front)", hosts)
        else:
            ctx = page_door.tls_context()
            if ctx is None:
                log.error("door: no certificate in %s; ./stevinctl door on makes one. The door stays off", page_door.TLS)
            else:
                app["door"] = page_door.Door()
                app["door_names"] = frozenset(door_state["names"])
                app["door_port"] = tls_port = int(server.get("tls_port", port + 1))
                log.info("door: on, https://%s:%d/ for paired devices, http on loopback only", ", ".join(page_door.addresses()) or "?", tls_port)

                async def serve_door() -> None:
                    runner = web.AppRunner(app)
                    await runner.setup()
                    for sock in listening_sockets(["127.0.0.1"], port):
                        await web.SockSite(runner, sock).start()
                    for sock in listening_sockets(["0.0.0.0"], tls_port):
                        await web.SockSite(runner, sock, ssl_context=ctx).start()
                    stop = asyncio.Event()
                    loop = asyncio.get_running_loop()
                    for sig in (signal.SIGINT, signal.SIGTERM):
                        loop.add_signal_handler(sig, stop.set)
                    await stop.wait()
                    await runner.cleanup()
                asyncio.run(serve_door())
                return
    if ssl_ctx is None:
        web.run_app(app, sock=listening_sockets(hosts, port), print=None)
        return
    tls_port = int(server.get("tls_port", port + 1))      # beside the server's own, so moved by the offset too
    log.info("and on https://%s:%d/ for the tablet (config/tls/)", host, tls_port)

    async def serve() -> None:
        runner = web.AppRunner(app)
        await runner.setup()
        for sock in listening_sockets(hosts, port):
            await web.SockSite(runner, sock).start()
        for sock in listening_sockets(hosts, tls_port):
            await web.SockSite(runner, sock, ssl_context=ssl_ctx).start()
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        await stop.wait()
        await runner.cleanup()
    asyncio.run(serve())


IP_FREEBIND = getattr(socket, "IP_FREEBIND", 15)   # Linux's value; the socket module names it only from Python 3.14


def listening_sockets(hosts: list[str], port: int) -> list[socket.socket]:
    """One listening socket per address of `hosts`, bound even when the address is not up yet (IP_FREEBIND): at boot
    the server may reach its bind before wg-quick gives wg0 its address, and a failed bind is not tried again. A user unit cannot wait for a system one; the socket need not."""
    out = []
    for h in hosts:
        for fam, kind, proto, _, addr in socket.getaddrinfo(h, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE):
            sock = socket.socket(fam, kind, proto)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if fam == socket.AF_INET and sys.platform == "linux":
                sock.setsockopt(socket.SOL_IP, IP_FREEBIND, 1)
            elif fam == socket.AF_INET6:
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            sock.bind(addr)
            sock.listen(128)
            sock.setblocking(False)
            out.append(sock)
    return out


TLS_DIR = ROOT / "config" / "tls"


def tls_context(server_cfg: dict):
    """The server certificate of scripts/tablet/certs.py as an SSL context, or None when there is none."""
    crt, key = TLS_DIR / "server.crt", TLS_DIR / "server.key"
    if server_cfg.get("tls") is False or not (crt.exists() and key.exists()):
        return None
    import ssl
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(str(crt), str(key))
    return ctx


async def tablet_ca(request: web.Request) -> web.Response:
    """The local authority's public certificate, for the tablet to install once: the door's (server/door.py) when it is
    on, else the hotspot's (scripts/tablet/certs.py)."""
    crt = page_door.TLS / "ca.crt" if request.app.get("door") is not None else TLS_DIR / "ca.crt"
    if not crt.exists():
        return web.Response(status=404, text="no local authority yet: ./stevinctl tablet up makes one")
    return web.Response(body=crt.read_bytes(), content_type="application/x-x509-ca-cert",
                        headers={"Content-Disposition": 'attachment; filename="stevin-laptop-ca.crt"'})


if __name__ == "__main__":
    main()
