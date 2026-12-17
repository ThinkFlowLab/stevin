"""The worker's registry and what it writes per account (hosted/instance.py)."""

import importlib.util
import tomllib
from pathlib import Path

spec = importlib.util.spec_from_file_location("instance", Path(__file__).resolve().parent.parent / "hosted" / "instance.py")
inst = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inst)

REG = {"worker": {"wg_address": "192.0.2.2", "public_origin": "https://front.example.org",
                  "mathlib_project": "/srv/stevin/mathlib"},
       "users": {"user3": {"offset": 0}, "user2": {"offset": 1000, "author": "User2"}}}


def test_an_accounts_endpoints_read_back_through_the_real_loader(tmp_path):
    """The file it writes, merged over the committed endpoints.toml by server.config.load_config, gives the account its
    own moved ports, the shared search services unmoved, and the public LeanSearch through the gateway."""
    from server.config import load_config
    root = tmp_path
    (root / "config").mkdir()
    (root / "config" / "endpoints.toml").write_text((Path(__file__).resolve().parent.parent / "config" / "endpoints.toml").read_text())
    (root / "config" / "endpoints.local.toml").write_text(inst.local(REG, "user2"))
    cfg = load_config(root)
    assert cfg["instance"]["author"] == "User2" and cfg["server"]["host"] == ["127.0.0.1", "192.0.2.2"] and cfg["server"]["port"] == 9765
    assert cfg["kernel"]["url"] == "http://127.0.0.1:9600" and cfg["kernel"]["port"] == 9600 and cfg["kernel"]["slots"] == 32
    assert cfg["kernel"]["mathlib_project"] == "/srv/stevin/mathlib" and cfg["kernel"]["token_file"] == ".run/kernel.token"
    assert cfg["sandbox"]["url"] == "http://127.0.0.1:9610" and cfg["proxy"]["port"] == 9402
    assert all(t["url"].startswith("http://127.0.0.1:9402/") for n, t in cfg["agents"].items() if isinstance(t, dict) and "url" in t)
    assert cfg["search"]["loogle"]["url"] == "http://127.0.0.1:8088" and cfg["search"]["leansearch"]["via"] == "egress"
    assert cfg["speech"]["local"]["url"] == ""


def test_budgets_and_registry_checks():
    assert tomllib.loads(inst.budgets(REG, "user2"))["sandbox"] == {"cpu_quota_percent": 1600, "max_concurrent": 2}
    assert inst.check(REG) == []
    assert inst.check({**REG, "users": {"a": {"offset": 1000}, "b": {"offset": 1000}}})
    assert inst.check({**REG, "users": {"a": {"offset": 1500}}})
    assert inst.check({"worker": {}, "users": {}})


UIDS = {"user3": 1000, "user2": 1001}


def test_the_worker_lets_in_only_ssh_and_on_the_tunnel_the_servers():
    rules = inst.nft(REG, uid=UIDS.__getitem__)
    inp = rules.split("chain output")[0]
    assert "policy drop;" in inp and 'iifname "wg0" tcp dport { 9765, 8765 }' in inp
    assert inp.count("accept") == 6, "lo, established, icmp, dhcp, ssh, the servers on the tunnel"


def test_an_accounts_own_ports_are_reached_only_by_that_account_and_root():
    """A second developer has a shell on the worker, and a workspace server has no authentication of its own."""
    out = inst.nft(REG, uid=UIDS.__getitem__).split("chain output")[1]
    assert "policy accept;" in out
    assert "tcp dport { 9402, 9403, 9404, 9600, 9610, 9620, 9765, 9766 } meta skuid != { 0, 1001 } reject with tcp reset   # user2" in out
    assert "tcp dport { 8402, 8403, 8404, 8600, 8610, 8620, 8765, 8766 } meta skuid != { 0, 1000 } reject" in out
    assert out.count("reject") == 2


def test_the_pool_of_lean_runs_is_written_when_the_worker_names_its_directory():
    reg = {**REG, "worker": {**REG["worker"], "lean_pool_dir": "/srv/stevin/lean-pool", "lean_pool": 64}}
    k = tomllib.loads(inst.local(reg, "user2"))["kernel"]
    assert k["pool_dir"] == "/srv/stevin/lean-pool" and k["pool_size"] == 64 and k["slots"] == 32
    assert "pool_dir" not in tomllib.loads(inst.local(REG, "user2"))["kernel"]


def test_the_saved_sage_image_is_named_in_each_account_once_the_registry_names_it():
    """hosted/sage-image.sh saves it once; `./stevinctl setup sage` loads the file its configuration names."""
    assert "docker_image_file" not in tomllib.loads(inst.local(REG, "user2"))["sandbox"]
    reg = {**REG, "worker": {**REG["worker"], "sage_image": "/srv/stevin/images/stevin-sandbox-sage-1.tar.gz"}}
    sb = tomllib.loads(inst.local(reg, "user2"))["sandbox"]
    assert sb == {"token_file": ".run/sandbox.token", "docker_image_file": "/srv/stevin/images/stevin-sandbox-sage-1.tar.gz"}


def test_leansearch_is_the_worker_s_own_once_the_registry_names_it():
    # the worker's GPU may serve LeanSearch (hosted/leansearch-worker.sh) when leansearch.net fails; until the registry
    # names it, every account keeps the public one
    assert tomllib.loads(inst.local(REG, "user2"))["search"]["leansearch"]["via"] == "egress"
    reg = {**REG, "worker": {**REG["worker"], "search": {"leansearch": "http://127.0.0.1:8090"}}}
    ls = tomllib.loads(inst.local(reg, "user2"))["search"]["leansearch"]
    assert ls == {"url": "http://127.0.0.1:8090", "controlled": True, "machine": "the Stevin worker", "timeout_s": 20}


def test_a_developers_account_is_named_and_checked():
    reg = {**REG, "users": {**REG["users"], "user4": {"offset": 2000, "developer": True}}}
    assert inst.check(reg) == [] and inst.developers(reg) == ["user4"] and inst.developers(REG) == []
    assert inst.check({**REG, "users": {"user4": {"offset": 2000, "developer": "yes"}}})


def test_an_accounts_mathlib_follows_the_toolchain_its_checkout_pins(tmp_path):
    """On a move of toolchain, the shared Mathlib of each toolchain sits beside the first; an account gets the
    one its kernel project pins, and the kept earlier one for re-checks when its checkout keeps that kernel project."""
    import tomllib
    srv = tmp_path / "srv"
    for d, tc in (("mathlib", "v4.34.1"), ("mathlib-v4.35.0", "v4.35.0")):
        (srv / d).mkdir(parents=True)
        (srv / d / "lean-toolchain").write_text(f"leanprover/lean4:{tc}\n")
    reg = {**REG, "worker": {**REG["worker"], "mathlib_project": str(srv / "mathlib")}}
    home = tmp_path / "home"
    (home / "stevin" / "kernel" / "lean").mkdir(parents=True)
    (home / "stevin" / "kernel" / "lean" / "lean-toolchain").write_text("leanprover/lean4:v4.34.1\n")
    k = tomllib.loads(inst.local(reg, "user2", home=home))["kernel"]
    assert k["mathlib_project"] == str(srv / "mathlib") and "earlier" not in k          # not yet moved
    (home / "stevin" / "kernel" / "lean" / "lean-toolchain").write_text("leanprover/lean4:v4.35.0\n")
    (home / "stevin" / "kernel" / "lean-v4.34.1").mkdir()
    k = tomllib.loads(inst.local(reg, "user2", home=home))["kernel"]
    assert k["mathlib_project"] == str(srv / "mathlib-v4.35.0")
    assert k["earlier"] == [{"lean_dir": "kernel/lean-v4.34.1", "mathlib_project": str(srv / "mathlib")}]


def test_the_registry_writes_no_module_switch():
    """Assemblies as modules and turns that import their stubs are the only way: no switch to write."""
    import tomllib
    k = tomllib.loads(inst.local(REG, "user2"))["kernel"]
    assert "modules" not in k and "module_turns" not in k


SLOTS = {**REG, "users": {"user3": {"offset": 0, "worktrees": 5}, "user2": {"offset": 1000, "author": "User2"}}}


def test_an_accounts_worktree_slots_are_its_own_ports_too():
    """Slot k runs under the account's uid at its offset + 100·k; the firewall protects its ports like
    the account's own (a workspace server has no authentication), and the front reaches its server on the tunnel."""
    assert inst.check(SLOTS) == []
    assert inst.slots(SLOTS, "user3") == [(1, 100), (2, 200), (3, 300), (4, 400), (5, 500)] and inst.slots(SLOTS, "user2") == []
    rules = inst.nft(SLOTS, uid=UIDS.__getitem__)
    inp, out = rules.split("chain output")
    assert 'iifname "wg0" tcp dport { 9765, 8765, 8865, 8965, 9065, 9165, 9265 }' in inp
    wij = next(ln for ln in out.splitlines() if ln.endswith("# user3"))
    for p in (8402, 8765, 8502, 8865, 8866, 9110, 9265, 9266):
        assert f"{p}," in wij or f"{p} " in wij
    assert out.count("reject") == 2
    assert tomllib.loads(inst.local(SLOTS, "user3"))["instance"]["worktree_slots"] == 5
    assert "worktree_slots" not in tomllib.loads(inst.local(SLOTS, "user2"))["instance"]


def test_a_slot_may_not_take_another_accounts_port_or_a_shared_service():
    assert inst.check({**REG, "users": {"a": {"offset": 0, "worktrees": 10}}})
    assert inst.check({**REG, "users": {"a": {"offset": 0, "worktrees": "5"}}})
    # slots stay inside the account's block of 1000: nine of them (… 9666) and the next account (9402 …) never meet
    assert inst.check({**REG, "users": {"a": {"offset": 0, "worktrees": 9}, "b": {"offset": 1000, "worktrees": 9}}}) == []


def test_a_slot_on_a_shared_services_port_is_refused(monkeypatch):
    monkeypatch.setattr(inst, "SHARED", (8865,))
    assert any("shared service" in b for b in inst.check(SLOTS))


def test_a_part_share_reaches_the_proxy_table_and_a_bad_one_is_refused(tmp_path):
    """`part_share` under [users.<name>]: the account's [proxy] part_share, which ./stevinctl passes to the proxy."""
    from server.config import load_config
    reg = {**REG, "users": {**REG["users"], "user2": {"offset": 1000, "part_share": 0.25}}}
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "endpoints.toml").write_text((Path(__file__).resolve().parent.parent / "config" / "endpoints.toml").read_text())
    (tmp_path / "config" / "endpoints.local.toml").write_text(inst.local(reg, "user2"))
    cfg = load_config(tmp_path)
    assert cfg["proxy"]["part_share"] == 0.25 and cfg["proxy"]["port"] == 9402
    assert "part_share" not in tomllib.loads(inst.local(REG, "user2")).get("proxy", {})
    assert inst.check(reg) == []
    for bad in (0, 1.5, "half", True):
        r = {**REG, "users": {"u": {"offset": 0, "part_share": bad}}}
        assert inst.check(r) == ["u: part_share must be more than 0 and at most 1"]


REG_TEXT = """# the worker's registry
[worker]
wg_address = "192.0.2.2"
public_origin = "https://front.example.org"
mathlib_project = "/srv/stevin/mathlib"

[users.user3]
offset = 0
worktrees = 2   # the admin's slots

[users.user2]
offset = 1000
author = "User2"

[users.user22]
offset = 2000
"""


def test_a_user_taken_out_of_the_registry_leaves_the_rest_as_written():
    left = inst.without(REG_TEXT, "user2")
    assert "[users.user2]" not in left and 'author = "User2"' not in left
    assert left.startswith("# the worker's registry\n") and "worktrees = 2   # the admin's slots" in left
    assert "[users.user22]\noffset = 2000\n" in left, "a user whose name starts with the removed one's stays"
    assert sorted(tomllib.loads(left)["users"]) == ["user22", "user3"] and "\n\n\n" not in left
    spaced = REG_TEXT.replace("[users.user22]", "\n[users.user22]")       # two blank lines elsewhere, as written
    assert inst.without(spaced, "user3") == spaced.replace("[users.user3]\noffset = 0\nworktrees = 2   # the admin's slots\n\n", "")
    assert inst.without(REG_TEXT, "user22") == REG_TEXT.replace("\n[users.user22]\noffset = 2000\n", "")


def test_a_users_subtables_go_with_it_and_a_missing_or_inline_user_is_refused():
    import pytest
    left = inst.without(REG_TEXT + "\n[users.user2.extra]\nx = 1\n", "user2")
    assert "user2" not in tomllib.loads(left)["users"] and "x = 1" not in left
    with pytest.raises(SystemExit, match="no user user9"):
        inst.without(REG_TEXT, "user9")
    inline = REG_TEXT.replace('[users.user2]\noffset = 1000\nauthor = "User2"\n', "").replace(
        "[users.user3]", "[users]\nuser2 = { offset = 1000 }\n\n[users.user3]")
    with pytest.raises(SystemExit, match="change more than user2"):
        inst.without(inline, "user2")


def test_the_cli_prints_the_registry_without_the_user(tmp_path, capsys):
    reg = tmp_path / "worker.toml"
    reg.write_text(REG_TEXT)
    assert inst.main(["without", "user22", "--registry", str(reg)]) == 0
    assert "user22" not in capsys.readouterr().out and reg.read_text() == REG_TEXT, "the file itself is not written"


def test_remove_user_sh_says_how_and_refuses_without_root():
    import os
    import subprocess
    sh = Path(__file__).resolve().parent.parent / "hosted" / "remove-user.sh"
    assert subprocess.run(["bash", "-n", str(sh)]).returncode == 0
    r = subprocess.run(["bash", str(sh), "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "remove-user.sh <account>" in r.stdout and "--drop-backups" in r.stdout
    assert subprocess.run(["bash", str(sh), "user2", "--bogus"], capture_output=True).returncode == 2
    assert subprocess.run(["bash", str(sh), "Bad Name"], capture_output=True).returncode == 2
    if os.geteuid() != 0:
        r = subprocess.run(["bash", str(sh), "user2", "--dry-run"], capture_output=True, text=True)
        assert r.returncode == 1 and "run as root" in r.stdout


def test_a_user_written_into_the_registry_keeps_the_accounts_other_keys(tmp_path):
    """`instance.py add-user` (hosted/add-user.sh): a new user at the end; a rerun moves the user's table, keeps its
    other keys and leaves the rest as written."""
    reg = tmp_path / "worker.toml"
    reg.write_text(REG_TEXT)
    assert inst.main(["add-user", "user9", "--offset", "3000", "--author", "User9", "--registry", str(reg)]) == 0
    text = reg.read_text()
    assert text.startswith(REG_TEXT) and text.endswith('\n[users.user9]\noffset = 3000\nauthor = "User9"\n')
    again = inst.with_user(text, "user3", 0, "User3")
    users = tomllib.loads(again)["users"]
    assert users["user3"] == {"offset": 0, "author": "User3", "worktrees": 2} and set(users) == {"user2", "user3", "user22", "user9"}
    import pytest
    with pytest.raises(SystemExit):
        inst.with_user(REG_TEXT, "user9", 1000, "Twice")                  # the offset user2 has


def test_a_zones_registry_is_written_from_its_file_with_its_users_kept(tmp_path, capsys):
    """`instance.py zone-registry` (hosted/provision-zone.sh): the zone's defaults under what the registry says."""
    conf = tmp_path / "zone.toml"
    conf.write_text('[zone]\nname = "Zone A"\nhost = "stevin.zone.example"\nmodel_url = "http://192.0.2.9/v1"\n'
                    'model = "qwen"\nweb_proxy = "http://192.0.2.10:3128"\nmodel_key_file = "/root/key"\n')
    reg = tmp_path / "worker.toml"
    reg.write_text('[worker]\nkernel_slots = 6\n\n[users.alice]\noffset = 0\nauthor = "Alice"\n')
    assert inst.main(["zone-registry", "--conf", str(conf), "--toolchain", "leanprover/lean4:v4.35.0", "--registry", str(reg)]) == 0
    assert capsys.readouterr().out == f"{reg}: [zone] Zone A, 1 users kept\n"
    r = tomllib.loads(reg.read_text())
    assert r["worker"]["kernel_slots"] == 6 and r["worker"]["mathlib_project"] == "/srv/stevin/mathlib-v4.35.0"
    assert r["worker"]["public_origin"] == "https://stevin.zone.example" and r["zone"]["name"] == "Zone A"
    assert "model_key_file" not in r["zone"] and r["users"]["alice"] == {"offset": 0, "author": "Alice"}
