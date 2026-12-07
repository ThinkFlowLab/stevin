"""Closed work reused: a tree proves the same facts many times over when the planner's compiled proofs are thrown
away, a node waits for every lemma of its plan, and nothing compares a node or a row with what has closed."""

import asyncio
import re

from agents import page_lean

from tests.test_hidden_subgoals import make_tree, run_nodes, tree_ctx, signed_parent_page  # noqa: F401
from server.store import fold  # noqa: F401


# ---- the planner's proofs kept ----

class DeclKernel:
    """Compiles a file the way Lean would answer for these tests: a declaration whose body says BAD errors on its line; one
    that says `sorry`, or names a declaration that rests on `sorry`, rests on sorryAx."""

    def __init__(self):
        self.compiled = []

    async def compile(self, source, names=None, timeout_s=None, inspect=False, **kw):
        from tests.fake_agents import _spans
        self.compiled.append(source)
        lines = source.splitlines()
        # what the file imports (a stub in a module) counts first, as Lean reads the imports before the file
        imported = [(n.rsplit(".", 1)[-1], text, -10**6) for m in (kw.get("modules") or {}).values()
                    for n, text, a, _ in _spans(m.splitlines()) if n]
        decls = imported + [(n.rsplit(".", 1)[-1], text, a) for n, text, a, _ in _spans(lines) if n]
        errors, sorry = [], set()
        for n, text, a in decls:
            body = text.split(":=", 1)[1] if ":=" in text else ""
            if "BAD" in body and a >= 0:
                errors.append({"severity": "error", "line": a + 2, "text": "unsolved goals"})
            if re.search(r"\bsorry\b", body) or any(re.search(rf"(?<![\w.']){re.escape(m)}(?![\w'])", body) for m in sorry):
                sorry.add(n)
        out = {"messages": errors, "axioms": {n: ["propext"] + (["sorryAx"] if n in sorry else []) for n in names or []}}
        if inspect:                             # Lean's `uses`, stood in for (tests/test_hidden_subgoals.fake_inspect)
            from tests.test_hidden_subgoals import fake_inspect
            out["inspect"] = fake_inspect(source.replace("lemma ", "theorem "), kw.get("modules"))
        return out


STMT = {"theorem": "claim_q", "lean": "import Mathlib\n\nnamespace Page\n\ntheorem claim_q (f : ℝ → ℝ) : True := by\n  sorry\n\nend Page\n"}


def lem(name, stmt="True"):
    return {"name": name, "statement": f"theorem {name} (f : ℝ → ℝ) : {stmt}"}


def test_the_planner_s_compiled_proofs_are_kept_proved_or_resting_on_siblings_and_a_failing_one_dropped():
    from agents import planner
    lemmas = [lem("claim_q_inv_add"), lem("claim_q_eq_linear"), lem("claim_q_rat_hom"), lem("claim_q_form"), lem("claim_q_cont")]
    first = ("import Mathlib\nnamespace Page\n"
             "lemma claim_q_inv_add (f : ℝ → ℝ) : True := by\n  trivial\n"
             "lemma claim_q_rat_hom (f : ℝ → ℝ) : True := by\n  BAD\n"
             "lemma claim_q_eq_linear (f : ℝ → ℝ) : True := by\n  sorry\n"
             "end Page\n")
    second = ("import Mathlib\nnamespace Page\n"
              "lemma claim_q_form (f : ℝ → ℝ) : True := by\n  have := claim_q_eq_linear f\n  exact claim_q_inv_add f\n"
              "lemma claim_q_cont (f : ℝ → ℝ) : True := by\n  exact claim_q_form f\n"
              "lemma claim_q_inv_add (f : ℝ → ℝ) : False := by\n  trivial\n"          # another statement: not this lemma's proof
              "end Page\n")
    main = "theorem claim_q (f : ℝ → ℝ) : True := by\n  exact claim_q_cont f\n"
    k = DeclKernel()
    kept = asyncio.run(planner.kept_proofs(k, STMT, lemmas, main, [first, second]))
    assert set(kept) == {"claim_q_inv_add", "claim_q_form", "claim_q_cont"}, "rat_hom errs, eq_linear has sorry"
    assert kept["claim_q_inv_add"]["rests"] == [] and "trivial" in kept["claim_q_inv_add"]["proof"]
    assert kept["claim_q_form"]["rests"] == ["claim_q_inv_add", "claim_q_eq_linear"]
    assert kept["claim_q_cont"]["rests"] == ["claim_q_form"]
    assert len(k.compiled) == 2, "compiled again once the erring proof was dropped"
    assert planner.used_lemmas(["claim_q_cont"], [{**l, **kept.get(l["name"], {})} for l in lemmas]) == \
        ["claim_q_inv_add", "claim_q_eq_linear", "claim_q_form", "claim_q_cont"], "rat_hom is not needed"


def test_a_proof_naming_an_adopted_step_is_not_kept():
    from agents import planner
    lemmas = [lem("claim_q_a")]
    f = "import Mathlib\nnamespace Page\nlemma claim_q_a (f : ℝ → ℝ) : True := by\n  exact claim_row_s2\nend Page\n"
    kept = asyncio.run(planner.kept_proofs(DeclKernel(), STMT, lemmas, "theorem claim_q (f : ℝ → ℝ) : True := claim_q_a f",
                                           [f], [{"claimId": "c2", "theorem": "claim_row_s2", "lean": "theorem claim_row_s2 : True := by\n  sorry"}]))
    assert kept == {}


# ---- a node closed by the lemmas its proof uses (R-179 amended) ----

def page29_plan(script):
    """A recorded tree's shape: p_s1 ← inv_pos, form, cont; form ← eq_lin, inv_add, inv_pos; cont ← form; rat not used."""
    hang = asyncio.Event()
    calls = []

    async def plan(t, node):
        if node["theorem"] != "p_s1":
            return None
        names = ["p_s1_inv_add", "p_s1_inv_pos", "p_s1_eq_lin", "p_s1_rat", "p_s1_form", "p_s1_cont"]
        proofs = {"p_s1_inv_add": ([], " by\n  trivial"), "p_s1_inv_pos": ([], " by\n  trivial"),
                  "p_s1_form": (["p_s1_eq_lin", "p_s1_inv_add", "p_s1_inv_pos"], " by\n  exact p_s1_eq_lin"),
                  "p_s1_cont": (["p_s1_form"], " by\n  exact p_s1_form")}
        lemmas = [{"name": n, "statement": f"theorem {n} : True",
                   **({"proof": proofs[n][1], "rests": proofs[n][0]} if n in proofs else {})} for n in names]
        # the lemmas the proof uses, as the planner reports them from Lean
        return {"lemmas": lemmas, "main": page_lean.page_file([], "theorem p_s1 : True := by\n  have := p_s1_inv_pos\n  have := p_s1_form\n  exact p_s1_cont"),
                "mainUses": ["p_s1_inv_pos", "p_s1_form", "p_s1_cont"]}

    async def search(t, node):
        calls.append(node["theorem"])
        if node["theorem"] == "p_s1_rat":
            await hang.wait()
        ok = node["theorem"] == "p_s1_eq_lin"
        return {"status": "closed", "solution": page_lean.page_file([], f"theorem {node['theorem']} : True := trivial")} \
            if ok else {"status": "stopped"}
    return plan, search, calls


def test_page_29_s_plan_closes_by_the_lemmas_its_proof_uses_and_never_searches_the_kept_or_unneeded_ones():
    from agents import tree as T
    _, t, bus, _, _ = make_tree({})
    t.plan, t.search, calls = page29_plan({})
    n = t.new_node(level=1, theorem="p_s1", lean=page_lean.page_file([], "theorem p_s1 : True := by\n  sorry"), title="c1",
                   origin="answer", item="s1")
    assert run_nodes(t, [n]) == ["closed"]
    by = {x["theorem"]: x for x in t.nodes.values()}
    assert calls == ["p_s1", "p_s1_eq_lin"], "only the step itself and the one lemma without a kept proof are searched"
    assert by["p_s1_rat"]["state"] == "unused" and "does not use it" in by["p_s1_rat"]["why"]
    assert by["p_s1_inv_add"]["state"] == "closed" and by["p_s1_inv_add"]["kept"]
    assert by["p_s1_form"]["state"] == "closed" and by["p_s1_cont"]["state"] == "closed"
    whole = t.solutions[n["node"]]
    for name in ("p_s1_inv_add", "p_s1_inv_pos", "p_s1_eq_lin", "p_s1_form", "p_s1_cont"):
        assert f"theorem {name}" in whole
    assert "p_s1_rat" not in whole
    # the record, folded: the same node ready, its file put together by use, as the row's assembly reads it
    nodes = T.latest(bus.evs, "cp")
    assert T.node_ready(n["node"], nodes, set())
    sol = T.solution(n["node"], nodes, {})
    assert "theorem p_s1_cont" in sol and "p_s1_rat" not in sol
    assert t.open_leaves() == []


def test_a_kept_proof_waits_for_the_sibling_it_names_and_is_no_residue_leaf():
    from agents import tree as T
    _, t, bus, _, _ = make_tree({})
    plan, _, _ = page29_plan({})

    async def search(t_, node):
        return {"status": "stopped"}                # eq_lin never closes
    t.plan, t.search = plan, search
    n = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="c1", origin="answer", item="s1")
    run_nodes(t, [n])
    by = {x["theorem"]: x for x in t.nodes.values()}
    assert by["p_s1_form"]["state"] == "planned" and "closed when they are" in by["p_s1_form"]["why"]
    assert n["state"] != "closed"
    leaves = sorted(x["theorem"] for x in t.open_leaves())
    assert "p_s1_form" not in leaves and "p_s1_cont" not in leaves, "a kept proof is no leaf: what it waits on is"
    nodes = T.latest(bus.evs, "cp")
    assert not T.node_ready(by["p_s1_form"]["node"], nodes, set())


def test_a_kept_proof_waiting_on_a_sibling_is_taken_up_again_as_it_stands():
    _, t, _, _, _ = make_tree({})
    ev = {"node": "nd-f", "parentNode": "nd-1", "level": 2, "theorem": "p_s1_form", "lean": "x", "state": "planned", "kept": True,
          "rests": ["nd-e"], "main": "theorem p_s1_form : True := p_s1_eq_lin"}
    n = t.rebuilt(ev, {"nd-f": ev}, {})
    assert n is not None and n["kept"] and n["rests"] == ["nd-e"] and n.get("_keep")


def test_the_row_s_own_plan_rests_only_on_the_lemmas_its_proof_uses_and_is_certified_once_they_close(monkeypatch):
    from agents import planner
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))
    searched = []
    hang = asyncio.Event()

    def callbacks(ctx_, parent, statement, reply):
        async def plan(t, node):
            if node.get("node"):
                return None
            pre = "theorem claim_parent_{} (p : ℕ) : p ∣ p := by"
            return {"lemmas": [{"name": "claim_parent_a", "statement": pre.format("a"), "proof": " by\n  exact dvd_refl p", "rests": []},
                               {"name": "claim_parent_b", "statement": pre.format("b")},
                               {"name": "claim_parent_c", "statement": pre.format("c")},
                               {"name": "claim_parent_d", "statement": pre.format("d"), "proof": " by\n  exact claim_parent_b p",
                                "rests": ["claim_parent_b"]}],
                    "main": planner.preamble_of(statement) + "\ntheorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  have := claim_parent_a p\n"
                            "  exact (claim_parent_d p).trans (dvd_pow_self p (by norm_num))\n" + planner.trailer_of(statement),
                    "mainUses": ["claim_parent_a", "claim_parent_d"]}          # as the planner reports them from Lean (5b)

        async def search(t, node):
            searched.append(node["theorem"])
            if node["theorem"] == "claim_parent_c":
                await hang.wait()
            return {"status": "closed", "solution": node["lean"].replace("sorry", "exact dvd_refl p")}

        async def nothing(*a):
            return None
        return {"attack": nothing, "search": search, "plan": plan, "restate": nothing, "recheck": nothing}
    monkeypatch.setattr(driver, "tree_callbacks", callbacks)
    page = fold(bus.evs)
    parent = next(c for c in page["claims"] if c["id"] == "cp")
    parent = {**parent, "record": {**parent["record"], "plan": {**(parent["record"].get("plan") or {}), "hidden": []}}}

    async def run_parent(use):
        return None                             # the row's own search stopped
    got = asyncio.run(driver.work_tree(ctx, parent, next(e for e in bus.evs if e["id"] == "stp"), parent, page["claims"],
                                       cands=[], stubs=[], run_parent=run_parent))
    cond = [e for e in bus.evs if e["type"] == "search" and e.get("status") == "conditional"][-1]
    by = {e["theorem"]: e for e in bus.evs if e["type"] == "subgoal"}
    names = {e["node"]: e["theorem"] for e in bus.evs if e["type"] == "subgoal"}
    assert sorted(names[a] for a in cond["assumes"]) == ["claim_parent_a", "claim_parent_b", "claim_parent_d"]
    assert searched == ["claim_parent_b"], "c is not used, a and d are kept"
    assert by["claim_parent_c"]["state"] == "unused"
    assert got and got.get("type") == "certificate" and got.get("accepted")
    # the row's proof put together with a namespace per part: each step's theorem at Page (R-252)
    assert "theorem _root_.Page.claim_parent_d" in kernel.certified[-1] and "claim_parent_c" not in kernel.certified[-1]


# ---- the comparison by code ----

S4 = ("theorem s4 (g : ℝ → ℝ) (h1 : ∀ x > 0, 0 < g x) (h2 : ∀ x > 0, ∀ y > 0, g (x + y) = g x + g y) : "
      "∀ q : ℚ, 0 < q → g (q : ℝ) = (q : ℝ) * g 1 := by\n  sorry")
RAT = ("theorem rat_hom (g : ℝ → ℝ) (hadd : ∀ x > 0, ∀ y > 0, g (x + y) = g x + g y) (q : ℚ) (hq : 0 < (q : ℝ)) : "
       "g (q : ℝ) = (q : ℝ) * g 1 := by\n  sorry")
MONO = "theorem mono (g : ℝ → ℝ) (h1 : ∀ x > 0, 0 < g x) : StrictMonoOn g (Set.Ioi 0) := by\n  sorry"


def test_candidates_come_by_type_hash_first_then_by_conclusion_hypotheses_and_binder_form_aside():
    from agents import tree as T
    assert T.conclusion_words(S4, "s4") == T.conclusion_words(RAT, "rat_hom"), "∀ q, 0 < q → P q is (q) (hq) : P q"
    pool = [{"theorem": "mono", "lean": MONO, "typeHash": "h-mono"}, {"theorem": "rat_hom", "lean": RAT}]
    assert [c["theorem"] for c in T.candidates({"theorem": "s4", "lean": S4}, pool)] == ["rat_hom"]
    assert [c["theorem"] for c in T.candidates({"theorem": "s4", "lean": S4, "typeHash": "h-mono"}, pool)] == ["mono", "rat_hom"]
    many = [{"theorem": f"r{i}", "lean": RAT.replace("rat_hom", f"r{i}")} for i in range(9)]
    assert len(T.candidates({"theorem": "s4", "lean": S4}, many)) == 4, "at most four compiled"
    b = T.bridge_file(S4, "s4", "rat_hom", ["noncontinuous_cauchy_que_s1"])
    assert "(try intros)" in b and "simp only [noncontinuous_cauchy_que_s1] at *" in b and "apply rat_hom" in b


def test_closed_facts_leave_out_nodes_resting_on_adopted_steps_and_what_stands_above():
    from agents import driver
    ev = lambda **kw: {"type": "subgoal", "claimId": "c1", **kw}
    evs = [ev(node="a", state="closed", theorem="t_a", lean="theorem t_a : True := by\n  sorry", solution="A"),
           ev(node="b", state="closed", theorem="t_b", lean="theorem t_b : True := by\n  sorry", solution="B", uses=["c4"]),
           ev(node="c", state="closed", theorem="t_c", lean="theorem t_c : True := by\n  sorry", solution="C"),
           ev(node="d", state="searching", theorem="t_d", lean="theorem t_d : True := by\n  sorry")]
    got = driver.closed_facts_on_page(evs, [], skip={"c"})
    assert [f["key"] for f in got] == ["a"]


class BridgeKernel:
    """Compiles a bridged file clean only when it proves `ok_for` from one of `ok_from`; counts compiles."""

    def __init__(self, ok):
        self.ok, self.compiles, self.certified = ok, [], []

    async def compile(self, source, names=None, timeout_s=None, inspect=False):
        self.compiles.append(source)
        good = any(f"apply {b}" in source and f"theorem {a}" in source for a, b in self.ok)
        return {"messages": [] if good or inspect else [{"severity": "error", "line": 3, "text": "no"}],
                "axioms": {n: ["propext"] for n in names or []},
                **({"inspect": {n.rsplit(".", 1)[-1]: {"typeHash": "H"} for n in names or []}} if inspect else {})}

    async def certify(self, name, solution, theorems, challenge=None, timeout_s=None):
        self.certified.append(solution)
        return {"accepted": True, "steps": [], "seconds": {}, "machine": "test", "env": {"toolchain": "v4.34.1", "mathlib": "d13f23b"}}


def test_same_as_closed_compiles_the_bridge_and_returns_the_whole_file():
    from agents import driver
    k = BridgeKernel([("s4", "rat_hom")])
    ctx = {"kernel": k, "log": lambda *a: None}
    pool = [{"key": "nd-m", "kind": "node", "ref": "mono", "theorem": "mono", "lean": MONO,
             "solution": page_lean.page_file([], "theorem mono : True := trivial")},
            {"key": "nd-r", "kind": "node", "ref": "rational homogeneity", "theorem": "rat_hom", "lean": RAT,
             "solution": page_lean.page_file([], "theorem rat_hom : True := trivial")}]
    f, whole = asyncio.run(driver.same_as_closed(ctx, page_lean.page_file([], S4), "s4", pool))
    assert f["key"] == "nd-r" and "theorem rat_hom : True := trivial" in whole and "apply rat_hom" in whole
    assert len(k.compiles) == 1, "mono's conclusion is not s4's: never compiled"


def test_the_gate_at_stating_closes_a_node_from_a_closed_fact_with_no_attack_and_no_search():
    _, t, bus, calls, _ = make_tree({"p_s1": {"search": True}})

    async def compare(tr, node):
        return {"solution": "theorem p_s1 : True := trivial", "ref": "c3"} if node["theorem"] == "p_s1" else None
    t.compare = compare
    n = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="a", origin="answer", item="s1")
    assert run_nodes(t, [n]) == ["closed"]
    assert calls == [] and "follows from c3" in n["why"] and n["sameRef"] == "c3"


def test_the_gate_at_closure_stops_an_open_duplicate_and_closes_it_by_the_other_s_proof():
    _, t, bus, calls, _ = make_tree({})
    hang = asyncio.Event()

    async def search(tr, node):
        calls.append(("search", node["theorem"]))
        if node["theorem"] == "p_dup":
            await hang.wait()
        return {"status": "closed", "solution": f"theorem {node['theorem']} : True := trivial"}

    async def cover(tr, x):
        if x["theorem"] != "p_one":
            return
        dup = next(n for n in tr.nodes.values() if n["theorem"] == "p_dup")
        while dup["state"] != "searching":
            await asyncio.sleep(0)
        await tr.close_from(dup, "theorem p_dup : True := p_one", x["theorem"])
    t.search, t.cover = search, cover
    one = t.new_node(level=1, theorem="p_one", lean="theorem p_one : True := by\n  sorry", title="one", origin="answer", item="s1")
    dup = t.new_node(level=1, theorem="p_dup", lean="theorem p_dup : True := by\n  sorry", title="dup", origin="answer", item="s2")

    async def go():
        t.start(dup)
        t.start(one)
        while any(not x.done() for x in list(t.tasks)):
            await asyncio.gather(*list(t.tasks), return_exceptions=True)
    asyncio.run(go())
    assert dup["state"] == "closed" and "says what p_one says" in dup["why"] and t.solutions[dup["node"]].endswith("p_one")
    closed = [e for e in bus.evs if e["type"] == "subgoal" and e["node"] == dup["node"] and e["state"] == "closed"]
    assert len(closed) == 1, "written closed once, after its own search was stopped"
    assert not hang.is_set()


def test_a_second_closure_cannot_close_a_node_twice():
    _, t, bus, _, _ = make_tree({})
    n = t.new_node(level=1, theorem="p_x", lean="theorem p_x : True := by\n  sorry", title="x", origin="answer", item="s1")

    async def go():
        return await asyncio.gather(t.close_from(n, "A", "one"), t.close_from(n, "B", "two"))
    assert sorted(asyncio.run(go())) == [False, True]
    assert len([e for e in bus.evs if e["type"] == "subgoal" and e["state"] == "closed"]) == 1


def test_prove_compares_the_row_with_the_page_s_closed_nodes_and_certifies_it_from_one(monkeypatch):
    from agents import driver
    ev = lambda seq, **kw: {"board": "t", "page": "1", "ts": seq, "t0": seq, "seq": seq, "author": "w", **kw}
    evs = signed_parent_page(adopted=False)
    evs += [ev(30, type="subgoal", id="sg-x", claimId="c-other", statementId="st-o", node="nd-r", level=1, state="closed",
               theorem="rat_hom", title="rational homogeneity", lean=RAT, solution=page_lean.page_file([], "theorem rat_hom : True := trivial"),
               typeHash="H")]
    driver_, ctx, bus, _ = tree_ctx(monkeypatch, evs)
    k = BridgeKernel([("claim_parent", "rat_hom")])
    ctx.update(kernel=k, log=lambda *a: None)
    st = next(e for e in bus.evs if e["id"] == "stp")
    cert = asyncio.run(driver.close_from_trees(ctx, {"id": "cp", "short": "parent"}, st))
    assert cert and cert["accepted"] and cert["fromTree"]["node"] == "nd-r" and cert["fromTree"]["title"] == "rational homogeneity"
    assert len(k.certified) == 1


# ---- the next Ideas told what the tree did, on any row ----

def test_the_next_ideas_is_told_the_tree_on_a_row_without_a_selected_answer():
    from agents.context import outcome_block
    row = {"id": "c1", "ref": "c1", "record": {}}
    lean = lambda n, t="True": f"theorem {n} (g : ℝ → ℝ) : {t} := by\n  sorry"
    nodes = [{"node": "a", "level": 1, "state": "closed", "theorem": "c1_eq_linear", "title": "linear", "lean": lean("c1_eq_linear", "g 1 = g 1")},
             {"node": "b", "level": 2, "state": "closed", "theorem": "c1_form_lin", "title": "linear again", "lean": lean("c1_form_lin", "g 1 = g 1")},
             {"node": "c", "level": 1, "state": "open", "theorem": "c1_form", "title": "closed form", "lean": lean("c1_form"),
              "why": "turns spent"}]
    text = outcome_block(row, [row], nodes, failed=["closed form", "f is continuous"])
    assert "Proved by the kernel and kept" in text and "linear" in text
    assert text.count("g 1 = g 1") == 1, "a fact closed twice is told once, the plan's own step first"
    assert "What failed in the tree" in text and "closed form" in text and "f is continuous" in text
    assert outcome_block(row, [row], []) == ""


def test_the_residue_s_ideas_request_carries_its_job_statement_and_reply(monkeypatch):
    from agents import driver

    class Told:
        job = "jb-1"
    _, ctx, bus, _ = tree_ctx(monkeypatch, signed_parent_page())
    ctx["told"] = Told()
    _, t, _, _, _ = make_tree({})
    t.bus = bus
    for i in range(6):
        n = t.new_node(level=1, theorem=f"p_s{i}", lean=f"theorem p_s{i} : True := by\n  sorry", title=f"s{i}", origin="planner")
        n["state"] = "open"

    async def none(*a, **k):
        return "none", None, None
    monkeypatch.setattr(driver, "assembled_certificate", none)
    parent = {"id": "cp", "short": "parent", "ref": "c1"}
    asyncio.run(driver.make_residue(ctx, t, parent, {"id": "stp", "theorem": "claim_parent"}, stopped=False))
    rq = [e for e in bus.evs if e["type"] == "request" and e.get("verb") == "ideas"][-1]
    assert rq["forJob"] == "jb-1" and rq["statementId"] == "stp" and rq["replyId"] == "rp1" and len(rq["failed"]) == 6


# ---- a signed definition row is not a row to prove ----

class NameCheckingKernel(BridgeKernel):
    """Refuses a name that is no Lean declaration as kernel/service.py does (HTTP 400, which the client turns into a fault
    and an empty result); records every name it was sent."""

    def __init__(self):
        super().__init__([])
        self.names = []

    async def compile(self, source, names=None, timeout_s=None, inspect=False):
        from kernel.certificate import valid_decl_name
        self.names += list(names or [])
        if not all(valid_decl_name(n) for n in names or []):
            return {"ok": False, "messages": [{"severity": "error", "line": 0, "col": 0, "text": "kernel service: need source"}],
                    "axioms": {}, "seconds": 0}
        return await super().compile(source, names, timeout_s, inspect)


def test_the_gate_at_closure_never_compares_a_closed_node_with_a_signed_definition_row():
    from agents import driver, tree as T
    from agents import page_lean as pl
    from tests.test_hidden_subgoals import TreeBus
    ev = lambda seq, **kw: {"board": "t", "page": "1", "ts": seq, "t0": seq, "seq": seq, "author": "w", **kw}
    decl = "def r (n : ℕ) : Prop := ∃ k, n = k ^ 2"
    evs = signed_parent_page(adopted=False) + [
        ev(20, type="stroke", id="sd", points=[[0, 40], [5, 45]]),
        ev(21, type="claim", id="cd1", strokeIds=["sd"], short="sq", prose="Let r …", kind="definition", defines="r"),
        ev(22, type="statement", id="st-d", claimId="cd1", author="formaliser", name="DSqV1", theorem="", definition=True, decl=decl,
           decls=["r"], hashes={"r": "v4:h"}, uses={"r": []}, lean=pl.page_file([{"names": ["r"], "decl": decl}], ""), readback="r is a square"),
        ev(23, type="signature", id="sg-d", claimId="cd1", statementId="st-d", signer="w")]
    bus = TreeBus(evs)
    state = asyncio.run(bus.state())
    assert next(c for c in state["claims"] if c["id"] == "cd1").get("signedStatementId") == "st-d", "the definition row is signed"
    k = NameCheckingKernel()
    ctx = {"bus": bus, "log": lambda *a: None, "llm_for": lambda role: None, "kernel": k, "ledger": None, "oracles": {}, "budgets": {}}
    parent = next(c for c in state["claims"] if c["id"] == "cp")
    st = next(e for e in evs if e.get("id") == "stp")
    cbs = driver.tree_callbacks(ctx, parent, st, None)
    t = T.Tree({"bus": bus}, {"id": "cp", "ref": "c1"}, st, reply={"id": "rp1"}, slots=asyncio.Semaphore(4),
               **{k_: cbs[k_] for k_ in ("attack", "search", "plan", "restate", "recheck")})
    x = t.new_node(level=1, theorem="p_one", lean="theorem p_one (p : ℕ) : p ∣ p ^ 3 := by\n  sorry", title="one", origin="answer", item="s1")
    x["typeHash"] = "H"
    t.solutions[x["node"]] = page_lean.page_file([], "theorem p_one (p : ℕ) : p ∣ p ^ 3 := by\n  exact dvd_pow_self p (by norm_num)")
    asyncio.run(cbs["cover"](t, x))
    assert "" not in k.names, f"the kernel was sent a definition row's empty theorem name: {k.names}"
    assert "claim_parent" in k.names, "the signed claim row is still compared"


def test_a_closed_lemma_of_the_last_plan_stands_above_the_skeleton_under_its_own_head_and_not_among_the_closed_facts(monkeypatch):
    """`page.closed_facts` says to state a closed fact as a lemma; what stands above the skeleton is never stated
    again. So a closed lemma of the node's last plan is told under its own head and left out of the tool's result."""
    from agents import driver, planner, portable
    from tests.test_races import small_tree

    class Bus:
        def __init__(self, evs):
            self.evs = evs

        async def events(self):
            return self.evs

        async def event(self, i):
            return None

        async def state(self):
            return {"claims": [{"id": "c", "ref": "c1"}], "definitions": []}

        async def append(self, ev):
            self.evs.append(ev)
            return ev
    lem = page_lean.page_file([], "theorem c_l1 : True := by\n  sorry")
    other = page_lean.page_file([], "theorem c_o : 1 = 1 := by\n  sorry")
    evs = [{"type": "subgoal", "claimId": "c", "node": "l1", "state": "closed", "theorem": "c_l1", "lean": lem, "solution": "L1"},
           {"type": "subgoal", "claimId": "c", "node": "o", "state": "closed", "theorem": "c_o", "lean": other, "solution": "O"}]
    bus = Bus(evs)
    node = {"node": "n", "level": 1, "theorem": "c_s1", "lean": page_lean.page_file([], "theorem c_s1 : True := by\n  sorry"),
            "state": "searching", "_proved": [{"node": "l1", "theorem": "c_l1", "lean": lem, "title": "l1"}]}
    got = {}

    async def plan(llm, kernel, st, *, tools, stubs, **kw):
        got["tools"], got["stubs"] = tools, stubs
        return {"failed": "no plan", "cls": "model"}
    monkeypatch.setattr(planner, "plan", plan)
    monkeypatch.setattr(portable, "usable", lambda ctx, claims: asyncio.sleep(0, claims))
    ctx = {"bus": bus, "log": lambda *a: None, "llm_for": lambda role: None, "kernel": None, "ledger": None,
           "budgets": {"formal": {"max_concurrent": 2}}}
    cbs = driver.tree_callbacks(ctx, {"id": "c", "ref": "c1"}, {"id": "st", "theorem": "c", "lean": "L"}, None)
    t = small_tree(bus, [node])
    t.conditions = []
    asyncio.run(cbs["plan"](t, node))
    assert [s["theorem"] for s in got["stubs"]] == ["c_l1"] and got["stubs"][0]["lastPlan"]
    tool = next(x for x in got["tools"] if x.name == "page.closed_facts")
    said = asyncio.run(tool.handler({}))
    assert "c_o" in said and "c_l1" not in said and "above your skeleton" not in said
    monkeypatch.setattr("agents.assemble.stub_block", lambda stubs, seen=None: "\n".join(f"theorem {s['theorem']} : True := by\n  sorry" for s in stubs))
    told = planner.stubs_told(got["stubs"])
    assert "Lemmas of your last plan that the kernel closed:\n```lean\ntheorem c_l1" in told
    assert "Steps of the plan the mathematician adopted" not in told and "The plan's toolkit:" not in told
