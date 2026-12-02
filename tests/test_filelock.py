"""The file locks of the central log, the consent and the providers (`server/filelock.py`): a second process waits while
one holds the lock, with `flock` here and with `msvcrt.locking` where `fcntl` does not exist (Windows). This machine has
`fcntl`, so the second case runs in processes where `import fcntl` fails and `msvcrt` is a stand-in with Windows'
semantics (one byte from the file's position; LK_LOCK gives up after ten tries with EDEADLK), built on POSIX record
locks. It shows the modules import and the lock's logic excludes; it is not a run on Windows."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

NO_FCNTL = """
import errno, sys, time, types
import fcntl as _posix
msvcrt = types.ModuleType("msvcrt")
msvcrt.LK_UNLCK, msvcrt.LK_LOCK, msvcrt.LK_NBLCK = 0, 1, 2
def _locking(fd, mode, n):
    if mode == msvcrt.LK_UNLCK:
        _posix.lockf(fd, _posix.LOCK_UN, n, 0, 1)
        return
    for _ in range(10 if mode == msvcrt.LK_LOCK else 1):
        try:
            _posix.lockf(fd, _posix.LOCK_EX | _posix.LOCK_NB, n, 0, 1)
            return
        except OSError:
            time.sleep(0.02)
    raise OSError(errno.EDEADLK, "Resource deadlock avoided")
msvcrt.locking = _locking
sys.modules["msvcrt"] = msvcrt
sys.modules.pop("fcntl", None)
class _NoFcntl:
    def find_spec(self, name, path=None, target=None):
        if name == "fcntl":
            raise ImportError("No module named 'fcntl'")
sys.meta_path.insert(0, _NoFcntl())
"""

HOLD = """
import sys
from server.filelock import held
with held(sys.argv[1]):
    print("held", flush=True)
    sys.stdin.readline()
"""

WAIT = """
import sys
from server.filelock import held
print("trying", flush=True)
with held(sys.argv[1]):
    print("got", flush=True)
"""


def _run(code, *args, **kw):
    return subprocess.Popen([sys.executable, "-c", code, *map(str, args)], cwd=ROOT, text=True, stdout=subprocess.PIPE, **kw)


def _excludes(prelude: str, lock: Path) -> None:
    holder = _run(prelude + HOLD, lock, stdin=subprocess.PIPE)
    waiter = None
    try:
        assert holder.stdout.readline().strip() == "held"
        waiter = _run(prelude + WAIT, lock)
        assert waiter.stdout.readline().strip() == "trying"
        with pytest.raises(subprocess.TimeoutExpired):      # longer than LK_LOCK's ten tries of the stand-in: held() waits on
            waiter.wait(timeout=0.6)
        holder.stdin.write("\n")
        holder.stdin.flush()
        assert holder.wait(timeout=10) == 0
        out, _ = waiter.communicate(timeout=10)
        assert out.strip() == "got" and waiter.returncode == 0
    finally:
        for p in (holder, waiter):
            if p is not None and p.poll() is None:
                p.kill()


def test_the_lock_excludes_a_second_process_with_flock(tmp_path):
    _excludes("", tmp_path / "x.lock")


def test_the_lock_excludes_a_second_process_without_fcntl(tmp_path):
    _excludes(NO_FCNTL, tmp_path / "x.lock")


def test_the_three_modules_import_and_write_without_fcntl(tmp_path):
    code = NO_FCNTL + """
import importlib, os, sys
for name in ("server.filelock", "server.stevinlog", "server.consent", "server.providers"):
    importlib.import_module(name)
from server import consent, filelock, stevinlog
assert filelock.fcntl is None and "fcntl" not in sys.modules
stevinlog.write("one line", level="error")
now = consent.save({"models": True}, path=__import__("pathlib").Path(sys.argv[1]) / "consent.toml", who="test")
assert now["models"] is True
print("ok", flush=True)
"""
    env = {"PATH": "/usr/bin:/bin", "STEVIN_LOG": str(tmp_path / "stevin.jsonl"),
           "STEVIN_ZONE": str(tmp_path / "none.toml")}
    p = subprocess.run([sys.executable, "-c", code, str(tmp_path)], cwd=ROOT, text=True, capture_output=True, env=env, timeout=60)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == "ok"
    assert '"msg": "one line"' in (tmp_path / "stevin.jsonl").read_text()
