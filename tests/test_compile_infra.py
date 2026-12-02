"""A compile's own failure is not a verdict on the file: the kernel says which it is (`infra`), the agents run it
again once, and nothing that reads Lean's errors to the prover blames the stubs for what is not in them."""

import asyncio

from agents import assemble, well_formed
from kernel.certificate import CompileResult, Message
from kernel.service import MISSING_OLEAN, build_errors
from tests.test_kernel_slots import kernel


def test_lake_s_errors_in_a_module_are_said_as_the_stubs_with_their_module_and_line():
    out = "✖ [3/4] Building Parts.A.Stubs\nerror: ././Parts/A/Stubs.lean:12:4: unknown identifier 'x'\nerror: build failed"
    assert [m.text for m in build_errors(out)] == ["in the stubs (Parts.A.Stubs, line 12): unknown identifier 'x'"]
    assert build_errors("error: no configuration file with a supported extension\nerror: build failed") == []


def test_a_missing_object_file_is_the_run_s_own_failure():
    said = ("object file /w/.glue-lean/.runs/compile-a1/.lake/build/lib/lean/Parts/AAB1D863AE12D/Stubs.olean of module "
            "Parts.AAB1D863AE12D.Stubs does not exist")
    assert MISSING_OLEAN.search(said) and not MISSING_OLEAN.search("unknown identifier 'Stubs'")
    assert CompileResult(ok=False, infra="olean").as_dict()["infra"] == "olean"
    assert "infra" not in CompileResult(ok=True).as_dict()


async def test_a_build_that_fails_without_an_error_in_the_stubs_is_the_kernel_s_own(tmp_path):
    k = kernel(tmp_path, 2)
    (tmp_path / "lakefile.toml").write_text("")

    async def exec_(shape, argv, **kw):
        return (1, "error: no configuration file with a supported extension\nerror: build failed", 0.1) if argv[:2] == ["lake", "build"] \
            else (0, "", 0.1)
    k.exec = exec_
    got = (await k.compile("import Parts.T.Stubs", [], modules={"Parts.T.Stubs": "theorem s : True := trivial"}, key="k")).as_dict()
    assert got["infra"] == "build" and got["messages"][0]["text"].startswith("the kernel could not build the stubs")

    async def lean_error(shape, argv, **kw):
        return (1, "error: ././Parts/T/Stubs.lean:1:8: unknown identifier 'y'\nerror: build failed", 0.1) if argv[:2] == ["lake", "build"] \
            else (0, "", 0.1)
    k.exec = lean_error
    got = (await k.compile("import Parts.T.Stubs", [], modules={"Parts.T.Stubs": "theorem s : y := trivial"}, key="k")).as_dict()
    assert "infra" not in got and got["messages"][0]["text"] == "in the stubs (Parts.T.Stubs, line 1): unknown identifier 'y'"


def test_only_an_error_in_a_stub_module_is_said_as_the_stubs():
    # an error on a line code wrote is not the stubs', nor is one with no line
    lmap = [0, 0, 1, 2, 0]                           # imports and `namespace Page` by code, two lines of the prover's, `end Page`
    errs = [{"line": 3, "text": "type mismatch"},
            {"line": 0, "text": "in the stubs (Parts.A.Stubs, line 4): unknown identifier 'x'"},
            {"line": 5, "text": "invalid 'end', insufficient scopes"},
            {"line": 0, "text": "timeout after 600 s"}]
    got = assemble.map_errors(errs, lmap)
    assert got[0] == {"line": 1, "text": "type mismatch"}
    assert got[1]["text"].startswith("in the stubs (Parts.A.Stubs")
    assert got[2]["text"].startswith(assemble.AROUND) and "stubs of the earlier" not in got[2]["text"]
    assert got[3]["text"] == "the compile, not a line of your file: timeout after 600 s"


def test_acceptance_runs_a_compile_the_kernel_failed_on_its_own_once_more(monkeypatch):
    from agents import leanfile
    calls = []

    class K:
        async def compile(self, source, names=(), **kw):
            if not names:                            # the outline program
                return {"messages": []}
            calls.append(kw.get("modules") is not None)
            return {"ok": False, "messages": [{"severity": "error", "line": 0, "text": "object file … does not exist"}],
                    "axioms": {}, "infra": "olean"}
    monkeypatch.setattr(well_formed.outline, "parse", lambda msgs: {0: []})
    monkeypatch.setattr(leanfile, "normalise", lambda *a, **kw: type("P", (), {"options": {}})())
    monkeypatch.setattr(leanfile, "render_part", lambda p: "import Mathlib\n\nnamespace Page\n\ntheorem t : True := trivial\n\nend Page\n")
    monkeypatch.setattr(assemble, "compose_modules", lambda *a, **kw: ("import Parts.A.Stubs", {"Parts.A.Stubs": "x"}, [0]))
    said = []
    got = asyncio.run(well_formed.accept(K(), "import Mathlib\n\nnamespace Page\n\ntheorem t : True := trivial\n\nend Page\n",
                                         {"lean": "", "theorem": "t"}, "t", stubs=[{"theorem": "s", "lean": "theorem s : True"}],
                                         log=said.append))
    assert got == (None, None, None) and calls == [True, True], "run once more, then no verdict on the file"
    assert any(well_formed.INFRA_SAID in s for s in said)


async def test_a_run_lean_ended_without_an_error_or_the_walls_cut_is_said_never_a_short_answer(tmp_path):
    """Lean that crashes part-way (a segfault, exit -11), the memory
    cap (137) and output past the kernel's cap each come back as the run's own failure (`infra`), with an error, never
    as a file that compiled with fewer answers."""
    from kernel.service import OUTPUT_CUT
    k = kernel(tmp_path, 2)
    for rc, infra in ((-11, "exit"), (137, "memory"), (OUTPUT_CUT, "output")):
        async def exec_(shape, argv, rc=rc, **kw):
            return rc, "", 0.1
        k.exec = exec_
        got = (await k.compile("theorem t : True := trivial", [])).as_dict()
        assert got["infra"] == infra and not got["ok"] and got["messages"], rc
