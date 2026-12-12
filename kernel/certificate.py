"""Pure logic of the certificate check (R-5): comparator configuration,
parsing of comparator's transcript into the five steps, parsing of `lean --json` messages and
of `#print axioms` output. No subprocesses, no aiohttp, so it is unit-tested without Lean.

comparator's stage order (Main.lean at the pinned tag): build challenge, export challenge,
build solution, export solution, compare statements, check axioms, nanoda (if enabled),
Lean kernel replay, "Your solution is okay!". A failure throws, which Lean prints on stderr as
"uncaught exception: <message>" with exit code 1.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from kernel import leanid

# The axioms a proof may rest on (invariants 2 and 4): the one list, which every other module imports. In this order in
# comparator's configuration and the environment a certificate records.
PERMITTED_AXIOMS = ["propext", "Quot.sound", "Classical.choice"]
PERMITTED_AXIOM_SET = frozenset(PERMITTED_AXIOMS)

_MODULE = re.compile(r"[A-Z][A-Za-z0-9_]*")       # matched whole (fullmatch): `$` would let a final newline through
_DECL = re.compile(leanid.IDENT)

STEPS = ["build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker"]


def valid_module_name(s: object) -> bool:
    """One capitalised path component: it becomes Challenges/<Name>.lean and Solutions/<Name>.lean."""
    return isinstance(s, str) and bool(_MODULE.fullmatch(s))


def valid_decl_name(s: object) -> bool:
    return isinstance(s, str) and bool(_DECL.fullmatch(s)) and ".." not in s


def comparator_config(name: str, theorem_names: list[str], *, permitted_axioms: list[str] | None = None,
                      enable_nanoda: bool = True) -> dict:
    if not valid_module_name(name):
        raise ValueError(f"bad module name {name!r}")
    for t in theorem_names:
        if not valid_decl_name(t):
            raise ValueError(f"bad theorem name {t!r}")
    return {
        "challenge_module": f"Challenges.{name}",
        "solution_module": f"Solutions.{name}",
        "theorem_names": list(theorem_names),
        "permitted_axioms": list(permitted_axioms or PERMITTED_AXIOMS),
        "enable_nanoda": bool(enable_nanoda),
    }


@dataclass
class Step:
    name: str
    ok: bool | None          # None: not reached
    detail: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


_COMPARE_ERRORS = ("do not match", "does not match", "not found in challenge", "not found in solution",
                   "kind don't match", "is not a definition", "is not a theorem")


_PANIC = re.compile(r"^PANIC at (?P<fn>\S+) (?P<site>\S+?):\d+:\d+: (?P<msg>.*)$", re.M)
_MISSING = re.compile(r"Constant (?P<name>\S+) not found in environment")
_EXPORT = re.compile(r"^Exporting .* from (?P<side>Challenges|Solutions)\.\S+\s*$", re.M)
_SIGNAL = re.compile(r"Child exited with (?P<code>\d+)")
_RUNTIME = ("Stack overflow detected", "INTERNAL PANIC")


def classify_failure(transcript: str, returncode: int) -> dict | None:
    """What kind of failure ended a checker's run, when its steps alone would not say: {"kind", "message", "site"}, or None for a refusal the steps already say (Lean's errors, a mismatch, an
    axiom). comparator runs its children with LEAN_ABORT_ON_PANIC=1, so a panic and a crash both end in exit 134; the text
    tells them apart:
    - "solution": lean4export could not find the theorem in the solution's module (a verdict on the file, final for it);
    - "statement": nor in the challenge's: the signed statement declares it under another name (final for the statement);
    - "tool": any other panic, a bug of the checking tool;
    - "runtime": no panic, but the run died (a stack overflow, out of memory, a signal), which another run may not repeat.
    Matched on the panicking function and its message, never on line numbers, which move between versions."""
    if returncode == 0:
        return None
    m = _PANIC.search(transcript)
    if m:
        fn, msg = m.group("fn"), m.group("msg").strip()
        missing = _MISSING.search(msg)
        if fn.rsplit(".", 1)[-1] == "dumpConstant" and missing:     # `LeanExport.dumpConstant` since v4.35.0
            # the last export the checker began, read from the whole transcript: `lake comparator`'s own lines reach the
            # transcript after its child's panic (stdout buffered, stderr not), and either checker stops at the panic
            sides = [e.group("side") for e in _EXPORT.finditer(transcript)]
            name = missing.group("name")
            if sides and sides[-1] == "Challenges":
                return {"kind": "statement", "site": fn,
                        "message": f"the signed statement does not declare {name} (its Lean puts it under another name)"}
            return {"kind": "solution", "site": fn, "message": f"the solution does not declare {name}"}
        return {"kind": "tool", "site": fn, "message": f"{fn} panicked: {msg}"}
    if any(r in transcript for r in _RUNTIME):
        what = next(r for r in _RUNTIME if r in transcript)
        return {"kind": "runtime", "site": None, "message": f"the checker's run died: {what}"}
    sig = [int(s.group("code")) for s in _SIGNAL.finditer(transcript)]
    if sig and sig[-1] >= 128:
        return {"kind": "runtime", "site": None, "message": f"the checker's run died: signal {sig[-1] - 128}"}
    return None


def _uncaught(text: str) -> str | None:
    m = re.search(r"uncaught exception:\s*(.*)", text)
    return m.group(1).strip() if m else None


def parse_comparator(transcript: str, returncode: int, *, nanoda_enabled: bool = True) -> list[Step]:
    """Turn comparator's combined stdout+stderr and exit code into the certificate steps.

    Steps before the failing stage are ok, the failing stage carries the message, later stages
    are not reached (ok=None). On exit 0 with "Your solution is okay!" every stage is ok.
    """
    text = transcript
    okay = "Your solution is okay!" in text and returncode == 0
    solution_built = bool(re.search(r"^Exporting .* from Solutions\.", text, re.M))
    kernel_started = "Running Lean default kernel on solution" in text
    kernel_ok = "Lean default kernel accepts the solution" in text
    nanoda_started = "Running nanoda kernel on solution" in text
    nanoda_ok = "Nanoda kernel accepts the solution" in text
    err = _uncaught(text) or ""

    steps: dict[str, Step] = {n: Step(n, None) for n in STEPS if n != "replay_leanchecker"}
    if not nanoda_enabled:
        steps.pop("replay_nanoda")

    def fail(name: str, detail: str) -> list[Step]:
        seen = False
        for n, s in steps.items():
            if n == name:
                s.ok, s.detail = False, detail
                seen = True
            elif not seen:
                s.ok = True
        return list(steps.values())

    if okay:
        for s in steps.values():
            s.ok = True
        return list(steps.values())

    failure = classify_failure(text, returncode)
    if failure and failure["kind"] in ("solution", "statement"):
        # an export that could not find the theorem: the statements cannot be matched, whichever side it was (the
        # challenge's export comes before the solution is built, so this is no build failure of the solution)
        return fail("statement_match", failure["message"])
    if failure:
        err = failure["message"]
    if not solution_built:
        tail = "\n".join(l for l in text.splitlines() if "error" in l.lower())[-2000:]
        return fail("build_solution", err or tail or f"comparator exit {returncode}")
    if any(k in err for k in _COMPARE_ERRORS):
        return fail("statement_match", err)
    if "Illegal axiom" in err:
        return fail("axioms", err)
    if nanoda_enabled and nanoda_started and not nanoda_ok:
        return fail("replay_nanoda", err or "nanoda rejected the solution")
    if kernel_started and not kernel_ok:
        return fail("replay_kernel", err or "kernel replay failed")
    # Something else went wrong before or between the stages.
    return fail("statement_match" if solution_built else "build_solution", err or f"comparator exit {returncode}")


# Lean's `lake comparator` (v4.35.0): the extra kernels `--paranoid` runs, which stand for `replay_leanchecker`.
PARANOID_KERNELS = ("Lean paranoid", "lean4lean", "con-leche", "con-ron")


def parse_lake_comparator(transcript: str, returncode: int, *, paranoid: bool) -> list[Step]:
    """The certificate steps from Lean's `lake comparator` (v4.35.0). Its errors are `error: …` lines; exit 1 is a verdict or a failed
    build, exit 2 "cannot run" (a bad configuration, a missing tool): no verdict, reported as the run's failure. Every
    external kernel runs and says "<name> kernel accepts|rejected the solution"; nanoda's line is `replay_nanoda`, the
    default kernel's `replay_kernel`, and with `--paranoid` the four others together are `replay_leanchecker` (without
    it the service runs leanchecker itself, as before). The steps' names are today's, so certificates read the same."""
    text = transcript
    steps: dict[str, Step] = {n: Step(n, None) for n in STEPS if paranoid or n != "replay_leanchecker"}

    def fail(name: str, detail: str) -> list[Step]:
        seen = False
        for n, st in steps.items():
            if n == name:
                st.ok, st.detail = False, detail
                seen = True
            elif not seen:
                st.ok = True
        return list(steps.values())

    errors = [l[len("error: "):].strip() for l in text.splitlines() if l.startswith("error: ")]
    err = next((e for e in errors if not e.startswith("Child exited") and e != "build failed"), "")
    if returncode == 0 and "Your solution is okay!" in text:
        for st in steps.values():
            st.ok = True
        return list(steps.values())
    if returncode == 2:
        return fail("build_solution", f"the checker cannot run: {err or 'exit 2'}")
    failure = classify_failure(text, returncode)
    if failure and failure["kind"] in ("solution", "statement"):
        return fail("statement_match", failure["message"])
    if not re.search(r"^Exporting .* from Solutions\.", text, re.M):
        if not re.search(r"^Exporting .* from Challenges\.", text, re.M) and re.search(r"^Building Challenges\.", text, re.M):
            return fail("build_solution", "the signed statement does not build: " + (err or f"exit {returncode}"))
        if failure:
            return fail("build_solution", failure["message"])
        return fail("build_solution", "\n".join(e for e in errors)[-2000:] or f"lake comparator exit {returncode}")
    rejected = re.findall(r"^(.+?) kernel rejected the solution", text, re.M)
    # a kernel's own verdict first: a checker that panics on a file it rejects (lean4lean on exploit 14) is a rejection
    if failure and not rejected:
        return fail("statement_match", failure["message"])
    if any(k in err for k in _COMPARE_ERRORS):
        return fail("statement_match", err)
    if "Illegal axiom" in err:
        return fail("axioms", err)
    if "nanoda" in rejected:
        return fail("replay_nanoda", err or "nanoda rejected the solution")
    if "Lean default" in rejected:
        return fail("replay_kernel", err or "the Lean kernel rejected the solution")
    if paranoid and any(k in rejected for k in PARANOID_KERNELS):
        return fail("replay_leanchecker", ", ".join(k for k in rejected if k in PARANOID_KERNELS) + " rejected the solution")
    return fail("statement_match", err or f"lake comparator exit {returncode}")


def certificate_accepted(steps: list[Step]) -> bool:
    return bool(steps) and all(s.ok is True for s in steps)


# ---- lean --json messages and #print axioms --------------------------------------------------

@dataclass
class Message:
    severity: str
    line: int
    col: int
    text: str
    end_line: int = 0                       # where Lean's span ends (`endPos`); 0 when it gave none
    end_col: int = 0

    def as_dict(self) -> dict:
        d = asdict(self)
        if not self.end_line:
            del d["end_line"], d["end_col"]
        return d


def parse_lean_json(stdout: str) -> list[Message]:
    """`lean --json` prints one JSON object per message; anything else is passed through as info."""
    out: list[Message] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            m = json.loads(line)
        except json.JSONDecodeError:
            out.append(Message("info", 0, 0, line))
            continue
        pos, end = m.get("pos") or {}, m.get("endPos") or {}
        out.append(Message(m.get("severity", "info"), int(pos.get("line", 0)), int(pos.get("column", 0)),
                           str(m.get("data", "")).rstrip(), int(end.get("line", 0)), int(end.get("column", 0))))
    return out


_AXIOMS_LINE = re.compile(r"'(?P<name>[^']+)' (?:depends on axioms: \[(?P<list>[^\]]*)\]|does not depend on any axioms)")


def parse_axioms(messages: list[Message]) -> dict[str, list[str]]:
    """Collect `#print axioms` results: {declaration: [axiom, ...]}.
    It reads Lean's own output (`#print axioms`), outside R-235."""
    found: dict[str, list[str]] = {}
    for msg in messages:
        m = _AXIOMS_LINE.search(msg.text)
        if m:
            found[m.group("name")] = [a.strip() for a in (m.group("list") or "").split(",") if a.strip()]
    return found


def compile_ok(messages: list[Message]) -> bool:
    return not any(m.severity == "error" for m in messages)


@dataclass
class CompileResult:
    ok: bool
    messages: list[Message] = field(default_factory=list)
    axioms: dict[str, list[str]] = field(default_factory=dict)
    seconds: float = 0.0
    inspect: dict | None = None
    own: dict | None = None
    refs: list[dict] | None = None
    # the run's own failure, not the file's: "build" (lake could not build the stubs' modules for a reason that is not an
    # error in their Lean), "olean" (a module the file imports had no object file when Lean read it), "timeout" (the
    # wall clock ran out). A caller may run it again; nothing about the file follows from it
    infra: str | None = None
    # with `inspect`: the page's declarations of the `Parts.*` modules the file imports (kernel/decls.parse_imported)
    imported: dict | None = None

    def as_dict(self) -> dict:
        return {"ok": self.ok, "messages": [m.as_dict() for m in self.messages], "axioms": self.axioms,
                "seconds": round(self.seconds, 3), **({"inspect": self.inspect} if self.inspect is not None else {}),
                **({"own": self.own} if self.own is not None else {}),
                **({"refs": self.refs} if self.refs is not None else {}),
                **({"infra": self.infra} if self.infra else {}),
                **({"imported": self.imported} if self.imported is not None else {})}
