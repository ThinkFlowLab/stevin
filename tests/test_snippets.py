"""Every snippet the kernel runs is the text the slow suite last elaborated with Lean (tests/snippets_record.py): a
snippet is a string Lean sees only when it runs, so one changed and not run again would fail first on a page."""
from tests.snippets_record import current, recorded


def test_every_snippet_is_the_one_lean_last_elaborated():
    now, then = current(), recorded()
    changed = sorted(k for k in now if now[k] != then.get(k))
    assert not changed, (f"snippets changed since Lean last ran them: {changed}; run "
                         "`uv run pytest -m slow tests/test_snippets_slow.py` on a machine with the kernel, which "
                         "elaborates each and records it, and commit tests/fixtures/snippets/recorded.json")
