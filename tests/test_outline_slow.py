"""Outline v2 and the file's own declarations, read by the real Lean (kernel/outline.py, kernel/decls.py): the shapes
a pattern misread (a universe list on the name, an attribute, `lemma`, `open … in`, a header in a comment, `let` in the
type, a default argument, a term `sorry`), each read as Lean reads it."""
import pytest

from kernel import outline
from kernel.service import load_config, make_app
from server import bearer
from tests.test_kernel_page import _ready

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)

T = "claim_t"
SHAPES = {
    "universes": f"import Mathlib\nnamespace Page\ntheorem {T}.{{u, v}} (A : Type u) (h : Nonempty A) : Nonempty A := by sorry\nend Page\n",
    "attribute": f"namespace Page\n@[simp, local instance] private noncomputable def foo : ℕ := 3\n/-- doc -/\n@[simp] theorem {T} (n : ℕ) : n + 0 = n := by\n  sorry\nend Page\n",
    "lemma": f"lemma {T} (n : ℕ) : n + 0 = n := sorry\n",
    "open in": f"open Real in\ntheorem {T} (x : ℝ) : x = x := rfl\n",
    "comment let default": f"-- theorem {T} (bad : False) : False := by sorry\n  theorem {T} (n : ℕ := 3) : let m := n + 1; m > n := by simp\n",
    # a hole in the signature, as a term, as `by sorry` and as `admit` (a recorded statement coerced `x` into a set with
    # `⟨x, by sorry⟩`, and the gate let it through)
    "sig term sorry": f"theorem {T} (f : Fin 1 → ℕ) : f ⟨0, sorry⟩ = f 0 := by sorry\n",
    "sig by sorry": f"theorem {T} (f : Fin 1 → ℕ) (h : f ⟨0, by sorry⟩ = 1) : True := by sorry\n",
    "sig admit": f"theorem {T} (f : Fin 1 → ℕ) : f ⟨0, by admit⟩ = f 0 := by sorry\n",
}


@pytest.fixture
async def client(aiohttp_client):
    return await aiohttp_client(make_app(), headers=bearer.headers(load_config()))


async def _compile(client, source, **kw):
    r = await client.post("/compile", json={"source": source, "names": [], **kw})
    assert r.status == 200
    return await r.json()


async def test_outline_reads_each_shape_as_lean_does(client):
    texts = list(SHAPES.values())
    got = outline.parse((await _compile(client, outline.program(texts)))["messages"])
    out = dict(zip(SHAPES, (got[i] for i in range(len(texts)))))

    def thm(k):
        c = outline.declaring(out[k], T, ("theorem", "lemma"))
        assert c is not None, out[k]
        return c, SHAPES[k]

    c, s = thm("universes")
    assert c["universes"] == ["u", "v"] and c["name"] == T
    assert outline.text_of(s, c["id"]) == f"{T}.{{u, v}}"
    assert outline.text_of(s, c["binders"]) == "(A : Type u) (h : Nonempty A)"
    assert outline.text_of(s, c["type"]) == "Nonempty A" and c["sorryBody"] == "tactic"

    c, s = thm("attribute")
    assert c["doc"] and [outline.text_of(s, a) for a in c["attributes"]] == ["simp"] and c["sorryBody"] == "tactic"
    foo = outline.declaring(out["attribute"], "foo")
    assert foo["keyword"] == "definition" and foo["modifiers"] == ["private", "noncomputable"]
    assert [outline.text_of(s, a) for a in foo["attributes"]] == ["simp", "local instance"]

    c, s = thm("lemma")
    assert c["keyword"] == "lemma" and c["sorryBody"] == "term"

    c, s = thm("open in")
    assert c["in"] and c["keyword"] == "theorem" and outline.text_of(s, c["type"]) == "x = x"

    c, s = thm("comment let default")              # the commented header is no command
    assert outline.text_of(s, c["binders"]) == "(n : ℕ := 3)"
    assert outline.text_of(s, c["type"]) == "let m := n + 1; m > n" and c["sorryBody"] == ""
    assert not c["sorryInSig"] and not thm("universes")[0]["sorryInSig"]

    for k in ("sig term sorry", "sig by sorry", "sig admit"):
        c, s = thm(k)
        assert c["sorryInSig"] and c["sorryBody"] == "tactic", (k, c)


async def test_own_lists_what_the_file_declares_with_its_axioms(client):
    src = ("import Mathlib\nnamespace Page\ntheorem claim_t.{u} (A : Type u) (h : Nonempty A) : Nonempty A := by sorry\n"
           "private lemma helper (n : ℕ) : n + 0 = n := by simp\nstructure Pt where\n  x : ℕ\n"
           "theorem uses_nd : 2 + 2 = 4 := by native_decide\nend Page\ntheorem top : True := trivial\n")
    d = await _compile(client, src, own=True)
    own = d["own"]
    assert set(own) == {"Page.claim_t", "Page.helper", "Page.Pt", "Page.uses_nd", "top"}, own
    assert own["Page.claim_t"]["axioms"] == ["sorryAx"] and own["Page.helper"]["private"]
    assert own["Page.uses_nd"]["axioms"] and own["Page.uses_nd"]["axioms"] != ["sorryAx"]
    assert d["axioms"]["claim_t"] == ["sorryAx"] and d["axioms"]["top"] == []
    assert not any(m["text"].startswith("STEVIN-OWN") for m in d["messages"])


# a text's scope commands that Lean answers with a hint ("Try this"): an unnecessary name (the program's own unnamed
# scope is open around the text), a missing one, the wrong one
ENDS = {"unnecessary name": "end Page\n", "missing name": "namespace A\nend\n", "wrong name": "namespace A\nnamespace B\nend A\n"}


def _at_continuation_byte(body: str, offset_from: int = 0) -> str:
    """`body` padded so that its last `end` stands at a byte offset where this program's own source has a continuation
    byte of a multi-byte character: the offset a position of the text is read at when it is resolved against the
    program's file instead of the text's."""
    src = outline._PROGRAM.encode()
    lead = body[:body.rindex("end")]
    c = next(i for i in range(offset_from, len(src)) if src[i] & 0xC0 == 0x80 and i > len(lead.encode()) + 2)
    text = lead + " " * (c - len(lead.encode())) + body[len(lead):]
    assert text.encode().index(b"end", len(lead.encode())) == c and src[c] & 0xC0 == 0x80
    return text


async def test_a_text_s_scope_errors_are_read_against_the_text_and_lean_never_panics(client):
    """A text's `end` at an offset that falls inside a multi-byte character of the program's source: Lean's hint for
    it resolved that offset against the program's file and panicked (`String.Slice.pos!`), and the read, which runs with
    LEAN_ABORT_ON_PANIC=1, ended with no outline (signal 6, shown as 11 inside the walls). Elaborated with the text's
    own file map, every such text is read, with and without a prelude before it."""
    texts = [_at_continuation_byte(b, at) for b in ENDS.values() for at in (0, 4000)]
    c = await _compile(client, outline.program(texts, {i: ["namespace P\nend P\n"] for i in range(0, len(texts), 2)}))
    got = outline.parse(c["messages"])
    assert c.get("infra") is None and sorted(got) == list(range(len(texts))), c.get("messages")[:3]
    for i, t in enumerate(texts):
        assert got[i][-1]["kind"] == "end" and got[i][-1]["from"][0] == t.count("\n", 0, t.rindex("end")) + 1


async def test_a_panic_ends_the_read_and_the_kernel_says_which(client):
    """The kernel's Lean runs with LEAN_ABORT_ON_PANIC=1: a panic ends the run (signal 6; 11 inside the walls) and the
    kernel's error carries the line Lean printed before its backtrace, which says where our program called Lean against its
    preconditions."""
    c = await _compile(client, "#eval (#[] : Array Nat)[0]!\n")
    assert c.get("infra") == "exit"
    err = next(m["text"] for m in c["messages"] if m["severity"] == "error")
    assert "before it said what was wrong" in err and "index out of bounds" in err


async def test_texts_with_the_same_preludes_share_one_read_of_them_and_read_as_each_alone(client):
    """The plan's toolkit, a prelude of every text of an assembly, is read once for the texts next to each other that
    have it: each text still parses with its macro, reads as it does in a command of its own, and sees nothing of the
    texts before it; a text whose preludes differ sees only its own."""
    kit = 'macro "claim_tk_trivial" : tactic => `(tactic| trivial)\n'
    texts = [
        f"theorem {T}_a : True := by claim_tk_trivial\n",
        'macro "claim_own_only" : tactic => `(tactic| trivial)\nnamespace Q\ntheorem b : True := by claim_own_only\n',
        f"theorem {T}_c : True := by claim_own_only\n",          # text 1's macro and namespace do not reach here
        f"theorem {T}_d : True := by claim_tk_trivial\n",        # no prelude: the toolkit's macro is unknown
    ]
    pre = {0: [kit], 1: [kit], 2: [kit]}
    shared = outline.program(texts, pre)
    assert shared.count(outline._lit(kit)) == 1
    got = outline.parse((await _compile(client, shared))["messages"])
    alone = {}
    for i, t in enumerate(texts):
        alone[i] = outline.parse((await _compile(client, outline.program([t], {0: pre.get(i, [])})))["messages"])[0]
    assert got == alone
    assert [d["error"] for d in got[0]] == [False]
    assert got[1][-1]["name"] == "b" and not got[1][-1]["error"]
    assert got[2][0]["error"] and got[3][0]["error"]
