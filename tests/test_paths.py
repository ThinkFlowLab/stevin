"""A path built from a name Stevin did not choose (server/paths.py) is checked where it is built: the helper, and every
builder that takes a route's, an archive's, a record's or a service's name."""

import json
import os
from pathlib import Path

import pytest

from corpus import fetch as corpus_fetch
from corpus import index as corpus_index
from kernel.certificate import valid_decl_name, valid_module_name
from kernel.recheck import Archive, recheck
from kernel.service import lean_file, part_file
from server import capture, papers, reports, speech
from server.paths import inside, one_entry
from server.store import PageStore
from tests.test_grading_env import FakeKernel

BAD = ["..", ".", "", "a/b", "../x", "/etc", "a\\b", "a\x00b"]


def test_inside_joins_single_entries_and_stays_in_its_directory(tmp_path):
    assert inside(tmp_path, "board", "1.jsonl") == tmp_path / "board" / "1.jsonl"
    assert inside(tmp_path, "a..b", ".trash") == tmp_path / "a..b" / ".trash"       # dots inside a name are a name
    for name in BAD:
        assert not one_entry(name)
        with pytest.raises(ValueError):
            inside(tmp_path, "board", name)
    with pytest.raises(ValueError):
        inside(tmp_path)                                    # the directory itself is not inside it
    assert not one_entry(None) and not one_entry(3)


def test_inside_keeps_a_link_stevin_made_inside_the_directory(tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "base").mkdir()
    os.symlink(tmp_path / "elsewhere", tmp_path / "base" / "shared")
    assert inside(tmp_path / "base", "shared", "f") == tmp_path / "base" / "shared" / "f"


@pytest.mark.parametrize("build", [
    lambda r, n: capture.marker(r, n, "1"), lambda r, n: capture.path(r, "b", n),
    lambda r, n: papers.papers_dir(r, n, "1"), lambda r, n: papers.index_dir(r, "b", n),
    lambda r, n: papers.file_of(r, "b", "1", {"sha256": "ab", "ext": n}),
    lambda r, n: reports.report_dir(r, "b", "1", n), lambda r, n: speech.audio_dir(r, n, "1"),
])
def test_every_page_s_folder_is_built_inside_the_pages_root(tmp_path, build):
    for name in ["../x", "a/b"]:            # ".." with a suffix added ("...papers") is one entry, inside
        with pytest.raises(ValueError):
            build(tmp_path, name)


def test_a_page_s_log_is_inside_its_board(tmp_path):
    assert PageStore(tmp_path, "b", "1").path == tmp_path / "b" / "1.jsonl"
    with pytest.raises(ValueError):
        PageStore(tmp_path, "..", "1")


def test_a_module_s_name_is_matched_whole():
    assert valid_module_name("Foo_1") and not valid_module_name("Foo\n") and not valid_module_name("foo")
    assert valid_decl_name("Foo.bar") and not valid_decl_name("Foo.bar\n")


def test_the_kernel_builds_every_lean_file_from_a_module_s_name(tmp_path):
    assert lean_file(tmp_path, "Challenges", "Recheck_Arc") == tmp_path / "Challenges" / "Recheck_Arc.lean"
    for name in ["Recheck_../../x", "../X", "Foo\n", "X/Y", ""]:
        with pytest.raises(ValueError):
            lean_file(tmp_path, "Challenges", name)
    assert part_file(tmp_path, "Parts.Arc.Lemma") == tmp_path / "Parts" / "Arc" / "Lemma.lean"
    for m in ["Parts.Arc", "Parts.../Lemma", "Other.Arc.Lemma", "Parts.Arc.Lemma\n"]:
        with pytest.raises(ValueError):
            part_file(tmp_path, m)


def test_a_paper_s_id_that_names_no_file_of_the_corpus_is_none(tmp_path, monkeypatch):
    (tmp_path / "x.json").write_text("{}")
    assert corpus_index.load("x", tmp_path) == {}
    assert corpus_index.load("..", tmp_path) is None and corpus_index.load("../x", tmp_path) is None   # '/' becomes '_'
    monkeypatch.setattr(corpus_fetch, "INDEX", tmp_path / "index")
    monkeypatch.setattr(corpus_fetch, "PAPERS", tmp_path / "papers")
    assert corpus_fetch.remove("..") is False


def archive_dir(tmp_path: Path, certificates: list[dict]) -> Path:
    d = tmp_path / "archive"
    d.mkdir()
    (d / "c.lean").write_text("theorem t : True := by\n  sorry\n")
    (d / "s.lean").write_text("theorem t : True := trivial\n")
    (d / "manifest.json").write_text(json.dumps({"certificates": certificates, "files": {}}))
    return d


def test_an_unpacked_archive_is_never_read_outside_itself(tmp_path):
    (tmp_path / "secret").write_text("not the archive's")
    a = Archive(archive_dir(tmp_path, []))
    assert a.text("c.lean").startswith("theorem")
    for path in ["../secret", "/etc/hostname", "x/../../secret"]:
        with pytest.raises(ValueError):
            a.read(path)


async def test_a_re_check_refuses_a_certificate_whose_names_are_paths(tmp_path):
    cert = {"theorem": "t", "challengeFile": "c.lean", "solutionFile": "s.lean", "accepted": True}
    d = archive_dir(tmp_path, [{**cert, "name": "../../escape"}, {**cert, "name": "Arc\n"},
                               {**cert, "name": "Arc", "challengeFile": "../secret"}])
    (tmp_path / "secret").write_text("not the archive's")
    lean = tmp_path / "klean"
    for f in ("Challenges", "Solutions", ".certify"):
        (lean / f).mkdir(parents=True)
    k = FakeKernel(lean, {})
    r = await recheck(d, kernel=k, earlier=[], log=lambda *_: None)
    assert k.graded == [] and not r["ok"] and r["pairs"] == []
    assert len(r["manifest_problems"]) == 3, r["manifest_problems"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["archive", "klean", "secret"]
