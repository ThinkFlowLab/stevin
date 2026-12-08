#!/usr/bin/env python3
"""The text readers of Lean side by side with Lean's own answer, on every
recorded page (this account's and the nightly copies, agents/glue_corpus.pages). Measures; changes nothing.

  uv run python scripts/lean-readers-replay.py [--slots 48] [--only uses,negation,residue,toplevel] [--json FILE]
                                               [--limit N] [--dry-run]

  uses      what a plan's proof uses: `assemble.used` on its text (today's, and the lookahead before 8d26043), the
            steps its record `assumes`, against Lean: the stubs the main theorem reaches by `inspect` (kernel/decls.py
            `uses`, walked through the file's own helpers), the file composed with the stubs as the planner compiles it.
            Every conditional proof of a row and every planned node's `main`.
  negation  every signed statement's derived negation (server/negation.py), checked by Lean:
            `example : (<derived>) = ¬ (type_of% @<theorem>) := rfl` after the statement.
  residue   every residue statement on record: each leaf proved from it by projection compiles.
  toplevel  what a statement or a hidden step declares above its theorem: `page_lean.own_notions` and
            `assemble.declared` against the outline (Lean's parser, kernel/outline.py).
  v2        the text readers of a theorem, against outline v2 (Lean's parser), on every signed statement and stated
            step: `search.frozen_header` (the theorem's header), `negation.split_header` (binders and conclusion),
            `schemas.theorem_names`, `tree.conclusion`; and on every file sent to `lean.try` (`output` of kind source) the
            declaration names `lean_tools.prepared` sends to the kernel against the names Lean's parser reads.

Lean runs in the glue replay's own project and kernel (scripts/glue-replay.py: .glue-lean, emptied at the end),
--slots at once, each also a token of the machine's shared pool. Exit 0 always: a disagreement is a measurement."""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agents import assemble, glue_corpus, page_lean, schemas, search, tree, well_formed  # noqa: E402
from kernel.certificate import valid_decl_name  # noqa: E402
from agents.forecast_rates import events_of  # noqa: E402
from kernel import decls, leanid, outline  # noqa: E402
from server import negation as neg, plans  # noqa: E402

_spec = importlib.util.spec_from_file_location("glue_replay", ROOT / "scripts" / "glue-replay.py")
glue_replay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(glue_replay)

KINDS = ("uses", "negation", "residue", "toplevel", "v2")


_OLD_DECL = re.compile(r"^(?:@\[[^\]]*\]\s*)?(?:(?:private|protected|noncomputable)\s+)*(?:theorem|lemma|def|abbrev|instance)\s+"
                       r"([A-Za-z_][A-Za-z0-9_'.]*)", re.M)


def old_frozen_header(lean: str, theorem: str) -> str:
    """The theorem's header as `search.frozen_header` read it by pattern before it asked Lean, kept to measure it."""
    from server.lean_names import name_re
    m = re.search(rf"theorem\s+{name_re(theorem)}[\s\S]*?:=\s*by", lean)
    if not m:
        raise ValueError("statement has no `theorem … := by`")
    return m.group(0)


def old_prepared_names(text: str) -> list[str]:
    """The names `lean_tools.prepared` read by pattern before `lean.try` asked Lean (`own`), kept to measure it."""
    from kernel import mathlib_index as mi
    return list(dict.fromkeys(n for n in _OLD_DECL.findall(text) if mi.DECL_NAME.match(n)))


def text_used(text: str, stubs: list[dict]) -> list[dict]:
    """`assemble.used` as it was before Lean's answer replaced it: the text reader measured here."""
    after = leanid.CONT.replace(".", "")
    return [s for s in stubs if re.search(rf"(?<!{leanid.CONT}){re.escape(s['theorem'])}(?!{after})", text)]


def text_lemmas(main: str, names: list[str]) -> list[str]:
    """`planner.used_lemmas`' reading of a proof's text until step 5b (rests left out)."""
    return [n for n in names if re.search(rf"(?<![\w.']){re.escape(n)}(?![\w'])", main)]


def old_used(text: str, stubs: list[dict]) -> list[str]:
    """`assemble.used` as it was until 8d26043: a `.` after the name refused the match."""
    return [s["theorem"] for s in stubs if re.search(rf"(?<!{leanid.CONT}){re.escape(s['theorem'])}(?!{leanid.CONT})", text)]


def latest_until(evs: list[dict], seq: int) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for e in evs:
        if e.get("type") == "subgoal" and int(e.get("seq") or 0) <= seq:
            out[e["node"]] = e
    return out


def uses_cases(page: str, evs: list[dict]) -> list[dict]:
    """Every conditional proof of a row with a plan's nodes, and every planned node's main, with its stubs."""
    out = []
    theorems = {x["id"]: x.get("theorem") for x in evs if x.get("type") == "statement"}
    leans = {x["id"]: x.get("lean") or "" for x in evs if x.get("type") == "statement"}
    signed = {x.get("statementId") for x in evs if x.get("type") == "signature"}
    signed_of = {x["claimId"]: x for x in evs if x.get("type") == "statement" and x.get("id") in signed and x.get("lean")}
    for e in evs:
        if e.get("type") == "search" and e.get("status") == "conditional" and not e.get("node") and e.get("solution") \
                and e.get("assumes"):
            nodes = latest_until([x for x in evs if x.get("claimId") == e["claimId"]], int(e.get("seq") or 0))
            plan = next((nodes[a].get("replyId") for a in e["assumes"] if a in nodes and nodes[a].get("replyId")), None)
            stubs = [n for n in nodes.values() if n.get("level") == 1 and n.get("lean") and n.get("theorem")
                     and (plan is None or n.get("replyId") == plan) and n.get("statementId") == e.get("statementId")]
            for a in e["assumes"]:              # an adopted step: a row of its own, its signed statement the stub
                st = signed_of.get(a)
                if a not in nodes and st:
                    stubs.append({"node": a, "theorem": st["theorem"], "lean": st["lean"]})
            if stubs:
                out.append({"page": page, "seq": e.get("seq"), "what": "row", "theorem": theorems.get(e.get("statementId")), "text": e["solution"],
                            "statement": leans.get(e.get("statementId")) or "", "stubs": stubs, "assumes": [nodes[a]["theorem"] if a in nodes else (signed_of.get(a) or {}).get("theorem")
                                                        for a in e["assumes"] if a in nodes or a in signed_of]})
    planned = {}
    for e in evs:
        if e.get("type") == "subgoal" and e.get("state") == "planned" and e.get("main"):
            planned[e["node"]] = e
    for n in planned.values():
        kids = latest_until([x for x in evs if x.get("claimId") == n["claimId"]], 10 ** 9)
        stubs = [k for k in kids.values() if k.get("parentNode") == n["node"] and k.get("lean") and k.get("theorem")]
        if stubs:
            out.append({"page": page, "seq": n.get("seq"), "what": "node", "theorem": n["theorem"], "text": n["main"],
                        "statement": n.get("lean") or "", "stubs": stubs, "assumes": None})
    return out


def signed_statements(page: str, evs: list[dict]) -> list[dict]:
    signed = {e.get("statementId") for e in evs if e.get("type") == "signature"}
    seen, out = set(), []
    for e in evs:
        if e.get("type") == "statement" and e.get("id") in signed and e.get("lean") and e.get("theorem") and e["id"] not in seen:
            seen.add(e["id"])
            out.append({"page": page, "seq": e.get("seq"), "lean": e["lean"], "theorem": e["theorem"]})
    return out


def residue_cases(page: str, evs: list[dict]) -> list[dict]:
    out = []
    for st in (e for e in evs if e.get("type") == "statement" and e.get("residue") and e.get("leaves")):
        nodes = latest_until([x for x in evs if x.get("claimId") == st.get("residueOf") or x.get("type") == "subgoal"], int(st.get("seq") or 0))
        leaves = [nodes.get(n) for n in st["leaves"]]
        if all(leaves):
            out.append({"page": page, "seq": st.get("seq"), "lean": st["lean"], "theorem": st["theorem"], "leaves": leaves})
    return out


def negation_check(lean: str, theorem: str) -> str | None:
    return neg.check_source(lean, theorem)


async def run(slots: int, only: tuple[str, ...], limit: int | None, dry: bool, log) -> dict:
    t0 = time.monotonic()
    paths = glue_corpus.pages()
    U, N, R, T = [], [], [], []
    for page, path in sorted(paths.items()):
        evs = events_of(path)
        U += uses_cases(page, evs)
        N += signed_statements(page, evs)
        R += residue_cases(page, evs)
    T = [{"page": s["page"], "seq": s["seq"], "lean": s["lean"], "theorem": s["theorem"]} for s in N]
    for page, path in sorted(paths.items()):
        for e in events_of(path):
            if e.get("type") == "subgoal" and e.get("lean") and e.get("theorem") and e.get("state") == "stated":
                T.append({"page": page, "seq": e.get("seq"), "lean": e["lean"], "theorem": e["theorem"]})
    F, seen_f = [], set()
    for page, path in sorted(paths.items()):
        for e in events_of(path):
            txt = e.get("text") if e.get("type") == "output" and e.get("kind") == "source" and e.get("tool") == "lean.try" else None
            if txt and txt not in seen_f and ("theorem" in txt or "lemma" in txt) and not txt.lstrip().startswith("{"):
                seen_f.add(txt)
                F.append({"page": page, "seq": e.get("seq"), "lean": txt})
    if limit:
        U, N, R, T, F = U[:limit], N[:limit], R[:limit], T[:limit], F[:limit]
    log(f"{len(paths)} pages: {len(U)} uses cases, {len(N)} signed statements, {len(R)} residues, {len(T)} statements' top levels, {len(F)} files")
    report: dict = {"pages": len(paths), "counts": {}, "examples": {}}
    if dry:
        return report
    slots = max(1, min(slots, int(glue_replay.free_gb() / glue_replay.GB_PER_RUN)))
    runner, kernel = await glue_replay.start_kernel(slots)
    sem = asyncio.Semaphore(slots)
    ex: dict[str, list] = {}

    def note(key: str, case: dict, **kw):
        report["counts"][key] = report["counts"].get(key, 0) + 1
        if len(ex.setdefault(key, [])) < 12:
            ex[key].append({"page": case["page"], "seq": case["seq"], **kw})

    async def compile_(src, names=(), inspect=False, timeout=600, **extra):
        async with sem:
            return await kernel.compile(src, list(names), timeout_s=timeout, inspect=inspect, **extra)

    def errors(c):
        return [str(m.get("text"))[:200] for m in c.get("messages") or [] if m.get("severity") == "error"]

    async def one_uses(c):
        text, stubs = c["text"], [{"claimId": s["node"], "theorem": s["theorem"], "lean": s["lean"]} for s in c["stubs"]]
        theorem = c["theorem"]
        if not leanid.namespaced(text):
            return note("uses: a record from before the page's namespace (inspect reads Page only)", c)
        if not theorem:
            return note("uses: no theorem in the text", c)
        got = await compile_(text, [theorem], inspect=True) if c["what"] == "node" else {"messages": [{"severity": "error"}]}
        if errors(got) or theorem not in (got.get("inspect") or {}):     # a row's plan file is compiled with its stubs, imported
            composed, extra, _ = await assemble.with_stubs(kernel, text, stubs, c["statement"] or text, f"uses {c['page']} {c['seq']}")
            got = await compile_(composed, [theorem], inspect=True, **extra)
        ins = got.get("inspect") or {}
        if errors(got) or theorem not in ins:
            return note("uses: does not compile composed", c, error=(errors(got) or ["no theorem"])[0])
        names = {s["theorem"] for s in stubs}
        lean_uses, todo, seen = set(), [theorem], set()
        while todo:                     # through the file's own helpers, never through a stub
            n = todo.pop()
            for u in (ins.get(n) or {}).get("uses", []):
                if u in names:
                    lean_uses.add(u)
                elif u not in seen:
                    seen.add(u)
                    todo.append(u)
        if c["what"] == "node":
            text_uses = set(text_lemmas(text, [s["theorem"] for s in stubs]))
        else:
            text_uses = {s["theorem"] for s in text_used(text, stubs)}
        old = set(old_used(text, stubs))
        note("uses: compared", c)
        if text_uses != lean_uses:
            note("uses: today's regex differs from Lean", c, regex=sorted(text_uses - lean_uses), lean=sorted(lean_uses - text_uses))
        if old != lean_uses:
            note("uses: the regex before 8d26043 differs from Lean", c, regex=sorted(old - lean_uses), lean=sorted(lean_uses - old))
        if c["assumes"] is not None and set(c["assumes"]) != lean_uses:
            note("uses: the record's assumes differ from Lean", c, recorded=sorted(set(c["assumes"]) - lean_uses),
                 lean=sorted(lean_uses - set(c["assumes"])))

    async def one_negation(c):
        src = negation_check(c["lean"], c["theorem"])
        if src is None:
            return note("negation: not derived", c)
        got = await compile_(src)
        note("negation: checked", c)
        if errors(got):
            note("negation: Lean does not confirm the derived negation", c, error=errors(got)[0])

    async def one_residue(c):
        n = len(c["leaves"])
        for k, leaf in enumerate(c["leaves"]):
            proj = plans.projection_file(leaf, c["theorem"], k, n)
            if proj is None:
                note("residue: a leaf's projection not derived", c)
                continue
            # the residue and the projection read by Lean as Parts, then joined as the assembly joins them
            await well_formed.read_parts(kernel, [well_formed.item(c["lean"], c["theorem"], c["lean"]),
                                                  well_formed.item(proj, leaf["theorem"], leaf.get("lean") or "")], log=lambda *_: None)
            try:
                whole = assemble.assemble([c["lean"]], proj)
            except assemble.NotRead as e:
                note("residue: not read by Lean as parts", c, leaf=leaf["theorem"], error=str(e))
                continue
            got = await compile_(whole, [leaf["theorem"]])
            note("residue: projections checked", c)
            if errors(got):
                note("residue: a projection does not compile", c, leaf=leaf["theorem"], error=errors(got)[0])

    async def toplevel_batch(batch):
        got = await compile_(outline.program([c["lean"] for c in batch]), timeout=1200)
        o = outline.parse(got.get("messages") or [])
        for i, c in enumerate(batch):
            cmds = o.get(i)
            if cmds is None:
                note("toplevel: no outline", c)
                continue
            p = page_lean.parse(c["lean"])
            signed = {n for s in p["sections"] for n in list(s["names"]) + page_lean.declared(s["decl"])}
            lean_names = []
            for cmd in cmds:
                name = (cmd.get("name") or "").removeprefix("Page.")
                if name == c["theorem"]:
                    break
                if name and name not in signed:
                    lean_names.append(name)
            text_names = [n for n, _ in page_lean.own_notions(p["body"])]
            note("toplevel: compared", c)
            if text_names != lean_names:
                note("toplevel: own_notions differs from Lean's parser", c, regex=text_names, lean=lean_names)

    def squeeze(s: str) -> str:
        return " ".join(s.split())

    async def v2_statements(batch):
        got = await compile_(outline.program([c["lean"] for c in batch]), timeout=1200)
        o = outline.parse(got.get("messages") or [])
        for i, c in enumerate(batch):
            s, th = c["lean"], c["theorem"]
            cmd = outline.declaring(o.get(i) or [], th, ("theorem", "lemma"))
            if cmd is None:
                note("v2: Lean's parser finds no single theorem of the name", c)
                continue
            note("v2: statements compared", c)
            binders, typ = squeeze(outline.text_of(s, cmd["binders"])), squeeze(outline.text_of(s, cmd["type"]))
            want = squeeze(f"{cmd['keyword']} {outline.text_of(s, cmd['id'])} {outline.text_of(s, cmd['binders'])} : "
                           f"{outline.text_of(s, cmd['type'])} := by")
            try:
                old = squeeze(old_frozen_header(s, th))
                if old != want:
                    note("v2: frozen_header differs from Lean's header", c, regex=old[:160], lean=want[:160])
            except ValueError:
                note("v2: frozen_header finds no header", c, lean=want[:160])
            sh = neg.split_header(s, th)
            if sh is None:
                note("v2: split_header finds no header", c)
            elif (squeeze(sh[0]), squeeze(sh[1])) != (binders, typ):
                note("v2: split_header differs from Lean's binders and type", c, regex=[sh[0][:100], sh[1][:100]],
                     lean=[binders[:100], typ[:100]])
            if th not in schemas.theorem_names(s):
                note("v2: theorem_names misses the theorem", c)
            if squeeze(tree.conclusion(s, th)) != typ:
                note("v2: tree.conclusion differs from Lean's type", c, regex=tree.conclusion(s, th)[:100], lean=typ[:100])

    async def v2_files(batch):
        got = await compile_(outline.program([c["lean"] for c in batch]), timeout=1200)
        o = outline.parse(got.get("messages") or [])
        for i, c in enumerate(batch):
            if i not in o:
                note("v2 files: no outline", c)
                continue
            note("v2 files: compared", c)
            try:
                names = old_prepared_names(c["lean"])
            except Exception as e:  # noqa: BLE001
                note("v2 files: prepared raises", c, error=repr(e)[:120])
                continue
            lean = [x["name"] for x in o[i] if x.get("keyword") in ("theorem", "lemma", "definition", "abbrev", "instance")
                    and x.get("name")]
            if any(not valid_decl_name(n) for n in names):
                note("v2 files: prepared sends a name the kernel refuses (HTTP 400)", c, names=[n for n in names if not valid_decl_name(n)][:4])
            if set(names) != set(lean):
                note("v2 files: prepared's names differ from Lean's parser", c, regex=sorted(set(names) - set(lean))[:6],
                     lean=sorted(set(lean) - set(names))[:6])
                cmds = {x["name"]: x for x in o[i] if x.get("name")}
                for n in set(lean) - set(names):
                    x = cmds[n]
                    why = ("a name with a letter outside ASCII, cut short" if any(m.startswith(n[:len(m)]) and m != n for m in names)
                           or not n.isascii() else "behind `open … in`" if x.get("in")
                           else "indented" if (x.get("from") or [0, 0])[1] > 0
                           else "an attribute or modifier the pattern does not know" if x.get("attributes") or x.get("doc")
                           else "other")
                    note(f"v2 files: a declaration prepared misses: {why}", c, name=n)
                for n in set(names) - set(lean):
                    why = ("cut short at a letter outside ASCII" if any(m.startswith(n) for m in lean)
                           else "with a universe list's dot" if n.endswith(".")
                           else "Lean's parser declares no such name (a comment, a string, a nested block)")
                    note(f"v2 files: a name prepared sends wrongly: {why}", c, name=n)

    try:
        jobs = []
        if "v2" in only:
            jobs += [v2_statements(T[i:i + 40]) for i in range(0, len(T), 40)]
            jobs += [v2_files(F[i:i + 40]) for i in range(0, len(F), 40)]
        if "uses" in only:
            jobs += [one_uses(c) for c in U]
        if "negation" in only:
            jobs += [one_negation(c) for c in N]
        if "residue" in only:
            jobs += [one_residue(c) for c in R]
        if "toplevel" in only:
            jobs += [toplevel_batch(T[i:i + 40]) for i in range(0, len(T), 40)]
        await asyncio.gather(*jobs)
    finally:
        await runner.cleanup()
        glue_replay.clean()
    report["examples"] = ex
    report["seconds"] = round(time.monotonic() - t0)
    for k, v in sorted(report["counts"].items()):
        log(f"  {k}: {v}")
    log(f"lean readers replay: {report['seconds']} s")
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--slots", type=int, default=48)
    ap.add_argument("--only", default=",".join(KINDS))
    ap.add_argument("--limit", type=int)
    ap.add_argument("--json")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    report = asyncio.run(run(a.slots, tuple(a.only.split(",")), a.limit, a.dry_run, print))
    if a.json:
        Path(a.json).write_text(json.dumps(report, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
