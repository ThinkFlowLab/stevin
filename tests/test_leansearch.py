"""The self-hosted LeanSearch: which declarations get a description of ours, how a batch reply is
read, and how the index puts the published descriptions and ours together. No model, no GPU: the pure parts."""

import gzip
import importlib.util
import json
from pathlib import Path

import pytest

from search import describe

ROOT = Path(__file__).resolve().parent.parent


def const(name, kind="theorem", module="Mathlib.Analysis.Foo", sig="x : ℕ", doc=""):
    return {"name": name, "kind": kind, "module": module, "sig": f"{name} {sig}", "doc": doc}


def test_a_description_is_written_for_mathematics_a_person_wrote_and_the_published_corpus_lacks(tmp_path, monkeypatch):
    monkeypatch.setattr(describe, "OUT", tmp_path / "descriptions.jsonl")
    consts = [const("new_lemma"), const("old_lemma"), const("Nat.succ_le_iff", module="Init.Data.Nat.Basic"), const("Array.size_push", module="Init.Data.Array.Basic"),
              const("instFooBar", kind="def"), const("Foo.match_1", kind="def"), const("Foo.rec", kind="rec"), const("Prod.Lex.«term_×ₗ_»", kind="def"),
              const("Foo._proof_3"), const("Foo.noConfusionType", kind="def"), const("already_ours"), {"name": "no_sig", "kind": "theorem", "module": "Mathlib.X", "sig": ""}]
    dump, pub = tmp_path / "constants.jsonl.gz", tmp_path / "names.tsv.gz"
    with gzip.open(dump, "wt", encoding="utf-8") as f:
        f.write("".join(json.dumps(c) + "\n" for c in consts))
    with gzip.open(pub, "wt", encoding="utf-8") as f:
        f.write("old_lemma\ttheorem\n")
    describe.OUT.write_text(json.dumps({"name": "already_ours", "informal_name": "x", "informal_description": "y" * 30}) + "\n")
    assert [c["name"] for c in describe.todo(dump, pub)] == ["new_lemma", "Nat.succ_le_iff"]                 # numbers of the core yes, arrays no, nothing generated
    assert {c["name"] for c in describe.todo(dump, pub, redo_all=True)} == {"new_lemma", "old_lemma", "Nat.succ_le_iff"}     # the later option: all of them, ours


def test_a_batch_reply_is_read_by_name_and_what_it_lost_is_known():
    batch = [const("a_lemma"), const("b_lemma"), const("c_lemma")]
    reply = "```json\n" + json.dumps([{"name": "a_lemma", "informal_name": "Bound on sums", "informal_description": "For all $n \\in \\mathbb{N}$ the sum is at most $n^2$."},
                                       {"name": "not_asked", "informal_name": "Smuggled", "informal_description": "A description of something that was never asked for."},
                                       {"name": "c_lemma", "informal_name": "", "informal_description": "too short"}]) + "\n```"
    got = describe.parse(reply, batch)
    assert list(got) == ["a_lemma"] and got["a_lemma"]["informal_description"].startswith("For all $n")
    assert describe.parse("I cannot help with that.", batch) == {} and "signature: b_lemma x : ℕ" in describe.ask(batch)
    undoubled = '[{"name": "a_lemma", "informal_name": "Limit", "informal_description": "Then $\\theta \\to 0$ as $n \\to \\infty$, for every such sequence."}]'
    assert "\\theta" in describe.parse(undoubled, batch)["a_lemma"]["informal_description"]                 # a model's undoubled backslashes are repaired


def test_the_index_takes_only_names_that_exist_prefers_ours_and_keeps_the_published_chunks_stable(tmp_path):
    spec = importlib.util.spec_from_file_location("leansearch_index", ROOT / "search" / "vm" / "leansearch_index.py")
    li = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(li)                     # numpy is where the index is built; assembling the rows needs none
    consts, pub, ours = tmp_path / "c.jsonl", tmp_path / "p.jsonl", tmp_path / "o.jsonl"
    consts.write_text("".join(json.dumps(const(n)) + "\n" for n in ("kept", "both", "new_here")))
    pub.write_text("".join(json.dumps({"name": n.split("."), "kind": "theorem", "informal_name": f"published {n}", "informal_description": "d" * 30}) + "\n"
                           for n in ("kept", "both", "renamed.since")))
    ours.write_text("".join(json.dumps({"name": n, "informal_name": f"ours {n}", "informal_description": "d" * 30, "model": "m"}) + "\n" for n in ("both", "new_here", "gone")))
    rows = li.rows(consts, pub, ours)
    assert [(r["name"], r["source"]) for r in rows] == [("kept", "published"), ("both", "ours"), ("new_here", "ours")]
    assert rows[0]["sig"] == "kept x : ℕ" and li.text_of(rows[1]).startswith("ours both. ")


def test_a_query_that_is_a_title_is_lifted_and_a_whole_statement_is_left_to_the_embedding():
    spec = importlib.util.spec_from_file_location("leansearch_service", ROOT / "search" / "vm" / "leansearch_service.py")
    ls = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ls)
    assert ls.title_bonus("mean value theorem", "Mean Value Theorem") == 1.0
    assert ls.title_bonus("mean value theorem", "Mean Value Theorem for Integrals") < 1.0
    assert ls.title_bonus("mean value theorem", "Darboux's Theorem") == 0.0            # "theorem" tells nothing
    statement = "If f is continuous on [a, b] and differentiable on (a, b), then some c in (a, b) has f'(c) = (f(b) - f(a)) / (b - a)."
    assert ls.title_bonus(statement, "Intermediate Value Theorem for Derivatives on a Closed Interval") < 0.1
    assert ls.title_bonus("", "Anything") == 0.0


def test_the_float16_check_samples_the_long_and_the_latex_heavy_and_fails_on_rankings_or_headroom(tmp_path):
    spec = importlib.util.spec_from_file_location("embed_check", ROOT / "search" / "vm" / "embed_check.py")
    ec = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ec)                     # the service and the model are on the worker; sampling and judging need neither
    corpus = tmp_path / "corpus.jsonl"
    rows = [{"name": ["plain", str(i)], "kind": "theorem", "informal_name": f"T{i}", "informal_description": "short"} for i in range(30)]
    rows += [{"name": ["long"], "kind": "theorem", "informal_name": "Long", "informal_description": "w " * 2000},
             {"name": ["tex"], "kind": "theorem", "informal_name": "TeX", "informal_description": "$\\sum \\int \\frac{a}{b}$"},
             {"name": ["inst"], "kind": "instance", "informal_name": "I", "informal_description": "$" * 999}]
    corpus.write_text("".join(json.dumps(r) + "\n" for r in rows))
    picked = ec.sample(corpus, 9)
    names = [r["name"] for r in picked]
    assert names[:2] == ["long", "tex"]                 # the longest third first, the richest in LaTeX next
    assert len(names) == 9 == len(set(names)) and "inst" not in names
    assert len(ec.text_of(picked[0])) == 1800
    queries, docs = ec.texts_for(picked, 4)
    assert len(queries) == len(ec.PAIRS) + 4 and len(docs) == len(ec.PAIRS) + 9 and queries[-1].startswith("Instruct: ")
    good = {"finite": True, "headroom": 40.0, "max_activation": 1600.0, "where": "layers.3.mlp", "retrieval": [True] * 6,
            "min_cosine_to_float32": 0.9999, "top1_differs": 0, "top10_overlap": 1.0}
    assert ec.verdict(good) == [] and ec.verdict({k: good[k] for k in ("finite", "headroom", "retrieval")}) == []
    assert ec.verdict({**good, "headroom": 1.5}) and ec.verdict({**good, "top1_differs": 2}) and ec.verdict({**good, "top10_overlap": 0.8})
    assert ec.verdict({**good, "min_cosine_to_float32": 0.998}) and ec.verdict({**good, "finite": False})

    np = pytest.importorskip("numpy")
    rng = np.random.default_rng(0)
    v = ec.unit(rng.normal(size=(20, 1024)))
    same = ec.compare(v, v, 5)
    assert same["min_cosine_to_float32"] > 0.999999 and same["top1_differs"] == 0 and same["top10_overlap"] == 1.0
    noisy = ec.compare(ec.unit(v + rng.normal(scale=0.5, size=v.shape) / 32), v, 5)
    assert noisy["min_cosine_to_float32"] < ec.MIN_COS and ec.verdict({**good, **noisy})


def test_what_lean_generates_gets_no_description():
    for name in ("Fin.natAddLEFunctor.congr_simp", "Nat.foo.eq_def", "Foo.ctorIdx", "Foo.ctorElimType", "Foo.term.parenthesizer",
                 "Foo.term.formatter", "Foo.delabOfNat", "Foo.eq_1", "Foo.instAddFoo", "Foo.mk.injEq"):
        assert describe._GENERATED.search(name), name
    for name in ("Set.encard_le_encard_iff_encard_sdiff_le_encard_sdiff", "algebraicClosure.eq_top_iff", "Foo.ext_iff", "Equiv.symm"):
        assert not describe._GENERATED.search(name), name


def test_every_item_of_a_batch_reply_is_read_not_only_the_first():
    batch = [const("a_lemma"), const("b_lemma")]
    items = [{"name": n, "informal_name": f"Title {n}", "informal_description": f"For all $x \\in [0, 1]$ the statement {n} holds."} for n in ("a_lemma", "b_lemma")]
    assert set(describe.parse(json.dumps(items), batch)) == {"a_lemma", "b_lemma"}
    assert set(describe.parse("Here they are:\n```json\n" + json.dumps(items, indent=1) + "\n```", batch)) == {"a_lemma", "b_lemma"}
    assert set(describe.parse(json.dumps(items[0]), batch)) == {"a_lemma"}                                  # one object alone still read


def test_the_dollar_ceiling_stops_the_writing(tmp_path, monkeypatch):
    import asyncio
    monkeypatch.setattr(describe, "OUT", tmp_path / "descriptions.jsonl")
    monkeypatch.setattr(describe, "CONCURRENCY", 1)
    consts = [const(f"lemma_{i}") for i in range(80)]
    dump, pub = tmp_path / "constants.jsonl.gz", tmp_path / "names.tsv.gz"
    with gzip.open(dump, "wt", encoding="utf-8") as f:
        f.write("".join(json.dumps(c) + "\n" for c in consts))
    with gzip.open(pub, "wt", encoding="utf-8") as f:
        f.write("")

    class Fake:
        def __init__(self, cfg, proxy, ledger, **kw):
            self.ledger = ledger

        async def chat(self, messages, **kw):
            names = [line.split(": ", 1)[1].split()[0] for line in messages[1]["content"].splitlines() if line.startswith("signature: ")]
            self.ledger.charge({"prompt_tokens": 10, "completion_tokens": 10, "cost": 1.0}, "describe")
            return {"content": json.dumps([{"name": n, "informal_name": f"T {n}", "informal_description": "d" * 30} for n in names]), "model": "fake"}

    monkeypatch.setattr(describe, "LLM", Fake)
    out = asyncio.run(describe.write(dump, pub, limit=None, budget_usd=3.0, redo_all=False, log=lambda *_: None))
    assert out["calls"] == 3 and out["written"] == 3 * describe.BATCH and out["stopped"] and out["cost_usd"] == 3.0


def test_a_rebuild_for_another_mathlib_embeds_only_new_texts(tmp_path, monkeypatch):
    """The text embedded is a declaration's informal name and description, the same for every Mathlib
    revision; a rebuild reuses the vectors of the index it replaces and embeds only what is new."""
    import importlib.util, json
    np = pytest.importorskip("numpy")           # the search venv's (search/vm), not the workspace's
    spec = importlib.util.spec_from_file_location("lsi", Path(__file__).resolve().parents[1] / "search" / "vm" / "leansearch_index.py")
    lsi = importlib.util.module_from_spec(spec); spec.loader.exec_module(lsi)
    calls = []

    def embed(texts):
        calls.append(list(texts))
        return np.array([[float(len(t))] + [0.0] * (lsi.DIMS - 1) for t in texts], dtype=np.float16)
    monkeypatch.setattr(lsi, "embed", embed)
    kind = next(iter(lsi.KINDS))

    def write(names, path):
        path.write_text("".join(json.dumps({"name": n, "kind": kind, "module": "M", "sig": ""}) + "\n" for n in names))
    pub = tmp_path / "pub.jsonl"
    pub.write_text("".join(json.dumps({"name": n.split("."), "kind": "theorem", "informal_name": n, "informal_description": "about " + n}) + "\n"
                           for n in ("A.a", "B.b", "C.c", "D.d")))
    ours = tmp_path / "ours.jsonl"
    old_c, new_c = tmp_path / "old.jsonl", tmp_path / "new.jsonl"
    write(["A.a", "B.b", "C.c"], old_c)
    write(["B.b", "C.c", "D.d"], new_c)           # A.a removed, D.d new: every later chunk would shift
    lsi.build(old_c, pub, ours, tmp_path / "old", log=lambda *a: None)
    calls.clear()
    info = lsi.build(new_c, pub, ours, tmp_path / "new", log=lambda *a: None, reuse=tmp_path / "old")
    assert calls == [["D.d. about D.d"]] and info["reused"] == 2 and info["declarations"] == 3
    v = np.load(tmp_path / "new" / "vectors.npy")
    assert v.shape == (3, lsi.DIMS) and v[0, 0] == len("B.b. about B.b")
