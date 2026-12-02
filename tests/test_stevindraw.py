"""sandbox/stevindraw, the library a figure program draws with, checked by the sandbox venv's own Python in one run
(tests/stevindraw_checks.py); skipped where that venv is not built (`./stevinctl setup`)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / "sandbox" / ".venv" / "bin" / "python"
CHECKS = ROOT / "tests" / "stevindraw_checks.py"


def names() -> list[str]:
    text = CHECKS.read_text()
    return [l.split("def ")[1].split("(")[0] for l, prev in zip(text.splitlines()[1:], text.splitlines()) if prev == "@check"]


@pytest.fixture(scope="module")
def results():
    if not PY.exists():
        pytest.skip("the sandbox venv is not built (./stevinctl setup)")
    r = subprocess.run([str(PY), str(CHECKS)], capture_output=True, text=True, timeout=120, env={"MPLBACKEND": "Agg", "PATH": "/usr/bin"})
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("name", names())
def test_stevindraw(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]


def test_the_check_names_are_found():
    assert len(names()) >= 10 and sys.version_info >= (3, 11)


def test_a_program_recorded_with_the_earlier_name_still_draws():
    """Every module goes to the sandbox, the aliases included, and `import jmdraw` is stevindraw itself."""
    from agents.figure import stevindraw_files
    files = stevindraw_files()
    assert {"stevindraw.py", "stevindraw_solid.py", "stevindraw_font.py", "jmdraw.py", "jmdraw_solid.py"} <= set(files)
    if not PY.exists():
        pytest.skip("the sandbox venv is not built (./stevinctl setup)")
    probe = "import jmdraw, jmdraw_solid, stevindraw, stevindraw_solid; print(jmdraw is stevindraw and jmdraw_solid is stevindraw_solid)"
    r = subprocess.run([str(PY), "-c", probe], capture_output=True, text=True, timeout=60, cwd=ROOT / "sandbox" / "stevindraw",
                       env={"MPLBACKEND": "Agg", "PATH": "/usr/bin"})
    assert r.stdout.strip() == "True", r.stderr[-2000:]
