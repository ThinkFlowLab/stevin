"""config/endpoints.toml with an installation's own endpoints.local.toml merged over it (server.load_config)."""

import json
from pathlib import Path

from server.app import load_config, merge_config


def test_merge_replaces_keys_inside_a_table_and_keeps_the_rest():
    base = {"server": {"host": "127.0.0.1", "port": 8765}, "kernel": {"url": "http://127.0.0.1:8600"}}
    out = merge_config(base, {"server": {"host": "0.0.0.0"}})
    assert out == {"server": {"host": "0.0.0.0", "port": 8765}, "kernel": {"url": "http://127.0.0.1:8600"}}
    assert base["server"]["host"] == "127.0.0.1", "the base is not mutated"


def test_merge_a_scalar_over_a_table_replaces_it():
    assert merge_config({"a": {"x": 1}}, {"a": 2}) == {"a": 2}


def test_load_config_without_a_local_file(tmp_path: Path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "endpoints.toml").write_text('[server]\nhost = "127.0.0.1"\nport = 8765\n')
    assert load_config(tmp_path)["server"] == {"host": "127.0.0.1", "port": 8765}


def test_load_config_merges_the_local_file(tmp_path: Path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "endpoints.toml").write_text('[server]\nhost = "127.0.0.1"\nport = 8765\n[kernel]\nurl = "k"\n')
    (tmp_path / "config" / "endpoints.local.toml").write_text('[server]\nhost = "0.0.0.0"\n')
    cfg = load_config(tmp_path)
    assert cfg["server"] == {"host": "0.0.0.0", "port": 8765}
    assert cfg["kernel"] == {"url": "k"}


def test_the_committed_config_still_binds_to_localhost():
    """The LAN route is a local override (scripts/tablet.sh), never the committed default (R-18)."""
    import tomllib
    with (Path(__file__).resolve().parent.parent / "config" / "endpoints.toml").open("rb") as f:
        assert tomllib.load(f)["server"]["host"] == "127.0.0.1"


# ---- which kernel (invariant 5: any machine the author controls) ----

from server.config import choose_kernel, kernel_fit, kernel_urls  # noqa: E402

REV = "a" * 40
GOOD = {"mathlib_rev": REV, "sandbox": {"on": True, "ok": True}, "machine": "box"}


def test_kernel_urls_in_order_without_duplicates():
    assert kernel_urls({"kernel": {"url": "http://b:8505/", "fallback_url": "http://l:8600"}}) == ["http://b:8505", "http://l:8600"]
    assert kernel_urls({"kernel": {"url": "http://l:8600", "fallback_url": "http://l:8600"}}) == ["http://l:8600"]
    assert kernel_urls({}) == ["http://127.0.0.1:8600"]


def test_a_kernel_is_fit_only_on_this_laptops_mathlib_and_behind_walls_that_passed():
    assert kernel_fit(GOOD, REV) is None
    assert kernel_fit(None, REV) == "no answer"
    assert "not this machine's" in kernel_fit({**GOOD, "mathlib_rev": "b" * 40}, REV)
    assert "walls" in kernel_fit({**GOOD, "sandbox": {"on": True, "ok": False}}, REV)
    assert kernel_fit({**GOOD, "sandbox": {"on": False}}, REV) is None, "walls switched off are the config's choice, shown red on the strip"
    assert kernel_fit(GOOD, None) is None, "an unknown local revision checks nothing"


async def test_choose_the_first_fit_kernel_and_say_what_was_passed_over():
    infos = {"http://box": None, "http://laptop": GOOD}

    async def info(url):
        return infos[url]
    url, passed = await choose_kernel(["http://box", "http://laptop"], REV, info=info)
    assert url == "http://laptop" and passed == ["http://box: no answer"]
    infos["http://box"] = GOOD
    assert await choose_kernel(["http://box", "http://laptop"], REV, info=info) == ("http://box", [])
    infos["http://box"] = infos["http://laptop"] = None
    url, passed = await choose_kernel(["http://box", "http://laptop"], REV, info=info)
    assert url == "http://box" and len(passed) == 2, "none fit: the first, whose errors then say what is wrong"


def test_port_offset_moves_the_installations_own_ports_and_nothing_shared(tmp_path: Path):
    """Hosted trial: one installation per account on one machine, each moved by its offset."""
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "endpoints.toml").write_text(
        '[proxy]\nurl = "http://127.0.0.1:8402"\nadmin_url = "http://127.0.0.1:8403"\nport = 8402\nadmin_port = 8403\n'
        '[agents.genius]\nurl = "http://127.0.0.1:8402/agents/v1"\n'
        '[server]\nport = 8765\n[kernel]\nurl = "http://127.0.0.1:8600"\nport = 8600\n'
        '[sandbox]\nurl = "http://localhost:8610"\nport = 8610\n'
        '[search.loogle]\nurl = "http://127.0.0.1:8088"\n[search.leansearch]\nurl = "https://leansearch.net:8600/x"\n')
    (tmp_path / "config" / "endpoints.local.toml").write_text('[instance]\nport_offset = 1000\nauthor = "user2"\n')
    cfg = load_config(tmp_path)
    assert (cfg["proxy"]["port"], cfg["proxy"]["admin_port"], cfg["server"]["port"]) == (9402, 9403, 9765)
    assert cfg["proxy"]["url"] == "http://127.0.0.1:9402" and cfg["proxy"]["admin_url"] == "http://127.0.0.1:9403"
    assert cfg["agents"]["genius"]["url"] == "http://127.0.0.1:9402/agents/v1"
    assert cfg["kernel"] == {"url": "http://127.0.0.1:9600", "port": 9600}
    assert cfg["sandbox"]["url"] == "http://localhost:9610"
    assert cfg["search"]["loogle"]["url"] == "http://127.0.0.1:8088", "a service the machine shares keeps its port"
    assert cfg["search"]["leansearch"]["url"] == "https://leansearch.net:8600/x", "only loopback URLs move"
    from server.config import egress_port, with_port_offset
    assert with_port_offset(cfg) == cfg, "applied once"
    assert egress_port({"gateway": {"port": 8404}}, tmp_path) == 9404


def test_no_offset_no_change(tmp_path: Path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "endpoints.toml").write_text('[proxy]\nurl = "http://127.0.0.1:8402"\nport = 8402\n')
    assert load_config(tmp_path) == {"proxy": {"url": "http://127.0.0.1:8402", "port": 8402}}


def test_the_shell_scripts_read_the_configuration_through_its_commands(tmp_path: Path, capsys):
    """`python3 -m server.config …`, which stevinctl and the scripts call instead of Python of their own."""
    from server.config import main
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "endpoints.toml").write_text(
        '[server]\nport = 8765\n[proxy]\nport = 8402\nupstream = "anthropic"\n[mcp]\nautostart = true\n'
        '[upstream.anthropic]\nurl = "https://api.anthropic.com/v1"\napi_key_file = "/k/anthropic"\nkind = "anthropic"\n'
        '[agents.genius]\nurl = "http://127.0.0.1:8402/v1"\nmodel = "anthropic/claude-opus-5.5"\n'
        '[agents.verifier]\nurl = "http://127.0.0.1:8402/v1"\nmodel = "openai/gpt-6"\n'
        '[agents.prover]\nurl = "http://127.0.0.1:8402/v1"\nmodel = "deepseek/v4"\n')
    (tmp_path / "config" / "endpoints.local.toml").write_text('[instance]\nport_offset = 1000\n[egress]\nproxy = "http://wp:3128"\n')
    (tmp_path / "config" / "egress.toml").write_text("[gateway]\nport = 8404\n")

    def run(*argv):
        code = main(list(argv), tmp_path)
        return code, capsys.readouterr().out
    assert run("get", "server.port") == (0, "9765\n")                  # merged, with the port offset
    assert run("get", "mcp.autostart") == (0, "true\n")
    assert run("get", "mcp.token_file") == (1, "")
    assert run("get", "server") == (0, '{"port": 9765}\n')
    assert run("upstream-info") == (0, "https://api.anthropic.com/v1 /k/anthropic 0 0\n")
    assert json.loads(run("upstreams")[1])["default"] == "anthropic"
    assert run("egress-port") == (0, "9404\n")
    assert run("egress-proxy") == (0, "http://wp:3128\n")
    assert run("port-offset") == (0, "1000\n")
    assert run("models") == (0, "agents anthropic/claude-opus-5.5, prover deepseek/v4, critic openai/gpt-6\n")
    assert run("nonsense")[0] == 2


def test_a_configuration_that_does_not_load_is_said_and_fails(tmp_path: Path, capsys):
    from server.config import main
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "endpoints.toml").write_text("[server\n")
    assert main(["get", "server.port"], tmp_path) == 1
    assert capsys.readouterr().err.startswith("config: ")


def test_another_checkouts_configuration_is_read_with_this_ones_code(tmp_path: Path, capsys):
    """A worktree slot's or another account's checkout may be older and lack these commands: `--root` reads it."""
    import subprocess
    import sys
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "endpoints.toml").write_text("[server]\nport = 8765\n")
    (tmp_path / "config" / "endpoints.local.toml").write_text("[instance]\nport_offset = 300\n")
    root = Path(__file__).resolve().parent.parent
    for argv in ([sys.executable, "-m", "server.config"], [sys.executable, "-I", str(root / "server" / "config.py")]):
        r = subprocess.run([*argv, "--root", str(tmp_path), "get", "server.port"], cwd=root, capture_output=True, text=True)
        assert (r.returncode, r.stdout) == (0, "9065\n"), r.stderr
