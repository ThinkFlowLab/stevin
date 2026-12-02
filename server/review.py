"""A change of signed meaning: the clash, the pending page and its review (R-160 to R-162,
doc/spec/3-statements/page-history-and-review.md). Pure.

- **The clash.** A definition row's newest Lean declares a name a signed definition declares (another row's, or its own
  signed Lean on Re-formalize) with another elaborated term. Only a definition clashes: prose never does, and a claim's
  Re-formalize stays as it was (its new statement beside the signed one). The same term is no clash but a duplicate.
- **The page is pending** while a clash stands. It stays editable; Prove, Formalise and Re-formalize hold on every row
  that reaches a clashing name (`reach`), and a statement of such a row is not signed on the page: it joins the change.
  Several clashes make one change. It ends by Accept, by a reset to an earlier commit, or by forgetting every clashing row.
- **The commit at the first clash** is the server's, fixing the log before the clashing row's Formalise request, so the
  change is reviewed against a fixed state.
- **The review** (`review` events: open, cancel, accept) is a screen the mathematician opens with Revise and leaves with
  Cancel (back to the pending page, the change kept) or Accept. While it is open the page itself is read-only for them.
- **An offer**: a claim's statement may carry `offers`, replacements
  of signed definitions the statement stage proposed with a reason. It is no clash and holds nothing; the
  mathematician's tap (`review` action `offer`) writes the offered Lean on the replaced row itself, which is then a
  clash like a Re-formalize of that row, and opens the review.
- **Equivalence** (`equivalence` events, the agents'): what the review found of each changed definition against the
  signed one: the same term, equal by `rfl`, proved equal or equivalent (a certificate), not equivalent, or unknown."""

from __future__ import annotations

from kernel import decls as kdecls
from server import defs as page_defs

HELD_VERBS = ("prove", "formalise", "reformalise", "formalise plan")
TIERS = ("same", "rfl", "proved", "not equivalent", "unknown", "failed", "running")
ACTIONS = ("open", "cancel", "accept", "offer")


def validate(ev: dict) -> str | None:
    t = ev.get("type")
    if t == "review":
        if ev.get("action") not in ACTIONS:
            return f"a review's action is one of {ACTIONS}"
        if ev["action"] == "offer" and not (isinstance(ev.get("claimId"), str) and isinstance(ev.get("statementId"), str)
                                            and isinstance(ev.get("offer"), int) and not isinstance(ev.get("offer"), bool)):
            return "a review of an offer names the claim, its statement and the offer's number"
    elif t == "equivalence":
        if not (isinstance(ev.get("claimId"), str) and isinstance(ev.get("old"), str) and isinstance(ev.get("new"), str)):
            return "an equivalence names the definition row and its old and new statements"
        if ev.get("tier") not in TIERS:
            return f"an equivalence's tier is one of {TIERS}"
    return None


def _differ(a: dict, b: dict, name: str) -> bool:
    """Whether two definition views give `name` another term: by the kernel's hashes when one toolchain made both, else by
    their Lean up to layout."""
    ha, hb = (a.get("hashes") or {}).get(name), (b.get("hashes") or {}).get(name)
    if kdecls.comparable(ha, hb):
        return ha != hb
    return " ".join((a.get("decl") or "").split()) != " ".join((b.get("decl") or "").split())


def clashes(definitions: list[dict]) -> list[dict]:
    """Every clash on the page: [{claimId, ref, name, statementId, signedClaimId, signedRef, signedStatementId}]. A name
    two rows sign (the new one signed in a review, before Accept retires the old) belongs to the one signed first."""
    base = lambda d: d.get("before") or d["signed"]        # noqa: E731  (signed in a review not accepted yet: its earlier Lean)
    taken: dict[str, dict] = {}
    for d in sorted((d for d in definitions if d["signed"]), key=lambda d: d.get("beforeSeq") or d.get("signedSeq") or 0):
        for n in base(d).get("decls") or []:
            taken.setdefault(n, d)
    out = []
    for d in definitions:
        v = d["latest"]
        for n in v.get("decls") or []:
            other = taken.get(n)
            if other is None:
                continue
            if other["claimId"] == d["claimId"]:
                # its own signed Lean, written again otherwise (Re-formalize on a signed definition)
                if base(d)["statementId"] == v["statementId"] or not _differ(v, base(d), n):
                    continue
            elif not _differ(v, base(other), n):
                continue                    # the same term under the same name: a duplicate, no clash
            out.append({"claimId": d["claimId"], "ref": d.get("ref"), "name": n, "statementId": v["statementId"],
                        "signedClaimId": other["claimId"], "signedRef": other.get("ref"),
                        "signedStatementId": base(other)["statementId"]})
    return out


def reach(claims: list[dict], definitions: list[dict], by_type: dict[str, list[dict]], cs: list[dict]) -> list[str]:
    """The rows a change reaches: every statement whose file holds a changed row's section (its `defs` name the
    row: that covers a `notation` or an `open`, which no constant walk sees), or whose theorem reaches a clashing name
    (`reach`); every definition row whose Lean uses one, transitively. The clashing rows themselves are not counted."""
    names = sorted({c["name"] for c in cs})
    rows = {c["claimId"] for c in cs}
    olds = {c["signedClaimId"] for c in cs}
    far = set(page_defs.reach_of(definitions, names))
    out = []
    for c in claims:
        if c["id"] in rows:
            continue
        sts = [s for s in by_type.get("statement", []) if s.get("claimId") == c["id"] and not s.get("equivalence")]
        if not sts:
            continue
        st = sts[-1]
        if st.get("definition"):
            uses = st.get("uses") or {}
            used = {u for v in uses.values() for u in v} if isinstance(uses, dict) else set(uses)
            if used & far and not set(st.get("decls") or []) & set(names):
                out.append(c["id"])
            continue
        if {d.get("claimId") for d in st.get("defs") or []} & (olds - rows) or set(st.get("reach") or []) & set(names):
            out.append(c["id"])
    return out


def first_clash_seq(cs: list[dict], by_type: dict[str, list[dict]]) -> int:
    """The seq of the event that made the change's first clash: a clash stands from the later of its new statement and the
    signature of the definition it clashes with, whichever came last (a clashing definition may be written before the
    one it clashes with is signed)."""
    seq = {e["id"]: int(e.get("seq") or 0) for e in by_type.get("statement", []) if e.get("id")}
    sigs = by_type.get("signature", [])
    out = []
    for c in cs:
        signed = max((int(s.get("seq") or 0) for s in sigs if s.get("claimId") == c["signedClaimId"]
                      and s.get("statementId") == c["signedStatementId"]), default=0)
        out.append(max(seq.get(c["statementId"], 0), signed))
    return min(out, default=0)


def fold(events: list[dict], claims: list[dict], definitions: list[dict], by_type: dict[str, list[dict]]) -> dict | None:
    """The pending change of this working copy, or None: {clashes, names, reach, commitId, born, review, equivalences}."""
    cs = clashes(definitions)
    if not cs:
        return None
    names = sorted({c["name"] for c in cs})
    rows = {c["claimId"] for c in cs}
    born = first_clash_seq(cs, by_type)
    # the change's own commit: one written after its first clash (an earlier change's stays in the history, not here)
    autos = [e for e in events if e.get("type") == "commit" and e.get("auto") and e.get("clash") and int(e.get("seq") or 0) > born]
    reviews = [e for e in events if e.get("type") == "review"]
    open_ = bool(reviews) and reviews[-1].get("action") == "open" and int(reviews[-1].get("seq") or 0) > born
    eq = [{k: e.get(k) for k in ("id", "claimId", "old", "new", "tier", "proposition", "how", "certificateId", "seconds", "ts")}
          for e in by_type.get("equivalence", []) if e.get("claimId") in rows]
    return {"clashes": cs, "names": names, "reach": reach(claims, definitions, by_type, cs),
            "commitId": autos[-1]["id"] if autos else None, "born": born, "review": open_, "equivalences": eq,
            **({"reviewId": reviews[-1]["id"]} if open_ else {})}


def held(pending: dict | None, ev: dict) -> str | None:
    """Why a tap is held while a change is pending: Prove, Formalise and Re-formalize on a row that reaches a
    clashing name; a signature there outside the review (it joins the change); a signature of a clashing row outside it."""
    if not pending:
        return None
    names = ", ".join(f"`{n}`" for n in pending["names"])
    cid = ev.get("claimId")
    # in an open review the rows reached are stated again against the new definitions (by the review job, or a
    # Re-formalize the mathematician or the Chair starts); only Prove stays held
    verbs = ("prove",) if pending.get("review") else HELD_VERBS
    if ev.get("type") == "request" and not ev.get("stop") and ev.get("verb") in verbs and cid in pending["reach"]:
        return f"held: a change of {names} is pending, and this row uses it; Revise reviews it"
    if ev.get("type") == "signature" and not pending["review"]:
        if cid in pending["reach"]:
            return f"this statement uses {names}, whose change is pending: it joins the change, and is signed in its review (Revise)"
        if cid in {c["claimId"] for c in pending["clashes"]}:
            return f"this definition changes {names}: it is signed in the review of the change (Revise)"
    return None


def forget_refusal(state: dict, ev: dict) -> str | None:
    """Forgetting a signed definition that other live, signed rows use is refused."""
    if ev.get("type") != "forget" or not ev.get("claimId"):
        return None
    d = next((d for d in state.get("definitions") or [] if d["claimId"] == ev["claimId"] and d["signed"]), None)
    if d is None:
        return None
    mine = set(d["signed"].get("decls") or [])
    users = []
    for c in state.get("claims") or []:
        if c["id"] == d["claimId"] or not c.get("signedStatementId"):
            continue
        st = (c.get("record") or {}).get("statement") or {}
        uses = set(st.get("reach") or []) | {u for v in (st.get("uses") or {}).values() for u in v} if isinstance(st.get("uses"), dict) else set(st.get("reach") or [])
        if any(x.get("claimId") == d["claimId"] for x in st.get("defs") or []) or uses & mine:
            users.append(c.get("ref") or c["id"])
    if not users:
        return None
    return (f"{d.get('ref')} is used by {', '.join(users)}: change it by a new definition, or forget those rows first")


CARRY_TIERS = ("same", "rfl", "proved")


def accept_events(state: dict, events: list[dict], *, branch: str = "main", author: str = "mathematician") -> list[dict]:
    """What Accept writes, never waiting on an agent:
    - each signed definition a clashing row replaces is retired: forgotten with `replacedBy`, kept in the commit;
    - each reached row whose statement the review wrote again, signed before, carries its signature over when the kernel
      showed every changed definition it reaches the same, equal by `rfl`, or proved equal (`carried`); the old proof is
      then certified again against the new challenge, a fresh certificate (the review's job, or the driver after);
    - a commit of the result, untagged."""
    import time as _time
    pending = state.get("pending")
    if not pending:
        return []
    now = int(_time.time() * 1000)
    stamp = lambda p: f"{p}-{now}-{len(out)}"              # noqa: E731
    out: list[dict] = []
    defs = {d["claimId"]: d for d in state.get("definitions") or []}
    clash_by_name = {}
    for c in pending["clashes"]:
        clash_by_name.setdefault(c["name"], c)
    equal = {}
    for e in pending.get("equivalences") or []:
        equal[(e["old"], e["new"])] = e["tier"]
    ok_names = {n for n, c in clash_by_name.items()
                if equal.get((c["signedStatementId"], c["statementId"])) in CARRY_TIERS
                and ((defs.get(c["claimId"]) or {}).get("signed") or {}).get("statementId") == c["statementId"]}
    for c in {c["signedClaimId"]: c for c in pending["clashes"] if c["signedClaimId"] != c["claimId"]}.values():
        out.append({"type": "forget", "id": stamp("f"), "author": "server", "claimId": c["signedClaimId"], "replacedBy": c["claimId"],
                    "why": f"replaced by {c['ref']} in an accepted change"})
    autos = [e for e in events if e.get("type") == "commit" and e.get("id") == pending.get("commitId")]
    since = int(autos[-1]["upTo"]) if autos else 0
    sigs = [e for e in events if e.get("type") == "signature"]
    sts = {e["id"]: e for e in events if e.get("type") == "statement"}
    for c in state.get("claims") or []:
        if c["id"] not in pending["reach"]:
            continue
        old_sid = next((s.get("statementId") for s in reversed(sigs) if s.get("claimId") == c["id"] and int(s.get("seq") or 0) <= since), None)
        new = c.get("statementId")
        if not old_sid or not new or new == old_sid or c.get("signedStatementId") == new:
            continue
        st = sts.get(new) or {}
        reached = set(st.get("reach") or []) | ({u for v in (st.get("uses") or {}).values() for u in v} if isinstance(st.get("uses"), dict) else set())
        changed = reached & set(clash_by_name) or set(clash_by_name)
        if changed and changed <= ok_names:
            out.append({"type": "signature", "id": stamp("sg"), "author": "server", "claimId": c["id"], "statementId": new,
                        "signer": "carried", "carried": old_sid,
                        "why": "the kernel showed every definition it uses that changed " + ", ".join(sorted(
                            f"{n} {equal.get((clash_by_name[n]['signedStatementId'], clash_by_name[n]['statementId']))}" for n in changed))})
    names = ", ".join(f"`{n}`" for n in pending["names"])
    out.append({"type": "commit", "id": stamp("k"), "author": "server", "upTo": max((int(e.get("seq") or 0) for e in events), default=0),
                "auto": True, "accepted": True, "by": author, "reason": f"accepted the change of {names}", **({"branch": branch} if branch != "main" else {})})
    return out


def offer_state(offer: dict, statement_id: str, definitions: list[dict]) -> str:
    """Where an offered replacement stands: "offered", "in review" (its Lean is on the replaced row, the
    change pending), "accepted" (the row's signed Lean is it), or "outdated" (the row was signed otherwise since)."""
    d = next((d for d in definitions if d["claimId"] == (offer.get("replaces") or {}).get("claimId")), None)
    if d is None:
        return "outdated"
    signed, latest = d.get("signed") or {}, d.get("latest") or {}
    if (signed.get("offerOf") or {}).get("statementId") == statement_id:
        return "accepted"
    if (latest.get("offerOf") or {}).get("statementId") == statement_id:
        return "in review"
    # an offer on a row not signed yet replaces its newest Lean
    if (signed or latest).get("statementId") != (offer.get("replaces") or {}).get("statementId"):
        return "outdated"
    return "offered"


def offer_events(state: dict, statements: dict[str, dict], ev: dict) -> list[dict] | str:
    """What the mathematician's tap on Review this change writes, or why it may not: the offered Lean as a
    definition statement on the replaced row, by the server (a Re-formalize of that row in all but who wrote it; the
    fold then reads a clash with its signed Lean, and after_append commits the page before it); then the review opened,
    as Revise does."""
    st = statements.get(ev["statementId"])
    if st is None or st.get("claimId") != ev["claimId"]:
        return "no such statement on that row"
    offers = st.get("offers") or []
    if not 0 <= ev["offer"] < len(offers):
        return "no such offer on that statement"
    o = offers[ev["offer"]]
    where = offer_state(o, st["id"], state.get("definitions") or [])
    if where != "offered":
        return f"that offer is {where}"
    d = next(d for d in state.get("definitions") or [] if d["claimId"] == o["replaces"]["claimId"])
    old = statements.get((d.get("signed") or {}).get("statementId") or "") or {}
    version = max(int(x.get("version") or 0) for x in statements.values() if x.get("claimId") == d["claimId"]) + 1
    import time as _time
    now = int(_time.time() * 1000)
    name = f"{str(old.get('name') or 'DOffer')}O{version}"
    lean = "import Mathlib\n\nnamespace Page\n\n" + o["decl"].strip() + "\n\nend Page\n"
    defin = {"type": "statement", "id": f"st-{now}-offer", "claimId": d["claimId"], "author": "server", "version": version,
             "name": name, "theorem": "", "definition": True, "decl": o["decl"], "decls": list(o.get("decls") or [o["name"]]),
             "hashes": dict(o.get("hashes") or {}), "uses": dict(o.get("uses") or {}), "kinds": dict(o.get("kinds") or {}),
             "shadows": list(o.get("shadows") or []), "tokens": list(o.get("tokens") or []), "lean": lean,
             "readback": o.get("readback") or "", "why": o.get("why"),
             "offerOf": {"claimId": st["claimId"], "statementId": st["id"], "offer": ev["offer"]}}
    if not d.get("signed"):                     # nothing signed to change: the row simply has this Lean now, to be signed
        return [defin]
    return [defin, {"type": "review", "id": f"rv-{now}-offer", "action": "open", "author": ev.get("author") or "mathematician"}]


def rivals(pending: dict | None) -> dict[str, list[str]]:
    """{name: refs} for a name two rows of the change define anew: Accept would retire the signed row in favour of
    whichever, so it waits until one is forgotten."""
    by: dict[str, dict[str, str]] = {}
    for c in (pending or {}).get("clashes") or []:
        by.setdefault(c["name"], {})[c["claimId"]] = c.get("ref") or c["claimId"]
    return {n: sorted(r.values()) for n, r in by.items() if len(r) > 1}


def unsigned(pending: dict | None, definitions: list[dict]) -> list[str]:
    """The new definitions of the change not signed yet, by ref: Accept signs nothing (a signature is the mathematician's),
    so a row formalised again would keep its old signed Lean and the change would stand after Accept."""
    signed = {d["claimId"]: (d.get("signed") or {}).get("statementId") for d in definitions}
    out = []
    for c in (pending or {}).get("clashes") or []:
        r = c.get("ref") or c["claimId"]
        if signed.get(c["claimId"]) != c["statementId"] and r not in out:
            out.append(r)
    return out


def accept_refusal(pending: dict | None, definitions: list[dict] | None = None) -> str | None:
    """Accept is refused while one name has two new definitions in the change, or while a new definition is not signed;
    the refusal says what to do."""
    two = rivals(pending)
    if two:
        return "; ".join(f"`{n}` has {len(r)} new definitions in this change ({', '.join(r)})" for n, r in two.items()) + (
            ": forget the one you do not want first (the bin on its row works in the review)")
    if definitions is not None and (left := unsigned(pending, definitions)):
        return f"sign the new definition{'s' if len(left) > 1 else ''} first ({', '.join(left)}): Accept signs nothing"
    return None


TIER_WORDS = {"same": "the same term", "rfl": "equal by rfl (checked by the kernel)", "proved": "proved equivalent",
              "not equivalent": "not equivalent, by the Critic", "unknown": "not shown equal or different",
              "failed": "the comparison failed (this proves nothing either way)", "running": "being compared"}


def brief(state: dict, events: list[dict]) -> str:
    """The pending change as code reads it, for the Chair (reading the fold itself, it can miss two rows defining one
    name): each name with its signed
    row and its new definitions, each comparison, the rows reached and the definition rows their statements use, what
    blocks Accept, and what Accept would do now."""
    p = state.get("pending")
    if not p:
        return ""
    claims = {c["id"]: c for c in state.get("claims") or []}
    ref = lambda cid: (claims.get(cid) or {}).get("ref") or cid      # noqa: E731
    lines = [f"A change of signed definitions is pending; its review is {'open' if p.get('review') else 'not open (Revise opens it)'}."]
    eqs = {(e["claimId"], e["new"]): e for e in p.get("equivalences") or []}
    for n in p["names"]:
        cs = [c for c in p["clashes"] if c["name"] == n]
        lines.append(f"- `{n}`: signed in {cs[0]['signedRef']}; new definition{'s' if len(cs) > 1 else ''}: " + "; ".join(
            f"{c['ref']} ({'its own Re-formalize' if c['claimId'] == c['signedClaimId'] else 'another row'}"
            f"{', signed in the review' if ((claims.get(c['claimId']) or {}).get('record') or {}).get('definition', {}).get('signed', {}) and (claims[c['claimId']]['record']['definition']['signed'] or {}).get('statementId') == c['statementId'] else ', not signed yet'}"
            f"; compared: {TIER_WORDS.get((eqs.get((c['claimId'], c['statementId'])) or {}).get('tier'), 'not yet')})" for c in cs))
    news = {c["claimId"] for c in p["clashes"]}
    lines.append("Rows reached, with the definition rows their current statements use:")
    for rid in p["reach"]:
        c = claims.get(rid)
        if not c:
            continue
        st = (c.get("record") or {}).get("statement") or {}
        used = [ref(d["claimId"]) if d["claimId"] in claims else f"{d.get('ref') or 'a row'} (forgotten: formalise it again)"
                for d in st.get("defs") or [] if d.get("claimId")]
        lines.append(f"- {ref(rid)}: {', '.join(used) or 'none listed'}"
                     + (" · signed" if c.get("signedStatementId") and c.get("signedStatementId") == c.get("statementId") else " · not signed"))
    two = accept_refusal(p, state.get("definitions") or [])
    if two:
        lines.append(f"Accept is refused now: {two}." + (" Rows whose statement uses the one forgotten must be formalised again."
                                                          if rivals(p) else ""))
    out = accept_events(state, events)
    gone = [f"{ref(e['claimId'])} retired, replaced by {ref(e['replacedBy'])}" for e in out if e["type"] == "forget"]
    carried = [ref(e["claimId"]) for e in out if e["type"] == "signature"]
    signed_before = [ref(r) for r in p["reach"] if (claims.get(r) or {}).get("signedStatementId")]
    lines.append("Accept would now: " + ("; ".join(gone) or "retire nothing") + "; carry the signature of "
                 + (", ".join(carried) or "no row") + (f"; leave unsigned, to be read and signed again: {', '.join(x for x in signed_before if x not in carried)}"
                                                      if [x for x in signed_before if x not in carried] else "") + ".")
    lines.append("Give the mathematician one clear next step from this, and say which row to forget when a name has two.")
    return "\n".join(lines)

