"""The pool of REPLs (kernel/repl.py) with the real Lean: a REPL says what a cold Lean says, for one job after another, and
a certificate check that needs the machine alone ends the REPL of the job that asks for it."""
import asyncio

import pytest

from kernel.service import load_config, make_app
from server import bearer
from tests.test_kernel_page import _ready

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)

H = "import Mathlib\n\nnamespace Page\n\n"
FILES = {
    "proved": (H + "theorem a (x : ℝ) (h : 0 < x) : 0 < x ^ 2 := by positivity\n\nend Page\n", ["a"]),
    "refused": (H + "theorem a (x : ℝ) : 0 < x ^ 2 := by positivity\n\nend Page\n", ["a"]),
    "sorry": (H + "theorem a : 1 + 1 = 2 := by sorry\n\nend Page\n", ["a"]),
    "autoImplicit is off": (H + "theorem a (h : 0 < n) : n ≠ 0 := by omega\n\nend Page\n", ["a"]),
    "a name of the file before": (H + "theorem b : 1 + 1 = 2 := a\n\nend Page\n", ["b"]),
    "search": (H + "theorem a (a b : ℕ) (h : a ≤ b) : a < b + 1 := by exact?\n\nend Page\n", ["a"]),
    "notation": (H + "open Nat in\ntheorem a : 3 ! = 6 := by decide\n\nend Page\n", ["a"]),
    "does not parse": (H + "theorem a : := by\n\nend Page\n", ["a"]),
    "other imports": ("import Mathlib.Data.Nat.Basic\n\nnamespace Page\n\ntheorem a : 1 + 1 = 2 := rfl\n\nend Page\n", ["a"]),
}


async def test_a_repl_says_what_a_cold_lean_says_for_one_job_after_another(aiohttp_client):
    app = make_app({**load_config(), "repls": 1, "slots": 4})
    c = await aiohttp_client(app, headers=bearer.headers(load_config()))

    async def ask(body: dict) -> dict:
        r = await c.post("/compile", json=body)
        assert r.status == 200, await r.text()
        d = await r.json()
        if not d["ok"] or "sorryAx" in str(d.get("axioms")):      # the hash of a proof left open holds its file's name, a new one at each compile
            for x in (*(d.get("inspect") or {}).values(), *(d.get("own") or {}).values()):
                for k in [k for k in x if k.lower().endswith("hash")]:
                    del x[k]
        return {k: v for k, v in d.items() if k not in ("seconds", "wall_s")}
    for job in ("one", "two"):
        for what, (source, names) in FILES.items():
            body = {"source": source, "names": names, "inspect": True, "own": True}
            cold = await ask(body)
            warm = await ask({**body, "session": job})
            if what == "does not parse":     # what Lean keeps of such a declaration differs, the error and the verdict do not
                cold, warm = ((d["ok"], d["messages"][0]) for d in (cold, warm))
            assert warm == cold, f"{what}, for job {job}"
        assert (await c.post("/repls", json={"release": job, "driver": "drv"})).status == 200
    pool = (await (await c.get("/info")).json())["repls"]
    assert (pool["started"], pool["reused"], pool["other imports"]) == (1, 1, 2), pool
    assert pool["stopped"] == {}, pool


async def test_a_certificate_check_that_runs_alone_is_not_blocked_by_its_own_jobs_repl(aiohttp_client):
    app = make_app({**load_config(), "repls": 1, "slots": 4})
    c = await aiohttp_client(app, headers=bearer.headers(load_config()))
    k = app["kernel"]
    k.certify_alone = True
    proof = H + "theorem repl_alone : (2 : ℕ) + 2 = 4 := by norm_num\n\nend Page\n"
    import uuid
    name = "CReplAlone" + uuid.uuid4().hex[:8]
    assert (await c.post("/challenges", json={"name": name, "source": proof.replace("by norm_num", "by\n  sorry")})).status == 200
    assert (await (await c.post("/compile", json={"source": proof, "names": ["repl_alone"], "session": "one"})).json())["ok"]
    try:
        r = await asyncio.wait_for(c.post("/certify", json={"name": name, "solution_source": proof, "theorem_names": ["repl_alone"],
                                                            "session": "one"}), 600)
        assert (await r.json())["accepted"], await r.text()
        assert k.repls.stopped["for a certificate check"] == 1
        assert (await (await c.post("/compile", json={"source": proof, "names": ["repl_alone"], "session": "one"})).json())["ok"]
    finally:
        for d in ("Challenges", "Solutions"):
            (k.lean / d / f"{name}.lean").unlink(missing_ok=True)


async def test_a_jobs_files_side_by_side_in_its_repl_say_what_a_cold_lean_says(aiohttp_client):
    """The parallel steps of a plan send their files at once: each is answered as alone, unseen by the others."""
    app = make_app({**load_config(), "repls": 1, "slots": 8, "repl_threads": 4})
    c = await aiohttp_client(app, headers=bearer.headers(load_config()))

    async def ask(body: dict) -> dict:
        r = await c.post("/compile", json=body)
        assert r.status == 200, await r.text()
        d = await r.json()
        if not d["ok"] or "sorryAx" in str(d.get("axioms")):
            for x in (*(d.get("inspect") or {}).values(), *(d.get("own") or {}).values()):
                for k in [k for k in x if k.lower().endswith("hash")]:
                    del x[k]
        return {k: v for k, v in d.items() if k not in ("seconds", "wall_s")}
    cases = [(what, {"source": s, "names": n, "inspect": True, "own": True}) for what, (s, n) in FILES.items()
             if what not in ("does not parse", "other imports", "a name of the file before")]
    cold = [await ask(body) for _, body in cases]
    await ask({**cases[0][1], "session": "one"})                 # the REPL's imports, before the files at once
    warm = await asyncio.gather(*[ask({**body, "session": "one"}) for _, body in cases])
    for (what, _), w, k in zip(cases, warm, cold):
        assert w == k, what
    pool = (await (await c.get("/info")).json())["repls"]
    assert pool["started"] == 1 and pool["stopped"] == {}, pool


async def test_a_jobs_freeze_is_checked_in_its_repl_and_its_challenge_is_certified_cold(aiohttp_client):
    """R-14: a statement frozen in the job's REPL is checked as a build would check it, refused unwritten when it does not
    elaborate, and a proof of it is certified in a project of its own, though the kernel's project never built it."""
    import time
    import uuid
    app = make_app({**load_config(), "repls": 1, "slots": 4})
    c = await aiohttp_client(app, headers=bearer.headers(load_config()))
    k = app["kernel"]
    tag = uuid.uuid4().hex[:8]
    good, bad = "CReplFreeze" + tag, "CReplRefused" + tag
    proof = H + "theorem repl_freeze (x : ℝ) (h : 0 < x) : 0 < x ^ 2 := by positivity\n\nend Page\n"
    try:
        assert (await (await c.post("/compile", json={"source": proof, "names": ["repl_freeze"], "session": "one"})).json())["ok"]
        t0 = time.monotonic()
        r = await c.post("/challenges", json={"name": good, "source": proof.replace("by positivity", "by\n  sorry"), "session": "one"})
        d = await r.json()
        assert r.status == 200 and d["built"] and d["repl"], d
        assert time.monotonic() - t0 < 5, "a freeze in the job's REPL takes no build"
        assert not (k.lean / ".lake" / "build" / "lib" / "lean" / "Challenges" / f"{good}.olean").exists()
        r = await c.post("/challenges", json={"name": bad, "source": H + "theorem t : nonexistent_thing = 1 := by\n  sorry\n\nend Page\n",
                                              "session": "one"})
        d = await r.json()
        assert r.status == 200 and not d["built"] and d["repl"] and "nonexistent_thing" in d["log"], d
        assert not (k.lean / "Challenges" / f"{bad}.lean").exists()
        r = await asyncio.wait_for(c.post("/certify", json={"name": good, "solution_source": proof, "theorem_names": ["repl_freeze"],
                                                            "session": "one"}), 600)
        assert (await r.json())["accepted"], await r.text()
        r = await c.post("/challenges", json={"name": "CReplBadSession" + tag, "source": "import Mathlib\n\ntheorem t : True := by\n  sorry\n",
                                              "session": "no good"})
        assert r.status == 400
    finally:
        for name in (good, bad):
            for d in ("Challenges", "Solutions"):
                f = k.lean / d / f"{name}.lean"
                if f.exists():
                    f.chmod(0o644)
                    f.unlink()
