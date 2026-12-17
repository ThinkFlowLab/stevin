"""The Python files hosted/'s scripts call (scripts/README.md: no Python inside a shell script): a zone's file, the
zone check's readers, a developer's settings."""
import importlib.util
import io
import json
from pathlib import Path

import pytest

from server.config import main as config_main

ROOT = Path(__file__).resolve().parent.parent


def load(path: str):
    spec = importlib.util.spec_from_file_location(Path(path).stem, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ZONE = ('[zone]\nname = "Zone A"\nhost = "stevin.zone.example"\nmodel_url = "http://192.0.2.9:8000/v1"\nmodel = "qwen"\n'
        'model_key_file = "/root/key"\nweb_proxy = "http://192.0.2.10:3128"\ngithub_token_file = "/root/gh"\n')


def test_a_zones_file_as_the_provisioning_reads_it(tmp_path, capsys):
    zone = load("hosted/zone.py")
    f = tmp_path / "zone.toml"
    f.write_text(ZONE)
    assert zone.main(["vars", str(f)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert "Z_NAME='Zone A'" in out and "Z_TLS=internal" in out and "Z_LEANSEARCH_INDEX_URL=''" in out
    assert zone.main(["web-proxy", str(f)]) == 0 and capsys.readouterr().out == "http://192.0.2.10:3128\n"
    f.write_text(ZONE.replace('host = "stevin.zone.example"\n', ""))
    with pytest.raises(SystemExit, match="lacks host"):
        zone.main(["vars", str(f)])
    f.write_text(ZONE + 'tls = "acme"\n')
    with pytest.raises(SystemExit, match="tls must be"):
        zone.main(["vars", str(f)])
    assert zone.main(["host", "http://192.0.2.9:8000/v1"]) == 0 and capsys.readouterr().out == "192.0.2.9\n"


def test_the_zones_model_is_among_those_its_server_offers(monkeypatch, capsys):
    zone = load("hosted/zone.py")
    answer = json.dumps({"data": [{"id": "qwen"}, {"id": "llama"}]})
    monkeypatch.setattr("sys.stdin", io.StringIO(answer))
    assert zone.main(["has-model", "qwen"]) == 0 and capsys.readouterr().out == "models: qwen, llama\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(answer))
    assert zone.main(["has-model", "gpt"]) == 1
    assert zone.wheel_url({"urls": [{"filename": "n.tar.gz", "url": "u1"},
                                    {"filename": "n-cp312-manylinux_2_28_x86_64.whl", "url": "u2"}]}) == "u2"
    assert zone.wheel_url({"urls": [{"filename": "n.tar.gz", "url": "u1"}]}) == "u1"


def test_the_running_proxy_s_default_model_service_read_from_its_environment(tmp_path):
    zc = load("hosted/zone_check.py")
    keys = tmp_path / "zone.key"
    keys.write_text("k\n")
    ups = tmp_path / "upstreams.json"

    def environ(default, controlled):
        ups.write_text(json.dumps({"default": default, "upstreams": {
            default: {"url": "http://192.0.2.9:8000/v1", "key_file": str(keys), "kind": "vllm", "controlled": controlled}}}))
        f = tmp_path / "environ"
        f.write_bytes(b"PATH=/usr/bin\0UPSTREAMS_FILE=" + str(ups).encode() + b"\0")
        return str(f)
    assert zc.proxy_zone(str(ROOT / "proxy" / "upstreams.py"), environ("zone", True))
    assert not zc.proxy_zone(str(ROOT / "proxy" / "upstreams.py"), environ("zone", False))
    assert not zc.proxy_zone(str(ROOT / "proxy" / "upstreams.py"), environ("openrouter", True))


def test_the_egress_log_names_only_known_hosts_and_short_queries(tmp_path):
    zc = load("hosted/zone_check.py")
    (tmp_path / "config").mkdir()
    (tmp_path / "logs").mkdir()
    (tmp_path / "config" / "egress.toml").write_text('[services.arxiv]\nhosts = ["export.arxiv.org", ".arxiv.org"]\n')
    (tmp_path / "config" / "consent.toml").write_text('[papers]\ndomains = ["example.org"]\n')
    log = [{"url": "https://export.arxiv.org/api"}, {"url": "https://www.arxiv.org/abs/1"}, {"url": "https://example.org/p"},
           {"url": "https://any.example.com/", "service": "web"}, {"kind": "search", "asked": "short"}]
    (tmp_path / "logs" / "egress.jsonl").write_text("".join(json.dumps(r) + "\n" for r in log) + "not json\n")
    assert zc.egress_log(tmp_path) == ["hosts ok 5", "queries ok 5"]
    with (tmp_path / "logs" / "egress.jsonl").open("a") as f:
        f.write(json.dumps({"url": "https://evil.example/x"}) + "\n" + json.dumps({"kind": "search", "asked": "x" * 301}) + "\n")
    assert zc.egress_log(tmp_path) == ["hosts FAIL evil.example 7", f"queries FAIL {'x' * 60} 7"]


def test_an_account_outside_a_zone_fails_the_zone_s_checks(monkeypatch, tmp_path):
    """The account check on this repository's own configuration, which is no zone's: every line says FAIL."""
    zc = load("hosted/zone_check.py")
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("CONSENT_FILE", str(tmp_path / "consent.toml"))
    monkeypatch.setattr("server.consent.zone", lambda *a, **k: {})
    lines = zc.account("http://192.0.2.10:3128")
    assert [x.split()[0] for x in lines] == ["upstream", "agents", "egress", "locked"]
    assert lines[0].startswith("upstream FAIL") and lines[3] == "locked FAIL no zone file read"


def test_a_developer_s_settings_refuse_a_push_to_main(tmp_path):
    ds = load("hosted/developer_settings.py")
    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"model": "x", "permissions": {"deny": ["Bash(git push -f*)"]}}))
    assert len(ds.add_rules(f)) == len(ds.RULES) - 1
    s = json.loads(f.read_text())
    assert s["model"] == "x" and set(s["permissions"]["deny"]) == set(ds.RULES)
    assert ds.add_rules(f) == []
    assert ds.add_rules(tmp_path / "new.json") == ds.RULES


def test_a_lean_projects_git_packages(tmp_path, capsys):
    (tmp_path / "lake-manifest.json").write_text(json.dumps({"packages": [
        {"type": "git", "name": "mathlib", "url": "https://github.com/leanprover-community/mathlib4", "rev": "m1"},
        {"type": "path", "name": "local", "dir": "x"}]}))
    assert config_main(["lake-packages", str(tmp_path)]) == 0
    assert capsys.readouterr().out == ".lake/packages mathlib https://github.com/leanprover-community/mathlib4 m1\n"
    assert config_main(["lake-packages", str(tmp_path / "none")]) == 1
