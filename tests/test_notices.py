"""THIRD_PARTY_NOTICES.md's tables of Python packages name exactly the packages of the lock files: a dependency added
by an update is listed with its licence before it is merged. The versions are the lock files', not the tables'."""
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NOTICES = (ROOT / "THIRD_PARTY_NOTICES.md").read_text()


def table(section: str) -> set[str]:
    """The first column of the table under the heading that starts with `section`."""
    body = NOTICES.split(f"\n{section}", 1)[1].split("\n## ", 1)[0]
    return {m for m in re.findall(r"(?m)^\| ([^|]+?) \|", body)} - {"Package", "---"}


def locked(lock: str) -> set[str]:
    """The packages of a lock file that come from a registry: Stevin's own (the workspace's members) are left out."""
    data = tomllib.loads((ROOT / lock).read_text())
    return {p["name"] for p in data["package"] if "registry" in p.get("source", {})}


@pytest.mark.parametrize("section,lock", [("## 2. Python packages of the workspace", "uv.lock"),
                                          ("## 3. Python packages of the sandbox", "sandbox/uv.lock"),
                                          ("## 9. Python packages of the research loop", "research/uv.lock")])
def test_the_notices_name_the_locked_packages(section, lock):
    listed, wanted = table(section), locked(lock)
    assert listed == wanted, (f"{lock} and THIRD_PARTY_NOTICES.md differ: missing from the notices {sorted(wanted - listed)}, "
                              f"no longer locked {sorted(listed - wanted)}")


def test_no_table_of_python_packages_carries_versions():
    for section in ("## 2. Python packages of the workspace", "## 3. Python packages of the sandbox", "## 9. Python packages of the research loop"):
        body = NOTICES.split(f"\n{section}", 1)[1].split("\n## ", 1)[0]
        assert not re.search(r"(?m)^\| [^|]+ \| [0-9][^|]* \|", body), section
