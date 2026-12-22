"""The review of a Lean source (R-290): the simple path decided by code, the files' imports asked of Lean, the prover's
assembly judged by the kernel, the notice with what was checked, and the hand-off with its brief."""

import asyncio
import json
import re

import pytest

from agents import chair, source_review
from agents.source_review import Off
from kernel import imports as lean_imports
from server import source_reviews
from test_page_sources import SHA, FakeEgress, LocalSandbox, page  # noqa: F401  (page: the fixture)


# ---- Lean's reading of headers ----

def test_the_header_program_imports_lean_only_and_its_answers_are_read_back():
    prog = lean_imports.program(["module\n\npublic import Mathlib.Tactic\n", 'import A\n-- "quoted" \\ text\n'])
    assert prog.startswith("import Lean\n") and "import Mathlib" not in prog.split("\n#eval")[0]
    assert prog.count("stevinImports ") == 3, "the definition and one call per text"
    got = lean_imports.parse([
        {"severity": "information", "text": 'STEVIN-IMPORTS 0 {"error":false,"imports":["Mathlib.Tactic"],"module":true}'},
        {"severity": "information", "text": 'STEVIN-IMPORTS 1 {"error":false,"imports":["A"],"module":false}\nother output'},
        {"severity": "error", "text": "unrelated"}])
    assert got == {0: {"imports": ["Mathlib.Tactic"], "module": True, "error": False}, 1: {"imports": ["A"], "module": False, "error": False}}
    twice = [{"text": 'STEVIN-IMPORTS 0 {"imports":[],"module":false,"error":false}'}] * 2
    assert lean_imports.parse(twice) == {}, "an answer given twice is taken from neither"


# ---- the simple path, decided by code ----

def test_a_package_beyond_mathlibs_own_or_lean_3_is_off_the_path():
    ok = {"packages": [{"name": n} for n in ("mathlib", "batteries", "aesop", "Qq", "proofwidgets", "importGraph", "LeanSearchClient", "plausible", "Cli")]}
    assert source_review.foreign_packages(json.dumps(ok)) == []
    assert source_review.foreign_packages(json.dumps({"packages": [{"name": "mathlib"}, {"name": "checkdecls"}, {"name": "LeanCamCombi"}]})) == ["checkdecls", "LeanCamCombi"]
    assert source_review.foreign_packages("not json") == [] and source_review.foreign_packages(None) == []
    assert source_review.is_lean3(["leanpkg.toml", "src/a.lean"], None)
    assert source_review.is_lean3([], "leanprover-community/lean:3.51.1")
    assert not source_review.is_lean3(["lakefile.lean"], "leanprover/lean4:v4.35.0")
    assert not source_review.is_lean3(["leanpkg.toml", "lakefile.lean"], "leanprover/lean4:v4.9.0-rc2"), "an old leanpkg.toml left beside Lean 4"


def test_the_toolchain_and_manifest_are_the_nearest_above_the_theorems_file():
    paths = ["lean-toolchain", "lean4/lean-toolchain", "lean4/src/putnam_1988_b1.lean", "README.md"]
    assert source_review.nearest(paths, "lean4/src/putnam_1988_b1.lean", "lean-toolchain") == "lean4/lean-toolchain"
    assert source_review.nearest(paths, "Other.lean", "lean-toolchain") == "lean-toolchain"
    assert source_review.nearest(paths, "lean4/src/x.lean", "lake-manifest.json") is None


def test_a_module_is_the_sources_file_mathlibs_or_neither():
    full, suffix = source_review.module_index(["Compfiles/Usa1988P4.lean", "ProblemExtraction.lean", "src/Foo/Bar.lean", "README.md"])
    r = lambda m: source_review.resolve_module(m, full, suffix)
    assert r("ProblemExtraction") == "ProblemExtraction.lean"
    assert r("Compfiles.Usa1988P4") == "Compfiles/Usa1988P4.lean"
    assert r("Foo.Bar") == "src/Foo/Bar.lean", "a repository whose Lean sits under a directory of its own"
    assert r("Mathlib.Tactic") == "" and r("Batteries.Data.List") == "" and r("Lean.Elab") == ""
    assert r("LeanCamCombi.Kneser") is None


class Kernel:
    """The kernel, as the review uses it: the header program answered from the texts it carries (by a rule on lines,
    here in a test only), every other file by `files`, a function of the source."""

    def __init__(self, compile_file=None, info=None):
        self.compiled, self.headers_read, self.compile_file = [], [], compile_file
        self._info = info or {"toolchain": "leanprover/lean4:v4.35.0", "mathlib_rev": "56a005855ea1"}

    async def info(self):
        return self._info

    async def compile(self, source, names=None, timeout_s=None, *, own=False, **kw):
        if source.startswith("import Lean\n") and "stevinImports" in source:
            texts = [json.loads(m) for m in re.findall(r"let j ← stevinImports (\".*\")\n", source)]
            self.headers_read += texts
            msgs = [{"severity": "information", "text": f"{lean_imports.MARK} {i} " + json.dumps(
                {"imports": re.findall(r"^(?:public |meta )*import (\S+)", t, re.M), "module": t.startswith("module"), "error": False})}
                for i, t in enumerate(texts)]
            return {"ok": True, "messages": msgs}
        if "stevinOutline" in source:
            return {"ok": True, "messages": []}
        self.compiled.append(source)
        return self.compile_file(source) if self.compile_file else {"ok": True, "messages": [], "own": {}}


def reader(files: dict[str, str]):
    async def read(p):
        return files.get(p)
    return read


def test_the_closure_is_the_theorems_file_and_what_it_imports_each_after_its_imports():
    files = {"Compfiles/Usa1988P4.lean": "module\npublic import Mathlib.Tactic\npublic meta import ProblemExtraction\nproblem usa1988_p4 : True := by trivial\n",
             "ProblemExtraction.lean": "import Lean\nimport Compfiles.Util\n-- the problem command\n",
             "Compfiles/Util.lean": "import Mathlib.Data.Nat.Basic\n", "Other.lean": "-- not imported\n"}
    k = Kernel()
    order, lines = asyncio.run(source_review.closure(k, reader(files), "Compfiles/Usa1988P4.lean", list(files), 3000, single=False))
    assert order == ["Compfiles/Util.lean", "ProblemExtraction.lean", "Compfiles/Usa1988P4.lean"]
    assert lines == 4 + 3 + 1 and "-- not imported\n" not in k.headers_read


def test_over_the_cap_leaves_the_path_before_lean_reads_the_files_that_pass_it():
    files = {"Big.lean": "import Mathlib\n" + "theorem t : True := trivial\n" * 5000}
    k = Kernel()
    with pytest.raises(Off) as e:
        asyncio.run(source_review.closure(k, reader(files), "Big.lean", list(files), 3000, single=False))
    assert e.value.reason == "lines" and "over 3000 lines" in e.value.why and k.headers_read == [], "no Lean ran on it"


def test_an_import_of_the_repository_that_was_not_fetched_says_to_fetch_the_repository():
    files = {"Usa1988P4.lean": "module\npublic meta import ProblemExtraction\n"}
    with pytest.raises(Off) as e:
        asyncio.run(source_review.closure(Kernel(), reader(files), "Usa1988P4.lean", list(files), 3000, single=True))
    assert e.value.reason == "import" and "ProblemExtraction" in e.value.why and "fetching the whole repository" in e.value.why


# ---- the assembly ----

class Prover:
    def __init__(self, replies):
        self.replies, self.asked = list(replies), []

    async def chat(self, messages, tag=None, **kw):
        self.asked.append((tag, [m["content"] for m in messages]))
        if tag == "readback":
            return {"content": "For every natural number $n$, $n + 0 = n$.", "cost": 0.001}
        return {"content": self.replies.pop(0), "cost": 0.01}


def lean(body):
    return f"Here it is.\n```lean\nimport Mathlib\n\n{body}\n```\n"


def judged(source):
    """The kernel's answer for the test's files: `bad` fails, `sorry` rests on sorryAx, anything else declares usa1988_p4."""
    if "bad" in source:
        return {"ok": False, "messages": [{"severity": "error", "line": 3, "col": 0, "text": "unknown identifier 'bad'"}], "own": {}}
    ax = ["propext", "sorryAx"] if "sorry" in source else ["propext"]
    return {"ok": True, "messages": [], "own": {"Usa1988P4.usa1988_p4": {"kind": "theorem", "axioms": ax, "line": 3}}}


def test_the_prover_is_given_the_errors_until_the_kernel_compiles_a_file_that_declares_the_theorem():
    p, k = Prover([lean("theorem usa1988_p4 : True := bad"), lean("theorem usa1988_p4 : True := trivial")]), Kernel(judged)
    got = asyncio.run(source_review.assemble(p, k, "usa1988_p4", [("A.lean", "problem usa1988_p4 : True := trivial\n")], theirs="v4.20.0",
                                             ours="v4.35.0", mathlib="56a0", max_turns=8, max_dollars=0.5, timeout_s=60, log=lambda *_: None))
    assert got["turns"] == 2 and got["decl"] == "Usa1988P4.usa1988_p4" and not got["sorry"] and got["cost"] == 0.02
    assert "unknown identifier 'bad'" in p.asked[1][1][-1], "the compiler's errors, whole"
    first = p.asked[0][1][1]
    assert "v4.20.0" in first and "v4.35.0" in first and "--- A.lean ---" in first and "`usa1988_p4`" in first


def test_a_sorry_the_prover_wrote_is_questioned_once_and_then_reported():
    p, k = Prover([lean("theorem usa1988_p4 : True := sorry"), lean("theorem usa1988_p4 : True := sorry")]), Kernel(judged)
    got = asyncio.run(source_review.assemble(p, k, "usa1988_p4", [("A.lean", "x")], theirs=None, ours="v4.35.0", mathlib=None,
                                             max_turns=8, max_dollars=0.5, timeout_s=60, log=lambda *_: None))
    assert got["turns"] == 2 and got["sorry"] and "sorryAx" in got["axioms"]
    assert "rests on `sorry`" in p.asked[1][1][-1]


def test_a_file_that_compiled_on_sorry_is_the_answer_when_the_turns_run_out_after():
    p, k = Prover([lean("theorem usa1988_p4 : True := sorry")] + [lean("bad")] * 3), Kernel(judged)
    got = asyncio.run(source_review.assemble(p, k, "usa1988_p4", [("A.lean", "x")], theirs=None, ours="v", mathlib=None,
                                             max_turns=4, max_dollars=0.5, timeout_s=60, log=lambda *_: None))
    assert got["sorry"] and got["turns"] == 4 and "sorry" in got["file"], "the statement was checked; the notice says the proof was not"


def test_a_module_our_mathlib_lacks_is_the_files_error_not_the_kernels():
    def judge(src):
        if "Mathlib.Old.Name" in src:
            return {"ok": False, "infra": "olean", "own": {}, "messages": [{"severity": "error", "line": 1, "col": 0,
                    "text": "object file /m/.lake/Mathlib/Old/Name.olean of module Mathlib.Old.Name does not exist"}]}
        return judged(src)
    p = Prover(["```lean\nimport Mathlib.Old.Name\ntheorem usa1988_p4 : True := trivial\n```", lean("theorem usa1988_p4 : True := trivial")])
    got = asyncio.run(source_review.assemble(p, Kernel(judge), "usa1988_p4", [("A.lean", "x")], theirs=None, ours="v", mathlib=None,
                                             max_turns=4, max_dollars=0.5, timeout_s=60, log=lambda *_: None))
    assert got["turns"] == 2 and "our Mathlib has no module Mathlib.Old.Name" in p.asked[1][1][-1]


def test_the_ceiling_leaves_the_path_and_says_so():
    p, k = Prover([lean("bad")] * 3), Kernel(judged)
    with pytest.raises(Off) as e:
        asyncio.run(source_review.assemble(p, k, "usa1988_p4", [("A.lean", "x")], theirs=None, ours="v", mathlib=None,
                                           max_turns=3, max_dollars=0.5, timeout_s=60, log=lambda *_: None))
    assert e.value.reason == "ceiling" and "in 3 turns" in e.value.why and len(k.compiled) == 3


def test_a_kernel_that_could_not_run_is_no_verdict_on_the_file():
    p, k = Prover([lean("x")]), Kernel(lambda s: {"ok": False, "infra": "memory", "messages": []})
    with pytest.raises(Off) as e:
        asyncio.run(source_review.assemble(p, k, "t", [("A.lean", "x")], theirs=None, ours="v", mathlib=None,
                                           max_turns=3, max_dollars=0.5, timeout_s=60, log=lambda *_: None))
    assert e.value.reason == "kernel" and "no verdict" in e.value.why


# ---- the events ----

def test_a_reviews_events_are_checked_and_folded():
    ok = {"type": "sourceReview", "id": "sr-1-aa", "sourceId": "so-1-aa", "path": "A.lean", "theorem": "Foo.bar"}
    assert source_reviews.validate_review(ok) is None
    assert "theorem" in source_reviews.validate_review({**ok, "theorem": "two words"})
    assert source_reviews.validate_review({**ok, "id": "rv-1"}), "rv- is the definition review's"
    assert source_reviews.validate_state({"reviewId": "sr-1-aa", "state": "handoff", "reason": "lines"}) is None
    assert source_reviews.validate_state({"reviewId": "sr-1-aa", "state": "done"})
    assert source_reviews.validate_state({"reviewId": "sr-1-aa", "state": "checked", "sorry": "no"})
    got = source_reviews.fold([{**ok, "author": "w", "t0": 1},
                               {"type": "reviewState", "reviewId": "sr-1-aa", "state": "running", "t0": 2},
                               {"type": "reviewState", "reviewId": "sr-1-aa", "state": "checked", "sorry": False, "turns": 2, "t0": 3}])
    assert got == [{"id": "sr-1-aa", "ref": "rv1", "sourceId": "so-1-aa", "path": "A.lean", "theorem": "Foo.bar", "askedBy": "w",
                    "via": None, "chairId": None, "t0": 1, "state": "checked", "sorry": False, "turns": 2, "updated": 3}]


def test_the_chairs_page_review_proposes_a_fetched_source_only_and_runs_nothing(monkeypatch):
    from agents import context
    monkeypatch.setattr(context, "page_sources", lambda: [{"id": "so-1-aa", "ref": "s1", "state": "ready"}])

    class B:
        async def state(self): return {"claims": []}
    task = chair.Task()
    tools = {t.name: t for t in chair.task_tools(B(), task, "ch-1", chair.Ticker(B(), []))}
    run = lambda **a: asyncio.run(tools["page.review"].handler(a))
    out = run(source="s1", path="Compfiles/Usa1988P4.lean", theorem="Usa1988P4.usa1988_p4")
    assert out.startswith("proposed.") and "Do not wait" in out
    assert task.reviews == [{"kind": "review", "sourceId": "so-1-aa", "source": "s1", "path": "Compfiles/Usa1988P4.lean", "theorem": "Usa1988P4.usa1988_p4"}]
    assert run(source="s2", path="A.lean", theorem="t").startswith("refused: s2 is not a fetched source")
    assert run(source="s1", path="README.md", theorem="t").startswith("refused: give the Lean file")
    assert chair.proposal_label(task.reviews[0]) == "Review Usa1988P4.usa1988_p4 of s1 (Compfiles/Usa1988P4.lean)"


# ---- the tap, and a whole review over the page's routes ----

USA = "module\n\npublic import Mathlib.Tactic\npublic meta import ProblemExtraction\n\nproblem usa1988_p4 : True := by\n  trivial\n"
EXTRACTION = "import Lean\n-- the problem command\n"


async def fetched(page, files):
    page.app["papers_io"]["egress"] = FakeEgress(archive=tar_of(files))
    await page.propose("https://github.com/o/r")
    assert (await page.tap())["type"] == "ack"
    s = await page.ready()
    assert s["state"] == "ready", s
    return s


def tar_of(files):
    import io
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for p, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(f"r-{SHA[:7]}/{p}")
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


async def propose_review(page, sid, cid="ch-2", theorem="Usa1988P4.usa1988_p4", path="Compfiles/Usa1988P4.lean"):
    props = [{"kind": "review", "id": "p1", "sourceId": sid, "source": "s1", "path": path, "theorem": theorem}]
    m = await page.send(page.agent, {"type": "chair", "id": cid, "author": "chair", "role": "reply", "sayIds": [], "text": "x", "proposals": props})
    assert m["type"] == "ack", m


class Bus:
    def __init__(self, page):
        self.page_client, self.http, self.session = page, str(page.make_url("")).rstrip("/"), page.session
        self.board, self.page = "b", "1"

    async def append(self, ev):
        m = await self.page_client.send(self.page_client.agent, {"id": ev.get("id") or f"x-{id(ev)}", **ev})
        assert m["type"] == "ack", (ev.get("type"), m)
        return ev


async def review_of(page):
    for _ in range(100):
        got = (await (await page.get("/api/pages/b/1")).json()).get("reviews") or []
        if got:
            return got[0]
        await asyncio.sleep(0.02)


async def test_only_the_mathematicians_tap_on_a_proposal_reviews_and_what_from_the_proposal(page):
    s = await fetched(page, {"Compfiles/Usa1988P4.lean": USA, "ProblemExtraction.lean": EXTRACTION})
    await propose_review(page, s["id"])
    m = await page.send(page.agent, {"type": "sourceReview", "id": "sr-1-aa", "author": "w", "via": "chair", "chairId": "ch-2", "proposal": "p1"})
    assert m["type"] == "error" and "mathematician's tap" in m["reason"]
    m = await page.send(page.ws, {"type": "sourceReview", "id": "sr-1-aa", "author": "w", "via": "chair", "chairId": "ch-2", "proposal": "p1",
                                  "theorem": "evil", "path": "../x"})
    assert m["type"] == "ack", m
    rv = await review_of(page)
    assert (rv["theorem"], rv["path"], rv["sourceId"], rv["state"]) == ("Usa1988P4.usa1988_p4", "Compfiles/Usa1988P4.lean", s["id"], "queued")
    m = await page.send(page.ws, {"type": "sourceReview", "id": "sr-1-bb", "author": "w", "via": "chair", "chairId": "ch-2", "proposal": "p1"})
    assert m["reason"] == "already taken"


async def test_a_reviews_tap_wakes_the_pages_driver_which_may_have_gone_idle(page, monkeypatch):
    s = await fetched(page, {"Compfiles/Usa1988P4.lean": USA, "ProblemExtraction.lean": EXTRACTION})
    import server.app as sapp
    woken = []

    async def ensure(app, board, page_, since, **kw):
        woken.append((board, page_))
    monkeypatch.setattr(sapp, "ensure_driver", ensure)
    await propose_review(page, s["id"])
    assert woken == [], "the Chair's proposal alone wakes nothing"
    m = await page.send(page.ws, {"type": "sourceReview", "id": "sr-1-dd", "author": "w", "via": "chair", "chairId": "ch-2", "proposal": "p1"})
    assert m["type"] == "ack" and woken == [("b", "1")]


async def test_a_review_on_the_path_is_checked_by_the_kernel_and_the_notice_says_what_was_checked(page):
    s = await fetched(page, {"Compfiles/Usa1988P4.lean": USA, "ProblemExtraction.lean": EXTRACTION, "lean-toolchain": "leanprover/lean4:v4.20.0\n",
                             "lake-manifest.json": json.dumps({"packages": [{"name": "mathlib"}, {"name": "batteries"}]})})
    rv = {"id": "sr-1-aa", "ref": "rv1", "sourceId": s["id"], "path": "Compfiles/Usa1988P4.lean", "theorem": "Usa1988P4.usa1988_p4"}
    k = Kernel(judged)
    p = Prover([lean("namespace Usa1988P4\ntheorem usa1988_p4 : True := by\n  trivial\nend Usa1988P4")])
    page.app["pages"].store("b", "1").append({"type": "sourceReview", "board": "b", "page": "1", "author": "w", "t0": 1,
                                              **{k_: rv[k_] for k_ in ("id", "sourceId", "path", "theorem")}})
    status = await source_review.run({"bus": Bus(page), "log": lambda *_: None, "kernel": k, "llm_for": lambda role: p}, rv,
                                     {"max_lines": 3000, "max_turns": 8, "max_dollars": 0.5})
    assert status == "checked", status
    got = await review_of(page)
    assert got["state"] == "checked" and got["turns"] == 1 and got["sorry"] is False and got["toolchain"] == "leanprover/lean4:v4.20.0"
    thread = (await (await page.get("/api/pages/b/1")).json())["thread"]
    n = next(e for e in thread if e.get("reviewId") == "sr-1-aa")
    assert n["role"] == "notice" and "compiles on our Lean (leanprover/lean4:v4.35.0)" in n["text"]
    assert "Whether the source builds as published was not tested" in n["text"] and "no `sorry`" in n["text"]
    assert "Read back: For every natural number $n$" in n["text"] and "```diff" in n["text"] and "$0" not in n["text"]
    assert "-problem usa1988_p4 : True := by" in n["text"], "the differences from the source's files"
    assert "-- the problem command" not in n["text"], "the notice shows the theorem's own file's; the rest are kept"
    assert len(k.compiled) == 1 and "--- ProblemExtraction.lean ---" in p.asked[0][1][1], "the file it imports, given to the prover"


def test_a_package_the_files_do_not_import_does_not_matter_and_one_they_do_is_named():
    manifest = ["tryAtEachStep"]
    files = {"A.lean": "import Mathlib.Tactic\nimport B\n", "B.lean": "import Mathlib\n"}
    order, _ = asyncio.run(source_review.closure(Kernel(), reader(files), "A.lean", list(files), 3000, single=False, packages=manifest))
    assert order == ["B.lean", "A.lean"], "a repository's tool for its own development is not the theorem's"
    files = {"A.lean": "import Mathlib.Tactic\nimport Checkdecls.Basic\n"}
    with pytest.raises(Off) as e:
        asyncio.run(source_review.closure(Kernel(), reader(files), "A.lean", list(files), 3000, single=False, packages=["checkdecls"]))
    assert e.value.reason == "package" and "Checkdecls.Basic" in e.value.why and "(checkdecls)" in e.value.why


async def test_a_review_off_the_path_hands_off_with_its_reason_and_a_brief_and_runs_no_model(page):
    s = await fetched(page, {"Compfiles/Usa1988P4.lean": USA.replace("public meta import ProblemExtraction", "public import Checkdecls"),
                             "lake-manifest.json": json.dumps({"packages": [{"name": "mathlib"}, {"name": "checkdecls"}]})})
    rv = {"id": "sr-1-cc", "ref": "rv1", "sourceId": s["id"], "path": "Compfiles/Usa1988P4.lean", "theorem": "Usa1988P4.usa1988_p4"}
    page.app["pages"].store("b", "1").append({"type": "sourceReview", "board": "b", "page": "1", "author": "w", "t0": 1,
                                              **{k_: rv[k_] for k_ in ("id", "sourceId", "path", "theorem")}})
    k, p = Kernel(judged), Prover([])
    status = await source_review.run({"bus": Bus(page), "log": lambda *_: None, "kernel": k, "llm_for": lambda role: p}, rv, {})
    assert status == "handed off: package"
    assert k.compiled == [] and p.asked == [], "decided before any file is compiled or a model asked; only its header was read"
    got = await review_of(page)
    assert got["state"] == "handoff" and got["reason"] == "package" and "checkdecls" in got["error"]
    thread = (await (await page.get("/api/pages/b/1")).json())["thread"]
    n = next(e for e in thread if e.get("reviewId") == "sr-1-cc")
    assert "stevin-mcp" in n["text"] and "Stevin sends it nothing" in n["text"]
    assert f"at commit {SHA}" in n["handoff"] and "Theorem: Usa1988P4.usa1988_p4" in n["handoff"] and "lean_compile" in n["handoff"]
