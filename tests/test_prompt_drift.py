"""scripts/prompt-drift.py: which prompts and MCP tools changed between two commits, read from git, not the tree."""
import importlib.util
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("prompt_drift", ROOT / "scripts" / "prompt-drift.py")
drift = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(drift)

TOOLS = '''
class Tool:
    def __init__(self, name, description):
        self.name, self.description = name, description
    def listed(self):
        return {{"name": self.name, "description": self.description}}
TOOLS = {{t.name: t for t in (Tool("page_read", {desc!r}),)}}
'''


def _commit(repo: Path, files: dict[str, str]) -> str:
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org"]
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "c"], check=True)
    return subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()


def _repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    first = _commit(repo, {
        "agents/prompts.py": 'BASE = "Check each step."\nATTACK = "Break it.\\n" + BASE\nGONE = "old"\nlower = "x"\n',
        "mcpserver/tools.py": TOOLS.format(desc="A page's rows"),
    })
    second = _commit(repo, {
        "agents/prompts.py": 'BASE = "Check each step against what it states."\nATTACK = "Break it.\\n" + BASE\n'
                             'NEW = "new"\n',
        "mcpserver/tools.py": TOOLS.format(desc="A page's rows, with their marks"),
    })
    # The working tree differs from both commits: the script must not read it.
    (repo / "agents/prompts.py").write_text('ATTACK = "uncommitted"\n')
    return repo, first, second


def _run(capsys, *argv) -> tuple[int, str]:
    code = drift.main(list(argv))
    return code, capsys.readouterr().out


def test_names_compared_as_evaluated_and_tools_as_listed(tmp_path, capsys):
    repo, first, second = _repo(tmp_path)
    code, out = _run(capsys, "--repo", str(repo), "--since", first, "--until", second, "--json",
                     "ATTACK", "GONE", "NEW", "NOSUCH", "--tool", "page_read")
    assert code == 1
    entries = {e["name"]: e for e in json.loads(out)["entries"]}
    assert {n: e["status"] for n, e in entries.items()} == {
        "ATTACK": "changed", "GONE": "removed", "NEW": "added", "NOSUCH": "absent", "page_read": "changed"}
    # ATTACK's own text is unchanged; the prompt it is built from moved, so the evaluated text did.
    assert "+Check each step against what it states." in entries["ATTACK"]["diff"]
    assert (entries["ATTACK"]["lines_out"], entries["ATTACK"]["lines_in"]) == (1, 1)
    assert '"description": "A page\'s rows, with their marks"' in entries["page_read"]["diff"]
    assert "uncommitted" not in out


def test_unchanged_exits_zero_and_all_lists_only_what_moved(tmp_path, capsys):
    repo, first, second = _repo(tmp_path)
    code, out = _run(capsys, "--repo", str(repo), "--since", second, "--until", second, "ATTACK", "--tool", "page_read")
    assert code == 0
    assert "prompt ATTACK     same" in out and "tool   page_read  same" in out
    code, out = _run(capsys, "--repo", str(repo), "--since", first, "--until", second, "--all", "--json")
    assert code == 1
    assert {e["name"] for e in json.loads(out)["entries"]} == {"ATTACK", "BASE", "GONE", "NEW", "page_read"}


def test_a_commit_that_cannot_be_read(tmp_path, capsys):
    repo, first, _ = _repo(tmp_path)
    assert drift.main(["--repo", str(repo), "--since", "no-such-rev", "ATTACK"]) == 2
    assert "cannot read commit 'no-such-rev'" in capsys.readouterr().err


def test_this_repository_loads(capsys):
    """The real prompts (with the ones imported from stevin_ink) and the real tools load from a commit's files."""
    code, out = _run(capsys, "--since", "HEAD", "--until", "HEAD", "--json", "ATTACK", "CONJECTURER",
                     "--tool", "stevin_status")
    assert code == 0, out
    assert [e["status"] for e in json.loads(out)["entries"]] == ["same", "same", "same"]
