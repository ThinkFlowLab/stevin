"""The page's assumptions: assumption rows that carry signed binders (agents/assumptions.py). Pure.

An assumption row's Lean is a `statement` event with `assumption: true`: `binders` the row's own binder groups
(`(a b : ℕ) (ha : 0 < a) (hb : 0 < b)`), `vars` and `hyps` ([{name, type}], which binder Lean read as a hypothesis), `uses`
the variables of earlier assumptions it names, and `lean` the file it compiled in. It is signed as a statement is; it
freezes no challenge and starts no search, and its row is never proved.

A claim's statement lists the assumptions code put its theorem under in `assumptions` ([{claimId, statementId, ref}]);
a claim's `scope` events set an assumption aside for that claim (`out: true`) or take it back. The gates the server keeps:
1. **one variable, one signed assumption** (`sign_refusal`): an assumption row may not be signed with a variable another
   live, signed assumption row fixes ("continuous" and "continuously differentiable" on the same F and G: the second
   is a Re-formalize of the first, or the first is forgotten);
2. **a signed statement stands on signed assumptions only**: every row in its `assumptions` signed with the very
   statement it was put under, as for definitions (server/defs.py gate 3)."""

from __future__ import annotations

from kernel import leanid

VIEW = ("id", "binders", "vars", "hyps", "uses", "usesRows", "readback", "version", "lean", "t0", "defs", "audit")


def is_assumption(st: dict | None) -> bool:
    return bool(st) and st.get("assumption") is True


def _view(st: dict) -> dict:
    return {("statementId" if k == "id" else k): st.get(k) for k in VIEW if st.get(k) is not None}


def validate(ev: dict) -> str | None:
    """The shape of an assumption's statement and of a `scope` event; None when it is well formed."""
    if ev.get("type") == "scope":
        if not (isinstance(ev.get("claimId"), str) and isinstance(ev.get("assumptionId"), str) and isinstance(ev.get("out"), bool)):
            return "scope needs claimId, assumptionId and out (true sets the assumption aside for the claim, false takes it back)"
        return None
    if ev.get("type") != "statement" or not is_assumption(ev):
        return None
    if not isinstance(ev.get("binders"), str) or not ev["binders"].strip() or not isinstance(ev.get("lean"), str):
        return "an assumption's statement needs its binders and the file they compiled in (lean)"
    for k in ("vars", "hyps"):
        v = ev.get(k)
        if not (isinstance(v, list) and all(isinstance(x, dict) and isinstance(x.get("name"), str) and leanid.valid(x["name"])
                                            and isinstance(x.get("type"), str) for x in v)):
            return f"an assumption's statement lists its {k} as [{{name, type}}]"
    if not (ev["vars"] or ev["hyps"]):
        return "an assumption binds something"
    if not (isinstance(ev.get("uses"), list) and all(isinstance(u, str) for u in ev["uses"])):
        return "an assumption's uses lists the earlier assumptions' variables it names"
    if not isinstance(ev.get("readback"), str):
        return "statement needs a readback"
    return None


def table(claims: list[dict], by_type: dict[str, list[dict]]) -> list[dict]:
    """Every live assumption row with Lean, in the order of `claims`: {claimId, ref, signed, latest, signedSeq}, `signed`
    the view of the statement its newest signature names, `latest` of its newest assumption statement."""
    out = []
    for c in claims:
        if c.get("kind") != "assumption":
            continue
        cid = c["id"]
        sts = [s for s in by_type.get("statement", []) if s.get("claimId") == cid and is_assumption(s)]
        if not sts:
            continue
        sigs = [s for s in by_type.get("signature", []) if s.get("claimId") == cid]
        sid = sigs[-1].get("statementId") if sigs else None
        signed = next((s for s in sts if s["id"] == sid), None)
        out.append({"claimId": cid, "ref": c.get("ref"), "signed": _view(signed) if signed else None, "latest": _view(sts[-1]),
                    "signedSeq": int((sigs[-1] if sigs else {}).get("seq") or 0)})
    return out


def set_aside(claim_id: str, by_type: dict[str, list[dict]]) -> list[str]:
    """The assumption rows set aside for a claim: the newest `scope` of each assumption decides."""
    last: dict[str, bool] = {}
    for e in by_type.get("scope", []):
        if e.get("claimId") == claim_id:
            last[e["assumptionId"]] = bool(e.get("out"))
    return [a for a, out in last.items() if out]


def fixed_by(table_: list[dict], *, but: str | None = None) -> dict[str, dict]:
    """{variable: the row} for every variable a signed assumption row fixes; `but` a row left out."""
    out: dict[str, dict] = {}
    for a in table_:
        if a["claimId"] != but and a["signed"]:
            for v in a["signed"].get("vars") or []:
                out[v["name"]] = a
    return out


def sign_refusal(state: dict, claim: dict, st: dict | None) -> str | None:
    """Why a signature on `st` may not stand on the assumptions' side, or None (gates 1 and 2)."""
    rows = state.get("assumptions") or []
    if claim.get("kind") == "assumption":
        if st is None or not is_assumption(st):
            return None
        taken = fixed_by(rows, but=claim["id"])
        clash = [v["name"] for v in st.get("vars") or [] if v["name"] in taken]
        if clash:
            row = taken[clash[0]]
            return (f"{row['ref']} fixes {', '.join(clash)} already: one variable, one signed assumption. Re-formalize "
                    f"{row['ref']} to change what it assumes, or forget it")
        unsigned = [next((a["ref"] for a in rows if a["claimId"] == u), u) for u in st.get("usesRows") or []
                    if not next((a for a in rows if a["claimId"] == u and a["signed"]), None)]
        if unsigned:
            return f"waits for the signature of {', '.join(unsigned)}"
        return None
    if st is None:
        return None
    by_id = {a["claimId"]: a for a in rows}
    waiting, stale = [], []
    for want in st.get("assumptions") or []:
        a = by_id.get(want.get("claimId"))
        if a is not None and a["signed"] and a["signed"]["statementId"] == want.get("statementId"):
            continue
        # under the row's newest statement, not yet signed: the claim waits for it
        if a is not None and a["latest"]["statementId"] == want.get("statementId"):
            waiting.append(a["ref"] or want.get("ref") or want.get("claimId"))
        else:
            stale.append(want.get("ref") or want.get("claimId"))
    if stale:
        return f"this statement is under {', '.join(stale)} as it no longer stands: Re-formalize it"
    if waiting:
        return f"waits for the signature of {', '.join(waiting)}"
    return None


def outdated(st: dict, table_: list[dict], gone: dict[str, str | None], refs: dict[str, str]) -> list[dict]:
    """[{ref, why}] for each assumption a signed statement was put under that is gone or signed anew since."""
    now = {a["claimId"]: a for a in table_}
    out = []
    for a in st.get("assumptions") or []:
        cid = a.get("claimId")
        if cid in gone:
            out.append({"ref": refs.get(cid, "?"), "why": "forgotten since"})
        elif cid in now and (now[cid].get("signed") or {}).get("statementId") not in (None, a.get("statementId")):
            out.append({"ref": refs.get(cid, "?"), "why": "signed anew since"})
    return out


def print_of(claim: dict, signed: str | None, newest: dict, requests: list[dict], again_print) -> str:
    """An assumption row's small print: what it fixes and whether it is signed; it carries no mark but `open`, and is
    never proved."""
    names = ", ".join(v["name"] for v in newest.get("vars") or []) or "nothing new"
    again = again_print()
    if again:
        return f"assumption · {again}"
    if signed and newest.get("id") != signed:
        return f"assumption · version {newest.get('version') or ''} awaits signature · replaces the signed one".replace("  ", " ")
    if signed:
        return f"assumption · fixes {names} · signed · every claim that uses {'them' if ',' in names else 'it'} is under it"
    return f"assumption · fixes {names} · awaits signature"


def drift_line(d: dict | None, *, adds_only: bool = False) -> str:
    """A statement's drift in one line (agents/assumptions.drift): what it assumes beyond the page's assumptions (and
    stronger than which), and what a step does without. `adds_only` for the row's small print, kept after the signature."""
    if not d or not d.get("items"):
        return ""
    adds = [i for i in d["items"] if i.get("what") == "adds"]
    out = [i for i in d["items"] if i.get("what") == "leaves out"]
    parts = []
    for i in adds:
        s = f"assumes `{i['hyp']}` beyond {', '.join(d.get('rows') or [])}"
        if i.get("stronger"):
            s += f" (stronger than {'; '.join(i['stronger'])})"
        parts.append(s)
    if out and not adds_only:
        parts.append("assumes less than " + ", ".join(sorted({i.get('ref') or '?' for i in out})) + ": without "
                     + ", ".join(f"`{i['hyp']}`" for i in out))
    return " · ".join(parts)
