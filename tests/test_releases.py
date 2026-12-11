"""The check for updates (R-268): the consent "Check for updates", the gateway's service, the daily check, and the
notice's route (server/releases.py)."""

from __future__ import annotations

import io
import json
import tomllib
from email.message import Message
from pathlib import Path

from proxy import egress
from proxy.egress import Gateway, build_url
from server import consent, releases

ROOT = Path(__file__).resolve().parent.parent
REL = [{"tag_name": "2027.01-rc1", "prerelease": True, "draft": False, "html_url": "https://github.com/o/s/releases/tag/2027.01-rc1"},
       {"tag_name": "2026.12", "prerelease": False, "draft": False, "html_url": "https://github.com/o/s/releases/tag/2026.12"},
       {"tag_name": "2026.12-rc2", "prerelease": True, "draft": False, "html_url": "https://github.com/o/s/releases/tag/2026.12-rc2"},
       {"tag_name": "2027.02", "prerelease": False, "draft": True, "html_url": "https://github.com/o/s/releases/tag/2027.02"},
       {"tag_name": "nightly", "prerelease": True, "draft": False, "html_url": "https://example.org/"}]


def test_the_newest_release_after_the_installation_s_follows_update_s_rule():
    assert releases.newest("2026.12rc1", REL) == {"tag": "2027.01-rc1", "url": REL[0]["html_url"]}   # a candidate's: candidates
    assert releases.newest("2026.12rc2", REL)["tag"] == "2027.01-rc1"
    assert releases.newest("2026.11", REL) == {"tag": "2026.12", "url": REL[1]["html_url"]}         # a release's: releases only
    assert releases.newest("2026.12", REL) is None                                                   # a draft is not out
    assert releases.newest("0.1.dev", REL) is None
    odd = [{"tag_name": "2026.12", "html_url": "https://elsewhere.example/x"}]
    assert releases.newest("2026.11", odd) == {"tag": "2026.12", "url": None}                       # a link only to GitHub


def test_a_check_is_due_daily_and_an_hour_after_a_failure():
    assert releases.due({}, 1000.0)
    assert not releases.due({"at": 10, "releases": []}, 10 + releases.DAY_S - 1) and releases.due({"at": 10}, 10 + releases.DAY_S)
    assert not releases.due({"at": 10, "error": "x"}, 10 + 3599) and releases.due({"at": 10, "error": "x"}, 10 + 3600)


class FakeEgress:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def paper(self, service, ident, what):
        self.asked.append((service, ident, what))
        return self.answers.pop(0)


def test_an_answer_is_kept_trimmed_and_a_failure_as_its_reason():
    ok = releases.ask(FakeEgress({"status": 200, "body": json.dumps([{**REL[1], "body": "notes", "author": {}}]).encode()}), "o/s", 5.0)
    assert ok == {"at": 5.0, "releases": [{"tag_name": "2026.12", "draft": False, "prerelease": False, "html_url": REL[1]["html_url"]}]}
    assert releases.ask(FakeEgress({"status": 403, "error": "consent: Check for updates may not leave"}), "o/s", 5.0)["error"].startswith("consent")
    assert releases.ask(FakeEgress({"status": 200, "body": b"<html>"}), "o/s", 5.0)["error"] == "the answer was not JSON"
    assert releases.ask(FakeEgress({"status": 200, "body": b"{}"}), "o/s", 5.0)["error"] == "the answer was not a list of releases"


def own_consent(tmp_path, monkeypatch, **on):
    f = tmp_path / "consent.toml"
    f.write_text("[consent]\n" + "".join(f"{k} = {str(v).lower()}\n" for k, v in on.items()))
    monkeypatch.setenv("CONSENT_FILE", str(f))
    return f


def an_app(tmp_path, egress_=None, cfg=None, version="2026.12rc1"):
    """A test app whose installation is at `version`, its releases on o/s."""
    from server.app import make_app
    root = tmp_path / "root"
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
    (root / "config" / "indexes.toml").write_text('repo = "o/s"\n')
    app = make_app(pages_root=tmp_path / "pages")
    app["run_dir"], app["release_egress"], app["wsl"], app["git_root"] = tmp_path / "run", egress_, False, root
    app["config"] = {} if cfg is None else cfg     # never the config of the checkout the tests run in
    return app


def test_the_daily_check_asks_only_with_consent_not_hosted_and_when_due(tmp_path, monkeypatch):
    from server.app import check_releases
    eg = FakeEgress(*[{"status": 200, "body": json.dumps(REL).encode()}] * 3)
    app = an_app(tmp_path, eg)
    own_consent(tmp_path, monkeypatch, updates=False)
    check_releases(app, now=100.0)
    assert eg.asked == [] and not (tmp_path / "run" / releases.STATE).exists()
    own_consent(tmp_path, monkeypatch, updates=True)
    check_releases(app, now=100.0)
    assert eg.asked == [("releases", "o/s", "releases")]
    check_releases(app, now=100.0 + releases.DAY_S - 1)                     # not again the same day, nor after a restart
    assert len(eg.asked) == 1 and releases.read_state(tmp_path / "run")["releases"][0]["tag_name"] == "2027.01-rc1"
    hosted = an_app(tmp_path / "h", FakeEgress(), cfg={"instance": {"public_origin": "https://stevin.example.org"}})
    check_releases(hosted, now=10 * releases.DAY_S)
    assert hosted["release_egress"].asked == []


async def test_the_notice_names_the_release_and_the_command_until_it_is_dismissed(aiohttp_client, tmp_path, monkeypatch):
    own_consent(tmp_path, monkeypatch, updates=True)
    app = an_app(tmp_path)
    client = await aiohttp_client(app)
    assert await (await client.get("/api/release")).json() == {}                        # nothing checked yet
    releases.write_state(tmp_path / "run", {"at": 1.0, "releases": REL})
    d = await (await client.get("/api/release")).json()
    assert d == {"tag": "2027.01-rc1", "url": REL[0]["html_url"], "seen": False, "own": "2026.12-rc1",
                 "dir": str(tmp_path / "root"), "wsl": False}
    assert (await client.post("/api/release", json={"tag": "2026.12"})).status == 409       # not the one shown
    d = await (await client.post("/api/release", json={"tag": "2027.01-rc1"})).json()
    assert d["seen"] is True and (await (await client.get("/api/release")).json())["seen"] is True
    own_consent(tmp_path, monkeypatch, updates=False)
    assert await (await client.get("/api/release")).json() == {}                        # withdrawn: no notice at once


async def test_a_hosted_account_has_no_notice(aiohttp_client, tmp_path, monkeypatch):
    own_consent(tmp_path, monkeypatch, updates=True)
    releases.write_state(tmp_path / "run", {"at": 1.0, "releases": REL})
    client = await aiohttp_client(an_app(tmp_path, cfg={"instance": {"public_origin": "https://stevin.example.org"}}))
    assert await (await client.get("/api/release")).json() == {}


def test_the_notice_s_folder_is_written_as_typed():
    home = Path.home()
    d = releases.notice(Path("/nonexistent"), "2026.11", home / "stevin", True)
    assert d == {}                                                                       # nothing known
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        releases.write_state(Path(t), {"at": 1.0, "releases": REL})
        assert releases.notice(Path(t), "2026.11", home / "stevin", True)["dir"] == "~/stevin"
        assert releases.notice(Path(t), "2026.11", Path("/opt/stevin"), False)["dir"] == "/opt/stevin"


def test_check_for_updates_is_a_component_on_in_a_basic_install_only():
    assert consent.COMPONENTS["updates"]["label"] == "Check for updates"
    assert "GitHub" in consent.COMPONENTS["updates"]["sends"] and "nothing of yours" in consent.COMPONENTS["updates"]["sends"]
    assert consent.TIERS[2]["updates"] is True and consent.TIERS[1]["updates"] is False and consent.TIERS[3]["updates"] is False
    from hosted import instance
    assert "updates" in instance.ZONE_LOCKED                                              # a zone's server is its operator's


def test_setup_asks_for_a_component_newer_than_the_consent_file(tmp_path, monkeypatch, capsys):
    f = own_consent(tmp_path, monkeypatch, models=True, speech=True, mathlib_search=True, literature=True, web=True,
                    experiments=False, kernel=False, telemetry=False)                    # written by an earlier release
    assert consent.unnamed() == ["updates"]
    said = consent.ask_new(interactive=False)                                            # no terminal: nobody chose
    assert "not chosen yet" in said[0] and "Check for updates" in said[0] and consent.unnamed() == ["updates"]
    asked = []
    said = consent.ask_new(ask=lambda q: asked.append(q) or "", interactive=True)        # Enter is the yes, after it was shown
    assert asked == ["Turn Check for updates on (change it any time in the gear)? [Y/n] "]
    assert "GitHub" in capsys.readouterr().out and said == ["consent: Check for updates on"]
    assert consent.load()["updates"] is True and consent.load()["models"] is True and consent.unnamed() == []
    assert consent.ask_new(ask=lambda q: 1 / 0, interactive=True) == []                  # asked once
    f.write_text("[consent]\nmodels = true\n")
    consent.ask_new(ask=lambda q: "n", interactive=True)
    assert consent.load()["updates"] is False and consent.load()["kernel"] is False       # a no; and a tier's off is written off
    assert consent.unnamed() == []


class Reply(io.BytesIO):
    status = 200

    def __init__(self, body):
        super().__init__(body)
        self.headers = Message()
        self.headers["Content-Type"] = "application/json; charset=utf-8"


def test_the_gateway_asks_github_s_releases_only_with_the_consent(tmp_path, monkeypatch):
    cfg = tomllib.loads((ROOT / "config" / "egress.toml").read_text())
    url, why = build_url(cfg, "releases", "releases", ident="ThinkFlowLab/stevin")
    assert why is None and url == "https://api.github.com/repos/ThinkFlowLab/stevin/releases?per_page=10"
    assert build_url(cfg, "releases", "releases", ident="../../user")[0] is None
    assert cfg["services"]["releases"]["component"] == "updates" and cfg["services"]["releases"]["controlled"] is False
    monkeypatch.setattr(egress, "ROOT", tmp_path)
    sent = []

    class Opener:
        def open(self, req, timeout=None):
            sent.append(req.full_url)
            return Reply(b"[]")
    f = own_consent(tmp_path, monkeypatch, updates=False)
    gw = Gateway({**cfg, "gateway": {**cfg["gateway"], "log": "egress.jsonl", "cache": "cache"}}, "t", opener=Opener())
    status, _, body = gw.fetch("releases", "releases", url, "ThinkFlowLab/stevin")
    assert status == 403 and "Check for updates may not leave" in json.loads(body)["error"] and sent == []
    f.write_text("[consent]\nupdates = true\n")
    import os
    os.utime(f, ns=(1, 1))                                          # another change in the same second: read again
    assert gw.fetch("releases", "releases", url, "ThinkFlowLab/stevin")[0] == 200 and sent == [url]


def test_the_gear_shows_where_the_check_goes():
    from server.config import load_config
    rows = {r["component"]: r for r in consent.outside(load_config(), consent.TIERS[2], consent.egress_config())}
    assert rows["updates"]["label"] == "Check for updates" and rows["updates"]["outside"] == ["GitHub"]
    assert rows["updates"]["consented"] is True
