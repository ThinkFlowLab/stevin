"""The `told` record keeps what a job was given."""
from agents.told import PROMPTS_MORE, Told
from server.store import TOLD_PROMPT_CHARS, validate

BASE = {"type": "told", "id": "td-1", "claimId": "c", "author": "driver", "lane": "formal", "verb": "prove", "agent": "Formaliser",
        "status": "proved", "seconds": 1.0, "board": "t", "page": "1", "t0": 1}


def msg(text, role="user"):
    return [{"role": "system", "content": "rules"}, {"role": role, "content": text}]


def test_a_long_prompt_and_every_tool_call_are_kept_whole():
    """R-80: the record holds the first prompt in full and every tool call with its arguments. A Chair turn's prompt
    (the timeline, the rows, the whole thread) runs past 100 000 characters."""
    t = Told()
    t.first(msg("x" * 100_000 + " the last message"), "chair")
    for k in range(40):
        t.pull("page.get", {"ref": f"c{k}", "note": "y" * 300}, "out")
    ev = {**BASE, **t.event()}
    assert ev["prompt"].endswith("x the last message") and len(ev["prompt"]) > 100_000
    assert len(ev["pulled"]) == 40 and all(len(p["args"]) > 300 for p in ev["pulled"])
    assert validate(ev) is None


def test_each_kind_of_call_keeps_its_first_prompt():
    """c6 s4: a hidden step's record kept its coverage lookup and not the prover's prompt."""
    t = Told()
    t.first(msg("coverage of s4"), "coverage")
    t.first(msg("prover turn 1 of s4"), "prover")
    t.first(msg("prover turn 2 of s4"), "prover")
    for k in range(PROMPTS_MORE + 2):
        t.first(msg(f"other {k}"), f"tag{k}")
    ev = {**BASE, **t.event()}
    assert "coverage of s4" in ev["prompt"]
    assert ev["prompts"][0] == {"tag": "prover", "prompt": "[system]\nrules\n\n[user]\nprover turn 1 of s4"}
    assert len(ev["prompts"]) == PROMPTS_MORE and validate(ev) is None
    assert validate({**ev, "prompts": [{"tag": "x", "prompt": "y" * (TOLD_PROMPT_CHARS + 1)}]}) is not None


def test_a_compile_project_that_lost_its_files_is_made_whole_again(tmp_path):
    """A module project whose files a copy's refresh deleted gets its lakefile and Mathlib link back in the same run
    directory, else every build says "no configuration file with a supported extension"."""
    from kernel.service import Kernel
    lean = tmp_path / "lean"
    lean.mkdir()
    for f in ("lakefile.toml", "lake-manifest.json", "lean-toolchain"):
        (lean / f).write_text(f)
    (tmp_path / "mathlib").mkdir()
    (lean / "mathlib-project").symlink_to(tmp_path / "mathlib")
    k = Kernel.__new__(Kernel)
    k.lean, k.lean_threads = lean, 2
    run = k.compile_project("abc")
    (run / "lakefile.toml").unlink()
    run = k.compile_project("abc")
    assert (run / "lakefile.toml").read_text() == 'moreLeanArgs = ["-j2"]\nlakefile.toml' and (run / "mathlib-project").is_symlink()
