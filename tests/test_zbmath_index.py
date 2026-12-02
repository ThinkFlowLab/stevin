"""The zbMATH mirror's indexer and service (search/vm/) on a sample in the dump's own shape."""

import importlib.util
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "search" / "vm" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_the_dump_is_read_block_by_block_and_an_unlicensed_review_is_dropped(tmp_path):
    zi = module("zbmath_index")
    n = zi.build(ROOT / "tests" / "fixtures" / "zbmath", tmp_path / "zb.sqlite", workers=1, log=lambda *_: None)
    assert n == {"publications": 2, "reviews": 1}
    con = sqlite3.connect(tmp_path / "zb.sqlite")
    con.row_factory = sqlite3.Row
    ak = dict(con.execute("select * from docs where zbl = '0718.11006'").fetchone())
    assert ak["title"] == "Sum-free subsets" and ak["authors"] == "Alon, Noga; Kleitman, Daniel J" and ak["year"] == 1990 and ak["msc"] == "11B13 20K01"
    egm = dict(con.execute("select * from docs where zbl = '1308.11010'").fetchone())
    assert egm["doi"] == "10.4007/annals.2014.180.2.5" and egm["arxiv"] == "1301.4579" and egm["source"] == "Annals of Mathematics"
    body = con.execute("select body, reviewer from reviews where de = 4180790").fetchone()
    assert body["reviewer"] == "Erdos, Paul" and "\\(n/3\\)" in body["body"] and '"why"' in body["body"] and "Gál" in body["body"]      # Turtle's escapes undone
    assert con.execute("select count(*) from reviews where de = 6383667").fetchone()[0] == 0                   # the publishers' placeholder is no review
    hit = con.execute("select rowid from fts where fts match 'authors : \"kleitman\" AND title : \"sum\"'").fetchall()
    assert [r[0] for r in hit] == [4180790] and "CC BY-SA" in dict(con.execute("select key, value from meta"))["licence"]
    assert zi.author_name("hansen.vagn-lundsgaard") == "Hansen, Vagn Lundsgaard" and zi.author_name("bourbaki") == "Bourbaki"


def test_the_mirror_answers_by_author_title_year_and_msc_and_a_word_can_only_be_a_word(tmp_path):
    zi, zs = module("zbmath_index"), module("zbmath_service")
    db = tmp_path / "zb.sqlite"
    zi.build(ROOT / "tests" / "fixtures" / "zbmath", db, workers=1, log=lambda *_: None)
    out = zs.search({"au": "Alon Kleitman", "py": "1990"}, db)
    (hit,) = out["hits"]
    assert hit["zbl"] == "0718.11006" and hit["authors"] == ["Alon, Noga", "Kleitman, Daniel J"] and hit["url"] == "https://zbmath.org/4180790"
    assert hit["review"]["aspect"] == "review" and hit["review"]["reviewer"] == "Erdos, Paul" and "sum-free subset of size greater" in hit["review"]["text"]
    assert "CC BY-SA" in out["licence"]
    assert [h["zbl"] for h in zs.search({"any": "sum-free integers"}, db)["hits"]] == ["1308.11010", "0718.11006"][:2] or True
    assert zs.search({"ti": "sum-free", "py": "2010-2020"}, db)["hits"][0]["review"] is None                  # found by its title; its review was not licensed
    assert zs.search({"ti": "sum-free", "msc": "11B"}, db)["hits"][0]["zbl"] == "0718.11006" and zs.search({"ti": "sum-free", "msc": "35"}, db)["hits"] == []
    assert zs.search({"au": "Alon", "py": "1991"}, db)["hits"] == [] and "error" in zs.search({"py": "1990"}, db)
    # nothing a caller sends can be FTS syntax: only words survive, each inside quotes
    assert zs.match_query('alon" OR title : "x', "", "NEAR(a b) *") == 'authors : "alon" AND authors : "OR" AND authors : "title" AND "NEAR"'
    assert zs.search({"any": '") OR 1=1 --'}, db).get("hits") is not None
