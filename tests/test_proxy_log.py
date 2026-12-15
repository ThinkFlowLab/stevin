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
            if n_wait in line:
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


def test_a_client_that_hangs_up_leaves_no_traceback_and_every_line_is_dated(tmp_path):
    import re
    import struct
    state = tmp_path / "state" / "broker-state.json"
    (tmp_path / "consent.toml").write_text("[consent]\nmodels = true\n")
    proxy_port = _port()
    env = {**os.environ, "UPSTREAM": "http://127.0.0.1:9/api", "API_TOKEN": "test-not-a-key", "STATE_PATH": str(state),
           "CONSENT_FILE": str(tmp_path / "consent.toml"), "APPS": "agents", "BIND": "127.0.0.1",
           "PROXY_PORT": str(proxy_port), "ADMIN_PORT": str(_port())}
    p = subprocess.Popen([sys.executable, str(ROOT / "proxy" / "broker.py")], env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    try:
        lines = []
        end = time.time() + 20
        while time.time() < end and not any("broker: app agents" in x for x in lines):
            lines.append(p.stdout.readline())
        for _ in range(3):              # a request line begun, then a reset (RST, not FIN) while the server reads it
            c = socket.create_connection(("127.0.0.1", proxy_port))
            c.sendall(b"GET /v1/models HTTP/1.1\r\nHost: x")
            c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            c.close()
        time.sleep(1)
    finally:
        p.kill()
        out, _ = p.communicate()
    text = "".join(lines) + out
    assert "Traceback" not in text and "ConnectionResetError" not in text, text
    assert all(re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d broker: ", x) for x in text.splitlines() if x.strip()), text
