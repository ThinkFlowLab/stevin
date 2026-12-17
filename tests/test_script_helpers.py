"""The Python files the shell scripts call instead of Python of their own (scripts/README.md): each one's work on
sample input."""
import importlib.util
import io
import json
import tarfile
from pathlib import Path

import pytest

from server import install
from server import status_lines as sl
from server.config import main as config_main

ROOT = Path(__file__).resolve().parent.parent


def load(path: str):
    spec = importlib.util.spec_from_file_location(Path(path).stem, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_run_watch_says_the_page_and_a_claim_in_detail():
    rw = load("scripts/run_watch.py")
    d = {"strokes": [1, 2], "regions": [1], "seq": 40, "claims": [
        {"short": "c1", "marks": ["proved"], "smallPrint": "by the kernel",
         "record": {"search": {"status": "done"}, "statement": {"id": "s1"}, "certificate": {},
                    "notes": [{"lane": "prover", "text": "closed"}], "requests": [{"verb": "prove", "id": "req-abcdef123456"}]}},
        {"short": "c2", "record": {"notes": [{"lane": "critic"}, {"lane": "prover"}]}}]}
    lines = rw.page_lines(d)
    assert lines[0] == "  2 strokes, 2 claims, 1 regions, seq 40"
    assert lines[1].startswith("  c1                       proved   by the kernel")
    assert lines[2] == f"  {'':24} at work: prover" and lines[4] == f"  {'':24} at work: critic prover"
    one = rw.page_lines(d, "c1")
    assert one[2] == f"  {'':24} search=done stmt=s1 cert=no" and one[4] == f"  {'':24} reqs =[('prove', '123456')]"
    assert rw.page_lines(d, "c9")[-1] == "  no claim 'c9' on this page"


def test_run_watch_says_what_went_outside_today():
    rw = load("scripts/run_watch.py")
    log = [json.dumps({"at": "2026-12-17T10:00:01", "service": "arxiv", "q": "sum-free"}), "not json",
           json.dumps({"at": "2026-12-16T10:00:00", "service": "zbmath"}),
           json.dumps({"ts": "2026-12-17T11:02:03", "service": "arxiv", "url": "https://arxiv.org/abs/1"})]
    assert rw.egress_lines(log, "2026-12-17") == ["  arxiv: 2", "  last: 11:02:03 arxiv https://arxiv.org/abs/1"]
    assert rw.egress_lines(log, "2026-12-18") == ["  nothing went outside today"]


def test_the_slow_suite_is_planned_over_its_copies_by_the_seconds_measured(tmp_path):
    sc = load("scripts/slow_copies.py")
    ids = ["t.py::a", "t.py::b", "t.py::c[x y]", "t.py::c[z w]", "t.py::d", ""]
    parts, load_ = sc.plan(ids, 2, {"t.py::a": 10.0, "t.py::c": 6.0})
    assert parts == [["t.py::a"], ["t.py::c", "t.py::b", "t.py::d"]] and load_ == [10.0, 8.0]
    (tmp_path / "ids.txt").write_text("\n".join(ids))
    assert sc.main(["plan", "2", str(tmp_path)]) == 0
    assert (tmp_path / "part0.txt").read_text() == "t.py::a\nt.py::c\n"          # no durations yet: a second each
    (tmp_path / "part0.log").write_text("  3.50s call     t.py::a\n  0.50s setup    t.py::a\n  1.00s call     t.py::d\n")
    assert sc.main(["durations", "2", str(tmp_path)]) == 0
    assert json.loads((tmp_path / "durations.json").read_text()) == {"t.py::a": 4.0, "t.py::d": 1.0}


def test_the_network_helpers():
    nu = load("scripts/netutil.py")
    assert nu.subnet("192.168.137.1", 24) == "192.168.137.0/24"
    assert 0 < nu.free_port() < 65536


def test_the_device_nodes_go_into_the_distribution(tmp_path):
    dn = load("vm/device_nodes.py")
    base, out = tmp_path / "base.tar.gz", tmp_path / "out.tar"
    with tarfile.open(base, "w:gz") as t:
        for name, kind in (("dev/null", tarfile.CHRTYPE), ("dev/sda", tarfile.BLKTYPE), ("etc/hostname", tarfile.REGTYPE)):
            m = tarfile.TarInfo(name)
            m.type = kind
            t.addfile(m, io.BytesIO(b"") if kind == tarfile.REGTYPE else None)
    with tarfile.open(out, "w"):
        pass
    assert dn.add_device_nodes(str(base), str(out)) == ["dev/null", "dev/sda"]
    with tarfile.open(out) as t:
        assert [m.name for m in t] == ["dev/null", "dev/sda"]


def test_the_release_reads_config_indexes_toml(capsys):
    spec = {"repo": "o/stevin", "tag": "2026.12", "files": {
        "a.gz": {"dest": "search/data/a.gz", "sha256": "aa"}, "b.sqlite": {"dest": "b.sqlite", "release": False}}}
    assert install.release_info(spec, ["release-files"]) == 0 and capsys.readouterr().out == "a.gz\tsearch/data/a.gz\n"
    assert install.release_info(spec, ["release-repo"]) == 0 and capsys.readouterr().out == "o/stevin\n"
    assert install.release_info(spec, ["release-sha", "a.gz"]) == 0 and capsys.readouterr().out == "aa\n"
    assert install.release_info(spec, ["release-is", "o/stevin", "2026.12"]) == 0
    assert install.release_info(spec, ["release-is", "o/stevin", "2026.12-rc3"]) == 1


def test_the_kernel_s_self_test_and_a_deployed_kernel():
    assert sl.walls({"sandbox": {}}) == ["pending"]
    assert sl.walls({"sandbox": {"ok": True, "certify": {}}}) == ["pending"]
    assert sl.walls({"sandbox": {"ok": True, "certify": {"ok": True}}}) == ["ok"]
    assert sl.walls({"sandbox": {"ok": False, "checks": {"home": False, "tcp": True}, "certify": {"ok": True}}}) == \
        ["failed: {'home': False}"]
    d = {"machine": "k1", "slots": 8, "mathlib_rev": "56a005855ea1", "sandbox": {"ok": True}}
    assert sl.kernel_up(d) == ["kernel up: k1 slots 8 mathlib 56a0058 walls ok"]
    with pytest.raises(KeyError):
        sl.kernel_up({**d, "sandbox": {}})


def test_a_page_s_marks_and_one_field_of_an_answer():
    assert sl.row_marks({"rows": [{"marks": ["proved"]}, {"marks": []}]}) == ["proved none"]
    assert sl.row_marks({"rows": []}) == ["no row"]
    assert sl.field({"page": 3}, "page") == ["3"] and sl.field({"money": {"spentTodayUsd": 0.25}}, "money.spentTodayUsd") == ["0.25"]
    assert sl.field({"b": "x"}, "b") == ["x"]


def test_the_mathlib_revision_of_a_project(tmp_path, capsys):
    (tmp_path / "lake-manifest.json").write_text(json.dumps({"packages": [{"name": "batteries", "rev": "b1"},
                                                                          {"name": "mathlib", "rev": "m1"}]}))
    assert config_main(["mathlib-rev", str(tmp_path)]) == 0 and capsys.readouterr().out == "m1\n"
    assert config_main(["mathlib-rev", str(tmp_path / "none")]) == 1


def test_the_names_file_of_the_published_corpus(tmp_path):
    li = load("search/vm/leansearch_index.py")
    corpus = tmp_path / "corpus.jsonl"
    corpus.write_text(json.dumps({"name": ["Nat", "choose_symm"], "kind": "theorem"}) + "\n"
                      + json.dumps({"name": ["Finset", "sum"], "kind": "def"}) + "\n")
    assert li.write_names(corpus, tmp_path / "names.tsv") == 2
    assert (tmp_path / "names.tsv").read_text() == "Nat.choose_symm\ttheorem\nFinset.sum\tdef\n"
