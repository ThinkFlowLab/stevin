"""The search services where config/endpoints(.local).toml puts them (`./stevinctl test gpu`; search/vm/DEPLOY.md). Real services,
so not in the fast suite."""

from pathlib import Path

import pytest

from kernel import mathlib_index as mi
from search import client
from server.config import load_config

pytestmark = pytest.mark.gpu
SEARCH = load_config().get("search") or {}
CFG = SEARCH.get("loogle") or {}


async def test_loogle_indexes_the_kernels_mathlib_and_answers_in_order():
    rev = mi.mathlib_rev(mi.project_of())
    first = await client.loogle("Nat.succ_le_iff", expect_rev=rev, cfg=CFG)
    assert first.get("hits") and first["hits"][0]["name"] == "Nat.succ_le_iff" and first["mathlibRev"] == rev, first
    # a pattern with the page's own formula shape: it is ours, nothing leaves machines the author controls
    second = await client.loogle("Real.sqrt ?x * Real.sqrt ?x = ?x", expect_rev=rev, cfg=CFG)
    assert [h["name"] for h in second["hits"]] == ["Real.mul_self_sqrt"]             # its own answer, not the previous query's (first deployment's bug)
    goal = await client.loogle("⊢ ∃ c ∈ Set.Ioo _ _, deriv _ c = _", expect_rev=rev, cfg=CFG)
    assert any(h["name"].startswith("exists_deriv_eq") for h in goal["hits"])
    broken = await client.loogle("(by simp : True", expect_rev=rev, cfg=CFG)
    assert broken.get("error") and not broken.get("hits")
    assert "indexes Mathlib" in (await client.loogle("Nat.succ_le_iff", expect_rev="0" * 40, cfg=CFG))["error"]


async def test_the_zbmath_mirror_answers_by_authors_title_and_words():
    cfg = SEARCH.get("zbmath") or {}
    ak = await client.zbmath(au="Alon Kleitman", ti="sum-free", cfg=cfg)
    assert [h["zbl"] for h in ak["hits"]] == ["0718.11006"] and "CC BY-SA" in ak["licence"]
    egm = (await client.zbmath(au="Eberhard Green Manners", reviewed=True, cfg=cfg))["hits"][0]
    assert egm["doi"] == "10.4007/annals.2014.180.2.5" and egm["arxiv"] == "1301.4579" and len(egm["review"]["text"]) > 500
    assert all(h["review"] for h in (await client.zbmath(any_="sum-free forbidden sum", reviewed=True, cfg=cfg))["hits"])
    assert (await client.zbmath(ti="no such title qqzzxx", cfg=cfg))["hits"] == []


async def test_leansearch_finds_a_declaration_by_an_english_sentence():
    cfg = SEARCH.get("leansearch") or {}
    rev = mi.mathlib_rev(mi.project_of())
    mvt = await client.leansearch("If f is continuous on [a, b] and differentiable on (a, b), then some c in (a, b) has f'(c) = (f(b) - f(a)) / (b - a).",
                                  expect_rev=rev, cfg=cfg)
    names = [h["name"] for h in mvt.get("hits") or []]
    assert "exists_deriv_eq_slope" in names and mvt["mathlibRev"] == rev, mvt      # within the eight the retriever asks for (behind Darboux's variants)
    by_name = await client.leansearch("mean value theorem", expect_rev=rev, k=3, cfg=cfg)
    assert {h["name"] for h in by_name["hits"][:2]} == {"exists_deriv_eq_slope", "exists_hasDerivAt_eq_slope"}, by_name      # the title decides
    real = Path(mi.__file__).resolve().parent / "mathlib.sqlite"           # conftest points mi.DB away; this test wants the workspace's own index
    if real.exists():
        assert all(mi.exists(n, real) for n in names), names           # every name is one the workspace's own kernel has
    assert all(h["source"] in ("published", "ours") for h in mvt["hits"])          # each description says where it came from
    other = await client.leansearch("the sum of the first n odd numbers is n squared", expect_rev=rev, cfg=cfg)
    assert [h["name"] for h in other["hits"]] != names                 # its own answer
    assert "indexes Mathlib" in (await client.leansearch("anything", expect_rev="0" * 40, cfg=cfg))["error"]
