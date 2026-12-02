"""Names the client defines, read from its source so that a Python test can check them (the laptop has no Node)."""
import re
from pathlib import Path

_KEYS = (Path(__file__).resolve().parent.parent / "client" / "keys.js").read_text()
TOOLS = tuple(re.findall(r"'([a-z]+)'", re.search(r"TOOL_KEYS = \{([^}]*)\}", _KEYS).group(1)))
