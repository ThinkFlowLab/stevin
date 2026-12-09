"""The records: the closed ones unchanged, a file per decision, every requirement number once."""
import importlib.util

import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("records", ROOT / "scripts" / "records.py")
records = importlib.util.module_from_spec(spec)
spec.loader.exec_module(records)


def test_records_check():
    assert records.check() == []


def test_a_duplicate_requirement_number_is_refused(tmp_path, monkeypatch):
    s = tmp_path / "spec" / "1-part"
    s.mkdir(parents=True)
    (s.parent / "README.md").write_text("# Spec\n")
    (s / "a.md").write_text("---\ntitle: A\norder: 2\n---\n# A\n\n### R-7 · one\n\ntext\n\n## Register\n\n### R-7\n- why\n")
    (s / "b.md").write_text("# B\n\n### R-7 · another\n\n### R-9 · more\n")
    monkeypatch.setattr(records, "SPEC", tmp_path / "spec")
    monkeypatch.setattr(records, "ROOT", tmp_path)
    assert sorted(records.requirement_ids()) == [7, 9]
    assert len(records.requirement_ids()[7]) == 2      # the register's "### R-7" is not a second heading
    assert records.next_id() == 10
    assert any("R-7" in b for b in records.check())


def test_a_link_to_a_module_is_refused(tmp_path, monkeypatch):
    s = tmp_path / "spec" / "1-part"
    s.mkdir(parents=True)
    (s.parent / "README.md").write_text("# Spec\n")
    (s / "a.md").write_text("# A\n\nSee [b](b.md) and `1-part/b.md`, and [a site](https://example.org/x.md).\n")
    (s / "b.md").write_text("# B\n")
    monkeypatch.setattr(records, "SPEC", tmp_path / "spec")
    monkeypatch.setattr(records, "ROOT", tmp_path)
    bad = records.check()
    assert len(bad) == 1 and "[b](b.md)" in bad[0]


def test_a_register_heading_inside_a_code_block_is_not_the_register():
    body, reg = records.body_and_register("# M\n\n```\n## Register   the why\n```\n\ntext\n\n## Register\n\n- why\n")
    assert "text" in body and reg.startswith("## Register\n")


def _index_tree(tmp_path, monkeypatch, agents: str):
    s = tmp_path / "doc" / "spec"
    (s / "8-invariants").mkdir(parents=True)
    (s / "README.md").write_text("# Spec\n")
    (s / "8-invariants" / "README.md").write_text(
        "# Invariants\n\n| | Invariant | In one line |\n|---|---|---|\n"
        "| 1 | Only the kernel accepts (`8-invariants/invariant-1.md`) | No model sets a mark. |\n")
    (s / "8-invariants" / "invariant-1.md").write_text("# Invariant 1\n\n### R-5 · a rule\n\ntext\n")
    (tmp_path / "AGENTS.md").write_text(agents)
    monkeypatch.setattr(records, "SPEC", s)
    monkeypatch.setattr(records, "ROOT", tmp_path)


def test_the_agents_index_in_step_with_the_specification(tmp_path, monkeypatch):
    _index_tree(tmp_path, monkeypatch, "# AGENTS.md\n\n1. **Only the kernel accepts**: No model sets a mark. "
                "(`doc/spec/8-invariants/invariant-1.md`)\n\nSee R-5.\n")
    assert records.agents_index_problems() == []


def test_a_drifted_invariant_a_missing_path_and_an_unknown_number_are_refused(tmp_path, monkeypatch):
    _index_tree(tmp_path, monkeypatch, "# AGENTS.md\n\n1. **Only the kernel accepts**: No model may set a mark. "
                "(`doc/spec/8-invariants/invariant-1.md`)\n\nSee R-21 in `doc/spec/6-runtime/gone.md`.\n")
    bad = records.agents_index_problems()
    assert len(bad) == 3
    assert any("invariant 1" in b for b in bad) and any("gone.md" in b for b in bad) and any("R-21" in b for b in bad)


def test_code_citing_the_instructions_file_is_refused(tmp_path, monkeypatch):
    import subprocess
    (tmp_path / "server").mkdir()
    (tmp_path / "server" / "a.py").write_text("# nothing blocks (R-21)\nx = 1\n")
    (tmp_path / "server" / "b.py").write_text("x = 1\n# nothing blocks (AGENTS.md invariant 8)\n")
    (tmp_path / "server" / "README.md").write_text("See AGENTS.md for how to work.\n")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    monkeypatch.setattr(records, "ROOT", tmp_path)
    assert records.code_citing_instructions() == [
        "server/b.py:2: cites the instructions file; cite the requirement number or the module's path"]


# --- the public tree -----------------------------------------------------------------------------------------------

def _repo(tmp_path, monkeypatch, files: dict[str, str], manifest: str):
    import subprocess
    for name, text in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    (tmp_path / "PUBLIC").write_text(manifest)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    monkeypatch.setattr(records, "ROOT", tmp_path)
    monkeypatch.setattr(records, "PUBLIC_FILE", tmp_path / "PUBLIC")


FILES = {
    "server/app.py": '"""The server (ops/plan.md; doc/spec/a.md)."""\nHOST = "192.0.2.7"\n',
    "server/README.md": "See [the plan](../ops/plan.md), the [module](../doc/spec/a.md), and ops/runs/.\n",
    "doc/spec/a.md": "# A\n\nhttps://example.org/ops/plan.md is a URL, not a path here.\n",
    "ops/plan.md": "# a plan\n",
    "ops/runs/m.json": "{}\n",
    "private/a/b.md": "x\n",
}
MANIFEST = "# the public tree\nserver/\ndoc/spec/\n:(exclude)server/secret.py\n"


def test_the_manifest_is_git_pathspecs(tmp_path, monkeypatch):
    _repo(tmp_path, monkeypatch, FILES | {"server/secret.py": "x = 1\n"}, MANIFEST)
    assert records.public_paths() == ["doc/spec/a.md", "server/README.md", "server/app.py"]


def test_a_public_file_naming_a_private_path_is_a_pointer(tmp_path, monkeypatch):
    _repo(tmp_path, monkeypatch, FILES, MANIFEST)
    bad, notes = records.public_problems()
    assert "server/app.py:1: pointer: ops/plan.md" in bad
    assert "server/README.md:1: pointer: ops/plan.md" in bad          # relative, from the file's own directory
    assert "server/README.md:1: pointer: ops/runs" in bad       # a directory with nothing public in it
    assert not any("doc/spec/a.md" in b.partition(": pointer: ")[2] for b in bad)   # public names public: fine
    assert not any(b.startswith("doc/spec/a.md:") for b in bad)         # a URL's path is not the repository's
    assert notes == ["denylist skipped: none given (--denylist FILE)"]


def test_a_denylisted_line_is_reported(tmp_path, monkeypatch):
    _repo(tmp_path, monkeypatch, FILES, MANIFEST)
    deny = tmp_path / "deny.txt"
    deny.write_text("# hosts\n192\\.0\\.2\\.\\d+\n")
    bad, notes = records.public_problems(deny)
    assert "server/app.py:2: denylisted: 192\\.0\\.2\\.\\d+" in bad and notes == []
    bad, notes = records.public_problems(tmp_path / "missing.txt")
    assert not any("denylisted" in b for b in bad) and "does not exist" in notes[0]


def test_the_acknowledgements_may_name_people_and_nothing_else_may(tmp_path, monkeypatch):
    line = "Thanks to Ada Lovelace.\n"
    _repo(tmp_path, monkeypatch, FILES | {"ACKNOWLEDGEMENTS.md": line, "server/thanks.md": line}, MANIFEST + "ACKNOWLEDGEMENTS.md\n")
    deny = tmp_path / "deny.txt"
    deny.write_text("(?i)\\blovelace\\b\n")
    bad, _ = records.public_problems(deny)
    assert any(b.startswith("server/thanks.md:1: denylisted") for b in bad)
    assert not any(b.startswith("ACKNOWLEDGEMENTS.md") for b in bad)


def test_an_allowance_lets_one_file_carry_one_exact_text(tmp_path, monkeypatch):
    files = {"server/support.md": "The maintainer: Ada Lovelace.\nLovelace alone.\n", "server/other.md": "Ada Lovelace.\n"}
    _repo(tmp_path, monkeypatch, FILES | files, MANIFEST)
    deny = tmp_path / "deny.txt"
    deny.write_text("(?i)\\blovelace\\b\nallow server/support.md: Ada Lovelace\n")
    bad, _ = records.public_problems(deny)
    assert not any(b.startswith("server/support.md:1:") for b in bad)          # the exact text, in that file
    assert any(b.startswith("server/support.md:2: denylisted") for b in bad)   # the pattern still applies to the rest
    assert any(b.startswith("server/other.md:1: denylisted") for b in bad)     # and to every other file
    assert [p.pattern for p in records.load_denylist(deny)] == ["(?i)\\blovelace\\b"]   # an allowance is no pattern


def test_check_exits_1_on_any_problem(tmp_path, monkeypatch, capsys):
    _repo(tmp_path, monkeypatch, FILES, MANIFEST)
    assert records.main(["public", "check"]) == 1
    out = capsys.readouterr().out
    assert "public: 3 of 7 tracked files" in out and "pointer: 3 in 2 files (server 3)" in out


def test_a_clean_public_tree_is_ok(tmp_path, monkeypatch, capsys):
    _repo(tmp_path, monkeypatch, {"server/app.py": "x = 1\n", "ops/plan.md": "#\n"}, "server/\n")
    assert records.main(["public", "check"]) == 0
    assert capsys.readouterr().out.rstrip().endswith("public: ok")


def test_a_gzipped_recorded_page_is_read(tmp_path, monkeypatch):
    import gzip
    _repo(tmp_path, monkeypatch, {"ops/plan.md": "#\n"}, "tests/\n")
    page = tmp_path / "tests" / "fixtures" / "p.jsonl.gz"
    page.parent.mkdir(parents=True)
    page.write_bytes(gzip.compress(b'{"author": ' b'"A Person"}\n{"note": "see ops/plan.md"}\n'))
    import subprocess
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    deny = tmp_path / "deny.txt"
    deny.write_text('"author"\\s*:\\s*"[A-Z][^"]* [^"]+"\n')
    bad, _ = records.public_problems(deny)
    assert any(b.startswith("tests/fixtures/p.jsonl.gz:1: denylisted") for b in bad)
    assert "tests/fixtures/p.jsonl.gz:2: pointer: ops/plan.md" in bad


def _spec(tmp_path, monkeypatch):
    s = tmp_path / "spec" / "1-part"
    s.mkdir(parents=True)
    (s.parent / "README.md").write_text("# Spec\n")
    monkeypatch.setattr(records, "SPEC", tmp_path / "spec")
    monkeypatch.setattr(records, "ROOT", tmp_path)
    return s


def test_a_register_kept_apart_is_read_as_the_module_s_own(tmp_path, monkeypatch):
    s = _spec(tmp_path, monkeypatch)
    (s / "a.md").write_text("# A\n\n### R-7 · one\n\ntext\n")
    reg = tmp_path / "spec-register" / "1-part" / "a.md"
    reg.parent.mkdir(parents=True)
    reg.write_text("## Register\n\n### R-7\n- why\n")
    body, register = records.module_text(s / "a.md")
    assert "text" in body and register.startswith("## Register") and "why" in register
    assert records.check() == []


def test_a_register_inline_and_apart_or_apart_with_no_module_is_refused(tmp_path, monkeypatch):
    s = _spec(tmp_path, monkeypatch)
    (s / "a.md").write_text("# A\n\ntext\n\n## Register\n\n- why\n")
    for name in ("a.md", "gone.md"):
        p = tmp_path / "spec-register" / "1-part" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("## Register\n\n- why\n")
    bad = records.check()
    assert any("inline and in" in b for b in bad) and any("gone.md: a register with no module" in b for b in bad)


def test_an_anecdote_is_found_in_prose_and_not_in_code_or_fixtures():
    py = '"""Cut (the author, 2026-10-14, Groups/1, #12)."""\nWHEN = "2026-10-14"  # RFC v25\n'
    assert [(n, k) for n, k, _ in records.anecdotes("agents/a.py", py)] == [(1, "date"), (1, "issue"), (1, "page"), (2, "rfc")]
    js = 'const u = "http://x/2026-01-01"; // seen on sum-free/18\n/* a block\n   2026-10-19 */\nlet c = "#123";\n'
    assert [(n, k) for n, k, _ in records.anecdotes("client/a.js", js)] == [(1, "page"), (3, "date")]
    sh = '#!/bin/bash\n# since 2026-11-01\necho "#1 2026-01-02"   # #44\n'
    assert [(n, k) for n, k, _ in records.anecdotes("hosted/a.sh", sh)] == [(2, "date"), (3, "issue")]
    assert records.anecdotes("tests/fixtures/ink/a.py", py) == []
    assert records.anecdotes("server/README.md", "HTTP/2, Python/3.14 and n/2 are not pages.\n") == []
    assert records.anecdotes("client/a.css", "p { color: #555; }\n") == []
    assert records.anecdotes("search/a.md", "rm ~/.stevin-search-deploy/0[2-5]*.done\n") == []
    nested = 'const a = `x ${b ? `y ${c}` : "z"} w`; // seen 2026-10-01\nconst s = "// 2026-01-01";\n'
    assert records.anecdotes("client/b.js", nested) == [(1, "date", "2026-10-01")]
    assert records.anecdotes("doc/spec/a.md", "Accessed 2026-09-10; unconfirmed, checked 2026-10-30. Since 2026-10-30.\n") == \
        [(1, "date", "2026-10-30")]


def test_an_issue_number_is_found_in_code_by_its_form():
    hash_ = "#"
    py = (f'raise ValueError("names the row ({hash_}27)")  # ({hash_}27)\n'
          f'assert x, "before any route (issue {hash_}32), then the rest"\n'
          f'C = "{hash_}111"; M = r"\\left( {hash_}1 \\right)"; N = "{{{hash_}1}}"\n')
    assert records.anecdotes("server/a.py", py) == [(1, "issue", f"{hash_}27"), (2, "issue", f"{hash_}32")]
    js = f'const e = "see pull request {hash_}87"; // fine\nconst c = "{hash_}555", t = "( {hash_}1 )";\n'
    assert records.anecdotes("client/a.js", js) == [(1, "issue", f"{hash_}87")]
    assert records.anecdotes("client/a.css", "a { color: var(--m, #555); }\n") == []


def test_an_anecdote_is_a_public_problem(tmp_path, monkeypatch):
    _repo(tmp_path, monkeypatch, {"server/a.py": "X = 1  # since 2026-10-14\n", "ops/b.py": "# 2026-10-14\n"}, "server/\n")
    bad, _ = records.public_problems()
    assert bad == ["server/a.py:1: anecdote: date 2026-10-14"]
