

def test_a_private_helper_is_folded_into_what_uses_it():
    """`private theorem aux` is `_private.M.0.Page.aux`, which inspect must see, or a proof's use of a step through it
    is lost. Recorded from v4.35.0's output of the new program."""
    import json
    from kernel import decls
    out = [{"name": "main", "kind": "theorem", "hash": "1", "typeHash": "2", "line": 5, "uses": ["aux"], "private": False},
           {"name": "aux", "kind": "theorem", "hash": "3", "typeHash": "4", "line": 3, "uses": ["s2", "aux2"], "private": True},
           {"name": "aux2", "kind": "theorem", "hash": "5", "typeHash": "6", "line": 2, "uses": ["s1", "aux"], "private": True},
           {"name": "s1", "kind": "theorem", "hash": "7", "typeHash": "8", "line": 1, "uses": [], "private": False},
           {"name": "s2", "kind": "theorem", "hash": "9", "typeHash": "10", "line": 1, "uses": [], "private": False}]
    text = "STEVIN-INSPECT " + json.dumps(out)
    got = decls.parse([text], tag="t")
    assert set(got) == {"main", "s1", "s2"} and got["main"]["uses"] == ["s1", "s2"] and "private" not in got["main"]
    kept = decls.parse([text], tag="t", private=True)
    assert kept["aux"]["private"] is True and kept["main"]["private"] is False and kept["main"]["uses"] == ["aux"]


def test_every_marker_the_snippets_print_is_one_marker_reads():
    """The lines the Lean snippets log are kept from models by `marker`; a marker renamed on one side only would put
    the snippets' JSON in front of a model as a compiler message."""
    import re
    from kernel import decls, outline
    printed = re.findall(r'logInfo m!"(\S+) ', decls.snippet("") + decls.own_snippet())
    assert sorted(printed) == ["STEVIN-IMPORTED", "STEVIN-INSPECT", "STEVIN-NAMES", "STEVIN-OWN", "STEVIN-REFS"]
    assert all(decls.marker(f"{m} []") for m in printed) and not decls.marker("JM-INSPECT []")
    assert outline.MARK == "STEVIN-OUTLINE" and not re.search(r"\bjm[A-Z]", outline._PROGRAM)


def test_what_a_file_imports_of_the_page_is_read_with_its_module_and_a_public_name_wins():
    """A modules assembly declares its steps outside the solution file: `parse_imported` reads them, by the name their
    author wrote, with the module each is in; two steps' `private` helpers of one name may both be there."""
    import json
    from kernel import decls
    out = [{"name": "s1", "module": "Parts.R.S1", "kind": "theorem", "typeHash": "11", "private": False},
           {"name": "aux", "module": "Parts.R.S1", "kind": "theorem", "typeHash": "12", "private": True},
           {"name": "aux", "module": "Parts.R.S2", "kind": "def", "typeHash": "13", "private": True},
           {"name": "D0", "module": "Parts.R.Defs", "kind": "def", "typeHash": "14", "private": False}]
    got = decls.parse_imported(["STEVIN-IMPORTED " + json.dumps(out)], tag="t")
    assert got["s1"] == {"module": "Parts.R.S1", "kind": "theorem", "typeHash": "t:11", "private": False}
    assert got["aux"]["module"] == "Parts.R.S1" and got["D0"]["typeHash"] == "t:14"
    assert decls.parse_imported(["no answer"]) is None and decls.marker("STEVIN-IMPORTED []")


def test_two_answers_of_one_kind_in_one_compile_are_taken_as_none_and_logged(caplog):
    """A model's file runs before the snippets and can print an answer in their form; Lean's answer then comes second.
    Two of a kind are none: the checks resting on them refuse, as when the file stopped Lean before the snippets."""
    import json
    from kernel import decls, outline
    one = [{"name": "c", "kind": "theorem", "hash": "1", "typeHash": "2", "line": 5, "uses": [], "private": False}]
    forged = "STEVIN-INSPECT " + json.dumps([{**one[0], "typeHash": "9"}])
    real = "STEVIN-INSPECT " + json.dumps(one)
    assert decls.parse([real], tag="t")["c"]["typeHash"] == "t:2"
    with caplog.at_level("WARNING", logger="stevin.kernel"):
        assert decls.parse([forged, real], tag="t") == {}
        own = 'STEVIN-OWN [{"name": "Page.c", "kind": "theorem", "axioms": [], "typeHash": "2"}]'
        assert decls.parse_own([own], tag="t") and decls.parse_own([own, own], tag="t") is None
        refs = 'STEVIN-REFS [{"line": 1, "refs": []}]'
        assert decls.parse_refs([refs]) == [{"line": 1, "refs": []}] and decls.parse_refs([refs, refs]) is None
        imp = 'STEVIN-IMPORTED []'
        assert decls.parse_imported([imp]) == {} and decls.parse_imported([imp, imp]) is None
        line = {"text": f"{outline.MARK} 0 []"}
        assert outline.parse([line, {"text": f"{outline.MARK} 1 []"}]) == {0: [], 1: []}
        assert outline.parse([line, line]) == {}
    assert sum("finding" in r.message for r in caplog.records) == 5


def test_the_namespaces_a_file_opens_are_read_without_open_in_or_a_selective_open():
    """`decls.opens`, a rule on text the kernel's snippets use (R-237): `open … in` holds for one command and
    `open X (y)` opens names, not a namespace; `Page` is not opened again, and `open scoped X` gives `X`."""
    from kernel import decls
    src = "open Real Nat\nopen Finset in\ntheorem t : True := trivial\nopen Set (univ)\nopen scoped Topology\nopen Page\nopen Real"
    assert decls.opens(src) == ["Real", "Nat", "Topology"]
