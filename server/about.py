"""The About page: the name, the commit running, and `ACKNOWLEDGEMENTS.md` as the repository has it.

The file is the one source of credit; the page renders it on every request, so the repository and the running workspace
never disagree and no copy of its text lives in the client. Markdown is rendered with raw HTML off: the file can add
headings, emphasis and links, never markup or a script."""
from __future__ import annotations

import html
from pathlib import Path

from markdown_it import MarkdownIt

_MD = MarkdownIt("commonmark", {"html": False})

STYLE = """
  :root { --paper: #fbfaf6; --rule: #d9d6cc; --text: #2b2e33; --muted: #6b6f76; --accent: #1b5e9c; }
  body { font: 15px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif; color: var(--text); background: var(--paper);
         margin: 0; }
  main { max-width: 680px; margin: 0 auto; padding: 20px 16px 32px; }
  h1 { font-size: 26px; margin: 0 0 2px; }
  .version { color: var(--muted); margin: 0 0 18px; font-size: 13px; }
  .version code { font-size: 13px; }
  article { border-top: 1px solid var(--rule); padding-top: 6px; }
  article h1 { font-size: 19px; margin: 12px 0 6px; }
  a { color: var(--accent); }
  nav { margin-top: 24px; font-size: 14px; }
"""


def page(acknowledgements: Path, commit: str | None) -> str:
    """The whole page, as HTML. A missing file is said on the page, not an error: the rest of it still stands."""
    try:
        body = _MD.render(acknowledgements.read_text(encoding="utf-8"))
    except OSError:
        body = "<p>This installation has no ACKNOWLEDGEMENTS.md.</p>"
    version = f"version <code>{html.escape(commit)}</code>" if commit else "version unknown"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>About Stevin</title>
<link rel="icon" href="data:,">
<style>{STYLE}</style>
</head>
<body>
<main>
<h1>Stevin</h1>
<p class="version">{version}</p>
<article>
{body}</article>
<nav><a href="./">Your boards</a></nav>
</main>
</body>
</html>
"""
