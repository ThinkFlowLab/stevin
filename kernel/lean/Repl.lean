import Lean
open Lean Elab

/-!
A REPL (kernel/repl.py): the imports elaborated once, then file after file elaborated against them.

One request a line on stdin, `{"nonce": "<hex>", "text": "<a whole Lean file>"}`. The first file's imports are
imported, once: Lean cannot import a second time in one process (the second environment comes back without even
`Init`'s notation, and no error says so). A file with the same imports is elaborated as
`lean -DautoImplicit=false --json` elaborates it, against that environment, and its messages are printed one JSON object
a line as `lean --json` prints them, then `{"done": "<nonce>", "header": "warm" | "cold"}`; a file with other imports
gets `{"done": "<nonce>", "header": "other"}` alone, and the kernel compiles it cold. Every file starts from the
imported environment: nothing one file declares is seen by the next.

The file's own code runs in this process while it is elaborated, as it runs in a cold Lean, so what this process prints
is as untrusted as a cold run's output: the kernel reads it as it reads that, and checks the process on known files
before it serves another job.
-/

def sevStr : MessageSeverity → String
  | .error => "error" | .warning => "warning" | .information => "information"

def msgJson (m : Message) : IO Json := do
  let data ← m.data.toString
  let pos := Json.mkObj [("line", m.pos.line), ("column", m.pos.column)]
  let endPos := match m.endPos with
    | some p => Json.mkObj [("line", p.line), ("column", p.column)]
    | none => Json.null
  return Json.mkObj [("severity", sevStr m.severity), ("pos", pos), ("endPos", endPos), ("data", data)]

unsafe def main : IO Unit := do
  initSearchPath (← findSysroot)
  enableInitializersExecution
  let stdin ← IO.getStdin
  let stdout ← IO.getStdout
  let opts : Options := ({} : Options).setBool `autoImplicit false
  let mut kept : Option (String × Environment) := none
  repeat
    let line ← stdin.getLine
    if line.isEmpty then break
    let some req := (Json.parse line).toOption | continue
    let nonce := (req.getObjValAs? String "nonce").toOption.getD ""
    let text := (req.getObjValAs? String "text").toOption.getD ""
    let inputCtx := Parser.mkInputContext text "<file>"
    let (header, parserState, msgs) ← Parser.parseHeader inputCtx
    let hs : HeaderSyntax := header
    let imports := toString (hs.imports.map fun i => (i.module, i.isMeta, i.importAll, i.isExported)) ++ toString hs.isModule
    let (env, how) ← match kept with
      | some (k, env) => pure (if k == imports then (some env, "warm") else (none, "other"))
      | none => do
        let (env, msgs') ← processHeader header opts msgs inputCtx (mainModule := `Scratch.repl)
        if msgs'.hasErrors then
          pure (none, "other")      -- the imports failed: nothing is kept, the file goes to a cold Lean
        else
          kept := some (imports, env)
          pure (some env, "cold")
    match env with
    | none =>
      stdout.putStrLn (Json.mkObj [("done", nonce), ("header", how)]).compress
    | some env =>
      let cmdState := Command.mkState env msgs opts
      let s ← IO.processCommands inputCtx parserState cmdState
      for m in s.commandState.messages.toList do
        stdout.putStrLn (← msgJson m).compress
      stdout.putStrLn (Json.mkObj [("done", nonce), ("header", how)]).compress
    stdout.flush
