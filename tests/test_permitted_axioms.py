"""The permitted axioms (invariants 2 and 4) are written once, in kernel/certificate.py, and cannot be configured."""
import re
from pathlib import Path

import pytest

from kernel.certificate import PERMITTED_AXIOMS, PERMITTED_AXIOM_SET
from kernel.service import Kernel

ROOT = Path(__file__).resolve().parent.parent
# one of the three names as a string literal in code: a copy of the list, or a piece of one
LITERAL = re.compile(r"""["'](propext|Quot\.sound|Classical\.choice)["']""")


def test_the_permitted_axioms_are_written_only_in_kernel_certificate():
    found = []
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT)
        if rel.parts[0] in ("tests", ".venv", "node_modules") or rel == Path("kernel/certificate.py"):
            continue
        for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            if LITERAL.search(line):
                found.append(f"{rel}:{n}: {line.strip()}")
    assert not found, "import kernel.certificate.PERMITTED_AXIOMS instead:\n" + "\n".join(found)


def test_the_list_and_the_set_agree():
    assert PERMITTED_AXIOMS == ["propext", "Quot.sound", "Classical.choice"]
    assert PERMITTED_AXIOM_SET == frozenset(PERMITTED_AXIOMS)


@pytest.mark.parametrize("configured", [["propext", "Quot.sound", "Classical.choice", "Lean.ofReduceBool"], ["propext"]])
def test_the_kernel_service_refuses_a_configuration_naming_other_axioms(configured):
    with pytest.raises(ValueError, match="cannot be configured"):
        Kernel({"permitted_axioms": configured})
