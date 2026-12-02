"""The vendored table of Lean's input method (client/vendor/lean-abbreviations.json, scripts/vendor-lean-abbrevs.py):
Lean's own, with its licence beside it."""

import json
from pathlib import Path

VENDOR = Path(__file__).resolve().parent.parent / "client" / "vendor"


def test_the_table_is_lean_s_and_licensed():
    t = json.loads((VENDOR / "lean-abbreviations.json").read_text(encoding="utf-8"))
    assert len(t) > 1800
    assert t["forall"] == "∀" and t["N"] == "ℕ" and t["_1"] == "₁" and t["^-1"] == "⁻¹" and t["int"] == "ℤ"
    assert all(isinstance(k, str) and isinstance(v, str) and k and v for k, v in t.items())
    assert "Apache License" in (VENDOR / "lean-abbreviations.LICENSE").read_text(encoding="utf-8")
