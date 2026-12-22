"""Rows copied across pages and branches (R-163).
Pure: from the source's state and events and the target's, the events a copy writes, or why it is refused.

A definition, like any row, belongs to its page: a copy is a row of its new page, and from then on the two go their own
ways; nothing refers across pages. The rules:
- **a copy brings what it reaches**: the definition rows its statements were assembled from (`defs`), transitively,
  unless the target has them;
- **"has them" is the same elaborated term under the same name**: the target's row is used, nothing is copied twice;
- **the same name with another meaning is a clash, and the copy is refused**, with the diff of the two definitions and two
  choices: rename the copy (every copied row that uses the name is renamed with it, in its Lean and its read-back), or
  cancel. The target's definitions keep their names; on a tutor page a taken name is refused or renamed the same way;
- **signatures and marks travel with an unchanged meaning**: a statement whose file, put together from the target's
  definition rows, is byte for byte the source's (same `sha`) is the same challenge to comparator, so its signature,
  certificates and breakdowns come with it; otherwise it arrives unsigned and `open`, its old proof offered to the kernel
  (`copiedSolution`), which the driver certifies against it before any search;
- **the ink comes as ink**: the strokes are copied, moved to the place given, and the row's reading with them; the copy
  records where it came from (`copiedFrom`: page, branch, commit, row), for the record only.
Two branches are not merged; this copy is how work goes from one branch to another."""

from __future__ import annotations

import re
import time

from agents import page_lean as pl
from kernel import decls as kdecls
from kernel import leanid
from server import defs as page_defs

COPY_EVENTS = ("signature", "certificate", "breakdown", "check")    # what an unchanged meaning brings with its statement


def rename_lean(text: str, old: str, new: str) -> str:
    """`old` renamed `new` wherever Lean text names it as an identifier (bare or in guillemets), not inside a longer one.
    A rule on text (R-237): the server copies with no kernel at hand; a renamed statement arrives unsigned and is
    compiled when it is signed, and a renamed proof (`copiedSolution`) is certified against it before anything rests on
    it. Tests: tests/test_copy.py."""
    pat = re.compile(rf"(?<!{leanid.CONT})(?:{re.escape(old)}|«{re.escape(old)}»)(?!{leanid.CONT})")
    return pat.sub(lambda m: f"«{new}»" if not re.fullmatch(rf"[{leanid.FIRST}][{leanid.REST}]*", new) else new, text)


def rename_prose(text: str, old: str, new: str) -> str:
    return re.sub(rf"(?<![\w]){re.escape(old)}(?![\w])", new, text or "")


def _signed_view(defs: list[dict], cid: str) -> dict | None:
    d = next((d for d in defs if d["claimId"] == cid), None)
    return (d or {}).get("signed") or (d or {}).get("latest")


def plan(source: dict, source_events: list[dict], target: dict, rows: list[str], *, renames: dict[str, str] | None = None,
         at: tuple[float, float] | None = None, origin: dict, tutor: bool = False, new_id=None) -> dict:
    """{events: [...] to append on the target, mapped: {source id: target id}} or {refused: why, clashes: [diff…]}."""
    renames = dict(renames or {})
    new_id = new_id or (lambda p: f"{p}-{int(time.time() * 1000)}")
    by_id = {c["id"]: c for c in source.get("claims") or []}
    sdefs = source.get("definitions") or []
    tdefs = target.get("definitions") or []
    sts = {e["id"]: e for e in source_events if e.get("type") == "statement"}
    want = [r for r in rows if r in by_id]
    if not want:
        return {"refused": "none of the rows named is on the source page"}
    # what the copy reaches: the definition rows its statements were assembled from, transitively
    todo = list(want)
    seen: list[str] = []
    while todo:
        cid = todo.pop(0)
        if cid in seen:
            continue
        seen.append(cid)
        st = sts.get((by_id.get(cid) or {}).get("statementId") or "")
        for d in (st or {}).get("defs") or []:
            if d.get("claimId") in by_id and d["claimId"] not in seen:
                todo.append(d["claimId"])
        v = _signed_view(sdefs, cid)
        for u in {u for us in ((v or {}).get("uses") or {}).values() for u in us} if v else []:
            owner = next((d["claimId"] for d in sdefs if u in ((d.get("signed") or d.get("latest") or {}).get("decls") or [])), None)
            if owner and owner not in seen:
                todo.append(owner)
    # each definition: the target's own row when it has the same term under the same name; a clash otherwise
    tnames = {}
    for d in tdefs:
        v = d.get("signed")
        for n in (v or {}).get("decls") or []:
            tnames[n] = (d, v)
    mapped: dict[str, str] = {}
    clashes = []
    for cid in seen:
        c = by_id[cid]
        if c.get("kind") != "definition":
            continue
        v = _signed_view(sdefs, cid)
        if not v:
            continue
        for n in v.get("decls") or []:
            if n in renames:
                continue
            if n in tnames:
                td, tv = tnames[n]
                h1, h2 = (v.get("hashes") or {}).get(n), (tv.get("hashes") or {}).get(n)
                same = (kdecls.comparable(h1, h2) and h1 == h2) or pl.normal(v.get("decl") or "") == pl.normal(tv.get("decl") or "")
                if same:
                    mapped[cid] = td["claimId"]
                else:
                    clashes.append({"name": n, "source": {"ref": c.get("ref"), "prose": c.get("prose"), "decl": v.get("decl"),
                                                          "readback": v.get("readback")},
                                    "target": {"ref": td.get("ref"), "prose": None, "decl": tv.get("decl"), "readback": tv.get("readback")},
                                    "suggest": suggestion(n, set(tnames) | set(renames.values()))})
    if clashes:
        return {"refused": ("the target defines " + ", ".join(f"`{c['name']}`" for c in clashes) + " otherwise: rename the copy, or cancel"
                            + (" (on a tutor page a new notion takes a new name)" if tutor else "")), "clashes": clashes}
    # the events: strokes moved to `at`, the rows, their statements (renamed), and what an unchanged meaning brings
    strokes = {s["id"]: s for s in source.get("strokes") or []}
    copied = [cid for cid in seen if cid not in mapped]
    sids = [sid for cid in copied for sid in by_id[cid].get("strokeIds") or [] if sid in strokes]
    pts = [p for sid in dict.fromkeys(sids) for p in strokes[sid]["points"]]
    dx = dy = 0.0
    if at and pts:
        dx, dy = at[0] - min(p[0] for p in pts), at[1] - min(p[1] for p in pts)
    out: list[dict] = []
    stroke_map: dict[str, str] = {}
    for sid in dict.fromkeys(sids):
        s = strokes[sid]
        if s.get("typeset"):             # a typeset object comes as one, with the eraser's masks on it (server/typeset.py)
            nid = new_id("ty")
            stroke_map[sid] = nid
            out.append({"type": "typeset", "id": nid, "author": s.get("author"), "x": s["x"] + dx, "y": s["y"] + dy, "size": s["size"],
                        "colour": s.get("colour"), "source": s["source"], "engine": s.get("engine") or "unknown", "outline": s["outline"],
                        "copiedFrom": {**origin, "stroke": sid}})
            out += [{"type": "mask", "id": new_id("mk"), "author": s.get("author"), "target": nid, "width": m["width"],
                     "points": [[q[0] + dx, q[1] + dy] for q in m["points"]]} for m in s.get("masks") or []]
            continue
        nid = new_id("s")
        stroke_map[sid] = nid
        out.append({k: v for k, v in s.items() if k not in ("seq", "ts", "branch", "id", "points")}
                   | {"type": "stroke", "id": nid, "points": [[p[0] + dx, p[1] + dy, *p[2:]] for p in s["points"]],
                      "copiedFrom": {**origin, "stroke": sid}})
    for cid in copied:
        mapped[cid] = new_id("c")
    st_map: dict[str, str] = {}
    for cid in copied:
        c = by_id[cid]
        prose = c.get("prose") or ""
        for o, n in renames.items():
            prose = rename_prose(prose, o, n)
        row = {k: v for k, v in c.items() if k in ("short", "symbols", "dependsOn", "kind", "buttons", "reading", "defines", "about")}
        if row.get("defines") and row["defines"] in renames:
            row["defines"] = renames[row["defines"]]
        taken = {x.get("short") for x in target.get("claims") or []}
        short = row.get("short") or "row"
        base, k = short, 2
        while short in taken:
            short, k = f"{base[:27]}-{k}", k + 1
        out.append({"type": "claim", "id": mapped[cid], "strokeIds": [stroke_map[s] for s in c.get("strokeIds") or [] if s in stroke_map]
                    or list(c.get("strokeIds") or [])[:0], **row, "short": short, "prose": prose,
                    "copiedFrom": {**origin, "row": c.get("ref") or cid}})
    # definitions first: a claim's statement names the copied definition statements by their new ids
    for cid in sorted(copied, key=lambda x: by_id[x].get("kind") != "definition"):
        c = by_id[cid]
        st = sts.get(c.get("statementId") or "")
        if not st:
            continue
        lean, readback, decl = st.get("lean") or "", st.get("readback") or "", st.get("decl")
        for o, n in renames.items():
            lean, readback = rename_lean(lean, o, n), rename_prose(readback, o, n)
            decl = rename_lean(decl, o, n) if decl else decl
        new_defs = [{"claimId": mapped.get(d["claimId"], d["claimId"]),
                     "statementId": st_map.get(d["statementId"]) or _target_statement(tdefs, mapped.get(d["claimId"])) or d["statementId"]}
                    for d in st.get("defs") or []]
        nsid = new_id("st")
        st_map[st["id"]] = nsid
        ev = {k: v for k, v in st.items() if k not in ("seq", "ts", "branch", "id", "claimId", "board", "page")}
        ev.update({"type": "statement", "id": nsid, "claimId": mapped[cid], "lean": lean, "readback": readback,
                   "copiedFrom": {**origin, "row": c.get("ref") or cid, "statement": st["id"]}})
        if decl is not None:
            ev["decl"] = decl
            ev["decls"] = [renames.get(n, n) for n in st.get("decls") or []]
            ev["hashes"] = {renames.get(n, n): h for n, h in (st.get("hashes") or {}).items()} if not renames else {}
            ev["uses"] = {renames.get(n, n): [renames.get(u, u) for u in us] for n, us in (st.get("uses") or {}).items()}
        if new_defs:
            ev["defs"] = new_defs
        same = not renames and _same_file(st, mapped, sdefs, tdefs)
        if not same and not st.get("definition") and pl.parse(lean)["namespaced"]:
            # put together again from the target's rows: a definition the target has is its Lean, not the source's wording
            parts = pl.parse(lean)
            secs = []
            for sec, d in zip(parts["sections"], st.get("defs") or []):
                tv = next((x for x in tdefs if x["claimId"] == mapped.get(d.get("claimId"))), None)
                secs.append({"names": sec["names"], "decl": ((tv or {}).get("signed") or {}).get("decl") or sec["decl"]})
            ev["lean"] = lean = pl.page_file(secs, parts["body"])
        if not same:
            # another file is another challenge: a name of its own, never the source's frozen one (R-14)
            ev["name"] = f"{st['name']}X{pl.sha(lean)[:6].upper()}"
        out.append(ev)
        if same:
            # the same challenge to comparator: its signature, certificates and breakdowns travel with it
            cert_map: dict[str, str] = {}
            for e in source_events:
                if e.get("type") in COPY_EVENTS and e.get("claimId") == cid and (e.get("statementId") == st["id"] or e.get("certificateId") in cert_map):
                    nid2 = new_id(e["type"][:2])
                    if e["type"] == "certificate":
                        cert_map[e["id"]] = nid2
                    copy = {k: v for k, v in e.items() if k not in ("seq", "ts", "branch", "id", "claimId", "board", "page")}
                    copy.update({"id": nid2, "claimId": mapped[cid], "copiedFrom": {**origin, "event": e["id"]}})
                    if "statementId" in copy:
                        copy["statementId"] = nsid
                    if e["type"] == "breakdown":
                        copy["certificateId"] = cert_map.get(e.get("certificateId"), e.get("certificateId"))
                    out.append(copy)
        elif not st.get("definition"):
            cert = next((e for e in reversed(source_events) if e.get("type") == "certificate" and e.get("statementId") == st["id"]
                         and e.get("accepted") and e.get("solution")), None)
            if cert:
                sol = cert["solution"]
                for o, n in renames.items():
                    sol = rename_lean(sol, o, n)
                ev["copiedSolution"] = sol      # offered to the kernel against the new statement, before any search
    return {"events": out, "mapped": mapped}


def _target_statement(tdefs: list[dict], cid: str | None) -> str | None:
    d = next((d for d in tdefs if d["claimId"] == cid), None)
    return ((d or {}).get("signed") or {}).get("statementId")


def _same_file(st: dict, mapped: dict, sdefs: list[dict], tdefs: list[dict]) -> bool:
    """Whether the statement, put together from the target's rows, is the source's file byte for byte: every definition it
    was assembled from is copied as it stands, or is a target row with the very same Lean."""
    for d in st.get("defs") or []:
        tgt = mapped.get(d.get("claimId"))
        tv = next((x for x in tdefs if x["claimId"] == tgt), None)
        if tv is None:
            continue                                    # copied with it, as it stands
        sv = _signed_view(sdefs, d.get("claimId"))
        if (sv or {}).get("decl") != ((tv.get("signed") or {}).get("decl")):
            return False
    return True


def suggestion(name: str, taken: set[str]) -> str:
    for sub in "₂₃₄₅₆₇₈₉":
        if f"{name}{sub}" not in taken:
            return f"{name}{sub}"
    return f"{name}'"
