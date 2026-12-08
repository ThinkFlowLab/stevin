/-
Every constant of the pinned Mathlib as Lean itself sees it, one JSON object per line: name, kind, module, docstring,
signature. Run by search/vm/deploy.sh and by kernel/tools/constants.sh (a basic install), where the same Mathlib revision is built: no model wrote any of this
text, so it runs unconfined and without a time limit. The workspace's index (kernel/mathlib_index.py) is built from source
positions and therefore lacks what Lean generates (`@[to_additive]`: `add_comm`; `@[simps]`: `…_apply`); this dump is
complete, and the index takes from it the names it lacks.

  `lake env lean DumpConstants.lean` with STEVIN_OUT, and optionally STEVIN_LIMIT, or STEVIN_PART and STEVIN_PARTS in the environment:
  printing a signature is slow for the large ones (about 100 a second, 45 for the last third), so deploy.sh runs sixteen
  parts side by side, each taking the constants whose name hashes to its part, and concatenates them.
-/
import Mathlib
open Lean Meta

def kindOf : ConstantInfo → String
  | .thmInfo _ => "theorem" | .defnInfo _ => "def" | .axiomInfo _ => "axiom" | .inductInfo _ => "inductive"
  | .ctorInfo _ => "ctor" | .recInfo _ => "rec" | .opaqueInfo _ => "opaque" | .quotInfo _ => "quot"

set_option maxHeartbeats 0 in
#eval show MetaM Unit from do
  let env ← getEnv
  let out := (← IO.getEnv "STEVIN_OUT").getD "constants.jsonl"
  let limit := ((← IO.getEnv "STEVIN_LIMIT").bind String.toNat?).getD 0
  let parts := ((← IO.getEnv "STEVIN_PARTS").bind String.toNat?).getD 1
  let part := ((← IO.getEnv "STEVIN_PART").bind String.toNat?).getD 0
  let h ← IO.FS.Handle.mk out .write
  let mut n := 0
  for (name, ci) in env.constants.toList do
    if parts > 1 && (hash name).toNat % parts != part then continue
    if name.isInternal || isAuxRecursor env name || isNoConfusion env name || (← isMatcher name) then continue
    let some idx := env.getModuleIdxFor? name | continue
    let kind := kindOf ci
    if kind == "ctor" || kind == "rec" || kind == "quot" then continue
    let mod := env.header.moduleNames[idx.toNat]!
    let doc := (← findDocString? env name).getD ""
    let sig ← try (do let f ← PrettyPrinter.ppSignature name; pure (toString f.fmt)) catch _ => pure ""
    h.putStrLn (Json.mkObj [("name", toString name), ("kind", kind), ("module", toString mod), ("doc", doc), ("sig", sig)]).compress
    n := n + 1
    if limit != 0 && n ≥ limit then break
  IO.println s!"{n} constants written to {out}"
