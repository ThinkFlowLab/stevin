"""The front door's list of users and its Caddyfile (hosted/front.py)."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("front", Path(__file__).resolve().parent.parent / "hosted" / "front.py")
front = importlib.util.module_from_spec(spec)
spec.loader.exec_module(front)

T1, T2 = "A" * 43, "b-_" * 15


def cfg(**users):
    return {"front": {"host": "front.example.org", "worker": "192.0.2.2"},
            "users": users or {"user3": {"token": T1, "port": 8765}, "user2": {"token": T2, "port": 9765}}}


def test_each_cookie_goes_to_its_users_server_and_nothing_else_gets_in():
    c = front.caddyfile(cfg())
    assert "front.example.org {" in c
    assert f"header_regexp Cookie (^|;\\s*)stevin={T1}(;|$)" in c
    assert "route @user_user3 {" in c and "uri strip_prefix /user3" in c
    assert "reverse_proxy 192.0.2.2:8765" in c and "reverse_proxy 192.0.2.2:9765" in c
    assert f"@login_user2 path /k/{T2}" in c and "redir @login_user2 /user2/ 303" in c
    assert f"stevin={T2}; Path=/user2/; Max-Age=" in c and "HttpOnly; Secure; SameSite=Lax" in c
    assert "Max-Age=0" not in c                                  # the first front's cookie stays, for pages loaded before
    assert "redir @rootpage_user2 /user2{uri} 302" in c              # an old bookmark finds its address
    assert "reverse_proxy @root_user2 192.0.2.2:9765" in c         # an old page's requests at the root, its own server
    route = c.split("route {", 1)[1]
    order = [route.index(s) for s in ("log_skip /k/*", "respond /probe/* 403", "respond @agents 403", "@login_user2", "@login_user3",
                                      "respond /k/*", "@user_", "@rootpage_", "respond \"Stevin")]
    assert order == sorted(order), "refusals first, every link before any cookie route, the installations, the old cookie, the rest refused"


def test_a_name_must_be_able_to_be_an_address():
    assert any("address" in b for b in front.check(cfg(k={"token": T1, "port": 8765})))
    assert any("address" in b for b in front.check(cfg(**{"a-b": {"token": T1, "port": 8765}, "a_b": {"token": T2, "port": 9765}})))
    c = front.caddyfile(cfg(**{"user3-wt1": {"token": T1, "port": 8865}}))
    assert "@user_user3_wt1 {" in c and "path /user3-wt1/*" in c
    assert "@agents query author=agents" in c


def test_the_admin_api_is_a_socket_only_caddy_opens():
    """On 127.0.0.1:2019 any local user on the front could read the routes with every token, and replace them."""
    c = front.caddyfile(cfg())
    head = c.split("front.example.org", 1)[0]
    assert "\tadmin unix//run/caddy/admin.sock|0600" in head and "2019" not in c


def test_a_revoked_user_is_gone():
    c = cfg()
    c["users"]["user2"].pop("token")
    text = front.caddyfile(c)
    assert T2 not in text and "9765" not in text and T1 in text


def test_the_list_is_checked():
    assert front.check(cfg(a={"token": T1, "port": 8765}, b={"token": T1, "port": 9765}))
    assert front.check(cfg(a={"token": T1, "port": 8765}, b={"token": T2, "port": 8765}))
    assert front.check(cfg(a={"token": "short", "port": 8765}))
    assert front.check(cfg(Bad={"token": T1, "port": 8765}))
    assert front.check({"front": {"host": "h", "worker": "evil.example; respond"}, "users": {}})
    with pytest.raises(ValueError):
        front.caddyfile(cfg(a={"token": T1, "port": 80}))


def test_add_rotate_revoke_round_trip(tmp_path, capsys):
    users = tmp_path / "users.toml"
    front.save({"front": cfg()["front"], "users": {}}, users)
    assert users.stat().st_mode & 0o777 == 0o600
    assert front.main(["add", "user2", "9765", "--users", str(users), "--no-apply"]) == 0
    first = capsys.readouterr().out.strip()
    assert first.startswith("https://front.example.org/k/")
    assert front.main(["rotate", "user2", "--users", str(users), "--no-apply"]) == 0
    second = capsys.readouterr().out.strip()
    assert second != first
    assert front.main(["add", "user2", "9766", "--users", str(users), "--no-apply"]) == 2, "no second user2"
    assert front.main(["revoke", "user2", "--users", str(users), "--no-apply"]) == 0
    assert "token" not in front.load(users)["users"]["user2"]
    assert users.stat().st_mode & 0o777 == 0o600


def test_qr_draws_the_printed_link(tmp_path, capsys, monkeypatch):
    users = tmp_path / "users.toml"
    front.save(cfg(), users)
    drawn = []
    monkeypatch.setattr(front, "qr", lambda url: drawn.append(url) or "[code]\n")
    assert front.main(["links", "user2", "--qr", "--users", str(users)]) == 0
    out = capsys.readouterr().out
    assert drawn == [f"https://{cfg()['front']['host']}/k/{T2}"] and out.endswith("[code]\n") and T1 not in out
    assert front.main(["links", "nobody", "--users", str(users)]) == 2
    assert front.main(["rotate", "user2", "--qr", "--users", str(users), "--no-apply"]) == 0
    assert len(drawn) == 2 and drawn[1] != drawn[0] and drawn[1] in capsys.readouterr().out


def test_a_zones_server_sets_its_front_table_and_keeps_the_users(tmp_path):
    """`front.py front` (hosted/provision-zone.sh): the door on the zone's own server."""
    users = tmp_path / "users.toml"
    users.write_text('[front]\nhost = "old.example"\nworker = "192.0.2.2"\n\n[users.alice]\ntoken = "t"\nport = 8765\n')
    assert front.main(["front", "stevin.zone.example", "127.0.0.1", "files", "/etc/c.pem", "/etc/k.pem", "--users", str(users)]) == 0
    cfg = front.load(users)
    assert cfg["front"] == {"host": "stevin.zone.example", "worker": "127.0.0.1", "tls": "files",
                            "tls_cert": "/etc/c.pem", "tls_key": "/etc/k.pem"}
    assert cfg["users"]["alice"] == {"token": "t", "port": 8765} and (users.stat().st_mode & 0o777) == 0o600
    assert front.main(["front", "h", "127.0.0.1", "internal", "--users", str(users)]) == 0
    assert front.load(users)["front"] == {"host": "h", "worker": "127.0.0.1", "tls": "internal"}
    assert front.main(["front", "h", "127.0.0.1", "files", "--users", str(users)]) == 2
