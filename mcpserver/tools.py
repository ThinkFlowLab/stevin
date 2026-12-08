"""The tools of `stevin-mcp` (R-263, doc/spec/7-platform/mcp.md): what a client of the Model Context Protocol may do
with Stevin, each tool one or two calls of the workspace server's routes for a program (`server/external.py`), or of
the kernel service for a compile.

No tool signs a statement, sets a mark, lifts a hold or changes consent or the daily limit, and none can: the routes
they call cannot. Every tool answers within seconds. Work is submitted and asked about again: a tool that starts work
on a page returns its job, and `page_changes` or `row_read` says what came of it; the work this process does itself (a
compile, an export, a re-check) is a job of its own, asked about again with the same tool and `job`. Those jobs are
bounded (`AT_ONCE`): the same work asked again while it runs is the same job, and work past the bound is refused at
once with the running job's id, never queued.

A tool is a function `(ctx, args) -> dict`; the dict is the tool's structured result. `Refused` is a refusal the
caller can act on, returned as a tool error with its reason, never as a protocol error.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import os
import secrets
import signal
import socket
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable

import aiohttp

ROOT = Path(__file__).resolve().parent.parent
CALL_S = 25.0                 # one call of the workspace server; a tool answers well inside a client's minute
WAIT_DEFAULT_S, WAIT_MAX_S = 20.0, 40.0     # how long a tool waits for its own job before it answers "running"
CHANGES_WAIT_MAX_S = 10.0     # the workspace's own ceiling (server/external.WAIT_MAX_S)
COMPILE_MAX_S = 300.0         # a compile's own clock at the kernel
COMPILE_MIN_S = 5.0           # and its least: the kernel service runs no compile under 5 s (kernel/service.py)
RESULT_CHARS = 1_500_000      # a tool's result, serialised, at most: well under a client's 5 MB
TEXT_CHARS = 60_000           # a proof or a compiler message inside a result; the archive has every text whole
EXPORT_KEPT_S = 24 * 3600     # an export's files stay this long, and a finished job's answer at most as long
JOBS_KEPT = 64                # finished jobs whose answer is kept, the newest: each at most RESULT_CHARS, so the table stays near 100 MB at worst
# This server's own jobs at once, by kind. A re-check runs Lean on this machine beside the kernel service's slots, not
# through them, one Lean run at a time: one at once, as a laptop's kernel runs one Lean at a time ([kernel] slots = 1),
# unless `[mcp] rechecks` says more. A compile only waits at the kernel service, which runs `[kernel] slots` at once and
# queues the rest ahead of the pages' own compiles: four in flight. An export is downloads the workspace server builds
# (the report runs LaTeX): two.
AT_ONCE = {"recheck": 1, "compile": 4, "export": 2}
# A re-check's clock: three Lean runs a certificate (build the challenge, comparator, leanchecker), each at most the
# kernel's `[kernel] timeout_s` (300 s by default), is the most kernel.recheck lets one certificate take; one of a
# short proof took 130 s on a 64-core machine.
RECHECK_PAIR_S = 3 * 300.0
RECHECK_CMD = [sys.executable, "-m", "kernel.recheck"]
# SIGTERM to a re-check's process group stops its Lean runs (kernel/recheck.py); what is left after this is killed.
# A unit behind the walls is stopped by name and Lean ends on SIGTERM at once, in a second or two.
RECHECK_GRACE_S = 15.0
GROUP_GONE_S = 5.0                     # a killed group's processes are given this long to end
STOP_WAIT_S = RECHECK_GRACE_S + GROUP_GONE_S + 5.0   # job_stop waits this long for the job to be gone before it answers "stopping"
SCRATCH_BOARD = "scratch"     # where `formalise` writes when no board is named
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
EXPORT_ID = re.compile(r"ex-\d+-[0-9a-f]+")
KEY = re.compile(r"[A-Za-z0-9_-]{32}")    # an export's key: secrets.token_urlsafe(24), 192 bits
KEY_FILE = ".key"
BOARD_FILE = ".board"         # the board an export was made from: its files are served only while that board is open to programs
EXPORT_FILES = {"archive": ("archive.zip", "application/zip", "/archive"), "claims": ("claims.md", "text/markdown", "/claims.md"),
                "report": ("report.zip", "application/zip", "/report.zip")}


def private(text: str, exports: Path | None = None) -> str:
    """A text this server built from a process's output or an exception, without what says where Stevin runs: this
    machine's name and its local paths (the installation, home directories). A client forwards a tool's result to a
    model service of its own; that a re-check ran on this machine is said by the result, not by its paths. `exports`:
    where this server keeps its exports, said as `<exports>`."""
    for where, said in ([(str(exports), "<exports>")] if exports else []) + [(str(ROOT), "<stevin>"), (str(Path.home()), "~")]:
        text = text.replace(where, said)
    text = re.sub(r"/(?:home|Users)/[^/\s'\"]+", "~", text)
    for host in {socket.gethostname(), socket.gethostname().split(".")[0]}:
        if len(host) >= 3:
            text = re.sub(rf"(?<![\w.-]){re.escape(host)}(?![\w-])", "this machine", text)
    return text


class Refused(Exception):
    """A tool call that was refused: the reason, and what else the caller is told."""

    def __init__(self, reason: str, **more):
        super().__init__(reason)
        self.reason, self.more = reason, more


def new_id(prefix: str) -> str:
    return f"{prefix}-{int(time.time() * 1000)}-{secrets.token_hex(3)}"


# ---- the workspace server, as a program that is a client ---------------------------------------------------------------

class Workspace:
    """The workspace server's routes for a program (`/api/external/`), with that class's token."""

    def __init__(self, url: str, token_file: Path):
        self.url, self.token_file = url.rstrip("/"), token_file

    def headers(self, client: str) -> dict:
        token = self.token_file.read_text().strip() if self.token_file.exists() else ""
        return {"Authorization": f"Bearer {token}", "X-Stevin-Client": client}

    async def call(self, method: str, path: str, client: str, *, body: dict | None = None, params: dict | None = None,
                   timeout_s: float = CALL_S):
        """The route's answer; a refusal (4xx) is `Refused` with the workspace's own reason."""
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout_s)) as s:
                async with s.request(method, f"{self.url}/api/external{path}", json=body, params=params, headers=self.headers(client)) as r:
                    kind = r.headers.get("Content-Type", "")
                    data = await r.json(content_type=None) if "json" in kind else await r.text()
                    status = r.status
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            raise Refused(f"the workspace server is not answering ({type(e).__name__}): ./stevinctl status") from e
        if status >= 400:
            d = data if isinstance(data, dict) else {"error": str(data)[:300]}
            raise Refused(str(d.pop("error", f"HTTP {status}")), status=status, **d)
        return data

    async def download(self, path: str, client: str, dest: Path, timeout_s: float = 900.0) -> None:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout_s)) as s:
            async with s.get(f"{self.url}/api/external{path}", headers=self.headers(client)) as r:
                if r.status >= 400:
                    said = await r.text()
                    try:
                        said = str(json.loads(said).get("error") or said)
                    except (ValueError, AttributeError):
                        pass
                    raise Refused(said[:300], status=r.status)
                tmp = dest.with_suffix(dest.suffix + ".part")
                try:
                    with tmp.open("wb") as f:
                        async for chunk in r.content.iter_chunked(1 << 16):
                            f.write(chunk)
                except BaseException:            # a download cut or stopped leaves nothing half-written behind
                    tmp.unlink(missing_ok=True)
                    raise
                tmp.rename(dest)


# ---- this process's own jobs -------------------------------------------------------------------------------------------

@dataclass
class Jobs:
    """The work this process does itself (a compile, an export, a re-check), kept in memory: a job lost with the process
    is asked for again from the start. At most `at_once[kind]` of a kind run at once; the newest `JOBS_KEPT` finished
    ones are kept for a day."""
    at_once: dict = field(default_factory=lambda: dict(AT_ONCE))
    kept: dict = field(default_factory=dict)

    def start(self, kind: str, key, work: Callable[[], Awaitable], tool: str) -> str:
        """The job for this work: the one running when the same work (`key`) is running, else a new one; refused at once
        when `at_once[kind]` of its kind are running."""
        running = [j for j, v in self.kept.items() if v["kind"] == kind and not v["task"].done()]
        same = next((j for j in running if self.kept[j]["key"] == key), None)
        if same is not None:
            return same
        if len(running) >= self.at_once[kind]:
            raise Refused(f"this server runs at most {self.at_once[kind]} {kind} job(s) at once, and {', '.join(running)} "
                          f"{'is' if len(running) == 1 else 'are'} running: ask {tool} again with job: {running[0]} to wait for it "
                          f"(wait_s up to {WAIT_MAX_S:g}), or job_stop it, then ask for this work again", running=running)
        jid = new_id(kind)
        self.kept[jid] = {"kind": kind, "key": key, "task": asyncio.ensure_future(work()), "t0": time.time()}
        done = [j for j, v in self.kept.items() if v["task"].done()]
        for old in [j for j in done if time.time() - self.kept[j]["t0"] > EXPORT_KEPT_S] + done[:max(0, len(done) - JOBS_KEPT)]:
            self.kept.pop(old, None)
        return jid

    async def answer(self, jid: str, kind: str, wait_s: float) -> dict:
        """The job's result when it ends within `wait_s`, else that it runs."""
        job = self.kept.get(jid)
        if job is None or job["kind"] != kind:
            raise Refused(f"no {kind} job {jid}: a job is kept while this server runs; ask for the work again")
        task = job["task"]
        if not task.done():
            await asyncio.wait({task}, timeout=wait_s)
        seconds = round(time.time() - job["t0"], 1)
        if not task.done():
            return {"job": jid, "status": "stopping" if job.get("stopping") else "running", "seconds": seconds}
        if task.cancelled():
            return {"job": jid, "status": "stopped", "seconds": seconds}
        err = task.exception()
        if err is not None:
            return {"job": jid, "status": "failed", "error": private(err.reason if isinstance(err, Refused) else f"{type(err).__name__}: {err}")[:400]}
        return {"job": jid, "status": "done", **task.result()}

    async def stop(self, jid: str) -> str | None:
        """"stopped" once the job and its processes are gone, "stopping" when that takes longer than `STOP_WAIT_S`; None
        when this server runs no such job."""
        job = self.kept.get(jid)
        if job is None or job["task"].done():
            return None
        if not job.get("stopping"):
            job["stopping"] = True
            job["task"].cancel()
        await asyncio.wait({job["task"]}, timeout=STOP_WAIT_S)
        return "stopped" if job["task"].done() else "stopping"

    async def close(self) -> None:
        """Every running job stopped, its processes gone, before the server ends."""
        tasks = [v["task"] for v in self.kept.values() if not v["task"].done()]
        for v in self.kept.values():
            if not v["task"].done() and not v.get("stopping"):
                v["stopping"] = True
                v["task"].cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@dataclass
class Context:
    ws: Workspace
    client: str                       # the program's name on the page's record
    jobs: Jobs
    files: Path                       # where exports are kept
    files_url: str                    # this server's address of them
    kernel: Callable[[], Awaitable]   # the kernel client consent allows now


# ---- arguments ---------------------------------------------------------------------------------------------------------

def text_of(args: dict, key: str, *, most: int = 1_000_000, optional: bool = False) -> str | None:
    v = args.get(key)
    if v is None and optional:
        return None
    if not isinstance(v, str) or not v.strip() or len(v) > most:
        raise Refused(f"{key} is text, at most {most} characters")
    return v


def name_of(args: dict, key: str, *, optional: bool = False) -> str | None:
    v = args.get(key)
    if v is None and optional:
        return None
    if isinstance(v, int) and not isinstance(v, bool):
        v = str(v)
    if not isinstance(v, str) or not NAME.match(v):
        raise Refused(f"{key} is a name: it starts with a letter or a digit, then letters, digits, . _ -, at most 64")
    return v


def wait_of(args: dict, most: float = WAIT_MAX_S, default: float = WAIT_DEFAULT_S) -> float:
    v = args.get("wait_s", default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
        raise Refused(f"wait_s is a number of seconds, 0 to {most:g}")
    return min(float(v), most)


def page_path(args: dict) -> str:
    return f"/pages/{name_of(args, 'board')}/{name_of(args, 'page')}"


def cut(text: str | None, most: int = TEXT_CHARS) -> str | None:
    return text if text is None or len(text) <= most else text[:most] + f"\n… ({len(text) - most} more characters: page_export has it whole)"


# ---- the page tools ----------------------------------------------------------------------------------------------------

async def stevin_status(ctx: Context, args: dict) -> dict:
    return await ctx.ws.call("GET", "/status", ctx.client)


async def page_list(ctx: Context, args: dict) -> dict:
    board = name_of(args, "board", optional=True)
    if board is None:
        got = await ctx.ws.call("GET", "/boards", ctx.client)
        return {"boards": got.get("boards") or []}
    return await ctx.ws.call("GET", f"/boards/{board}", ctx.client)


async def page_create(ctx: Context, args: dict) -> dict:
    return await ctx.ws.call("POST", f"/boards/{name_of(args, 'board')}/pages", ctx.client)


async def page_read(ctx: Context, args: dict) -> dict:
    return await ctx.ws.call("GET", page_path(args), ctx.client)


async def row_write(ctx: Context, args: dict) -> dict:
    body = {"kind": args.get("kind"), "text": text_of(args, "text", most=4000),
            **{k: args[k] for k in ("defines", "fixes", "about") if args.get(k) is not None}}
    return await ctx.ws.call("POST", page_path(args) + "/rows", ctx.client, body=body)


async def row_request(ctx: Context, args: dict) -> dict:
    return await ctx.ws.call("POST", f"{page_path(args)}/rows/{name_of(args, 'row')}/requests", ctx.client, body={"verb": args.get("verb")})


async def row_read(ctx: Context, args: dict) -> dict:
    got = await ctx.ws.call("GET", f"{page_path(args)}/rows/{name_of(args, 'row')}", ctx.client)
    if got.get("certificate"):
        got["certificate"]["solution"] = cut(got["certificate"].get("solution"))
    return got


async def row_adopt(ctx: Context, args: dict) -> dict:
    return await ctx.ws.call("POST", f"{page_path(args)}/rows/{name_of(args, 'row')}/adopt", ctx.client,
                             body={"reply": args.get("reply"), "item": args.get("item")})


async def job_stop(ctx: Context, args: dict) -> dict:
    job = text_of(args, "job", most=80)
    said = await ctx.jobs.stop(job)            # a compile, an export or a re-check of this server's own
    if said == "stopped":
        return {"stopped": job}
    if said == "stopping":
        return {"stopping": job, "next": "its processes are being stopped: ask its tool again with job until the status is stopped"}
    return await ctx.ws.call("POST", f"{page_path(args)}/jobs/{job}/stop", ctx.client)


async def page_changes(ctx: Context, args: dict) -> dict:
    since = args.get("since", 0)
    if isinstance(since, bool) or not isinstance(since, int) or since < 0:
        raise Refused("since is a seq a read returned, or 0")
    wait = wait_of(args, CHANGES_WAIT_MAX_S, 0.0)
    return await ctx.ws.call("GET", page_path(args) + "/changes", ctx.client, params={"since": str(since), "wait": str(wait)},
                             timeout_s=CALL_S + wait)


async def row_offer_proof(ctx: Context, args: dict) -> dict:
    return await ctx.ws.call("POST", f"{page_path(args)}/rows/{name_of(args, 'row')}/proofs", ctx.client, body={"lean": text_of(args, "lean")})


# ---- exports: files to fetch, never inline -----------------------------------------------------------------------------

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sweep(files: Path) -> None:
    """Exports older than a day are removed."""
    import shutil
    for d in files.iterdir() if files.is_dir() else ():
        if d.is_dir() and time.time() - d.stat().st_mtime > EXPORT_KEPT_S:
            shutil.rmtree(d, ignore_errors=True)


def still_open(folder: Path) -> bool:
    """Whether the board an export was made from is open to programs now (consent to MCP, R-263): a withdrawal holds from
    the next request, a download by an export's key included."""
    from server import consent
    try:
        board = (folder / BOARD_FILE).read_text().strip()
    except OSError:
        return False
    return consent.available(consent.access(), board)


def export_of(files: Path, key: str) -> Path | None:
    """The folder of the export whose key this is, while it is kept and its board is open to programs; None for any
    other key."""
    if not KEY.fullmatch(key) or not files.is_dir():
        return None
    for d in files.iterdir():
        try:
            if (EXPORT_ID.fullmatch(d.name) and secrets.compare_digest((d / KEY_FILE).read_text().strip(), key)
                    and time.time() - d.stat().st_mtime <= EXPORT_KEPT_S):
                return d if still_open(d) else None
        except OSError:
            continue
    return None


async def _export(ctx: Context, export: str, board: str, page: str, what: list[str]) -> dict:
    """The files of an export, each at `/files/<key>/<name>`: the key, the export's own and unguessable, is the
    permission to fetch them, with no token, for as long as the export is kept."""
    folder = ctx.files / export
    folder.mkdir(parents=True, exist_ok=True)
    (folder / BOARD_FILE).write_text(board + "\n")
    key = secrets.token_urlsafe(24)
    fd = os.open(folder / KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key + "\n")

    async def one(kind: str) -> dict:
        name, mime, route = EXPORT_FILES[kind]
        try:
            await ctx.ws.download(f"/pages/{board}/{page}{route}", ctx.client, folder / name)
        except Refused as e:
            return {"what": kind, "name": name, "status": "failed", "error": e.reason}
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            return {"what": kind, "name": name, "status": "failed", "error": private(f"{type(e).__name__}: {e}")[:300]}
        path = folder / name
        return {"what": kind, "name": name, "status": "ready", "mimeType": mime, "bytes": path.stat().st_size, "sha256": _sha256(path),
                "url": f"{ctx.files_url}/{key}/{name}"}
    return {"export": export, "board": board, "page": page, "files": list(await asyncio.gather(*[one(k) for k in what]))}


async def page_export(ctx: Context, args: dict) -> dict:
    if args.get("job") is not None:
        return await ctx.jobs.answer(text_of(args, "job", most=80), "export", wait_of(args))
    board, page = name_of(args, "board"), name_of(args, "page")
    what = args.get("what") or ["archive", "claims"]
    if not isinstance(what, list) or not what or any(w not in EXPORT_FILES for w in what):
        raise Refused(f"what lists some of {', '.join(EXPORT_FILES)}")
    await ctx.ws.call("GET", f"/pages/{board}/{page}/changes", ctx.client, params={"since": "0", "wait": "0"})    # the page exists, said now
    _sweep(ctx.files)
    what = list(dict.fromkeys(what))
    job = ctx.jobs.start("export", ("page", board, page, tuple(sorted(what))),
                         lambda: _export(ctx, new_id("ex"), board, page, what), "page_export")
    return await ctx.jobs.answer(job, "export", wait_of(args))


# ---- the formal tools --------------------------------------------------------------------------------------------------

async def formalise(ctx: Context, args: dict) -> dict:
    """A sentence becomes a row and the Formaliser is asked: two calls of the page tools, on the page the caller names,
    else on a new page of its own (one statement per page), on the board named or `scratch`: never on a page the
    caller did not name or make."""
    text = text_of(args, "text", most=4000)
    kind = args.get("kind") or "claim"
    if kind not in ("claim", "definition", "assumption"):
        raise Refused("kind is claim, definition or assumption: what the Formaliser states")
    board = name_of(args, "board", optional=True) or SCRATCH_BOARD
    page = name_of(args, "page", optional=True)
    url = None
    if page is None:
        made = await ctx.ws.call("POST", f"/boards/{board}/pages", ctx.client)
        page, url = made["page"], made.get("url")
    row = (await ctx.ws.call("POST", f"/pages/{board}/{page}/rows", ctx.client,
                             body={"kind": kind, "text": text, **({"defines": args["defines"]} if args.get("defines") else {})}))["row"]
    got = await ctx.ws.call("POST", f"/pages/{board}/{page}/rows/{row['ref']}/requests", ctx.client, body={"verb": "formalise"})
    return {"board": board, "page": page, "url": url or row.get("url"), "row": row, "job": got["job"], "seq": got["seq"],
            "next": "page_changes with this seq (wait_s up to 10) until the job has ended, then row_read: statement, gap"}


async def mathlib_search(ctx: Context, args: dict) -> dict:
    mode = args.get("mode") or "words"
    limit = args.get("limit", 8)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 30:
        raise Refused("limit is 1 to 30")
    return await ctx.ws.call("GET", "/mathlib", ctx.client, params={"q": text_of(args, "query", most=1200), "mode": str(mode), "k": str(limit)},
                             timeout_s=CALL_S + 5)


async def _compile(ctx: Context, source: str, names: list[str], timeout_s: float) -> dict:
    kernel = await ctx.kernel()
    got = await kernel.compile(source, names, timeout_s=timeout_s)
    msgs = got.get("messages") or []
    return {"ok": not any(m.get("severity") == "error" for m in msgs),
            "messages": [{"severity": m.get("severity"), "line": m.get("line"), "col": m.get("col"), "text": cut(private(str(m.get("text") or "")), 8000)}
                         for m in msgs[:200]],
            "messagesLeftOut": max(0, len(msgs) - 200), "axioms": got.get("axioms") or {}, "compileSeconds": got.get("seconds")}


async def lean_compile(ctx: Context, args: dict) -> dict:
    if args.get("job") is not None:
        return await ctx.jobs.answer(text_of(args, "job", most=80), "compile", wait_of(args))
    source = text_of(args, "source")
    names = args.get("names") or []
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names) or len(names) > 50:
        raise Refused("names lists the theorems whose axioms are wanted, at most 50")
    limit = args.get("timeout_s", 120)
    if isinstance(limit, bool) or not isinstance(limit, (int, float)) or not COMPILE_MIN_S <= limit <= COMPILE_MAX_S:
        raise Refused(f"timeout_s is the compile's own clock, {COMPILE_MIN_S:g} to {COMPILE_MAX_S:g} seconds")
    key = hashlib.sha256(json.dumps([source, names, float(limit)]).encode()).hexdigest()
    job = ctx.jobs.start("compile", key, lambda: _compile(ctx, source, names, float(limit)), "lean_compile")
    return await ctx.jobs.answer(job, "compile", wait_of(args))


def _certificates(zip_path: Path) -> int:
    """The certificates kernel.recheck will grade in the archive, one when its manifest cannot be read."""
    try:
        from kernel.recheck import Archive, pairs_of
        return len(pairs_of(json.loads(Archive(zip_path).text("manifest.json"))))
    except Exception:  # noqa: BLE001  (kernel.recheck says what is wrong with the archive itself)
        return 1


async def _end(proc: asyncio.subprocess.Process) -> None:
    """A re-check's process group gone: SIGTERM, which kernel.recheck turns into stopping its Lean runs, then, after
    `RECHECK_GRACE_S` or as soon as the re-check has ended, SIGKILL to whatever of the group is left (the process group
    killed as kernel/service.py's `Kernel.run` kills one). It returns once no process of the group is left: a SIGKILL is
    delivered at once but a process ends later, and the leader's children are not ours to wait for, so the group is
    asked until it is empty (an orphan that has ended is reaped by init), for at most `GROUP_GONE_S`."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            break
        if sig == signal.SIGTERM:
            try:
                await asyncio.wait_for(proc.wait(), RECHECK_GRACE_S)
            except asyncio.TimeoutError:
                pass
    await proc.wait()
    deadline = time.monotonic() + GROUP_GONE_S
    while time.monotonic() < deadline:
        try:
            os.killpg(proc.pid, 0)
        except ProcessLookupError:
            return
        await asyncio.sleep(0.02)


async def _recheck(ctx: Context, zip_path: Path, fetch: tuple[str, str] | None) -> dict:
    if fetch is not None:
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        (zip_path.parent / BOARD_FILE).write_text(fetch[0] + "\n")
        await ctx.ws.download(f"/pages/{fetch[0]}/{fetch[1]}/archive", ctx.client, zip_path)
    out = zip_path.with_suffix(".recheck.json")
    out.unlink(missing_ok=True)
    clock = RECHECK_PAIR_S * max(1, _certificates(zip_path))
    proc = await asyncio.create_subprocess_exec(*RECHECK_CMD, str(zip_path), "--out", str(out), cwd=str(ROOT), start_new_session=True,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        said, _ = await asyncio.wait_for(proc.communicate(), clock)
    except (asyncio.TimeoutError, asyncio.CancelledError) as e:
        await _end(proc)
        out.unlink(missing_ok=True)
        if isinstance(e, asyncio.CancelledError):
            raise
        raise Refused(f"the re-check did not end within its clock of {clock:g} s ({RECHECK_PAIR_S:g} s a certificate, the most "
                      f"kernel.recheck lets one take) and was stopped: ./stevinctl recheck on the export {zip_path.parent.name}'s archive.zip runs it without a clock") from None
    result = json.loads(out.read_text()) if out.exists() else {}
    return {"ok": proc.returncode == 0 and bool(result.get("ok")), "export": zip_path.parent.name, "sha256": _sha256(zip_path),
            "manifestProblems": [private(str(p), ctx.files) for p in result.get("manifest_problems") or []],
            "pairs": [{"name": p.get("name"), "theorem": p.get("theorem"), "archivedAccepted": p.get("archivedAccepted"),
                       "accepted": p.get("accepted"), "solutionShaOk": p.get("sha_ok"), "envDiffers": p.get("envDiffers"),
                       "steps": [{"name": s.get("name"), "ok": s.get("ok"), **({"detail": private(str(s["detail"]), ctx.files)[:300]} if s.get("ok") is False and s.get("detail") else {})}
                                 for s in p.get("steps") or []], "seconds": p.get("seconds")} for p in result.get("pairs") or []],
            "versionsHere": {k: v for k, v in (result.get("versions_here") or {}).items() if k != "machine"},
            "log": private(said.decode("utf-8", "replace"), ctx.files)[-4000:]}


async def archive_recheck(ctx: Context, args: dict) -> dict:
    if args.get("job") is not None:
        return await ctx.jobs.answer(text_of(args, "job", most=80), "recheck", wait_of(args))
    if args.get("export") is not None:              # an archive page_export made
        export = text_of(args, "export", most=80)
        zip_path = ctx.files / export / EXPORT_FILES["archive"][0]
        if not EXPORT_ID.fullmatch(export) or not zip_path.exists() or not still_open(zip_path.parent):
            raise Refused(f"no archive in the export {export}: page_export with what: [\"archive\"] makes one")
        fetch = None
    else:
        board, page = name_of(args, "board"), name_of(args, "page")
        await ctx.ws.call("GET", f"/pages/{board}/{page}/changes", ctx.client, params={"since": "0", "wait": "0"})
        zip_path, fetch = ctx.files / new_id("ex") / EXPORT_FILES["archive"][0], (board, page)
    key = ("export", export) if fetch is None else ("page", *fetch)
    job = ctx.jobs.start("recheck", key, lambda: _recheck(ctx, zip_path, fetch), "archive_recheck")
    return await ctx.jobs.answer(job, "recheck", wait_of(args, default=5.0))


# ---- the list ----------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Tool:
    name: str
    title: str
    description: str
    properties: dict
    required: tuple[str, ...]
    run: Callable[[Context, dict], Awaitable[dict]]
    read_only: bool = False

    def listed(self) -> dict:
        return {"name": self.name, "title": self.title, "description": self.description,
                "inputSchema": {"type": "object", "properties": self.properties, "required": list(self.required)},
                "annotations": {"readOnlyHint": self.read_only, "destructiveHint": False, "openWorldHint": False}}


_S = {"type": "string"}
BOARD = {"type": "string", "description": "The board's name: letters, digits, . _ -, starting with a letter or a digit."}
PAGE = {"type": "string", "description": "The page of the board, as page_list or page_create names it (\"1\")."}
ROW = {"type": "string", "description": "The row's identifier on its page (c3, d1, q2), from a record's ref."}
WAIT = {"type": "number", "description": f"Seconds to wait for the job before answering that it runs, 0 to {WAIT_MAX_S:g} (default {WAIT_DEFAULT_S:g})."}
JOB = {"type": "string", "description": "A job this tool returned earlier: asks again for its result instead of starting work."}
RECORD = ("A row comes back as a record: {id: \"stevin:<board>/<page>/<ref>\", type: \"stevin.row\", board, page, ref, claimId, kind, text, "
          "marks (proved, refuted, known, open; answered on a tutor page's exercise; computed by Stevin, never set by a tool), smallPrint, complete, writtenBy (mathematician, "
          "program:<name>, or an agent), statement ({id, theorem, lean, readback, signed} or null), signer, verbs, running, failed, seq (the point "
          "of the page's record it was read at), url}.")

TOOLS: dict[str, Tool] = {t.name: t for t in (
    Tool("stevin_status", "Stevin's status",
         "What this Stevin is and whether it can work now: {commit, kernel: {available, toolchain, mathlib_rev}, consent: {off, verbsOff, "
         "mcp: {on, allBoards, newBoards, boardsOpen, where}}, "
         "money: {dailyUsd, spentTodayUsd, calls, leftBeforeHoldUsd}, hold, storage}. A hold (not null) stops all paid work until the person "
         "lifts it on Stevin's page; no tool lifts it. Only the boards the person opened to programs in Stevin's settings can be seen "
         "(consent.mcp): ask the person to tick a board there, or New boards to let page_create make one.", {}, (), stevin_status, True),
    Tool("page_list", "Boards and pages",
         "Without board: {boards: [{board, pages, latest, modified}]}. With board: {board, pages: [{page, seq, claims, kind, modified}]}.",
         {"board": BOARD}, (), page_list, True),
    Tool("page_create", "A new page",
         "A new page on a board (the board is made by its first page): {board, page, url}. url is the page's address for the person's browser, "
         "where statements are read back and signed.", {"board": BOARD}, ("board",), page_create),
    Tool("page_read", "A page's rows",
         "The rows of a page as records: {board, page, seq, url, kind, rows: [record]}. " + RECORD + " Cite a row by its id and seq. An open row "
         "supports nothing; a refuted row supports the negated claim.", {"board": BOARD, "page": PAGE}, ("board", "page"), page_read, True),
    Tool("row_write", "Write a row",
         "Writes a claim, definition, assumption, question or note on a page as typed text, in ordinary mathematical prose (LaTeX between $…$ is "
         "kept as written). Returns {row: record, seq}. The row is marked as written by this program. A question is answered by Stevin unasked; "
         "a note steers the agents that work on the rows it is about (about: [\"c1\"]) or on the whole page. One statement per row.",
         {"board": BOARD, "page": PAGE, "kind": {"type": "string", "enum": ["claim", "definition", "assumption", "question", "note"]},
          "text": {"type": "string", "description": "The row's sentence, at most 4000 characters."},
          "defines": {"type": "string", "description": "For a definition: the notion it defines, by name."},
          "fixes": {"type": "array", "items": _S, "description": "For an assumption: the objects it fixes, as written (n, G)."},
          "about": {"type": "array", "items": _S, "description": "For a note: the rows it is about, by ref."}},
         ("board", "page", "kind", "text"), row_write),
    Tool("row_request", "Ask for a verb on a row",
         "Starts work on a row and returns at once: {job: {id, verb, row, ref}, seq}. Verbs: formalise (a Lean statement with its read-back, for the "
         "person to sign), prove (proof search; refused until the person has signed the statement on Stevin's page), ideas (the Genius's answer in "
         "labelled steps), literature (the Librarian's search for a verbatim passage), attack (the Critic looks for a counterexample or a hole), "
         "test (the Experimenter's programs), compute. A record's verbs says which a row takes. Then page_changes with the returned seq, and "
         "row_read when the job has ended. The work spends the installation's daily limit.",
         {"board": BOARD, "page": PAGE, "row": ROW,
          "verb": {"type": "string", "enum": ["formalise", "prove", "ideas", "literature", "attack", "test", "compute"]}},
         ("board", "page", "row", "verb"), row_request),
    Tool("row_read", "One row in full",
         "One row: its record, and statementFull, gap (what Mathlib lacks, when the Formaliser could not state it), signature, search, certificate "
         "({id, statementId, accepted, steps, axioms, seconds, env, solutionSha, solutionChars, solution, offeredBy}), breakdown, answers "
         "(each with steps {item, text, label, kind}), evidence, citations, jobs ([{id, verb, by, ended}]), costs ({spent: {cost, calls, jobs}, "
         "jobs}). A proved row's certificate names the environment that graded it; the archive (page_export) lets anyone check it again.",
         {"board": BOARD, "page": PAGE, "row": ROW}, ("board", "page", "row"), row_read, True),
    Tool("row_adopt", "Adopt a step of an answer",
         "A step or a further idea of an answer on a row becomes a row of its own, in the answer's words: {row: record, seq}. reply is the "
         "answer's id and item the step's (s1, s2, …; fa, fb, … for further ideas), both from row_read's answers.",
         {"board": BOARD, "page": PAGE, "row": ROW, "reply": _S, "item": _S}, ("board", "page", "row", "reply", "item"), row_adopt),
    Tool("job_stop", "Stop a job",
         "Stops a job: one row_request or row_offer_proof returned (board and page say where), or one of this server's own (a compile, an "
         "export, a re-check). For one of this server's own it returns {stopped: job} once the job and its processes are gone, or {stopping: job} while a "
         "re-check's Lean runs are still being stopped. For a page's job it returns {stopped: job, row, seq} at once, when the Stop is "
         "written: page_changes from that seq shows the job end.", {"board": BOARD, "page": PAGE, "job": _S}, ("job",), job_stop),
    Tool("page_changes", "What changed on a page",
         "What happened on a page after the point since of its record: {since, seq, more, events: [{seq, ts, type, id, author, ref, …}], rows: "
         "[record of every row touched]}. With wait_s (at most 10) the answer waits for news that long and comes back empty if there is none; it "
         "never waits for a job to end. Ask again from the returned seq.",
         {"board": BOARD, "page": PAGE, "since": {"type": "integer", "minimum": 0, "description": "A seq an earlier read returned; 0 for everything."},
          "wait_s": {"type": "number", "description": "Seconds to wait for news, 0 to 10 (default 0)."}}, ("board", "page"), page_changes, True),
    Tool("page_export", "Export a page as files",
         "The page as files to fetch, never inline: {job, status: done | running | failed | stopping | stopped, export, files: [{what, name, status, mimeType, bytes, "
         "sha256, url}]}. what: archive (the record, the signed statements and accepted proofs as Lean files, a manifest; re-checkable "
         "without Stevin), claims (the claims as Markdown), report (the quick report's LaTeX and PDF bundle; slower). url is fetched with a "
         "plain GET on this machine, no header needed: its key is the permission, for this export alone and for a day. While status is running, ask again with job.",
         {"board": BOARD, "page": PAGE, "what": {"type": "array", "items": {"type": "string", "enum": list(EXPORT_FILES)},
                                                  "description": "Default: archive and claims."}, "job": JOB, "wait_s": WAIT},
         (), page_export),
    Tool("formalise", "Formalise a sentence",
         "A sentence in ordinary mathematics is written as a row and the Formaliser is asked for its Lean statement: {board, page, url, row: "
         "record, job, seq, next}. Without page, the row goes on a new page of its own, on the board named or on \"scratch\"; url is that "
         "page's address, where the person reads the statement back and signs it. The statement, its read-back and what could not be "
         "expressed (gap) are read with row_read once the job has ended (page_changes says when). It is a statement, not a proof, and it is "
         "unsigned.",
         {"text": {"type": "string", "description": "One claim, definition or assumption, at most 4000 characters."},
          "kind": {"type": "string", "enum": ["claim", "definition", "assumption"]}, "defines": _S, "board": BOARD, "page": PAGE},
         ("text",), formalise),
    Tool("mathlib_search", "Search the pinned Mathlib",
         "Declarations of the Mathlib this Stevin's kernel uses: {mode, query, mathlibRev, hits: [{name, kind, module, statement, doc, source}], "
         "notes}. mode: name (an exact name, and those nearest to it), words (English words or pieces of a name; the default), pattern (a type "
         "pattern in Loogle's syntax, such as `_ + 0 = _`), meaning (a sentence, by LeanSearch). Every hit exists in the pinned Mathlib.",
         {"query": _S, "mode": {"type": "string", "enum": ["name", "words", "pattern", "meaning"]},
          "limit": {"type": "integer", "minimum": 1, "maximum": 30}}, ("query",), mathlib_search, True),
    Tool("lean_compile", "Compile Lean",
         "Compiles Lean text on the pinned Mathlib, confined and without network: {job, status: done | running | failed | stopping | stopped, ok, messages: [{severity, "
         "line, col, text}], axioms: {theorem: [axioms]}, compileSeconds}. An unsolved goal's state is in its error's text. names asks for the "
         "axioms of those theorems. It sets no mark and proves nothing to Stevin: a proof for a row goes through row_offer_proof. While status "
         "is running, ask again with job.",
         {"source": {"type": "string", "description": "A whole Lean file (import Mathlib …)."}, "names": {"type": "array", "items": _S},
          "timeout_s": {"type": "number", "description": f"The compile's own clock, {COMPILE_MIN_S:g} to {COMPILE_MAX_S:g} seconds (default 120); the kernel's own limit applies when that is shorter."},
          "job": JOB, "wait_s": WAIT}, (), lean_compile),
    Tool("row_offer_proof", "Offer a proof for a row",
         "Offers a whole Lean file as a proof of a row's signed statement: {job: {id, verb: \"offer\", row, ref}, seq}. Stevin asks its kernel "
         "for the full certificate check of the file against the frozen statement (no sorry, no new axiom, the same statement) and writes the "
         "result; nothing said about the proof is taken. Refused until the person has signed the statement on Stevin's page. The verdict is the "
         "row's certificate and marks, read with row_read once page_changes shows a certificate event. Refused too while Stevin's own "
         "proof search or another offer is at work on the row. After an accepted proof Stevin's Critic writes the readable breakdown "
         "unasked.",
         {"board": BOARD, "page": PAGE, "row": ROW,
          "lean": {"type": "string", "description": "The whole file: the statement as signed (row_read's statement.lean) with its proof in place of sorry."}},
         ("board", "page", "row", "lean"), row_offer_proof),
    Tool("archive_recheck", "Re-check an archive",
         "Runs the certificate check again on a page's archive, without Stevin's server or its record: {job, status, ok, export, sha256, "
         "manifestProblems, pairs: [{name, theorem, archivedAccepted, accepted, solutionShaOk, envDiffers, steps}], log}. Give board and page "
         "(a fresh archive is made), or export (one page_export made). It takes minutes: ask again with job. One runs at a "
         "time: the same page or export asked again while it runs is the same job, and another is refused with the running job's id.",
         {"board": BOARD, "page": PAGE, "export": {"type": "string", "description": "An export id page_export returned."}, "job": JOB,
          "wait_s": {"type": "number", "description": f"Seconds to wait for the job before answering that it runs, 0 to {WAIT_MAX_S:g} (default 5 when the "
                     f"re-check is started, {WAIT_DEFAULT_S:g} when asked again with job)."}},
         (), archive_recheck),
)}
