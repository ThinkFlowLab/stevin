"""The files code writes to join a node, read by Lean as Parts before they are joined (R-256,
doc/spec/4-proof/assembly-and-reuse.md): a residue leaf's projection from the residue (`server/plans.projection_file`,
`agents/tree.projection_of`) and the bridge from a proved fact or a closed node to a statement worded otherwise
(`agents/tree.bridge_file`, stored on a node by `link`, written by `on_closed` and `bridged`). A text Lean has not read
is never joined by its text: the assembly ends on `assemble.NotRead`, which says which part and why, and the job ends on
the row's warning sign.

Lean's answers come from tests/fixtures/outlines/recorded.jsonl (tests/conftest.py); the real kernel compiles the same
joins in tests/test_bridges_and_projections_slow.py."""

import asyncio

import pytest

from agents import assemble, driver, faults, lean_read, leanfile, page_lean, tree, well_formed
from server import plans
from tests.test_hidden_subgoals import TreeBus, TreeKernel, make_tree, signed_parent_page

# ---- a residue of three open leaves, as `residue_lean` writes it, and its proof ----

DEF = {"names": ["c_f"], "decl": "def c_f (n : ℕ) : ℕ := n + 1"}
LEAVES = [
    {"node": "n1", "theorem": "c_s1", "state": "residue",
     "lean": page_lean.page_file([], "theorem c_s1 (p : ℕ) (hp : 0 < p) : p ∣ p := by\n  sorry")},
    {"node": "n2", "theorem": "c_s2", "state": "residue",
     "lean": page_lean.page_file([], "theorem c_s2 : (2 : ℕ) ∣ 4 := by\n  sorry")},
    {"node": "n3", "theorem": "c_s3", "state": "residue",
     "lean": page_lean.page_file([DEF], "theorem c_s3 (n : ℕ) : c_f n = n + 1 := by\n  sorry")},
]
RESIDUE = plans.residue_lean(LEAVES, "c_residue")
PROOF = RESIDUE.replace("  sorry", "  exact ⟨fun p _ => dvd_refl p, by norm_num, fun n => rfl⟩")


def leaf(k: int) -> dict:
    """The k-th leaf as the tree records it: in the residue row `c-res`, the k-th of three conjuncts."""
    return {**LEAVES[k], "residue": {"claimId": "c-res", "theorem": "c_residue", "k": k, "n": 3}}


def read(*items) -> int:
    """(text, theorem, statement) each read by Lean as a Part, as `driver.read_glue` has them read."""
    return asyncio.run(well_formed.read_parts(None, [well_formed.item(t, th, st) for t, th, st in items], log=lambda *a: None))


def test_a_node_that_is_no_residue_leaf_has_no_projection():
    assert tree.projection_of({"node": "x", "state": "closed", "theorem": "c_s1", "lean": LEAVES[0]["lean"]}) is None
    assert tree.projection_of({**leaf(0), "state": "open"}) is None
    # a leaf whose statement cannot be read has none either: nothing is joined for it
    assert tree.projection_of({**leaf(0), "lean": "theorem broken"}) is None


def test_each_leaf_is_proved_by_its_own_conjunct_with_its_type_and_its_page_definitions():
    one, two, three = (tree.projection_of(leaf(k)) for k in range(3))
    assert "theorem c_s1 : ∀ (p : ℕ) (hp : 0 < p), p ∣ p :=\n  c_residue.1" in one
    assert "theorem c_s2 : (2 : ℕ) ∣ 4 :=\n  c_residue.2.1" in two
    assert "theorem c_s3 : ∀ (n : ℕ), c_f n = n + 1 :=\n  c_residue.2.2" in three
    assert "def c_f" in three and "def c_f" not in one, "a leaf's page definitions travel with its projection only"
    assert all(leanfile.leanid.namespaced(p) for p in (one, two, three))
    alone = {**leaf(0), "residue": {"claimId": "c-res", "theorem": "c_residue", "k": 0, "n": 1}}
    assert tree.projection_of(alone).rstrip().endswith(":=\n  c_residue\n\nend Page"), "a residue of one leaf is the leaf"
    assert plans.projection(0, 4) == ".1" and plans.projection(2, 4) == ".2.2.1" and plans.projection(3, 4) == ".2.2.2"


def test_a_projection_lean_has_not_read_is_never_joined_and_the_error_says_why():
    nodes = {"n1": leaf(0)}
    with pytest.raises(assemble.NotRead, match="2 of the 2 files of this proof were not read by Lean as parts") as e:
        tree.solution("n1", nodes, {"c-res": PROOF})
    assert e.value.texts == [PROOF, tree.projection_of(leaf(0))]
    read((PROOF, "c_residue", RESIDUE))                   # the residue's proof read, the projection not
    with pytest.raises(assemble.NotRead, match=r"1 of the 2 files of this proof was not read by Lean as parts, so the proof is not put together \(not read yet\)"):
        tree.solution("n1", nodes, {"c-res": PROOF})


@pytest.mark.parametrize("k", [0, 1, 2])
def test_each_leaf_s_projection_is_read_as_a_part_and_joined_with_the_residue_s_proof(k):
    nodes = {f"n{k + 1}": leaf(k)}
    proj = tree.projection_of(leaf(k))
    assert read((PROOF, "c_residue", RESIDUE), (proj, LEAVES[k]["theorem"], LEAVES[k]["lean"])) == 2
    whole = tree.solution(f"n{k + 1}", nodes, {"c-res": PROOF})
    th = LEAVES[k]["theorem"]
    assert whole.index("theorem c_residue") < whole.index(f"theorem {th} ")
    assert whole.count("theorem c_residue") == 1 and whole.count(f"theorem {th} ") == 1
    assert whole.count("def c_f") == 1, "the residue's page definition and the leaf's, declared once"
    assert f"c_residue{plans.projection(k, 3)}" in whole and "sorry" not in whole
    assert whole.count("namespace Page") == 1 and whole.rstrip().endswith("end Page")
    assert leanfile.known(whole).theorem == th, "the join is a Part too: a planned node above the leaf joins it again"
    # the row's assembly takes the same two files, each with a namespace of its own (`leaves`, R-252)
    assert tree.leaves(f"n{k + 1}", nodes, {"c-res": [PROOF]}) == [PROOF, proj]


def test_a_residue_leaf_whose_residue_is_not_proved_has_no_proof_and_asks_for_nothing():
    assert tree.solution("n1", {"n1": leaf(0)}, {}) is None
    assert tree.leaves("n1", {"n1": leaf(0)}, {}) is None


def test_a_planned_node_above_a_residue_leaf_joins_the_leaf_s_projection():
    """A plan whose lemma stayed open and went into the residue: the plan's proof, the residue's proof and the lemma's
    projection, all read as Parts, put together into the planned step's file."""
    lemma = {**leaf(1), "node": "n2", "parentNode": "p"}
    main = page_lean.page_file([], "theorem c_top : (2 : ℕ) ∣ 4 ∧ True := by\n  exact ⟨c_s2, trivial⟩")
    nodes = {"p": {"node": "p", "theorem": "c_top", "state": "planned", "main": main,
                   "lean": page_lean.page_file([], "theorem c_top : (2 : ℕ) ∣ 4 ∧ True := by\n  sorry")}, "n2": lemma}
    read((PROOF, "c_residue", RESIDUE), (tree.projection_of(lemma), "c_s2", lemma["lean"]), (main, "c_top", nodes["p"]["lean"]))
    whole = tree.solution("p", nodes, {"c-res": PROOF})
    assert whole.index("theorem c_residue") < whole.index("theorem c_s2 ") < whole.index("theorem c_top ")
    assert "c_residue.2.1" in whole


def test_the_row_s_assembly_reads_every_projection_and_stored_bridge_before_it_joins(monkeypatch):
    """`read_glue`: a residue leaf's projection and a linked node's bridge are among the texts Lean reads, each with its
    node's theorem and statement, so the row's assembly finds them as Parts."""
    bridge = page_lean.page_file([], "theorem c_b : True := by\n  exact c_other")
    nodes = {"n1": leaf(0), "nb": {"node": "nb", "theorem": "c_b", "state": "closed", "sameAs": "c-o", "bridge": bridge,
                                   "lean": page_lean.page_file([], "theorem c_b : True := by\n  sorry")}}
    asked = []

    async def read_parts(kernel, items, log=print, batch=60):
        asked.extend(items)
        return 0
    monkeypatch.setattr(well_formed, "read_parts", read_parts)
    ctx = {"bus": TreeBus([]), "kernel": None, "log": lambda *a: None}
    asyncio.run(driver.read_glue(ctx, {"id": "c-row"}, {"id": "st", "theorem": "c_row", "lean": ""}, {"assumes": []}, nodes,
                                 {"c-res": PROOF}))
    by_text = {x["text"]: x for x in asked}
    proj = tree.projection_of(leaf(0))
    assert by_text[proj]["theorem"] == "c_s1" and by_text[proj]["statement"] == LEAVES[0]["lean"]
    assert by_text[bridge]["theorem"] == "c_b"
    assert PROOF in by_text, "the residue's proof, which the projection names"


# ---- bridges: a fact proved, to a statement worded otherwise ----

ROW = page_lean.page_file([], "theorem claim_parent_s2 (p : ℕ) : p ∣ p ^ 2 := by\n  sorry")     # signed_parent_page's c2
NODE = page_lean.page_file([], "theorem claim_parent_x : ∀ q : ℕ, q ∣ q ^ 2 := by\n  sorry")
NODE_SOL = page_lean.page_file([], "theorem claim_parent_x : ∀ q : ℕ, q ∣ q ^ 2 := by\n  exact fun q => dvd_pow_self q two_ne_zero")


def bridge(lean=ROW, theorem="claim_parent_s2", by="claim_parent_x", unfold=()) -> str:
    asyncio.run(lean_read.outlines(None, [lean], log=lambda *a: None))      # bridge_file reads the statement by Lean
    return tree.bridge_file(lean, theorem, by, list(unfold))


def test_a_bridge_lean_has_not_read_is_never_joined():
    b = bridge()
    with pytest.raises(assemble.NotRead) as e:
        assemble.assemble([NODE_SOL], b)
    assert e.value.texts == [NODE_SOL, b]
    read((NODE_SOL, "claim_parent_x", NODE))
    with pytest.raises(assemble.NotRead, match="1 of the 2 files") as e:
        assemble.assemble([NODE_SOL], b)
    assert e.value.texts == [b]


def test_a_bridge_read_as_a_part_is_joined_after_the_fact_it_applies():
    b = bridge()
    assert "apply claim_parent_x" in b and "theorem claim_parent_s2 (p : ℕ) : p ∣ p ^ 2" in b and "sorry" not in b
    assert read((NODE_SOL, "claim_parent_x", NODE), (b, "claim_parent_s2", ROW)) == 2
    whole = assemble.assemble([NODE_SOL], b)
    assert whole.index("theorem claim_parent_x ") < whole.index("theorem claim_parent_s2 ")
    assert whole.count("namespace Page") == 1 and "sorry" not in whole
    assert leanfile.known(whole).theorem == "claim_parent_s2", "the joined file is the row's proof, a Part itself"


def test_a_bridge_through_a_page_definition_keeps_the_definition_once():
    row = page_lean.page_file([DEF], "theorem c_row (n : ℕ) : c_f n = n + 1 := by\n  sorry")
    fact = page_lean.page_file([DEF], "theorem c_fact : ∀ n : ℕ, c_f n = n + 1 := by\n  intro n\n  rfl")
    b = bridge(row, "c_row", "c_fact", ["c_f"])
    assert "simp only [c_f]" in b
    read((fact, "c_fact", fact.replace("intro n\n  rfl", "sorry")), (b, "c_row", row))
    whole = assemble.assemble([fact], b)
    assert whole.count("def c_f") == 1 and whole.index("theorem c_fact ") < whole.index("theorem c_row ")


def test_a_bridge_a_link_stores_on_a_node_is_read_when_the_node_is_recorded():
    """`link` returns the bridge from the adopted step (`sameAs`), and the tree records it with the node (`Tree.put`):
    Lean reads it then, so the row's assembly finds it a Part (`tree.solution`, `tree.leaves`)."""
    _, t, bus, _, _ = make_tree({})
    n = t.new_node(level=1, theorem="claim_parent_x", lean=NODE, title="x", origin="answer", item="s1")
    b = page_lean.page_file([], "theorem claim_parent_x : ∀ q : ℕ, q ∣ q ^ 2 := by\n  exact fun q => claim_parent_s2 q")
    assert leanfile.known(b) is None
    asyncio.run(t.put(n, sameAs="c-rp1-s2", bridge=b))
    assert leanfile.known(b) is not None and leanfile.known(b).theorem == "claim_parent_x"
    adopted = page_lean.page_file([], "theorem claim_parent_s2 (p : ℕ) : p ∣ p ^ 2 := by\n  exact dvd_pow_self p two_ne_zero")
    read((adopted, "claim_parent_s2", ROW))
    whole = tree.solution(n["node"], {n["node"]: n}, {"c-rp1-s2": adopted})
    assert whole.index("theorem claim_parent_s2 ") < whole.index("theorem claim_parent_x ")
    assert tree.leaves(n["node"], {n["node"]: n}, {"c-rp1-s2": [adopted]}) == [adopted, b]


def test_a_kept_proof_set_when_its_node_is_made_is_read_at_the_node_s_first_record():
    """A node's file set before its first `put` (a kept lemma's) is read then, not only a file the `put` itself sets."""
    _, t, _, _, _ = make_tree({})
    n = t.new_node(level=1, theorem="claim_parent_x", lean=NODE, title="x", origin="answer", item="s1")
    n["solution"] = NODE_SOL
    asyncio.run(t.put(n, state="closed"))
    assert leanfile.known(NODE_SOL) is not None


def callbacks(monkeypatch):
    """The driver's own tree callbacks on signed_parent_page (c2 signed as `claim_parent_s2`); the row's certificate
    check stood in for: what `give_row` would certify is kept."""
    bus = TreeBus(signed_parent_page(adopted=True))
    given = []

    async def give_row(ctx, row, st, whole, *, source, node, **kw):
        given.append((row["id"], whole))
    monkeypatch.setattr(driver, "give_row", give_row)
    said = []
    ctx = {"bus": bus, "log": said.append, "llm_for": lambda role: None, "kernel": TreeKernel(), "ledger": None,
           "oracles": {}, "budgets": {"formal": {"max_concurrent": 4}}}
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    return driver.tree_callbacks(ctx, parent, statement, None), given, said


class Closed:
    """The tree as `on_closed` reads it: the node's accepted proof."""
    def __init__(self, sols):
        self.solutions = sols


def test_a_closed_node_gives_the_adopted_step_its_proof_through_the_bridge_read_as_a_part(monkeypatch):
    cbs, given, _ = callbacks(monkeypatch)
    node = {"node": "nx", "theorem": "claim_parent_x", "lean": NODE, "gives": "c-rp1-s2"}
    asyncio.run(cbs["on_closed"](Closed({"nx": NODE_SOL}), node))
    ((row, whole),) = given
    assert row == "c-rp1-s2"
    assert whole.index("theorem claim_parent_x ") < whole.index("theorem claim_parent_s2 ") and "apply claim_parent_x" in whole
    assert leanfile.known(whole).theorem == "claim_parent_s2"


def test_a_closed_node_whose_proof_lean_cannot_read_gives_nothing_and_the_row_says_why(monkeypatch):
    cbs, given, _ = callbacks(monkeypatch)
    said = []
    monkeypatch.setattr(faults, "fault", lambda where, text, **kw: said.append((where, text)))
    well_formed.UNREAD[leanfile.sha(NODE_SOL)] = "`variable (q : ℕ)`: binders the page's namespace does not keep"
    node = {"node": "nx", "theorem": "claim_parent_x", "lean": NODE, "gives": "c-rp1-s2", "ref": "x"}
    asyncio.run(cbs["on_closed"](Closed({"nx": NODE_SOL}), node))
    assert given == []
    ((where, text),) = said
    assert "giving claim_parent_x to" in where
    assert "1 of the 2 files of this proof was not read by Lean as parts" in text and "binders" in text


class CleanKernel(TreeKernel):
    """Compiles every file clean: what `bridged` sends it, kept."""
    def __init__(self):
        super().__init__()
        self.sent = []

    async def compile(self, source, names=None, **kw):
        self.sent.append(source)
        return await super().compile(source, names, **kw)


def test_a_proved_fact_is_reused_through_a_bridge_read_as_a_part(monkeypatch):
    k = CleanKernel()
    fact = {"theorem": "claim_parent_x", "lean": NODE, "solution": NODE_SOL}
    whole = asyncio.run(driver.bridged(k, ROW, "claim_parent_s2", fact, []))
    assert whole and k.sent == [whole]
    assert whole.index("theorem claim_parent_x ") < whole.index("theorem claim_parent_s2 ")


def test_a_proved_fact_lean_cannot_read_is_not_reused_and_nothing_is_compiled(monkeypatch):
    k, said = CleanKernel(), []
    monkeypatch.setattr(driver, "log", said.append)
    well_formed.UNREAD[leanfile.sha(NODE_SOL)] = "Lean printed no outline for it"
    fact = {"theorem": "claim_parent_x", "lean": NODE, "solution": NODE_SOL}
    assert asyncio.run(driver.bridged(k, ROW, "claim_parent_s2", fact, [])) is None
    assert k.sent == [] and any("bridge to claim_parent_s2 from claim_parent_x" in s and "no outline" in s for s in said)
    # a fact recorded outside the page's namespace is never read as a part, and never joined by its text
    old = NODE_SOL.replace("namespace Page\n\n", "").replace("\nend Page\n", "")
    assert asyncio.run(driver.bridged(k, ROW, "claim_parent_s2", {**fact, "solution": old}, [])) is None and k.sent == []


# ---- a closed step whose proof uses its plan's toolkit (R-197) ----

TK = page_lean.page_file([], "theorem claim_parent_tk_sq (q : ℕ) : q ∣ q ^ 2 := by\n  exact dvd_pow_self q two_ne_zero")
TK_OLD = page_lean.page_file([], "theorem claim_parent_tk_old (q : ℕ) : q ∣ q := by\n  exact dvd_refl q")
NODE_TK_SOL = page_lean.page_file([], "theorem claim_parent_x : ∀ q : ℕ, q ∣ q ^ 2 := by\n  exact fun q => claim_parent_tk_sq q")


def toolkit_page() -> list[dict]:
    """A tree's closed step at level 1 of plan rp-2, and a closed lemma below it, whose proofs use rp-2's toolkit; an
    earlier plan rp-1 had a toolkit of its own."""
    sg = lambda node, **kw: {"type": "subgoal", "claimId": "cp", "statementId": "stp", "node": node, "state": "closed", **kw}
    return [{"type": "toolkit", "claimId": "cp", "statementId": "stp", "replyId": "rp-1", "file": TK_OLD},
            {"type": "toolkit", "claimId": "cp", "statementId": "stp", "replyId": "rp-2", "file": TK},
            sg("nd-x", level=1, replyId="rp-2", theorem="claim_parent_x", lean=NODE, solution=NODE_TK_SOL),
            sg("nd-y", level=2, parentNode="nd-x", replyId=None, theorem="claim_parent_y", lean=NODE.replace("_x", "_y"),
               solution=NODE_TK_SOL.replace("_x", "_y"))]


def test_a_closed_step_carries_its_own_plan_s_toolkit_and_a_lemma_below_it_the_step_s():
    evs = toolkit_page()
    nodes = {e["node"]: e for e in evs if e["type"] == "subgoal"}
    assert driver.node_plan(nodes["nd-y"], nodes) == "rp-2" and driver.node_plan(nodes["nd-x"], nodes) == "rp-2"
    subgoals = [e for e in evs if e["type"] == "subgoal"]
    facts = driver.closed_facts_on_page(subgoals, [], toolkits=[e for e in evs if e["type"] == "toolkit"])
    assert {f["theorem"]: f["toolkit"] for f in facts} == {"claim_parent_x": [TK], "claim_parent_y": [TK]}
    # a tree with no toolkit gives none; without the toolkit events, nothing is guessed
    assert "toolkit" not in driver.closed_facts_on_page(subgoals, [], toolkits=[{"type": "toolkit", "claimId": "other",
                                                                                  "statementId": "stp", "file": TK}])[0]
    assert "toolkit" not in driver.closed_facts_on_page(subgoals, [])[0]


def test_a_closed_step_that_uses_its_toolkit_is_reused_with_the_toolkit_before_it():
    k = CleanKernel()
    fact = {"theorem": "claim_parent_x", "lean": NODE, "solution": NODE_TK_SOL, "toolkit": [TK], "preludes": [TK]}
    whole = asyncio.run(driver.bridged(k, ROW, "claim_parent_s2", fact, []))
    assert whole and k.sent == [whole]
    assert whole.index("claim_parent_tk_sq (q") < whole.index("theorem claim_parent_x ") < whole.index("theorem claim_parent_s2 ")
    assert whole.count("claim_parent_tk_sq (q") == 1


class RefusingKernel(CleanKernel):
    """What Lean says of a file that uses a lemma it does not hold."""
    async def compile(self, source, names=None, **kw):
        self.sent.append(source)
        return {"ok": False, "messages": [{"severity": "error", "text": "Unknown identifier `claim_parent_tk_sq`"}], "axioms": {}}


def test_a_bridge_that_does_not_compile_says_so_in_the_log(monkeypatch):
    k, said = RefusingKernel(), []
    monkeypatch.setattr(driver, "log", said.append)
    fact = {"theorem": "claim_parent_x", "lean": NODE, "solution": NODE_TK_SOL}
    assert asyncio.run(driver.bridged(k, ROW, "claim_parent_s2", fact, [])) is None
    assert any("bridge to claim_parent_s2 from claim_parent_x: does not compile: Unknown identifier `claim_parent_tk_sq`" in s
               for s in said)


# ---- reading: what is set aside, what is read again ----

def test_a_text_lean_printed_no_outline_for_is_set_aside_and_the_rest_of_its_batch_is_read(monkeypatch):
    bad = page_lean.page_file([], "theorem c_bad : True := by\n  exact c_unknown_bad")
    real = lean_read._batch

    async def batch(kernel, chunk):
        if any(t == bad for t, _ in chunk):
            raise lean_read.NoOutline("Lean printed no outline for a file")
        return await real(kernel, chunk)
    monkeypatch.setattr(lean_read, "_batch", batch)
    said = []
    n = asyncio.run(well_formed.read_parts(None, [well_formed.item(PROOF, "c_residue", RESIDUE), well_formed.item(bad, "c_bad"),
                                                  well_formed.item(NODE_SOL, "claim_parent_x", NODE)], log=said.append))
    assert n == 2 and leanfile.known(PROOF) and leanfile.known(NODE_SOL) and not leanfile.known(bad)
    assert "printed no outline" in well_formed.UNREAD[leanfile.sha(bad)]
    assert any("c_bad: not a part" in s for s in said)
    with pytest.raises(assemble.NotRead, match="printed no outline") as e:
        assemble.assemble([PROOF, bad], NODE_SOL)
    assert e.value.texts == [bad]
    # set aside once: not sent to Lean again
    assert asyncio.run(well_formed.read_parts(None, [well_formed.item(bad, "c_bad")], log=said.append)) == 0


def test_a_text_lean_was_not_asked_about_is_not_set_aside(monkeypatch):
    async def down(kernel, chunk):
        raise lean_read.Unread("the kernel did not read 1 file(s) (HTTP 503)")
    monkeypatch.setattr(lean_read, "CACHE", {})
    monkeypatch.setattr(lean_read, "_batch", down)
    said = []
    assert asyncio.run(well_formed.read_parts(None, [well_formed.item(PROOF, "c_residue", RESIDUE)], log=said.append)) == 0
    assert well_formed.UNREAD == {} and any("read again next time" in s for s in said)
    with pytest.raises(assemble.NotRead, match="not read yet"):
        assemble.assemble([PROOF], NODE_SOL)


def test_a_text_that_does_not_declare_its_theorem_is_set_aside_with_lean_s_reason():
    said = []
    assert asyncio.run(well_formed.read_parts(None, [well_formed.item(NODE_SOL, "claim_parent_other", NODE)], log=said.append)) == 0
    assert "does not declare claim_parent_other" in well_formed.UNREAD[leanfile.sha(NODE_SOL)]
    assert any("not a part" in s for s in said)


def test_a_text_outside_the_page_s_namespace_is_not_read_and_not_joined():
    old = "import Mathlib\n\ntheorem c_old : True := trivial\n"
    assert asyncio.run(well_formed.read_parts(None, [well_formed.item(old, "c_old")], log=lambda *a: None)) == 0
    assert not leanfile.known(old)
    with pytest.raises(ValueError):
        assemble.assemble([old], NODE_SOL)


# ---- what the row is told ----

def test_the_error_names_the_parts_lean_did_not_read_and_says_each_reason_once():
    e = assemble.NotRead(["a", "b", "c"], 5, ["binders", "binders", "no outline"])
    assert str(e) == ("3 of the 5 files of this proof were not read by Lean as parts, so the proof is not put together "
                      "(binders; no outline)")
    named = e.named([("the plan's toolkit", "t"), ("c3 (step 2)", "a"), ("c4", "b"), ("c4", "c"), ("the row's conditional proof", "z")])
    assert str(named).startswith("3 of the 5 files of this proof were not read by Lean as parts, so the proof is not put together: "
                                 "c3 (step 2), c4 (")
    assert named.texts == e.texts and isinstance(named, ValueError)
    assert str(assemble.NotRead(["a"], 2, [])).startswith("1 of the 2 files of this proof was not read")


async def test_a_job_that_meets_a_part_lean_did_not_read_ends_on_the_row_s_warning_sign(monkeypatch):
    """The driver's own loop: a Prove whose assembly meets a text Lean did not read is stopped, says which part and
    why on the row, and the driver goes on (a second tap runs)."""
    import time

    from tests.test_chair_task import LoopBus, until
    ran = []

    async def work_claim(ctx, claim, verb):
        ran.append(verb)
        e = assemble.NotRead([NODE_SOL], 3, ["Lean printed no outline for it"])
        raise e.named([("the plan's toolkit", "t"), ("c3 (step 2)", NODE_SOL), ("the row's conditional proof", "x")])
    monkeypatch.setattr(driver, "work_claim", work_claim)
    bus = LoopBus()
    now = int(time.time() * 1000)
    ev = lambda **kw: {"seq": len(bus.log) + 1, "ts": now, "board": "t", "page": "1", "author": "w", **kw}
    bus.log += [ev(type="stroke", id="s", points=[[0, 0, 0.5, 0, 0, 0], [5, 5, 0.5, 0, 0, 8]]),
                ev(type="claim", id="c1", strokeIds=["s"], short="parent", prose="$p$ divides $p^2$.", kind="claim",
                   buttons=["formalise", "prove"])]
    ctx = {"bus": bus, "log": lambda *a: None, "budgets": {"chair": {}, "genius": {}}, "llm_for": lambda role: None}
    loop = asyncio.create_task(driver.interactive_loop(ctx, [], idle=60, report={"claims": []}))
    try:
        bus._put({"type": "request", "id": "rq-1", "claimId": "c1", "verb": "prove", "author": "w"})
        await until(lambda: any(e["type"] == "told" and e.get("claimId") == "c1" for e in bus.log), "the job's end")
        bus._put({"type": "request", "id": "rq-2", "claimId": "c1", "verb": "prove", "author": "w"})
        await until(lambda: len(ran) == 2, "the next tap's job")
        await asyncio.sleep(0.2)
    finally:
        bus.log.append({"type": "closed", "reason": "test"})
        await asyncio.wait_for(loop, 5)
    told = next(e for e in bus.log if e["type"] == "told" and e.get("claimId") == "c1")
    assert told["status"] == ("stopped: 1 of the 3 files of this proof was not read by Lean as parts, so the proof is not put "
                              "together: c3 (step 2) (Lean printed no outline for it)")
    notes = [e for e in bus.log if e.get("claimId") == "c1" and e.get("error")]
    assert notes and "c3 (step 2)" in notes[0]["error"], "the row's warning sign says which part"
