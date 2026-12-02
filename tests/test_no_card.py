"""The page has rows and a margin, and nothing called a card: what an opened row shows is its detail. The word stays out
of the specification, the page and what the agents are told, other senses of it excepted."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# other senses of the word: a model's card, a deck's cards, KaTeX's |#1| macro for a cardinality
OTHER_SENSES = re.compile(r"model cards|Hugging Face cards|Draw two cards|'\\\\card'")
CARD = re.compile(r"\bcards?\b", re.IGNORECASE)


def _files() -> list[Path]:
    spec = [*(ROOT / "doc" / "spec").rglob("*.md"), *(ROOT / "doc" / "spec").rglob("*.css"), *(ROOT / "doc" / "spec").rglob("*.svg")]
    agents = [ROOT / "agents" / "prompts.py", ROOT / "agents" / "workspace.md", *(ROOT / "agents" / "skills").glob("*.md")]
    client = [p for ext in ("*.js", "*.html", "*.css", "*.md") for p in (ROOT / "client").rglob(ext) if "vendor" not in p.parts]
    return [p for p in spec + agents + client if p.is_file()]


def test_nothing_is_called_a_card():
    found = []
    for p in _files():
        for n, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
            if CARD.search(OTHER_SENSES.sub("", line)):
                found.append(f"{p.relative_to(ROOT)}:{n}: {line.strip()[:120]}")
    assert not found, "\n".join(found)


def test_the_check_sees_the_word():
    assert CARD.search("a tap opens its card") and CARD.search("Cards") and not CARD.search("cardinality, onCards")
