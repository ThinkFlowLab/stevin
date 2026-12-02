"""The page asks its own installation only: behind the front an installation lives at /<name>/, so every
address the page itself requests is relative. Drivers and check pages under client/probe/ run at the root and are left."""

import re
from pathlib import Path

CLIENT = Path(__file__).resolve().parent.parent / "client"
ABSOLUTE = re.compile(r"""["'`]/(api|ws)\b|href="/\"""")


def test_no_absolute_address_in_the_page():
    found = [f"{p.relative_to(CLIENT)}:{i}: {line.strip()[:100]}"
             for p in sorted(CLIENT.glob("*.*")) if p.suffix in (".js", ".html")
             for i, line in enumerate(p.read_text().splitlines(), 1) if ABSOLUTE.search(line)]
    assert not found, "\n".join(found)
