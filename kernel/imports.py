"""Which modules a Lean file imports, read by Lean's own header parser (R-235).

`program(texts)` is a Lean file that imports `Lean` only, never Mathlib, so it starts in a second or two and holds little
memory, and for each text runs `Lean.Parser.parseHeader` over it: the modules its header imports (`import`, `public
import`, `meta import`, `import all`), whether the header opens with `module`, and whether it parsed without error.
Nothing is elaborated, so a text whose own commands the parser does not know (a repository's `problem`) is still read:
only the header is parsed. Run through the kernel's `/compile` like any file; `parse(messages)` reads what it printed.
Pure: no subprocess here."""

from __future__ import annotations

import json
import re

MARK = "STEVIN-IMPORTS"

_PROGRAM = r'''import Lean
open Lean

partial def stevinImportNodes (s : Syntax) : Array Syntax :=
  if s.isOfKind `Lean.Parser.Module.import then #[s] else s.getArgs.foldl (fun acc a => acc ++ stevinImportNodes a) #[]

partial def stevinHasAtom (s : Syntax) (a : String) : Bool :=
  match s with
  | .atom _ v => v == a
  | _ => s.getArgs.any (stevinHasAtom · a)

def stevinImports (src : String) : IO Json := do
  let inputCtx := Parser.mkInputContext src "<part>"
  let (hdr, _, msgs) ← Parser.parseHeader inputCtx
  let names := (stevinImportNodes hdr).filterMap fun i => (i.find? (·.isIdent)).map (·.getId.toString (escape := false))
  return Json.mkObj [("imports", toJson names), ("module", toJson (stevinHasAtom hdr "module")),
    ("error", toJson msgs.hasErrors)]
'''


def program(texts: list[str]) -> str:
    """One Lean file that prints, for each text, `STEVIN-IMPORTS <i> {imports, module, error}`."""
    out = [_PROGRAM]
    for i, t in enumerate(texts):
        out.append(f'\n#eval show IO Unit from do\n  let j ← stevinImports {json.dumps(t, ensure_ascii=False)}\n'
                   f'  IO.println s!"{MARK} {i} {{j.compress}}"\n')
    return "".join(out)


_LINE = re.compile(rf"^{MARK} (\d+) (.*)$", re.S)


def parse(messages: list[dict]) -> dict[int, dict]:
    """{text index: {imports: [module], module: bool, error: bool}} from the compile's messages; a text printed twice is
    taken from neither, as the outline does."""
    out: dict[int, dict] = {}
    twice: set[int] = set()
    for m in messages:
        for line in str(m.get("text") or m.get("data") or "").splitlines():
            hit = _LINE.match(line.strip())
            if not hit:
                continue
            i = int(hit.group(1))
            if i in out:
                twice.add(i)
            try:
                got = json.loads(hit.group(2))
            except ValueError:
                continue
            if isinstance(got, dict) and isinstance(got.get("imports"), list):
                out[i] = {"imports": [str(x) for x in got["imports"]], "module": bool(got.get("module")), "error": bool(got.get("error"))}
    for i in twice:
        out.pop(i, None)
    return out
