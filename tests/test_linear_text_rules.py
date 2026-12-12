"""The rules on Lean text that run on what a model or the mathematician wrote take time in proportion to the text:
each gives the answer the regex it replaced gave, on random texts built from the pieces that matter, and answers a
line of 100 000 characters at once."""

import random
import re
import time

import pytest

from agents import page_lean
from kernel import decls, leanid, mathlib_index

# The regexes these rules replaced, kept as the oracle on short texts only: their time grows with the square or the
# cube of a line's length.
OLD_OPEN = re.compile(r"^\s*open\s+((?:(?!\bin\b)[^\n(])+?)\s*$", re.M)
OLD_MARK = re.compile(r"^-- page definition (?P<names>.+?)\s*$")
OLD_SCOPE = re.compile(r"^\s*(?:noncomputable\s+)?section\b.*$|^\s*end\b\s*\S*\s*$")
OLD_HUMPS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


def texts(pieces: list[str], n: int, most: int = 12, seed: int = 1) -> list[str]:
    rng = random.Random(seed)
    return ["".join(rng.choice(pieces) for _ in range(rng.randint(0, most))) for _ in range(n)]


def old_opens(source: str) -> list[str]:
    seen: list[str] = []
    for m in OLD_OPEN.finditer(source):
        for ns in m.group(1).split():
            if ns not in seen and ns != "Page" and not ns.startswith("scoped"):
                seen.append(ns)
    return seen


def test_opens_reads_what_the_regex_read():
    pieces = ["open", "open ", " ", "  ", "\t", "\n", "\n\n", "(", ")", "in", " in ", "Real", "Nat", "scoped", "Page",
              "Finset", "x", "openX", "begin", "\r"]
    for t in texts(pieces, 20000):
        assert decls.opens(t) == old_opens(t), repr(t)
    assert decls.opens("open Real Nat\nopen scoped BigOperators\nopen Finset in\ntheorem t") == ["Real", "Nat", "BigOperators"]


def test_a_page_definition_mark_reads_the_same_names():
    pieces = ["-- page definition ", "a", "b", ",", ", ", " ", "\t", "(notation)", "-", "x y"]
    for t in texts(pieces, 20000):
        old, new = OLD_MARK.match(t), page_lean.MARK.match(t)
        assert (old is None) == (new is None), repr(t)
        if old:
            split = lambda g: [n.strip() for n in g.split(",")]   # noqa: E731  (as page_lean.sections reads them)
            assert split(old.group("names")) == split(new.group("names")), repr(t)


def test_a_scope_line_is_read_as_before():
    pieces = ["end", "section", "noncomputable", " ", "  ", "\t", "Foo", ".", "x", "_", "endx", "é", "--"]
    for t in texts(pieces, 20000):
        assert page_lean._scope(t) == bool(OLD_SCOPE.match(t)), repr(t)


def old_normal(text: str) -> str:
    t = re.sub(r"«([^»]+)»", lambda m: m.group(1) if re.fullmatch(rf"[{leanid.FIRST}][{leanid.REST}]*", m.group(1)) else m.group(0), text)
    t = re.sub(r"--[^\n]*", "", t)
    t = re.sub(r"\bnoncomputable\s+", "", t)
    t = re.sub(r"\s*([:(),=\[\]{}⟨⟩|])\s*", r"\1", t)
    return " ".join(t.split())


def test_normal_is_what_the_substitution_gave():
    pieces = [" ", "  ", "\t", "\n", ":", "(", ")", ",", "=", "[", "]", "{", "}", "⟨", "⟩", "|", "a", "x y", "«a»", "-- c\n"]
    for t in texts(pieces, 20000, seed=2):
        assert page_lean.normal(t) == old_normal(t), repr(t)


def test_a_name_s_humps_are_the_regex_s():
    pieces = ["A", "B", "a", "b", "1", "٣", "_", ".", "é", "É", "HTTP", "Server", "x"]
    for t in texts(pieces, 20000):
        assert mathlib_index._humps(t) == OLD_HUMPS.findall(t), repr(t)
    assert mathlib_index.name_words("MeasureTheory.integral_add") == "measuretheory integral add measure theory"


@pytest.mark.parametrize("rule", [
    lambda n: decls.opens("open " + " " * n + "("),
    lambda n: decls.opens("\n" * n + "open"),
    lambda n: page_lean.MARK.match("-- page definition a" + " " * n + "x\x00"),
    lambda n: page_lean._scope("end" + " " * n + "x y"),
    lambda n: page_lean.normal(" " * n + "x"),
    lambda n: mathlib_index.name_words("A" * n + "a" + "Aa" * n),
])
def test_a_line_of_100_000_characters_is_read_at_once(rule):
    t = time.perf_counter()
    rule(100_000)
    assert time.perf_counter() - t < 0.5
