"""What a compiled file declares in the namespace `Page`, read from Lean itself.

`snippet(source)` is Lean appended after a file, `parse(messages)` reads what it printed. For every top-level declaration
the file puts in `Page`:
- `kind`: def, abbrev, instance, inductive, structure, class, theorem, opaque, axiom;
- `typeHash`: of its elaborated type alone, so that two statements of the
  same fact, each with its own `sorry`, hash the same (a `sorry` is elaborated uniquely, so `hash` differs); binder names
  and the binder or `∀` form do not count;
- `hash`: of its elaborated type and value, and of its auxiliaries' (constructors, projections, `match_` and the like;
  generated theorems left out, since `eq_1` appears only when something uses it). Lean's `Expr.hash` is blind to
  bound-variable names, so `∃ a, …` and `∃ b, …` hash the same. The
  declaration's own name is not mixed in, so the same term under two names hashes the same when it does not mention
  itself. A hash is of one toolchain: `HASH_TAG` records which;
- `line`: where it is declared in the file (a derived instance at its `deriving`), so code can say which part of an
  assembled file declared it;
- `uses`: the page's top-level declarations its type and value name (its auxiliaries mapped to it), not transitively:
  the reach is a walk over these (§3.7); a page declaration the file imports (a step's stub or a definition, put in a
  module) counts by its own name, as it would pasted above the file;
- `shadows`: the bare name also names a Mathlib constant at the root or in a namespace the file opens (`Prime`);
- `token`: the name is also a token there (`π` under `open Real`), so a bare `π` still means `Real.pi`.

The main part runs after `end Page`, where the page's own names (`Name`, `List`, …) cannot shadow Lean's; the check of
names and tokens runs in a section that opens again what the file opened, so scoped notation is seen. Pure.
"""

from __future__ import annotations

import json
import logging
import re

log = logging.getLogger("stevin.kernel")

HASH_TAG = "v4.34.1"           # the default; the service tags with its own lean-toolchain

_MAIN = """
#eval show Lean.Elab.Command.CommandElabM Unit from do
  let env ← Lean.getEnv
  let page := Lean.Name.mkSimple "Page"
  -- every constant by the name its author wrote: a `private` one is `_private.<module>.0.Page.x` (2026-11-07)
  let uname : Lean.Name → Lean.Name := fun n => (Lean.privateToUserName? n).getD n
  let local_ := (env.constants.map₂.toList.map (fun (n, c) => (uname n, n, c))).filter
    (fun (u, _, _) => page.isPrefixOf u && u != page)
  let realOf : Lean.Name → Option Lean.Name := fun u => (local_.find? (·.1 == u)).map (·.2.1)
  let isTop : Lean.Name → Bool := fun n => !n.isInternalDetail &&
    (n.getPrefix == page || ((realOf n.getPrefix).isNone && (env.constants.map₂.find? n.getPrefix).isNone))
  let tops := (local_.filter (fun (u, _, _) => isTop u)).map (·.1)
  let rec ownerOf (n : Lean.Name) (fuel : Nat) : Option Lean.Name :=
    match fuel with
    | 0 => none
    | fuel + 1 =>
      if n == page || n.isAnonymous then none
      else match ownerOf n.getPrefix fuel with
        | some o => some o
        | none => if tops.contains n then some n else none
  let rel : Lean.Name → Lean.Name → String := fun p n => (n.replacePrefix p .anonymous).toString (escape := false)
  let mut out : Array Lean.Json := #[]
  for t in tops do
    let some real := realOf t | continue
    let some ci := env.find? real | continue
    let parts := ((local_.filter (fun (u, _, c) => ownerOf u 64 == some t &&
      (u == t || !(c matches .thmInfo _)))).map (fun (u, _, c) => (u, c))).toArray.qsort (fun a b => rel t a.1 < rel t b.1)
    let mut h : UInt64 := 7
    let mut uses : Array Lean.Name := #[]
    for (n, c) in parts do
      let v : UInt64 := match c.value? (allowOpaque := true) with | some e => Hashable.hash e | none => 0
      h := mixHash h (mixHash (Hashable.hash (rel t n)) (mixHash (Hashable.hash c.type) v))
      for u in c.getUsedConstantsAsSet.toList do
        if let some o := ownerOf (uname u) 64 then
          if o != t && !uses.contains o then uses := uses.push o
        else if page.isPrefixOf (uname u) && !(uname u).isInternalDetail && (realOf (uname u)).isNone then
          -- a page declaration the file imports (a step's stub, a definition, as modules): used by its name
          if !uses.contains (uname u) then uses := uses.push (uname u)
    let kind :=
      if Lean.isClass env real then "class"
      else if Lean.isStructure env real then "structure"
      else match ci with
        | .inductInfo _ => "inductive"
        | .thmInfo _ => "theorem"
        | .axiomInfo _ => "axiom"
        | .opaqueInfo _ => "opaque"
        | .defnInfo _ =>
          if Lean.Meta.isInstanceCore env real then "instance"
          else if Lean.getReducibilityStatusCore env real == .reducible then "abbrev" else "def"
        | _ => "other"
    let line ← match ← Lean.Elab.Command.liftCoreM (Lean.findDeclarationRanges? real) with
      | some r => pure r.range.pos.line
      | none => pure 0
    out := out.push (Lean.Json.mkObj [("name", Lean.toJson (rel page t)), ("kind", Lean.toJson kind),
      ("hash", Lean.toJson (toString h)), ("typeHash", Lean.toJson (toString (Hashable.hash ci.type))),
      ("line", Lean.toJson line), ("uses", Lean.toJson ((uses.map (rel page)).qsort (· < ·))),
      ("private", Lean.toJson (Lean.isPrivateName real))])
  Lean.logInfo m!"STEVIN-INSPECT {(Lean.Json.arr out).compress}"
"""

_NAMES = """
#eval show Lean.Elab.Command.CommandElabM Unit from do
  let env ← Lean.getEnv
  let page := Lean.Name.mkSimple "Page"
  let opens := (← Lean.Elab.Command.getScope).openDecls
  let mut out : Array Lean.Json := #[]
  for (t, _) in env.constants.map₂.toList do
    if t.getPrefix == page && !t.isInternalDetail then
      let short := t.replacePrefix page .anonymous
      let shadows := env.contains short || opens.any (fun d => match d with
        | .simple ns _ => ns != page && env.contains (ns ++ short) | _ => false)
      let token := ((Lean.Parser.getTokenTable env).find? t.lastComponentAsString).isSome
      if shadows || token then
        out := out.push (Lean.Json.mkObj [("name", Lean.toJson (short.toString (escape := false))),
          ("shadows", Lean.toJson shadows), ("token", Lean.toJson token)])
  Lean.logInfo m!"STEVIN-NAMES {(Lean.Json.arr out).compress}"
"""

_OWN = """
#eval show Lean.Elab.Command.CommandElabM Unit from do
  let env ← Lean.getEnv
  let uname : Lean.Name → Lean.Name := fun n => (Lean.privateToUserName? n).getD n
  let mut out : Array Lean.Json := #[]
  for (n, ci) in env.constants.map₂.toList do
    let u := uname n
    if u.isInternalDetail || u.isInternal then continue
    if ci matches .ctorInfo _ || ci matches .recInfo _ then continue
    if Lean.isAuxRecursor env n || Lean.isNoConfusion env n || (env.getProjectionFnInfo? n).isSome then continue
    let some r ← Lean.Elab.Command.liftCoreM (Lean.findDeclarationRanges? n) | continue
    let ax ← Lean.Elab.Command.liftCoreM (Lean.collectAxioms n)
    let kind := match ci with
      | .thmInfo _ => "theorem" | .axiomInfo _ => "axiom" | .opaqueInfo _ => "opaque" | .defnInfo _ => "def"
      | .inductInfo _ => "inductive" | .ctorInfo _ => "constructor" | .recInfo _ => "recursor" | .quotInfo _ => "quot"
    out := out.push (Lean.Json.mkObj [("name", Lean.toJson (u.toString (escape := false))), ("kind", Lean.toJson kind),
      ("axioms", Lean.toJson ((ax.map (·.toString)).qsort (· < ·))), ("line", Lean.toJson r.range.pos.line),
      ("typeHash", Lean.toJson (toString (Hashable.hash ci.type))), ("private", Lean.toJson (Lean.isPrivateName n))])
  Lean.logInfo m!"STEVIN-OWN {(Lean.Json.arr out).compress}"
  -- every constant outside the file that the file's own code refers to, its internal auxiliaries' (a macro's, an
  -- elab's) included, by the line of the declaration that refers to it (0 when Lean keeps no range for it)
  let mut refs : Array Lean.Json := #[]
  for (n, ci) in env.constants.map₂.toList do
    let used := ci.getUsedConstantsAsSet.toList.filter (fun u => (env.constants.map₂.find? u).isNone)
    if used.isEmpty then continue
    let line ← match ← Lean.Elab.Command.liftCoreM (Lean.findDeclarationRanges? n) with
      | some r => pure r.range.pos.line
      | none => pure 0
    refs := refs.push (Lean.Json.mkObj [("line", Lean.toJson line), ("refs", Lean.toJson (used.map (·.toString)))])
  Lean.logInfo m!"STEVIN-REFS {(Lean.Json.arr refs).compress}"
"""

# The page's declarations of the `Parts.*` modules a file imports (a step's own module, its stubs, the definitions):
# what a modules assembly declares outside its solution file, which `_MAIN` (the file's own constants) cannot see. By
# the name its author wrote, with the module it is in, whether it is `private`, and its type's hash as `_MAIN` hashes
# a type, so a step is compared by the same hash wherever it was compiled.
_IMPORTED = """
#eval show Lean.Elab.Command.CommandElabM Unit from do
  let env ← Lean.getEnv
  let page := Lean.Name.mkSimple "Page"
  let parts := Lean.Name.mkSimple "Parts"
  let uname : Lean.Name → Lean.Name := fun n => (Lean.privateToUserName? n).getD n
  let mut out : Array Lean.Json := #[]
  for i in [0:env.header.moduleNames.size] do
    let m := env.header.moduleNames[i]!
    if !parts.isPrefixOf m then continue
    for n in env.header.moduleData[i]!.constNames do
      let u := uname n
      if u.getPrefix != page || u.isInternalDetail then continue
      let some ci := env.find? n | continue
      let kind := match ci with
        | .thmInfo _ => "theorem" | .axiomInfo _ => "axiom" | .opaqueInfo _ => "opaque"
        | .inductInfo _ => "inductive" | .defnInfo _ => "def" | _ => "other"
      out := out.push (Lean.Json.mkObj [("name", Lean.toJson ((u.replacePrefix page .anonymous).toString (escape := false))),
        ("module", Lean.toJson m.toString), ("kind", Lean.toJson kind),
        ("typeHash", Lean.toJson (toString (Hashable.hash ci.type))), ("private", Lean.toJson (Lean.isPrivateName n))])
  Lean.logInfo m!"STEVIN-IMPORTED {(Lean.Json.arr out).compress}"
"""

_IN = re.compile(r"\bin\b")
_MARK = re.compile(r"^STEVIN-(INSPECT|NAMES) (.*)$", re.S)
_OWN_MARK = re.compile(r"^STEVIN-OWN (.*)$", re.S)
_REFS_MARK = re.compile(r"^STEVIN-REFS (.*)$", re.S)
_IMPORTED_MARK = re.compile(r"^STEVIN-IMPORTED (.*)$", re.S)


def opens(source: str) -> list[str]:
    """The namespaces a file opens (`open Real Nat`), `open … in` and `open X (y)` left out, `open scoped X`
    read as `X`. A rule on text (R-237):
    the kernel writes its snippets with the file's `open`s before any outline of the file exists; Lean elaborates the
    snippets, and a namespace read wrong fails there, never accepts (R-253). Tests: tests/test_decls.py."""
    seen: list[str] = []
    for ns in _opened(source):
        if ns not in seen and ns != "Page" and not ns.startswith("scoped"):
            seen.append(ns)
    return seen


def _opened(source: str) -> list[str]:
    """The words after each `open` that starts a line, read line by line in one pass: `open` alone on its line takes
    the next line that is not blank; a line holding `(` or the word `in` opens nothing."""
    words: list[str] = []
    lines = source.split("\n")
    for i, line in enumerate(lines):
        s = line.lstrip()
        if not s.startswith("open"):
            continue
        rest = s[4:]
        if rest.strip():
            if not rest[0].isspace():           # `openX`: another word
                continue
            body = rest
        else:                                   # `open` alone: its namespaces on the next line that is not blank
            body = next((l for l in lines[i + 1:] if l.strip()), "")
        if "(" not in body and not _IN.search(body):
            words += body.split()
    return words


def _sole(texts: list[str], mark: re.Pattern, kind: str) -> re.Match | None:
    """The one message of a kind: None when there is none, or when there are two. A model's file runs before the
    snippets and can print an answer in their form; what Lean's tools report about such a file is untrusted (it may
    guide, gate or refuse, never accept, `4-proof/proof-search.md`), and two answers of one kind are taken as none, a
    finding for the central log."""
    hits = [m for t in texts if (m := mark.match(t.strip()))]
    if len(hits) > 1:
        log.warning("finding: %d answers of the kind %s in one compile: none taken (a file printed one itself)",
                    len(hits), kind)
        return None
    return hits[0] if hits else None


def snippet(source: str) -> str:
    """Lean to append after `source` (after its `end Page`, before any `#print axioms`)."""
    ns = opens(source)
    names = "\nsection\n" + (f"open {' '.join(ns)}\n" if ns else "") + _NAMES + "end\n"
    return _MAIN + names + _IMPORTED


def marker(text: str) -> bool:
    """A message that is the snippet's output, never shown to a model as a compiler message."""
    return text.startswith(("STEVIN-INSPECT ", "STEVIN-NAMES ", "STEVIN-OWN ", "STEVIN-REFS ", "STEVIN-IMPORTED "))


def own_snippet() -> str:
    """Lean to append after a file: every declaration the file itself adds, in any namespace or none, `private` ones by
    the name their author wrote, with the axioms it rests on (`Lean.collectAxioms`). Left out: what Lean generates
    beside a declaration (constructors, recursors, `noConfusion`, structure projections, internal names), so the list is
    what the file wrote. A name the file only meant to declare, and Lean did not, is not in it."""
    return _OWN


def parse_own(texts: list[str], *, tag: str = HASH_TAG) -> dict[str, dict] | None:
    """{full name: {kind, axioms, line, typeHash, private}} from the messages' texts; None when the snippet printed
    nothing (the file stopped Lean before it)."""
    if (m := _sole(texts, _OWN_MARK, "own")) is None:
        return None
    try:
        data = json.loads(m.group(1))
    except json.JSONDecodeError:
        return None
    return {d["name"]: {"kind": d["kind"], "axioms": list(d["axioms"]), "line": int(d.get("line") or 0),
                            "typeHash": f"{tag}:{d['typeHash']}", "private": bool(d.get("private"))} for d in data}


def parse_imported(texts: list[str], *, tag: str = HASH_TAG) -> dict[str, dict] | None:
    """{name relative to Page: {module, kind, typeHash, private}} of the `Parts.*` modules the file imports (`_IMPORTED`);
    {} for a file that imports none, None when the snippet printed nothing (the file stopped Lean before it). Two
    modules may each have a `private` declaration of one name: the first is kept, and a public one wins over both."""
    if (m := _sole(texts, _IMPORTED_MARK, "imported")) is None:
        return None
    try:
        data = json.loads(m.group(1))
    except json.JSONDecodeError:
        return None
    out: dict[str, dict] = {}
    for d in data:
        if d["name"] in out and (d.get("private") or not out[d["name"]]["private"]):
            continue
        out[d["name"]] = {"module": d["module"], "kind": d["kind"], "typeHash": f"{tag}:{d['typeHash']}",
                          "private": bool(d.get("private"))}
    return out


def parse_refs(texts: list[str]) -> list[dict] | None:
    """[{line, refs}]: every constant outside the file that the file's own declarations refer to, their internal
    auxiliaries (what a `macro` or an `elab` elaborates to) included, by the line of the declaration that refers to it
    (0 when Lean keeps no range): what code asks when it refuses a reference (`IO.Process`, `Lean.Kernel`), instead of
    reading the text for words. None when the snippet printed nothing."""
    if (m := _sole(texts, _REFS_MARK, "refs")) is None:
        return None
    try:
        return [{"line": int(d.get("line") or 0), "refs": sorted(d.get("refs") or [])} for d in json.loads(m.group(1))]
    except (json.JSONDecodeError, AttributeError, TypeError):
        return None


def parse(texts: list[str], *, tag: str = HASH_TAG, private: bool = False) -> dict[str, dict]:
    """{name: {kind, hash, uses, shadows, token}} from the messages' texts; {} when the snippet printed nothing.
    A `private` declaration (Lean names it `_private.<module>.0.Page.x`; unfolded, what a proof uses through a private
    helper would be lost) is folded by default: its own uses go to every declaration that
    uses it, transitively, and it is left out. `private=True` keeps it, marked `"private": True`."""
    found: dict[str, dict] = {}
    names: list[dict] = []
    marks = [m for t in texts if (m := _MARK.match(t.strip()))]
    for kind in ("INSPECT", "NAMES"):
        if (n := sum(m.group(1) == kind for m in marks)) > 1:
            log.warning("finding: %d answers of the kind %s in one compile: none taken (a file printed one itself)",
                        n, kind.lower())
            return {}
    for m in marks:
        try:
            data = json.loads(m.group(2))
        except json.JSONDecodeError:
            continue
        if m.group(1) == "INSPECT":
            for d in data:
                found[d["name"]] = {"kind": d["kind"], "hash": f"{tag}:{d['hash']}", "uses": list(d["uses"]),
                                    "line": int(d.get("line") or 0), "shadows": False, "token": False,
                                    "private": bool(d.get("private")),
                                    **({"typeHash": f"{tag}:{d['typeHash']}"} if d.get("typeHash") else {})}
        else:
            names = data
    for d in names:
        if d["name"] in found:
            found[d["name"]]["shadows"] = bool(d["shadows"])
            found[d["name"]]["token"] = bool(d["token"])
    if private:
        return found
    hidden = {n for n, d in found.items() if d["private"]}

    def through(n: str, seen: set[str]) -> list[str]:
        out: list[str] = []
        for u in found[n]["uses"]:
            if u in hidden:
                if u not in seen:
                    seen.add(u)
                    out += through(u, seen)
            elif u not in out:
                out.append(u)
        return out
    for n in found:
        if n not in hidden:
            found[n]["uses"] = sorted(set(through(n, set())))
    return {n: {k: v for k, v in d.items() if k != "private"} for n, d in found.items() if n not in hidden}


def reach(inspect: dict[str, dict], start: str | list[str]) -> list[str]:
    """Every page declaration `start` reaches, transitively, through `uses` (§3.7); `start` itself left out."""
    todo = [start] if isinstance(start, str) else list(start)
    seen: set[str] = set(todo)
    out: list[str] = []
    while todo:
        n = todo.pop()
        for u in (inspect.get(n) or {}).get("uses", []):
            if u not in seen:
                seen.add(u)
                out.append(u)
                todo.append(u)
    return sorted(out)


def comparable(a: str | None, b: str | None) -> bool:
    """Two hashes say something about each other only when the same toolchain made them."""
    return bool(a and b) and a.split(":", 1)[0] == b.split(":", 1)[0]
