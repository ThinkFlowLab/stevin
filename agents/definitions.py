"""Definition rows with signed Lean, from the agents' side (R-155, `doc/spec/3-statements/definitions-and-assumptions.md`).

Two things live here:
- **a claim's statement put together from the page's definitions** (`assemble_statement`): the statement stage writes a
  theorem, often with a `def` before it; code keeps the theorem, uses the page's definition row for every name the page
  defines, refuses a definition that takes a page name with other Lean (the stage may not propose a clashing definition),
  and turns every other declaration into a proposed definition row. The file the kernel compiles holds the definition
  rows the theorem reaches and nothing else (agents/page_lean.page_file);
- **a definition row's own Lean** (`formalise_definition`): Formalise on a definition row, its declarations only, under
  the name its prose defines (gate 4).

The page's definitions reach the statement stage through `PAGE_DEFS`, set by the job for its own task, so that Sage's
stages and the Formaliser's attempts all assemble against the same rows without each being handed them."""

from __future__ import annotations

import asyncio
import contextvars
import re

from agents import page_lean as pl
from kernel import decls as kdecls
from kernel import leanid

PAGE_DEFS: contextvars.ContextVar[dict | None] = contextvars.ContextVar("page_defs", default=None)
# One writer per definition's name (R-198): the page's one lock, set in the driver's loop so that every job
# inherits it. Held for reading the table and writing rows, a kernel compile at most, never a model call.
PAGE_LOCK: contextvars.ContextVar[asyncio.Lock | None] = contextvars.ContextVar("page_lock", default=None)

CLASH = ("{ref} on the page already defines `{name}`, and your file defines it otherwise. Use the page's `{name}` as it is "
         "(it stands above your theorem already: do not restate it). If it does not serve this statement, propose a "
         "replacement under the same name, with a line `-- why: <one sentence>` right above it: the mathematician decides "
         "in a review. A genuinely different notion takes a name of its own. The page's:\n```lean\n{lean}\n```")
SAME_TERM = ("`{new}` is {ref} `{name}` under another name (the kernel finds the same term): use `{name}`, which stands above "
             "your theorem already, and do not declare `{new}`")
WHY = re.compile(r"^\s*--\s*why:\s*(?P<why>\S.*?)\s*$", re.I)


def whys(lean: str) -> tuple[str, dict[str, str]]:
    """The `-- why:` lines of a model's file: each the reason for the declaration on the next line that
    declares something, a proposed replacement of a page definition by that name. Returns the file without them and
    {name: reason}."""
    out, found, pending = [], {}, None
    for line in lean.splitlines():
        m = WHY.match(line)
        if m:
            pending = m.group("why")
            continue
        d = pl._DECL.match(line)
        if pending and d and d.group("name"):
            found[_stored(d.group("name")) or d.group("name")] = pending
            pending = None
        out.append(line)
    return "\n".join(out), found
OTHER = ("only the theorem and the definitions it needs: remove `{line}` (a `variable`, `example` or `#` command has no place in "
         "a statement)")
ORPHAN = "a notation or an instance goes after the definition it is about, in the same file"
# a page's Lean names are plain identifiers; the page keeps the notation, Lean the name by rule
NOT_PLAIN = ("`{name}` is not a plain Lean identifier, and a page's names are: the page keeps the mathematician's notation, "
             "Lean a name by the page's rule (`A^{{(M)}}` is `A_M`, `x^*` is `xStar`, `\\hat f` is `fHat`). Name it without "
             "guillemets, from letters, digits, `_`, `'` and subscript letters")


def _stored(written: str) -> str:
    """A declared name as the page keeps it (`leanid.page_name`), or as written when it is not plain: the gates refuse
    those (`NOT_PLAIN`), and nothing reads them again with `leanid.components`."""
    return leanid.page_name(written) or written


def changed_table(table: list[dict], clashes: list[dict]) -> list[dict]:
    """The page's definitions as the change makes them: each clashing row's newest Lean in place of the signed row whose
    name it takes, as if signed; the rest as they stand."""
    olds = {c["signedClaimId"] for c in clashes if c["signedClaimId"] != c["claimId"]}
    news = {c["claimId"] for c in clashes}
    out = []
    for d in table:
        if d["claimId"] in olds and d["claimId"] not in news:
            continue
        if d["claimId"] in news:
            out.append({**d, "signed": d["latest"]})
        else:
            out.append(d)
    return out


def page_defs(state: dict, *, tutor: bool = False) -> dict:
    """What a job on the page assembles against: the definitions table of the fold, and the definition rows that have no
    Lean yet (their prose and Lean name), for a proposal that formalises one of them instead of a new row. While a
    review is open, the table as the change makes it, as the review's own job has it: a Re-formalize the mathematician or
    the Chair starts there states its row against the new definitions, not the old ones it is reviewing."""
    have = {d["claimId"] for d in state.get("definitions") or []}
    prose = [{"claimId": c["id"], "ref": c.get("ref"), "name": c.get("leanName"), "prose": c.get("prose"),
              "notations": c.get("notations") or {}}
             for c in state.get("claims") or [] if c.get("kind") == "definition" and c["id"] not in have and c.get("leanName")]
    table = list(state.get("definitions") or [])
    p = state.get("pending") or {}
    if p.get("review"):
        table = changed_table(table, p.get("clashes") or [])
    return {"table": table, "prose": prose, "tutor": tutor}


async def fresh(bus, job: dict) -> list[dict]:
    """The job's table as the page stands now (R-198): what is decided at the write is decided on this, not on
    what the job read when it began. Returns the page's rows; on a bus with no definitions in its state the table stays."""
    if not hasattr(bus, "state"):
        return []
    state = await bus.state()
    if "definitions" in state:
        now = page_defs(state, tutor=bool(job.get("tutor")))
        job.update(table=now["table"], prose=now["prose"])
    return state.get("claims") or []


def collisions(rows: list[dict], proposed: list[dict]) -> list[dict]:
    """What another job wrote since these were proposed: [{name, ref, claimId, same}], one per proposal whose name a row of
    the page now declares (`same` by the kernel's hash), or whose term a row now holds under another name (first write
    wins). A proposal a mathematician's prose row asked for and that row still without Lean is no collision."""
    by_name = {n: r for r in rows for n in r["names"]}
    out = []
    for p in proposed:
        hit = next((by_name[n] for n in p.get("names") or [p.get("defines")] if n in by_name), None)
        if hit is not None:
            mine, theirs = p.get("hashes") or {}, hit.get("hashes") or {}
            same = bool(mine) and all(kdecls.comparable(h, theirs.get(n)) and h == theirs.get(n) for n, h in mine.items())
            out.append({"name": p["defines"], "ref": hit["ref"], "claimId": hit["claimId"], "same": same})
            continue
        for r in rows:
            twin = next(((m, n) for n, h in (p.get("hashes") or {}).items() for m, k in (r.get("hashes") or {}).items()
                         if kdecls.comparable(h, k) and h == k), None)
            if twin:
                out.append({"name": p["defines"], "ref": r["ref"], "claimId": r["claimId"], "same": True, "as": twin[0]})
                break
    return out


def available(table: list[dict]) -> list[dict]:
    """One row per name: the signed Lean where a row is signed, else the newest; a name two rows declare, the signed
    one (gate 1 keeps signed names unique)."""
    out, taken = [], set()
    for d in sorted(table, key=lambda d: d["signed"] is None):
        v = d["signed"] or d["latest"]
        names = list(v.get("decls") or [])
        if not names or any(n in taken for n in names):
            continue
        taken |= set(names)
        uses = v.get("uses") or {}
        out.append({"key": d["claimId"], "claimId": d["claimId"], "ref": d.get("ref"), "statementId": v.get("statementId"),
                    "decl": v.get("decl") or "", "names": names,
                    "uses": sorted({u for n in names for u in (uses.get(n) or []) if u not in names}),
                    "signed": d["signed"] is not None, "readback": v.get("readback") or "",
                    "notations": {n: x for n, x in (d.get("notations") or {}).items() if n in names},
                    "hashes": v.get("hashes") or {}, "kinds": v.get("kinds") or {},
                    "shadows": list(v.get("shadows") or []), "tokens": list(v.get("tokens") or [])})
    return out


def needed(rows: list[dict], texts: list[str]) -> list[dict]:
    """The rows the texts name, and the rows those use, transitively; an over-estimate (by words) that the kernel's
    reading of the compiled file then trims to what the theorem reaches."""
    by_name = {n: r for r in rows for n in r["names"]}
    want: dict[str, dict] = {}
    todo = [r for r in rows if any(pl.mentions(t, n) for t in texts for n in r["names"])]
    while todo:
        r = todo.pop()
        if r["key"] in want:
            continue
        want[r["key"]] = r
        todo += [by_name[u] for u in r["uses"] if u in by_name]
    return pl.order(list(want.values()))


def told_block(rows: list[dict]) -> str:
    """The page's definitions as the statement stage and the prover are told them: the Lean of each, its read-back, and
    the Mathlib names a page name hides (write Mathlib's in full)."""
    if not rows:
        return ""
    lines = ["The page's definitions in Lean (namespace `Page`). Every statement uses these by name and never restates "
             "them; code puts them above the theorem:"]
    for r in rows:
        lines.append(f"- {r['ref']} ({'signed' if r['signed'] else 'not signed yet'}) defines {', '.join(r['names'])}:\n"
                     f"```lean\n{r['decl'].strip()}\n```" + (f"\n  read back: {r['readback'].strip()}" if r["readback"] else ""))
    hidden = sorted({n for r in rows for n in r["shadows"]})
    tokens = sorted({n for r in rows for n in r["tokens"]})
    if hidden:
        lines.append(f"These page names hide Mathlib's of the same name: {', '.join(hidden)}. Inside the page `{hidden[0]}` "
                     f"is the page's; write Mathlib's in full (`_root_.{hidden[0]}`, `Nat.{hidden[0]}`).")
    if tokens:
        lines.append(f"These page names are also notation where the file opens a namespace: {', '.join(tokens)}; written bare "
                     "they mean the notation, so write the page's in guillemets («π») or avoid the `open`.")
    return "\n".join(lines)


NOTION_TAKEN = ("`{new}` is {ref}'s notion, which the mathematician defined on the page before this claim ({why}): use "
                "{ref}'s `{name}`, which stands above your theorem already, and do not declare `{new}`. A helper {ref} would need "
                "belongs in {ref}'s Lean, not in a row of its own")


def own_rows_before(state: dict, claim: dict) -> list[str]:
    """The page's own definition rows before a claim: the mathematician's prose, not a row the
    statement stage proposed; a proposal that names one of their notions again is refused (`notion_taken`)."""
    place = claim.get("place", float("inf"))
    return [c["id"] for c in state.get("claims") or [] if c.get("kind") == "definition" and not c.get("proposedWith")
            and c.get("author") != "formaliser" and c.get("place", float("inf")) < place]


async def notion_taken(kernel, proposed: list[dict], *, log=print) -> str | None:
    """Why the statement may not propose these definitions, or None: one of them is a notion of the page's own rows before
    the claim (`own_rows_before`, in the job's PAGE_DEFS as `before`), asked of the verifier as `same_notion` asks of
    signed rows: a notion of one row must not come back as new rows of other names beside it."""
    job = PAGE_DEFS.get() or {}
    verifier, before = job.get("verifier"), set(job.get("before") or ())
    if verifier is None or not before or not proposed:
        return None
    rows = [r for r in available(job.get("table") or []) if r["claimId"] in before]
    if not rows:
        return None
    for p in proposed:
        names = list(p.get("decls") or p.get("names") or [])
        dup = await same_notion(verifier, kernel, p["decl"], names, rows, log=log, any_row=True)
        if dup:
            d = dup[0]
            return NOTION_TAKEN.format(new=", ".join(names), ref=d["ref"], why=d.get("why") or d["how"], name=d["name"])
    return None


def _restates(text: str, row: dict) -> bool:
    """Whether a model's declaration is the page row's own Lean again (up to layout), or one declaration of it."""
    a, b = pl.normal(text), pl.normal(row["decl"])
    return a == b or (a and a in b)


async def assemble_statement(kernel, lean: str, theorem: str, kind: str, *, trivial_copy, split_messages, defs: dict | None,
                             progress=None, label: str = "statement", attempt: int = 1,
                             assume: dict | None = None, trivial_wanted: bool = False) -> tuple[dict | None, str | None]:
    """The statement's file from a model's file, compiled once with the kernel's reading of it: (fields, None) or (None, the
    problem to send back). Fields: `lean` (the assembled file), `defs` (the rows it uses, in the order of its sections),
    `proposed` (each new definition with the kernel's reading), `uses`, `reach`, `compileSeconds`, and `offers`: a
    proposed replacement of a signed definition under its own name, with the model's `-- why:`, compiled in the row's
    place here and made a change of the page only by the mathematician's tap (R-167).

    A declaration by a page definition's name is that definition when its elaborated term is the same (compiled once
    on its own and compared by the kernel's hash, so `noncomputable` or layout is no difference); another term is an
    offer with a `-- why:`, else refused. A new name for a signed term is refused."""
    defs = defs or {"table": [], "prose": []}
    lean, reasons = whys(lean)
    parts = pl.split_model(lean, theorem)
    if parts["other"]:
        return None, OTHER.format(line=parts["other"][0].splitlines()[0])
    rows = available(defs["table"])
    by_name = {n: r for r in rows for n in r["names"]}
    prose = {p["name"]: p for p in defs.get("prose") or [] if p.get("name")}
    proposals: list[dict] = []
    offers: list[dict] = []
    for name, text in parts["proposed"]:
        if name is None:
            return None, ORPHAN
        if leanid.page_name(name) is None:
            return None, NOT_PLAIN.format(name=name)
        n = _stored(name)
        if n in by_name:
            row = by_name[n]
            if _restates(text, row):
                continue                    # the page's own definition, restated: it is used, not proposed again
            if await same_term(kernel, text, rows, row):
                continue                    # restated otherwise, the same term (`noncomputable`, written anew)
            if reasons.get(n):              # of an unsigned row too: a better shape is not lost to who wrote first
                offers.append({"key": f"offer:{n}", "name": n, "decl": text, "why": reasons[n], "replaces": row,
                               "names": [_stored(x) for x in pl.declared(text)] or [n], "uses": []})
                continue
            return None, CLASH.format(ref=row["ref"], name=n, lean=row["decl"].strip())
        proposals.append({"key": f"new:{n}", "name": n, "decl": text,
                          "names": [_stored(x) for x in pl.declared(text)] or [n],
                          "uses": [], "row": prose.get(n)})
    theorem_text = parts["theorem"]
    # the page's signed assumptions the theorem's variables reach, their binders before its own (agents/assumptions.py);
    # a step that states its own hypotheses is under none (`assume` None)
    under_rows, dropped = [], []
    if assume and assume.get("rows"):
        from agents import assumptions as page_assumptions
        under_rows = page_assumptions.under(assume["rows"], theorem_text, assume.get("setAside") or [])
        from agents import lean_read
        await lean_read.outlines(kernel, [theorem_text])
        put, why, dropped = page_assumptions.put_under(theorem_text, theorem, under_rows)
        if put is None:
            return None, why
        theorem_text = put
    texts = [theorem_text] + [p["decl"] for p in proposals + offers]
    offered = {n for o in offers for n in o["replaces"]["names"]}
    used = [r for r in needed(rows, texts) if not set(r["names"]) & offered]       # an offer stands in its row's place
    secs = used + offers + proposals
    body = pl.body(parts["opens"], theorem_text)
    whole = pl.page_file([{"names": s["names"], "decl": s["decl"]} for s in secs], body)
    source, copy = trivial_copy(whole, theorem) if kind == "claim" else (whole, None)
    if progress:
        await progress(f"compiling {label} (attempt {attempt}; about 10 s, longer when the kernel is busy)")
    c = await kernel.compile(source, [theorem], inspect=True, own=True)
    errors, copy_errors = split_messages(c["messages"], copy)
    missing = [m for m in errors if f"Unknown constant `{theorem}`" in str(m.get("text") or "")
               or f"Unknown constant `Page.{theorem}`" in str(m.get("text") or "")]
    errors = [m for m in errors if m not in missing]
    if errors:
        return None, "compiler errors:\n" + "\n".join(_where(m, source) for m in errors)       # every error
    # inside a declaration, as the compile reads it: only the theorem rests on `sorry`, nothing on an axiom beyond the
    # permitted ones (`admit`, `native_decide`, a `sorry` in a definition the model wrote)
    from agents import lean_shape as sh
    # the trivial copy (`<theorem>_trivial`) is code's, and its proof failing is the point of it
    own = {n: d for n, d in (c.get("own") or {}).items() if not sh.own_name(n).startswith(theorem + "_trivial")}
    beyond = sh.resting({n: d for n, d in own.items() if sh.own_name(n) != theorem}, sh.PERMITTED)
    beyond |= sh.resting({n: d for n, d in own.items() if sh.own_name(n) == theorem}, sh.PERMITTED | {"sorryAx"})
    if beyond:
        said = sorted({sh.axiom_word(a) for v in beyond.values() for a in v})
        if said == ["sorry"]:
            return None, "exactly one `sorry`, as the theorem's body"
        return None, f"forbidden: {', '.join(w for w in said if w != 'sorry')}"
    if missing or theorem not in (c.get("axioms") or {}):
        return None, (f"Lean does not find `{theorem}` by that name: declare it at the top level of your file, not inside a "
                      "namespace or under another name")
    if copy is not None and not copy_errors and not trivial_wanted:
        return None, "TRIVIAL"
    if copy is not None and copy_errors and trivial_wanted:
        return None, "NOT_TRIVIAL"           # a statement said to be trivial that its copy does not close (R-293)
    seen = c.get("inspect") or {}
    for p in proposals:                       # a new name for a signed term is that term's name
        got = reading(seen, [p["name"]])
        for dup in duplicates(rows, got):
            return None, SAME_TERM.format(new=p["name"], ref=dup["ref"], name=dup["name"])
    owners = pl.attribute(seen, source)
    for i, s in enumerate(secs):
        s["declared"] = owners.get(i) or s["names"]
    reached = set(kdecls.reach(seen, theorem))
    # a kernel that does not read declarations (one not yet deployed with kernel/decls.py) says nothing of reach: every
    # section stays, as compiled
    keep = [s for s in secs if set(s["declared"]) & reached] if seen else list(secs)
    # the kept rows in dependency order by what Lean says each uses
    for s in keep:
        s["uses"] = sorted({u for n in s["declared"] for u in (seen.get(n) or {}).get("uses", []) if u not in s["declared"]})
        s["names"] = s["declared"]
    keep = pl.order(keep) if seen else keep
    final = pl.page_file([{"names": s["names"], "decl": s["decl"]} for s in keep], body)
    proposed = []
    for s in keep:
        if s in proposals:
            # its own file: the sections it reaches, in the statement's order, then itself
            far = set(kdecls.reach(seen, s["names"])) | set(s["names"])
            own = [x for x in keep if set(x["names"]) & far and keep.index(x) <= keep.index(s)]
            proposed.append({"names": s["names"], "decl": s["decl"].strip(), "defines": s["name"],
                             "rowId": (s.get("row") or {}).get("claimId"),
                             "lean": pl.page_file([{"names": x["names"], "decl": x["decl"]} for x in own], ""),
                             **reading(seen, s["names"])})
    direct = sorted(u for u in (seen.get(theorem) or {}).get("uses", []))
    offer_out = [{"name": s["name"], "decl": s["decl"].strip(), "why": s["why"],
                  "replaces": {"claimId": s["replaces"]["claimId"], "statementId": s["replaces"]["statementId"], "ref": s["replaces"]["ref"]},
                  **reading(seen, s["names"])} for s in keep if s in offers]
    return {"lean": final, "compileSeconds": c.get("seconds"),
            "defs": [{"claimId": s["claimId"], "statementId": s["statementId"], "ref": s["ref"]} if s not in proposals and s not in offers
                     else {"proposed": s["name"]} for s in keep if s not in offers],
            "offers": offer_out,
            "proposed": proposed, "uses": direct, "reach": sorted(reached),
            "shadows": sorted({n for n in reached if (seen.get(n) or {}).get("shadows")}),
            "assumptions": [{"claimId": r["claimId"], "statementId": r["statementId"], "ref": r["ref"], "binders": r["binders"]}
                            for r in under_rows],
            **({"dropped": dropped} if dropped else {})}, None


def reading(seen: dict[str, dict], names: list[str]) -> dict:
    """What the kernel said of a definition's names, as a definition statement records it."""
    return {"decls": list(names),
            "hashes": {n: (seen.get(n) or {}).get("hash") for n in names if (seen.get(n) or {}).get("hash")},
            "kinds": {n: (seen.get(n) or {}).get("kind") for n in names if (seen.get(n) or {}).get("kind")},
            "uses": {n: [u for u in (seen.get(n) or {}).get("uses", [])] for n in names},
            "shadows": [n for n in names if (seen.get(n) or {}).get("shadows")],
            "tokens": [n for n in names if (seen.get(n) or {}).get("token")]}


def _where(m: dict, source: str) -> str:
    """An error as the model can act on it: in its own text, or in a page definition (which it did not write)."""
    line = int(m.get("line") or 0)
    secs = pl.parse(source)["sections"]
    i = pl.owner_of_line(secs, line)
    where = f"in the page's definition of {', '.join(secs[i]['names'])} (not your text)" if i is not None else ""
    return f"{m.get('line')}:{m.get('col')} {where + ': ' if where else ''}{m.get('text')}"


# ---- a definition row's own Lean ----



def names_of_others(decl: str, own: list[str], claim_id: str, state: dict) -> str | None:
    """Why a definition row may not declare these names, or None: a name beyond its own that another definition row of the
    page owns (R-199: a row declares only the notion its own words define). A name the row's own words give it stays
    allowed: two rows defining one name are a clash, the mathematician's to choose."""
    owners: dict[str, str] = {}
    for c in state.get("claims") or []:
        if c.get("kind") == "definition" and c.get("id") != claim_id:
            for n in c.get("leanNames") or ([c["leanName"]] if c.get("leanName") else []):
                owners.setdefault(n, c.get("ref") or c.get("id"))
    for r in available(state.get("definitions") or []):
        if r["claimId"] != claim_id:
            for n in r["names"]:
                owners.setdefault(n, r["ref"])
    taken = [n for n in (_stored(x) for x in pl.declared(decl)) if n in owners and n not in own]
    if not taken:
        return None
    return (f"{', '.join(f'`{n}` is {owners[n]}' + chr(39) + 's' for n in taken)} on this page: this row declares only the notion "
            "its own words define, and uses the others by name; if it is another notion, give it a name of its own")


def definition_gate(text: str, want: str | list[str], cmds: list[dict] | None = None) -> str | None:
    """Gate 4 and the shape of a definition's Lean, on what Lean's parser read (`cmds`, the outline of `text`; read here
    when not given, by a caller that asked Lean first): declarations only, nothing to prove, and the name its prose
    defines among them (a clash cannot be dodged by calling the new "dimension" `dim'`). A `sorry`, `admit` or
    `native_decide` inside a declaration is the compile's to refuse (`compile_definition`)."""
    from agents import lean_read, lean_shape as sh
    if not text.strip():
        return "write the definition's Lean: its declarations"
    cmds = lean_read.cached(text) if cmds is None else cmds
    bad = sorted({sh.word(c) for c in cmds if sh.word(c) in ("theorem", "lemma", "example", "axiom", "opaque")})
    if bad:
        return (f"a definition holds declarations only, nothing that needs a proof: remove {', '.join(bad)} (a lemma about it "
                "is a claim row of its own)")
    if any(c.get("kind") in ("namespace", "variable", "universe") for c in cmds):
        return "no namespace, variable or universe: code puts every definition in the page's namespace"
    declared = [c["name"] for c in sh.declarations(cmds) if c.get("name")]
    bad = [n for n in declared if leanid.page_name(n) is None]
    if bad:
        return NOT_PLAIN.format(name=bad[0])
    names = [_stored(n) for n in declared]
    wants = [want] if isinstance(want, str) else list(want or [])
    missing = [w for w in wants if w and w not in names]
    if missing:
        what = ", ".join(f"`{w}`" for w in missing)
        return (f"the row defines {what} (by the page's rule, from the words that name {'them' if len(missing) > 1 else 'it'}): "
                f"declare {what} under {'those names' if len(missing) > 1 else 'that name'}, and nothing that only bundles "
                f"them; your Lean declares {', '.join(names) or 'nothing by name'}")
    return None


async def compile_definition(kernel, decl: str, rows: list[dict], *, own: str | None = None) -> tuple[dict | None, str | None, dict]:
    """A definition's declarations compiled after the page rows it uses: (its reading, None, compile) or (None, the
    problem, compile). `own` leaves out the row's own earlier Lean."""
    from agents import lean_read, lean_shape as sh
    others = [r for r in rows if r["claimId"] != own]
    declared = [c["name"] for c in sh.declarations((await lean_read.outlines(kernel, [decl]))[0]) if c.get("name")]
    bad = [n for n in declared if leanid.page_name(n) is None]
    if bad:                                   # refused before the kernel and the model's money, not by the server after
        return None, NOT_PLAIN.format(name=bad[0]), {}
    names = [_stored(n) for n in declared]
    others = [r for r in others if not set(r["names"]) & set(names)]   # a clash compiles beside, never with, the other
    used = needed(others, [decl])
    secs = [{"names": r["names"], "decl": r["decl"]} for r in used] + [{"names": names, "decl": decl}]
    whole = pl.page_file(secs, "")
    c = await kernel.compile(whole, [], inspect=True, own=True)
    errors = [m for m in c.get("messages") or [] if m.get("severity") == "error"]
    if errors:
        return None, "compiler errors:\n" + "\n".join(_where(m, whole) for m in errors), c
    beyond = sh.resting(c.get("own"), sh.PERMITTED)      # inside a declaration: a `sorry`, `admit`, `native_decide`
    if beyond:
        said = sorted({sh.axiom_word(a) for v in beyond.values() for a in v})
        return None, (f"a definition holds declarations only, nothing that needs a proof: remove {', '.join(said)} (a lemma "
                      "about it is a claim row of its own)"), c
    seen = c.get("inspect") or {}
    mine = pl.attribute(seen, whole).get(len(secs) - 1) or []
    if not mine:
        return None, "Lean found no declaration in your text", c
    if any((seen.get(n) or {}).get("kind") in ("axiom", "theorem") for n in mine):
        return None, "a definition declares no axiom and no theorem", c
    uses = sorted({u for n in mine for u in (seen.get(n) or {}).get("uses", []) if u not in mine})
    return {**reading(seen, mine), "lean": whole, "usesRows": [r["claimId"] for r in used if set(r["names"]) & set(uses)],
            "compileSeconds": c.get("seconds")}, None, c


async def same_term(kernel, text: str, rows: list[dict], row: dict) -> bool:
    """Is a model's declaration by a page definition's name that definition, by the kernel's reading of
    it compiled on its own (the row left out, as a clash compiles), not by its words? False when it does not compile or
    the row has no hashes to compare."""
    if not row.get("hashes"):
        return False
    got, why, _ = await compile_definition(kernel, text, rows, own=row["claimId"])
    if got is None:
        return False
    mine = got.get("hashes") or {}
    return bool(mine) and all(kdecls.comparable(h, row["hashes"].get(n)) and h == row["hashes"].get(n) for n, h in mine.items())


def duplicates(rows: list[dict], got: dict, *, own: str | None = None) -> list[dict]:
    """Signed definitions under another name that elaborate to the same term (by code): [{ref, claimId, name, as}]."""
    out = []
    for r in rows:
        if r["claimId"] == own or not r["signed"]:
            continue
        for n, h in (got.get("hashes") or {}).items():
            for m, k in (r.get("hashes") or {}).items():
                if m != n and kdecls.comparable(h, k) and h == k:
                    out.append({"ref": r["ref"], "claimId": r["claimId"], "name": m, "as": n, "how": "the same term"})
    return out


SAME_TACTIC = "first | rfl | (intros; rfl) | (funext; rfl) | (intros; simp_all) | exact ⟨Equiv.refl _⟩ | decide"


async def same_notion(llm, kernel, decl: str, names: list[str], rows: list[dict], *, log=print, any_row: bool = False) -> list[dict]:
    """The Critic's look for the same notion under another name, one call per new definition, and the
    kernel's check of the proposition it proposes by a few cheap tactics: [{ref, claimId, name, as, how, proposition}],
    a warning in the row's detail, never a refusal. Nothing when the page signs no definition. `any_row`: compared with the rows
    given, signed or not (the page's own prose rows before a claim).
    The word check is a rule on text (R-237) that only refuses; whether two notions are the same is the compile's."""
    from agents.prompts import CRITIC_SAME_NOTION
    from agents.schemas import extract_json
    signed = [r for r in rows if (any_row or r["signed"]) and not set(r["names"]) & set(names)]
    if not signed:
        return []
    old = "\n".join(f"- {r['ref']}:\n```lean\n{r['decl'].strip()}\n```" for r in signed)
    r = await llm.chat([{"role": "user", "content": CRITIC_SAME_NOTION.format(new=decl.strip(), old=old)}], tag="critic.same-notion",
                       temperature=0.1, cache=False)
    d = extract_json(r.get("content") or "") if r.get("content") else None
    if not isinstance(d, dict) or not d.get("same"):
        return []
    row = next((x for x in signed if str(x["ref"]).lower() == str(d["same"]).strip().lower()), None)
    if row is None:
        return []
    prop = str(d.get("proposition") or "").strip()
    how = "the Critic says so; not checked"
    if prop and not re.search(r"\b(sorry|admit|axiom|native_decide)\b", prop):
        used = needed([x for x in rows if x is not row], [decl]) + [row]
        secs = [{"names": x["names"], "decl": x["decl"]} for x in pl.order(used)] + [{"names": names, "decl": decl}]
        c = await kernel.compile(pl.page_file(secs, f"example : {prop} := by\n  {SAME_TACTIC}"), [])
        if not any(m.get("severity") == "error" for m in c.get("messages") or []):
            how = "the kernel checked " + prop[:200]
    log(f"definitions: {', '.join(names)} looks like {row['ref']} ({how})")
    return [{"ref": row["ref"], "claimId": row["claimId"], "name": ", ".join(row["names"]), "as": ", ".join(names), "how": how,
             **({"proposition": prop} if prop else {}), "why": str(d.get("why") or "")}]
