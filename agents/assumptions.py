"""Assumption rows: "Let $a, b \\in \\mathbb{N}$ with $a, b > 0$" fixes variables and assumes
something of them. Its Lean is binders, `(a b : ℕ) (ha : 0 < a) (hb : 0 < b)`, formalised, read back and signed once for the
page. Code puts them before the theorem of every claim on the page that uses their variables: the scope is global, reached
by variables, and a claim may set an assumption aside. They are never a `variable` (R-154): in the
theorem's own header the frozen statement, its read-back and its negation all show them.

Three things live here:
- **an assumption row's own Lean**: the gate on what a model wrote (`gate`), the compile that also asks Lean which binder
  is a hypothesis (`compile_assumption`, `PROBE`);
- **a claim under the page's assumptions** (`under`, `put_under`): the signed assumptions the theorem's variables reach,
  their binders put before its own; a binder of the model's that restates one exactly is dropped, one that binds a fixed
  variable otherwise is refused, so a claim cannot quietly restate an assumption;
- **drift** (`drift`): what a claim, or a step that states its own hypotheses (a Genius step, a Chair item, a helper),
  assumes of the page's variables beyond or short of the signed assumptions, compared by the kernel by a few cheap tactics,
  shown in the row's detail before the signature and kept in the small print after it (a definition said continuous, the
  signed claim `ContDiff ℝ 1`, and nothing else would say so).

The page's signed assumptions reach the statement stage through `PAGE_ASSUMPTIONS`, set by the job for its own task, as
`definitions.PAGE_DEFS` carries the definitions."""

from __future__ import annotations

import contextvars
import re

from agents import page_lean as pl
from kernel import leanid
from server.lean_names import name_re

PAGE_ASSUMPTIONS: contextvars.ContextVar[dict | None] = contextvars.ContextVar("page_assumptions", default=None)

_OPEN, _CLOSE = "([{⦃", ")]}⦄"
_FORBIDDEN = re.compile(r"\b(sorry|admit|axiom|native_decide|theorem|lemma|example|def|variable|instance|namespace)\b")
TACTIC = "first | assumption | omega | (simp_all; done) | fun_prop | aesop"
PROBE_NAME = "jm_assumption_probe"
MARKER = "JMBINDERS"


# ---- binders as text ----

def groups(text: str) -> tuple[list[str], str]:
    """The bracketed groups of a run of binders, each with its brackets, and what stands outside every group."""
    out, rest, depth, start = [], [], 0, None
    for i, ch in enumerate(text):
        if ch in _OPEN:
            if depth == 0:
                start = i
            depth += 1
        elif ch in _CLOSE:
            depth -= 1
            if depth == 0 and start is not None:
                out.append(" ".join(text[start:i + 1].split()))
                start = None
        elif depth == 0:
            rest.append(ch)
    return out, "".join(rest).strip()


def parse_group(group: str) -> dict | None:
    """{bracket, names, type} of one group `(a b : ℕ)`; None when it has no `:` at its top level."""
    inner, depth = group[1:-1], 0
    for i, ch in enumerate(inner):
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth -= 1
        elif ch == ":" and depth == 0 and inner[i + 1:i + 2] != "=":
            names = inner[:i].split()
            return {"bracket": group[0], "names": names, "type": " ".join(inner[i + 1:].split())}
    return None


def binders_of(text: str) -> list[dict]:
    """Every name a run of binders binds, in order: [{name, type, bracket}]."""
    out = []
    for g in groups(text)[0]:
        p = parse_group(g)
        if p:
            out += [{"name": n, "type": p["type"], "bracket": p["bracket"]} for n in p["names"]]
    return out


_AFTER = leanid.CONT.replace(".", "")


def names_var(text: str, v: str) -> bool:
    """Whether Lean text uses the variable `v`: as a word of its own, or with a field after it (`p.Prime` uses `p`), never
    as part of a longer name or as a field itself (`Nat.p`). A rule on text (R-237): `v` is a bound variable of a
    statement, which Lean's outline does not list and `inspect` does not report; the assumption's statement is compiled
    when it is signed. Tests: tests/test_assumption_rows.py."""
    return bool(re.search(rf"(?<!{leanid.CONT}){re.escape(v)}(?!{_AFTER})", text))


def same_type(a: str, b: str) -> bool:
    return pl.normal(a) == pl.normal(b)


def gate(text: str, fixes: list[str], fixed: dict[str, str]) -> str | None:
    """What a model's binders may be: explicit groups in parentheses only, each naming what it binds with a type, nothing
    that needs a proof, no name bound twice, none an earlier assumption fixes (`fixed`: name -> its ref), and every
    variable the row fixes (`fixes`, Lean names) among them.
    A rule on text (R-237) that only refuses (an assumption's text with a word that is no binder's); the assumption's
    binders are compiled when it is signed."""
    if not text.strip():
        return "write the assumption's Lean: its binders, such as `(a b : ℕ) (ha : 0 < a)`"
    bare = re.sub(r"--[^\n]*|/-.*?-/", "", text, flags=re.S)
    bad = sorted(set(_FORBIDDEN.findall(bare)))
    if bad:
        return f"binders only, nothing to declare or prove: remove {', '.join(bad)}"
    gs, rest = groups(bare)
    if rest:
        return f"binder groups only, one after another in parentheses: `{rest[:60]}` stands outside every group"
    if not gs:
        return "write the assumption's binders in parentheses, such as `(a b : ℕ) (ha : 0 < a)`"
    names = []
    for g in gs:
        if g[0] != "(":
            return f"explicit binders only, in parentheses: `{g[:60]}`"
        p = parse_group(g)
        if not p or not p["names"] or not p["type"]:
            return f"each group names what it binds and its type, `(a b : ℕ)`: `{g[:60]}`"
        for n in p["names"]:
            if not leanid.valid(n) or n == "_":
                return f"`{n}` is no name a binder can take"
        names += p["names"]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        return f"{', '.join(twice)} bound twice"
    again = [n for n in names if n in fixed]
    if again:
        return (f"{', '.join(again)} {'is' if len(again) == 1 else 'are'} fixed by {fixed[again[0]]} already: use "
                f"{'it' if len(again) == 1 else 'them'} by name, and bind only what this row fixes and assumes")
    missing = [f for f in fixes if f and f not in names]
    if missing:
        return f"the row fixes {', '.join(f'`{m}`' for m in missing)}: bind {'it' if len(missing) == 1 else 'them'} under that name"
    return None


def fixes_of(claim: dict) -> list[str]:
    """The Lean names of what an assumption row fixes, from its reading's `fixes` as written ("$a$", "$F_n$")."""
    out = []
    for f in claim.get("fixes") or []:
        for n in leanid.lean_names(str(f)):
            if n not in out:
                out.append(n)
    return out


# ---- the kernel's reading of binders ----

def probe(theorem: str) -> str:
    """Lean appended after a file: for the theorem `Page.<theorem>`, each binder of its header, whether it is a
    hypothesis (its type a Prop), one line each after a marker."""
    return f"""
open Lean Meta Elab Command in
#eval show CommandElabM Unit from do
  let some ci := (← getEnv).find? `Page.{theorem} | logInfo "{MARKER} none"
  let out ← liftTermElabM <| forallTelescope ci.type fun xs _ => do
    let mut acc : Array String := #[]
    for x in xs do
      let d ← x.fvarId!.getDecl
      acc := acc.push s!"{{d.userName}}\\t{{← isProp d.type}}"
    return acc
  logInfo m!"{MARKER} {{String.intercalate "\\n" out.toList}}"
"""


def read_probe(messages: list[dict]) -> list[tuple[str, bool]] | None:
    """[(name, is a hypothesis)] from the probe's message, or None when it printed nothing (a kernel that failed)."""
    for m in messages or []:
        text = str(m.get("text") or "")
        if text.startswith(MARKER):
            body = text[len(MARKER):].strip()
            if body == "none":
                return None
            out = []
            for line in body.splitlines():
                name, _, prop = line.partition("\t")
                out.append((name.strip(), prop.strip() == "true"))
            return out
    return None


def _errors(c: dict) -> list[dict]:
    return [m for m in c.get("messages") or [] if m.get("severity") == "error"]


async def compile_assumption(kernel, binders: str, earlier: list[dict], defs: list[dict]) -> tuple[dict | None, str | None]:
    """An assumption's binders compiled after the earlier signed assumptions' and the page definitions they use, and read
    by Lean: (its reading, None) or (None, the problem). Reading: `vars` and `hyps` ([{name, type}], what Lean says is a
    hypothesis, the types as written), `uses` (the earlier assumptions' variables it names), `usesRows`, `defs`, `lean`."""
    from agents import definitions
    own = binders_of(binders)
    names = {b["name"] for b in own}
    before = [r for r in earlier if not set(r["vars"]) & names]
    used_vars = sorted({v for r in before for v in r["vars"] if names_var(binders, v)})
    # the earlier rows whose variables these name, and those they name in turn
    need = reach_rows(before, [r for r in before if set(r["vars"]) & set(used_vars)])
    head = " ".join(r["binders"] for r in need)
    secs = definitions.needed(defs, [binders, head])
    # autoImplicit off: a file sent to /compile does not get the Lake package's leanOptions, and `(hp5 : 5 < q)` with
    # no `q` anywhere would compile, `q` bound out of sight
    body = f"set_option autoImplicit false in\ntheorem {PROBE_NAME} {head} {binders.strip()} : True := trivial"
    whole = pl.page_file([{"names": s["names"], "decl": s["decl"]} for s in secs], body)
    c = await kernel.compile(whole + probe(PROBE_NAME), [])
    errors = _errors(c)
    if errors:
        from agents.definitions import _where
        return None, "compiler errors:\n" + "\n".join(_where(m, whole) for m in errors[:6])
    seen = read_probe(c.get("messages") or [])
    if seen is None:
        return None, "the kernel did not read the binders back"
    props = dict(seen)
    vars_ = [{"name": b["name"], "type": b["type"]} for b in own if not props.get(b["name"], False)]
    hyps = [{"name": b["name"], "type": b["type"]} for b in own if props.get(b["name"], False)]
    return {"vars": vars_, "hyps": hyps, "uses": used_vars, "usesRows": [r["claimId"] for r in need],
            "defs": [{"claimId": s["claimId"], "statementId": s["statementId"], "ref": s["ref"]} for s in secs if s.get("statementId")],
            "lean": whole, "compileSeconds": c.get("seconds")}, None


# ---- the page's assumptions, from the agents' side ----

def rows_of(table: list[dict], *, signed_only: bool = True, newest: bool = False) -> list[dict]:
    """The page's assumptions in its reading order: [{claimId, ref, statementId, binders, vars, types, hyps, uses,
    signed}] from the fold's table (server/assumptions.py), each the signed Lean (or, with `signed_only` false, the newest
    where none is signed; with `newest`, the newest always: a claim formalised is put under the assumptions as they stand,
    and its Sign waits for theirs)."""
    out = []
    for a in table:
        v = a.get("latest") if newest else a.get("signed") or (None if signed_only else a.get("latest"))
        if not v:
            continue
        out.append({"claimId": a["claimId"], "ref": a.get("ref"), "statementId": v.get("statementId"),
                    "binders": " ".join((v.get("binders") or "").split()),
                    "vars": [x["name"] for x in v.get("vars") or []], "types": {x["name"]: x["type"] for x in v.get("vars") or []},
                    "hyps": list(v.get("hyps") or []), "uses": list(v.get("uses") or []),
                    "signed": (a.get("signed") or {}).get("statementId") == v.get("statementId") if a.get("signed") else False,
                    "readback": v.get("readback") or ""})
    return out


def fixed_names(rows: list[dict], *, but: str | None = None) -> dict[str, str]:
    """{variable: the ref of the row that fixes it}."""
    return {v: r["ref"] for r in rows if r["claimId"] != but for v in r["vars"]}


def reach_rows(rows: list[dict], start: list[dict]) -> list[dict]:
    """`start` and every row whose variables they use, transitively, in the page's order."""
    by_var = {v: r for r in rows for v in r["vars"]}
    want = {r["claimId"] for r in start}
    todo = list(start)
    while todo:
        r = todo.pop()
        for u in r.get("uses") or []:
            o = by_var.get(u)
            if o and o["claimId"] not in want:
                want.add(o["claimId"])
                todo.append(o)
    return [r for r in rows if r["claimId"] in want]


def under(rows: list[dict], text: str, set_aside: list[str] = ()) -> list[dict]:
    """The signed assumptions a claim's theorem is under: those whose variables it names, those that assume something of
    variables it names and fix none (all they use named or reached), and those these use, transitively; a row set aside
    is left out, with every row that uses its variables."""
    aside = set(set_aside)
    for r in rows:                             # setting a row aside sets aside what assumes something of its variables
        if r["claimId"] not in aside and any(u in {v for o in rows if o["claimId"] in aside for v in o["vars"]} for u in r["uses"]):
            aside.add(r["claimId"])
    live = [r for r in rows if r["claimId"] not in aside]
    named = {v for r in live for v in r["vars"] if names_var(text, v)}
    start = [r for r in live if set(r["vars"]) & named]
    got = reach_rows(live, start)
    have = {v for r in got for v in r["vars"]} | named
    for r in live:
        if not r["vars"] and r not in got and r["uses"] and set(r["uses"]) <= have:
            got = reach_rows(live, got + [r])
    return got


def self_contained(claim: dict) -> bool:
    """A step that states its own hypotheses: an item adopted from a Genius answer or a Chair proposal, a helper of a
    stuck search, a plan's step. Such steps often assume less than the page's setup ("primality not needed"), and some
    bind their own `∀ p`."""
    return bool(claim.get("item") or claim.get("helper") or claim.get("replyId"))


# ---- a claim's theorem under them ----

def _header(theorem_text: str, theorem: str) -> tuple[str, str, str] | None:
    """(what stands up to the theorem's binders, its binders, the rest from the colon) of a theorem's text, cut where
    Lean's parser places the binders (the caller asked Lean first). None when Lean reads no such theorem."""
    from agents import lean_read, lean_shape as sh
    from kernel import outline
    thm = next((c for c in sh.theorems(lean_read.cached(theorem_text)) if c["name"] == theorem), None)
    if thm is None or not thm.get("type"):
        return None
    if thm.get("binders") and thm["binders"][1] > thm["binders"][0]:
        a, b = outline.char_at(theorem_text, thm["binders"][0]), outline.char_at(theorem_text, thm["binders"][1])
    else:                                                     # no binders: they go after the name
        a = b = outline.char_at(theorem_text, thm["id"][1])
    return theorem_text[:a].rstrip(), theorem_text[a:b], theorem_text[b:].lstrip()          # the rest from its colon


REBOUND = ("`{name}` is fixed by {ref} ({type}): the claim is under {ref}, whose binders code puts before your theorem's. Use "
           "`{name}` by name and do not bind it again; to state the claim for another `{name}`, ask the mathematician to set "
           "{ref} aside on this row")


def put_under(theorem_text: str, theorem: str, rows: list[dict]) -> tuple[str | None, str | None, list[dict]]:
    """The theorem with the binders of `rows` before its own: (the text, None, dropped) or (None, the problem, []).
    A model's binder that binds a fixed variable with the same type, or states one of the rows' hypotheses as it is, is
    dropped (it said again what the row says); one that binds a fixed variable with another type is refused."""
    if not rows:
        return theorem_text, None, []
    parts = _header(theorem_text, theorem)
    if parts is None:
        return None, f"the theorem must read `theorem {theorem} <binders> : <statement>`", []
    head, binders, rest = parts
    fixed = {v: (r, r["types"].get(v, "")) for r in rows for v in r["vars"]}
    hyp_types = [h["type"] for r in rows for h in r["hyps"]]
    kept, dropped = [], []
    gs, _ = groups(binders)
    for g in gs:
        p = parse_group(g)
        if not p:
            kept.append(g)
            continue
        names = []
        for n in p["names"]:
            if n in fixed:
                r, t = fixed[n]
                if not same_type(t, p["type"]):
                    return None, REBOUND.format(name=n, ref=r["ref"], type=t), []
                dropped.append({"name": n, "type": p["type"], "ref": r["ref"]})
            elif any(same_type(p["type"], t) for t in hyp_types) and p["bracket"] == "(":
                dropped.append({"name": n, "type": p["type"], "ref": next(r["ref"] for r in rows for h in r["hyps"]
                                                                           if same_type(h["type"], p["type"]))})
            else:
                names.append(n)
        if names:
            kept.append(f"{p['bracket']}{' '.join(names)} : {p['type']}{_CLOSE[_OPEN.index(p['bracket'])]}")
    lead = " ".join(r["binders"] for r in rows)
    return f"{head}\n    {lead}" + (f"\n    {' '.join(kept)}" if kept else "") + f" {rest.lstrip()}", None, dropped


def own_part(lean: str, theorem: str, rows: list[dict]) -> str:
    """The statement as its read-back reads it: the theorem without the binders code put before it, which the row's
    "Under a1, a2" says (agents/formaliser.statement_part reads the rest). It removes text code wrote itself (each
    assumption row's `binders`, word for word), never a model's, and only for showing. Tests:
    tests/test_assumption_rows.py."""
    out = lean
    for r in rows:
        out = out.replace(r["binders"], "", 1)
    return re.sub(r"(?m)^\s+\n", "", out)


def under_line(rows: list[dict]) -> str:
    return f"Under {', '.join(r['ref'] for r in rows)}: " if rows else ""


# ---- drift ----

def _context(header: str, props: dict[str, bool]) -> str:
    """The header's groups that bind no hypothesis (its variables and instances), as written: what every check's
    hypotheses and goal are stated in."""
    out = []
    for g in groups(header)[0]:
        p = parse_group(g)
        if p is None or not any(props.get(n, False) for n in p["names"]):
            out.append(g)
    return " ".join(out)


def relevant(rows: list[dict], binders: list[dict], props: dict[str, bool]) -> list[dict]:
    """The assumptions a step that states its own hypotheses speaks of: each whose variables it binds itself, under the
    same names and types, and those that assume something of variables only such rows fix."""
    own = {b["name"]: b["type"] for b in binders if not props.get(b["name"], False)}
    got = [r for r in rows if r["vars"] and all(v in own and same_type(own[v], r["types"].get(v, "")) for v in r["vars"])]
    have = {v for r in got for v in r["vars"]}
    got += [r for r in rows if not r["vars"] and r["uses"] and set(r["uses"]) <= have]
    return [r for r in rows if r in got]


async def drift(kernel, lean: str, theorem: str, rows: list[dict], defs: list[dict], *, under_rows: list[dict] = (),
                log=print) -> dict | None:
    """What a statement assumes of the page's variables against the signed assumptions, by the kernel: {rows, items,
    selfContained}, or None when nothing is to compare. `under_rows`: the assumptions code put the theorem under (their
    binders are its first); otherwise a step's own binders are matched with the assumptions by name and type.

    Items: `adds` (a hypothesis on the page's variables that the assumptions do not give; `stronger` names those it
    implies), `restates` (one they give), and for a step `leaves out` (an assumption's hypothesis the step does without).
    Each check is one `example` closed by a few cheap tactics, all in one compile: a hypothesis not shown to follow is
    shown as not following, never refused."""
    from agents import definitions, lean_read
    await lean_read.outlines(kernel, [lean])
    parts = _header(lean, theorem)
    if not parts or not rows or not pl.parse(lean)["namespaced"]:
        return None
    parts = (parts[1], parts[2])
    header = binders_of(parts[0])
    c = await kernel.compile(lean + probe(theorem), [])
    seen = read_probe(c.get("messages") or [])
    if seen is None:
        log(f"assumptions: the kernel did not read the binders of {theorem}")
        return None
    props = dict(seen)
    inserted = {b["name"] for r in under_rows for b in binders_of(r["binders"])}
    own = [b for b in header if b["name"] not in inserted]
    speaks = list(under_rows) if under_rows else relevant(rows, own, props)
    if not speaks:
        return None
    page_vars = {v for r in speaks for v in r["vars"]} | {u for r in speaks for u in r["uses"]}
    # a hypothesis of the page's variables alone: one that also speaks of the statement's own variables (`k ≤ p - 1`
    # in a step on k) is the statement's own business, not a change of what the page assumes
    others = {b["name"] for b in header if not props.get(b["name"], False) and b["name"] not in page_vars}
    stated = [b for b in own if props.get(b["name"], False) and any(names_var(b["type"], v) for v in page_vars)
              and not any(names_var(b["type"], o) for o in others)]
    theirs = [h for r in speaks for h in r["hyps"]]
    ctx = _context(parts[0], props)
    checks: list[tuple[str, dict]] = []
    for b in stated:                         # does it follow from the assumptions? which of theirs does it imply?
        checks.append(("follows", {"hyp": b, "from": theirs}))
        for h in theirs:
            if any(names_var(h["type"], v) and names_var(b["type"], v) for v in page_vars):
                checks.append(("implies", {"hyp": b, "of": h}))
    if not under_rows:                       # a step: which of the assumptions' hypotheses does it do without?
        for h in theirs:
            checks.append(("covered", {"hyp": h, "from": stated}))
    if not checks:
        return {"rows": [r["ref"] for r in speaks], "items": [], "selfContained": not under_rows}
    examples = []
    for i, (kind, x) in enumerate(checks):
        if kind == "implies":
            given, goal = [x["hyp"]], x["of"]["type"]
        else:
            given, goal = x["from"], x["hyp"]["type"]
        hs = " ".join(f"(jm_h{j} : {g['type']})" for j, g in enumerate(given))
        examples.append(f"set_option autoImplicit false in\ntheorem jm_drift_{i} {ctx} {hs} : {goal} := by\n  {TACTIC}")
    secs = definitions.needed(defs, [lean] + [h["type"] for h in theirs])
    body = pl.parse(lean)["body"]
    whole = pl.page_file([{"names": s["names"], "decl": s["decl"]} for s in secs], body + "\n\n" + "\n\n".join(examples))
    c = await kernel.compile(whole, [])
    lines = whole.splitlines()
    starts = {i: next(n for n, l in enumerate(lines, 1) if l.startswith(f"theorem jm_drift_{i} ")) for i in range(len(checks))}
    ends = sorted(starts.values())

    def failed(i: int) -> str | None:
        lo = starts[i]
        hi = next((e for e in ends if e > lo), 10 ** 9)
        why = [str(m.get("text") or "") for m in _errors(c) if lo <= int(m.get("line") or 0) < hi]
        if not why:
            return None
        return "not compared" if any("nknown" in w for w in why) else "no"

    by_ref = {h["name"] + "\u0000" + h["type"]: r["ref"] for r in speaks for h in r["hyps"]}
    items = []
    for i, (kind, x) in enumerate(checks):
        if kind != "follows":
            continue
        b = x["hyp"]
        f = failed(i)
        if f is None:
            items.append({"what": "restates", "hyp": b["type"], "name": b["name"]})
            continue
        stronger = [by_ref.get(y["of"]["name"] + "\u0000" + y["of"]["type"], "?") + ": " + y["of"]["type"]
                    for j, (k2, y) in enumerate(checks) if k2 == "implies" and y["hyp"] is b and failed(j) is None]
        items.append({"what": "adds", "hyp": b["type"], "name": b["name"], **({"stronger": stronger} if stronger else {}),
                      **({"notCompared": True} if f == "not compared" else {})})
    for i, (kind, x) in enumerate(checks):
        if kind == "covered" and (f := failed(i)) is not None:
            h = x["hyp"]
            items.append({"what": "leaves out", "hyp": h["type"], "ref": by_ref.get(h["name"] + "\u0000" + h["type"], "?"),
                          **({"notCompared": True} if f == "not compared" else {})})
    return {"rows": [r["ref"] for r in speaks], "items": items, "selfContained": not under_rows,
            "compileSeconds": c.get("seconds")}


from server.assumptions import drift_line  # noqa: E402,F401  (the fold's small print says it the same way)
