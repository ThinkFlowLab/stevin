"""client/prose.js, agent prose read as Markdown with LaTeX between dollars and built against the allowlist (R-43,
R-268), checked in headless Chrome. Marked `browser`.

The page is served the parity fixture tests/fixtures/prose/tokens.json, the token streams the browser's parser and the
server's must both produce. Run as a file, `uv run python tests/test_prose_browser.py --write`, this module writes that
fixture again: every case keeps its name, mode and text and takes the token stream of the parser as it is now, so a new
case is added to the file with `"tokens": []` and a deliberate change of the rules is recorded by the same command.
Read the diff before keeping it."""

import json
import sys
import tempfile
from pathlib import Path

import pytest

from browser_check import ROOT, check_names, run_check_page

pytestmark = pytest.mark.browser

PAGE = "prose-check.html"
FIXTURE = ROOT / "tests" / "fixtures" / "prose" / "tokens.json"


def fixture_text(cases: list[dict]) -> str:
    """The fixture's layout: a JSON list, one case per line."""
    return "[\n" + ",\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + "\n]\n"


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), PAGE, files={"tokens.json": FIXTURE})


@pytest.mark.parametrize("name", check_names(PAGE))
def test_prose(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]


def test_the_fixture_is_written_as_its_writer_writes_it():
    """So that writing it again changes only what the parser changed."""
    assert FIXTURE.read_text() == fixture_text(json.loads(FIXTURE.read_text()))


if __name__ == "__main__":
    if sys.argv[1:] != ["--write"]:
        sys.exit(f"usage: {sys.argv[0]} --write     (writes {FIXTURE.relative_to(ROOT)} from the parser as it is now)")
    with tempfile.TemporaryDirectory() as tmp:
        cases = run_check_page(Path(tmp), PAGE, query="regenerate", files={"tokens.json": FIXTURE})["cases"]
    before = {c["name"]: c["tokens"] for c in json.loads(FIXTURE.read_text())}
    assert len(cases) == len(before), f"{len(cases)} cases came back for {len(before)}"
    FIXTURE.write_text(fixture_text(cases))
    changed = [c["name"] for c in cases if c["tokens"] != before[c["name"]]]
    print(f"{len(cases)} cases written, {len(changed)} with a new token stream" + "".join(f"\n  {n}" for n in changed))
