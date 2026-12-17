"""Worktree slots: more installations in one account, each with its own ports, slices, files and
processes, none reaching the account's main installation."""

import asyncio
import importlib.util
import os
import subprocess
import time
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("wt_config", ROOT / "scripts" / "wt_config.py")
wt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wt)

LIVE = """# Written by hosted/instance.py for user3
[instance]
port_offset = 0
author = "Author One"
public_origin = "https://example.org"
worktree_slots = 5

[server]
host = ["127.0.0.1", "192.0.2.2"]
tls = false

[kernel]
url = "http://127.0.0.1:8600"
slots = 32
mathlib_project = "/srv/stevin/mathlib-v4.35.0"
token_file = ".run/kernel.token"
earlier = [{ lean_dir = "kernel/lean-v4.34.1", mathlib_project = "/srv/stevin/mathlib" }]

[sandbox]
token_file = ".run/sandbox.token"

[search.loogle]
url = "http://127.0.0.1:8088"
controlled = true
"""


def live_root(tmp_path: Path, text: str = LIVE) -> Path:
    root = tmp_path / "stevin"
    (root / "config").mkdir(parents=True)
    (root / "config" / "endpoints.toml").write_text((ROOT / "config" / "endpoints.toml").read_text())
    (root / "config" / "endpoints.local.toml").write_text(text)
    return root


def test_a_slots_config_moves_its_ports_and_has_slices_of_its_own(tmp_path):
    root = live_root(tmp_path)
    base = tomllib.loads((ROOT / "config" / "endpoints.toml").read_text())
    d = wt.slot_local(tomllib.loads(LIVE), 2, root, base)
    assert d["instance"]["port_offset"] == 200 and d["instance"]["worktree_slot"] == 2
    assert "worktree_slots" not in d["instance"] and d["instance"]["author"] == "Author One"
    assert d["kernel"]["slots"] == 8 and d["kernel"]["slice"] == "stevin-wt2-kernel.slice"
    assert d["sandbox"]["slice"] == "stevin-wt2-sandbox.slice" and d["sandbox"]["token_file"] == ".run/sandbox.token"
    assert d["kernel"]["comparator"].startswith(str(root) + "/kernel/tools/")
    assert d["kernel"]["earlier"] == [{"lean_dir": "kernel/lean-v4.34.1", "mathlib_project": "/srv/stevin/mathlib"}]
    assert d["search"]["loogle"]["url"] == "http://127.0.0.1:8088"
    assert tomllib.loads(wt.dumps(d, "# slot 2")) == d


def test_a_slots_config_read_back_through_the_real_loader(tmp_path):
    """The slot's file, merged by server.config.load_config, gives every own port at +100·k and the shared search
    services unmoved: nothing of the slot reaches the main installation's ports."""
    from server.config import load_config
    root = live_root(tmp_path)
    slot = tmp_path / "wt1"
    (slot / "config").mkdir(parents=True)
    (slot / "config" / "endpoints.toml").write_text((ROOT / "config" / "endpoints.toml").read_text())
    (slot / "config" / "endpoints.local.toml").write_text(
        wt.dumps(wt.slot_local(tomllib.loads(LIVE), 1, root, tomllib.loads((ROOT / "config" / "endpoints.toml").read_text())), "#"))
    cfg = load_config(slot)
    assert cfg["server"]["port"] == 8865 and cfg["proxy"]["port"] == 8502 and cfg["kernel"]["port"] == 8700
    assert cfg["kernel"]["url"] == "http://127.0.0.1:8700" and cfg["sandbox"]["url"] == "http://127.0.0.1:8710"
    assert all(t["url"].startswith("http://127.0.0.1:8502/") for t in cfg["agents"].values() if isinstance(t, dict) and "url" in t)
    assert cfg["search"]["loogle"]["url"] == "http://127.0.0.1:8088"


def test_no_slot_beyond_what_the_registry_gave():
    live = tomllib.loads(LIVE)
    with pytest.raises(ValueError, match="has 5 slots"):
        wt.slot_local(live, 6, Path("/x"))
    live["instance"].pop("worktree_slots")
    with pytest.raises(ValueError, match="has 0 slots"):
        wt.slot_local(live, 1, Path("/x"))


def test_a_slots_daily_limit_is_a_fifth_of_the_live_one_unless_given():
    text = "# what the agents may spend\n[spending]\ndaily_usd = 50.00\nhold = true\n"
    assert "daily_usd = 10.00" in wt.slot_spending(text, None) and "hold = true" in wt.slot_spending(text, None)
    assert "daily_usd = 3.50" in wt.slot_spending(text, 3.5)
    assert wt.slot_spending("[spending]\nhold = true\n", None) == "[spending]\nhold = true\n"
    assert "daily_usd = 2.00" in wt.slot_spending("[spending]\nhold = true\n", 2)


def test_a_runner_with_a_slice_of_its_own_runs_every_spec_there(monkeypatch, tmp_path):
    """The sandbox's and the kernel's runs go to the installation's slice, not the account's stevin-sandbox.slice."""
    from sandbox import runner
    from sandbox.chain import Spec
    seen = []

    def capture(spec, **_):
        seen.append(spec.slice)
        raise RuntimeError("captured")
    monkeypatch.setattr(runner, "unit_argv", capture)
    n = runner.Native(landrun=Path("/x"), scratch_root=tmp_path, slice="stevin-wt1-sandbox.slice")
    s = Spec(unit="stevin-t", argv=("true",), cwd=tmp_path, meta=tmp_path / "m.json")
    with pytest.raises(RuntimeError):
        asyncio.run(n.run(s))
    assert seen == ["stevin-wt1-sandbox.slice"]
    n0 = runner.Native(landrun=Path("/x"), scratch_root=tmp_path)
    with pytest.raises(RuntimeError):
        asyncio.run(n0.run(s))
    assert seen[-1] == "stevin-sandbox.slice"


def test_each_installation_s_kernel_probes_its_own_escape_file():
    from kernel import confine
    a, b = confine.escape_name(Path("/home/u/stevin")), confine.escape_name(Path("/home/u/stevin-wt/wt1"))
    assert a != b and a.startswith("stevin-escape-") and a.endswith(".txt")
    assert confine.probe_paths(Path("/home/u"), Path("/home/u/stevin"))[1] == Path("/tmp") / a
    assert f"/tmp/{a}" in confine.probe_source(Path("/home/u"), Path("/home/u/stevin"))


def test_the_corpus_asks_its_own_installation_s_sandbox(tmp_path, monkeypatch):
    from corpus import fetch
    root = tmp_path / "slot"
    (root / "config").mkdir(parents=True)
    (root / "config" / "endpoints.toml").write_text((ROOT / "config" / "endpoints.toml").read_text())
    (root / "config" / "endpoints.local.toml").write_text("[instance]\nport_offset = 300\n")
    monkeypatch.setattr(fetch, "HERE", root / "corpus")
    assert fetch.sandbox_url() == "http://127.0.0.1:8910"


def _sleeper(cwd: Path) -> subprocess.Popen:
    cwd.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(["sleep", "37.5"], cwd=cwd)


def test_the_scripts_see_only_their_own_installation_s_processes(tmp_path):
    """scripts/lib.sh stevin_pids: a process of another installation of the account (its cwd under ~/stevin,
    ~/stevin-wt/wt<k>, ~/stevin-box…) is never ours to wait for; one elsewhere is."""
    home = tmp_path / "home"
    other, elsewhere = _sleeper(home / "stevin-wt" / "wt3" / "kernel"), _sleeper(tmp_path / "scratch")
    try:
        time.sleep(0.2)
        out = subprocess.run(["bash", "-c", 'source scripts/lib.sh; stevin_pids "[s]leep 37\\.5"'], cwd=ROOT,
                             env={**os.environ, "HOME": str(home)}, capture_output=True, text=True, timeout=30).stdout.split()
        assert str(elsewhere.pid) in out and str(other.pid) not in out
    finally:
        for p in (other, elsewhere):
            p.kill()


def test_a_new_slot_is_refused_without_slots_and_planned_with_them(tmp_path):
    live = live_root(tmp_path, LIVE.replace("worktree_slots = 5\n", ""))
    env = {**os.environ, "STEVIN_WT_LIVE": str(live), "STEVIN_WT_DIR": str(tmp_path / "wt")}
    r = subprocess.run(["bash", "scripts/wt.sh", "new", "feat/x", "--dry-run"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode != 0 and "no worktree slots" in r.stderr
    (live / "config" / "endpoints.local.toml").write_text(LIVE)
    (live / "server" / "pages" / "Calculus").mkdir(parents=True)
    r = subprocess.run(["bash", "scripts/wt.sh", "new", "feat/x", "--boards", "Calculus", "--dry-run"], cwd=ROOT, env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert f"slot 1: {tmp_path / 'wt' / 'wt1'} on feat/x" in r.stdout and "ports at offset 100" in r.stdout
    assert "enable --now stevin-wt@1" in r.stdout and "Calculus" in r.stdout
    r = subprocess.run(["bash", "scripts/wt.sh", "new", "feat/x", "--boards", "Nope", "--dry-run"], cwd=ROOT, env=env,
                       capture_output=True, text=True)
    assert r.returncode != 0 and "no board Nope" in r.stderr


def test_the_unit_template_starts_the_slot_s_own_checkout():
    unit = (ROOT / "hosted" / "stevin-wt@.service").read_text()
    assert "WorkingDirectory=%h/stevin-wt/wt%i" in unit and "ExecStart=%h/stevin-wt/wt%i/stevinctl start" in unit


def test_a_slot_has_an_address_of_its_own_on_the_front():
    """The front serves each installation at <origin>/<name>/; a slot's name is <user>-wt<k>."""
    lines = wt.front_links(tomllib.loads(LIVE) | {"instance": {"public_origin": "https://front.example"}}, "user3", 3, 9065)
    assert "sudo stevin-front add user3-wt3 9065" in lines[0]
    assert lines[1].endswith("https://front.example/user3-wt3/") and lines[2].endswith("https://front.example/user3/")
    assert "no front" in wt.front_links({}, "user3", 3, 9065)[0]


def test_a_refresh_installs_the_unit_from_the_slot_s_own_checkout(tmp_path):
    """A slot's branch decides its entry point, so a refresh (after a rebase, say) puts that checkout's unit in place."""
    live = live_root(tmp_path, LIVE)
    (live / "config" / "endpoints.local.toml").write_text(LIVE)
    slot = tmp_path / "wt" / "wt1"
    (slot / "config").mkdir(parents=True)
    env = {**os.environ, "STEVIN_WT_LIVE": str(live), "STEVIN_WT_DIR": str(tmp_path / "wt")}
    r = subprocess.run(["bash", "scripts/wt.sh", "refresh", "1", "--dry-run"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert f"cp {slot}/hosted/stevin-wt@.service" in r.stdout and "daemon-reload" in r.stdout
    assert r.stdout.index("stevin-wt@.service") < r.stdout.index("scripts/restart.sh")


def test_a_slots_port_offset_is_said_for_the_shell(tmp_path, capsys):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "endpoints.local.toml").write_text("[instance]\nport_offset = 2000\n")
    assert wt.main(["offset", str(tmp_path), "3"]) == 0
    assert capsys.readouterr().out == "2300\n"
