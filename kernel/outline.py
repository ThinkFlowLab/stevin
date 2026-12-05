"""The top level of Lean files, read by Lean's own parser.

`program(texts, preludes)` is a Lean file that imports Mathlib and, for each text, runs Lean's command parser over it,
without elaborating it: every top-level command with its syntax kind, the name its `declId` declares (if any), where it
begins and ends (line, column; Lean's own positions, so a docstring and an attribute belong to their declaration and a
`/- … end Page … -/` is a comment, never a command), and whether it parsed without error. The commands that change how
later text parses (`namespace`, `section`, `end`, `open`, `notation`, `macro`, `syntax`, …) are elaborated as they come,
so that a part's own notation and the toolkit's tactic macros parse; each text starts from a fresh state. `preludes`
gives each text the files read before it, their commands' effect kept and their outline discarded: the plan's toolkit,
whose macros a prover's file uses (without it such a file does not parse).

A declaration (`declaration`, Mathlib's `lemma`, and either behind `open … in`, which adds `"in": true`) also has:
- `keyword`: `theorem`, `lemma`, `definition`, `abbrev`, `instance`, `example`, `structure`, `inductive`, `axiom`, …;
- `modifiers`: `private`, `protected`, `noncomputable`, `unsafe`, `partial`, `nonrec` as written; `doc`: a docstring;
  `attributes`: the span of each attribute instance (`simp`, `local instance`); `visibility`: the span of its
  `private` (or `public`), `null` without one; `protected` is a modifier of its own after it, in `modifiers`; `visAt`:
  the byte offset where a visibility modifier goes (after the docstring and the attributes, before `protected`,
  `noncomputable`, `unsafe` or `partial`, else at the keyword);
- `universes`: the names of an explicit universe list on its name (`claim_x.{u, v}`), which `name` leaves out;
- spans, `[start, end)` byte offsets into the text (`text_of` reads one): `id` (the name with its universe list), `sig`
  (binders and type), `binders`, `type` (after the colon), `val` (from its `:=`, or the equations), `body` (the term
  after `:=`), `cmd` (the whole command, modifiers included); a span Lean has no syntax for is `null`;
- `sorryBody`: `term` for `:= sorry`, `tactic` for `:= by sorry` (one tactic, `sorry`), else empty; `sorryInSig`: a
  `sorry` (a term, or the tactic in a `by` block) or an `admit` in its binders or type; `holes`: how many `sorry` and `admit` its value has, `admits` how many `admit`; `binderGroups`: each binder group of
  its signature, with its `kind` (`explicitBinder`, `instBinder`, …), its `names` and the span of its `type`; `kw`: the span of its keyword (where code writes `theorem` for `lemma`, or
  `noncomputable` before `def`).

A `macro`, `elab` or `syntax` command has `category` (the syntax category it extends, `tactic`) and `atoms` (the
string atoms of its pattern, its keywords); a `macro_rules` or `elab_rules` has `categories` (each alternative's
quotation, `Tactic`) and `atoms` (the first atom each alternative matches). `attrKind`: `local` or `scoped`, as
written; `pattern`: the span of a `macro`'s, `elab`'s or `syntax`'s pattern. A `namespace`, `section`, `noncomputable
section` or `end` has `label`, the name it opens or closes ("" for none). Behind `open … in`, `innerKind` is the
kind of the command it opens for.

Run through the kernel's `/compile` like any file (one Mathlib import for a whole batch: hundreds of files in under a
minute). `parse(messages)` reads what it printed. Pure: no subprocess here."""

from __future__ import annotations

import functools
import json
import logging
import re

MARK = "STEVIN-OUTLINE"

_PROGRAM = r'''import Mathlib

open Lean Elab Command in
def stevinSpan (s : Syntax) : Json :=
  match s.getPos?, s.getTailPos? with
  | some a, some b => toJson [a.byteIdx, b.byteIdx]
  | _, _ => Json.null

open Lean Elab Command in
partial def stevinFindKind (s : Syntax) (ks : Array SyntaxNodeKind) : Option Syntax :=
  s.getArgs.find? (fun c => ks.contains c.getKind)

open Lean Elab Command in
def stevinSorryBody (b : Syntax) : String :=
  if b.isOfKind ``Lean.Parser.Term.sorry then "term"
  else if b.isOfKind ``Lean.Parser.Term.byTactic then
    let seq := b[1][0]
    let tacs := if seq.isOfKind ``Lean.Parser.Tactic.tacticSeqBracketed then seq[1].getSepArgs else seq[0].getSepArgs
    if tacs.size == 1 && tacs[0]!.isOfKind ``Lean.Parser.Tactic.tacticSorry then "tactic" else ""
  else ""

open Lean Elab Command in
partial def stevinAtoms (s : Syntax) : Array String :=
  if s.isOfKind ``Lean.Parser.Term.attributes || s.isOfKind ``Lean.Parser.Command.docComment then #[]
  else if s.isAtom then #[s.getAtomVal]
  else s.getArgs.foldl (fun acc c => acc ++ stevinAtoms c) #[]

open Lean Elab Command in
partial def stevinHoles (s : Syntax) : Nat :=
  (if s.isOfKind ``Lean.Parser.Term.sorry || s.isOfKind ``Lean.Parser.Tactic.tacticSorry
      || s.isOfKind ``Lean.Parser.Tactic.tacticAdmit then 1 else 0)
  + s.getArgs.foldl (fun n c => n + stevinHoles c) 0

open Lean Elab Command in
partial def stevinAdmits (s : Syntax) : Nat :=
  (if s.isOfKind ``Lean.Parser.Tactic.tacticAdmit then 1 else 0) + s.getArgs.foldl (fun n c => n + stevinAdmits c) 0

open Lean Elab Command in
def stevinBinders (bs : Syntax) : List Json :=
  bs.getArgs.toList.map fun g =>
    let ty := if g.isOfKind ``Lean.Parser.Term.instBinder then g[2]
      else if g[2].getNumArgs >= 2 then g[2][1] else Syntax.missing
    Json.mkObj [("kind", toJson (g.getKind.toString.replace "Lean.Parser.Term." "")),
      ("names", toJson (g[1].getArgs.toList.filterMap (fun i => if i.isIdent then some (i.getId.toString (escape := false))
        else if i.isAtom then some i.getAtomVal else none))),
      ("type", stevinSpan ty), ("span", stevinSpan g)]

open Lean Elab Command in
partial def stevinDecl (stx : Syntax) : List (String × Json) :=
  -- `open … in <cmd>`: what the inner command declares
  if stx.isOfKind ``Lean.Parser.Command.in then
    stevinDecl stx[2] ++ [("in", toJson true)]
  else
    let (mods, d, kw) :=
      if stx.isOfKind ``Lean.Parser.Command.declaration then (stx[0], stx[1], stx[1].getKind.toString.replace "Lean.Parser.Command." "")
      else if stx.getKind.toString == "lemma" then (stx[0], stx[1], "lemma")
      else (Syntax.missing, Syntax.missing, "")
    if kw == "" then [] else
    let atoms := (stevinAtoms mods).toList
    let attrs := match mods.find? (·.isOfKind ``Lean.Parser.Term.attributes) with
      | some a => (a[1].getSepArgs.map stevinSpan).toList
      | none => ([] : List Json)
    let doc := (mods.find? (·.isOfKind ``Lean.Parser.Command.docComment)).isSome
    let idS := (stevinFindKind d #[``Lean.Parser.Command.declId]).getD Syntax.missing
    let univs := if idS.isMissing then [] else (idS[1].getArgs.foldl (fun acc s => acc ++ s.getArgs) #[]).filterMap (fun u => if u.isIdent then some u.getId.toString else none) |>.toList
    let sig := (stevinFindKind d #[``Lean.Parser.Command.declSig, ``Lean.Parser.Command.optDeclSig]).getD Syntax.missing
    let ty := if sig.isMissing then Syntax.missing else match sig[1].getArgs.find? (·.isOfKind ``Lean.Parser.Term.typeSpec) with
      | some t => t[1] | none => if sig[1].isOfKind ``Lean.Parser.Term.typeSpec then sig[1][1] else Syntax.missing
    let val := (stevinFindKind d #[``Lean.Parser.Command.declValSimple, ``Lean.Parser.Command.declValEqns, ``Lean.Parser.Command.whereStructInst]).getD Syntax.missing
    let body := if val.isOfKind ``Lean.Parser.Command.declValSimple then val[1] else Syntax.missing
    let kwS := match d.getArgs.find? (fun c => c.isAtom) with | some a => a | none => Syntax.missing
    -- a hole in the signature, whether a term `sorry`, a `by sorry` or an `admit` inside it
    let sigSorry := stevinHoles sig != 0
    -- `declModifiers`: docstring, attributes, visibility (`private`), `protected`, `noncomputable`, `unsafe`,
    -- `partial`/`nonrec`, in that order
    let visS := if mods.getNumArgs > 2 then mods[2] else Syntax.missing
    let visAt : Json := match ((mods.getArgs.extract 3 mods.getNumArgs).findSome? (·.getPos?)) <|> kwS.getPos? with
      | some p => toJson p.byteIdx
      | none => Json.null
    [("keyword", toJson kw), ("modifiers", toJson atoms), ("attributes", toJson attrs), ("doc", toJson doc),
     ("visibility", stevinSpan visS), ("visAt", visAt),
     ("kw", stevinSpan kwS), ("sorryInSig", toJson sigSorry), ("holes", toJson (stevinHoles val)), ("admits", toJson (stevinAdmits val)),
     ("binderGroups", toJson (if sig.isMissing then [] else stevinBinders sig[0])),
     ("universes", toJson univs), ("id", stevinSpan idS), ("sig", stevinSpan sig), ("binders", stevinSpan sig[0]), ("type", stevinSpan ty),
     ("val", stevinSpan val), ("body", stevinSpan body), ("sorryBody", toJson (stevinSorryBody body)), ("cmd", stevinSpan stx)]

open Lean Elab Command in
partial def stevinStrAtoms (s : Syntax) : Array String :=
  if s.isAtom then (if s.getAtomVal.startsWith "\"" then #[s.getAtomVal] else #[])
  else if s.isOfKind ``Lean.Parser.Command.macroRhs || s.isOfKind ``Lean.Parser.Term.quot then #[]
  else s.getArgs.foldl (fun acc c => acc ++ stevinStrAtoms c) #[]

open Lean Elab Command in
partial def stevinFirstAtom (s : Syntax) : Option String :=
  if s.isAtom then some s.getAtomVal else s.getArgs.findSome? stevinFirstAtom

open Lean Elab Command in
partial def stevinMeta (stx : Syntax) : List (String × Json) :=
  let k := stx.getKind
  if k == ``Lean.Parser.Command.in then
    stevinMeta stx[2] ++ [("innerKind", toJson (stx[2].getKind.toString.replace "Lean.Parser.Command." ""))]
  else if k == ``Lean.Parser.Command.macro || k == ``Lean.Parser.Command.elab || k == ``Lean.Parser.Command.syntax then
    let tail := stx.getArgs.find? (fun (c : Syntax) => c.isOfKind ``Lean.Parser.Command.macroTail || c.isOfKind ``Lean.Parser.Command.elabTail)
    let cat := match tail with
      | some t => t[1].getId.toString
      | none => match (stx.getArgs.toList.dropWhile (fun (c : Syntax) => !(c.isAtom && c.getAtomVal == ":"))).drop 1 with
        | c :: _ => c.getId.toString
        | [] => ""
    [("category", toJson cat), ("atoms", toJson (stevinStrAtoms stx[7]).toList), ("attrKind", toJson (stevinAtoms stx[2]).toList),
     ("pattern", stevinSpan stx[7])]
  else if k == ``Lean.Parser.Command.macro_rules || k == ``Lean.Parser.Command.elab_rules then
    let alts := (stx.find? (·.isOfKind ``Lean.Parser.Term.matchAlts)).map (·[0].getArgs) |>.getD #[]
    let lhs := alts.filterMap (fun a => (a[1].getArgs.foldl (fun acc s => acc ++ s.getArgs) #[])[0]?)
    let cats := lhs.map (fun q => (q.getKind.toString.replace "Lean.Parser." "").replace ".quot" "")
    let heads := lhs.filterMap (fun q => q[1]? >>= stevinFirstAtom)
    [("categories", toJson cats.toList), ("atoms", toJson heads.toList), ("attrKind", toJson (stevinAtoms stx[2]).toList)]
  else if k == ``Lean.Parser.Command.namespace || k == ``Lean.Parser.Command.section
      || k.toString == "Lean.Parser.Command.noncomputableSection" || k == ``Lean.Parser.Command.end then
    let label := match stx.getArgs.findSome? (fun (c : Syntax) =>
        if c.isIdent then some c else c.getArgs.find? (·.isIdent)) with
      | some i => i.getId.toString (escape := false)
      | none => ""
    [("label", toJson label)]
  else []

open Lean Elab Command in
def stevinOutline (src : String) (keep : Bool := true) : CommandElabM Json := do
  let saved ← get
  let inputCtx := Parser.mkInputContext src "<part>"
  let fm := inputCtx.fileMap
  let (_, s0, _) ← Parser.parseHeader inputCtx
  let mut st := s0
  let mut out : Array Json := #[]
  let shapes := #["Lean.Parser.Command.namespace", "Lean.Parser.Command.end", "Lean.Parser.Command.section",
    "Lean.Parser.Command.noncomputableSection", "Lean.Parser.Command.open", "Lean.Parser.Command.notation",
    "Lean.Parser.Command.mixfix", "Lean.Parser.Command.macro", "Lean.Parser.Command.syntax",
    "Lean.Parser.Command.macro_rules", "Lean.Parser.Command.syntaxAbbrev", "Lean.Parser.Command.elab",
    "Lean.Parser.Command.elab_rules", "Lean.Parser.Command.syntaxCat"]
  for _ in [0:100000] do
    let env ← getEnv
    let scope ← getScope
    let (stx, st', msgs) := Parser.parseCommand inputCtx
      { env := env, options := scope.opts, currNamespace := scope.currNamespace, openDecls := scope.openDecls } st {}
    if Parser.isTerminalCommand stx then break
    if st'.pos == st.pos then break
    st := st'
    let some a := stx.getPos? | continue
    let b := (stx.getTailPos?).getD a
    let k := stx.getKind.toString
    if shapes.contains k then
      -- elaborated as the text's own: Lean resolves a command's positions (a message, a "Try this" hint) against
      -- the context's file, and an offset into the text read against this program's source can fall inside a
      -- multi-byte character, where `String.Slice.pos!` panics (the read runs with LEAN_ABORT_ON_PANIC=1)
      try withReader (fun ctx => { ctx with fileMap := fm, fileName := "<part>" }) (elabCommand stx) catch _ => pure ()
    let name := match stx.find? (·.isOfKind ``Lean.Parser.Command.declId) with
      | some d => d[0].getId.toString (escape := false)
      | none => ""
    let pa := fm.toPosition a
    let pb := fm.toPosition b
    out := out.push (Json.mkObj ([("kind", toJson (k.replace "Lean.Parser.Command." "")), ("name", toJson name),
      ("from", toJson [pa.line, pa.column]), ("to", toJson [pb.line, pb.column]), ("error", toJson msgs.hasErrors)]
      ++ stevinDecl stx ++ stevinMeta stx))
  if keep then set saved
  return Json.arr out
'''


@functools.lru_cache(maxsize=4096)
def _lit(s: str) -> str:
    # kept: a toolkit is the prelude of every text of an assembly, and is written once per command that reads it
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t").replace("\r", "") + '"'


# what one `program` may weigh as the request that carries it (JSON, every non-ASCII character escaped): under the
# kernel's limit on a request's body (`service.REQUEST_MAX_BYTES`, 4 MiB), with room for the request's other fields
BATCH_BYTES = 3 * 1024 * 1024


@functools.lru_cache(maxsize=4096)
def _weight(s: str) -> int:
    return len(json.dumps(s)) + 64


def _weights(pre: list[str]) -> int:
    return sum(_weight(p) for p in pre)


def batches(texts: list[str], preludes: dict[int, list[str]] | None = None, *, most: int = 60,
            limit: int = BATCH_BYTES) -> list[list[int]]:
    """The indices of `texts` in runs read by one `program` each: at most `most` texts, and a program under `limit`
    bytes as the request sends it (texts next to each other with the same preludes share them, as `program` writes
    them). A text that is over the limit by itself is a run of its own, which the kernel refuses and the caller says."""
    pre = preludes or {}
    base = _weight(_PROGRAM)
    out: list[list[int]] = []
    size = base
    for i, t in enumerate(texts):
        same = bool(out) and list(pre.get(i, [])) == list(pre.get(out[-1][-1], []))
        group = 256 + _weights(pre.get(i, []))         # a command of its own: its preludes written once
        cost = _weight(t) + (0 if same else group)
        if out and len(out[-1]) < most and size + cost <= limit:
            out[-1].append(i)
            size += cost
        else:
            out.append([i])
            size = base + _weight(t) + group
    return out


def program(texts: list[str], preludes: dict[int, list[str]] | None = None) -> str:
    """One Lean file that prints the outline of each text (`MARK <i> <json>`), after reading its preludes.

    Texts next to each other with the same preludes share one command: the preludes are read once, and each text is
    read from the state they leave, as if it had read them itself. Written once per text, the plan's toolkit (of
    100 KB and more, in as many versions as the plan was extended) made one batch hundreds of MB, far over what the
    kernel accepts in a request. A text whose read throws is left without an outline, as a command of its own would
    be, and the others in its command are still read."""
    pre = preludes or {}
    groups: list[list[int]] = []
    for i in range(len(texts)):
        if groups and list(pre.get(i, [])) == list(pre.get(groups[-1][0], [])):
            groups[-1].append(i)
        else:
            groups.append([i])
    out = [_PROGRAM]
    for g in groups:
        out.append("\nopen Lean Elab Command in\n#eval show CommandElabM Unit from do\n  let saved ← get\n")
        out += [f"  let _ ← stevinOutline {_lit(p)} false\n" for p in pre.get(g[0], [])]
        out.append("  let base ← get\n")
        out += [f"  let j{i} ← (try (some <$> stevinOutline {_lit(texts[i])}) catch _ => pure none)\n  set base\n" for i in g]
        out.append("  set saved\n")
        out += [f"  if let some j := j{i} then logInfo m!\"{MARK} {i} {{j.compress}}\"\n" for i in g]
    return "".join(out)


_LINE = re.compile(rf"^{MARK} (\d+) (.*)$", re.S)


def parse(messages: list[dict]) -> dict[int, list[dict]]:
    """{text index: [{kind, name, from: [line, col], to: [line, col], error}]} from the compile's messages."""
    out: dict[int, list[dict]] = {}
    twice: set[int] = set()
    for m in messages:
        hit = _LINE.match(str(m.get("text") or m.get("data") or ""))
        if hit:
            i = int(hit.group(1))
            if i in out:
                twice.add(i)
            out[i] = json.loads(hit.group(2))
    for i in twice:
        # two outlines of one text: none taken, as any answer of Lean's tools given twice (kernel/decls.py)
        logging.getLogger("stevin.kernel").warning("finding: two outlines of text %d in one compile: none taken", i)
        del out[i]
    return out


def text_of(text: str, span: list[int] | None) -> str:
    """The text a span covers (Lean counts bytes of UTF-8, Python characters); "" for no span."""
    if not span:
        return ""
    return text.encode()[span[0]:span[1]].decode()


def char_at(text: str, offset: int) -> int:
    """The character index of a byte offset Lean reported."""
    return len(text.encode()[:offset].decode())


def declaring(commands: list[dict], name: str, keywords: tuple[str, ...] = ()) -> dict | None:
    """The command that declares `name` (as written, relative to the namespace it is in), of one of `keywords` if
    given; None when no command does, or when two do."""
    hits = [c for c in commands if c.get("name") == name and (not keywords or c.get("keyword") in keywords)]
    return hits[0] if len(hits) == 1 else None
