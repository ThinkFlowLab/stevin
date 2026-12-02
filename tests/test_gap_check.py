"""A gap is checked before it stands: a Formaliser writes "Mathlib lacks a notion of harmonic function" or an audit
says Mathlib has no line integral without searching, where `InnerProductSpace.HarmonicOnNhd` and `curveIntegral` exist.
Fast: a scripted
model, a small index, no kernel."""

import asyncio
import json
import sqlite3

import pytest

from agents import formaliser
from agents.ledger import Ledger
from agents.llm import FakeLLM
from kernel import mathlib_index as mi
from search import client as services
from server.marks import gap_print

DECLS = {"InnerProductSpace.HarmonicOnNhd": ("def", "def InnerProductSpace.HarmonicOnNhd (f : E → F) (s : Set E) : Prop",
                                             "A function is harmonic on a set if its Laplacian vanishes near each point."),
         "Polynomial.eval": ("def", "def Polynomial.eval …", "Evaluate a polynomial.")}
CLAIM = {"id": "c1", "short": "unique", "kind": "claim", "prose": "Prove that $T$ is unique.", "symbols": {}}


@pytest.fixture
def index(tmp_path, monkeypatch):
    db = tmp_path / "g.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
        create table decls(name text primary key, kind text, module text, line integer, statement text, doc text);
        create virtual table fts using fts5(words, doc, statement, content='', tokenize="unicode61 remove_diacritics 2");
        create table named(norm_title text, title text, decl text);
        create table meta(key text primary key, value text);""")
    for name, (kind, st, doc) in DECLS.items():
        cur = con.execute("insert into decls values (?,?,?,?,?,?)", (name, kind, "M", 1, st, doc))
        con.execute("insert into fts(rowid, words, doc, statement) values (?,?,?,?)", (cur.lastrowid, mi.name_words(name), doc, st))
    con.commit()
    con.close()
    monkeypatch.setattr(mi, "DB", db)
    monkeypatch.setattr(mi, "status", lambda db=None: {"rev": "x"})


def gap(text, missing=None, why=None):
    return {"tag": "formaliser", "match": "", "once": True,
            "reply": json.dumps({"gap": text, **({"missing": missing} if missing else {}), **({"why": why} if why else {})})}


def run(llm):
    return asyncio.run(formaliser._one_statement(llm, None, CLAIM, "", "claim_unique", temperature=0.2, log=lambda *a: None))


def test_a_gap_whose_notion_exists_is_shown_it_and_asked_once_more(index, monkeypatch):
    async def down(*a, **k):
        return {"hits": None, "error": "not configured"}
    monkeypatch.setattr(services, "leansearch", down)
    llm = FakeLLM([gap("a notion of harmonic function on a closed bounded region", ["harmonic function"]),
                   gap("a notion of harmonic function on a closed bounded region", ["harmonic function"],
                       why="HarmonicOnNhd is about a neighbourhood of every point, not the closed region with its boundary")], Ledger())
    got = run(llm)
    assert len(llm.calls) == 2, "asked once more"
    assert "InnerProductSpace.HarmonicOnNhd" in llm.calls[1]["last"] and "Mathlib has these" in llm.calls[1]["last"]
    assert got["searched"] == ["harmonic function"] and got["found"] == ["InnerProductSpace.HarmonicOnNhd"]
    assert got["why"].startswith("HarmonicOnNhd is about")
    line = gap_print({"text": got["gap"], **{k: got[k] for k in ("searched", "found")}})
    assert "found InnerProductSpace.HarmonicOnNhd, which the Formaliser says do not fit" in line


def test_a_gap_checked_while_search_is_down_says_it_is_unchecked(index, monkeypatch):
    async def down(*a, **k):
        return {"hits": None, "error": "leansearch is paused until 17:59:31 after 3 failures in a row"}
    monkeypatch.setattr(services, "leansearch", down)
    llm = FakeLLM([gap("a notion of the Dirichlet problem", ["Dirichlet problem"])], Ledger())
    got = run(llm)
    assert len(llm.calls) == 1 and got["found"] == [] and got["unchecked"].startswith("LeanSearch: leansearch is paused")
    assert "unchecked: LeanSearch" in gap_print({"text": got["gap"], "unchecked": got["unchecked"]})


def test_the_formaliser_s_reason_is_kept_whole(index, monkeypatch):
    """What a model writes is stored whole (R-111): the reason a Mathlib notion does not fit, however long."""
    async def down(*a, **k):
        return {"hits": None, "error": "not configured"}
    monkeypatch.setattr(services, "leansearch", down)
    why = "HarmonicOnNhd is about a neighbourhood of every point, " + "and the closed region with its boundary is not one " * 20
    llm = FakeLLM([gap("a notion of harmonic function on a closed bounded region", ["harmonic function"]),
                   gap("a notion of harmonic function on a closed bounded region", ["harmonic function"], why=why)], Ledger())
    assert len(why) > 600 and run(llm)["why"] == why
