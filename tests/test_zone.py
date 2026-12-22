"""Stevin in a restricted network zone: the registry's [zone] and what it writes for
an account (the zone's model on every agent, the egress gateway's proxy, LeanSearch on the machine), the firewall's way
out, the zone's lock that no consent lifts, Caddy on the zone's server with the zone's TLS, the proxy's upstream read
from the configuration, and the scripts that put it together."""

import importlib.util
import json
import subprocess
import tomllib
from pathlib import Path

import pytest

from server import consent as cs
from server.config import egress_proxy, load_config, upstream
from server.store import MODEL_ID

ROOT = Path(__file__).resolve().parent.parent


def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "hosted" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


inst, front = module("instance"), module("front")

ZONE = {"name": "the green zone", "model_url": "http://10.0.0.5:8000/v1", "model": "zone-model", "web_proxy": "http://127.0.0.1:3128"}
REG = {"worker": {"wg_address": "127.0.0.1", "public_origin": "https://stevin.zone.example", "mathlib_project": "/srv/stevin/mathlib-v4.35.0"},
       "zone": ZONE, "users": {"ann": {"offset": 0, "author": "Ann"}, "bo": {"offset": 1000}}}


def account_config(tmp_path, reg=REG, user="bo"):
    (tmp_path / "config").mkdir(exist_ok=True)
    (tmp_path / "config" / "endpoints.toml").write_text((ROOT / "config" / "endpoints.toml").read_text())
    (tmp_path / "config" / "endpoints.local.toml").write_text(inst.local(reg, user, home=tmp_path / "home"))
    return load_config(tmp_path)


def test_an_account_in_a_zone_calls_the_zones_model_only(tmp_path):
    cfg = account_config(tmp_path)
    u = upstream(cfg)
    assert u["name"] == "zone" and u["url"] == "http://10.0.0.5:8000/v1" and not u["openrouter"] and u["controlled"]
    assert u["key_file"].endswith("/.apikeys/zone")
    roles = {r: t for r, t in cfg["agents"].items() if isinstance(t, dict) and t.get("url")}
    assert set(roles) == set(inst.ZONE_ROLES)                 # every agent's table that makes calls, no more, no fewer
    for r, t in roles.items():
        assert t["model"] == "zone-model" and t["controlled"] is True and t["vision"] is False and t["machine"] == "the green zone", r
        assert t["url"] == "http://127.0.0.1:9402/agents/v1"    # through the account's own metering proxy
    assert cfg["models"]["quick"] == ["zone-model"] and MODEL_ID.match("zone-model")
    assert egress_proxy(cfg) == "http://127.0.0.1:3128"
    assert cfg["search"]["leansearch"]["url"] == "http://127.0.0.1:8090" and cfg["search"]["leansearch"]["controlled"] is True
    assert "via" not in cfg["search"]["leansearch"]            # never the public LeanSearch through the gateway
    assert cfg["server"]["host"] == ["127.0.0.1"]              # Caddy on the same machine; no tunnel address
    # every model call's table is allowed without consent: on a machine the zone controls
    from server.config import role_config
    for r in roles:
        assert cs.model_table(role_config(cfg["agents"], r), {c: False for c in cs.COMPONENTS})["model"] == "zone-model"
    # the prover's table, a model alone over the Formaliser's: the zone's model at the zone's endpoint, whatever is shipped
    prover = role_config(cfg["agents"], "prover")
    assert (prover["model"], prover["url"], prover["controlled"]) == ("zone-model", "http://127.0.0.1:9402/agents/v1", True)


def test_outside_a_zone_nothing_changes(tmp_path):
    reg = {k: v for k, v in REG.items() if k != "zone"} | {"worker": {**REG["worker"], "wg_address": "192.0.2.2"}}
    cfg = account_config(tmp_path, reg=reg)
    u = upstream(cfg)
    assert u["name"] == "openrouter" and u["openrouter"] and not u["controlled"] and u["key_file"].endswith("/.apikeys/openrouter_ai")
    assert egress_proxy(cfg) == "" and cfg["server"]["host"] == ["127.0.0.1", "192.0.2.2"]
    assert cfg["search"]["leansearch"]["via"] == "egress"


def test_the_registrys_zone_is_checked():
    assert inst.check(REG) == []
    assert any("model_url" in b for b in inst.check({**REG, "zone": {**ZONE, "model_url": ""}}))
    assert any("locked_off" in b for b in inst.check({**REG, "zone": {**ZONE, "locked_off": ["everything"]}}))
    assert any("wg_address" in b for b in inst.check({k: v for k, v in REG.items() if k != "zone"} | {"worker": {**REG["worker"], "wg_address": ""}}))


def test_the_zone_roles_are_the_agents_tables_that_make_calls():
    base = tomllib.loads((ROOT / "config" / "endpoints.toml").read_text())
    assert set(inst.ZONE_ROLES) == {r for r, t in base["agents"].items() if isinstance(t, dict) and t.get("url")}


def test_the_zones_firewall_refuses_nothing_on_the_way_out_but_other_accounts_ports():
    """The company's firewall stops what leaves the intranet; the server's own refuses nothing on the way out but other
    accounts' ports: refusing the intranet itself (ping, curl, the PyPI mirror) would stop nothing more, cntlm on the
    loopback being open to every account anyway."""
    uids = {"ann": 1001, "bo": 1002, "cntlm": 120, "caddy": 130}
    text = inst.nft(REG, uid=uids.__getitem__)
    assert "tcp dport 443 accept" in text and "wg0" not in text
    out = text[text.index("chain output"):]
    assert "policy accept" in out and "ct state new reject" not in out and "daddr" not in out
    # Caddy reaches the users' servers (8765, 9765) and nothing else of theirs, before the rules that reset the rest
    door = 'oif "lo" tcp dport { 8765, 9765 } meta skuid 130 accept'
    assert door in out and out.index(door) < out.index("reject with tcp reset")
    assert "meta skuid != { 0, 1002 } reject with tcp reset" in out           # an account's ports, as before
    # outside a zone: the tunnel, and the same way out
    plain = inst.nft({k: v for k, v in REG.items() if k != "zone"} | {"worker": {**REG["worker"], "wg_address": "192.0.2.2"}},
                     uid=uids.__getitem__)
    assert 'iifname "wg0"' in plain and "ct state new reject" not in plain and "443" not in plain


def zone_file(tmp_path, monkeypatch, text=None):
    p = tmp_path / "zone.toml"
    p.write_text(inst.zone_policy(REG) if text is None else text)
    monkeypatch.setenv("STEVIN_ZONE", str(p))
    return p


def test_a_zones_lock_is_never_lifted(tmp_path, monkeypatch):
    zone_file(tmp_path, monkeypatch)
    z = cs.zone()
    assert z["name"] == "the green zone" and set(z["locked"]) == set(inst.ZONE_LOCKED)
    assert "nothing may leave the green zone" in z["locked"]["models"]
    c = tmp_path / "consent.toml"
    c.write_text("[consent]\n" + "".join(f"{k} = true\n" for k in cs.COMPONENTS))       # written by hand, all on
    now = cs.load(c)
    # what may leave: search queries, downloads; MCP answers a program on this machine, inside the zone's network
    assert {k for k, v in now.items() if v} - {"mcp"} == {"literature", "web_research"}
    assert cs.save({k: True for k in cs.COMPONENTS}, path=c, who="gear") == now         # the gear cannot lift it either
    rows = {r["component"]: r for r in cs.panel({}, cs.load(c), egress={})["rows"]}
    assert rows["models"]["locked"] and rows["literature"]["locked"] is None


def test_without_a_zone_file_consent_is_as_before(tmp_path):
    c = tmp_path / "consent.toml"
    c.write_text("[consent]\nmodels = true\n")
    assert cs.zone() == {} and cs.load(c)["models"] is True


def test_a_zone_file_that_cannot_be_read_locks_everything(tmp_path, monkeypatch):
    zone_file(tmp_path, monkeypatch, text="[zone\nbroken")
    assert set(cs.zone()["locked"]) == set(cs.COMPONENTS)


async def test_the_gear_shows_the_lock_and_cannot_lift_it(aiohttp_client, tmp_path, monkeypatch):
    from server.app import make_app
    zone_file(tmp_path, monkeypatch)
    client = await aiohttp_client(make_app(pages_root=tmp_path, recogniser={}))
    d = await (await client.put("/api/consent", json={"models": True, "literature": True})).json()
    rows = {r["component"]: r for r in d["rows"]}
    assert rows["models"]["consented"] is False and rows["models"]["locked"].startswith("nothing may leave")
    assert rows["literature"]["consented"] is True


def test_the_front_on_a_zones_server_has_the_zones_tls():
    users = {"ann": {"token": "A" * 43, "port": 8765}}
    internal = front.caddyfile({"front": {"host": "stevin.zone.example", "worker": "127.0.0.1", "tls": "internal"}, "users": users})
    assert "\ttls internal" in internal and "skip_install_trust" in internal and "reverse_proxy 127.0.0.1:8765" in internal
    files = front.caddyfile({"front": {"host": "h", "worker": "127.0.0.1", "tls": "files", "tls_cert": "/etc/stevin/c.crt",
                                       "tls_key": "/etc/stevin/c.key"}, "users": users})
    assert "\ttls /etc/stevin/c.crt /etc/stevin/c.key" in files and "skip_install_trust" not in files
    assert front.check({"front": {"host": "h", "worker": "127.0.0.1", "tls": "files"}, "users": {}})
    assert front.check({"front": {"host": "h", "worker": "127.0.0.1", "tls": "acme"}, "users": {}})
    plain = front.caddyfile({"front": {"host": "h", "worker": "192.0.2.2"}, "users": users})
    assert "tls " not in plain and "skip_install_trust" not in plain


def test_the_proxys_upstream_is_read_from_the_configuration():
    assert upstream({"upstream": {"openrouter": {"url": "https://openrouter.ai/api/v1"}}})["openrouter"]
    with pytest.raises(ValueError):
        upstream({"proxy": {"upstream": "zone"}, "upstream": {"openrouter": {"url": "https://openrouter.ai/api/v1"}}})
    # ./stevinctl reads it the same way: the URL, the key file, and whether the weekly key budget applies
    out = subprocess.run(["bash", "-c", "source <(sed -n '/^upstream_info()/p' stevinctl); upstream_info"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout.split()
    assert out[0] == upstream(load_config())["url"] and out[2] in ("0", "1")


def test_only_the_egress_gateway_is_given_a_proxy():
    script = ("source <(sed -n '/^NO_PROXY_ENV=/p; /^svc_env()/,/^}/p' stevinctl); "
              "EGRESS_PROXY=http://127.0.0.1:3128; for s in egress server kernel sandbox proxy; do echo \"$s: $(svc_env $s)\"; done; "
              "EGRESS_PROXY=; echo \"plain: $(svc_env egress)\"")
    out = dict(line.split(": ", 1) for line in subprocess.run(["bash", "-c", script], cwd=ROOT, capture_output=True, text=True,
                                                              check=True).stdout.splitlines())
    assert "https_proxy=http://127.0.0.1:3128" in out["egress"] and "no_proxy=127.0.0.1,localhost" in out["egress"]
    for s in ("server", "kernel", "sandbox", "proxy"):
        assert out[s].startswith("env -u http_proxy -u https_proxy") and "=" not in out[s], s
    assert out["plain"] == ""                                  # no [egress] proxy: the gateway keeps what it had, as before


def test_a_vllm_model_id_is_a_model_id():
    for ok in ("deepseek/deepseek-v4.1-flash", "zone-model", "Qwen3-235B-A22B", "openai/gpt-6-astra"):
        assert MODEL_ID.match(ok), ok
    assert MODEL_ID.match("Qwen/Qwen3-235B-A22B")                # an uppercase organisation
    for bad in ("", "a b", 'x"y', "/models/x", "-x", "a/b/c"):
        assert not MODEL_ID.match(bad), bad


@pytest.mark.parametrize("script", ["provision-zone.sh", "zone-check.sh", "leansearch-bundle.sh", "caddy-install.sh",
                                    "provision-worker.sh", "provision-front.sh", "update.sh", "add-user.sh", "leansearch-worker.sh",
                                    "zone-test-curl.sh", "zone-test-git.sh", "zone-test-speed.sh",
                                    "lake-prefetch.sh", "provision-mathlib.sh"])
def test_the_scripts_parse(script):
    subprocess.run(["bash", "-n", str(ROOT / "hosted" / script)], check=True)


def test_leansearch_on_the_cpu_needs_a_downloaded_index():
    r = subprocess.run(["bash", str(ROOT / "hosted" / "leansearch-worker.sh"), "root", "--cpu", "--dry-run"], capture_output=True, text=True)
    assert r.returncode == 2 and "go together" in r.stdout


def test_the_example_zone_file_is_what_provision_zone_reads():
    z = tomllib.loads((ROOT / "hosted" / "zone.example.toml").read_text())["zone"]
    assert {"name", "host", "tls", "model_url", "model", "model_key_file", "web_proxy", "github_token_file",
            "leansearch_index_url"} <= set(z)
    reg = {**REG, "zone": {k: z[k] for k in ("name", "model_url", "model", "web_proxy")}}
    assert inst.check(reg) == []
    assert json.dumps(tomllib.loads(inst.zone_policy(reg))["zone"]["locked_off"]) == json.dumps(list(inst.ZONE_LOCKED))


@pytest.mark.parametrize("reply,want", [({"digest": "sha256:" + "ab" * 32}, "ab" * 32), ({"digest": None}, ""),
                                        ({"digest": "md5:" + "ab" * 16}, ""), ({}, "")])
def test_a_github_assets_digest_is_what_its_download_is_checked_against(reply, want):
    """leansearch-worker.sh --index-from <asset> without --sha256: the digest GitHub reports for the asset,
    asked with the asset's JSON type; none when GitHub reports none or another kind."""
    import http.server
    import threading
    seen = {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            seen["accept"], seen["auth"] = self.headers.get("Accept"), self.headers.get("Authorization")
            body = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        script = (f"REPO={ROOT}; source <(sed -n '/^github_digest()/,/^}}/p' hosted/leansearch-worker.sh); "
                  f"github_digest http://127.0.0.1:{srv.server_port}/repos/o/r/releases/assets/1 -H 'Authorization: Bearer t'")
        out = subprocess.run(["bash", "-c", script], cwd=ROOT, capture_output=True, text=True, check=True,
                             env={"PATH": "/usr/bin:/bin", "no_proxy": "*"}).stdout.strip()
    finally:
        srv.shutdown()
    assert out == want and seen == {"accept": "application/vnd.github+json", "auth": "Bearer t"}


def test_lake_prefetch_puts_every_package_at_its_commit_and_leaves_one_that_is(tmp_path):
    """hosted/lake-prefetch.sh: each git package of a Lake manifest fetched shallow at its exact commit, so
    that Lake, which skips a package already there, sends no request of its own; a package at its commit untouched, one
    left by an interrupted try fetched again. Local repositories over file:// stand in for GitHub."""
    def run(*a, cwd=None):
        return subprocess.run(a, cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()
    pkgs = []
    for name in ("mathlib", "batteries"):
        src = tmp_path / "src" / name
        src.mkdir(parents=True)
        run("git", "init", "-q", cwd=src)
        for i in range(3):                                  # three commits: the manifest's is the middle one
            (src / "f.lean").write_text(f"-- {name} {i}\n")
            run("git", "add", "f.lean", cwd=src)
            run("git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", f"c{i}", cwd=src)
            if i == 1:
                rev = run("git", "rev-parse", "HEAD", cwd=src)
        pkgs.append({"type": "git", "name": name, "url": f"file://{src}", "rev": rev, "inputRev": "main", "scope": "",
                     "subDir": None, "configFile": "lakefile.lean", "manifestFile": "lake-manifest.json", "inherited": False})
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "lake-manifest.json").write_text(json.dumps({"version": "1.1.0", "packagesDir": ".lake/packages", "packages": pkgs}))
    (proj / ".lake" / "packages" / "batteries").mkdir(parents=True)      # an interrupted try: a repository with no commit
    run("git", "init", "-q", cwd=proj / ".lake" / "packages" / "batteries")
    out = run("bash", str(ROOT / "hosted" / "lake-prefetch.sh"), str(proj))
    for p in pkgs:
        repo = proj / ".lake" / "packages" / p["name"]
        assert run("git", "rev-parse", "HEAD", cwd=repo) == p["rev"]
        assert run("git", "rev-parse", "--is-shallow-repository", cwd=repo) == "true"
        assert (repo / "f.lean").read_text() == f"-- {p['name']} 1\n"
    assert out.count("fetched") == 2
    again = run("bash", str(ROOT / "hosted" / "lake-prefetch.sh"), str(proj))
    assert again.count(": at ") == 2 and "fetched" not in again


def test_provision_mathlib_fetches_the_packages_as_an_account_that_cannot_read_the_checkout(tmp_path):
    """hosted/provision-mathlib.sh hands lake-prefetch.sh to the account lean on standard input, where the script has no
    path of its own. The block that does it is cut out of the script and run, with `runuser` running the command as
    the test's own account, in a directory from which no relative path leads to the checkout."""
    def run(*a, cwd):
        return subprocess.run(a, cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()
    src, proj, away = tmp_path / "src", tmp_path / "proj", tmp_path / "away"
    for d in (src, proj, away):
        d.mkdir()
    run("git", "init", "-q", cwd=src)
    run("git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c", "--allow-empty", cwd=src)
    rev = run("git", "rev-parse", "HEAD", cwd=src)
    (proj / "lake-manifest.json").write_text(json.dumps(
        {"packages": [{"type": "git", "name": "mathlib", "url": f"file://{src}", "rev": rev}]}))
    script = ('set -euo pipefail; runuser() { shift 3; "$@"; }; HERE="$1" DIR="$2"; '
              """block="$(sed -n '/^if \\[ -f "$DIR\\/lake-manifest.json" \\]; then/,/^fi/p' "$HERE/provision-mathlib.sh")"; """
              '[ -n "$block" ]; eval "$block"')
    r = subprocess.run(["bash", "-c", script, "sh", str(ROOT / "hosted"), str(proj)], cwd=away, capture_output=True, text=True,
                       env={"PATH": "/usr/bin:/bin", "GIT_CONFIG_GLOBAL": "/dev/null"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert run("git", "rev-parse", "HEAD", cwd=proj / ".lake" / "packages" / "mathlib") == rev


def test_the_shipped_mathlib_manifest_is_the_kernels():
    """hosted/mathlib-manifest-v<toolchain>.json is what provision-mathlib.sh gives Lake in place of `lake update`: it
    must be the manifest of the Mathlib the kernel's toolchain is built with."""
    version = (ROOT / "kernel" / "lean" / "lean-toolchain").read_text().strip().rsplit(":", 1)[-1]
    m = json.loads((ROOT / "hosted" / f"mathlib-manifest-{version}.json").read_text())
    mathlib = next(p for p in m["packages"] if p["name"] == "mathlib")
    assert mathlib["inputRev"] == version and len(mathlib["rev"]) == 40
    assert all(p["type"] == "git" and p["url"].startswith("https://github.com/") for p in m["packages"])


def test_a_lock_the_account_cannot_see_locks_everything(tmp_path, monkeypatch):
    """A lock file in a directory the account cannot read locks every component, with "could not be read" as the
    reason; a lock file known not to be there is no zone."""
    import os
    d = tmp_path / "root-only"
    d.mkdir()
    (d / "zone.toml").write_text(inst.zone_policy(REG))
    monkeypatch.setenv("STEVIN_ZONE", str(d / "zone.toml"))
    d.chmod(0o000)
    try:
        if os.geteuid() == 0:
            pytest.skip("root sees through the mode")
        z = cs.zone()
        assert set(z["locked"]) == set(cs.COMPONENTS) and "could not be read" in z["locked"]["models"]
    finally:
        d.chmod(0o755)
    monkeypatch.setenv("STEVIN_ZONE", str(tmp_path / "absent.toml"))
    assert cs.zone() == {}


def test_the_lock_lives_where_the_accounts_can_read_it():
    assert str(cs.ZONE_FILE) == "/etc/stevin-zone.toml" and cs.ZONE_FILE.parent == Path("/etc")
    script = (ROOT / "hosted" / "provision-zone.sh").read_text()
    assert "> /etc/stevin-zone.toml.new" in script and "chmod 0644 /etc/stevin-zone.toml.new" in script



@pytest.mark.parametrize("text", ['[zone]\nlocked_off = "models"\n', 'x = 1\n', '[zone]\nname = "z"\n', '[zone]\nlocked_off = []\n',
                                  '[zone]\nlocked_off = ["models", "everything"]\n', 'zone = "x"\n'])
def test_a_lock_of_any_other_shape_locks_everything(tmp_path, monkeypatch, text):
    """A string, a missing table, an empty list, an unknown name or `zone = "x"` neither locks nothing nor raises.
    Anything but a [zone] with a non-empty list of known components locks them all, in the workspace and in
    the proxy alike."""
    import importlib
    import sys
    f = tmp_path / "zone.toml"
    f.write_text(text)
    monkeypatch.setenv("STEVIN_ZONE", str(f))
    assert set(cs.zone()["locked"]) == set(cs.COMPONENTS)
    sys.modules.pop("proxy.broker", None)
    monkeypatch.setenv("UPSTREAM", "http://127.0.0.1:9/api")
    monkeypatch.setenv("API_TOKEN", "test-not-a-key")
    monkeypatch.setenv("STATE_PATH", str(tmp_path / "state.json"))
    broker = importlib.import_module("proxy.broker")
    try:
        assert broker.zone_locked() == broker.EVERY
    finally:
        sys.modules.pop("proxy.broker", None)


def test_the_environment_cannot_lift_the_machines_lock(tmp_path, monkeypatch):
    """STEVIN_ZONE=/nonexistent does not lift the lock for a process started with it. The machine's lock holds
    whatever the environment names; a file named there only adds."""
    import importlib
    import sys
    machine = tmp_path / "stevin-zone.toml"
    machine.write_text(inst.zone_policy(REG))
    monkeypatch.setattr(cs, "ZONE_FILE", machine)
    monkeypatch.setenv("STEVIN_ZONE", str(tmp_path / "nonexistent.toml"))
    assert set(cs.zone()["locked"]) == set(inst.ZONE_LOCKED)
    sys.modules.pop("proxy.broker", None)
    monkeypatch.setenv("UPSTREAM", "http://127.0.0.1:9/api")
    monkeypatch.setenv("API_TOKEN", "test-not-a-key")
    monkeypatch.setenv("STATE_PATH", str(tmp_path / "state.json"))
    broker = importlib.import_module("proxy.broker")
    try:
        broker.SYSTEM_ZONE = str(machine)
        assert broker.zone_locked() == frozenset(inst.ZONE_LOCKED)
    finally:
        sys.modules.pop("proxy.broker", None)


def test_the_registry_can_lock_more_never_less():
    """`locked_off = ["web_research"]` in the registry adds to the default lock, never replaces it."""
    reg = {**REG, "zone": {**ZONE, "locked_off": ["web_research"]}}
    locked = tomllib.loads(inst.zone_policy(reg))["zone"]["locked_off"]
    assert set(locked) == set(inst.ZONE_LOCKED) | {"web_research"}


def test_the_gateway_in_a_zone_names_nobody_and_fetches_no_arbitrary_page(tmp_path):
    """No request out carries a person's e-mail address in its User-Agent, and the `web` service fetches no https URL
    in a zone. A zone's [egress] gives a neutral User-Agent and takes `web` away."""
    spec = importlib.util.spec_from_file_location("egress", ROOT / "proxy" / "egress.py")
    egress = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(egress)
    base = egress.load_config()
    cfg = account_config(tmp_path)
    zoned = egress.with_local(base, cfg["egress"])
    assert zoned["gateway"]["user_agent"] == "stevin librarian" and "@" not in zoned["gateway"]["user_agent"]
    assert not {"web", "research", "theoremsearch"} & set(zoned["services"]) and {"arxiv", "crossref", "archive", "papers"} <= set(zoned["services"])
    assert "web" in base["services"] and egress.with_local(base, {}) == {**base, "gateway": base["gateway"], "services": base["services"]}


def test_secrets_never_go_on_curls_command_line():
    """The GitHub token and the model's key are never curl arguments, readable by every account in ps."""
    for script in ("leansearch-worker.sh", "provision-zone.sh"):
        text = (ROOT / "hosted" / script).read_text()
        assert '-H "Authorization: Bearer $(' not in text, script


def test_a_pages_numbers_carry_nothing_of_its_text(tmp_path, monkeypatch):
    """hosted/page-numbers.py: what a zone's page holds may not leave the zone, so its summary gives counts,
    seconds, tokens and the names of types and purposes only: no claim, no Lean, no reply, no error, no page name."""
    spec = importlib.util.spec_from_file_location("page_numbers", ROOT / "hosted" / "page-numbers.py")
    pn = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pn)
    secret = "Riemann zeta secret lemma theorem_x"
    monkeypatch.setattr(pn, "ROOT", tmp_path)
    log = tmp_path / "server" / "pages" / "Secretboard" / "7.jsonl"
    log.parent.mkdir(parents=True)
    events = [{"type": "claim", "ts": 1.0e12, "prose": secret, "status": secret},
              {"type": "search", "ts": 1.0e12 + 600000, "status": "stopped", "lean": f"theorem x : {secret}"},
              {"type": secret, "ts": 1.0e12 + 900000, "error": secret}]
    log.write_text("\n".join(json.dumps(e) for e in events) + "\n")
    rep = tmp_path / "logs" / "drivers" / "Secretboard-7-20261113-120000.json"
    rep.parent.mkdir(parents=True)
    rep.write_text(json.dumps({"claims": [{"prose": secret}], "ledger": {"by_tag": {
        "prover": {"calls": 4, "errors": 1, "tokens_out": 400, "seconds": {"total": 20.0}}, secret: {"calls": 1}}}}))
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert pn.main(["Secretboard", "7"]) == 0
    text = out.getvalue()
    assert "search.status=stopped" in text and "prover" in text and "20.0" in text
    for word in ("Riemann", "zeta", "secret", "lemma", "theorem", "Secretboard"):
        assert word not in text, word


def test_the_zones_thinking_switch_reaches_every_agents_table(tmp_path):
    reg = {**REG, "zone": {**ZONE, "reasoning_off": {"chat_template_kwargs": {"thinking": False}}}}
    assert inst.check(reg) == []
    cfg = account_config(tmp_path, reg=reg)
    for r in inst.ZONE_ROLES:
        assert cfg["agents"][r]["reasoning_off_body"] == {"chat_template_kwargs": {"thinking": False}}, r
    assert inst.check({**REG, "zone": {**ZONE, "reasoning_off": "thinking false"}})
    assert "reasoning_off_body" not in account_config(tmp_path, reg=REG)["agents"]["genius"]
    assert tomllib.loads((ROOT / "hosted" / "zone.example.toml").read_text())["zone"]["reasoning_off"] \
        == {"chat_template_kwargs": {"thinking": False}}


def test_update_puts_the_lock_files_back_before_it_pulls():
    """A zone's uv installs from its own PyPI mirror and writes the mirror's addresses into uv.lock and
    sandbox/uv.lock; update.sh's fast-forward pull of a commit changing them would refuse. They are put back first."""
    body = (ROOT / "hosted" / "update.sh").read_text()
    one = body[body.index("update_one() {"):body.index("\n}\n", body.index("update_one() {"))]
    restore = one.index("checkout -q -- uv.lock sandbox/uv.lock")
    assert restore < one.index('merge -q --ff-only "$ref"')
    assert "config/consent.lock" in (ROOT / ".gitignore").read_text().splitlines()


@pytest.mark.parametrize("script", ["update.sh", "add-user.sh", "provision-zone.sh"])
def test_the_machines_no_proxy_is_kept(script):
    """no_proxy is never set to the loopback alone, dropping the machine's own, which names the zone's PyPI mirror on the
    local network; uv would then ask cntlm for it, which cannot reach it, and time out. Every zone script keeps it."""
    body = (ROOT / "hosted" / script).read_text()
    assert 'no_proxy="localhost' not in body and 'NO_PROXY="localhost' not in body
    exports = [line for line in body.splitlines() if "no_proxy=" in line and "export" in line]
    assert exports and all('no_proxy="$NP"' in line and 'NO_PROXY="$NP"' in line for line in exports)
    script_np = next(line.strip() for line in body.splitlines() if line.strip().startswith('NP="${no_proxy'))
    run = lambda env: subprocess.run(["bash", "-uc", f'MODEL_HOST=10.0.0.5; {script_np}; echo "$NP"'], env=env,
                                     capture_output=True, text=True, check=True).stdout.strip()
    assert run({"no_proxy": "mirror.local,10.1.2.3"}).startswith("mirror.local,10.1.2.3,localhost,127.0.0.1")
    assert run({"NO_PROXY": "mirror.local"}).startswith("mirror.local,localhost")
    assert run({}).startswith("localhost,127.0.0.1")


def _proxy_check(tmp_path, env, upstreams=None):
    """hosted/zone-check.sh's check of the running proxy, run against a process started with `env` as the proxy is."""
    if upstreams is not None:
        (tmp_path / "upstreams.json").write_text(json.dumps(upstreams))
    proc = subprocess.Popen(["sleep", "30"], env={"PATH": "/usr/bin:/bin", **env})
    try:
        script = (f"HERE={ROOT / 'hosted'}; source <(sed -n '/^proxy_takes_zone_inside()/,/^}}/p' hosted/zone-check.sh); "
                  f"proxy_takes_zone_inside {proc.pid} {ROOT}")
        return subprocess.run(["bash", "-c", script], cwd=ROOT, capture_output=True, text=True).returncode
    finally:
        proc.kill()
        proc.wait()


def test_zone_check_reads_the_proxys_model_services_as_the_proxy_does(tmp_path):
    """./stevinctl gives the proxy its model services in the file UPSTREAMS_FILE names, with `controlled` per service;
    the check reads that, not a variable the proxy is no longer given."""
    f = str(tmp_path / "upstreams.json")
    zone = {"url": "http://192.0.2.7:8000/v1", "key_file": "", "kind": "vllm", "controlled": True}
    assert _proxy_check(tmp_path, {"UPSTREAMS_FILE": f}, {"default": "zone", "upstreams": {"zone": zone}}) == 0
    assert _proxy_check(tmp_path, {"UPSTREAMS_FILE": f},
                        {"default": "zone", "upstreams": {"zone": {**zone, "controlled": False}}}) == 1
    assert _proxy_check(tmp_path, {"UPSTREAMS_FILE": f},
                        {"default": "openrouter", "upstreams": {"zone": zone, "openrouter":
                                                                {"url": "https://openrouter.ai/api/v1", "controlled": False}}}) == 1
    assert _proxy_check(tmp_path, {}) == 1                     # a proxy given no model service at all
    # what ./stevinctl exports for the proxy is what the check reads
    assert "export UPSTREAMS_FILE=" in (ROOT / "stevinctl").read_text()
