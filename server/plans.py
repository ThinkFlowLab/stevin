"""A row's plan, from the fold (doc/spec/4-proof/proof-plans.md). Pure.

A row may have several answers of the Genius (modes `answer` and `ideas`; an `attack` or a stuck search's `plan` reply is
never the plan). Every one is kept and one is **selected**: the newest, until the mathematician selects another by a
`select` event; an answer that arrives after a selection is selected again. The selected answer is
the row's plan:
- its claim steps that were adopted (a live row with that reply id and a step's item) are the **conditions** of the row:
  Prove on it waits for their signatures, and its proof is conditional on them;
- its claim and definition steps not adopted, or adopted and forgotten, are its **hidden steps**, stated and searched by
  the driver when Prove starts the tree (`subgoal` events), never rows;
- a row adopted from `further`, an example step, or a step of another answer is an ordinary row and blocks nothing.

A `select` event: {claimId, replyId}, the mathematician's tap on the drop-down of answers in the row's detail."""

from __future__ import annotations

import re

from agents import page_lean

PLAN_MODES = ("answer", "ideas")
STEP_REF = re.compile(r"^(?P<row>c[1-9][0-9]*)\.(?P<n>[1-9][0-9]*)$")      # c1.3: step 3 of c1's selected answer
PLAN_KINDS = ("claim", "definition")


def validate(ev: dict) -> str | None:
    if ev.get("type") != "select":
        return None
    if not (isinstance(ev.get("claimId"), str) and isinstance(ev.get("replyId"), str)):
        return "select names the row (claimId) and the answer selected on it (replyId)"
    return None


def answers_of(replies: list[dict]) -> list[dict]:
    """The replies of a row that may be its plan, in the order they were written."""
    return [r for r in replies if r.get("mode") in PLAN_MODES]


def selected(answers: list[dict], selects: list[dict]) -> str | None:
    """The id of the selected answer: the newest select naming one of them, unless an answer came after it."""
    if not answers:
        return None
    ids = {a["id"] for a in answers}
    newest = answers[-1]
    pick = next((s for s in reversed(selects) if s.get("replyId") in ids), None)
    if pick is not None and _seq(pick) > _seq(newest):
        return pick["replyId"]
    return newest["id"]


def _seq(e: dict) -> int:
    return int(e.get("seq") or 0)


def item_number(item: str) -> int:
    return int(item[1:]) if item and item[0] == "s" and item[1:].isdigit() else 10 ** 6


def plan_view(row: dict, reply: dict | None, claims: list[dict]) -> dict | None:
    """{replyId, conditions, hidden, waits} of a row whose selected answer is `reply` (steps as the reply has them):
    `conditions` [{claimId, ref, item, signed, stated}] the adopted claim steps, live; `hidden` [{item, kind, title}] the
    claim and definition steps not adopted; `waits` the refs Prove waits for: the row itself when its newest statement is
    not signed, and each condition not signed on its newest statement. None without a selected answer."""
    if reply is None:
        return None
    adopted = {c.get("item"): c for c in claims if c.get("replyId") == reply["id"] and str(c.get("item") or "").startswith("s")}
    conditions, hidden = [], []
    for n, st in enumerate(reply.get("steps") or [], 1):
        item, kind = f"s{n}", st.get("kind")
        if kind not in PLAN_KINDS:
            continue
        c = adopted.get(item)
        if c is None:
            hidden.append({"item": item, "kind": kind, **({"title": st["title"]} if st.get("title") else {}),
                           **({"hard": True} if st.get("hard") else {})})
        elif kind == "claim":
            conditions.append({"claimId": c["id"], "ref": c.get("ref"), "item": item,
                               "stated": bool(c.get("statementId")),
                               "signed": bool(c.get("signedStatementId")) and c.get("signedStatementId") == c.get("statementId")})
    waits = []
    if row.get("statementId") and row.get("signedStatementId") != row.get("statementId"):
        waits.append(row.get("ref") or row["id"])
    waits += [x["ref"] or x["claimId"] for x in conditions
              if not x["signed"] and not ({"proved", "refuted"} & set(next((c.get("marks") or [] for c in claims if c["id"] == x["claimId"]), [])))]
    return {"replyId": reply["id"], "conditions": conditions, "hidden": hidden, "waits": waits}


def parent_of(claim: dict, replies_by_id: dict[str, dict]) -> str | None:
    """The row whose answer a row was adopted from, when that answer may be a plan."""
    r = replies_by_id.get(claim.get("replyId") or "")
    return r.get("claimId") if r and r.get("mode") in PLAN_MODES else None


def is_step_ref(text) -> bool:
    return isinstance(text, str) and STEP_REF.match(text.strip()) is not None


def bind_note_steps(state: dict, ev: dict) -> dict:
    """A note whose `about` names a step of an answer (`c1.3`): bound by the server to the answer
    selected on c1 when the note is written, as {ref, claimId, replyId, item} in `steps`; its `about` names the row
    (c1), so the row's jobs see it too. A step ref with no such row or step is dropped from `about`."""
    about = ev.get("about")
    if ev.get("type") != "claim" or ev.get("kind") != "note" or not isinstance(about, list) or not any(is_step_ref(a) for a in about):
        return ev
    by_ref = {c.get("ref"): c for c in state.get("claims") or []}
    rows, steps = [], []
    for a in about:
        m = STEP_REF.match(a.strip()) if isinstance(a, str) else None
        if not m:
            rows.append(a)
            continue
        row = by_ref.get(m["row"])
        rec = (row or {}).get("record") or {}
        view = next((v for v in rec.get("answers") or [] if v.get("id") == rec.get("selected")), None)
        n = int(m["n"])
        if not view or n > len(view.get("steps") or []):
            continue
        steps.append({"ref": a.strip(), "claimId": row["id"], "replyId": view["id"], "item": f"s{n}"})
        if m["row"] not in rows:
            rows.append(m["row"])
    return {**ev, "about": rows, **({"steps": steps} if steps else {})}


# ---- the tree of hidden steps (doc/spec/4-proof/hidden-step-trees.md, agents/tree.py) ----

NODE_STATES = ("stated", "attacking", "restating", "searching", "closed", "planning", "planned", "open", "false", "dead",
               "superseded", "residue", "unused", "stopped")
NODE_ORIGINS = ("answer", "planner")
NODE_KEYS = ("node", "parentNode", "level", "item", "replyId", "statementId", "title", "theorem", "lean", "origin", "state",
             "why", "counterexample", "ownDefs", "restated", "seconds", "cost", "t0", "residue", "fault", "drift", "uses", "sameAs",
             "sameRef", "gives", "readback", "skipped", "rowCheck", "sheet",
             # the Prove forecast (doc/spec/4-proof/forecast.md): the round a search is in, the node's cost class
             # when it ends, and its Mathlib coverage as looked up when it was stated
             "round", "costClass", "coverage")


def validate_subgoal(ev: dict) -> str | None:
    """A node of the tree under a row (`subgoal`, written by the driver, a new event at every change of its state). It
    carries no mark (invariant 1): a node compiles, it is never `proved`; only the row's assembled proof is."""
    if ev.get("type") != "subgoal":
        return None
    if not (isinstance(ev.get("claimId"), str) and isinstance(ev.get("node"), str)):
        return "a subgoal names its row (claimId) and its node"
    if ev.get("state") not in NODE_STATES:
        return f"a subgoal's state is one of {NODE_STATES}"
    if not (isinstance(ev.get("level"), int) and 1 <= ev["level"] <= 4):
        return "a subgoal's level is 1 to 3 under its row (4: a residue's own tree is a row of its own)"
    if ev.get("origin") not in NODE_ORIGINS:
        return f"a subgoal's origin is {' or '.join(NODE_ORIGINS)}"
    if ev.get("parentNode") is not None and not isinstance(ev["parentNode"], str):
        return "a subgoal's parentNode names the node above it"
    return None


def tree_view(events: list[dict], node_events: list[dict]) -> dict | None:
    """A row's tree, as its detail shows it: the newest state of every node, in the order the nodes were made, each with
    its last search's turn, the file a tap shows, and its seconds and cost; the solution stays in the log."""
    if not events:
        return None
    latest: dict[str, dict] = {}
    first: dict[str, int] = {}
    began: dict[str, int] = {}
    for e in events:
        latest[e["node"]] = e
        first.setdefault(e["node"], _seq(e))
        began.setdefault(e["node"], int(e.get("t0") or 0))
    searches: dict[str, dict] = {}
    tolds: dict[str, dict] = {}
    for e in node_events:
        if e.get("type") == "search":
            searches[e["node"]] = e
        elif e.get("type") == "told":       # the node's own job record: what it was told, its calls and cost
            tolds[e["node"]] = e
    nodes = []
    for nid in sorted(latest, key=lambda n: first[n]):
        e = latest[nid]
        v = {k: e[k] for k in NODE_KEYS if e.get(k) is not None}
        if isinstance(v.get("readback"), str) and len(v["readback"]) > 3000:
            v["readback"] = v["readback"][:3000] + " … [cut: the whole read-back is in the page's log]"
        if isinstance(v.get("lean"), str) and len(v["lean"]) > 4000:
            v["lean"] = v["lean"][:4000] + "\n… [cut: the whole Lean is in the page's log]"
        if nid in tolds:
            td = tolds[nid]
            v["told"] = {"id": td["id"], "calls": td.get("calls"), "cost": td.get("cost"), "seconds": td.get("seconds")}
        if began[nid] and e.get("t0"):
            v["seconds"] = round((int(e["t0"]) - began[nid]) / 1000, 1)
        s = searches.get(nid)
        if s:
            v.update(turn=s.get("turn"), maxTurns=s.get("maxTurns"), **({"file": s["file"]} if s.get("file") else {}),
                     **({"cost": s["cost"]} if s.get("cost") is not None and "cost" not in v else {}),
                     **({"lastMessage": str(s.get("lastMessage") or "")[:200]} if s.get("lastMessage") else {}))
        nodes.append(v)
    last = events[-1]
    # the answer the tree follows: its newest step's (the small print must not count the steps of an answer left behind
    # as unfinished); a node of another answer, or below one, is marked not followed and counted nowhere
    by_id = {n["node"]: n for n in nodes}

    def answer_of(n: dict) -> str | None:
        seen = set()
        while n and not n.get("replyId") and n.get("parentNode") and n["node"] not in seen:
            seen.add(n["node"])
            n = by_id.get(n["parentNode"])
        return (n or {}).get("replyId")
    tops = [n for n in nodes if n.get("replyId")]
    current = max(tops, key=lambda n: (began[n["node"]], first[n["node"]]))["replyId"] if tops else None
    for n in nodes:
        a = answer_of(n)
        if current and a and a != current:
            n["followed"] = False
    running = any(n["state"] in ("stated", "attacking", "restating", "searching", "planning") for n in nodes if n.get("followed", True))
    return {"statementId": last.get("statementId"), "replyId": current, "nodes": nodes, "running": running}


def followed(nodes: list[dict]) -> list[dict]:
    """The nodes of the answer the tree follows (`tree_view`)."""
    return [n for n in nodes if n.get("followed", True)]


LIVE_STATES = ("stated", "attacking", "restating", "searching", "planning")     # agents/tree.LIVE


def node_fault(n: dict) -> dict | None:
    """The failure that left a node open, as {cls, text, ...}, or None."""
    f = n.get("fault")
    return f if n.get("state") == "open" and isinstance(f, dict) and f.get("text") else None


def unfinished(n: dict) -> bool:
    """A node Prove runs again: at work when a restart or a Stop cut it, or left open by a failure it can recover from
    (such as the planner's model not answering)."""
    if n.get("state") in LIVE_STATES or (n.get("state") == "open" and str(n.get("why") or "").startswith("stopped")):
        return True
    f = node_fault(n)
    return bool(f) and not n.get("skipped")




def tree_fault(tree: dict | None, since: int = 0) -> dict | None:
    """The row's warning sign from its tree: the hidden steps a failure left open, the newest first, with
    how to recover or why it cannot be; none written before `since` (a tap on the formal lane since then)."""
    from server.recovery import recovery
    nodes = [n for n in followed((tree or {}).get("nodes") or []) if n.get("state") != "superseded"]
    bad = [(n, f) for n in nodes if (f := node_fault(n)) and int(f.get("ts") or n.get("t0") or 0) > since]
    if not bad:
        return None
    bad.sort(key=lambda nf: int(nf[1].get("ts") or nf[0].get("t0") or 0), reverse=True)
    n, f = bad[0]
    how, why_not = (f.get("how"), f.get("whyNot")) if (f.get("how") or f.get("whyNot")) else recovery(f, lane="formal", verb="prove")
    k = len(bad)
    return {"id": f"tree-{n['node']}", "agent": "Formaliser", "lane": "formal", "node": n["node"],
            "text": f"{k} of {len(nodes)} hidden step{'s' if len(nodes) != 1 else ''} not done",
            "error": f"{n.get('title') or n.get('theorem')}: {f.get('text')}"[:300],
            **({"how": how} if how else {}), **({"whyNot": why_not} if why_not else {}),
            "errorTs": f.get("ts") or n.get("t0"), "ts": f.get("ts") or n.get("t0")}


# ---- the residue (R-180) ----

RESIDUE_LEAVES = 4
RESIDUE_CHARS = 2000


_OPEN, _CLOSE = "([{⦃⟨", ")]}⦄⟩"


def _text_header(theorem_text: str, theorem: str) -> tuple[str, str, str] | None:
    """(what stands up to and including `theorem <name>`, its binders, the rest from the colon) of a theorem's text. A
    text rule on Lean, a deviation from reading Lean by Lean (R-237): the mark rules derive
    a residue again without Lean (`residue_standing`), so its derivation stays a function of the text, as the negation's
    did before it became `¬ (type_of% @T)`; Lean confirms every residue when its challenge is built, before any search."""
    from server.lean_names import name_re
    m = re.search(rf"(?m)^\s*theorem\s+{name_re(theorem)}", theorem_text)
    if not m:
        return None
    rest = theorem_text[m.end():]
    depth = 0
    for i, ch in enumerate(rest):
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth -= 1
        elif ch == ":" and depth == 0 and rest[i + 1:i + 2] != "=":
            return theorem_text[:m.end()], rest[:i], rest[i:]
    return None


# a hidden step's statement ends in its one `sorry` (`tree.check` refuses any other body)
_SORRY_END = re.compile(r":=\s*(?:by\s+)?sorry\s*(?:end\s+Page\s*)?$")


def _header(lean: str, theorem: str) -> tuple[str, str] | None:
    """(binders, goal) of `theorem <name> <binders> : <goal> := by sorry` in a leaf's statement file. A rule on text
    (R-237): the fold computes marks from records with no kernel at hand; a leaf's file is one `tree.check` read with
    Lean and compiled, whose body is its one `sorry`, so the goal ends at that `:=` (a named argument, `(M := R)`, or a
    `letI x := …` inside the goal is no end of it), and the residue's statement is signed and compiled like any.
    Tests: tests/test_hidden_subgoals.py."""
    body = page_lean.parse(lean)["body"] if page_lean.parse(lean)["namespaced"] else lean
    h = _text_header(body, theorem)
    if h is None:
        return None
    _, binders, rest = h
    goal = rest[1:]
    cut = _SORRY_END.search(goal) or re.search(r":=\s*by\b|:=", goal)
    goal = goal[:cut.start()] if cut else goal
    return " ".join(binders.split()), " ".join(goal.split())


def residue_parts(leaves: list[dict]) -> list[str] | None:
    """Each open leaf as the proposition the residue conjoins: `∀ <binders>, <goal>`, closed over its own hypotheses as
    stated (H: not put under the page's assumptions, a leaf assumes less by design). None when one cannot be read."""
    out = []
    for l in leaves:
        h = _header(l.get("lean") or "", l.get("theorem") or "")
        if h is None:
            return None
        binders, goal = h
        out.append(f"(∀ {binders}, {goal})" if binders else f"({goal})")
    return out


def residue_lean(leaves: list[dict], theorem: str) -> str | None:
    """The residue's statement, mechanical: the page's definitions the leaves use, once; the notions the leaves
    state above their theorems, once each (the residue is exactly the missing part of the signed statement's proof,
    so a notion a step introduced belongs in it, not on a row of its own); and one theorem, the
    conjunction of the leaves' propositions in the order given. None when a leaf cannot be read or two leaves state one
    notion differently. Derived by code, never by a model, and recomputed by the mark rules (server/marks.py) before
    its certificate counts."""
    parts = residue_parts(leaves)
    notions, clash = leaf_notions(leaves)
    if not parts or clash:
        return None
    sections, seen = [], set()
    for l in leaves:
        for sec in page_lean.parse(l.get("lean") or "")["sections"]:
            key = page_lean.normal(sec["decl"])
            if key not in seen:
                seen.add(key)
                sections.append({"names": sec["names"], "decl": sec["decl"]})
    head = "".join(text.strip() + "\n\n" for _, text in notions)
    return page_lean.page_file(sections, head + f"theorem {theorem} :\n    " + " ∧\n    ".join(parts) + " := by\n  sorry")


def leaf_notions(leaves: list[dict]) -> tuple[list[tuple[str, str]], str | None]:
    """((name, text) of every notion the leaves state above their theorems, once each, in order; the name two leaves
    state differently, or None). A lemma's leaf states its step's notion again, so several
    leaves under one step may each state it."""
    out: dict[str, str] = {}
    for l in leaves:
        for name, text in page_lean.own_notions(page_lean.parse(l.get("lean") or "")["body"]):
            if name in out and page_lean.normal(out[name]) != page_lean.normal(text):
                return list(out.items()), name
            out.setdefault(name, text)
    return list(out.items()), None


def residue_refusal(leaves: list[dict], lean: str | None) -> str | None:
    """Why no residue is made of these nodes: more than 4 of them, more than 2 000 characters of Lean (their notions
    included), two stating one notion differently, or one that cannot be read; None when it may be made. A
    leaf's notion of its own does not refuse it: the residue states it."""
    if not leaves:
        return "no open leaf"
    if len(leaves) > RESIDUE_LEAVES:
        return f"{len(leaves)} open leaves, more than {RESIDUE_LEAVES}"
    _, clash = leaf_notions(leaves)
    if clash:
        return f"the open leaves state `{clash}` differently"
    if lean is None:
        return "a leaf's statement could not be read"
    body = page_lean.parse(lean)["body"]
    if len(body) > RESIDUE_CHARS:
        return f"{len(body)} characters of Lean, more than {RESIDUE_CHARS}"
    return None


_NOT_ABOVE = ("closed", "superseded", "unused", "false", "dead", "residue", "stopped")


def _lift(by_id: dict[str, dict], cut: list[dict]) -> list[dict] | None:
    """The cut with one planned node in place of every member below it, or None when no node stands above two members.
    Among the nodes that do, the one that sets aside the fewest closed lemmas for each member it takes away; then the
    deepest. A node that rests on an adopted step, or keeps a proof of its own, is a row's or a sibling's and never
    lifted to."""
    def ups(n: dict):
        seen, x = set(), by_id.get(n.get("parentNode"))
        while x is not None and x["node"] not in seen:
            seen.add(x["node"])
            yield x
            x = by_id.get(x.get("parentNode"))
    under: dict[str, list[dict]] = {}
    for m in cut:
        for a in ups(m):
            under.setdefault(a["node"], []).append(m)

    def closed_below(nid: str) -> int:
        kids = [k for k in by_id.values() if k.get("parentNode") == nid]
        return sum((k.get("state") == "closed") + closed_below(k["node"]) for k in kids)
    best = None
    for nid, members in under.items():
        a = by_id[nid]
        if len(members) < 2 or not a.get("lean") or a.get("state") in _NOT_ABOVE or a.get("uses") or a.get("sameAs") or a.get("kept"):
            continue
        key = (closed_below(nid) / (len(members) - 1), -int(a.get("level") or 1))
        if best is None or key < best[0]:
            best = (key, a, members)
    if best is None:
        return None
    _, a, members = best
    gone = {m["node"] for m in members}
    out = []
    for m in cut:
        if m["node"] not in gone:
            out.append(m)
        elif a is not None:
            out.append(a)
            a = None
    return out


def residue_nodes(nodes: list[dict], leaves: list[dict], theorem: str) -> tuple[list[dict], str | None, str | None]:
    """(the nodes the residue is made of, its Lean, why none is made). The open leaves where they are at most
    RESIDUE_LEAVES and their conjunction at most RESIDUE_CHARS. Past either, a planned node stands for everything open
    below it (`_lift`), one at a time, until the residue fits: the limit is on the nodes of the tree the residue names,
    so that a tree that went deep, and ends with many leaves at its last level, still leaves one statement to go on
    from and not a new plan. Refused when no node above is left to take."""
    by_id = {n["node"]: n for n in nodes}
    cut = list(leaves)
    while True:
        lean = residue_lean(cut, theorem) if cut and len(cut) <= RESIDUE_LEAVES else None
        why = residue_refusal(cut, lean)
        if why is None or not ("more than" in why):
            break
        lifted = _lift(by_id, cut)
        if lifted is None:
            break
        cut = lifted
    if why and len(cut) != len(leaves):
        # the leaves counted, as a row's small print has said it of every tree recorded so far
        why = (residue_refusal(leaves, None) if lean is None
               else f"{len(leaves)} open leaves, and the {len(cut)} steps above them make {why}")
    return cut, (None if why else lean), why


def below(nodes: list[dict], nid: str) -> list[dict]:
    """Every node under `nid`, however deep."""
    out = [k for k in nodes if k.get("parentNode") == nid]
    return out + [x for k in out for x in below(nodes, k["node"])]


def view_leaves(nodes: list[dict]) -> list[dict]:
    """The open leaves of a tree as the row's detail has it (agents/tree.Tree.open_leaves, from the view)."""
    kids = {n.get("parentNode") for n in nodes if n.get("state") not in ("superseded", "unused")}
    return [n for n in nodes if n.get("state") not in ("closed", "superseded", "unused", "false", "dead", "residue", "stopped", *LIVE_STATES)
            and not (n.get("uses") or n.get("sameAs")) and n["node"] not in kids]


def tree_outcome(row: dict, rows: list[dict], ideas: list[dict]) -> str | None:
    """How the row's tree stands, for its small print, so that a row never reads as proved from lemmas its tree left
    open, nor keeps silent on a step it left. From the records only: the tree on the signed statement, the residue row
    made of it, the Ideas asked because no residue could be made (`ideas`: those requests, with `why`), and the answer
    that came of it. None without a tree."""
    rec = row.get("record") or {}
    tree = rec.get("tree") or {}
    nodes = [n for n in followed(tree.get("nodes") or []) if n.get("state") != "superseded"
             and (not n.get("statementId") or n.get("statementId") == row.get("signedStatementId"))]
    unused = sum(1 for n in nodes if n.get("state") == "unused" and n.get("level", 1) == 1)
    nodes = [n for n in nodes if n.get("state") != "unused"]
    if not nodes or "proved" in (row.get("marks") or []):
        return None
    total, closed = len(nodes), sum(1 for n in nodes if n.get("state") == "closed")
    steps = f"{total} hidden step{'s' if total != 1 else ''}"
    live = [n for n in nodes if n.get("state") in LIVE_STATES]
    if live:
        return f"tree: {closed} of {steps} closed, {len(live)} at work"
    t_end = max(int(n.get("t0") or 0) for n in nodes)

    def asked_line(prefix: str) -> str:
        asked = [q for q in ideas if str(q.get("why") or "").startswith(prefix) and int(q.get("t0") or 0) >= t_end - 60_000]
        if not asked:
            return ""
        k = next((i for i, a in enumerate(rec.get("answers") or [], 1) if a.get("requestId") == asked[-1]["id"]), None)
        return " · the Genius was asked for new ideas" + (f": answer {k} in the row's detail" if k else ", answering")
    dead = [n for n in nodes if n.get("level", 1) == 1 and n.get("state") in ("false", "dead")]
    if dead:
        # a step of the plan taken as false ends the plan: its siblings stopped, the proved ones kept
        stopped = sum(1 for n in nodes if n.get("state") == "stopped")
        d = dead[0]
        return (f"plan ended: {d.get('title') or d.get('theorem')} is {'false' if d['state'] == 'false' else 'dead'} · "
                f"{closed} of {steps} proved and kept" + (f", {stopped} stopped" if stopped else "") + asked_line("the plan is dead"))
    by_id = {r["id"]: r for r in rows}
    in_res: dict[str, int] = {}
    for n in nodes:
        if n.get("state") == "residue" and (n.get("residue") or {}).get("claimId") in by_id:
            in_res[n["residue"]["claimId"]] = in_res.get(n["residue"]["claimId"], 0) + 1
    leaves = view_leaves(nodes)
    if in_res and not leaves:
        rid = max(in_res, key=lambda r: int(by_id[r].get("ts") or 0))
        res, k = by_id[rid], in_res[rid]
        if "proved" in (res.get("marks") or []):
            return f"proved from its tree and its residue {res.get('ref')} · being put together and certified"
        return (f"proved from its tree on condition of {res.get('ref')} ({k} step{'s' if k != 1 else ''} left) · "
                f"prove {res.get('ref')} to finish it")
    conds = [by_id[x["claimId"]] for x in (rec.get("plan") or {}).get("conditions") or [] if x.get("claimId") in by_id]
    waiting = [c for c in conds if "proved" not in (c.get("marks") or [])]
    if not leaves:
        return (f"tree closed · waiting for {', '.join(c.get('ref') or '?' for c in waiting)} to be proved" if waiting
                else f"tree closed: {closed} of {steps}" + (f" · {unused} not needed" if unused else ""))
    _, _, why = residue_nodes(nodes, leaves, "residue")
    line = f"tree ended open: {len(leaves)} of {steps} open" + (f", no residue ({why})" if why else "")
    return line + asked_line("the residue would be too big")


def projection(k: int, n: int) -> str:
    """The k-th (0-based) of n right-nested conjuncts: `.1`, `.2.1`, …, `.2.2`."""
    if n == 1:
        return ""
    return ".2" * k + (".1" if k < n - 1 else "")


def projection_file(leaf: dict, residue_theorem: str, k: int, n: int) -> str | None:
    """A leaf proved from the residue, by projection: `theorem <leaf> : ∀ <binders>, <goal> := <residue>.<k>`, its
    type the leaf's own; a rule the assembly takes for a leaf in a residue (agents/assemble.py)."""
    parts = residue_parts([leaf])
    if not parts:
        return None
    secs = [{"names": sec["names"], "decl": sec["decl"]} for sec in page_lean.parse(leaf.get("lean") or "")["sections"]]
    return page_lean.page_file(secs, f"theorem {leaf['theorem']} : {parts[0][1:-1]} :=\n  {residue_theorem}{projection(k, n)}")


def residue_standing(claim: dict, statements: dict[str, dict], subgoals: list[dict]) -> str | None:
    """The statement that stands in for a signature on a residue row (H, a written case of invariants 2 and 3): its
    newest statement marked `residue`, whose Lean is exactly what `residue_lean` makes of the leaves it names as they were
    stated (their newest `subgoal` events under the row it is the residue of). Nobody signs it; its `proved` says only
    what its Lean says. None for any other row, or when the Lean is not the derived one."""
    if not claim.get("residueOf"):
        return None
    mine = [s for s in statements.values() if s.get("claimId") == claim["id"] and s.get("residue")]
    if not mine:
        return None
    st = mine[-1]
    latest: dict[str, dict] = {}
    for e in subgoals:
        if e.get("claimId") == claim["residueOf"]:
            latest[e["node"]] = e
    leaves = [latest.get(n) for n in st.get("leaves") or []]
    if not leaves or any(l is None for l in leaves):
        return None
    return st["id"] if residue_lean(leaves, st.get("theorem") or "") == st.get("lean") else None
