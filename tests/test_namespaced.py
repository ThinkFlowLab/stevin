"""A proof put together as one file with a namespace per part (`leanfile.render_namespaced`): each step's helpers,
the names Lean generates and its anonymous instances qualified by its part, its theorem at `Page`; the same declaration
in two parts one, at `Page`; no body renamed (doc/spec/4-proof/assembly-and-reuse.md)."""
import pytest

from agents import lean_read, leanfile
from agents.leanfile import Decl, Part, Refused
from tests.conftest import recorded_outlines

S1 = [Decl("aux", "declaration", "theorem aux : (1 : ℕ) + 1 = 2 := rfl"),
      Decl("d", "declaration", "def d : ℕ := 2"),
      Decl("", "declaration", "instance : Inhabited (Fin 3) := ⟨0⟩"),
      Decl("c_s1", "declaration", "theorem c_s1 : (1 : ℕ) + 1 = 2 := aux")]
S2 = [Decl("aux", "declaration", "theorem aux : (2 : ℕ) + 2 = 4 := rfl"),
      Decl("d", "declaration", "def d : ℕ := 4"),
      Decl("", "declaration", "instance : Inhabited (Fin 3) := ⟨1⟩"),
      Decl("c_s2", "declaration", "theorem c_s2 : (2 : ℕ) + 2 = 4 := aux")]
ROW = [Decl("c", "declaration", "theorem c : (1 : ℕ) + 1 = 2 ∧ (2 : ℕ) + 2 = 4 := ⟨c_s1, c_s2⟩")]
TK = [Decl("c_tk_one", "declaration", "theorem c_tk_one : (0 : ℕ) + 1 = 1 := rfl")]


def outline_of(text):
    return lean_read.cached(text)


@pytest.fixture
def outlines(monkeypatch, tmp_path):
    recorded_outlines(monkeypatch, tmp_path)


def render(parts, public=frozenset({"c_s1", "c_s2", "c"})):
    return leanfile.render_namespaced(parts, set(public), outline_of)


def test_two_steps_helpers_of_one_name_each_stay_in_their_part_and_their_theorems_are_at_page(outlines):
    text, held, inside = render([Part("", TK), Part("c_s1", S1), Part("c_s2", S2), Part("c", ROW)])
    n1, n2 = leanfile.namespace_of(Part("c_s1", S1)), leanfile.namespace_of(Part("c_s2", S2))
    assert n1.startswith("c_s1_") and n2.startswith("c_s2_") and n1 != n2
    assert f"namespace {n1}" in text and f"end {n1}" in text and f"namespace {n2}" in text
    assert "theorem _root_.Page.c_s1 :" in text and "theorem _root_.Page.c_s2 :" in text
    assert "theorem _root_.Page.c :" in text, "the row's theorem too"
    assert text.count("theorem aux : (1 : ℕ) + 1 = 2 := rfl") == 1 and "theorem aux : (2 : ℕ) + 2 = 4 := rfl" in text, "bodies as written"
    assert inside == {"aux", "d"} and len(held) == 4
    assert text.index("theorem c_tk_one") < text.index(f"namespace {n1}"), "a toolkit at Page, before the steps"
    assert "_root_.Page.c_tk_one" not in text


def test_the_same_declaration_in_two_parts_is_one_at_page(outlines):
    shared = Decl("c_D0", "declaration", "def c_D0 : ℕ := 3")
    a = Part("c_s1", [shared, Decl("c_s1", "declaration", "theorem c_s1 : c_D0 = 3 := rfl")])
    b = Part("c_s2", [shared, Decl("c_s2", "declaration", "theorem c_s2 : c_D0 + 0 = 3 := rfl")])
    text, _, inside = render([a, b, Part("c", [Decl("c", "declaration", "theorem c : c_D0 = 3 := c_s1")])])
    assert text.count("def _root_.Page.c_D0 : ℕ := 3") == 1 and "c_D0" not in inside


def test_a_name_at_page_with_two_texts_is_refused(outlines):
    a = Part("c_s1", [Decl("c_s1", "declaration", "theorem c_s1 : (1 : ℕ) + 1 = 2 := rfl")])
    b = Part("c_s2", [Decl("c_s1", "declaration", "theorem c_s1 : (1 : ℕ) + 1 = 2 := by norm_num"),
                      Decl("c_s2", "declaration", "theorem c_s2 : (2 : ℕ) + 2 = 4 := aux")])
    with pytest.raises(Refused, match="declared twice with different texts"):
        render([a, b])


def test_a_part_twice_is_written_once_and_a_second_proof_of_a_step_is_left_out(outlines):
    s1 = Part("c_s1", S1)
    again = Part("c_s1", [Decl("c_s1", "declaration", "theorem c_s1 : (1 : ℕ) + 1 = 2 := by norm_num")])
    text, held, _ = render([s1, s1, again, Part("c_s2", S2), Part("c", ROW)])
    assert [p.theorem for p in held] == ["c_s1", "c_s2", "c"] and text.count("theorem _root_.Page.c_s1") == 1


def test_a_part_that_carries_a_declaration_twice_takes_it_once_or_is_refused(outlines):
    twice = Part("c_s1", [S1[0], S1[0], S1[3]])
    text, _, _ = render([twice, Part("c", [Decl("c", "declaration", "theorem c : (1 : ℕ) + 1 = 2 := c_s1")])])
    assert text.count("theorem aux : (1 : ℕ) + 1 = 2 := rfl") == 1
    with pytest.raises(Refused, match="twice in one part"):
        render([Part("c_s1", [S1[0], S2[0], S1[3]])])


def test_a_public_name_lean_gives_no_place_for_is_refused(monkeypatch):
    monkeypatch.setattr(lean_read, "cached", lambda text, preludes=(): [])
    with pytest.raises(Refused, match="no place"):
        render([Part("c_s1", S1)])


def test_put_together_writes_the_namespaced_file_for_parts_lean_has_read_and_none_otherwise(outlines):
    import asyncio
    from agents import well_formed
    parts = [Part("c_s1", S1), Part("c_s2", S2), Part("c", ROW)]
    texts = [leanfile.render(p.scope, p.decls, p.options) for p in parts]
    for t, p in zip(texts, parts):
        leanfile.remember(t, p)
    said0 = []
    got = asyncio.run(well_formed.put_together(None, texts, {"c_s1", "c_s2", "c"}, log=said0.append))
    assert got is not None, said0
    assert "theorem _root_.Page.c_s1" in got[0] and got[2] == {"aux", "d"}
    said = []
    assert asyncio.run(well_formed.put_together(None, [*texts, "theorem unread : True := trivial"], set(), log=said.append)) is None


def test_the_certificate_check_refuses_a_part_s_helper_declared_at_page():
    import asyncio
    from agents import well_formed

    class K:
        async def compile(self, source, names=(), **kw):
            return {"messages": [], "inspect": {"c": {"typeHash": "t:1"}, "aux": {"typeHash": "t:2"}}, "axioms": {}}

        async def certify(self, *a, **kw):
            raise AssertionError("a malformed file never reaches the certificate check")
    got = asyncio.run(well_formed.certify_put_together(K(), {"theorem": "c", "name": "C", "lean": ""}, "…", at_page={"aux", "d"}))
    assert not got["accepted"] and "aux is a part's helper and is declared at Page" in got["failure"]["message"]


def test_a_node_s_proof_is_its_leaves_never_joined_however_deep():
    """A row's assembly takes each step as the files it is made of (`tree.leaves`): a planned node's needed lemmas'
    leaves and its plan's proof, a lemma itself planned one level down, a bridge from a proved row's parts; superseded
    lemmas left out. So every leaf gets a namespace of its own (R-252), never a file joined one level down."""
    from agents import tree
    f = lambda n: f"import Mathlib\n\nnamespace Page\n\ntheorem {n} : True := trivial\n\nend Page\n"
    nodes = {"p": {"node": "p", "state": "closed", "main": f("t"), "solution": "joined"},
             "a": {"node": "a", "parentNode": "p", "state": "closed", "main": f("t_a"), "solution": "joined a"},
             "a1": {"node": "a1", "parentNode": "a", "state": "closed", "solution": f("t_a1")},
             "b": {"node": "b", "parentNode": "p", "state": "closed", "solution": f("t_b")},
             "x": {"node": "x", "parentNode": "p", "state": "superseded", "solution": f("t_x")},
             "s": {"node": "s", "state": "planned", "sameAs": "c4", "bridge": f("t_s")}}
    assert tree.leaves("p", nodes, {}) == [f("t_a1"), f("t_a"), f("t_b"), f("t")]
    assert tree.leaves("b", nodes, {}) == [f("t_b")]
    assert tree.leaves("s", nodes, {"c4": [f("c4_s1"), f("c4")]}) == [f("c4_s1"), f("c4"), f("t_s")]
    assert tree.leaves("s", nodes, {}) is None and tree.leaves("zz", nodes, {}) is None


def test_a_kept_proof_is_its_rests_leaves_and_its_own_once_it_has_closed_too():
    """A kept planner proof (`kept`, `rests`: the siblings it names) is its rests' leaves and its own proof, closed or
    not: its recorded file, joined when it closed, would bring a second copy of each sibling under the same names."""
    from agents import tree
    f = lambda n: f"import Mathlib\n\nnamespace Page\n\ntheorem {n} : True := trivial\n\nend Page\n"
    nodes = {"p": {"node": "p", "state": "closed", "main": f("t"), "solution": "joined"},
             "a": {"node": "a", "parentNode": "p", "state": "closed", "solution": f("t_a")},
             "k": {"node": "k", "parentNode": "p", "state": "closed", "kept": True, "rests": ["a"], "main": f("t_k"),
                   "solution": "t_a joined with t_k"}}
    assert tree.leaves("k", nodes, {}) == [f("t_a"), f("t_k")]
    nodes["k"]["state"] = "planned"
    assert tree.leaves("k", nodes, {}) == [f("t_a"), f("t_k")]


def test_a_proved_rows_recorded_parts_are_its_files_and_lean_knows_them():
    from agents import driver
    parts = [Part("c_s1", S1).as_dict(), Part("c", ROW).as_dict()]
    files = driver.proof_files({"solution": "the namespaced file", "parts": parts})
    assert len(files) == 2 and leanfile.known(files[0]).theorem == "c_s1" and "theorem c_s1" in files[0]
    assert driver.proof_files({"solution": "one file"}) == ["one file"] and driver.proof_files({}) == []


def test_the_critic_reads_a_namespaced_proof_as_its_file_once_after_the_steps_the_page_states(outlines):
    """A proof certified as one file with a namespace per part records its parts; the Critic is given the accepted
    file once, never each part's own text, after the steps it proves in the order the file proves them, each as the
    page states it (item, title, read-back) by its theorem. A toolkit recorded at every extension is many copies of
    itself among the parts: its declarations are one helper each, while two steps' own `aux` are two; no step's
    theorem is called a helper."""
    from agents import critic
    tk2 = TK + [Decl("c_tk_two", "declaration", "theorem c_tk_two : (0 : ℕ) + 2 = 2 := rfl")]
    parts = [Part("", TK), Part("", tk2), Part("c_s1", S1), Part("c_s2", S2), Part("c", ROW)]
    text, _, _ = render(parts)
    sg = lambda node, **kw: {"type": "subgoal", "claimId": "c1", "node": node, "state": "planned", **kw}
    subgoals = [sg("n1", item="s1", title="One and one", theorem="c_s1"),
                sg("n2", item="s2", title="Two and two", theorem="c_s2", parentNode="n1"),
                sg("n1", state="closed", readback="$1+1=2$."), sg("n2", state="closed", readback="$2+2=4$."),
                sg("n3", item="s1", title="dropped", theorem="c_s1", state="unused"),
                {**sg("n9", item="s1", title="another row's", theorem="c_s1"), "claimId": "c2"}]
    body, helpers = critic.by_parts({"claimId": "c1", "solution": text, "parts": [p.as_dict() for p in parts]}, subgoals)
    assert body.count(text.strip()) == 1, "the accepted file, once"
    assert body.count("theorem c_tk_one") == text.count("theorem c_tk_one"), "no part's own text besides the file"
    assert "- s1 One and one (`c_s1`): $1+1=2$." in body
    assert "- s2 Two and two (`c_s2`, a step of s1 One and one): $2+2=4$." in body
    assert body.index("(`c_s1`") < body.index("(`c_s2`") < body.index("The accepted proof file")
    assert "dropped" not in body and "another row's" not in body
    assert sorted(helpers) == sorted(["c_tk_one", "c_tk_two", "aux", "d", "aux", "d"])
    assert not any(h.startswith("_root_") or h in ("c_s1", "c_s2", "c") for h in helpers)
    body, _ = critic.by_parts({"claimId": "c1", "solution": text, "parts": [p.as_dict() for p in parts]})
    assert "Its steps" not in body and body.count(text.strip()) == 1, "without the page's steps: the file alone"
    assert critic.by_parts({"solution": text}) is None


def test_a_file_is_namespaced_by_its_own_namespace_page_line_never_by_one_in_a_comment_or_another_namespace():
    """`leanid.namespaced`, a rule on lines (R-237): the line `namespace Page` alone."""
    from kernel import leanid
    assert leanid.namespaced("import Mathlib\n\nnamespace Page\n\ntheorem t : True := trivial\n\nend Page\n")
    assert not leanid.namespaced("import Mathlib\n-- namespace Page\ntheorem t : True := trivial\n")
    assert not leanid.namespaced("import Mathlib\nnamespace PageX\ntheorem t : True := trivial\nend PageX\n")
