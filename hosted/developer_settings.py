#!/usr/bin/env python3
"""A developer's Claude Code settings on the worker refuse a push to main (hosted/developer-setup.sh): the deny rules
added to the settings file, the rest of it kept.

    python3 -I hosted/developer_settings.py <~/.claude/settings.json>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

RULES = ["Bash(git push origin main)", "Bash(git push origin main:*)", "Bash(git push origin HEAD:main*)",
         "Bash(git push * main)", "Bash(git push --force*)", "Bash(git push -f*)"]


def add_rules(path: Path) -> list[str]:
    """The rules that were not there yet, now added."""
    s = json.loads(path.read_text()) if path.exists() and path.read_text().strip() else {}
    deny = s.setdefault("permissions", {}).setdefault("deny", [])
    added = [r for r in RULES if r not in deny]
    deny += added
    path.write_text(json.dumps(s, indent=2) + "\n")
    return added


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    p = Path(sys.argv[1])
    added = add_rules(p)
    print(f"   {len(added)} rule(s) added to {p}" if added else f"   already in {p}")
