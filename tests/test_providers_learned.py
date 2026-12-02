"""What an installation learns about a model's providers from its own calls, and what its author puts back
(server/providers.py; fast, no model)."""

import json
import multiprocessing

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from agents.ledger import Ledger
from agents.llm import LLM
from server import providers as P

M = "lab/open-27b"
DAY = 86400.0
T0 = 1_800_000_000.0


@pytest.fixture
def root(tmp_path):
    (tmp_path / "config").mkdir()
    P.write_scan({M: {"scanned": "2027-01-01", "probes": ["T1"], "providers": {
        "fineco": {"text": {"verdict": "passed"}, "image": {"verdict": "passed"}},
        "scanbad": {"text": {"verdict": "excluded", "why": "runaway 5 of 9"}}}}}, tmp_path)
    return tmp_path


def log(root):
    f = P.log_file(root)
    return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []


def test_one_failure_excludes_nothing_and_the_second_does_with_its_reason(root):
    assert P.failed(M, "MuteCo", "image", "no answer for 120 s", root=root, now=T0) is False
    assert P.ignored(M, "image", root, T0) == []
    assert P.failed(M, "MuteCo", "image", "no answer for 120 s", root=root, now=T0 + DAY, where="reader reader") is True
    out = P.excluded(M, "image", root, T0 + DAY)
    assert list(out) == ["muteco"] and out["muteco"]["source"] == "learned"
    assert out["muteco"]["why"].startswith("no answer for 120 s: 2 times from ")
    assert P.ignored(M, "text", root, T0 + DAY) == ["scanbad"], "the other kind of call is not touched"
    assert [l["what"] for l in log(root)] == ["failed", "excluded"]
    assert log(root)[1] == {**log(root)[1], "model": M, "provider": "muteco", "kind": "image", "where": "reader reader"}


def test_an_answer_between_two_failures_makes_them_passing_outages(root):
    P.failed(M, "MuteCo", "image", "no answer for 120 s", root=root, now=T0)
    P.served(M, "MuteCo", "image", root=root, now=T0 + 60)
    assert P.failed(M, "MuteCo", "image", "no answer for 120 s", root=root, now=T0 + 120) is False
    assert P.ignored(M, "image", root, T0 + 120) == []


def test_failures_more_than_a_week_apart_are_two_episodes(root):
    P.failed(M, "MuteCo", "image", "an empty reply", root=root, now=T0)
    assert P.failed(M, "MuteCo", "image", "an empty reply", root=root, now=T0 + 8 * DAY) is False


def test_a_learned_exclusion_ends_after_two_weeks_and_is_learned_again_by_two_failures(root):
    P.failed(M, "MuteCo", "image", "an empty reply", root=root, now=T0)
    P.failed(M, "MuteCo", "image", "an empty reply", root=root, now=T0 + 1)
    assert P.ignored(M, "image", root, T0 + 13 * DAY) == ["muteco"]
    assert P.ignored(M, "image", root, T0 + 15 * DAY) == []
    assert P.failed(M, "MuteCo", "image", "an empty reply", root=root, now=T0 + 15 * DAY) is False
    assert P.failed(M, "MuteCo", "image", "an empty reply", root=root, now=T0 + 15 * DAY + 5) is True


def test_nothing_is_learned_that_would_leave_the_model_no_provider_known_to_serve(tmp_path):
    """No scan, and no other provider has answered: the one that fails is the only one known."""
    (tmp_path / "config").mkdir()
    for i in range(3):
        assert P.failed("lab/unscanned", "OnlyCo", "text", "an empty reply", root=tmp_path, now=T0 + i) is False
    assert P.ignored("lab/unscanned", "text", tmp_path, T0 + 9) == []
    P.served("lab/unscanned", "OtherCo", "text", root=tmp_path, now=T0 + 10)
    assert P.failed("lab/unscanned", "OnlyCo", "text", "an empty reply", root=tmp_path, now=T0 + 11) is True


def test_the_last_provider_that_passed_is_not_learned_away(root):
    """fineco is the only provider known to serve text: its failures are kept, and exclude it only once another serves."""
    for i in range(3):
        assert P.failed(M, "FineCo", "text", "a reply ended mid-thought", root=root, now=T0 + i) is False
    assert P.ignored(M, "text", root, T0 + 9) == ["scanbad"]


def test_a_provider_put_back_stays_in_use_until_a_later_scan_or_two_new_failures(root):
    assert P.restore(M, "scanbad", "text", who="gear", root=root, now=T0) is True
    assert P.ignored(M, "text", root, T0 + 1) == [], "a scan's exclusion, put back"
    assert P.restore(M, "scanbad", "text", who="gear", root=root, now=T0 + 2) is False, "it is not left out"
    later = {"scanned": P._day(T0 + 3 * DAY), "probes": ["T1"], "providers": {"scanbad": {"text": {"verdict": "excluded", "why": "runaway 6 of 9"}},
                                                                               "fineco": {"text": {"verdict": "passed"}, "image": {"verdict": "passed"}}}}
    P.write_scan({M: later}, root)
    assert P.ignored(M, "text", root, T0 + 3 * DAY) == ["scanbad"], "a later scan excludes it again"
    P.failed(M, "MuteCo", "image", "an empty reply", root=root, now=T0)
    P.failed(M, "MuteCo", "image", "an empty reply", root=root, now=T0 + 1)
    assert P.restore(M, "MuteCo", "image", who="./stevinctl providers use-again", root=root, now=T0 + 2) is True
    assert P.ignored(M, "image", root, T0 + 3) == []
    assert P.failed(M, "MuteCo", "image", "an empty reply", root=root, now=T0 + 4) is False, "one new failure is not two"
    assert log(root)[-2]["what"] == "used again" and log(root)[-2]["who"] == "./stevinctl providers use-again"


def test_an_answer_costs_no_write_once_it_is_known(root):
    P.served(M, "FineCo", "text", root=root, now=T0)
    stamp = P.local_file(root).stat().st_mtime_ns
    for i in range(5):
        P.served(M, "FineCo", "text", root=root, now=T0 + i)
    assert P.local_file(root).stat().st_mtime_ns == stamp and log(root) == []


def _fail_many(args):
    root, who = args
    for i in range(20):
        P.failed(M, who, "text", "an empty reply", root=root, now=T0 + i)
    return True


def test_processes_that_learn_at_once_lose_nothing(root):
    """Several page drivers write the one file: each read, change and write is one step under the lock."""
    with multiprocessing.get_context("spawn").Pool(4) as pool:
        assert all(pool.map(_fail_many, [(root, f"co{k}") for k in range(4)]))
    assert P.ignored(M, "text", root, T0 + 30) == ["co0", "co1", "co2", "co3", "scanbad"]
    assert json.loads(P.local_file(root).read_text())["format"] == 1


# -- the model client learns from its calls ----------------------------------------------------------------------------

async def _router(hosts):
    """OpenRouter with `hosts`, {provider: "good" | "empty"}, routing to the first one not ignored."""
    bodies = []

    async def completions(req):
        body = await req.json()
        bodies.append(body)
        ignored = {str(x).lower() for x in (body.get("provider") or {}).get("ignore") or []}
        host = next(h for h in hosts if h.lower() not in ignored)
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        content = "the answer" if hosts[host] == "good" else None
        for chunk in ({"model": M, "provider": host, "choices": [{"delta": {"content": content}, "finish_reason": "stop"}]},
                      {"model": M, "choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 20 if content else 0, "cost": 0.001}}):
            await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
        await resp.write(b"data: [DONE]\n\n")
        return resp

    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    return srv, bodies


async def test_the_client_leaves_out_from_its_third_call_a_provider_that_failed_two(monkeypatch, root):
    monkeypatch.setattr(P, "ROOT", root)
    srv, bodies = await _router({"EmptyCo": "empty", "FineCo": "good"})
    try:
        logs = []
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": M}, {}, Ledger(), name="genius", log=logs.append)
        ask = [{"role": "user", "content": "x"}]
        for _ in range(3):
            assert (await llm.chat(ask, tag="genius"))["content"] == "the answer"
        first = [(b.get("provider") or {}).get("ignore") for b in bodies]
        assert first == [["scanbad"], ["EmptyCo", "scanbad"], ["scanbad"], ["EmptyCo", "emptyco", "scanbad"], ["emptyco", "scanbad"]], first
        assert any("EmptyCo is left out of lab/open-27b's calls with text from now on" in l for l in logs), logs
        assert P.excluded(M, "text", root)["emptyco"]["why"].startswith("an empty reply: 2 times")
        assert P.ignored(M, "image", root) == []
    finally:
        await srv.close()


# -- soft evidence -------------------------------------------------------------------------------------------------------

def test_a_reply_in_a_bad_tail_of_its_task_takes_a_little_trust_and_an_ordinary_one_adds_less(root):
    """Compared within the model and the task: a prover's reasoning is long and repetitive beside a reader's."""
    def seen(provider, task, **kw):
        P.observed(M, provider, "text", task, root=root, now=T0, **{"repeats": 2, "ratio": 0.42, "tokens": 900, **kw})
    for i in range(10):
        seen("FineCo", "genius", tokens=800 + 10 * i)
        seen("OtherCo", "genius", tokens=820 + 10 * i)
    P.flush_observed(T0)
    assert P.trust(M, "otherco", "text", root, T0) == 0.5, "a task says nothing before twenty of its replies are kept"
    was = P.trust(M, "fineco", "text", root, T0)
    seen("OtherCo", "genius", repeats=31, ratio=0.11, tokens=40000)          # all three tails
    seen("FineCo", "genius")
    seen("FineCo", "prover", repeats=40, ratio=0.1, tokens=90000)            # another task: nothing kept to compare with
    P.flush_observed(T0)
    assert P.trust(M, "otherco", "text", root, T0) == pytest.approx(0.5 - 0.03)
    assert P.trust(M, "fineco", "text", root, T0) == pytest.approx(was + 0.002)
    assert P.ignored(M, "text", root, T0) == ["scanbad"], "soft evidence never leaves a provider out"
    assert P.trust(M, "otherco", "text", root, T0 + 14 * DAY) == pytest.approx(0.5 - 0.015), "what was lost comes back with time"
    assert [l["provider"] for l in log(root) if l["what"] == "trust"] == ["otherco"]


# -- the gear's routes -------------------------------------------------------------------------------------------------

async def test_the_gear_reads_who_is_used_and_left_out_and_has_one_probed_again(aiohttp_client, monkeypatch, root, tmp_path):
    import asyncio
    from agents import provider_scan
    from server.app import make_app
    from server.config import provider_probes
    monkeypatch.setattr(P, "ROOT", root)
    asked = []

    async def passes(model, provider, kind, n, *, root, who, say):
        """A probe run every asking of which is answered."""
        asked.append((model, provider, kind, n, who))
        for _ in range(n):
            came = P.probed(model, provider, kind, "answered", n, root=root, who=who)
        return came
    monkeypatch.setattr(provider_scan, "ask_probe", passes)
    P.failed(M, "MuteCo", "image", "no answer for 120 s", root=root)
    P.failed(M, "MuteCo", "image", "no answer for 120 s", root=root)
    app = make_app(pages_root=tmp_path / "pages")
    app["config_root"] = tmp_path
    (tmp_path / "config").mkdir(exist_ok=True)
    client = await aiohttp_client(app)
    d = await (await client.get("/api/providers")).json()
    (m,) = d["models"]
    assert d["probes"] is True and d["cap"] == 32000
    assert m["model"] == M and m["scanned"] == "2027-01-01"
    assert [u["provider"] for u in m["kinds"]["text"]["used"]] == ["fineco"]
    assert m["kinds"]["text"]["excluded"] == [{"provider": "scanbad", "why": "runaway 5 of 9", "source": "scan", "since": "2027-01-01"}]
    (out,) = m["kinds"]["image"]["excluded"]
    assert out["provider"] == "muteco" and out["source"] == "learned" and out["until"] > out["since"] and out["why"].startswith("no answer")
    for bad in ({}, {"model": M, "provider": "muteco"}, {"model": M, "provider": "muteco", "kind": "audio"}, {"model": "no id", "provider": "x", "kind": "text"}):
        assert (await client.put("/api/providers", json=bad)).status == 400, bad
    assert (await client.put("/api/providers", json={"model": M, "provider": "fineco", "kind": "text"})).status == 409, "it is not left out"
    # probe again: the provider's whole probe is asked beside the request; passed, it is used again
    P.write_scan({M: {**P.load(root)[M], "scanned": "2026-01-01"}}, root)          # a scan of the past: coming back holds since it
    r = await client.put("/api/providers", json={"model": M, "provider": "ScanBad", "kind": "text"})
    assert r.status == 200
    for _ in range(50):
        if asked and P.ignored(M, "text", root) == []:
            break
        await asyncio.sleep(0.02)
    assert asked[0][:3] == (M, "ScanBad", "text") and asked[0][4] == "gear" and asked[0][3] == len(provider_scan.probe_plan(M, "scanbad", "text", root))
    m = (await (await client.get("/api/providers")).json())["models"][0]
    assert m["kinds"]["text"]["excluded"] == [] and sorted(u["provider"] for u in m["kinds"]["text"]["used"]) == ["fineco", "scanbad"]
    assert log(root)[-1] == {**log(root)[-1], "what": "probe passed", "who": "gear", "provider": "scanbad", "kind": "text"}
    assert P.ignored(M, "image", root) == ["muteco"], "the other kind is not touched"
    # a probe that failed leaves the provider out for the reason it had, and the row says the probe
    for _ in range(2):
        P.probed(M, "muteco", "image", "silent", 9, root=root)
    (out,) = (await (await client.get("/api/providers")).json())["models"][0]["kinds"]["image"]["excluded"]
    assert {**out["probed"], "at": ""} == {"at": "", "asked": 2, "failed": 2, "why": "silent 2 of 2"} and len(out["probed"]["at"]) == 16
    assert out["source"] == "learned"
    # the hourly probes, off and on
    assert (await (await client.put("/api/providers", json={"probes": False})).json())["probes"] is False and provider_probes(tmp_path) is False
    assert (await (await client.put("/api/providers", json={"probes": True})).json())["probes"] is True
