"""A remembered step that names a Mathlib declaration is looked up in the pinned Mathlib, not the literature: searched
on arXiv, "Mathlib Nat Init Data Coprime Rat Basic coprime_div_gcd_div_gcd" fetches unrelated papers and spends most
of the job."""

from agents import critic
from agents.genius import mathlib_named
from kernel import mathlib_index

STEP = {"label": "remembered", "text": "Since $g_n$ divides both, the reduced parts are coprime",
        "source": "Mathlib: Nat.Coprime.coprime_div_gcd_div_gcd"}


def test_a_name_the_index_has_is_mathlibs(monkeypatch):
    monkeypatch.setattr(mathlib_index, "available", lambda db=None: True)
    monkeypatch.setattr(mathlib_index, "get", lambda n, db=None: {"name": n, "statement": "theorem Nat.Coprime.coprime_div_gcd_div_gcd …"}
                        if n == "Nat.Coprime.coprime_div_gcd_div_gcd" else None)
    assert mathlib_named(STEP) == {"name": "Nat.Coprime.coprime_div_gcd_div_gcd", "statement": "theorem Nat.Coprime.coprime_div_gcd_div_gcd …"}
    assert mathlib_named({"label": "remembered", "text": "Schur's inequality", "source": "Schur, 1911"}) is None    # the literature's
    assert mathlib_named({"label": "remembered", "text": "x", "source": "Mathlib: Nat.NoSuchThing"}) == {"name": "Nat.NoSuchThing", "missing": True}


def test_without_the_index_it_is_said_unchecked(monkeypatch):
    monkeypatch.setattr(mathlib_index, "available", lambda db=None: False)
    assert mathlib_named(STEP) == {"name": "Nat.Coprime.coprime_div_gcd_div_gcd", "unchecked": True}


def test_the_critic_reads_what_mathlib_says():
    answer = {"restated": "r", "outcome": "answered", "short": "s", "steps": [STEP]}
    got = critic.written(answer, {1: {"mathlib": {"name": "Nat.Coprime.coprime_div_gcd_div_gcd", "statement": "theorem …"}}})
    assert "[in the pinned Mathlib: Nat.Coprime.coprime_div_gcd_div_gcd : theorem …]" in got and "Librarian" not in got
