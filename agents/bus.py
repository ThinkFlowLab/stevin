"""The agents are one more client of the workspace server: they read the folded page, append events
over the WebSocket and get the server's ack and seq, and wait for events other clients append
(answers, signatures). The server broadcasts and folds; marks come out of the fold."""

from __future__ import annotations

import asyncio
from urllib.parse import quote
import json
import time
import uuid

import aiohttp

from server import bearer
from server.origin import DRIVER_MSG_MAX
from server.store import parse_log


def new_id(prefix: str) -> str:
    """The millisecond and 48 random bits: a plan makes many nodes and events within one millisecond, and with 16 bits
    two of 14 shared an id about once in 700 trees."""
    return f"{prefix}-{int(time.time() * 1000)}-{uuid.uuid4().hex[:12]}"


class PageBus:
    def __init__(self, server_url: str, board: str, page: str, author: str = "agents", log=None, branch: str | None = None):
        self.http = server_url.rstrip("/")
        # a branch's working copy (server/history.py): the socket and every read are of that branch; the server
        # stamps what is written with it
        self.branch = branch if branch and branch != "main" else None
        self.ws_url = (self.http.replace("http://", "ws://").replace("https://", "wss://")
                       + f"/ws?board={board}&page={page}&author={author}" + (f"&branch={quote(self.branch)}" if self.branch else ""))
        self.board, self.page, self.author = board, page, author
        self.log = log or (lambda *a: None)
        self.session: aiohttp.ClientSession | None = None
        self.ws = None
        self.pending: dict[str, asyncio.Future] = {}
        self.inbox: list[dict] = []
        self.waiters: list[tuple] = []
        self._reader: asyncio.Task | None = None
        self.seq = 0
        self.closed: str | None = None        # why the page went away (the server's `closed`, or the socket ending)

    async def __aenter__(self):
        # every request and the socket carry the drivers' token: the server knows its own drivers by it (server/origin.py)
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None), headers=bearer.agents_headers())
        # the server sends every event whole, and an accepted assembly's certificate holds each of its parts: read
        # as large a message as the server takes from a driver, or aiohttp's 4 MiB closes the socket and the driver ends
        self.ws = await self.session.ws_connect(self.ws_url, heartbeat=20, max_msg_size=DRIVER_MSG_MAX)
        hello = await self.ws.receive_json()
        self.seq = hello.get("seq", 0)
        self._reader = asyncio.create_task(self._read())
        return self

    async def __aexit__(self, *exc):
        if self._reader:
            self._reader.cancel()
        if self.ws:
            await self.ws.close()
        if self.session:
            await self.session.close()

    async def _read(self):
        try:
            async for msg in self.ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    continue
                m = json.loads(msg.data)
                if m.get("type") == "margin":       # the folded page for the browser's margin; the agents read state()
                    continue
                if m.get("type") in ("ack", "error"):
                    fut = self.pending.pop(m.get("id"), None)
                    if fut and not fut.done():
                        fut.set_result(m)
                    continue
                if m.get("type") == "closed":       # the page was deleted under us
                    self.closed = m.get("reason") or "page closed"
                self.seq = max(self.seq, m.get("seq", 0))
                self.inbox.append(m)
                for pred, fut in list(self.waiters):
                    if not fut.done() and pred(m):
                        fut.set_result(m)
        finally:
            # Nothing may block (`doc/spec/8-invariants/invariant-8.md`): a page that went away releases every waiter and every ack.
            self.closed = self.closed or "socket closed"
            gone = {"type": "closed", "reason": self.closed}
            for fut in self.pending.values():
                if not fut.done():
                    fut.set_result({"type": "error", "reason": self.closed})
            self.pending.clear()
            for _, fut in list(self.waiters):
                if not fut.done():
                    fut.set_result(gone)

    async def state(self, strokes: bool = False) -> dict:
        """The page folded; without its ink unless asked: on a page with much ink the strokes are most of the fold,
        and a server folding and serialising them for every search's read can miss the socket's heartbeat and drop
        the driver."""
        params = {**({} if strokes else {"strokes": "0"}), **({"branch": self.branch} if self.branch else {})}
        async with self.session.get(f"{self.http}/api/pages/{self.board}/{self.page}", params=params or None) as r:
            return await r.json()

    async def state_of(self, page: str) -> dict:
        """Another page of the same board, folded without its ink (the page tools); read only."""
        async with self.session.get(f"{self.http}/api/pages/{self.board}/{page}", params={"strokes": "0"}) as r:
            return await r.json()

    async def evidence_of(self, page: str, claim_id: str) -> list[dict]:
        """Every Experimenter result of a row on a page of this board, oldest first (server/store.evidence_of); read only."""
        async with self.session.get(f"{self.http}/api/pages/{self.board}/{page}/evidence/{claim_id}",
                                    params={"branch": self.branch} if self.branch and page == self.page else None) as r:
            return (await r.json()).get("evidence") or []

    async def events(self) -> list[dict]:
        """The page's whole log (the Chair's timeline, server/timeline.py); read only."""
        async with self.session.get(f"{self.http}/api/pages/{self.board}/{self.page}/export",
                                    params={"branch": self.branch} if self.branch else None) as r:
            return parse_log(await r.text())

    async def pages(self) -> list[str]:
        async with self.session.get(f"{self.http}/api/boards/{self.board}") as r:
            return [p["page"] for p in (await r.json()).get("pages", [])]

    async def append(self, ev: dict) -> dict:
        """Send one event; returns the ack (with seq) or raises on a server error."""
        if self.closed:
            raise RuntimeError(f"page closed: {self.closed}")
        ev = {"board": self.board, "page": self.page, "author": self.author, "t0": int(time.time() * 1000), **ev}
        # as the server's socket counts it; a message past what it takes would close the socket, and the driver with
        # it: the one event is refused here instead, and its job fails alone
        wire = json.dumps(ev, ensure_ascii=False)
        if len(wire.encode()) > DRIVER_MSG_MAX:
            raise ValueError(f"{ev['type']} {ev.get('id')} is {len(wire.encode()):,} bytes, more than the {DRIVER_MSG_MAX:,} "
                             "the server's socket takes; not sent")
        fut = asyncio.get_event_loop().create_future()
        self.pending[ev["id"]] = fut
        await self.ws.send_str(wire)
        reply = await asyncio.wait_for(fut, 30)
        if reply.get("type") == "error":
            raise RuntimeError(f"server refused {ev['type']} {ev['id']}: {reply.get('reason')}")
        ev["seq"] = reply["seq"]
        self.log(f"  + {ev['type']} {ev['id']} (seq {ev['seq']})")
        return ev

    async def notify(self, ev: dict) -> None:
        """Send without waiting for an ack: the Chair's live counts, which the server passes on and does not log."""
        if self.closed:
            return
        try:
            await self.ws.send_json(ev)
        except Exception:  # noqa: BLE001  (a lost tick is nothing)
            pass

    async def wait_for(self, pred, timeout: float) -> dict | None:
        """The first broadcast event satisfying pred, already received or arriving within timeout."""
        for m in self.inbox:
            if pred(m):
                return m
        if self.closed:
            return {"type": "closed", "reason": self.closed}
        fut = asyncio.get_event_loop().create_future()
        self.waiters.append((pred, fut))
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            return None
        finally:
            self.waiters = [w for w in self.waiters if w[1] is not fut]

    async def recognise(self, stroke_ids: list[str], kind: str | None = None) -> dict:
        body = {"strokeIds": stroke_ids}
        if kind:
            body["kind"] = kind
        async with self.session.post(f"{self.http}/api/pages/{self.board}/{self.page}/recognise", json=body) as r:
            return await r.json()

    async def event(self, event_id: str) -> dict | None:
        """One event of the page's log, whole (a figure's program is not in the fold; the Redraw reads it)."""
        async with self.session.get(f"{self.http}/api/pages/{self.board}/{self.page}/events/{event_id}") as r:
            return await r.json() if r.status == 200 else None

    async def render(self, stroke_ids: list[str]) -> bytes | None:
        async with self.session.post(f"{self.http}/api/pages/{self.board}/{self.page}/render", json={"strokeIds": stroke_ids}) as r:
            return await r.read() if r.status == 200 else None
