#!/usr/bin/env python3
"""The records' invariants, checked by Lean: instead of hunting each fault of
Lean manipulation, the properties the records must have, over every recorded page (this account's and the nightly
copies, agents/glue_corpus.pages). Run in the glue suite (scripts/check.sh glue --here) and on its own:

  uv run python scripts/record-invariants.py [--slots 48] [--json FILE] [--update-known] [--dry-run]

  names      in a row's tree on one statement, a step's or lemma's name means one statement: every node of that name,
             its statement file compiled with `inspect`, has one `typeHash` (two answers' steps of one name make an
             assembly holding both be refused).
  toolkit    in a row's toolkits on one statement, a declaration's name has one meaning: one `hash` across the files.
  assumes    a conditional proof's `assumes` are the steps Lean says its proof uses (`inspect`'s `uses`, walked through
             the file's own helpers): a missing one is a step never searched; an extra one is work for nothing.
  negation   every signed statement's derived negation (server/negation.py) is confirmed by Lean: `have _h :
             (<derived>) = ¬ (type_of% @<theorem>) := rfl` (a `let … :=` in the type is where a derivation goes wrong).

A violation already in the records is on the site's known list (KNOWN, untracked like every *.local file, written with
--update-known and reviewed); a new one fails: exit 1. A file Lean cannot read is counted, not a violation; so is a
negation whose signed statement itself no longer compiles on today's Lean.
Lean runs in the glue replay's own project and kernel (scripts/glue-replay.py), results cached in
logs/record-invariants-cache.jsonl by the file's hash and the toolchain."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agents import assemble, glue_corpus  # noqa: E402
from agents.forecast_rates import events_of  # noqa: E402
from kernel import leanid  # noqa: E402


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


glue_replay = _load("glue_replay", "glue-replay.py")
readers = _load("lean_readers_replay", "lean-readers-replay.py")
KNOWN = ROOT / "config" / "record-invariants-known.local.json"   # this site's known exceptions, if it keeps a list
CACHE = ROOT / "logs" / "record-invariants-cache.jsonl"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:20]


def name_groups(page: str, evs: list[dict]) -> list[dict]:
    """{page, claim, statement, theorem, nodes: [{node, lean}]} for every name two or more nodes of one row's tree on
    one statement hold (the newest event of each node, a superseded one left out)."""
    latest: dict[str, dict] = {}
    for e in evs:
        if e.get("type") == "subgoal":
            latest[e["node"]] = e
    groups: dict[tuple, list] = defaultdict(list)
    for n in latest.values():
        # a step that can never be a part again (a dead plan's, a stopped or superseded one) holds its name harmlessly
        if n.get("theorem") and n.get("lean") and n.get("state") not in ("superseded", "false", "dead", "stopped"):
            groups[(n.get("claimId"), n.get("statementId"), n["theorem"])].append({"node": n["node"], "lean": n["lean"]})
    return [{"page": page, "claim": c, "statement": s, "theorem": t, "nodes": v} for (c, s, t), v in groups.items() if len(v) > 1]


def toolkit_groups(page: str, evs: list[dict]) -> list[dict]:
    """{page, claim, statement, files} for every row with two or more toolkit files on one statement."""
    by: dict[tuple, list] = defaultdict(list)
    for e in evs:
        if e.get("type") == "toolkit" and e.get("file"):
            by[(e.get("claimId"), e.get("statementId"))].append(e["file"])
    return [{"page": page, "claim": c, "statement": s, "files": list(dict.fromkeys(f))} for (c, s), f in by.items()
            if len(set(f)) > 1]


async def run(slots: int, dry: bool, log) -> dict:
    t0 = time.monotonic()
    paths = glue_corpus.pages()
    N, T, U, S = [], [], [], []
    for page, path in sorted(paths.items()):
        evs = events_of(path)
        N += name_groups(page, evs)
        T += toolkit_groups(page, evs)
        replaced = {e.get("replaces") for e in evs if e.get("type") == "search" and e.get("replaces")}
        U += [c for c in readers.uses_cases(page, evs) if c["what"] == "row"
              and not any(e.get("seq") == c["seq"] and e.get("id") in replaced for e in evs)]
        S += readers.signed_statements(page, evs)
    log(f"{len(paths)} pages: {len(N)} names held by two or more nodes, {len(T)} rows with two or more toolkits, "
        f"{len(U)} conditional proofs, {len(S)} signed statements")
    report: dict = {"pages": len(paths), "violations": [], "unread": defaultdict(int), "checked": defaultdict(int)}
    if dry:
        return report
    # the toolchain, inspect's own Lean and this script: a change to any of them reads every file again
    tag = sha("".join((ROOT / f).read_text() for f in ("kernel/lean/lean-toolchain", "kernel/decls.py",
                                                        "scripts/record-invariants.py"))
              # and the Mathlib the kernel links to (a run with a stale link to an earlier one, cached under the same
              # toolchain, would stand for the next)
              + str((ROOT / "kernel" / "lean" / "mathlib-project").resolve()))
    cache: dict[str, dict] = {}
    try:
        for line in CACHE.read_text().splitlines():
            d = json.loads(line)
            if d.get("tag") == tag:
                cache[d["key"]] = d["result"]
    except (OSError, ValueError):
        pass
    slots = max(1, min(slots, int(glue_replay.free_gb() / glue_replay.GB_PER_RUN)))
    runner, kernel = await glue_replay.start_kernel(slots)
    sem = asyncio.Semaphore(slots)

    async def compiled(src: str, names: list[str], **extra) -> dict:
        key = sha(src + "\0" + ",".join(names))
        if key in cache:
            return cache[key]
        async with sem:
            c = await kernel.compile(src, names, timeout_s=900, inspect=True, **extra)
        out = {"errors": [str(m.get("text"))[:200] for m in c.get("messages") or [] if m.get("severity") == "error"][:2],
               "inspect": {k: {"typeHash": v.get("typeHash"), "hash": v.get("hash"), "uses": v.get("uses") or []}
                           for k, v in (c.get("inspect") or {}).items()}}
        cache[key] = out
        with CACHE.open("a") as f:
            f.write(json.dumps({"tag": tag, "key": key, "result": out}) + "\n")
        return out

    def violation(kind: str, case: dict, ident: str, **what):
        report["violations"].append({"key": f"{kind}|{case['page']}|{ident}", "kind": kind, "page": case["page"], **what})

    async def names(g):
        hashes = {}
        for n in g["nodes"]:
            got = await compiled(n["lean"], [g["theorem"]])
            h = (got["inspect"].get(g["theorem"]) or {}).get("typeHash")
            if got["errors"] or not h:
                report["unread"]["names"] += 1
                continue
            hashes.setdefault(h, []).append(n["node"])
        report["checked"]["names"] += 1
        if len(hashes) > 1:
            violation("names", g, f"{g['claim']}|{g['theorem']}", theorem=g["theorem"], statements=list(hashes.values()))

    async def toolkit(g):
        meaning: dict[str, set] = defaultdict(set)
        for f in g["files"]:
            got = await compiled(f, [])
            if got["errors"]:
                report["unread"]["toolkit"] += 1
                continue
            for name, d in got["inspect"].items():
                if d.get("hash"):
                    meaning[name].add(d["hash"])
        report["checked"]["toolkit"] += 1
        for name, hs in meaning.items():
            if len(hs) > 1:
                violation("toolkit", g, f"{g['claim']}|{name}", name=name, meanings=len(hs))

    async def assumes(c):
        if not leanid.namespaced(c["text"]) or not c["theorem"]:
            report["unread"]["assumes"] += 1
            return
        stubs = [{"claimId": s["node"], "theorem": s["theorem"], "lean": s["lean"]} for s in c["stubs"]]
        composed, extra, _ = await assemble.with_stubs(kernel, c["text"], stubs, c.get("statement") or c["text"], f"assumes {c['page']} {c['seq']}")
        got = await compiled(composed, [c["theorem"]], **extra)
        ins = got["inspect"]
        if got["errors"] or c["theorem"] not in ins:
            report["unread"]["assumes"] += 1
            return
        stub_names, used, todo, seen = {s["theorem"] for s in stubs}, set(), [c["theorem"]], set()
        while todo:                     # through the file's own helpers, never through a stub
            for u in (ins.get(todo.pop()) or {}).get("uses", []):
                if u in stub_names:
                    used.add(u)
                elif u not in seen:
                    seen.add(u)
                    todo.append(u)
        recorded = set(x for x in c["assumes"] if x)
        report["checked"]["assumes"] += 1
        if used - recorded:
            violation("assumes-missing", c, f"{c['seq']}", missing=sorted(used - recorded))
        if recorded - used:
            violation("assumes-extra", c, f"{c['seq']}", extra=sorted(recorded - used))

    async def negation(s):
        src = readers.negation_check(s["lean"], s["theorem"])
        if src is None:
            violation("negation-not-derived", s, f"{s['theorem']}|{s['seq']}")
            return
        got = await compiled(src, [])
        if got["errors"] and (await compiled(s["lean"], []))["errors"]:
            # the signed statement itself does not compile on today's Lean (a recorded page: `PMF.uniformOfFintype`,
            # in v4.35.0's Mathlib a deprecated alias of another signature): set aside and counted, as the glue replay
            # sets aside a file that does not compile as recorded; not a fault of the derived negation
            report["unread"]["negation"] += 1
            return
        report["checked"]["negation"] += 1
        if got["errors"]:
            violation("negation", s, f"{s['theorem']}|{s['seq']}", error=got["errors"][0])

    try:
        await asyncio.gather(*[names(g) for g in N], *[toolkit(g) for g in T], *[assumes(c) for c in U],
                             *[negation(s) for s in S])
    finally:
        await runner.cleanup()
        glue_replay.clean()
    report["seconds"] = round(time.monotonic() - t0)
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--slots", type=int, default=48)
    ap.add_argument("--json")
    ap.add_argument("--update-known", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    report = asyncio.run(run(a.slots, a.dry_run, lambda *x: print(*x, flush=True)))
    if a.dry_run:
        return 0
    known = set(json.loads(KNOWN.read_text())) if KNOWN.exists() else set()
    keys = {v["key"] for v in report["violations"]}
    new = [v for v in report["violations"] if v["key"] not in known]
    if a.update_known:
        KNOWN.write_text(json.dumps(sorted(keys), indent=1, ensure_ascii=False) + "\n")
        print(f"known list written: {len(keys)} violations")
        new = []
    for k, v in sorted(report["checked"].items()):
        print(f"  checked {k}: {v}" + (f" (unread {report['unread'][k]})" if report["unread"].get(k) else ""))
    by_kind = defaultdict(int)
    for v in report["violations"]:
        by_kind[v["kind"]] += 1
    for k, v in sorted(by_kind.items()):
        print(f"  violations {k}: {v}")
    for v in new:
        print(f"  NEW {v['kind']}: {v['page']} {json.dumps({k: x for k, x in v.items() if k not in ('key', 'kind', 'page')}, ensure_ascii=False)[:300]}")
    gone = known - keys
    if gone:
        print(f"  {len(gone)} known violation(s) no longer found: remove them from the known list")
    print(f"record invariants: {len(report['violations'])} violations, {len(new)} new, {report['seconds']} s")
    if a.json:
        Path(a.json).write_text(json.dumps({**report, "unread": dict(report["unread"]), "checked": dict(report["checked"])},
                                           indent=1, ensure_ascii=False))
    return 1 if new else 0


if __name__ == "__main__":
    sys.exit(main())
