"""The Lemma retriever (agents/retriever.py) against a fake checkout's index and a scripted kernel: candidates that exist, the
closing turn, and that only Lean's own "Try this:" and the certificate check can close a claim."""

import json

import pytest

from agents import retriever
from agents.ledger import Ledger
from agents.llm import FakeLLM
from kernel import mathlib_index as mi
from server.marks import mark_of
from server.store import validate
from tests.test_mathlib_index import checkout

B = {"board": "t", "page": "1", "t0": 1}
STATEMENT = {"id": "st-1", "claimId": "c1", "name": "CMvtV1", "theorem": "claim_mvt",
             "lean": "import Mathlib\n\ntheorem claim_mvt (f : ℝ → ℝ) (a b : ℝ) (hab : a < b) :\n    ∃ c ∈ Set.Ioo a b, deriv f c = (f b - f a) / (b - a) := by\n  sorry\n",
             "audit": [{"notion": "deriv", "meaning": "derivative"}, {"notion": "exists_deriv_eq_slope", "meaning": "MVT"}]}
CLAIM = {"id": "c1", "short": "mvt", "kind": "claim", "prose": "$f'(c) = (f(b) - f(a))/(b - a)$ for some $c$ in $(a,b)$.", "symbols": {}}


class Bus:
    def __init__(self):
        self.events = []

    async def append(self, ev):
        ev = {**B, **ev}
        assert validate(ev) is None, validate(ev)
        self.events.append(ev)
        return ev


class Kernel:
    """Compiles anything, like the tests' fake kernel; says "Try this:" only when scripted to."""

    def __init__(self, try_this=None, certify_ok=True, explicit_ok=True):
        self.try_this, self.certify_ok, self.explicit_ok, self.compiled, self.certified = try_this, certify_ok, explicit_ok, [], []

    async def compile(self, source, names=None, timeout_s=None, **kw):
        self.compiled.append((source, timeout_s))
        searching = "show_term" in source
        msgs = [{"severity": "information", "line": 5, "col": 2, "text": f"Try this:\n  [apply] {self.try_this}"}] if searching and self.try_this else []
        ok = True if searching else self.explicit_ok
        return {"ok": ok, "messages": msgs, "axioms": {names[0]: ["propext", "Classical.choice"]} if names else {}, "seconds": 0.1}

    async def certify(self, name, solution, theorems, challenge=None, **kw):
        self.certified.append((name, solution, theorems))
        return {"accepted": self.certify_ok, "steps": [{"name": s, "ok": self.certify_ok} for s in ("build_solution", "statement_match", "axioms")], "seconds": {"comparator": 1.0}, "env": {"toolchain": "leanprover/lean4:v4.33.0-rc2", "mathlib": "fake"}}


@pytest.fixture
def index(tmp_path, monkeypatch):
    db = tmp_path / "m.sqlite"
    mi.build(checkout(tmp_path), db, log=lambda *_: None)
    monkeypatch.setattr(mi, "DB", db)


async def test_candidates_exist_come_by_the_everyday_name_first_and_are_recorded(index):
    bus = Bus()
    llm = FakeLLM([{"match": "librarian.names", "reply": json.dumps({"names": ["Mean Value Theorem", "A Theorem Nobody Formalised"]})}], Ledger())
    cands = await retriever.candidates(bus, llm, CLAIM, statement=STATEMENT, log=lambda *_: None)
    assert cands[0]["decl"] == "exists_deriv_eq_slope" and cands[0]["source"] == "named" and cands[0]["doc"].startswith("Lagrange's")
    assert all(mi.exists(c["decl"]) for c in cands) and len({c["decl"] for c in cands}) == len(cands)
    ev = bus.events[0]
    assert ev["type"] == "lemmas" and ev["statementId"] == "st-1" and ev["query"].startswith("Mean Value Theorem") and "closing" not in ev
    assert "marks" not in json.dumps(ev) and mark_of(CLAIM, {"lemmas": [ev]}).marks == ["open"]                  # attached; sets no mark
    block = retriever.prompt_block(cands, purpose="formalise")
    assert "`exists_deriv_eq_slope`" in block and "Do NOT bend the claim" in block and retriever.prompt_block([], purpose="prove") == ""


async def test_without_an_index_nothing_is_attached_and_nothing_is_asked(monkeypatch, tmp_path):
    bus, llm = Bus(), FakeLLM([], Ledger())
    assert await retriever.candidates(bus, llm, CLAIM, log=lambda *_: None) == [] and not bus.events and not llm.calls


async def test_a_signed_statement_that_is_mathlibs_theorem_is_closed_through_the_kernel(index):
    bus, kernel = Bus(), Kernel(try_this="exact exists_deriv_eq_slope hab")
    cands = [{"decl": "exists_deriv_eq_slope", "statement": "…", "doc": "", "module": "M", "source": "named"},
             {"decl": "Not.in_the_index", "statement": "…", "doc": "", "module": "M", "source": "index"},
             {"decl": "x; #eval 1", "statement": "…", "doc": "", "module": "M", "source": "index"}]
    cert = await retriever.close(bus, kernel, CLAIM, STATEMENT, cands[:2], log=lambda *_: None)
    turn, limit = kernel.compiled[0]
    assert "show_term (first | exact exists_deriv_eq_slope | (apply exists_deriv_eq_slope <;> assumption) | exact?)" in turn and "Not.in_the_index" not in turn and limit == retriever.CLOSE_TIMEOUT_S
    assert turn.startswith("import Mathlib\n\ntheorem claim_mvt") and "sorry" not in turn
    explicit = kernel.compiled[1][0]
    assert explicit.endswith(":= by\n  exact exists_deriv_eq_slope hab\n") and "show_term" not in explicit and "exact?" not in explicit
    assert kernel.certified == [("CMvtV1", explicit, ["claim_mvt"])]
    assert cert["accepted"] and cert["retriever"] is True and cert["decl"] == "exists_deriv_eq_slope" and cert["turns"] == 0 and cert["solution"] == explicit
    closing = bus.events[-1]
    assert closing["type"] == "lemmas" and closing["closing"]["closed"] and closing["closing"]["decl"] == "exists_deriv_eq_slope"
    assert retriever.tried({"lemmas": {"closings": [{"statementId": "st-1", **closing["closing"]}]}}, "st-1") and not retriever.tried({}, "st-1")
    # an unwritable name never enters Lean source, whatever a candidate list says
    assert "#eval" not in retriever.closing_source(STATEMENT, cands)


async def test_with_the_check_in_the_background_mathlibs_theorem_proves_the_row_dashed_at_once(index):
    """R-272: the explicit term compiled clean is recorded `compiled` and the closing says so; the certificate in the
    background names it and the Mathlib declaration."""
    from agents import tentative
    from agents.search import is_compiled
    bus, kernel, handed = Bus(), Kernel(try_this="exact exists_deriv_eq_slope hab"), []
    cands = [{"decl": "exists_deriv_eq_slope", "statement": "…", "doc": "", "module": "M", "source": "named"}]
    got = await retriever.close(bus, kernel, CLAIM, STATEMENT, cands, log=lambda *_: None,
                                later=lambda ev, check: handed.append(check))
    assert is_compiled(got) and got["retriever"] is True and got["decl"] == "exists_deriv_eq_slope" and kernel.certified == []
    closing = bus.events[-1]["closing"]
    assert closing["closed"] and closing["note"] == "closed by exists_deriv_eq_slope, certificate pending"
    cert = await tentative.certify(bus, kernel, CLAIM, STATEMENT, got, check=handed[0], log=lambda *_: None)
    assert cert["accepted"] and cert["compiledId"] == got["id"] and cert["decl"] == "exists_deriv_eq_slope" and len(kernel.certified) == 1


async def test_only_leans_own_suggestion_and_the_certificate_close_a_claim(index):
    for kernel, note in ((Kernel(try_this=None), "not closed"), (Kernel(try_this="exact foo", certify_ok=False), "refused"),
                         (Kernel(try_this="exact foo", explicit_ok=False), "did not compile"), (Kernel(try_this="simp"), "not closed"),
                         (Kernel(try_this="exact (sorry : _)"), "not closed")):
        bus = Bus()
        assert await retriever.close(bus, kernel, CLAIM, STATEMENT, [], log=lambda *_: None) is None
        last = bus.events[-1]
        assert last["closing"]["closed"] is False and note in last["closing"]["note"], (kernel.try_this, last["closing"])
        assert [e for e in bus.events if e["type"] == "certificate" and e["accepted"]] == []
    assert retriever.suggestion([{"severity": "warning", "text": "Try this: exact foo"}]) is None             # a warning is not Lean's suggestion
    assert retriever.suggestion([{"severity": "information", "text": "Try this:\n  [apply] exact  Nat.succ_le_iff"}]) == "exact Nat.succ_le_iff"
    assert retriever.closing_source({**STATEMENT, "lean": "no theorem here"}, []) is None


FINITE = {"id": "st-2", "claimId": "c2", "name": "CFinV1", "theorem": "claim_fin",
          "lean": "import Mathlib\n\ntheorem claim_fin : ∀ n : Fin 5, n.val ^ 2 % 5 ≠ 2 := by\n  sorry\n", "audit": []}
CLAIM2 = {"id": "c2", "short": "fin", "kind": "claim", "prose": "No square is 2 mod 5.", "symbols": {}}


class Deciding(Kernel):
    """Closes a file whose proof is one deciding tactic only when that tactic is scripted to (`closes`)."""

    def __init__(self, closes=(), **kw):
        super().__init__(**kw)
        self.closes = set(closes)

    async def compile(self, source, names=None, timeout_s=None, **kw):
        self.compiled.append((source, timeout_s))
        ok = source.split(":= by\n  ", 1)[1].split("\n", 1)[0] in self.closes
        return {"ok": ok, "messages": [] if ok else [{"severity": "error", "line": 4, "col": 2, "text": "decide failed"}],
                "axioms": {names[0]: ["propext"]} if ok and names else {}, "seconds": 0.1}


async def test_a_statement_that_decides_as_stated_is_closed_by_the_tactic_and_certified():
    bus, kernel = Bus(), Deciding(closes={"decide"})
    cert = await retriever.close_by_deciding(bus, kernel, CLAIM2, FINITE, log=lambda *_: None)
    assert sorted(f.split(":= by\n  ")[1].split("\n")[0] for f, _ in kernel.compiled) == sorted(retriever.DECIDING)    # one file a tactic
    assert {limit for _, limit in kernel.compiled} == {retriever.DECIDE_TIMEOUT_S}
    proof = kernel.certified[0][1]
    assert proof.endswith(":= by\n  decide\n") and proof.startswith("import Mathlib\n\ntheorem claim_fin") and "sorry" not in proof
    assert cert["accepted"] and cert["decided"] == "decide" and cert["turns"] == 0 and cert["solution"] == proof and "retriever" not in cert
    last = bus.events[-1]
    assert last["query"] == "deciding attempt" and last["closing"] == {**last["closing"], "closed": True, "decided": "decide"}


async def test_with_the_check_in_the_background_a_decided_statement_is_proved_dashed_at_once():
    """R-272: the deciding tactic's file is recorded `compiled` with the tactic and the closing says so; the certificate
    in the background names it and keeps `decided`."""
    from agents import tentative
    from agents.search import is_compiled
    bus, kernel, handed = Bus(), Deciding(closes={"decide"}), []
    got = await retriever.close_by_deciding(bus, kernel, CLAIM2, FINITE, log=lambda *_: None,
                                            later=lambda ev, check: handed.append(check))
    assert is_compiled(got) and got["decided"] == "decide" and got["axioms"] == ["propext"] and kernel.certified == []
    closing = bus.events[-1]["closing"]
    assert closing["closed"] and closing["decided"] == "decide" and closing["note"] == "decided by `decide`, certificate pending"
    cert = await tentative.certify(bus, kernel, CLAIM2, FINITE, got, check=handed[0], log=lambda *_: None)
    assert cert["accepted"] and cert["compiledId"] == got["id"] and cert["decided"] == "decide" and len(kernel.certified) == 1


async def test_the_first_tactic_that_closes_alone_is_named_and_only_the_compiler_and_the_certificate_close():
    _, proof, axioms = await retriever.decides(Deciding(closes={"omega", "norm_num"}), FINITE["lean"], "claim_fin", log=lambda *_: None)
    assert proof.endswith(":= by\n  omega\n") and axioms == ["propext"]               # in DECIDING's order
    t, proof, _ = await retriever.decides(Deciding(closes={"decide +kernel"}), FINITE["lean"], "claim_fin", log=lambda *_: None)
    assert t == "decide +kernel" and proof.endswith(":= by\n  decide +kernel\n")      # tried apart from `decide`, never behind it
    for kernel, note in ((Deciding(), "not decided by"), (Deciding(closes={"decide"}, certify_ok=False), "refused")):
        bus = Bus()
        assert await retriever.close_by_deciding(bus, kernel, CLAIM2, FINITE, log=lambda *_: None) is None
        assert bus.events[-1]["closing"]["closed"] is False and note in bus.events[-1]["closing"]["note"]
        assert [e for e in bus.events if e["type"] == "certificate" and e["accepted"]] == []
    assert retriever.deciding_source("no theorem here", "claim_fin", "decide") is None


async def test_loogle_adds_lemmas_that_exist_here_and_another_revision_is_refused(index, monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from search import client
    asked = []

    async def loogle(request):
        asked.append(request.query["q"])
        return web.json_response({"mathlibRev": request.app["rev"], "count": 3, "hits": [
            {"name": "Foo.Bar.pos_of_ne", "type": "…", "module": "M", "doc": ""}, {"name": "Not.at_this_revision", "type": "…", "module": "M", "doc": ""},
            {"name": "Foo.Bar", "type": "structure", "module": "M", "doc": ""}]})
    app = web.Application()
    app["rev"] = "abc123"
    app.router.add_get("/loogle", loogle)
    srv = TestServer(app)
    await srv.start_server()
    try:
        monkeypatch.setattr(client, "config", lambda name: {"url": f"http://127.0.0.1:{srv.port}", "timeout_s": 5} if name == "loogle" else {})
        bus, llm = Bus(), FakeLLM([], Ledger())
        cands = await retriever.candidates(bus, llm, CLAIM, statement=STATEMENT, log=lambda *_: None)
        assert asked == ["exists_deriv_eq_slope"]                                        # the audit's notions that exist; "deriv" is not in this fake index
        by = {c["decl"]: c["source"] for c in cands}
        assert by.get("Foo.Bar.pos_of_ne") == "loogle" and "Not.at_this_revision" not in by and "Foo.Bar" not in by     # only lemmas that exist here
        app["rev"] = "def456"                                                            # the service was deployed for another Mathlib
        said = []
        bus = Bus()
        cands = await retriever.candidates(bus, llm, CLAIM, statement=STATEMENT, log=said.append)
        assert "Foo.Bar.pos_of_ne" not in {c["decl"] for c in cands} and any("indexes Mathlib def456" in s for s in said)
        assert "deploy search/vm again" in bus.events[-1]["note"]
        monkeypatch.setattr(client, "config", lambda name: {"url": "http://127.0.0.1:9", "timeout_s": 1} if name == "loogle" else {})     # the service is down
        said.clear()
        cands = await retriever.candidates(Bus(), llm, CLAIM, statement=STATEMENT, log=said.append)
        assert cands and any("working from this machine alone" in s for s in said)
    finally:
        await srv.close()


async def test_leansearch_finds_by_the_claims_own_english_before_any_statement_exists(index, monkeypatch):
    """The lemma nobody names. The claim's words go to the self-hosted LeanSearch; only names that exist
    here are kept, another revision is refused, and with the services down this machine's own index still answers."""
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from search import client
    asked = []

    async def search(request):
        asked.append(request.query["q"])
        return web.json_response({"mathlibRev": request.app["rev"], "hits": [
            {"name": "Foo.Bar.pos_of_ne", "kind": "theorem", "informal_name": "Positivity of a nonzero field", "score": 0.71, "source": "ours"},
            {"name": "Renamed.since_the_corpus", "kind": "theorem", "informal_name": "…", "score": 0.7, "source": "published"}]})
    app = web.Application()
    app["rev"] = "abc123"
    app.router.add_get("/search", search)
    srv = TestServer(app)
    await srv.start_server()
    try:
        monkeypatch.setattr(client, "config", lambda name: {"url": f"http://127.0.0.1:{srv.port}", "timeout_s": 5} if name == "leansearch" else {})
        bus, llm = Bus(), FakeLLM([], Ledger())
        cands = await retriever.candidates(bus, llm, CLAIM, log=lambda *_: None)             # no statement yet: before formalising
        assert asked == [CLAIM["prose"]]
        assert [(c["decl"], c["source"]) for c in cands][0] == ("Foo.Bar.pos_of_ne", "leansearch") and "Renamed.since_the_corpus" not in {c["decl"] for c in cands}
        app["rev"] = "def456"
        said = []
        assert "Foo.Bar.pos_of_ne" not in {c["decl"] for c in await retriever.candidates(Bus(), llm, CLAIM, log=said.append) if c["source"] == "leansearch"}
        assert any("indexes Mathlib def456" in s for s in said)
    finally:
        await srv.close()


GOAL = ("f : ℝ → ℝ\na b : ℝ\nhab : a < b\nhc : ContinuousOn f (Set.Icc a b) ∧\n    DifferentiableOn ℝ f (Set.Ioo a b)\nx✝ : a ≤ b\n"
        "⊢ ∃ c ∈ Set.Ioo a b,\n    deriv f c = (f b - f a) / (b - a)")


def test_the_goal_lean_prints_becomes_a_pattern_with_every_local_name_a_hole():
    msgs = [{"severity": "warning", "text": "declaration uses `sorry`"}, {"severity": "information", "text": GOAL}]
    assert retriever.goal_pattern(msgs) == "⊢ ∃ c ∈ Set.Ioo ?a ?b, deriv ?f c = (?f ?b - ?f ?a) / (?b - ?a)"       # the bound `c` stays, the same name is the same hole
    one = lambda hyps, goal: retriever.goal_pattern([{"severity": "information", "text": f"{hyps}\n⊢ {goal}"}])
    assert one("s : Finset ℕ\nn : ℕ", "Finset.card s ≤ n + Nat.cast n") == "⊢ Finset.card ?s ≤ ?n + Nat.cast ?n"      # `n` inside `Finset` and `Nat.cast` is not the local n
    assert one("x✝ : ℝ\nx : ℝ", "x✝ ≤ Real.sqrt x") == "⊢ ?x' ≤ Real.sqrt ?x" or one("x✝ : ℝ\nx : ℝ", "x✝ ≤ Real.sqrt x") == "⊢ ?x ≤ Real.sqrt ?x'"
    assert one("a b : ℝ", "a + b = b + a") is None                          # nothing but holes and symbols says nothing
    assert retriever.goal_pattern([{"severity": "information", "text": "case left\n⊢ P\n\ncase right\n⊢ Q"}]) is None      # several goals: nothing to ask
    assert retriever.goal_pattern([{"severity": "error", "text": "unknown constant"}]) is None
    src = retriever.goal_source(STATEMENT)
    assert src.index("set_option pp.fieldNotation false") < src.index("theorem claim_mvt") and src.rstrip().endswith("intros\n  trace_state\n  sorry")
    assert retriever.goal_source({**STATEMENT, "lean": "def x := 1"}) is None


async def test_what_concludes_the_signed_goal_goes_in_front_when_few_and_behind_when_many(index, monkeypatch):
    class GoalKernel(Kernel):
        async def compile(self, source, names=None, timeout_s=None, **kw):
            if "trace_state" in source:
                self.compiled.append((source, timeout_s))
                return {"ok": True, "messages": [{"severity": "information", "text": GOAL}], "axioms": {}, "seconds": 0.1}
            return await super().compile(source, names, timeout_s)

    asked = []

    def loogle(count, names):
        async def fake(query, *, expect_rev, cfg=None):
            asked.append(query)
            return {"hits": [{"name": n} for n in names], "count": count, "mathlibRev": expect_rev}
        return fake
    had = [{"decl": "deriv", "statement": "", "doc": "", "module": "M", "source": "index"}]
    # without a Loogle nothing is compiled and nothing changes (the tests' default; a box that is down reads the same)
    bus, kernel = Bus(), GoalKernel()
    assert await retriever.by_goal(bus, kernel, CLAIM, STATEMENT, had, log=lambda *_: None) == had and not kernel.compiled and not bus.events
    monkeypatch.setattr(retriever.services, "config", lambda name: {"url": "http://box"})
    monkeypatch.setattr(retriever.services, "loogle", loogle(1, ["exists_deriv_eq_slope", "No.such_lemma"]))
    out = await retriever.by_goal(bus, kernel, CLAIM, STATEMENT, had, log=lambda *_: None)
    assert asked == ["⊢ ∃ c ∈ Set.Ioo ?a ?b, deriv ?f c = (?f ?b - ?f ?a) / (?b - ?a)"]
    assert [(c["decl"], c["source"]) for c in out] == [("exists_deriv_eq_slope", "goal"), ("deriv", "index")]      # only what the workspace's own index has, and in front
    ev = bus.events[-1]
    assert ev["type"] == "lemmas" and ev["statementId"] == "st-1" and ev["query"].startswith("⊢ ∃ c") and ev["note"].startswith("1 lemma of Mathlib concludes")
    assert "exact exists_deriv_eq_slope" in retriever.closing_source(STATEMENT, out)
    monkeypatch.setattr(retriever.services, "loogle", loogle(360, ["exists_deriv_eq_slope"]))
    out = await retriever.by_goal(Bus(), kernel, CLAIM, STATEMENT, had, log=lambda *_: None)
    assert [c["decl"] for c in out] == ["deriv", "exists_deriv_eq_slope"]            # a goal hundreds of lemmas conclude says little: appended
    monkeypatch.setattr(retriever.services, "loogle", loogle(0, []))
    assert await retriever.by_goal(Bus(), kernel, CLAIM, STATEMENT, had, log=lambda *_: None) == had


# the index is not searched by the claim's words, LaTeX and filler included.
HARMONIC = {
    "InnerProductSpace.HarmonicOnNhd": ("def", "def InnerProductSpace.HarmonicOnNhd (f : E → F) (s : Set E) : Prop", "A function is harmonic on a set if its Laplacian vanishes near every point."),
    "InnerProductSpace.laplacian": ("def", "def InnerProductSpace.laplacian (f : E → F) : E → F", "The Laplacian of a function."),
    "InnerProductSpace.HarmonicOnNhd.add": ("theorem", "theorem InnerProductSpace.HarmonicOnNhd.add (hf : HarmonicOnNhd f s) (hg : HarmonicOnNhd g s) : HarmonicOnNhd (f + g) s", "Sums of harmonic functions are harmonic."),
    "Polynomial.existsUnique_nilpotent_sub_and_aeval_eq_zero": ("theorem", "theorem Polynomial.existsUnique_nilpotent_sub_and_aeval_eq_zero …", "Prove that a unique such element exists."),
    "BitVec.add_shiftLeft_vec": ("theorem", "theorem BitVec.add_shiftLeft_vec …", ""),
}


@pytest.fixture
def harmonic(tmp_path, monkeypatch):
    import sqlite3
    db = tmp_path / "h.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
        create table decls(name text primary key, kind text, module text, line integer, statement text, doc text);
        create virtual table fts using fts5(words, doc, statement, content='', tokenize="unicode61 remove_diacritics 2");
        create table named(norm_title text, title text, decl text);
        create table meta(key text primary key, value text);""")
    for name, (kind, st, doc) in HARMONIC.items():
        cur = con.execute("insert into decls values (?,?,?,?,?,?)", (name, kind, "M", 1, st, doc))
        con.execute("insert into fts(rowid, words, doc, statement) values (?,?,?,?)", (cur.lastrowid, mi.name_words(name), doc, st))
    con.commit()
    con.close()
    monkeypatch.setattr(mi, "DB", db)
    monkeypatch.setattr(mi, "available", lambda db=None: True)
    monkeypatch.setattr(mi, "status", lambda db=None: {"rev": "x"})


def test_latex_and_filler_are_not_searched_for():
    words = retriever.plain_words(r"$\vec F(\vec r(x)) = (2x^3, x^2)$, hence $\vec F \cdot d\vec r = 6x^3$, and $\int_0^1 6x^3\,dx = \tfrac{3}{2}$.")
    assert "vec" not in words.lower().split() and "cdot" not in words.lower() and "tfrac" not in words.lower()
    assert retriever.plain_words("Prove that $T$ is unique.") == ""


async def test_the_notions_find_harmonic_functions_and_the_noise_is_left_out(harmonic, monkeypatch):
    from search import client as services

    async def down(*a, **k):
        return {"hits": None, "error": "not configured"}
    monkeypatch.setattr(services, "leansearch", down)

    class Page(Bus):
        async def state(self):
            return {"claims": [{"ref": "d1", "kind": "definition", "prose": "$T$ solves $\\nabla^2 T = 0$ on a closed bounded region $D$, "
                                "with $T = \\varphi$ on its boundary."}]}
    bus = Page()
    llm = FakeLLM([{"match": "librarian.names", "reply": json.dumps({"names": ["Uniqueness of the Dirichlet Problem"],
                                                                      "notions": ["harmonic function", "Laplacian", "Dirichlet problem"]})}], Ledger())
    claim = {"id": "c1", "short": "unique", "kind": "claim", "prose": "Prove that $T$ is unique.", "symbols": {}}
    said = []
    cands = await retriever.candidates(bus, llm, claim, log=said.append)
    decls = [c["decl"] for c in cands]
    assert "InnerProductSpace.HarmonicOnNhd.add" in decls, (decls, said, llm.calls)
    assert not any(d.startswith(("Polynomial.", "BitVec.")) for d in decls), decls
    assert "Definitions on the page" in llm.calls[0]["last"] and "nabla" in llm.calls[0]["last"]
    assert bus.events[0]["notions"] == ["harmonic function", "Laplacian", "Dirichlet problem"]


def test_with_nothing_found_the_formaliser_is_told_what_was_searched_for():
    none = retriever.Found()
    none.notions = ["line integral", "path"]
    assert retriever.prompt_block(none, purpose="formalise").startswith("No Mathlib candidates were found for: line integral, path.")
    assert retriever.prompt_block(none, purpose="prove") == ""



# Pascal's rule as Mathlib states it: no word of "Pascal's identity" or "binomial coefficient" in the name, the statement
# or a docstring
PASCAL = {
    "Nat.choose_succ_succ": ("theorem", "theorem Nat.choose_succ_succ (n k : ℕ) : (n + 1).choose (k + 1) = n.choose k + n.choose (k + 1)", ""),
    "Nat.choose_succ_left": ("theorem", "theorem Nat.choose_succ_left (n k : ℕ) (hk : 0 < k) : (n + 1).choose k = n.choose (k - 1) + n.choose k", ""),
    "Nat.Prime.two_le": ("theorem", "theorem Nat.Prime.two_le {p : ℕ} (hp : p.Prime) : 2 ≤ p", ""),
}


async def test_leansearchs_answer_to_a_name_is_kept_though_it_shares_no_word_with_it(tmp_path, monkeypatch):
    """Pascal's identity is `Nat.choose_succ_succ`: what LeanSearch answers to the name is kept as it ranked it, while its
    answer to a notion still passes the word filter. A formula-only claim's own query is refused before it leaves, which
    is not the service being down."""
    import sqlite3
    from search import client as services
    db = tmp_path / "p.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
        create table decls(name text primary key, kind text, module text, line integer, statement text, doc text);
        create virtual table fts using fts5(words, doc, statement, content='', tokenize="unicode61 remove_diacritics 2");
        create table named(norm_title text, title text, decl text);
        create table meta(key text primary key, value text);""")
    for name, (kind, st, doc) in PASCAL.items():
        cur = con.execute("insert into decls values (?,?,?,?,?,?)", (name, kind, "M", 1, st, doc))
        con.execute("insert into fts(rowid, words, doc, statement) values (?,?,?,?)", (cur.lastrowid, mi.name_words(name), doc, st))
    con.commit()
    con.close()
    monkeypatch.setattr(mi, "DB", db)
    monkeypatch.setattr(mi, "available", lambda db=None: True)
    monkeypatch.setattr(mi, "status", lambda db=None: {"rev": "x"})
    asked = []

    async def leansearch(query, **kw):            # the public service: words only, formulas refused before they leave
        asked.append(query)
        if "$" in query or not any(c.isalpha() for c in query):
            return {"error": "nothing in the query that may leave this machine (formulas stay)", "asked": ""}
        hits = {"Pascal's Identity": ["Nat.choose_succ_succ", "Nat.choose_succ_left"],
                "binomial coefficient": ["Nat.Prime.two_le"]}.get(query, [])
        return {"hits": [{"name": n, "kind": "theorem"} for n in hits]}
    monkeypatch.setattr(services, "leansearch", leansearch)
    llm = FakeLLM([{"match": "librarian.names", "reply": json.dumps({"names": ["Pascal's Identity"], "notions": ["binomial coefficient"]})}], Ledger())
    claim = {"id": "c1", "short": "binomial-recurrence", "kind": "claim", "prose": r"$\binom{n}{k} = \binom{n-1}{k} + \binom{n-1}{k-1}$", "symbols": {}}
    said, faults = [], []
    monkeypatch.setattr(retriever, "fault", lambda *a, **k: faults.append((a, k)))
    bus = Bus()
    cands = await retriever.candidates(bus, llm, claim, log=said.append)
    decls = [c["decl"] for c in cands]
    assert decls[:2] == ["Nat.choose_succ_succ", "Nat.choose_succ_left"], (decls, said)
    assert "Nat.Prime.two_le" not in decls                       # a notion's answer with none of its words: noise
    assert asked == ["Pascal's Identity", "binomial coefficient", claim["prose"]]
    assert not faults and not any("working from this machine alone" in s for s in said), (faults, said)
    assert "note" not in bus.events[0]
