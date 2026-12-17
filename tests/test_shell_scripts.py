"""No Python written inside a shell script: a shell script calls a Python module's command (`python3 -m …`, or a file
by its path) and holds no `python3 -c "…"` string or `python3 - <<EOF` block of its own, since only Python in `.py`
files is read by CodeQL, ruff and the tests. A check that a module imports (`python3 -c "import numpy"`) is allowed."""
import re
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# `python3 -c`, `python -c`, `uv run python -c`, `'$VENV/bin/python' -c`, `--entrypoint python3 IMAGE -c`, with `-I`
# or other flags between; and `python3 -` (a program on stdin, a heredoc)
INLINE = re.compile(r"""\bpython3?(?:\.\d+)?['"]?(?:\s+"?\$\w+"?|\s+-[A-Za-z]+)*?\s+(?:-c\b|-(?=\s|$))""")
IMPORT_ONLY = re.compile(r"""\s-c\s+(['"])import [\w., ]+\1""")

# Places not yet moved into a module, by file: each pull request of the work removes its own. A new place fails the test.
NOT_YET_MOVED = Counter({
    "stevinctl": 9, "scripts/lib.sh": 1,
    "hosted/add-user.sh": 1, "hosted/developer-setup.sh": 1, "hosted/lake-prefetch.sh": 1,
    "hosted/leansearch-worker.sh": 5, "hosted/provision-worker.sh": 1, "hosted/provision-zone.sh": 5,
    "hosted/update.sh": 1, "hosted/zone-check.sh": 3, "hosted/zone-test-curl.sh": 1, "hosted/zone-test-git.sh": 1,
    "hosted/zone-test-speed.sh": 3,
    "kernel/vm/deploy.sh": 3, "scripts/release.sh": 3, "scripts/run-watch.sh": 2, "scripts/slow-copies.sh": 2,
    "scripts/tablet.sh": 1, "search/vm/deploy.sh": 2, "vm/build-wsl.sh": 2, "vm/distro/guest.sh": 4,
    "vm/test-distros.sh": 1,
})


def shell_scripts() -> list[str]:
    """Every tracked file that is a shell script: by its name, or by a first line that runs sh or bash."""
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    out = []
    for f in files:
        p = ROOT / f
        if not p.is_file() or p.is_symlink():
            continue
        if f.endswith(".sh"):
            out.append(f)
            continue
        with p.open("rb") as fh:
            first = fh.readline(200)
        if re.match(rb"#!\s*\S*/(?:env\s+)?(?:ba)?sh\b", first):
            out.append(f)
    return out


def logical_lines(text: str):
    """(line number, text) with a line continued by a backslash joined to the next, comments left out."""
    start, buf = 0, ""
    for n, line in enumerate(text.splitlines(), 1):
        if not buf:
            start = n
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        buf += line
        if not buf.lstrip().startswith("#"):
            yield start, buf
        buf = ""


def inline_python(text: str) -> list[int]:
    return [n for n, line in logical_lines(text)
            if INLINE.search(line) and not (IMPORT_ONLY.search(line) and line.count("-c") == 1)]


def test_the_shell_scripts_are_found():
    found = shell_scripts()
    assert "stevinctl" in found and "scripts/lib.sh" in found and "vm/wsl/launch" in found


def test_inline_python_is_recognised():
    assert inline_python('x="$(python3 -c "print(1)")"\n') == [1]
    assert inline_python("python3 -I - \"$CONF\" <<'PY'\nprint(1)\nPY\n") == [1]
    assert inline_python("uv run python -c 'import json; print(2)'\n") == [1]
    assert inline_python("docker run --entrypoint python3 \"$IMAGE\" \\\n  -c \"print(3)\"\n") == [1]
    assert inline_python("'$VENV/bin/python' -c 'import torch; print(torch.__version__)'\n") == [1]
    assert inline_python('python3 -c "import numpy" 2>/dev/null || apt-get install python3-numpy\n') == []
    assert inline_python("python3 -m server.config get server.port\npython3 \"$HERE/instance.py\" developers\n") == []
    assert inline_python("# python3 -c 'print(1)' in a comment\n") == []


def test_no_shell_script_holds_python_of_its_own():
    found = Counter()
    where = {}
    for f in shell_scripts():
        lines = inline_python((ROOT / f).read_text(errors="replace"))
        if lines:
            found[f] = len(lines)
            where[f] = lines
    new = {f: where[f] for f in found if found[f] > NOT_YET_MOVED.get(f, 0)}
    assert not new, ("Python written inside a shell script (file: lines). Move it into a module and call its command, "
                     f"`python3 -m <module> <command>`: {new}")
    moved = {f: NOT_YET_MOVED[f] - found.get(f, 0) for f in NOT_YET_MOVED if found.get(f, 0) < NOT_YET_MOVED[f]}
    assert not moved, f"fewer places than NOT_YET_MOVED says: lower the count there: {moved}"
