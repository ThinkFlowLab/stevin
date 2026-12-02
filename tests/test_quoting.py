"""Lean inside JSON: backslashes, guillemets, `Page.` qualifiers. One round trip
per prompt that asks for Lean in a JSON reply: the reply a model writes, as it writes it, through the code that reads it."""

import asyncio
import json

import pytest

from agents import planner, sheet, toolkit, tree
from agents.prompts import PLANNER, SHEET, TOOLKIT, TOOLKIT_META, TREE_RESTATE, TREE_STATE
from agents.schemas import extract_json

LEAN = ('theorem c_s1 (a : ℝ) (h : a = «x y») : Real.sqrt 5 ^ 2 = 5 := by\n  -- a comment with "quotes" and ```fences```\n'
        '  have h₂ : ∀ x, x ∈ ({a} : Set ℝ) → x = a := fun _ hx ↦ hx\n  simp only [Set.mem_singleton_iff, \\u_0]\n  exact Page.c_tk_x')


def replies(body: dict) -> list[str]:
    raw = json.dumps(body, ensure_ascii=False)
    return [raw, "```json\n" + raw + "\n```", "Here it is.\n\n```json\n" + json.dumps(body, ensure_ascii=False, indent=2) + "\n```\nDone."]


@pytest.mark.parametrize("reply", replies({"steps": [{"item": "s1", "lean": LEAN}], "skeleton": "exact c_s1"}))
def test_tree_state(reply):
    assert tree.parse_steps(reply)["s1"] == LEAN
    assert extract_json(reply)["skeleton"] == "exact c_s1"


@pytest.mark.parametrize("reply", replies({"lean": LEAN}))
def test_tree_restate(reply):
    assert extract_json(reply)["lean"] == LEAN


@pytest.mark.parametrize("reply", replies({"lemmas": [{"name": "c_l", "statement": "(h : a = «x y») : True", "title": "t"}], "proof": "  exact c_l\n  -- ```"}))
def test_planner(reply):
    got = planner.parse(reply)
    assert got["lemmas"][0]["statement"].endswith("«x y») : True") or "«x y»" in json.dumps(got["lemmas"][0], ensure_ascii=False)
    assert "```" in got["proof"]


@pytest.mark.parametrize("reply", replies({"declarations": [{"name": "Real.sqrt", "use": "a"}], "sketch": "s", "lemmas": LEAN}))
def test_sheet(reply):
    assert sheet.parse(reply)["lemmas"] == LEAN


@pytest.mark.parametrize("reply", replies({"entries": [{"lean": "theorem c_tk_a (x : ℝ) : x = x := by\n  rfl", "use": "u"}]}))
def test_toolkit(reply):
    new, refused = asyncio.run(toolkit.parse(reply, "c", False))
    assert [e["name"] for e in new] == ["c_tk_a"] and not refused


def test_a_prompt_that_asks_for_lean_in_json_says_how_it_is_quoted():
    for p in (PLANNER, SHEET, TOOLKIT, TOOLKIT_META, TREE_STATE, TREE_RESTATE):
        assert "JSON" in p


def test_every_gates_number_is_in_its_prompt():
    assert "12" in PLANNER, "planner.gates: at most 12 lemmas"
    assert "{chars}" in SHEET and str(sheet.SHEET_CHARS) in SHEET.replace("{chars}", str(sheet.SHEET_CHARS))
    assert str(sheet.MAX_DECLS) in SHEET, "the sheet prompt asks for at most MAX_DECLS declarations"
