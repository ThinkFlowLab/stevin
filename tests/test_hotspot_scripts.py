"""The hotspot how-to's scripts (doc/how-to/tablet-hotspot.md): the Linux one prints every command before it runs it,
runs none under --dry-run, and touches only its own connection; tablet.sh no longer writes the server's binding,
which the door does (server/door.py)."""
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def fake_nmcli(tmp_path):
    """An nmcli that knows one Wi-Fi adapter and records every call."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    log = tmp_path / "calls"
    (bin_ / "nmcli").write_text(f"#!/bin/sh\necho \"$*\" >> {log}\n"
                                "case \"$*\" in *'device status'*) echo 'wlp2s0:wifi';; esac\n")
    (bin_ / "nmcli").chmod(0o755)
    return {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"}, log


def test_the_linux_hotspot_prints_its_command_and_runs_nothing_under_dry_run(tmp_path):
    env, log = fake_nmcli(tmp_path)
    r = subprocess.run(["bash", str(ROOT / "scripts/tablet/hotspot-linux.sh"), "up", "--dry-run"], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "+ nmcli device wifi hotspot ifname wlp2s0 con-name stevin-hotspot" in r.stdout
    assert "hotspot" not in log.read_text()                     # only the adapter was asked for


def test_the_linux_hotspot_undoes_only_its_own_connection(tmp_path):
    env, log = fake_nmcli(tmp_path)
    r = subprocess.run(["bash", str(ROOT / "scripts/tablet/hotspot-linux.sh"), "down"], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    calls = log.read_text().splitlines()
    assert "connection down stevin-hotspot" in calls and "connection delete stevin-hotspot" in calls


def test_tablet_sh_leaves_the_binding_to_the_door():
    text = (ROOT / "scripts/tablet.sh").read_text()
    assert 'host = "0.0.0.0"' not in text and "certs.py" not in text
    assert "door names add" in text and "-Ports \"$TLS_PORT\"" in text
