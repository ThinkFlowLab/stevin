"""Fakes shared by the slow pipeline tests: a kernel service with the real one's shape and canned model
replies for one claim ("x > 0 implies x + 1 > 0") that the fake kernel accepts."""

import base64
import json
import re

from aiohttp import web
from agents.kernel_client import sha16

STATEMENT = "import Mathlib\n\ntheorem claim_arc (x : ℝ) (h : 0 < x) : 0 < x + 1 := by\n  sorry\n"
PROOF = STATEMENT.replace("sorry", "positivity")


def _decls(source: str) -> dict[str, str]:
    """theorem name -> its text, up to the next top-level theorem or lemma; a part's theorem written
    `_root_.Page.<name>` inside its own namespace (R-252) by the name Lean declares it under in `Page`."""
    import re
    parts = re.split(r"(?m)^(?=(?:theorem|lemma)\s)", source)
    return {m.group(1).removeprefix("_root_.Page."): p for p in parts if (m := re.match(r"(?:theorem|lemma)\s+([^\s:(\[{]+)", p))}


def uses_sorry(source: str, name: str) -> bool:
    """As Lean's #print axioms: `sorryAx` when the theorem's own proof, or a theorem it names, is `sorry` (one level deep
    is enough for the plans the tests build)."""
    import re
    decls = _decls(source)
    sorried = {n for n, t in decls.items() if re.search(r"\bsorry\b", t.split(":=", 1)[-1])}
    own = decls.get(name, "")
    return name in sorried or any(re.search(rf"(?<![A-Za-z0-9_']){re.escape(n)}(?![A-Za-z0-9_'])", own.split(":=", 1)[-1]) for n in sorried if n != name)


def fake_inspect(source: str) -> dict[str, dict]:
    """What kernel/decls.py reads of a file, read from its words: every top-level declaration inside the
    page's namespace, its kind, a hash of its text up to layout (the real one hashes the elaborated term), the page names
    it mentions, and its line. Named relative to `Page` as Lean names it: a part's helper inside the part's namespace
    (`namespace c_s1_1a2b3c4d` within `Page`) qualified by it, `_root_.Page.<name>` at `Page` (R-252)."""
    import hashlib
    from agents import page_lean as pl
    from kernel import leanid
    if not leanid.namespaced(source):
        return {}
    lines = source.splitlines()
    pieces: list[tuple[str, str, str, int]] = []
    start = next((i for i, l in enumerate(lines) if l.strip() == "namespace Page"), 0)
    text = "\n".join(lines[start + 1:])
    offset = start + 1
    pos = 0

    def page_name(name: str, at: int) -> str:
        if name.startswith("_root_.Page."):
            return name[len("_root_.Page."):]
        inside = []
        for ln in text[:at].splitlines():
            if ln.startswith("namespace ") and ln.split()[1] != "Page":      # a part's own namespace, not the page's again
                inside.append(ln.split()[1])
            elif ln.startswith("end ") and inside and ln.split()[1] == inside[-1]:
                inside.pop()
        return ".".join([*inside, *leanid.components(name)])
    for name, kw, piece in pl.chunks(text):
        at = text.find(piece, pos)
        pos = at + len(piece)
        line = offset + text[:at].count("\n") + 1
        if name and kw not in ("notation", "infix", "infixl", "infixr", "prefix", "postfix", "macro", "syntax"):
            pieces.append((page_name(name, at), kw, piece, line))
    names = [n for n, _, _, _ in pieces]
    kinds = {"def": "def", "abbrev": "abbrev", "instance": "instance", "structure": "structure", "inductive": "inductive",
             "class": "class", "theorem": "theorem", "lemma": "theorem", "opaque": "opaque", "axiom": "axiom"}
    out = {}
    for n, kw, piece, line in pieces:
        body = piece.split(":=", 1)[-1] if kw in ("theorem", "lemma") else piece
        head = piece if kw not in ("theorem", "lemma") else piece.split(":=", 1)[0]
        # its type and its value, as Lean's `uses` (a proof's steps are what is read)
        bare = lambda x: x.rsplit(".", 1)[-1]
        mention = sorted(m for m in names if m != n and pl.mentions(head + " " + body, bare(m)))
        anon = pl.normal(piece).replace(bare(n), "_", 1)
        out[n] = {"kind": kinds.get(kw, "def"), "hash": "fake:" + hashlib.sha256(anon.encode()).hexdigest()[:12],
                  "uses": mention, "line": line, "shadows": n in ("Prime", "dist"), "token": n == "π"}
    return out


_DECIDING_FILE = re.compile(r":= by\n  (decide|decide \+kernel|omega|norm_num)\n")


def fake_kernel_app() -> web.Application:
    """The kernel service's shape: compile says clean unless the file has 'BAD'; challenges are write-once;
    certify passes statement_match iff the solution's theorem line equals the challenge's, and the axioms
    step fails on sorry (as the real comparator does)."""
    challenges: dict[str, str] = {}

    async def compile_(req):
        b = await req.json()
        # a row closed from another proved row (agents/search.page_tactic) fits only when the source says FITS, as Lean
        # refuses `apply` of an unrelated statement
        ok = "BAD" not in b["source"] and ("    | (apply " not in b["source"] or "FITS" in b["source"])
        # the Lemma retriever's deciding attempt (agents/retriever.DECIDING, one tactic the whole proof) closes only a
        # statement that says DECIDES, as Lean's `decide` or `omega` refuses one that is not finite or linear arithmetic
        ok = ok and (not _DECIDING_FILE.search(b["source"]) or "DECIDES" in b["source"])
        msgs = [] if ok else [{"severity": "error", "line": 3, "col": 0, "text": "unsolved goals"}]
        # the Formaliser's trivial copy (agents/formaliser.trivial_copy, `type_of% @<theorem>`) proves only a statement
        # of the form `x = x`
        lines = b["source"].splitlines()
        copy = next((i for i, l in enumerate(lines, 1) if "_trivial" in l and l.lstrip().startswith("theorem")), None)
        if copy and ": x = x" not in b["source"]:
            msgs.append({"severity": "error", "line": copy + 3, "col": 0, "text": "Tactic `assumption` failed"})
        # what the file imports as modules (a turn's stubs, `assemble.compose_modules`) counts as Lean counts it: a theorem
        # that names a stub resting on `sorry` rests on it too
        seen = "\n\n".join([*(b.get("modules") or {}).values(), b["source"]])
        return web.json_response({"ok": ok, "messages": msgs, "axioms": {n: ["propext"] + (["sorryAx"] if uses_sorry(seen, n) else [])
                                                                        for n in b.get("names", [])}, "seconds": 0.01,
                                  # what it imports is read with it: a stub used from a module is a use, as for Lean
                                  **({"inspect": fake_inspect(seen)} if b.get("inspect") else {})})

    async def challenges_(req):
        b = await req.json()
        if b["name"] in challenges:                  # as the real service: which text it holds
            raise web.HTTPConflict(text=json.dumps({"error": "frozen", "challengeSha": sha16(challenges[b["name"]].rstrip() + "\n")}),
                                   content_type="application/json")
        challenges[b["name"]] = b["source"]
        return web.json_response({"name": b["name"], "built": True, "seconds": 0.01, "log": ""})

    async def certify_(req):
        b = await req.json()
        if b["name"] not in challenges:              # as the real service: a certification needs its frozen challenge
            raise web.HTTPNotFound(text=f"no challenge {b['name']}")
        ch = challenges[b["name"]]
        names = b.get("theorem_names") or []
        # the named theorem's line in both files, as comparator compares the named theorems (a file may hold other steps' proofs)
        # (a part's theorem written `_root_.Page.<name>` inside its own namespace is `Page.<name>`, R-252)
        plain = lambda s: s.replace("theorem _root_.Page.", "theorem ")
        header = lambda s: next((l for l in plain(s).splitlines() if l.startswith(f"theorem {names[0]} ")), "") if names else \
            next((l for l in plain(s).splitlines() if l.startswith("theorem")), "")
        match = header(ch) == header(b["solution_source"])
        has_sorry = bool(names) and uses_sorry(b["solution_source"], names[0]) or not names and "sorry" in b["solution_source"]
        steps = [{"name": "build_solution", "ok": True}, {"name": "statement_match", "ok": match, "detail": "" if match else "do not match"}]
        if match:
            steps.append({"name": "axioms", "ok": not has_sorry, "detail": "Illegal axiom detected: 'sorryAx'" if has_sorry else ""})
            if not has_sorry:
                steps += [{"name": n, "ok": True} for n in ("replay_nanoda", "replay_kernel", "replay_leanchecker")]
        return web.json_response({"accepted": all(s["ok"] for s in steps) and len(steps) >= 5, "steps": steps,
                                  "seconds": {"comparator": 0.5, "leanchecker": 0.1}, "log": "",
                                  "env": {"toolchain": "leanprover/lean4:v4.33.0-rc2", "mathlib": "fake",
                                          "challengeSha": sha16(ch.rstrip() + "\n")}})

    app = web.Application()
    app.router.add_post("/compile", compile_)
    app.router.add_post("/challenges", challenges_)
    app.router.add_post("/certify", certify_)
    return app


FAKE_REPLIES = [
    {"tag": "conjecturer", "match": "", "reply": json.dumps({"reading": "the arc claim", "agrees_with_record": True, "disagreement": None,
        "claims": [{"short": "arc", "prose": "For real x > 0, x + 1 is positive.", "symbols": {"x": "a real"}, "depends_on": [], "kind": "claim"}]})},
    {"tag": "librarian", "match": "", "reply": json.dumps({"paragraph": None})},
    {"tag": "formaliser", "match": "", "reply": json.dumps({"lean": STATEMENT, "audit": [{"notion": "ℝ", "meaning": "the reals"}]})},
    {"tag": "readback", "match": "", "reply": "For every real x greater than zero, x + 1 is greater than zero."},
    {"tag": "prover", "match": "", "reply": "```lean\n" + PROOF + "```"},
    {"tag": "critic", "match": "", "reply": "The goal is closed by positivity, since x > 0 gives x + 1 > 0."},
]


def fake_sandbox_app(said: dict | None = None) -> web.Application:
    """The sandbox service's shape without the walls: a program "prints" whatever follows `# RESULT ` in it; one with
    `# FAIL_ONCE` exits 1 the first time it is seen, as a program with a bug does; `# TIMEOUT` is killed at the wall clock;
    `# FLOOD` prints past what the sandbox keeps, its result line lost (`stdoutTruncated`);
    one with `# FIGURE <json>` leaves that JSON as figure.json (a plot or a diagram, agents/figure.py). `said`: what its
    `/info` says besides a passed self-test (Python alone by default)."""
    seen: set[str] = set()
    app = web.Application()
    app["runs"] = []

    async def run(req):
        b = await req.json()
        code = b["code"]
        app["runs"].append({"language": b.get("language"), "code": code})
        base = {"backend": "fake", "wallS": 0.2, "cpuS": 0.1, "memPeakMb": 40.0, "killed": None, "stderr": "", "files": {}}
        if "# TIMEOUT" in code:
            return web.json_response({**base, "exit": -9, "killed": "timeout", "stdout": ""})
        if "# FLOOD" in code:
            return web.json_response({**base, "exit": 0, "stdout": "0\n" * 32768, "stdoutTruncated": True})
        if "# FAIL_ONCE" in code and "fail" not in seen:
            seen.add("fail")
            return web.json_response({**base, "exit": 1, "stdout": "", "stderr": "Traceback (most recent call last):\nZeroDivisionError: division by zero"})
        line = next((l[len("# RESULT "):] for l in code.splitlines() if l.startswith("# RESULT ")), "no result line")
        fig = next((l[len("# FIGURE "):] for l in code.splitlines() if l.startswith("# FIGURE ")), None)
        if fig is not None:
            base["files"] = {"figure.json": base64.b64encode(fig.encode()).decode()}
        app["runs"][-1]["files"] = sorted(b.get("files") or {})
        return web.json_response({**base, "exit": 0, "stdout": "working...\n" + line + "\n"})

    async def info(_req):
        return web.json_response({"selfTest": {"ok": True, "checks": {}}, "languages": ["python"], **(said or {})})

    app.router.add_post("/run", run)
    app.router.add_get("/info", info)
    return app


FIGURE = {"caption": "sin(1/x) on [-π, π]", "width": 6.0, "height": 4.0,
          "polylines": [{"colour": "blue", "dash": False, "points": [[0, 2], [1, 3], [2, 1], [3, 2]]},
                        {"colour": "graphite", "dash": False, "points": [[0, 0], [6, 0]]}]}


def figure_program(fig: dict = FIGURE) -> str:
    """A model reply holding a figure program for the fake sandbox."""
    return f"```python\nimport stevindraw\n# FIGURE {json.dumps(fig)}\nprint('drawn')\n```"


def program(result: dict, *, marker: str = "") -> str:
    """A model reply holding a program for the fake sandbox."""
    return f"```python\n{marker}\n# RESULT {json.dumps(result)}\nprint('the real one would compute this')\n```"


def fake_type_hash(source: str, name: str) -> str | None:
    """A stand-in for Lean's `typeHash` in tests of the workspace's logic (never of what Lean reads): the theorem's
    signature, after its name and up to its `:=`, with layout and binder names ignored. The real one is tested against the kernel."""
    i = source.find(f"theorem {name}")
    if i < 0:
        return None
    rest = source[i + len(f"theorem {name}"):]
    j = rest.find(":=")
    import re
    sig = re.sub(r"([(\[{⦃])[^:()\[\]{}]*?:", r"\1_ :", rest[:j] if j >= 0 else rest)     # binder names do not count
    return "fake:" + " ".join(sig.split())


_DECLARED = __import__("re").compile(r"^(?:@\[[^\]]*\]\s*)?(?:(?:private|protected|noncomputable)\s+)*"
                                     r"(theorem|lemma|def|abbrev|instance|structure|inductive|class)\s+([^\s(:{\[]+)")


def declared(source: str) -> list[str]:
    """The names a test's file declares at the start of its lines: a test's own reading, for counting what an assembly
    holds (the product asks Lean's outline)."""
    return [m.group(2) for l in source.splitlines() if (m := _DECLARED.match(l))]


# a test's own reading of top-level pieces by lines (the product asks Lean's outline)
import re  # noqa: E402

from kernel import leanid  # noqa: E402

_DECL = re.compile(r"^(?:@\[[^\]]*\]\s*)?(?:(?:private|protected|noncomputable)\s+)*(theorem|lemma|def|abbrev|instance|structure|inductive|class)\s+"
                   rf"({leanid.IDENT})")
_START = re.compile(r"^(?:/--|@\[|(?:private|protected|noncomputable)\s|theorem\s|lemma\s|def\s|abbrev\s|instance\s|structure\s|"
                    r"inductive\s|open\s|set_option\s|namespace\s|section\b|end\b|variable\s|universe\s|#)")


def _spans(lines: list[str]) -> list[tuple[str | None, str, int, int]]:
    """Top-level pieces of Lean lines: (declared name or None, text, first line, line past the last).
    A rule on lines (R-237), behind `chunks`: for old records and for what a model is shown of the stubs."""
    spans: list[list[int]] = []
    carry = False
    for i, line in enumerate(lines):
        starts = bool(_START.match(line))
        if (starts and not carry and spans) or not spans:
            spans.append([i, i + 1])
        else:
            spans[-1][1] = i + 1
        if starts:
            carry = (line.startswith("/--") or line.startswith("@[")) and not _DECL.match(line)
    out = []
    for a, b in spans:
        piece = lines[a:b]
        text = "\n".join(piece).strip()
        if text:
            out.append((next((m.group(2) for l in piece if (m := _DECL.match(l))), None), text, a, b))
    return out


