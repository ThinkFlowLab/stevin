"""Sandbox service: runs a program a model wrote and says what happened. Port 8610.

  GET  /info   backends, the self-test's verdict, limits, the tools installed
  POST /run    {code, language?: "python"|"sage"|"gap"|"gp"|"maxima"|"singular", wall_s?, files?: {name: base64}}
               -> {id, backend, exit, killed: null|"timeout"|"oom"|"disk", stdout, stderr, wallS, cpuS, memPeakMb,
                   queueS, files: {name: base64}}

Python runs behind the native walls of sandbox/chain.py in the tool venv of sandbox/pyproject.toml. The other languages
run in the container of sandbox/docker.py. Two runs at a time at most, over both backends; the slice caps their sum.
Nothing a run does can reach the network, the home directory or another process. At start the native chain is put
through sandbox.runner.self_test, and unless every escape is refused the service answers 503 (fail closed).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import os
import shutil
import socket
import sys
import time
import tomllib
from importlib import metadata
from pathlib import Path

from aiohttp import web

from sandbox import docker as dk
from sandbox.chain import Limits
from server.paths import inside
from sandbox.runner import TOOLS_VENV, Native, collect_files, new_id, python_spec, scratch_bytes, self_test

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("stevin.sandbox")


def _path(p: str) -> Path:
    q = Path(os.path.expanduser(p))
    return q if q.is_absolute() else ROOT / q


def tool_versions(venv: Path = TOOLS_VENV) -> dict[str, str]:
    """The packages of the tool venv, read from its metadata without importing anything."""
    site = next((venv / "lib").glob("python*/site-packages"), None)
    if site is None:
        return {}
    return {d.metadata["Name"]: d.version for d in metadata.distributions(path=[str(site)]) if d.metadata["Name"]}


class Sandbox:
    def __init__(self, cfg: dict, budget: dict):
        self.cfg, self.budget = cfg, budget
        self.scratch = _path(cfg.get("scratch", ".run/sandbox"))
        self.native = Native(landrun=_path(cfg["landrun"]), scratch_root=self.scratch, slice=cfg.get("slice"))
        self.limits = Limits(memory_mb=int(budget.get("memory_mb_per_run", 1024)), wall_s=float(budget.get("wall_s_default", 60)),
                             tasks_max=int(budget.get("tasks_max", 256)), fsize_mb=int(budget.get("fsize_mb", 256)),
                             shm_mb=int(budget.get("shm_mb", 64)), output_kb=int(budget.get("output_kb", 64)),
                             scratch_mb=int(budget.get("scratch_mb", 512)))
        self.wall_max = float(budget.get("wall_s_max", 600))
        self.scratch_mb = int(budget.get("scratch_mb", 512))
        self.files_mb = int(budget.get("output_file_mb", 8))
        self.concurrent = int(budget.get("max_concurrent", 2))
        self.lock = asyncio.Semaphore(self.concurrent)
        quota = int(budget.get("cpu_quota_percent", 700))
        self.docker = dk.Docker(cfg.get("docker_image"), cpus=quota / 100)
        self.verdict: dict = {"ok": None, "checks": {}}
        self.docker_ready = False
        self.runs = 0
        self.held = False

    async def start(self) -> None:
        self.scratch.mkdir(parents=True, exist_ok=True)
        for old in self.scratch.iterdir():          # what a crash left behind
            shutil.rmtree(old, ignore_errors=True) if old.is_dir() else old.unlink(missing_ok=True)
        missing = self.native.available()
        if missing:
            self.verdict = {"ok": False, "error": missing, "checks": {}}
        else:
            try:
                await self.native.ensure_slice(int(self.budget.get("total_memory_mb", 2048)),
                                               int(self.budget.get("cpu_quota_percent", 700)), int(self.budget.get("cpu_weight", 20)))
                self.verdict = await self_test(self.native, limits=self.limits)
            except Exception as e:  # noqa: BLE001
                self.verdict = {"ok": False, "error": f"{type(e).__name__}: {e}", "checks": {}}
        self.docker_ready = self.docker.available() is None and await self.docker.has_image()
        if self.docker_ready:
            await self.docker.probe_rootless()
        log.info("self-test: %s  docker: %s%s", json.dumps(self.verdict), self.docker_ready, " (rootless)" if self.docker.rootless else "")

    def info(self) -> dict:
        return {"machine": socket.gethostname(), "where": self.cfg.get("machine", "laptop"), "selfTest": self.verdict,
                "backends": {"native": self.verdict.get("ok") is True,
                             "docker": self.docker_ready, "dockerImage": self.docker.image if self.docker_ready else None,
                             "dockerRootless": self.docker.rootless},
                "languages": ["python"] + (sorted(dk.LANGUAGES) if self.docker_ready else []),
                "limits": {"memoryMbPerRun": self.limits.memory_mb, "totalMemoryMb": int(self.budget.get("total_memory_mb", 2048)),
                           "concurrent": self.concurrent, "cpuQuotaPercent": int(self.budget.get("cpu_quota_percent", 700)),
                           "wallSDefault": self.limits.wall_s, "wallSMax": self.wall_max, "swap": "forbidden",
                           "network": "none"},
                "python": f"{sys.version_info.major}.{sys.version_info.minor}", "cores": os.cpu_count(),
                # no program run here reaches a GPU: the Experimenter's and the Chair's prompts say so
                "gpu": False,
                # a report's PDF is compiled here (server/report_build.py): said before a report is asked for (R-137)
                "tex": shutil.which("pdflatex") is not None,
                "tools": tool_versions(), "runs": self.runs, "held": self.held}

    async def run(self, code: str, language: str, wall_s: float | None, files: dict[str, bytes]) -> dict:
        wall = min(float(wall_s or self.limits.wall_s), self.wall_max)
        limits = Limits(**{**self.limits.__dict__, "wall_s": wall})
        run_id = new_id()
        queued = time.monotonic()
        async with self.lock:
            queue_s = round(time.monotonic() - queued, 3)
            self.runs += 1
            try:
                if language == "python":
                    spec = python_spec(code, scratch_root=self.scratch, limits=limits, files=files, run_id=run_id)
                    work, backend = spec.cwd, "native"
                    rep = await self.native.run(spec)
                    skip = ("main.py",)
                else:
                    fname, command = dk.LANGUAGES[language]
                    work = self.scratch / run_id / "work"
                    work.mkdir(parents=True)
                    (work / fname).write_text(code, encoding="utf-8")
                    for name, data in files.items():
                        inside(work, name).write_bytes(data)
                    backend = "docker"
                    cuid, cgid = self.docker.user(os.getuid(), os.getgid())
                    rep = await self.docker.run(dk.ContainerSpec(name=f"stevin-{run_id}", image=self.docker.image, work=work,
                                                                 command=command, limits=limits, cpus=self.docker.cpus,
                                                                 uid=cuid, gid=cgid))
                    skip = (fname, fname + ".py")
                if scratch_bytes(work) > self.scratch_mb * 2**20:
                    rep["killed"] = rep.get("killed") or "disk"
                    out_files: dict[str, str] = {}
                else:
                    out_files = collect_files(work, max_bytes=self.files_mb * 2**20, skip=skip + tuple(files))
            finally:
                shutil.rmtree(self.scratch / run_id, ignore_errors=True)
        rep.update(id=run_id, backend=backend, language=language, queueS=queue_s, files=out_files,
                   limits={"memoryMb": limits.memory_mb, "wallS": wall})
        log.info("run %s %s: exit=%s killed=%s wall=%s s peak=%s MB", run_id, language, rep.get("exit"), rep.get("killed"),
                 rep.get("wallS"), rep.get("memPeakMb"))
        return rep


    async def hold(self) -> dict:
        """Freeze every running program and refuse new ones until `release` (R-112)."""
        self.held = True
        frozen = await self.native.freeze() + await self.docker.freeze()
        log.info("held: %d run(s) frozen", len(frozen))
        return {"held": True, "frozen": frozen}

    async def release(self) -> dict:
        self.held = False
        thawed = await self.native.thaw() + await self.docker.thaw()
        log.info("released: %d run(s) thawed", len(thawed))
        return {"held": False, "thawed": thawed}

# ---- HTTP ----

async def info(request: web.Request) -> web.Response:
    return web.json_response(request.app["sandbox"].info())


async def run(request: web.Request) -> web.Response:
    sb: Sandbox = request.app["sandbox"]
    if sb.held:                         # all agent work is held: asked again by the client until released
        return web.Response(status=423, text="held: all agent work is on hold until the mathematician says continue")
    body = await request.json()
    code, language = body.get("code"), body.get("language") or "python"
    if not isinstance(code, str) or not code.strip() or len(code) > 200_000:
        raise web.HTTPBadRequest(text="need code: a program of at most 200 000 characters")
    if language != "python" and language not in dk.LANGUAGES:
        raise web.HTTPBadRequest(text=f"language must be python or one of {sorted(dk.LANGUAGES)}")
    files: dict[str, bytes] = {}
    for name, b64 in (body.get("files") or {}).items():
        if not isinstance(name, str) or "/" in name or name.startswith(".") or name.startswith("main.") or len(name) > 80:
            raise web.HTTPBadRequest(text=f"bad input file name {name!r}")
        try:
            files[name] = base64.b64decode(b64, validate=True)
        except (binascii.Error, TypeError, ValueError):
            raise web.HTTPBadRequest(text=f"input file {name!r} is not base64")
    if language == "python":
        if sb.verdict.get("ok") is not True:
            raise web.HTTPServiceUnavailable(text=f"sandbox unsafe: the self-test has not passed ({sb.verdict.get('error') or sb.verdict.get('checks')})")
    elif not sb.docker_ready:
        raise web.HTTPNotImplemented(text=f"{language} needs the container backend: {sb.docker.available() or 'image not pulled; ./stevinctl setup sage'}")
    wall = body.get("wall_s")
    if wall is not None and (not isinstance(wall, (int, float)) or wall <= 0):
        raise web.HTTPBadRequest(text="wall_s must be a positive number")
    return web.json_response(await sb.run(code, language, wall, files))


async def hold_route(request: web.Request) -> web.Response:
    return web.json_response(await request.app["sandbox"].hold())


async def release_route(request: web.Request) -> web.Response:
    return web.json_response(await request.app["sandbox"].release())


def load_config() -> tuple[dict, dict]:
    """[sandbox] of the merged endpoints (endpoints.local.toml, the port offset) and of budgets.toml, with a machine's
    config/budgets.local.toml over it (the worker's cores are not a laptop's)."""
    from server.config import load_config as endpoints, merge_config
    cfg = endpoints(ROOT)["sandbox"]
    with (ROOT / "config" / "budgets.toml").open("rb") as f:
        budget = tomllib.load(f).get("sandbox", {})
    local = ROOT / "config" / "budgets.local.toml"
    if local.exists():
        with local.open("rb") as f:
            budget = merge_config(budget, tomllib.load(f).get("sandbox", {}))
    return cfg, budget


def make_app(cfg: dict | None = None, budget: dict | None = None) -> web.Application:
    if cfg is None or budget is None:
        c, b = load_config()
        cfg, budget = cfg or c, budget if budget is not None else b
    from server import bearer
    app = web.Application(client_max_size=96 * 1024 * 1024, middlewares=[bearer.middleware(cfg)])
    app["sandbox"] = Sandbox(cfg, budget)

    async def start(app_: web.Application) -> None:
        await app_["sandbox"].start()

    app.on_startup.append(start)
    app.router.add_get("/info", info)
    app.router.add_post("/run", run)
    app.router.add_post("/hold", hold_route)
    app.router.add_post("/release", release_route)
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    from server import stevinlog                # its own lines, not the access log, into the central log too
    stevinlog.install("sandbox")
    cfg, budget = load_config()
    host, port = cfg.get("host", "127.0.0.1"), int(cfg.get("port", 8610))
    app = make_app(cfg, budget)
    log.info("sandbox service on http://%s:%d/", host, port)
    web.run_app(app, host=host, port=port, print=None, handler_cancellation=True)


if __name__ == "__main__":
    main()
