"""Invariant 6: a component's call goes outside only with consent; without it, it runs on a
machine the author controls or it is off, and says why (server/consent.py)."""

import json
from pathlib import Path

import pytest

from server import consent as cs

ROOT = Path(__file__).resolve().parent.parent

OWN = {"url": "http://127.0.0.1:8506/v1", "controlled": True, "machine": "the author's GPU server"}
OUT = {"url": "http://127.0.0.1:8402/agents/v1", "controlled": False, "machine": "openrouter.ai"}
NONE = {c: False for c in cs.COMPONENTS}
ALL = {c: True for c in cs.COMPONENTS}


@pytest.mark.parametrize("cands, consent, up, want", [
    ([OUT], ALL, None, "OUT"),
    ([OUT], NONE, None, None),                         # not allowed outside, nothing local: no reason, the gear named
    ([OUT, OWN], NONE, None, "OWN"),                   # without consent, the author's own machine
    ([OUT, OWN], ALL, None, "OUT"),                    # with it, the author's order: the table before its `local`
    ([OWN, OUT], ALL, None, "OWN"),                    # a local service may be preferred with consent too
    ([OUT, OWN], ALL, lambda e: e is OWN, "OWN"),      # the first that answers
    ([OWN], NONE, lambda e: False, "not answering"),
    ([], ALL, None, "nothing is configured"),
    ([{"url": "x"}], NONE, None, None),                # an endpoint that does not say is outside
])
def test_resolve(cands, consent, up, want):
    r = cs.resolve("speech", consent, cands, up)
    if want in ("OUT", "OWN"):
        assert r is (OUT if want == "OUT" else OWN)
    elif want is None:
        assert r == cs.Off("speech") and str(r).startswith("No locally hosted speech recognition")
    else:
        assert isinstance(r, cs.Off) and want in r.reason and str(r).startswith("Speech is off: ")


def test_off_reads_as_plain_words():
    assert str(cs.Off("experiments", "not allowed outside")) == "Experiments are off: not allowed outside"
    assert str(cs.Off("literature", "x")) == "Literature search is off: x"


def test_off_without_consent_says_where_the_gear_allows_it():
    assert str(cs.Off("models")) == (
        "No locally hosted AI models are available and no consent for external AI models was given. Change this in the "
        "Settings menu: Settings (the gear) → Services → Outside this computer → AI models.")
    refusable = [c for c in cs.COMPONENTS if "none" in cs.COMPONENTS[c]]
    assert refusable == ["models", "speech", "mathlib_search", "literature", "web_research", "experiments", "kernel"]
    for comp in refusable:                     # every component a call can be refused for names its own check-mark
        said = str(cs.Off(comp))
        assert said.startswith("No locally hosted ") and said.endswith(f"→ {cs.COMPONENTS[comp]['label']}.")
    assert all(f"→ {cs.COMPONENTS[c]['label']}." in str(cs.resolve(c, NONE, [OUT])) for c in refusable)


def test_the_gear_has_the_place_the_refusal_names():
    html = (ROOT / "client" / "index.html").read_text()
    assert 'data-tab="services">Services</button>' in html and "<h3>Outside this computer</h3>" in html


def test_a_missing_or_broken_file_consents_to_nothing(tmp_path):
    assert cs.load(tmp_path / "absent.toml") == NONE
    bad = tmp_path / "bad.toml"
    bad.write_text("[consent\nmodels = true")
    assert cs.load(bad) == NONE
    odd = tmp_path / "odd.toml"
    odd.write_text('[consent]\nmodels = "yes"\nspeech = true\n')
    assert cs.load(odd) == {**NONE, "speech": True}         # only `true` consents, and nothing the file does not name


def test_an_earlier_yes_to_web_search_is_none_to_web_research(tmp_path, monkeypatch, capsys):
    """Web research sends more than web search and downloads did, so the old check-mark does not count for it (R-166):
    it starts off, setup says so once, and only the mathematician's tick turns it on."""
    p = tmp_path / "consent.toml"
    p.write_text("[consent]\n" + "".join(f"{c} = true\n" for c in ("models", "literature", "web", "updates")))
    monkeypatch.setenv("CONSENT_FILE", str(p))
    assert cs.load()["web_research"] is False and cs.load()["literature"] is True
    for tier in (1, 2, 3):
        assert cs.TIERS[tier]["web_research"] is False
    said = cs.ask_new(2, ask=lambda q: "y", interactive=True)
    assert any(s.startswith("consent: Web research is off until you tick it") for s in said)
    assert cs.load()["web_research"] is False and "web =" not in p.read_text()
    assert not any("Web research" in s for s in cs.ask_new(2, ask=lambda q: "y", interactive=True))      # said once
    assert cs.main(["web_research", "on"]) == 0 and cs.load()["web_research"] is True


def test_a_zone_file_with_the_old_name_still_locks_it(tmp_path, monkeypatch):
    z = tmp_path / "zone.toml"
    z.write_text('[zone]\nname = "the zone"\nlocked_off = ["web"]\n')
    monkeypatch.setenv("STEVIN_ZONE", str(z))
    assert set(cs.zone()["locked"]) == {"web_research"}
    assert "no check-mark here turns it on" in str(cs.off("web_research")) and cs.refusal("web_research")["reason"] == "zone"
    n = cs.notice("web_research")
    assert n["locked"] is True and "the zone" in n["text"] and "settings" not in n["text"]


def test_the_settings_say_beside_web_research_what_can_go_wrong():
    row = next(r for r in cs.panel({}, NONE, egress={})["rows"] if r["component"] == "web_research")
    assert "can send your whole question" in row["warning"] and "cannot be taken back" in row["warning"]


def test_save_writes_atomically_and_logs_each_change(tmp_path):
    p, log = tmp_path / "consent.toml", tmp_path / "consent.jsonl"
    now = cs.save({"models": True, "speech": True}, path=p, log=log, who="gear")
    assert now == {**NONE, "models": True, "speech": True} and cs.load(p) == now
    cs.save({"speech": False}, path=p, log=log, who="gear")
    cs.save({"speech": False}, path=p, log=log, who="gear")       # no change, no line
    lines = [json.loads(l) for l in log.read_text().splitlines()]
    assert [l["changed"] for l in lines] == [{"models": True, "speech": True}, {"speech": False}]
    assert lines[-1]["consent"]["models"] is True and lines[-1]["who"] == "gear" and lines[-1]["ts"]


def test_a_watched_consent_holds_from_the_next_request(tmp_path):
    p = tmp_path / "consent.toml"
    w = cs.Watched(p)
    assert not w.allows("models")
    cs.save({"models": True}, path=p, log=tmp_path / "l")
    assert w.allows("models")
    p.write_text("[consent]\nmodels = false\n")
    import os
    os.utime(p, ns=(1, 1))                                         # a different mtime, whatever the clock's grain
    assert not w.allows("models")


CFG = {
    "agents": {"genius": {"url": "http://127.0.0.1:8402/agents/v1", "controlled": False, "machine": "openrouter.ai",
                          "local": {"url": "http://127.0.0.1:8501/v1", "controlled": True, "machine": "the author's GPU server"}},
               "critic": {"url": "http://127.0.0.1:8402/agents/v1", "controlled": False}},
    "speech": {"url": "http://127.0.0.1:8402/agents/v1", "controlled": False,
               "local": {"url": "http://127.0.0.1:8506/v1", "controlled": True}},
    "search": {"loogle": {"url": "http://127.0.0.1:8502", "controlled": True}, "zbmath": {"url": "http://127.0.0.1:8503", "controlled": True},
               "leansearch": {"url": "http://127.0.0.1:8504", "controlled": True}},
    "sandbox": {"url": "http://127.0.0.1:8610", "controlled": True},
    "kernel": {"url": "http://127.0.0.1:8505", "controlled": True, "fallback_url": "http://127.0.0.1:8600", "fallback_controlled": True},
}
EGRESS = {"services": {"arxiv": {"hosts": ["arxiv.org"], "controlled": False}, "zenodo": {"controlled": False, "component": "setup"},
                       "collector": {"controlled": False, "component": "telemetry"}}}


def test_candidates_per_component_in_the_authors_order():
    names = lambda comp, **k: [e["name"] for e in cs.candidates(CFG, comp, egress=EGRESS, **k)]
    assert names("models", role="genius") == ["agents.genius", "agents.genius.local"]
    assert names("models", role="verifier") == ["agents.critic"]                   # the role's fallback (server/config.FALLBACK)
    assert names("speech") == ["speech", "speech.local"]
    assert names("mathlib_search") == ["search.loogle", "search.leansearch"]
    assert names("literature") == ["search.zbmath", "egress.arxiv"]               # zenodo is a setup download, not a consent
    assert names("literature", service="arxiv") == ["egress.arxiv"]
    assert names("experiments") == ["sandbox"] and names("kernel") == ["kernel", "kernel.fallback"]
    assert names("telemetry") == ["egress.collector"]


def test_every_endpoint_must_say_whether_the_author_controls_it():
    assert cs.unstated(CFG, EGRESS) == []
    cfg = {**CFG, "sandbox": {"url": "http://127.0.0.1:8610"}, "kernel": {"url": "u", "controlled": True, "fallback_url": "f"}}
    assert cs.unstated(cfg, {"services": {"crossref": {}}}) == ["egress.crossref", "kernel.fallback_controlled", "sandbox"]


def test_the_panel_rows_say_where_each_goes_and_where_it_runs_without_consent():
    rows = {r["component"]: r for r in cs.outside(CFG, {**NONE, "speech": True}, EGRESS)}
    assert list(rows) == list(cs.COMPONENTS)
    assert rows["speech"]["consented"] and rows["speech"]["outside"] == ["speech"] and rows["speech"]["own"] == ["speech.local"]
    assert rows["experiments"]["outside"] == [] and rows["experiments"]["own"] == ["sandbox"]
    assert rows["models"]["outside"] == ["openrouter.ai"] and rows["models"]["own"] == ["the author's GPU server"]


# ---- the choices that go through the rule ----

def test_a_role_without_consent_takes_its_local_table_or_says_why():
    genius = CFG["agents"]["genius"]
    assert cs.model_table(genius, ALL)["url"] == genius["url"]
    assert cs.model_table(genius, NONE)["url"] == genius["local"]["url"]          # the author's own model server
    with pytest.raises(cs.NotAllowed, match="No locally hosted AI models are available"):
        cs.model_table(CFG["agents"]["critic"], NONE)


def test_speech_without_consent_goes_to_the_authors_own_whisper():
    assert cs.speech_table(CFG["speech"], ALL)["url"] == CFG["speech"]["url"]
    assert cs.speech_table(CFG["speech"], NONE)["url"] == "http://127.0.0.1:8506/v1"
    off = cs.speech_table({"url": "x", "controlled": False}, NONE)
    assert isinstance(off, cs.Off) and str(off).startswith("No locally hosted speech recognition")


def test_an_empty_local_speech_table_is_no_whisper():
    # config/endpoints.toml may name no Whisper: `url = ""` must mean off, not a
    # candidate with no address
    cfg = {"url": "x", "controlled": False, "local": {"url": "", "model": "whisper-large-v3", "controlled": True}}
    off = cs.speech_table(cfg, NONE)
    assert isinstance(off, cs.Off) and "→ Outside this computer → Speech." in str(off)
    assert cs.speech_table(cfg, ALL)["url"] == "x"


def test_the_kernels_consent_allows_in_order():
    cfg = {"kernel": {"url": "http://box", "controlled": False, "fallback_url": "http://laptop", "fallback_controlled": True}}
    assert cs.allowed_urls(cfg, "kernel", ALL) == ["http://box", "http://laptop"]
    assert cs.allowed_urls(cfg, "kernel", NONE) == ["http://laptop"]
    assert cs.allowed_urls({"kernel": {"url": "http://box", "controlled": False}}, "kernel", NONE) == []


async def test_a_kernel_or_sandbox_that_is_off_says_so_and_sends_nothing():
    from agents.kernel_client import KernelClient
    from sandbox.client import SandboxClient
    with pytest.raises(cs.NotAllowed, match="No locally hosted Lean kernel"):
        await KernelClient("").compile("theorem t : True := trivial")
    r = await SandboxClient("").run("print(1)")
    assert r["exit"] is None and r["error"].startswith("No locally hosted sandbox for experiments")


async def test_a_search_service_outside_without_consent_answers_with_the_reason(tmp_path, monkeypatch):
    from search import client
    import importlib
    importlib.reload(client)                                    # conftest stubs `config`; this test wants the real one
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "endpoints.toml").write_text('[search.loogle]\nurl = "https://loogle.example"\ncontrolled = false\n')
    monkeypatch.setattr(client, "ROOT", tmp_path)
    p = tmp_path / "c.toml"
    p.write_text("[consent]\nmathlib_search = false\n")
    monkeypatch.setenv("CONSENT_FILE", str(p))
    r = await client.loogle("Nat.succ", expect_rev=None)
    assert r["error"].startswith("No locally hosted Mathlib search")


def test_what_is_off_names_the_verbs_it_greys():
    assert cs.off_states(CFG, ALL) == {} and cs.off_states({}, NONE) == {}           # nothing configured is not consent's to say
    cfg = {**CFG, "agents": {"genius": {"url": "u", "controlled": False}}, "sandbox": {"url": "s", "controlled": False}}
    off = cs.off_states(cfg, NONE)
    assert set(off) == {"models", "experiments"} and off["models"].startswith("No locally hosted AI models")    # speech: the author's Whisper
    v = cs.verbs_off(off)
    assert v["prove"].startswith("No locally hosted AI models") and v["test examples"].startswith("No locally hosted AI models")
    assert cs.verbs_off({"kernel": "Kernel checks are off: x"}) == {"prove": "Kernel checks are off: x"}


async def test_the_panel_route_reads_and_changes_the_consent(aiohttp_client, tmp_path, monkeypatch):
    from server.app import make_app
    p = tmp_path / "consent.toml"
    monkeypatch.setenv("CONSENT_FILE", str(p))
    client = await aiohttp_client(make_app(pages_root=tmp_path, recogniser={}))
    d = await (await client.get("/api/consent")).json()
    assert [r["component"] for r in d["rows"]] == list(cs.COMPONENTS) and not any(r["consented"] for r in d["rows"])
    d = await (await client.put("/api/consent", json={"speech": True})).json()
    assert {r["component"]: r["consented"] for r in d["rows"]}["speech"] is True and cs.load(p)["speech"]
    assert (await client.put("/api/consent", json={"speech": "yes"})).status == 400
    assert (await client.put("/api/consent", json={"everything": True})).status == 400
    assert (await client.put("/api/consent", json={})).status == 400
    assert [json.loads(l)["who"] for l in p.with_suffix(".jsonl").read_text().splitlines()] == ["gear"]


# ---- the told record names where a job's calls went ----

async def test_a_jobs_told_record_names_each_destination_and_the_consent():
    from agents.told import Counting, Told, Via
    from server.store import CONSENT_COMPONENTS, validate
    assert set(CONSENT_COMPONENTS) == set(cs.COMPONENTS) | set(cs.RENAMED)      # recorded logs name a component by its older name

    class Model:
        machine, controlled = "openrouter.ai (cloud, via proxy)", False

        async def chat(self, messages, **kw):
            return {"content": "x", "cost": 0.001}

    class Kernel:
        url = "http://127.0.0.1:8505"

        async def certify(self, *a):
            return {"accepted": True}

    class Gate:
        def search(self, *a):
            return {}

    told = Told(consent="2026-10-06T09:06:53")
    m = Counting(Model(), told)
    await m.chat([{"role": "user", "content": "hi"}]); await m.chat([{"role": "user", "content": "again"}])
    k = Via(Kernel(), told, "kernel", "the author's server", True)
    assert (await k.certify("A", "s", ["t"]))["accepted"] and k.url == "http://127.0.0.1:8505"
    Via(Gate(), told, "literature", "the egress gateway: arxiv", False).search("arxiv", "q")
    ev = told.event()
    assert ev["consent"] == "2026-10-06T09:06:53"
    assert ev["where"] == [{"to": "openrouter.ai (cloud, via proxy)", "component": "models", "controlled": False, "calls": 2},
                           {"to": "the author's server", "component": "kernel", "controlled": True, "calls": 1},
                           {"to": "the egress gateway: arxiv", "component": "literature", "controlled": False, "calls": 1}]
    full = {"type": "told", "id": "td-1", "claimId": "c1", "author": "driver", "lane": "formal", "verb": "prove", "agent": "Formaliser",
            "status": "proved", "seconds": 1.0, **ev}
    assert validate(full) is None
    assert "where" in validate({**full, "where": [{"to": "x", "component": "elsewhere", "controlled": False, "calls": 1}]})


class _Answer:
    def __init__(self, body):
        self.body = body

    async def json(self, content_type=None):
        return self.body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Session:
    """aiohttp.ClientSession for the search client: every GET answers with no hits and the pinned revision."""
    asked: list = []

    def __init__(self, *a, **kw):
        pass

    def get(self, url, params=None):
        _Session.asked.append(url)
        return _Answer({"hits": [], "mathlibRev": "r1"})

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


async def test_a_jobs_told_record_names_the_search_services_it_asked(monkeypatch):
    """The search services' calls reach `told.where`: the record says a query left for them."""
    from agents.told import Told
    from search import client
    from server.store import validate
    monkeypatch.setattr(client.aiohttp, "ClientSession", _Session)
    own = {"url": "http://127.0.0.1:8088", "controlled": True, "machine": "this machine"}
    rented = {"url": "http://10.1.2.3:8089", "controlled": False}           # a server the user does not own, no `machine`
    told = Told()
    token = client.WENT.set(told.went)
    try:
        await client.loogle("_ + _", expect_rev="r1", cfg=own)
        await client.loogle("_ * _", expect_rev="r1", cfg=own)
        await client.leansearch("mean value theorem", expect_rev="r1", cfg={**own, "url": "http://127.0.0.1:8090"})
        await client.zbmath(ti="Feuerbach", cfg=rented)
        await client.zbmath_record("1234.56789", cfg=rented)
        # nothing goes, nothing is named: a service without consent, or none configured
        await client.loogle("_", expect_rev="r1", cfg={"off": "not allowed outside"})
        await client.zbmath(ti="x", cfg={})
    finally:
        client.WENT.reset(token)
    ev = told.event()
    assert ev["where"] == [{"to": "Loogle on this machine", "component": "mathlib_search", "controlled": True, "calls": 2},
                           {"to": "LeanSearch on this machine", "component": "mathlib_search", "controlled": True, "calls": 1},
                           {"to": "the zbMATH mirror on 10.1.2.3:8089", "component": "literature", "controlled": False, "calls": 2}]
    assert validate({"type": "told", "id": "td-1", "claimId": "c1", "author": "driver", "lane": "formal", "verb": "prove",
                     "agent": "Formaliser", "status": "proved", "seconds": 1.0, **ev}) is None
    # without a job (a script, a bench) nothing is recorded and nothing breaks
    assert (await client.loogle("_", expect_rev="r1", cfg=own))["hits"] == []


async def test_public_leansearch_is_named_as_the_egress_gateway(monkeypatch):
    from agents.told import Told
    from corpus import egress
    from search import client

    class Gate:
        def get(self, *a):
            return {"status": 200, "body": "[[]]"}
    monkeypatch.setattr(egress, "Egress", Gate)
    told = Told()
    token = client.WENT.set(told.went)
    try:
        await client.leansearch("the mean value theorem", expect_rev=None, cfg={"url": "x", "via": "egress"})
        await client.public_leansearch("$x^2$")           # nothing in it may leave: nothing goes
    finally:
        client.WENT.reset(token)
    assert told.event()["where"] == [{"to": "the egress gateway: leansearch", "component": "mathlib_search",
                                      "controlled": False, "calls": 1}]


async def test_each_job_counts_its_own_searches(monkeypatch):
    """begin_told sets the hook for the job's task; two jobs at once keep their own records, and end_told gives the
    caller's back (a job run inline in another's task)."""
    import asyncio
    from agents import driver
    from search import client
    monkeypatch.setattr(client.aiohttp, "ClientSession", _Session)
    own = {"url": "http://127.0.0.1:8088", "controlled": True, "machine": "this machine"}

    class Bus:
        async def state(self):
            return {"claims": [], "papers": []}

        async def append(self, ev):
            return ev

    base = {"bus": Bus(), "llm_for": lambda role: None, "budgets": {}, "log": lambda line: None}

    async def job(n):
        _, told = await driver.begin_told(base, {"id": f"c{n}"})
        for _ in range(n):
            await client.loogle("_", expect_rev="r1", cfg=own)
            await asyncio.sleep(0)
        return told
    a, b = await asyncio.gather(job(1), job(3))
    assert [w["calls"] for w in a.event()["where"]] == [1] and [w["calls"] for w in b.event()["where"]] == [3]

    outer_ctx, outer = await driver.begin_told(base, {"id": "c0", "short": "c0"})
    _, inner = await driver.begin_told(base, {"id": "c9", "short": "c9"})
    await client.loogle("_", expect_rev="r1", cfg=own)
    await driver.end_told(base, {"id": "c9", "short": "c9"}, inner, lane="formal", verb="node", status="done", seconds=0.1)
    await client.loogle("_", expect_rev="r1", cfg=own)
    assert inner.event()["where"][0]["calls"] == 1 and outer.event()["where"][0]["calls"] == 1


def test_the_tiers_are_defaults_and_the_command_sets_them(tmp_path, monkeypatch, capsys):
    p = tmp_path / "consent.toml"
    monkeypatch.setenv("CONSENT_FILE", str(p))
    assert cs.main(["tier", "2"]) == 0
    assert cs.load(p) == {**NONE, "models": True, "speech": True, "mathlib_search": True, "literature": True,
                          "updates": True}
    assert cs.main(["kernel", "on"]) == 0 and cs.load(p)["kernel"]
    assert cs.main(["tier", "3"]) == 0 and cs.load(p) == NONE
    assert cs.TIERS[1]["kernel"] and not cs.TIERS[1]["telemetry"]                 # telemetry is never on by default (R-97)
    assert not cs.TIERS[1]["updates"]                                             # a hosted account's person does not update
    assert cs.main(["tier", "4"]) == 2 and cs.main(["kernel", "maybe"]) == 2
    assert "off  Kernel checks" in capsys.readouterr().out


def test_a_save_that_changes_nothing_leaves_the_file_and_its_time_as_they_were(tmp_path):
    # setup run again saves the same consent: the file's time is the consent's stamp (`stamp`), and a services' check for
    # changed sources must not take it for a change
    import os
    p, log = tmp_path / "consent.toml", tmp_path / "consent.jsonl"
    cs.save({"models": True}, path=p, log=log, who="setup")
    os.utime(p, (1_000_000_000, 1_000_000_000))
    cs.save({"models": True}, path=p, log=log, who="setup")
    assert p.stat().st_mtime == 1_000_000_000
    cs.save({"models": False}, path=p, log=log, who="gear")
    assert p.stat().st_mtime > 1_000_000_000


def test_a_change_of_consent_restarts_no_service():
    # the services read consent at every use, so `./stevinctl start` must not restart them when only it changed
    text = (Path(__file__).resolve().parent.parent / "stevinctl").read_text()
    body = text[text.index("code_newer() {"):text.index("start_one() {")]
    assert "-not -name consent.toml" in body


def _code_newer(root: Path, name: str) -> str:
    """stevinctl's `code_newer NAME` run in `root`, as `./stevinctl start` runs it."""
    import subprocess
    text = (Path(__file__).resolve().parent.parent / "stevinctl").read_text()
    body = text[text.index("code_newer() {"):text.index("start_one() {")]
    return subprocess.run(["bash", "-c", body + f"\ncode_newer {name}"], cwd=root, capture_output=True, text=True).stdout.strip()


def test_the_proxy_is_restarted_after_its_model_service_or_key_changed(tmp_path):
    # the proxy reads the model services and their keys once, at its start: a change of either needs a new proxy
    import json
    import os
    for d in ("proxy", "config", ".run", "keys"):
        (tmp_path / d).mkdir()
    real = Path(__file__).resolve().parent.parent / "proxy/upstreams.py"   # it lists the key files for stevinctl
    files = {"proxy/broker.py": "", "proxy/upstreams.py": real.read_text(), "config/endpoints.toml": "", "config/endpoints.local.toml": "",
             "config/consent.toml": "", "keys/anthropic": "k"}
    for f, t in files.items():
        (tmp_path / f).write_text(t)
    (tmp_path / ".run/upstreams.json").write_text(json.dumps(
        {"default": "anthropic", "upstreams": {"anthropic": {"key_file": str(tmp_path / "keys/anthropic")}, "local": {"key_file": "-"}}}))
    pid = tmp_path / ".run/proxy.pid"
    pid.write_text("1")

    def older_than_pid(*names):
        for f in [*files, ".run/upstreams.json"]:
            os.utime(tmp_path / f, (1_000_000_000, 1_000_000_000))
        for f in names:
            os.utime(tmp_path / f, (3_000_000_000, 3_000_000_000))
        os.utime(pid, (2_000_000_000, 2_000_000_000))
    older_than_pid()
    assert _code_newer(tmp_path, "proxy") == ""
    for changed in ("config/endpoints.local.toml", "proxy/upstreams.py", "keys/anthropic"):
        older_than_pid(changed)
        assert _code_newer(tmp_path, "proxy").endswith(changed), changed
    older_than_pid("config/consent.toml")
    assert _code_newer(tmp_path, "proxy") == ""
