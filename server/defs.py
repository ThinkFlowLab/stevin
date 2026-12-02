"""The page's definitions: definition rows that carry signed Lean (R-155). Pure.

A definition row's Lean is a `statement` event with `definition: true`: `decl` the row's own declarations (one notion:
`def`, `abbrev`, `structure`, `inductive`, `class`, `instance`, `notation`, with the helpers it needs), `decls` the
top-level names it declares, `hashes`, `kinds` and `uses` from the kernel's reading of them (kernel/decls.py), and
`lean` the file they compiled in. It is signed as a statement is; it freezes no challenge and starts no search.

A claim's statement no longer declares anything of its own (gate 2, agents/formaliser.py): its file is the imports, the
signed Lean of every definition row it reaches, then the theorem, inside `namespace Page` (agents/assemble.page_file),
and the statement event lists those rows in `defs`. The gates the server keeps:
1. **one name, one signed row** (`sign_refusal`): a definition row may not be signed with a name another live, signed
   definition row declares. Only definition rows count: an old statement's own `def r` does not block a row `r`;
3. **a signed statement uses signed definitions only** (`sign_refusal`): every row in its `defs` signed with the very
   statement it was assembled from, or on a tutor page read by the Critic (`check` stage `definition`).
Gates 2 and 4 are the Formaliser's, on what a model wrote."""

from __future__ import annotations

from kernel import leanid

VIEW = ("id", "decl", "decls", "hashes", "uses", "kinds", "readback", "version", "proposedWith", "shadows", "tokens", "lean", "t0",
        "offerOf", "why")


def is_definition(st: dict | None) -> bool:
    return bool(st) and st.get("definition") is True


def _view(st: dict) -> dict:
    return {("statementId" if k == "id" else k): st.get(k) for k in VIEW if st.get(k) is not None}


def read_by_critic(cid: str, by_type: dict[str, list[dict]]) -> str | None:
    """On a tutor page a definition row is read by the Critic in place of a signature: the newest statement whose
    newest `definition` reading agrees."""
    readings: dict[str, dict] = {}
    for c in by_type.get("check", []):
        if c.get("claimId") == cid and c.get("stage") == "definition" and isinstance(c.get("statementId"), str):
            readings[c["statementId"]] = c
    sts = [s for s in by_type.get("statement", []) if s.get("claimId") == cid and is_definition(s)
           and (readings.get(s["id"]) or {}).get("agree") is True]
    return sts[-1]["id"] if sts else None


def table(claims: list[dict], by_type: dict[str, list[dict]], accepted_seq: int = 0) -> list[dict]:
    """Every live definition row with Lean: {claimId, ref, name, signed, latest}, `signed` the view of the statement its
    newest signature (or the Critic's reading) names, `latest` of its newest definition statement. `claims` are the
    fold's live rows, so a forgotten row is gone. `before`: while the newest signature was given in a review
    (`inReview`) that no Accept has followed (`accepted_seq`, the seq of the last accepted change), the view its earlier
    signature names: a row formalised again and signed in the review clashes with it until Accept, so that signing
    does not end the change behind Accept's back."""
    out = []
    for c in claims:
        if c.get("kind") != "definition":
            continue
        cid = c["id"]
        sts = [s for s in by_type.get("statement", []) if s.get("claimId") == cid and is_definition(s)]
        if not sts:
            continue
        sigs = [s for s in by_type.get("signature", []) if s.get("claimId") == cid]
        sid = sigs[-1].get("statementId") if sigs else read_by_critic(cid, by_type)
        signed = next((s for s in sts if s["id"] == sid), None)
        before = None
        if sigs and sigs[-1].get("inReview") and int(sigs[-1].get("seq") or 0) > accepted_seq:
            prior = [g for g in sigs[:-1] if not g.get("inReview") or int(g.get("seq") or 0) < accepted_seq]
            before = next((s for s in sts if prior and s["id"] == prior[-1].get("statementId")), None)
        out.append({"claimId": cid, "ref": c.get("ref"), "name": c.get("leanName"), "proposedWith": c.get("proposedWith"),
                    **({"notations": c["notations"]} if c.get("notations") else {}),
                    "signed": _view(signed) if signed else None, "latest": _view(sts[-1]),
                    **({"before": _view(before), "beforeSeq": int(prior[-1].get("seq") or 0)} if before else {}),
                    "signedSeq": int((sigs[-1] if sigs else {}).get("seq") or 0),
                    **({"readByCritic": True} if signed and not sigs else {})})
    return out


def signed_names(defs: list[dict], *, but: str | None = None) -> dict[str, dict]:
    """{name: the row} for every name a signed definition row declares; `but` a row left out."""
    out: dict[str, dict] = {}
    for d in defs:
        if d["claimId"] != but and d["signed"]:
            for n in d["signed"].get("decls") or []:
                out[n] = d
    return out


def _version(statements: dict[str, dict], statement_id: str):
    return (statements.get(statement_id) or {}).get("version", "newer")


def sign_refusal(state: dict, ev: dict, statements: dict[str, dict]) -> str | None:
    """Why a signature may not stand, or None (gates 1 and 3). `state` is the folded page before the signature,
    `statements` the page's statement events by id."""
    if ev.get("type") != "signature":
        return None
    claim = next((c for c in state.get("claims") or [] if c.get("id") == ev.get("claimId")), None)
    if claim is None:
        return None
    st = statements.get(ev.get("statementId") or "")
    if st is not None and st.get("claimId") != claim["id"]:
        return "a signature names a statement of its own row"
    if st is not None and claim.get("statementId") and st["id"] != claim["statementId"] and st["id"] != claim.get("signedStatementId"):
        # what is signed is what was read (invariant 9): a stale tab signing v1 after v2 would make the row fall back and
        # a `proved` on v2 disappear
        return f"this row was stated again (version {_version(statements, claim['statementId'])}): read the new statement and sign that"
    defs = state.get("definitions") or []
    from server import assumptions as page_assumptions      # an assumption row, or a statement under assumptions
    if claim.get("kind") == "assumption":
        return page_assumptions.sign_refusal(state, claim, st)
    if claim.get("kind") == "definition":
        if st is None or not is_definition(st):
            return None
        taken = signed_names(defs, but=claim["id"])
        clash = [n for n in st.get("decls") or [] if n in taken]
        if clash and not pending_row(state, claim["id"]):
            row = taken[clash[0]]
            return (f"{row['ref']} already defines {', '.join(clash)}: one name, one signed definition. Use {row['ref']}, or give "
                    f"this notion a new name")
        return None
    if st is None:
        return None
    by_id = {d["claimId"]: d for d in defs}
    unsigned = []
    for want in st.get("defs") or []:
        d = by_id.get(want.get("claimId"))
        if d is None:
            unsigned.append(want.get("ref") or want.get("claimId"))
        elif not d["signed"] or d["signed"]["statementId"] != want.get("statementId"):
            unsigned.append(d["ref"])
    if unsigned:
        return f"waits for the signature of {', '.join(unsigned)}: a statement is signed only on signed definitions"
    why = page_assumptions.sign_refusal(state, claim, st)
    if why:
        return why
    from server.review import offer_state      # an offer: this statement stands on a definition not yet the page's
    waiting = [o for o in st.get("offers") or [] if offer_state(o, st["id"], defs) != "accepted"]
    if waiting:
        o = waiting[0]
        return (f"this statement uses the proposed change of {o['replaces'].get('ref')} `{o['name']}`: review it (Review this "
                f"change), or Re-formalize it on {o['replaces'].get('ref')} as it stands")
    return None


def pending_row(state: dict, claim_id: str) -> bool:
    """A row of the pending change, which may be signed with a taken name, since the clash is the point."""
    p = state.get("pending") or {}
    return any(c.get("claimId") == claim_id for c in p.get("clashes") or [])


def uses_of(defs: list[dict]) -> dict[str, list[str]]:
    """{name: the page names its declaration uses} over the signed definitions (the latest where none is signed). A
    definition statement's `uses` is per declared name (kernel/decls.py)."""
    by_name: dict[str, list[str]] = {}
    for d in defs:
        v = d["signed"] or d["latest"]
        u = v.get("uses") or {}
        for n in v.get("decls") or []:
            by_name[n] = list(u.get(n) or []) if isinstance(u, dict) else list(u)
    return by_name


def reach_of(defs: list[dict], names: list[str]) -> list[str]:
    """Every name the given names reach through the definitions' `uses`, transitively, the names included."""
    by_name = uses_of(defs)
    seen, todo = set(names), list(names)
    while todo:
        for u in by_name.get(todo.pop(), []):
            if u not in seen:
                seen.add(u)
                todo.append(u)
    return sorted(seen)


def told(defs: list[dict]) -> list[dict]:
    """The signed definitions as every job on the page is told them: ref, names, Lean, read-back."""
    out = []
    for d in defs:
        v = d["signed"]
        if v:
            out.append({"ref": d["ref"], "names": v.get("decls") or [], "lean": (v.get("decl") or "").strip(),
                        "readback": (v.get("readback") or "").strip(),
                        "hides": [n for n in v.get("shadows") or []], "tokens": [n for n in v.get("tokens") or []]})
    return out


def valid_names(names: object) -> bool:
    return isinstance(names, list) and all(leanid.valid(n) for n in names)
