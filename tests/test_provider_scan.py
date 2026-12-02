"""The provider scan and the list it writes (fast; a local aiohttp server stands in for the metering proxy and
OpenRouter behind it): agents/serving.py, agents/provider_scan.py, server/providers.py, and the model client leaving
the listed providers out."""

import argparse
import asyncio
import json
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from agents import provider_scan as PS
from agents import serving
from agents.ledger import Ledger
from agents.llm import LLM
from server import providers

M = "lab/open-27b"
LOOP = "We need HasDerivAt.prod for the product of the two components here.\n" * 60


# -- what happened to one reply --------------------------------------------------------------------------------------

def test_a_reply_is_named_by_what_it_holds_and_how_it_ended():
    c = serving.classify
    assert c(answer="the answer", called=False, reasoning="", finish="stop")[0] == "answered"
    assert c(answer="", called=True, reasoning="thought", finish="tool_calls")[0] == "answered"
    assert c(answer="", called=False, reasoning="", finish=None, why="silent 120 s") == ("silent", "silent 120 s")
    assert c(answer="", called=False, reasoning=LOOP, finish=None, why=serving.runaway(LOOP))[0] == "runaway"
    assert c(answer="", called=False, reasoning="thought", finish="length") == ("runaway", "finish length")
    assert c(answer="", called=False, reasoning="First the left side.", finish="stop")[0] == "cut"
    assert c(answer="  ", called=False, reasoning="", finish="stop")[0] == "empty"
    assert c(answer="", called=False, reasoning="", finish=None, why="HTTP 404: No endpoints found")[0] == "unreachable"


def test_a_loop_is_seen_by_its_repeats_by_its_compression_or_by_its_length():
    assert serving.runaway(LOOP).startswith("repeats 60x")
    assert serving.runaway("".join(f"so {i} is not it, try {i + 1}. " for i in range(8000))) == "compression"
    assert serving.runaway("A short honest thought about the sum of the first n squares.") is None


def test_an_image_s_transcription_is_read_or_not_whatever_its_spacing():
    expect = ["\\sum", "k^2", "n(n+1)(2n+1)", "6"]
    assert serving.reads("$$\\sum_{k=1}^{n} k^{2} \\;=\\; \\frac{n(n+1)(2n+1)}{6}$$", expect)
    assert serving.reads("\\[ \\sum_{k = 1}^n k^2 = \\frac{n (n + 1) (2 n + 1)}{6} \\]", expect)
    assert serving.classify(answer="I do not see an image. Please provide it.", called=False, reasoning="", finish="stop",
                            expect=expect)[0] == "unread"


def test_a_provider_is_excluded_by_a_failure_that_repeats_and_passes_by_its_answers():
    assert PS.verdict(["answered"] * 9)["verdict"] == "passed"
    assert PS.verdict(["answered"] * 8 + ["runaway"])["verdict"] == "passed", "one failure may be a passing outage"
    v = PS.verdict(["answered"] * 5 + ["runaway", "cut", "runaway"])
    assert v == {"asked": 8, "answered": 5, "failed": 3, "verdict": "excluded", "why": "runaway 2, cut 1 of 8"}
    assert PS.verdict(["unreachable"] * 6) == {"asked": 0, "answered": 0, "failed": 0, "verdict": "unmeasured", "unreachable": 6}
    assert PS.verdict(["answered", "answered"])["verdict"] == "unmeasured"
    assert PS.verdict(["answered"] * 22 + ["cut"] * 2)["verdict"] == "passed", "two failures in 24 are under a tenth"
    assert PS.verdict(["answered"] * 21 + ["cut"] * 3)["verdict"] == "excluded"
    easy = ["answered"] * 30
    assert PS.verdict(["answered"] * 21 + ["cut"] * 3, easy) == {"asked": 54, "answered": 51, "failed": 3, "verdict": "excluded",
                                                                  "why": "cut 3 of 54"}, "easy questions do not make it pass"
    assert PS.verdict([], ["answered"] * 6)["verdict"] == "passed"


# -- the list ----------------------------------------------------------------------------------------------------------

def _scan(**provs):
    import time
    return {"scanned": time.strftime("%Y-%m-%d"), "probes": ["T1"], "providers": provs}


def test_the_list_is_the_tracked_result_with_this_installation_s_scans_over_it(tmp_path):
    (tmp_path / "config").mkdir()
    providers.shipped_file(tmp_path).write_text(json.dumps({"format": 1, "models": {
        M: _scan(slowco={"text": {"verdict": "excluded", "why": "runaway 5 of 9"}, "image": {"verdict": "passed"}}),
        "lab/other": _scan(oddco={"image": {"verdict": "excluded", "why": "silent 3 of 3"}})}}))
    assert providers.ignored(M, "text", tmp_path) == ["slowco"] and providers.ignored(M, "image", tmp_path) == []
    assert providers.ignored("lab/unknown", "text", tmp_path) == []
    providers.write_scan({M: _scan(slowco={"text": {"verdict": "passed"}}, newco={"text": {"verdict": "excluded", "why": "cut 2 of 9"}})}, tmp_path)
    assert providers.ignored(M, "text", tmp_path) == ["newco"], "a model scanned here is read from here"
    assert providers.ignored("lab/other", "image", tmp_path) == ["oddco"], "a model not scanned here keeps the tracked result"
    assert providers.excluded(M, "text", tmp_path)["newco"]["why"] == "cut 2 of 9"


def test_a_file_that_cannot_be_read_leaves_nothing_out(tmp_path):
    (tmp_path / "config").mkdir()
    providers.shipped_file(tmp_path).write_text("{ not json")
    assert providers.ignored(M, "text", tmp_path) == []


def test_the_repository_ships_a_list_that_reads():
    known = providers.load(Path(__file__).resolve().parent.parent)
    for model, scan in known.items():
        assert scan.get("scanned") and scan.get("providers"), model
        for slug, entry in scan["providers"].items():
            assert slug == providers.slug(slug), slug
            for kind in providers.KINDS:
                if kind in entry:
                    assert entry[kind]["verdict"] in ("passed", "excluded", "unmeasured"), (model, slug)
                    assert entry[kind]["verdict"] != "excluded" or entry[kind].get("why"), "every exclusion has its reason"


# -- the client leaves the listed providers out ------------------------------------------------------------------------

async def _router(hosts):
    """OpenRouter with `hosts`: the first one not ignored answers; with all of them ignored it refuses, as it does."""
    bodies = []

    async def completions(req):
        body = await req.json()
        bodies.append(body)
        ignored = {str(x).lower() for x in (body.get("provider") or {}).get("ignore") or []}
        left = [h for h in hosts if h.lower() not in ignored]
        if not left:
            return web.json_response({"error": {"message": "All providers have been ignored.", "code": 404}}, status=404)
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        for chunk in ({"model": M, "provider": left[0], "choices": [{"delta": {"content": "the answer"}, "finish_reason": "stop"}]},
                      {"model": M, "choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 20, "cost": 0.001}}):
            await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
        await resp.write(b"data: [DONE]\n\n")
        return resp

    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    return srv, bodies


@pytest.fixture
def listed(tmp_path, monkeypatch):
    """A list in a directory of its own, read by the client in place of the checkout's."""
    (tmp_path / "config").mkdir()
    monkeypatch.setattr(providers, "ROOT", tmp_path)
    providers.write_scan({M: _scan(slowco={"text": {"verdict": "excluded", "why": "runaway 5 of 9"}},
                                   oddco={"image": {"verdict": "excluded", "why": "silent 3 of 3"}})}, tmp_path)
    return tmp_path


def _client(srv, logs=None, **cfg):
    return LLM({"url": f"http://127.0.0.1:{srv.port}", "model": M, **cfg}, {}, Ledger(), name="t",
               log=(logs.append if logs is not None else lambda _l: None))


ASK = [{"role": "user", "content": "x"}]


async def test_a_call_leaves_out_the_providers_listed_for_its_kind(listed):
    srv, bodies = await _router(["SlowCo", "OddCo", "FineCo"])
    try:
        llm = _client(srv)
        assert (await llm.chat(ASK, tag="genius"))["provider"] == "OddCo"
        assert (await llm.chat(ASK, image_png=b"\x89PNG", tag="reader"))["provider"] == "SlowCo"
        assert [b["provider"]["ignore"] for b in bodies] == [["slowco"], ["oddco"]]
        providers.write_scan({M: _scan(slowco={"text": {"verdict": "passed", "failed": 1}})}, listed)
        await llm.chat(ASK, tag="genius")
        assert "provider" not in bodies[2], "the list is read at every call: a new scan needs no restart"
    finally:
        await srv.close()


async def test_the_providers_that_passed_without_a_failure_are_asked_first_and_the_rest_stay_as_fallbacks(listed):
    """A provider that passed with a failure or two is not left out, and not asked first either."""
    clean, soso = {"verdict": "passed", "asked": 30, "failed": 0}, {"verdict": "passed", "asked": 30, "failed": 3}
    providers.write_scan({M: _scan(aco={"text": clean}, bco={"text": clean}, soso={"text": soso},
                                   slowco={"text": {"verdict": "excluded", "why": "x", "asked": 30, "failed": 12}},
                                   new={"text": {"verdict": "unmeasured", "asked": 0, "failed": 0}})}, listed)
    assert [p for p, _t in providers.ranked(M, "text", listed)] == ["aco", "bco", "soso", "new"], "the unmeasured behind the measured"
    srv, bodies = await _router(["SlowCo", "Soso", "ACo"])
    try:
        llm = _client(srv, provider={"sort": "throughput"})
        for q in ("one", "two", "three", "four", "one"):
            await llm.chat([{"role": "user", "content": q}], tag="genius")
        orders = [b["provider"]["order"] for b in bodies]
        assert all(sorted(o) == ["aco", "bco"] for o in orders) and {o[0] for o in orders} == {"aco", "bco"}, orders
        assert orders[0] == orders[4], "a conversation keeps its order, and so its provider and its cache"
        assert bodies[0]["provider"] == {"sort": "throughput", "ignore": ["slowco"], "order": orders[0]}
        await llm.chat(ASK, image_png=b"\x89PNG", tag="reader")
        assert "order" not in bodies[-1]["provider"], "nothing is known of the image calls: no order"
    finally:
        await srv.close()


def test_no_order_is_sent_when_every_known_provider_is_trusted_alike(tmp_path):
    (tmp_path / "config").mkdir()
    clean = {"verdict": "passed", "asked": 30, "failed": 0}
    providers.write_scan({M: _scan(aco={"text": clean}, bco={"text": clean})}, tmp_path)
    assert providers.preferred(M, "text", tmp_path) == [], "the call's own routing sort decides"
    assert providers.most_trusted(M, "text", ("ACo",), tmp_path) == "bco"
    assert providers.trust(M, "aco", "text", tmp_path) == pytest.approx(32 / 34, abs=0.01)
    assert providers.trust(M, "nobody", "text", tmp_path) == 0.5


async def test_a_list_that_leaves_no_provider_is_set_aside_for_the_call_and_said(listed):
    srv, bodies = await _router(["SlowCo"])
    try:
        logs = []
        r = await _client(srv, logs).chat(ASK, tag="genius")
        assert r["content"] == "the answer" and [(b.get("provider") or {}).get("ignore") for b in bodies] == [["slowco"], None]
        assert any("without slowco no provider" in l and "asked again with all of them" in l for l in logs), logs
    finally:
        await srv.close()


async def test_the_listed_providers_never_leave_out_every_allowed_host(listed):
    srv, bodies = await _router(["SlowCo"])
    try:
        await _client(srv, provider={"only": ["slowco"]}).chat(ASK, tag="genius")
        assert bodies[0]["provider"] == {"only": ["slowco"]}
    finally:
        await srv.close()


async def test_a_server_of_one_s_own_has_no_list(listed):
    srv, bodies = await _router(["local"])
    try:
        await _client(srv, controlled=True).chat(ASK, tag="genius")
        assert "provider" not in bodies[0]
    finally:
        await srv.close()


# -- the scan ----------------------------------------------------------------------------------------------------------

SERVES = {"fineco": {"text": "good", "image": "good"}, "loopco": {"text": "loop", "image": "good"},
          "muteco": {"text": "good", "image": "silent"}, "blindco": {"text": "good", "image": "blind"},
          "goneco": {"text": "gone", "image": "gone"}}


async def _proxy(serves=SERVES, hold_at: int | None = None):
    """The metering proxy with OpenRouter behind it: the model's endpoints listed, each call served by the provider it
    is pinned to as `serves` says; from call `hold_at` on, a spending hold (HTTP 423)."""
    bodies = []

    async def endpoints(req):
        return web.json_response({"data": {"endpoints": [
            {"tag": f"{slug}/fp8", "provider_name": slug.title(), "quantization": "fp8", "max_completion_tokens": 32000,
             "pricing": {"prompt": "0.0000003", "completion": "0.000002"}} for slug in serves]}})

    async def completions(req):
        body = await req.json()
        bodies.append(body)
        if hold_at is not None and len(bodies) > hold_at:
            return web.json_response({"error": "held", "hold": {"reason": "half the day's limit"}}, status=423)
        (slug,) = body["provider"]["only"]
        if serves[slug].get("picky") and body["provider"].get("require_parameters"):
            return web.json_response({"error": {"message": "No endpoints found that support the provided parameters."}}, status=404)
        assert body["provider"] == {"only": [slug], "allow_fallbacks": False,
                                    **({} if serves[slug].get("picky") else {"require_parameters": True})}
        image = isinstance(body["messages"][-1]["content"], list)
        how = serves[slug]["image" if image else "text"]
        if how == "gone":
            return web.json_response({"error": {"message": "No endpoints found matching your data policy."}}, status=404)
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)

        async def say(chunk):
            await resp.write(f"data: {json.dumps({'model': M, 'provider': slug.title(), **chunk})}\n\n".encode())
        try:
            if how == "good":
                answer = "$$\\sum_{k=1}^{n} k^2 = \\frac{n(n+1)(2n+1)}{6}$$" if image else "It is the primes times two plus one."
                await say({"choices": [{"delta": {"content": answer}, "finish_reason": "stop"}]})
            elif how == "blind":
                await say({"choices": [{"delta": {"content": "No image was provided."}, "finish_reason": "stop"}]})
            elif how == "loop":
                for _ in range(4):
                    await say({"choices": [{"delta": {"reasoning": LOOP}}]})
                    await asyncio.sleep(0.01)
            elif how == "silent":
                for _ in range(100):
                    await resp.write(b": OPENROUTER PROCESSING\n\n")
                    await asyncio.sleep(0.1)
            await say({"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 50, "cost": 0.0002}})
            await resp.write(b"data: [DONE]\n\n")
        except (ConnectionResetError, RuntimeError):
            pass
        return resp

    app = web.Application()
    async def catalogue(req):
        return web.json_response({"data": [{"id": M, "hugging_face_id": "lab/Open-27B"}, {"id": "maker/closed-1", "hugging_face_id": None}]})

    app.router.add_get("/agents/v1/models", catalogue)
    app.router.add_get("/agents/v1/models/{author}/{slug}/endpoints", endpoints)
    app.router.add_post("/agents/v1/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    return srv, bodies


@pytest.fixture
def installation(tmp_path, monkeypatch):
    """A checkout with its configuration and no page: the scan's own root."""
    (tmp_path / "config").mkdir()
    (tmp_path / "proxy").mkdir()
    (tmp_path / "proxy" / ".app-token").write_text("t")
    monkeypatch.setattr(PS, "IDLE_S", 0.4)
    monkeypatch.setattr(PS, "builtin_probes", lambda: {
        "T1": {"kind": "text", "messages": [{"role": "user", "content": "What rule?"}], "reasoning": {"effort": "low"}, "temperature": 0.4},
        "I1": {"kind": "image", "messages": [{"role": "user", "content": "Transcribe page 1."}], "image": str(PS.PROBES / "formula.png"),
               "reasoning": {"enabled": False}, "temperature": 0.0, "max_tokens": 2000,
               "expect": ["\\sum", "k^2", "n(n+1)(2n+1)", "6"]}})

    def configure(srv, upstream_url="https://openrouter.ai/api"):
        (tmp_path / "config" / "endpoints.toml").write_text(
            f'[proxy]\nurl = "http://127.0.0.1:{srv.port}"\napplication = "agents"\napp_token_file = "{tmp_path}/proxy/.app-token"\n'
            f'upstream = "main"\n[upstream.main]\nurl = "{upstream_url}"\n[agents.genius]\nmodel = "{M}"\n[models]\nquick = ["{M}"]\n')
        return tmp_path
    return configure


def _args(**over):
    base = {"model": None, "provider": None, "kind": None, "probes": None, "probe": None, "from_page": None, "tag": None, "image": None,
            "n": 3, "max_usd": 5.0, "report_only": False, "dry_run": False, "out": None}
    return argparse.Namespace(**{**base, **over})


async def _run(root, said, **over):
    scan = PS.Scan
    return await PS.scan(_args(out=str(root / "out"), **over), root, said.append), scan


async def test_the_scan_asks_every_provider_alone_and_writes_who_is_left_out_for_which_kind(installation, monkeypatch):
    srv, bodies = await _proxy()
    try:
        root, said = installation(srv), []
        monkeypatch.setattr(PS.Scan, "__init__", _quick_init(PS.Scan.__init__))
        code, _ = await _run(root, said)
        assert code == 0, said
        assert len(bodies) == 5 * 2 * 3, "five providers, two probes, three samples each"
        assert providers.ignored(M, "text", root) == ["loopco"]
        assert providers.ignored(M, "image", root) == ["blindco", "muteco"]
        scan = providers.load(root)[M]
        assert scan["providers"]["loopco"]["text"] == {"asked": 3, "answered": 0, "failed": 3, "verdict": "excluded", "why": "runaway 3 of 3"}
        assert scan["providers"]["muteco"]["image"]["why"] == "silent 3 of 3" and scan["providers"]["blindco"]["image"]["why"] == "unread 3 of 3"
        assert scan["providers"]["loopco"]["image"]["verdict"] == "passed", "a provider that fails one kind keeps the other"
        assert scan["providers"]["goneco"]["text"] == {"asked": 0, "answered": 0, "failed": 0, "verdict": "unmeasured", "unreachable": 3}
        assert scan["providers"]["fineco"] == {"name": "Fineco", "quant": "fp8",
                                               "text": {"asked": 3, "answered": 3, "failed": 0, "verdict": "passed"},
                                               "image": {"asked": 3, "answered": 3, "failed": 0, "verdict": "passed"}}
        # asked again, nothing is sent: every sample is in the results
        before = len(bodies)
        await _run(root, said)
        assert len(bodies) == before
    finally:
        await srv.close()


def _quick_init(init):
    def quick(self, *a, **kw):
        init(self, *a, **{**kw, "idle_s": 0.4})
    return quick


async def test_a_provider_that_does_not_take_every_parameter_is_asked_as_the_agents_ask(installation):
    srv, bodies = await _proxy({"pickyco": {"text": "good", "image": "good", "picky": True}, "fineco": SERVES["fineco"]})
    try:
        root, said = installation(srv), []
        code, _ = await _run(root, said, kind=["text"])
        assert code == 0 and providers.load(root)[M]["providers"]["pickyco"]["text"]["verdict"] == "passed", said
        assert len(bodies) == 3 * 2 + 3, "each of its three samples asked twice"
    finally:
        await srv.close()


async def test_a_dry_run_asks_for_the_providers_and_nothing_else(installation):
    srv, bodies = await _proxy()
    try:
        root, said = installation(srv), []
        code, _ = await _run(root, said, dry_run=True)
        assert code == 0 and not bodies and not providers.scan_file(root).exists() and not (root / "out").exists()
        assert "30 samples to ask" in said[0] and "of 5 providers of 1 models" in said[0], said
    finally:
        await srv.close()


async def test_report_only_and_a_page_s_own_call_change_nothing(installation, monkeypatch):
    srv, bodies = await _proxy()
    try:
        root, said = installation(srv), []
        monkeypatch.setattr(PS.Scan, "__init__", _quick_init(PS.Scan.__init__))
        code, _ = await _run(root, said, report_only=True, kind=["text"])
        assert code == 0 and len(bodies) == 15 and not providers.scan_file(root).exists()
        assert any("loopco" in l and "text: excluded" in l for l in "\n".join(said).splitlines()), said
        page = root / "server" / "pages" / "B"
        page.mkdir(parents=True)
        (page / "3.jsonl").write_text(json.dumps({"type": "told", "seq": 41, "prompt": "[system]\nYou plan.\n\n[user]\nplan it",
                                                  "prompts": [{"tag": "genius", "prompt": "[system]\nYou answer.\n\n[user]\nWhy [1] holds?"}]}) + "\n")
        bodies.clear()
        code, _ = await _run(root, said, from_page="B/3", tag="genius", provider=["fineco"], n=1)
        assert code == 0 and not providers.scan_file(root).exists()
        assert bodies[0]["messages"] == [{"role": "system", "content": "You answer."}, {"role": "user", "content": "Why [1] holds?"}]
    finally:
        await srv.close()


async def test_a_partial_scan_keeps_what_it_did_not_ask(installation, monkeypatch):
    srv, _bodies = await _proxy()
    try:
        root, said = installation(srv), []
        monkeypatch.setattr(PS.Scan, "__init__", _quick_init(PS.Scan.__init__))
        await _run(root, said)
        await PS.scan(_args(out=str(root / "out2"), kind=["text"], provider=["fineco"]), root, said.append)
        assert providers.ignored(M, "text", root) == ["loopco"] and providers.ignored(M, "image", root) == ["blindco", "muteco"]
    finally:
        await srv.close()


async def test_the_scan_stops_at_a_hold_and_writes_nothing(installation):
    srv, bodies = await _proxy(hold_at=4)
    try:
        root, said = installation(srv), []
        code, _ = await _run(root, said, kind=["text"])
        assert code == 1 and not providers.scan_file(root).exists()
        assert any("on hold" in l and "never releases a hold" in l for l in said), said
    finally:
        await srv.close()


async def test_the_scan_stops_at_its_own_ceiling(installation):
    srv, bodies = await _proxy()
    try:
        root, said = installation(srv), []
        code, _ = await _run(root, said, kind=["text"], provider=["fineco"], n=40, max_usd=0.001)
        assert code == 1 and len(bodies) < 40 and not providers.scan_file(root).exists()
        assert any("ceiling of $0.00" in l for l in said), said
    finally:
        await srv.close()


async def test_a_model_service_without_providers_has_nothing_to_scan(installation):
    srv, bodies = await _proxy()
    try:
        root, said = installation(srv, upstream_url="http://127.0.0.1:8000/v1"), []
        code, _ = await _run(root, said)
        assert code == 0 and not bodies and "not OpenRouter" in said[0]
    finally:
        await srv.close()


# -- probes: a provider checked again ----------------------------------------------------------------------------------

def _excluded_scan(root, **more):
    """A scan of the day that left LoopCo and MuteCo out for text, and found FineCo and two more to serve it."""
    clean = {"verdict": "passed", "asked": 30, "answered": 30, "failed": 0}
    out = {"verdict": "excluded", "asked": 30, "answered": 18, "failed": 12, "why": "runaway 12 of 30"}
    providers.write_scan({M: _scan(fineco={"text": clean}, loopco={"text": out}, muteco={"text": {**out, "answered": 10, "failed": 20}}, **more)}, root)


async def test_a_provider_that_answers_every_asking_of_its_probe_is_used_again(installation):
    srv, bodies = await _proxy({"loopco": {"text": "good", "image": "good"}})
    try:
        root, said = installation(srv), []
        _excluded_scan(root)
        providers.keep_prompt(M, "LoopCo", "text", {"messages": [{"role": "user", "content": "the call it looped on"}], "reasoning": {"effort": "low"},
                                                    "temperature": 0.4}, root)
        plan = PS.probe_plan(M, "loopco", "text", root)
        assert [pid for pid, _p in plan] == ["its own call"] * 3 + ["T1"] * 3, "the call it was convicted on is asked first"
        assert await PS.ask_probe(M, "loopco", "text", 1, root=root, say=said.append) == "running"
        assert bodies[0]["messages"] == [{"role": "user", "content": "the call it looped on"}] and bodies[0]["max_tokens"] <= 32000
        assert bodies[0]["provider"]["only"] == ["loopco"] and providers.ignored(M, "text", root) == ["loopco", "muteco"]
        assert providers.view(root)["models"][0]["kinds"]["text"]["excluded"][0]["probe"] == {"asked": 1, "failed": 0}
        assert await PS.ask_probe(M, "loopco", "text", 9, root=root, say=said.append) == "passed"
        assert len(bodies) == 6 and providers.ignored(M, "text", root) == ["muteco"]
        assert providers.measured(M, "loopco", "text", root)[:2] == (6.0, 0.0), "its measurement is now this run"
        assert any("passed; it is used again" in l for l in said), said
    finally:
        await srv.close()


async def test_a_probe_ends_at_its_second_failure_and_the_provider_stays_out(installation, monkeypatch):
    srv, bodies = await _proxy({"loopco": {"text": "loop", "image": "good"}})
    try:
        root, said = installation(srv), []
        _excluded_scan(root)
        assert await PS.ask_probe(M, "loopco", "text", 3, root=root, say=said.append) == "failed"
        assert len(bodies) == 2 and providers.ignored(M, "text", root) == ["loopco", "muteco"]
        assert providers.probe_state(M, "loopco", "text", root) == {}, "the run is over"
        assert PS.next_probe({M}, root) == (M, "muteco", "text"), "one that just failed a probe waits a week"
    finally:
        await srv.close()


def test_what_is_probed_next(tmp_path):
    (tmp_path / "config").mkdir()
    _excluded_scan(tmp_path)
    assert PS.next_probe({M}, tmp_path) == (M, "loopco", "text"), "one trusted provider is too few: the best of those left out"
    assert PS.next_probe({"another/model"}, tmp_path) is None, "only models with published weights are probed"
    clean = {"verdict": "passed", "asked": 30, "answered": 30, "failed": 0}
    _excluded_scan(tmp_path, twoco={"text": clean}, threeco={"text": clean})
    assert PS.next_probe({M}, tmp_path) is None, "three trusted providers are enough, and their measurement is of today"
    assert PS.next_probe({M}, tmp_path, now=__import__("time").time() + 31 * 86400)[1] in ("fineco", "threeco", "twoco"), "a month on, a trusted one is checked again"
    providers.probed(M, "muteco", "text", "answered", 6, root=tmp_path)
    assert PS.next_probe({M}, tmp_path) == (M, "muteco", "text"), "a run in progress goes on first"


def test_one_probe_an_hour_over_all_the_installation_s_processes(tmp_path):
    (tmp_path / "config").mkdir()
    assert providers.probe_due(tmp_path, now=1e9) is True
    assert providers.probe_due(tmp_path, now=1e9 + 3599) is False
    assert providers.probe_due(tmp_path, now=1e9 + 3601) is True


async def test_the_hourly_probe_asks_one_asking_and_none_when_the_gear_says_no(installation):
    srv, bodies = await _proxy({"loopco": {"text": "good", "image": "good"}})
    try:
        root, said = installation(srv), []
        _excluded_scan(root)
        from server.config import save_provider_probes
        save_provider_probes(False, root)
        assert await PS.hourly_probe(root, said.append) is None and not bodies
        save_provider_probes(True, root)
        assert await PS.hourly_probe(root, said.append) == "running" and len(bodies) == 1
        assert await PS.hourly_probe(root, said.append) is None and len(bodies) == 1, "one in an hour"
    finally:
        await srv.close()

