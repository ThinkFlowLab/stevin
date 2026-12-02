#!/usr/bin/env python3
"""Every recorded page's archive and report, built again with today's code: a change to the records' shapes (a signed
assumption row's `theorem: ""` made a challenge, `bad theorem name 'Page.'`) breaks export on real pages that no
other suite builds. Run in the glue suite (scripts/check.sh glue --here) and on its own:

  uv run python scripts/records-export.py [--jobs 16] [--pdf K] [--only SUBSTR] [--json FILE] [--dry-run]

  every page   of this account (live) and of the nightly copies (agents/glue_corpus.pages): the R-20 archive
               (server/archive.build_archive) and the report's files (server/report_build.build_files, prose by code),
               in memory, nothing written; the archive's manifest checked against its members (sha256 and size).
  --pdf K      then K of this account's pages, in a rotation by the day, through this checkout's running server, as the
               buttons ask: GET …/archive and GET …/report.zip, each a 200 zip, the report with its PDF compiled in the
               installation's own sandbox (X-Report-Pages). 0 skips it; a server that does not answer is said and counted
               as a failure only with --pdf given explicitly.

The verdict line: `records export: N pages, archive ok A, report ok R, failed F[, routes ok X of K]`; every failure is
listed with its page and the exception, and any failure exits 1. Records are read where they lie, never copied."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import time
import traceback
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agents import glue_corpus  # noqa: E402
from agents.forecast_rates import account, events_of  # noqa: E402


def where(e: BaseException) -> str:
    tb = traceback.extract_tb(e.__traceback__)
    last = tb[-1] if tb else None
    return f"{type(e).__name__}: {' '.join(str(e).split())[:160]}" + (f" @ {Path(last.filename).name}:{last.lineno}" if last else "")


def manifest_faults(data: bytes) -> list[str]:
    """The archive's members against its manifest: every file listed with its sha256 and size, nothing unlisted."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        m = {n.split("/", 1)[1]: z.read(n) for n in z.namelist()}
    manifest = json.loads(m.pop("manifest.json"))
    out = [f"{p}: not in the manifest" for p in m if p not in manifest["files"]]
    for p, meta in manifest["files"].items():
        if p not in m:
            out.append(f"{p}: listed, not in the zip")
        elif hashlib.sha256(m[p]).hexdigest() != meta["sha256"] or len(m[p]) != meta["bytes"]:
            out.append(f"{p}: its hash or size differs from the manifest")
    return out


def one(key: str, path: str) -> dict:
    """{page, events, archive: None|why, report: None|why, seconds} for one page; a page with no events is skipped."""
    from server import report_build
    from server.archive import build_archive
    t = time.monotonic()
    events = events_of(path)
    out = {"page": key, "events": len(events), "archive": None, "report": None}
    if not events:
        return {**out, "skipped": "no events"}
    board, page = key.split("/")[1:3]
    try:
        faults = manifest_faults(build_archive(board, page, events, None, {}))
        if faults:
            out["archive"] = "manifest: " + "; ".join(faults[:3])
    except Exception as e:  # noqa: BLE001 - every failure is the finding
        out["archive"] = where(e)
    try:
        built = report_build.build_files(board, page, events, info=None, fallback={})
        if "report/report.tex" not in built["files"]:
            out["report"] = "no report/report.tex"
    except Exception as e:  # noqa: BLE001
        out["report"] = where(e)
    out["seconds"] = round(time.monotonic() - t, 2)
    return out


def server_port() -> int | None:
    try:
        from server.config import load_config
        return int(load_config()["server"]["port"])
    except Exception:  # noqa: BLE001
        return None


def get(url: str, timeout: float) -> tuple[int, dict, bytes]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def routes(keys: list[str], k: int) -> list[dict]:
    """K of this account's pages through the running server, as the Export button and the quick report ask."""
    port = server_port()
    mine = sorted(p for p in keys if p.startswith(f"{account()}/"))
    if not mine or not k:
        return []
    start = int(time.time() // 86400) * k % len(mine)            # a rotation by the day
    picked = [mine[(start + i) % len(mine)] for i in range(min(k, len(mine)))]
    out = []
    for key in picked:
        board, page = key.split("/")[1:3]
        base = f"http://127.0.0.1:{port}/api/pages/{board}/{page}"
        row = {"page": key, "archive": None, "report": None}
        try:
            status, _h, body = get(f"{base}/archive", 300)
            if status != 200 or not body.startswith(b"PK"):
                row["archive"] = f"{status}: {body[:200].decode('utf-8', 'replace')}"
            status, h, body = get(f"{base}/report.zip", 600)
            if status != 200 or not body.startswith(b"PK"):
                row["report"] = f"{status}: {body[:200].decode('utf-8', 'replace')}"
            elif not h.get("X-Report-Pages"):
                row["report"] = f"no PDF: {h.get('X-Report-Why') or 'not compiled'}"
            else:
                row["pages"] = int(h["X-Report-Pages"])
                row["tex_errors"] = int(h.get("X-Report-Errors") or 0)
        except (OSError, ValueError) as e:
            row["archive" if row["archive"] is None else "report"] = f"the server on {port} did not answer: {e}"
        out.append(row)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", type=int, default=16)
    ap.add_argument("--pdf", type=int, default=None, help="pages through the running server, with the report's PDF (default 0)")
    ap.add_argument("--only", default=None, help="only pages whose <user>/<board>/<page> contains this")
    ap.add_argument("--json", default=None, help="write every page's result here")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    pages = {k: v for k, v in glue_corpus.pages().items() if a.only is None or a.only in k}
    if a.dry_run:
        print(f"records export: would build {len(pages)} pages with {a.jobs} jobs" + (f", and {a.pdf} through the server" if a.pdf else ""))
        return 0
    t = time.monotonic()
    with ProcessPoolExecutor(max_workers=max(1, a.jobs)) as ex:
        rows = list(ex.map(one, pages.keys(), pages.values()))
    built = [r for r in rows if not r.get("skipped")]
    failed = [r for r in built if r["archive"] or r["report"]]
    via = routes(list(pages), a.pdf or 0)
    via_failed = [r for r in via if r["archive"] or r["report"]]
    line = (f"records export: {len(built)} pages, archive ok {sum(1 for r in built if not r['archive'])}, "
            f"report ok {sum(1 for r in built if not r['report'])}, failed {len(failed)}")
    if a.pdf:
        line += f", routes ok {len(via) - len(via_failed)} of {len(via)}"
    print(f"{line} ({time.monotonic() - t:.0f} s)")
    for r in failed:
        for what in ("archive", "report"):
            if r[what]:
                print(f"  FAILED {r['page']} {what}: {r[what]}")
    for r in via:
        if r["archive"] or r["report"]:
            print(f"  FAILED {r['page']} through the server: archive {r['archive'] or 'ok'}; report {r['report'] or 'ok'}")
        else:
            print(f"  through the server: {r['page']}: archive ok, report {r['pages']} pages, {r['tex_errors']} TeX errors")
    if a.json:
        Path(a.json).write_text(json.dumps({"pages": rows, "routes": via}, indent=1))
    return 1 if failed or via_failed else 0


if __name__ == "__main__":
    sys.exit(main())
