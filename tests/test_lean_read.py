"""Lean's outline asked once per text and kept (agents/lean_read.py), the own-declarations reader (kernel/decls.py) and
the outline's span helpers, without Lean: a fake kernel answers as the outline program prints."""
import json
import re

import pytest

from agents import lean_read
from kernel import decls, outline


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(lean_read, "_STORE", tmp_path / "outline-cache.jsonl")
    monkeypatch.setattr(lean_read, "CACHE", {})
    monkeypatch.setattr(lean_read, "_loaded", False)


class Fake:
    def __init__(self, answer=None, fail=False):
        self.calls, self.answer, self.fail = [], answer, fail

    async def compile(self, source, names=(), timeout_s=None, **kw):
        self.calls.append(source)
        if self.fail:
            raise OSError("kernel down")
        n = len(re.findall(r"let j\d+ ← ", source))
        return {"messages": [{"severity": "information", "text": f"{outline.MARK} {i} {json.dumps(self.answer(i))}"}
                             for i in range(n)]}


async def test_each_text_is_read_once_and_kept():
    k = Fake(lambda i: [{"kind": "declaration", "name": f"t{i}"}])
    got = await lean_read.outlines(k, ["a", "b", "a"], log=lambda *_: None)
    assert [g[0]["name"] for g in got] == ["t0", "t1", "t0"] and len(k.calls) == 1
    assert lean_read.cached("b")[0]["name"] == "t1"
    await lean_read.outlines(k, ["b"], log=lambda *_: None)
    assert len(k.calls) == 1                          # read before: no second run
    lean_read.CACHE.clear()
    lean_read._loaded = False
    assert lean_read.cached("a")[0]["name"] == "t0"   # from the file, after a restart


async def test_preludes_are_part_of_the_key():
    k = Fake(lambda i: [{"kind": "declaration", "name": "x"}])
    await lean_read.outlines(k, ["a"], {0: ["macro …"]}, log=lambda *_: None)
    with pytest.raises(lean_read.Unread):
        lean_read.cached("a")
    assert lean_read.cached("a", ["macro …"])


async def test_no_fallback_when_lean_cannot_be_asked():
    with pytest.raises(lean_read.Unread):
        await lean_read.outlines(Fake(fail=True), ["a"], log=lambda *_: None)

    class Silent(Fake):
        async def compile(self, source, names=(), timeout_s=None, **kw):
            return {"messages": [{"severity": "error", "text": "unknown"}]}
    with pytest.raises(lean_read.Unread):
        await lean_read.outlines(Silent(), ["a"], log=lambda *_: None)


def test_spans_are_bytes_and_read_as_text():
    s = "theorem t (x : ℝ) : x = x := rfl"
    a = s.encode().index(b"x = x")
    assert outline.text_of(s, [a, a + len("x = x".encode())]) == "x = x"
    assert outline.char_at(s, a) == s.index("x = x") and outline.text_of(s, None) == ""


def test_declaring_wants_one_command_of_the_keyword():
    cmds = [{"name": "t", "keyword": "theorem"}, {"name": "u", "keyword": "definition"}, {"name": "u", "keyword": "theorem"}]
    assert outline.declaring(cmds, "t")["keyword"] == "theorem"
    assert outline.declaring(cmds, "u") is None and outline.declaring(cmds, "u", ("theorem",))["keyword"] == "theorem"


def test_own_reads_the_snippets_line_and_nothing_else():
    line = 'STEVIN-OWN [{"name":"Page.t","kind":"theorem","axioms":["sorryAx"],"line":3,"typeHash":"9","private":false}]'
    assert decls.parse_own(["other", line], tag="v") == {
        "Page.t": {"kind": "theorem", "axioms": ["sorryAx"], "line": 3, "typeHash": "v:9", "private": False}}
    assert decls.parse_own(["nothing"]) is None and decls.marker(line)


VISIBILITY_CASES = [
    ("theorem t : True := trivial", "private theorem t : True := trivial"),
    ("/-- d -/\n@[simp] noncomputable def x : ℕ := 1", "/-- d -/\n@[simp] private noncomputable def x : ℕ := 1"),
    ("@[simp] lemma l : True := trivial", "@[simp] private lemma l : True := trivial"),
    ("open Nat in\ntheorem t : True := trivial", "open Nat in\nprivate theorem t : True := trivial"),
    ("instance : Inhabited (Fin 3) := ⟨0⟩", "private instance : Inhabited (Fin 3) := ⟨0⟩"),
]


def test_lean_says_where_a_declaration_s_visibility_goes_and_which_it_has(monkeypatch, tmp_path):
    """A modules assembly writes a step's helpers `private` at the place Lean's parser gives (`visAt`): after the
    docstring and the attributes, before `noncomputable`, behind `open … in`; one already `private` has its `visibility`
    span and is left as it is; `protected` is a modifier after it."""
    from tests.conftest import recorded_outlines
    recorded_outlines(monkeypatch, tmp_path)
    for text, want in VISIBILITY_CASES:
        d = next(c for c in lean_read.cached(text) if c.get("keyword"))
        b = text.encode()                        # Lean's offsets are bytes
        assert d["visibility"] is None and (b[:d["visAt"]] + b"private " + b[d["visAt"]:]).decode() == want, (text, d["visAt"])
    d = next(c for c in lean_read.cached("private theorem t : True := trivial") if c.get("keyword"))
    assert d["visibility"] == [0, 7]
    # `protected` is a modifier of its own, after the visibility: `private` goes before it
    text = "/-- d -/\nprotected def x : ℕ := 1"
    d = next(c for c in lean_read.cached(text) if c.get("keyword"))
    assert d["visibility"] is None and "protected" in d["modifiers"] and text.encode()[d["visAt"]:].startswith(b"protected")


class CutAtTwo(Fake):
    """A kernel whose walls keep the outlines of two texts per run and say the rest was cut (`infra: output`)."""

    async def compile(self, source, names=(), timeout_s=None, **kw):
        self.calls.append(source)
        n = len(re.findall(r"let j\d+ ← ", source))
        said = [{"severity": "information", "text": f"{outline.MARK} {i} {json.dumps([{'kind': 'x', 'i': i}])}"}
                for i in range(min(n, 2))]
        return {"messages": said, **({"infra": "output"} if n > 2 else {})}


async def test_a_batch_whose_output_the_kernel_cut_is_read_again_in_halves():
    """Lean's output past the kernel's cap is lost (large files' outlines, many in one run): the
    batch is split and each half read again, so every text has its outline, in order."""
    k = CutAtTwo()
    texts = [f"theorem t{i} : True := trivial" for i in range(7)]
    got = await lean_read.outlines(k, texts)
    assert len(got) == 7 and all(g for g in got) and len(k.calls) > 1
