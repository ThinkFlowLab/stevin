"""Slow tests: the report compiled by TeX inside the sandbox's walls (artifact mode). A report that reads a
file outside its directory or runs a shell command gets neither."""

import base64
import shutil

import pytest

from sandbox.service import load_config, make_app
from server import bearer
from server.report_build import build_files, compile_pdf
from tests.test_archive import INFO, page_events

pytestmark = pytest.mark.slow

if shutil.which("systemd-run") is None or shutil.which("unshare") is None:
    pytest.skip("needs systemd-run and unshare", allow_module_level=True)
if shutil.which("pdflatex") is None:
    pytest.skip("needs TeX Live (./stevinctl setup tex)", allow_module_level=True)


class Via:
    """compile_pdf's sandbox, through the test client of the service itself."""

    def __init__(self, client):
        self.client = client

    async def run(self, code, *, language="python", wall_s=None, files=None):
        r = await self.client.post("/run", json={"code": code, "language": language, "wall_s": wall_s,
                                                 "files": {k: base64.b64encode(v).decode() for k, v in (files or {}).items()}})
        assert r.status == 200, await r.text()
        return await r.json()


@pytest.fixture
async def sandbox(aiohttp_client, tmp_path):
    cfg, budget = load_config()
    return Via(await aiohttp_client(make_app({**cfg, "scratch": str(tmp_path / "scratch")}, budget), headers=bearer.headers(cfg)))


async def test_the_report_compiles_inside_the_walls(sandbox, tmp_path):
    built = build_files("t", "1", page_events(tmp_path), info=INFO)
    got = await compile_pdf(built["tex_inputs"], sandbox)
    assert got["why"] is None and got["pdf"].startswith(b"%PDF") and got["pages"] >= 3, got
    assert got["errors"] == []


async def test_a_report_reads_no_file_outside_and_runs_nothing(sandbox, tmp_path):
    built = build_files("t", "1", page_events(tmp_path), info=INFO)
    mark = tmp_path / "pwned"
    tex = (r"\documentclass{article}\begin{document}" "\n"
           r"\input{/etc/passwd}" "\n" rf"\immediate\write18{{touch {mark}}}" "\n" r"x\end{document}" "\n")
    got = await compile_pdf({**built["tex_inputs"], "report.tex": tex.encode()}, sandbox)
    assert not mark.exists()
    assert any("passwd" in e for e in got["errors"]), got["errors"]


async def test_a_plot_is_drawn_again_by_its_program_with_real_text(sandbox, tmp_path):
    """camera_ready: the program on the record, run again with stevindraw's flag file, leaves figure.pdf beside figure.json;
    kept because its ink is the record's. A program that draws something else keeps its ink."""
    import json

    from server.figures import cut
    from server.report_build import IMPORT_HERE, camera_ready, stevindraw_files
    code = ("import matplotlib\nmatplotlib.use('Agg')\nimport matplotlib.pyplot as plt\nimport stevindraw\n"
            "fig, ax = plt.subplots(figsize=(3, 2))\nax.plot([0, 1, 2], [0, 1, 4], color='blue')\nax.set_title('squares')\n"
            "stevindraw.capture(fig, 'squares')\n")
    rep = await sandbox.run(IMPORT_HERE + code, wall_s=60, files=stevindraw_files())
    assert rep["exit"] == 0, rep
    fig = json.loads(base64.b64decode(rep["files"]["figure.json"]))
    assert "figure.pdf" not in rep["files"]                         # without the flag, as the Experimenter runs it
    at = {"x": 50.0, "y": 400.0, "scale": 0.9, "w": round(0.9 * fig["width"], 1), "h": round(0.9 * fig["height"], 1)}
    events = page_events(tmp_path)
    base = {"board": "t", "page": "1", "author": "experimenter", "t0": 5, "seq": 900, "ts": 5}
    from server.figures import row
    from server.store import fold
    for i, prog in enumerate((code, code.replace("[0, 1, 4]", "[0, 2, 4]")), 1):
        fg = {**base, "type": "figure", "id": f"fg-{i}", "claimId": "c-arc", "kind": "plot", "caption": "squares", "code": prog,
              "width": fig["width"], "height": fig["height"], "at": at, "strokes": cut(fig, at["x"], at["y"], at["scale"])}
        events += [fg, {**row(fg, fold(events), {e["id"] for e in events if e.get("type") == "claim"}), "seq": 901 + i, "ts": 6}]
    plots, why = await camera_ready(events, sandbox)
    assert list(plots) == ["f1"] and plots["f1"].startswith(b"%PDF"), (plots.keys(), why)
    assert "something else" in why["f2"]


async def test_a_learning_report_compiles_inside_the_walls(sandbox):
    """A tutor page's report (R-149): its own sections, the syllabus and an `answered` exercise with its remarks,
    compiled by TeX with no error."""
    from tests.test_exercise import NIT, STATEMENT, base, cert, comparison, reading
    built = build_files("t", "2", base() + [STATEMENT, reading(), cert(), comparison(NIT)], info=INFO)
    tex = built["tex_inputs"]["report.tex"].decode()
    assert "What the exercises showed" in tex and r"\stevinmark{answered}" in tex
    got = await compile_pdf(built["tex_inputs"], sandbox)
    assert got["why"] is None and got["pdf"].startswith(b"%PDF") and got["errors"] == [], got
