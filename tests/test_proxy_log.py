"""The proxy's log holds no token: a person attaches logs to an issue, and a token there lets anyone on that computer
spend the day's money or change its limit."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _first_lines(env, n_wait="broker: app agents"):
    p = subprocess.Popen([sys.executable, str(ROOT / "proxy" / "broker.py")], env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    lines = []
    try:
        end = time.time() + 20
        while time.time() < end:
            line = p.stdout.readline()
            if not line:
                break
            lines.append(line)
            if line.startswith(n_wait):
                break
    finally:
        p.kill()
        p.wait()
    return "".join(lines)


def test_the_proxy_says_where_its_tokens_are_kept_and_never_the_tokens(tmp_path):
    state = tmp_path / "state" / "broker-state.json"
    (tmp_path / "consent.toml").write_text("[consent]\nmodels = true\n")
    base = {k: v for k, v in os.environ.items() if k not in ("ADMIN_TOKEN",)}
    env = {**base, "UPSTREAM": "http://127.0.0.1:9/api", "API_TOKEN": "test-not-a-key", "STATE_PATH": str(state),
           "CONSENT_FILE": str(tmp_path / "consent.toml"), "APPS": "agents", "BIND": "127.0.0.1",
           "PROXY_PORT": str(_port()), "ADMIN_PORT": str(_port())}
    out = _first_lines(env)
    import json
    app_token = json.loads(state.read_text())["apps"]["agents"]["token"]
    admin_token = (state.parent / "admin-token").read_text().strip()
    assert "broker: app agents" in out, out
    assert app_token not in out and admin_token not in out, out
    assert oct((state.parent / "admin-token").stat().st_mode & 0o777) == "0o600"
    out = _first_lines({**env, "ADMIN_TOKEN": "admin-given-secret"})
    assert "admin-given-secret" not in out and "as given" in out, out
