"""The certify part of the kernel's self-test (R-63): the probes go through one `lake comparator` run, whatever
`[kernel] paranoid` says, and import nothing, so that a start does not read Mathlib's .olean files once per build and
run. Whether the walls refuse every probe is the slow suite's (tests/test_kernel_service.py)."""

from kernel.service import Kernel

CFG = {"comparator": "kernel/tools/none/a/b/c/comparator", "lean4export": "x", "landrun": "/nonexistent/landrun",
       "nanoda": "/nonexistent/nanoda", "mathlib_project": "/nonexistent", "sandbox": False, "paranoid": True}


async def test_the_certify_self_test_is_one_run_of_files_that_import_nothing(tmp_path):
    for d in ("Scratch", "Challenges", "Solutions"):
        (tmp_path / d).mkdir()
    (tmp_path / "lean-toolchain").write_text("leanprover/lean4:v4.33.0-rc2\n")   # no lake checker: no Lean asked at construction
    k = Kernel(CFG, tmp_path)
    k.checker, k.paranoid = "lake", True                # a certification of a proof runs the five kernels
    seen = {}

    async def certify(name, solution, names, timeout=None, parts=None, paranoid=None):
        seen.update(challenge=(tmp_path / "Challenges" / f"{name}.lean").read_text(), solution=solution, paranoid=paranoid)
        return {"accepted": True, "log": ""}
    k._certify = certify
    await k.self_test_certify()
    assert seen["paranoid"] is False
    assert not any(line.startswith("import ") for f in ("challenge", "solution") for line in seen[f].splitlines())
    assert "probe c-key" in seen["challenge"] and "probe key" in seen["solution"]
    assert k.sandbox["ok"] is False                     # no probe's output: fails closed
