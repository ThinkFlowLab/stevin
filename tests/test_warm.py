"""kernel/warm.py: a search's warm Lean, its protocol and what stops a session, against a stand-in for Warm.lean."""
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

from kernel.warm import Warm

# Warm.lean's protocol, with the misbehaviour a model's file could cause in the real one, chosen by the file's text
FAKE = r'''
import json, sys, time
headers = []
for line in sys.stdin:
    req = json.loads(line)
    text, nonce = req["text"], req["nonce"]
    head = text.split("\n", 1)[0]
    if headers and head != headers[0]:        # a Lean imports once: other imports are not elaborated here
        print(json.dumps({"done": nonce, "header": "other"}), flush=True)
        continue
    how = "warm" if headers else "cold"
    headers.append(head)
    if "EXIT" in text:
        sys.exit(3)
    if "SLEEP" in text:
        time.sleep(30)
    if "FORGE" in text:
        print(json.dumps({"done": "0" * 32, "header": "warm"}), flush=True)
    print(json.dumps({"severity": "error", "pos": {"line": 2, "column": 0}, "endPos": None, "data": "seen " + text[-8:]}))
    print(json.dumps({"done": nonce, "header": how}), flush=True)
    if "LATE" in text:
        time.sleep(0.2)
        print(json.dumps({"severity": "error", "pos": {"line": 1, "column": 0}, "data": "late"}), flush=True)
'''


class Native:
    def __init__(self):
        self.active, self.stopped = set(), []

    async def stop(self, unit):
        self.stopped.append(unit)


def warm(tmp_path: Path) -> tuple[Warm, Native]:
    server = tmp_path / "fake_warm.py"
    server.write_text(FAKE)
    native = Native()
    spec_for = lambda unit: SimpleNamespace(meta=tmp_path / f"{unit}.json")    # noqa: E731
    return Warm(native, spec_for, max_sessions=2, log=lambda *a: None, argv_for=lambda spec: [sys.executable, str(server)]), native


def test_a_session_answers_file_after_file_with_the_imports_elaborated_once(tmp_path):
    w, native = warm(tmp_path)

    async def go():
        a = await w.elaborate("s1", "import Mathlib\nfile one", 10)
        b = await w.elaborate("s1", "import Mathlib\nfile two", 10)
        c = await w.elaborate("s1", "import Lean\nfile three", 10)
        await w.close()
        return a, b, c
    (rc1, out1, _, how1), (rc2, out2, _, how2), (_, out3, _, how3) = asyncio.run(go())
    assert (how3, out3) == ("other", ""), "other imports: nothing elaborated, the kernel compiles the file cold"
    assert (rc1, how1, rc2, how2) == (1, "cold", 1, "warm"), "an error reported: exit code 1, as a cold Lean"
    assert json.loads(out2.strip())["data"] == "seen file two", "as lean --json prints it, the end marker left out"
    assert not native.active


def test_what_stops_a_session(tmp_path):
    w, native = warm(tmp_path)

    async def go():
        out = {}
        out["exit"] = await w.elaborate("s1", "import Mathlib\nEXIT", 10)
        out["after"] = await w.elaborate("s1", "import Mathlib\nok", 10)       # a new session, cold again
        out["forge"] = await w.elaborate("s2", "import Mathlib\nFORGE", 10)
        out["late"] = await w.elaborate("s3", "import Mathlib\nLATE", 10)
        await asyncio.sleep(0.5)
        out["after late"] = await w.elaborate("s3", "import Mathlib\nok", 10)
        out["slow"] = await w.elaborate("s4", "import Mathlib\nSLEEP", 1)
        sessions = set(w.sessions)
        await w.close()
        return out, sessions
    out, sessions = asyncio.run(go())
    assert out["exit"][0] == 1 and out["after"][0] == 1 and out["after"][3] == "cold"
    assert out["forge"][0] == 1, "an end marker without the request's nonce is no answer"
    assert out["late"][3] == "cold" and out["after late"][2] == 0.0, "output outside a request stops the session"
    assert out["slow"][0] == 124
    assert len(sessions) <= 2, "at most max_sessions live at once"
