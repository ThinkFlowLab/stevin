"""The kernel's snippets, the Lean programs it appends to a file or writes around texts to ask Lean about them
(kernel/decls.py, kernel/outline.py), each by the hash of its text: what the slow suite elaborated last and found
answering in the form its reader parses (tests/test_snippets_slow.py writes tests/fixtures/snippets/recorded.json).
A snippet changed since is not run before the slow suite runs it again (tests/test_snippets.py)."""
import hashlib
import json
from pathlib import Path

RECORDED = Path(__file__).parent / "fixtures" / "snippets" / "recorded.json"


def current() -> dict[str, str]:
    from kernel import decls, outline
    texts = {"inspect": decls._MAIN, "names": decls._NAMES, "own": decls._OWN, "imported": decls._IMPORTED,
             "outline": outline._PROGRAM}
    return {k: hashlib.sha256(v.encode()).hexdigest()[:16] for k, v in texts.items()}


def recorded() -> dict[str, str]:
    return json.loads(RECORDED.read_text()) if RECORDED.exists() else {}


def record() -> None:
    RECORDED.write_text(json.dumps(current(), indent=1, sort_keys=True) + "\n")
