"""A site's own values come from the site, not the code: the tunnel's /24, the Librarian's contact, the operator's name."""
import importlib.util
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("instance", ROOT / "hosted" / "instance.py")
inst = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inst)


def addresses(tmp_path, **env):
    r = subprocess.run(["bash", str(ROOT / "hosted" / "wg.sh"), "addresses"], capture_output=True, text=True,
                       env={"PATH": "/usr/bin:/bin", "WG_DIR": str(tmp_path), **env})
    return r.returncode, (r.stdout + r.stderr).strip()


def test_the_tunnel_keeps_the_net_it_has_else_takes_wg_net_else_a_default(tmp_path):
    assert addresses(tmp_path) == (0, "front 10.87.0.1 worker 10.87.0.2")
    assert addresses(tmp_path, WG_NET="192.0.2") == (0, "front 192.0.2.1 worker 192.0.2.2")
    (tmp_path / "wg0.conf").write_text("[Interface]\nAddress = 198.51.100.2/24\nPrivateKey = x\n")
    assert addresses(tmp_path) == (0, "front 198.51.100.1 worker 198.51.100.2")     # a rerun keeps the site's
    assert addresses(tmp_path, WG_NET="192.0.2") == (0, "front 192.0.2.1 worker 192.0.2.2")
    code, out = addresses(tmp_path, WG_NET="192.0")
    assert code == 1 and "three octets" in out


REG = {"worker": {"wg_address": "192.0.2.2", "public_origin": "https://front.example.org",
                  "mathlib_project": "/srv/stevin/mathlib"},
       "users": {"user1": {"offset": 1000}}}


def test_the_librarian_names_the_project_and_the_site_adds_its_contact():
    gw = tomllib.loads((ROOT / "config" / "egress.toml").read_text())["gateway"]
    assert "mailto" not in gw["user_agent"] and "@" not in gw["user_agent"]
    assert "egress" not in tomllib.loads(inst.local(REG, "user1"))
    site = {**REG, "worker": {**REG["worker"], "librarian_contact": "librarian@example.org"}}
    assert tomllib.loads(inst.local(site, "user1"))["egress"] == {
        "user_agent": "stevin librarian (mailto:librarian@example.org)"}


def test_the_welcome_page_s_notice_comes_from_the_site():
    assert "notice" not in tomllib.loads(inst.local(REG, "user1"))["instance"]
    site = {**REG, "worker": {**REG["worker"], "notice": "/etc/stevin/notice.html"}}
    assert tomllib.loads(inst.local(site, "user1"))["instance"]["notice"] == "/etc/stevin/notice.html"
