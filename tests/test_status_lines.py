"""The lines `./stevinctl status` prints from each service's answer (server/status_lines.py), and the corpus's commands."""
import io
import json
import time

from corpus import index as corpus_index
from server import status_lines as sl

KERNEL = {"kernel": "Lean 4", "toolchain": "leanprover/lean4:v4.35.0", "mathlib_rev": "56a005855ea17e0b0958f73ec8",
          "machine": "box", "where": "laptop", "checker": "lake comparator", "comparator": {"tag": "v4.34.0"},
          "landrun": {"real": True}, "nanoda": {"enabled": True}, "systemd_run": True,
          "sandbox": {"on": True, "ok": True, "checks": {"key": True, "ssh": True, "tcp": True}}}


def test_the_kernel_lines():
    assert sl.kernel(KERNEL) == [
        "  Lean 4 leanprover/lean4:v4.35.0 · Mathlib 56a005855e · laptop (box)",
        "  checker lake comparator · landrun real · nanoda on · systemd-run True",
        "  walls: self-test passed, 3 escapes refused"]
    unsafe = {**KERNEL, "checker": None, "comparator": {"tag": "v4.34.0"}, "landrun": {"real": False},
              "sandbox": {"on": True, "ok": False, "error": "the home is readable"}}
    assert sl.kernel(unsafe)[1:] == ["  checker comparator v4.34.0 · landrun FAKE · nanoda on · systemd-run True",
                                     "  walls: UNSAFE, the service answers 503: the home is readable"]
    assert sl.kernel({**KERNEL, "sandbox": {}})[2] == "  walls: OFF in the config"


def test_the_kernel_line_names_the_checker_in_use():
    for info, want in (({"checker": "lake comparator", "comparator": {"tag": None, "present": False}}, "checker lake comparator ·"),
                       ({"checker": "leanprover/comparator", "comparator": {"tag": "v4.35.0", "present": True}},
                        "checker leanprover/comparator v4.35.0 ·")):
        line = sl.kernel({**KERNEL, **info})[1]
        assert line.startswith("  " + want) and "None" not in line, line


def test_the_sandbox_lines():
    d = {"selfTest": {"ok": True, "checks": {"a": True, "b": True}}, "python": "3.12.3", "cores": 64,
         "limits": {"cpuQuotaPercent": 100, "concurrent": 4, "memoryMbPerRun": 2048, "swap": "off", "network": "none"},
         "tools": ["numpy", "sympy"], "languages": ["python", "sage"]}
    assert sl.sandbox(d) == ["  self-test passed, 2 checks",
                             "  python 3.12.3 · 64 cores at 100% · 4 runs x 2048 MB, swap off, network none · 2 packages · "
                             "languages: python, sage"]
    d["selfTest"] = {"ok": False, "checks": {"a": True, "b": "readable"}}
    assert sl.sandbox(d)[0] == "  UNSAFE, the service answers 503: ['b']"


def test_the_proxy_line_and_the_agents_token():
    start = time.mktime((2026, 12, 17, 0, 0, 0, 0, 0, -1))
    state = {"apps": {"agents": {"token": "t0k", "budget_usd": 10, "period_start": start,
                                 "used": {"cost": 0.157, "requests": 62, "input": 193659, "output": 1550, "blocked": 1}}}}
    assert sl.proxy(state) == ["  agents: $0.1570 of $10.00 today · 62 calls · 193659 in / 1550 out tokens · blocked 1 · "
                               "since 00:00"]
    assert sl.app_token(state) == ["t0k"]
    assert sl.proxy({"apps": {}}) == ["  no application agents"]


def test_the_status_strip_and_the_boards():
    d = {"kernel": {"available": True, "kernel": "Lean 4", "toolchain": "leanprover/lean4:v4.35.0",
                    "mathlib_rev": "56a005855e", "where": "laptop", "machine": "box"},
         "models": [{"machine": "openrouter.ai (cloud, via proxy)", "model": "openai/gpt-6"},
                    {"machine": "openrouter.ai (cloud, via proxy)", "model": "anthropic/claude-sonnet-5.5"},
                    {"machine": "openrouter.ai (cloud, via proxy)", "model": "openai/gpt-6"}],
         "budget": {"available": True, "spent_usd": 0.157, "budget_usd": 10, "calls": 62, "blocked": 1}}
    assert sl.strip(d) == ["  kernel: Lean 4 v4.35.0 · Mathlib 56a0058 · laptop (box)",
                           "  models: gpt-6, claude-sonnet-5.5 on openrouter.ai (cloud, via proxy)",
                           "  budget: $0.16 of $10 today · 62 cloud calls · 1 blocked"]
    d["kernel"], d["budget"] = {"available": False}, {"available": False, "reason": "the proxy is not answering"}
    assert sl.strip(d)[0] == "  kernel: unreachable" and sl.strip(d)[-1] == "  budget: the proxy is not answering"
    modified = time.mktime((2026, 12, 16, 15, 34, 0, 0, 0, -1)) * 1000
    assert sl.boards({"boards": [{"board": "b1", "latest": 3, "pages": 3, "modified": modified},
                                 {"board": "b0", "latest": 1, "pages": 2, "modified": 0}]}) == [
        "  2 boards, 5 pages, the newest b1 (page 3, 2026-12-16 15:34)"]
    assert sl.boards({"boards": []}) == ["  0 boards, 0 pages"]


def test_the_search_services_lines():
    cfg = {"search": {"loogle": {"url": "http://127.0.0.1:8088"}, "zbmath": {"url": "https://zb", "via": "egress"},
                      "leansearch": {"url": "http://127.0.0.1:8090"}}}
    answers = {"http://127.0.0.1:8088": {"ready": True, "queries": 7253, "mathlibRev": "56a005855e"},
               "http://127.0.0.1:8090": {"declarations": 305373, "mathlibRev": "0123456789"}}
    assert sl.search_services(cfg, "56a005855e", info=lambda url: answers[url]) == [
        "  Loogle: ready, 7253 queries",
        "  zbMATH mirror: https://zb, through the egress gateway (consent: Mathlib search)",
        "  LeanSearch: 305,373 declarations · Mathlib 0123456, the kernel here has 56a0058: deploy search/vm again"]

    def down(url):
        raise ConnectionRefusedError
    assert sl.search_services({"search": {"loogle": {"url": "http://x"}}}, None, info=down) == [
        "  Loogle: not answering on http://x (ConnectionRefusedError) · search/vm/DEPLOY.md",
        "  zbMATH mirror: not configured", "  LeanSearch: not configured"]


def test_the_command_reads_the_answer_on_stdin(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"apps": {"agents": {"token": "t0k"}}})))
    assert sl.main(["app-token"]) == 0 and capsys.readouterr().out == "t0k\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(""))                 # the service did not answer
    assert sl.main(["kernel"]) == 1
    assert sl.main(["nonsense"]) == 2


def test_the_corpus_status_and_search(tmp_path):
    paper = {"title": "Sum-free sets", "authors": ["P. Erdos"], "year": 1965,
             "pages": [{"page": 1, "paragraphs": [{"i": 0, "text": "Every set of n integers has a sum-free subset."}]}],
             "added": {"by": "librarian", "at": "2026-12-16T10:00:00", "query": "sum-free"}}
    (tmp_path / "p1.json").write_text(json.dumps(paper))
    (tmp_path / "p0.json").write_text(json.dumps({**paper, "added": {"by": "user"}}))
    lines = corpus_index.status_lines(tmp_path)
    assert lines[0].startswith("2 papers in corpus/index: 1 fetched by the Librarian, 1 from the retired shelf")
    assert lines[1].startswith("  p0 ") and "(1 paragraphs)" in lines[1] and "[Librarian" not in lines[1]
    assert lines[2].endswith("(1 paragraphs)  [Librarian 2026-12-16, query: sum-free]")
    hits = corpus_index.search_lines("sum-free subset", tmp_path)
    assert hits and " p.1 ¶0  ['P. Erdos'] 1965\n        Every set of n integers" in hits[0]
