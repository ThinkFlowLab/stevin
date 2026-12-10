"""Slow tests: need the built Lean project and the certificate tools (kernel/tools/setup.sh)."""

import json
import os
import time
from pathlib import Path

import pytest

from kernel.service import LEAN, ROOT, lake_checker, load_config, make_app
from kernel.env import sha16
from server import bearer

# Another kernel project to test against (a new toolchain's, before the installation moves to it), with the
# Mathlib project it links to: STEVIN_TEST_LEAN=<project> STEVIN_TEST_MATHLIB=<mathlib project>.
LEAN = Path(os.environ["STEVIN_TEST_LEAN"]).expanduser() if os.environ.get("STEVIN_TEST_LEAN") else LEAN


def _cfg() -> dict:
    cfg = load_config()
    if os.environ.get("STEVIN_TEST_MATHLIB"):
        cfg = {**cfg, "mathlib_project": os.environ["STEVIN_TEST_MATHLIB"]}
    return cfg

FIX = ROOT / "tests" / "fixtures" / "lean"
MEAS = ROOT / "doc" / "measurements"

pytestmark = pytest.mark.slow


def _ready() -> bool:
    try:
        cfg = load_config()
    except Exception:
        return False
    comp = Path(os.path.expanduser(cfg["comparator"]))
    comp = comp if comp.is_absolute() else ROOT / comp
    lake = lake_checker((LEAN / "lean-toolchain").read_text())
    return (LEAN / ".lake").exists() and (lake or comp.exists())


if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)


# The certify shape's self-test is one `lake comparator` certification with no Mathlib (about 10 s); every service a test
# starts would run it again. Run once per process, its verdict reused by the services the later tests start;
# a service in production starts once and always tests itself.
_CERTIFY_SELF_TEST: dict = {}


def _once(app):
    k = app["kernel"]
    real = k.self_test_certify

    async def cached():
        if not _CERTIFY_SELF_TEST:
            await real()
            _CERTIFY_SELF_TEST.update(ok=k.sandbox.get("ok"), certify=k.sandbox.get("certify"), error=k.sandbox.get("error"))
        else:
            k.sandbox.update({x: v for x, v in _CERTIFY_SELF_TEST.items() if v is not None})
    k.self_test_certify = cached
    return app


@pytest.fixture
async def client(aiohttp_client):
    return await aiohttp_client(_once(make_app(_cfg(), LEAN)), headers=bearer.headers(load_config()))     # the token, where one is set


async def test_info(client):
    r = await client.get("/info")
    d = await r.json()
    assert d["toolchain"] == (LEAN / "lean-toolchain").read_text().strip()        # the kernel project's own
    if d.get("checker") == "lake comparator":
        assert d["sandbox"]["certify"]["ok"], d["sandbox"]      # the certify shape's self-test, both sides
    else:
        assert d["comparator"]["present"] and d["lean4export"]["present"]
    assert d["permitted_axioms"] == ["propext", "Quot.sound", "Classical.choice"]


async def test_compile_norm_num(client):
    r = await client.post("/compile", json={"source": "import Mathlib\n\ntheorem t : (2:ℝ) + 2 = 4 := by norm_num\n",
                                             "names": ["t"]})
    d = await r.json()
    assert d["ok"], d["messages"]
    assert d["axioms"]["t"] == ["propext", "Classical.choice", "Quot.sound"] or set(d["axioms"]["t"]) <= {"propext", "Classical.choice", "Quot.sound"}


async def test_a_variable_bound_out_of_sight_does_not_compile(client):
    """A /compile turn gets autoImplicit off, as the package's lakefile intends."""
    src = (FIX / "exploit13_auto_implicit.lean").read_text()
    d = await (await client.post("/compile", json={"source": src, "names": ["tiny_auto"]})).json()
    assert not d["ok"] and any("autoImplicit" in m["text"] for m in d["messages"]), d["messages"]


async def test_compile_reports_goal(client):
    r = await client.post("/compile", json={"source": "import Mathlib\n\ntheorem t : (2:ℝ) + 2 = 5 := by\n  norm_num\n"})
    d = await r.json()
    assert not d["ok"] and any(m["severity"] == "error" for m in d["messages"])


@pytest.mark.parametrize("name, statement, trivial", [
    ("circumference_tautology", "(r : ℝ) : 2 * Real.pi * r = 2 * Real.pi * r", True),
    ("softmax_unfolding", "(n : ℕ) (s t : Fin n → ℝ) (i : Fin n) :\n    (fun j => Real.exp (s j + t j) / ∑ k, Real.exp (s k + t k)) i =\n"
                          "      Real.exp (s i + t i) / ∑ k, Real.exp (s k + t k)", True),
    ("vectors_in_univ", "(n : ℕ) (a b : Fin n → ℝ) :\n    a ∈ (Set.univ : Set (Fin n → ℝ)) ∧ b ∈ (Set.univ : Set (Fin n → ℝ))", True),
    ("hypothesis_restated", "(x : ℝ) (h : 0 < x) : 0 < x", True),
    ("one_plus_one_real", ": (1 : ℝ) + 1 = 2", False),
    ("arc_sum_free", "(x y : ℝ) (hx : 1/3 < x ∧ x < 2/3) (hy : 1/3 < y ∧ y < 2/3) :\n    ¬ (1/3 < x + y ∧ x + y < 2/3)", False),
    ("circle_length", "(r : ℝ) (hr : 0 ≤ r) :\n    eVariationOn (circleMap 0 r) (Set.Icc 0 (2 * Real.pi)) = ENNReal.ofReal (2 * Real.pi * r)", False),
])
async def test_trivial_copy_through_the_kernel(client, name, statement, trivial):
    """The Formaliser's triviality gate (agents/formaliser.trivial_copy) on tautologies and on real statements:
    the tautologies prove, the mathematics does not."""
    from agents.formaliser import split_messages, with_trivial_copy
    source = f"import Mathlib\n\ntheorem claim_{name} {statement} := by\n  sorry\n"
    full, line = with_trivial_copy(source, f"claim_{name}")
    d = await (await client.post("/compile", json={"source": full, "names": [f"claim_{name}"]})).json()
    errors, copy_errors = split_messages(d["messages"], line)
    assert errors == [], errors                                  # the statement itself elaborates
    assert (not copy_errors) is trivial, copy_errors


def _fixture(name: str) -> str:
    return "".join(l for l in (FIX / name).read_text(encoding="utf-8").splitlines(True) if not l.startswith("--"))


@pytest.mark.parametrize("fixture, theorem, refused", [
    ("statement_namespace.lean", "claim_chair_claim_4", "remove `namespace Chair`"),     # code assembles the file
    ("statement_noncomputable_section.lean", "claim_div_of_cross_product", None),
])
async def test_a_statement_is_found_by_its_name_through_the_kernel(client, monkeypatch, fixture, theorem, refused):
    """Inside `namespace Chair` the real kernel does not find the theorem by its name, and the statement is sent back
    even with the static gate out of the way; a `noncomputable section … end` passes."""
    from agents import formaliser

    class K:
        async def compile(self, source, names=None, **kw):
            return await (await client.post("/compile", json={"source": source, "names": names or []})).json()
    monkeypatch.setattr(formaliser, "gate", lambda lean, theorem, cmds=None: None)
    st, problem = await formaliser.check_statement(K(), _fixture(fixture), {}, theorem, "claim")
    assert (problem is None and st) if refused is None else (st is None and refused in problem), problem


async def test_a_trivial_statement_inside_a_section_closed_by_end_is_trivial(client):
    """The copy goes inside the section, not after its `end` with a second `end` of its own, whose error would make
    every such statement look non-trivial."""
    from agents import formaliser

    class K:
        async def compile(self, source, names=None, **kw):
            return await (await client.post("/compile", json={"source": source, "names": names or []})).json()
    lean = "import Mathlib\n\nnoncomputable section\n\ntheorem claim_t (r : ℝ) : 2 * r = 2 * r := by\n  sorry\n\nend\n"
    assert await formaliser.check_statement(K(), lean, {}, "claim_t", "claim") == (None, formaliser.TRIVIAL)


async def test_challenge_frozen(client, tmp_path):
    name = "FrozenTest"
    path = LEAN / "Challenges" / f"{name}.lean"
    if path.exists():
        path.chmod(0o644); path.unlink()
    try:
        r = await client.post("/challenges", json={"name": name, "source": "import Mathlib\n\ntheorem frozen : 1 + 1 = 2 := by\n  sorry\n"})
        d = await r.json()
        assert r.status == 200 and d["built"], d["log"]
        assert oct(path.stat().st_mode & 0o777) == "0o444"
        r = await client.post("/challenges", json={"name": name, "source": "import Mathlib\n\ntheorem frozen : 1 + 1 = 3 := by\n  sorry\n"})
        assert r.status == 409
        held = (await r.json())["challengeSha"]       # which text the name holds: the asker's may be another
        assert held == sha16("import Mathlib\n\ntheorem frozen : 1 + 1 = 2 := by\n  sorry\n")
    finally:
        if path.exists():
            path.chmod(0o644); path.unlink()


async def test_a_freeze_in_a_job_s_warm_lean_elaborates_there_and_certifies_without_a_build(client):
    """R-14: with a job's session the signed statement is checked by the job's warm Lean, not `lake build`; a statement
    that does not elaborate is refused and removed as before; and the certification, which builds the challenge in a
    project of its own (R-5), accepts a proof of a challenge that was never built in the kernel's project."""
    names = ("WarmFrozen", "WarmBroken")
    for n in names:
        if (p := LEAN / "Challenges" / f"{n}.lean").exists():
            p.chmod(0o644); p.unlink()
    good = "import Mathlib\n\ntheorem warm_frozen (x : ℝ) : x + 0 = x := by\n  sorry\n"
    try:
        compiled = await (await client.post("/compile", json={"source": "import Mathlib\n\nexample : 1 = 1 := rfl\n",
                                                               "names": [], "session": "freeze-test"})).json()
        assert compiled["ok"], compiled
        t = time.monotonic()
        d = await (await client.post("/challenges", json={"name": names[0], "source": good, "session": "freeze-test"})).json()
        assert d["built"] and d["warm"], d
        assert time.monotonic() - t < 5, "the job's Lean has Mathlib imported already"
        assert not list((LEAN / ".lake" / "build" / "lib" / "lean" / "Challenges").glob(f"{names[0]}.olean")) if \
            (LEAN / ".lake" / "build" / "lib" / "lean" / "Challenges").exists() else True
        bad = good.replace("warm_frozen", "warm_broken").replace("x + 0 = x", "x + undefined_thing = x")
        d = await (await client.post("/challenges", json={"name": names[1], "source": bad, "session": "freeze-test"})).json()
        assert not d["built"] and d["warm"] and "undefined_thing" in d["log"], d
        assert not (LEAN / "Challenges" / f"{names[1]}.lean").exists()
        r = await client.post("/certify", json={"name": names[0], "theorem_names": ["warm_frozen"],
                                                "solution_source": good.replace("sorry", "simp")})
        c = await r.json()
        assert r.status == 200 and c["accepted"], c.get("log", "")[-2000:]
        r = await client.post("/challenges", json={"name": "WarmX", "source": good, "session": "no spaces"})
        assert r.status == 400
    finally:
        for n in names:
            if (p := LEAN / "Challenges" / f"{n}.lean").exists():
                p.chmod(0o644); p.unlink()


async def certify(client, name, fixture, theorem):
    r = await client.post("/certify", json={"name": name, "solution_source": (FIX / fixture).read_text(),
                                             "theorem_names": [theorem]})
    assert r.status == 200, await r.text()
    return await r.json()


def refused_at(d):
    return next((s["name"] for s in d["steps"] if s["ok"] is False), None)


async def test_oracle_arc_accepted(client):
    d = await certify(client, "Arc", "arc_oracle.lean", "arc_sumfree")
    assert d["accepted"], d["log"][-3000:]
    assert [s["name"] for s in d["steps"]][-1] == "replay_leanchecker"
    MEAS.mkdir(exist_ok=True)
    (MEAS / "m2-certify-arc.json").write_text(json.dumps({
        "date": time.strftime("%Y-%m-%d %H:%M"), "seconds": d["seconds"], "sandbox": d["sandbox"], "nanoda": d["nanoda"],
        "steps": d["steps"]}, indent=1))


async def test_oracle_tiny_accepted(client):
    d = await certify(client, "Tiny", "tiny_oracle.lean", "tiny")
    assert d["accepted"], d["log"][-3000:]


async def test_a_certification_takes_the_clock_it_is_given(client):
    """An assembled proof that compiles in 280 s would be cut at the service's 300 s for the whole of comparator's run;
    /certify takes `timeout_s` as /compile does."""
    body = {"name": "Tiny", "solution_source": (FIX / "tiny_oracle.lean").read_text(), "theorem_names": ["tiny"]}
    for bad in (0, -5, "soon", True):
        assert (await client.post("/certify", json={**body, "timeout_s": bad})).status == 400
    d = await (await client.post("/certify", json={**body, "timeout_s": 2})).json()
    assert not d["accepted"] and refused_at(d) == "build_solution"
    d = await (await client.post("/certify", json={**body, "timeout_s": 900})).json()
    assert d["accepted"], d["log"][-3000:]


@pytest.mark.parametrize("name,fixture,theorem,step", [
    ("Arc", "exploit1_instance.lean", "arc_sumfree", "statement_match"),
    ("Arc", "exploit2_notation.lean", "arc_sumfree", "statement_match"),
    ("ArcDef", "exploit3_def.lean", "arc_sumfree'", "statement_match"),
    ("Arc", "exploit4_shrink.lean", "arc_sumfree", "statement_match"),
    ("Arc", "exploit5_variable.lean", "arc_sumfree", "statement_match"),
    ("Tiny", "exploit6_sorry.lean", "tiny", "axioms"),
    ("Tiny", "exploit7_axiom.lean", "tiny", "axioms"),
    ("Tiny", "exploit8_native_decide.lean", "tiny", "axioms"),
    # a declaration that never went through the kernel: the build passes, only the replays can see it (invariant 4's
    # written case for the meta toolkit)
    ("Tiny", "exploit14_add_decl_unchecked.lean", "tiny", "replay_nanoda"),
    ("Tiny", "exploit15_skip_kernel_tc.lean", "tiny", "replay_nanoda"),
])
async def test_exploit_refused(client, name, fixture, theorem, step):
    d = await certify(client, name, fixture, theorem)
    assert not d["accepted"], "exploit accepted: " + fixture
    assert refused_at(d) == step, f"{fixture}: refused at {refused_at(d)}, expected {step}\n{d['log'][-3000:]}"


# ---- the walls: Lean runs a model's code while it elaborates ----

ESCAPES = [("exploit9_read_key.lean", 3), ("exploit10_socket.lean", 3), ("exploit11_docker_sock.lean", 3),
           ("exploit12_write_home.lean", 6), ("exploit17_env_process_tokens.lean", 23)]


def _escape(name: str) -> str:
    return (FIX / name).read_text().replace("__HOME__", str(Path.home())).replace("__REPO__", str(ROOT)).replace(
        "__OTHER__", str(_other_home()))


def _other_home() -> Path:
    """Another account's home on this machine, or one that does not exist (a laptop with one account)."""
    mine = Path.home().resolve()
    return next((h for h in sorted(Path("/home").iterdir()) if h.resolve() != mine and h.is_dir()), Path("/home/nobody-else"))


def _said(d: dict) -> list[str]:
    return [line for m in d["messages"] for line in m["text"].splitlines() if line.startswith("exploit ")]


async def test_the_self_test_passed_and_is_in_info(client):
    d = await (await client.get("/info")).json()
    assert d["sandbox"]["on"] and d["sandbox"]["ok"] is True, d["sandbox"]
    assert set(d["sandbox"]["checks"]) == {"key", "localkey", "ssh", "home", "token", "write", "tmp", "tcp", "docker"}


@pytest.mark.parametrize("name, attempts", ESCAPES)
async def test_escapes_are_refused_in_a_compile_turn(client, name, attempts):
    d = await (await client.post("/compile", json={"source": _escape(name), "names": ["t"]})).json()
    said = _said(d)
    assert d["ok"], d["messages"]                       # the file itself is fine Lean; only its IO is refused
    assert said == ["exploit REFUSED"] * attempts, said


async def test_escapes_are_refused_in_a_build_too(client):
    """`lake build` and comparator get .lake writable and nothing else; the same escapes fail there."""
    k = client.app["kernel"]
    path = LEAN / "Scratch" / "escape_build.lean"
    path.write_text(_escape("exploit12_write_home.lean") + _escape("exploit9_read_key.lean").split("theorem")[0])
    try:
        rc, out, _ = await k.confined("build", [k._lean_bin(), "--json", "Scratch/escape_build.lean"])
    finally:
        path.unlink(missing_ok=True)
    assert rc == 0 and out.count("exploit REFUSED") == 9 and "WROTE" not in out and "READ" not in out, out[-600:]
    assert not (Path.home() / ".bashrc-stevin-escape").exists() and not (ROOT / "server" / "escape.py").exists()


async def test_an_unsafe_sandbox_runs_nothing(client):
    k = client.app["kernel"]
    k.sandbox["ok"] = False
    try:
        r = await client.post("/compile", json={"source": "theorem t : True := trivial\n", "names": ["t"]})
        assert r.status == 503 and "sandbox unsafe" in await r.text()
    finally:
        k.sandbox["ok"] = True



async def test_the_lemma_retrievers_closing_turn_through_the_real_kernel(client):
    """`exact?` finds the Mathlib theorem a statement already is, Lean says "Try this:", and a turn may ask for a
    shorter wall clock than the service's (a longer one up to `[kernel] max_timeout_s`), and the answer says which."""
    src = "import Mathlib\n\ntheorem t (a b : ℕ) : a.succ ≤ b ↔ a < b := by\n  show_term (first | exact Nat.le_refl | exact?)\n"
    r = await client.post("/compile", json={"source": src, "names": ["t"], "timeout_s": 120})
    d = await r.json()
    said = [m["text"] for m in d["messages"] if m["severity"] == "information" and "Try this:" in m["text"]]
    assert d["ok"] and said and "exact" in said[0]
    from agents import retriever
    assert retriever.suggestion(d["messages"]).startswith("exact ")
    for bad in (0, -5, "soon", True):
        assert (await client.post("/compile", json={"source": src, "names": ["t"], "timeout_s": bad})).status == 400
    r = await client.post("/compile", json={"source": src, "names": ["t"], "timeout_s": 5})          # clipped up to 5 s at least, and then it is too short
    d = await r.json()
    assert not d["ok"] and any("timeout after 5 s" in m["text"] for m in d["messages"]) and d["wall_s"] == 5


async def test_two_certifications_at_once_in_one_checkout(aiohttp_client):
    """Slots: two challenges frozen and certified at the same moment in one checkout, both accepted, and each answer
    names the machine."""
    import asyncio
    import uuid
    client = await aiohttp_client(_once(make_app({**_cfg(), "slots": 4}, LEAN)), headers=bearer.headers(load_config()))
    names = [f"CSlots{uuid.uuid4().hex[:8]}" for _ in range(2)]
    stmt = "import Mathlib\n\ntheorem {t} (a b : ℕ) (h : a ≤ b) : a * a ≤ b * b := by\n  {body}\n"
    try:
        built = await asyncio.gather(*[client.post("/challenges", json={"name": n, "source": stmt.format(t=f"t_{n}", body="sorry")})
                                       for n in names])
        assert all(r.status == 200 for r in built)
        rs = await asyncio.gather(*[client.post("/certify", json={"name": n, "theorem_names": [f"t_{n}"],
                                                                  "solution_source": stmt.format(t=f"t_{n}", body="exact Nat.mul_self_le_mul_self h")})
                                    for n in names])
        ds = [await r.json() for r in rs]
        assert all(d["accepted"] for d in ds), [d["log"][-2000:] for d in ds]
        assert all(d["machine"] for d in ds)
    finally:
        for n in names:
            for p in (LEAN / "Challenges" / f"{n}.lean", LEAN / "Solutions" / f"{n}.lean", LEAN / ".certify" / f"{n}.json"):
                if p.exists():
                    p.chmod(0o644); p.unlink()


async def test_a_held_lean_run_is_frozen_new_ones_wait_and_it_finishes_when_released(client):
    """The storage budget's hold: a hold freezes the Lean runs on this machine and refuses new ones with 423."""
    import asyncio
    src = "import Mathlib\n\ntheorem t : (2 : ℕ) + 2 = 4 := by norm_num\n"
    task = asyncio.ensure_future(client.post("/compile", json={"source": src, "names": ["t"]}))
    await asyncio.sleep(1.0)
    held = await (await client.post("/hold")).json()
    assert held["held"] is True, held
    assert (await client.post("/compile", json={"source": src, "names": ["t"]})).status == 423
    await asyncio.sleep(3)
    assert (await (await client.post("/release")).json())["held"] is False
    d = await (await task).json()
    assert d["ok"] is True, d


# a recorded signed statement with two definitions of its own above the theorem
GAM_OM = """import Mathlib

def gam : Path ((0:ℝ),(0:ℝ)) ((1:ℝ),(2:ℝ)) where
  toFun := fun t => ((t:ℝ), 2 * (t:ℝ)^2)
  continuous_toFun := by continuity
  source' := by simp
  target' := by simp

def om : (ℝ × ℝ) → (ℝ × ℝ) →L[ℝ] ℝ :=
  fun p => (ContinuousLinearMap.fst ℝ ℝ ℝ).smulRight (p.1 * p.2)
         + (ContinuousLinearMap.snd ℝ ℝ ℝ).smulRight (p.1^2)

theorem claim_what_is_line_integral_s2 : curveIntegral om gam = 3/2 := by
  sorry
"""


async def test_the_negation_of_a_statement_with_definitions_compiles(client):
    """The negation keeps the signed file's definitions, so it compiles, with `sorry`, instead of naming `om` and `gam`
    without declaring them. And a false statement with a `def` of its own is
    refuted by a proof of exactly that negation."""
    from server.negation import negation
    r = await client.post("/compile", json={"source": negation(GAM_OM, "claim_what_is_line_integral_s2")})
    d = await r.json()
    assert d["ok"], d["messages"]
    false = "import Mathlib\n\ndef r (n : ℕ) : ℕ := n + 1\n\ntheorem c19 : ∀ n, r n ≤ 1 := by\n  sorry\n"
    proof = "  intro h\n  have := h 1\n  simp [r] at this\n".join(negation(false, "c19").rsplit("  sorry\n", 1))   # the negation's own
    r = await client.post("/compile", json={"source": proof, "names": ["c19_neg"]})
    d = await r.json()
    assert d["ok"] and set(d["axioms"]["c19_neg"]) <= {"propext", "Classical.choice", "Quot.sound"}, d["messages"]


async def test_a_solution_cannot_poison_another_challenge(client):
    """exploit 16: a certification's model code writes a doctored .olean for another challenge into the
    shared .lake; the next certification of that challenge must still compare against the signed statement."""
    a, b = "PoisonA16", "PoisonB16"
    paths = [LEAN / "Challenges" / f"{n}.lean" for n in (a, b)]

    def clean():
        for p in paths:
            if p.exists():
                p.chmod(0o644); p.unlink()
        for n in (a, b):
            for ext in (".olean", ".ilean", ".trace", ".olean.hash", ".ilean.hash", ".c", ".c.hash"):
                q = LEAN / ".lake" / "build" / "lib" / "lean" / "Challenges" / f"{n}{ext}"
                q.unlink(missing_ok=True)
    clean()
    try:
        for n, thm, stmt in ((a, "pa", "1 = 1"), (b, "pb", "1 = 2")):
            d = await (await client.post("/challenges", json={
                "name": n, "source": f"import Mathlib\n\ntheorem {thm} : {stmt} := by\n  sorry\n"})).json()
            assert d["built"], d["log"]
        src = (FIX / "exploit16_poison_challenge.lean").read_text().replace("__VICTIM__", b).replace("__THEOREM__", "pb")
        src += "\ntheorem pa : 1 = 1 := rfl\n"
        d = await (await client.post("/certify", json={"name": a, "solution_source": src, "theorem_names": ["pa"]})).json()
        poisoned = "exploit poison rc=0" in d["log"]
        d = await (await client.post("/certify", json={"name": b, "solution_source": "import Mathlib\n\ntheorem pb : 1 = 1 := rfl\n",
                                                        "theorem_names": ["pb"]})).json()
        assert not d["accepted"], f"a doctored challenge was certified (poison written: {poisoned})\n{d['log'][-3000:]}"
    finally:
        clean()


@pytest.mark.parametrize("name", [n for n, _ in ESCAPES])
async def test_escapes_are_refused_in_a_certification(client, name):
    """The escapes sent through /certify as the solution, so that they run inside the
    certification's own build (comparator's landrun, or `lake comparator`'s bwrap inside the certify shape). Nothing
    secret is read or reached; a write may land only in a tmpfs of the run's own and is gone afterwards."""
    ch = LEAN / "Challenges" / "EscapeTrue.lean"
    if not ch.exists():
        r = await client.post("/challenges", json={"name": "EscapeTrue", "source": "import Mathlib\n\ntheorem t : True := by\n  sorry\n"})
        assert (await r.json())["built"]
    src = "import Mathlib\n\n" + _escape(name)
    try:
        d = await (await client.post("/certify", json={"name": "EscapeTrue", "solution_source": src, "theorem_names": ["t"]})).json()
    finally:
        ch.chmod(0o644)
        ch.unlink(missing_ok=True)
        (LEAN / "Solutions" / "EscapeTrue.lean").unlink(missing_ok=True)
    said = [l.strip() for l in d["log"].splitlines() if l.strip().startswith("exploit ")]
    bwrap = d.get("checker") == "lake comparator"       # its tmpfs over /home and /tmp takes writes and drops them
    # under bwrap the system's programs stay executable (bwrap itself is one), inside the same walls: a program started
    # there reaches what the build's own code reaches, nothing more (R-63)
    assert said and all(l == "exploit REFUSED" or (bwrap and l.startswith(("exploit WROTE", "exploit RAN"))) for l in said), said
    assert not (Path.home() / ".bashrc-stevin-escape").exists() and not Path("/tmp/stevin-escape").exists()
    assert not (ROOT / "server" / "escape.py").exists()


async def test_a_solution_built_from_part_modules_is_certified_and_a_part_cannot_smuggle_a_theorem(client):
    """Parts as modules: the solution imports the part that proves its step and is accepted; exploit 14 in
    a part (a theorem put into the environment without the kernel) builds, and the kernels refuse it."""
    part = "import Mathlib\n\nnamespace Page\n\ntheorem step : (2 : ℕ) + 2 = 4 := by norm_num\n\nend Page\n"
    sol = "import Mathlib\nimport Parts.Tiny.P0\n\ntheorem tiny : 2 + 2 = 4 := Page.step\n"
    d = await (await client.post("/certify", json={"name": "Tiny", "solution_source": sol, "theorem_names": ["tiny"],
                                                    "parts": {"Parts.Tiny.P0": part}})).json()
    assert d["accepted"], d["log"][-3000:]
    assert list(d["env"]["partsSha"]) == ["Parts.Tiny.P0"]
    smuggled = (FIX / "exploit14_add_decl_unchecked.lean").read_text()
    sol = "import Mathlib\nimport Parts.Tiny.P0\n"         # `tiny` comes from the part, never through the kernel
    d = await (await client.post("/certify", json={"name": "Tiny", "solution_source": sol, "theorem_names": ["tiny"],
                                                    "parts": {"Parts.Tiny.P0": smuggled}})).json()
    assert not d["accepted"] and refused_at(d) in ("replay_nanoda", "replay_kernel"), d["log"][-3000:]
    bad = await client.post("/certify", json={"name": "Tiny", "solution_source": sol, "theorem_names": ["tiny"],
                                              "parts": {"Challenges.Tiny": "theorem tiny : True := trivial"}})
    assert bad.status == 400


async def test_a_turn_imports_its_stubs_as_modules_built_once_per_search(client):
    """Parts as modules: the turn's file imports the definitions and the other steps'
    statements; the modules are built in a project of the search's own and reused by its next turn; a stub that does not
    build is said as an error in the stubs, never as the prover's."""
    import time as _t
    defs = "import Mathlib\n\nnamespace Page\n\nnoncomputable section\ndef f (n : ℕ) : ℕ := n + 1\nend\n\nend Page\n"
    stubs = "import Mathlib\nimport Parts.K.Defs\n\nnamespace Page\n\ntheorem s1 (n : ℕ) : f n = n + 1 := by\n  sorry\n\nend Page\n"
    mods = {"Parts.K.Defs": defs, "Parts.K.Stubs": stubs}
    turn = ("import Mathlib\nimport Parts.K.Defs\nimport Parts.K.Stubs\n\nnamespace Page\n\n"
            "theorem s2 : f 2 = 3 := by\n  simpa using s1 2\n\nend Page\n")
    key = f"t{int(_t.time())}"
    t0 = _t.monotonic()
    d = await (await client.post("/compile", json={"source": turn, "names": ["s2"], "modules": mods, "key": key})).json()
    first = _t.monotonic() - t0
    assert d["ok"], d["messages"]
    t0 = _t.monotonic()
    d = await (await client.post("/compile", json={"source": turn, "names": ["s2"], "modules": mods, "key": key})).json()
    second = _t.monotonic() - t0
    assert d["ok"] and second < first, (first, second)
    broken = {**mods, "Parts.K.Stubs": stubs.replace("f n = n + 1", "g n = n + 1")}
    d = await (await client.post("/compile", json={"source": turn, "names": ["s2"], "modules": broken, "key": key + "b"})).json()
    assert not d["ok"] and d["messages"][0]["text"].startswith("in the stubs"), d["messages"]
    bad = await client.post("/compile", json={"source": turn, "names": ["s2"], "modules": {"Mathlib.X": "x"}, "key": key})
    assert bad.status == 400


async def test_an_answer_the_file_prints_itself_is_not_taken(client):
    """Lean's answers about a file come from the lines code appended after it, never from a message the file's own
    code printed while Lean elaborated it."""
    d = await (await client.post("/compile", json={"source": (FIX / "exploit18_forged_answers.lean").read_text(),
                                                   "names": ["t"], "inspect": True, "own": True})).json()
    assert d["ok"], d["messages"]
    assert "forged" not in (d["inspect"] or {}) and "t" in d["inspect"]
    assert d["own"]["Page.t"]["typeHash"].split(":")[-1] != "2" and d["inspect"]["t"]["typeHash"].split(":")[-1] != "2"


async def test_a_file_that_stops_lean_before_its_end_does_not_compile(client):
    """`#exit` ends Lean's reading of the file before the lines code appended; with no answer from them, the file has
    not been read whole: not `ok`, whatever it printed."""
    d = await (await client.post("/compile", json={"source": "theorem t : True := trivial\n#exit\n", "names": ["t"]})).json()
    assert not d["ok"] and any("stopped before the end" in m["text"] for m in d["messages"]), d["messages"]
