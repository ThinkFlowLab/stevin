"""Edits applied by code (agents/edits.py): the `str_replace` contract (exact,
exactly once, otherwise nothing changes and the answer shows the nearest lines) and V4A patches (located by context,
trailing whitespace forgiven). Fast, pure."""

from agents.edits import apply_v4a, minimal_replacements, minimal_v4a, str_replace

FILE = """import Mathlib

theorem t (a b : ℝ) (h : 0 < a) : a ^ 2 + b ^ 2 ≥ 2 * a * b := by
  nlinarith [sq_nonneg (a - b)]

theorem u : (1 : ℕ) + 1 = 2 := by
  norm_num
"""


def test_str_replace_changes_the_one_occurrence():
    out, why = str_replace(FILE, "  nlinarith [sq_nonneg (a - b)]", "  nlinarith [sq_nonneg (a - b), sq_nonneg (a + b)]")
    assert why is None and "sq_nonneg (a + b)" in out and out.count("nlinarith") == 1


def test_str_replace_refuses_what_is_not_there_and_shows_the_nearest_lines():
    out, why = str_replace(FILE, "  nlinarith [sq_nonneg (a + b)]", "x")
    assert out is None and "not found" in why and "4| " in why and "nlinarith [sq_nonneg (a - b)]" in why


def test_str_replace_refuses_an_old_text_found_twice_or_empty():
    out, why = str_replace(FILE, "theorem", "lemma")
    assert out is None and "occurs 2 times (lines 3, 6)" in why
    out, why = str_replace(FILE, "", "x")
    assert out is None and "empty" in why


def test_str_replace_is_exact_about_whitespace():
    out, why = str_replace(FILE, "nlinarith [sq_nonneg (a - b)] ", "x")     # a trailing space the file does not have
    assert out is None


def test_str_replace_deletes_with_an_empty_new_text():
    out, why = str_replace(FILE, "\ntheorem u : (1 : ℕ) + 1 = 2 := by\n  norm_num\n", "\n")
    assert why is None and "theorem u" not in out


def test_a_v4a_patch_is_located_by_its_context():
    patch = "@@ theorem t (a b : ℝ) (h : 0 < a) : a ^ 2 + b ^ 2 ≥ 2 * a * b := by\n-  nlinarith [sq_nonneg (a - b)]\n+  nlinarith [sq_nonneg (a - b), mul_pos h h]\n"
    out, why = apply_v4a(FILE, patch)
    assert why is None and "mul_pos h h" in out and "theorem u" in out


def test_a_v4a_patch_forgives_trailing_whitespace_and_takes_the_envelope():
    patch = "*** Begin Patch\n*** Update File: f3\n@@\n   norm_num   \n+  done\n*** End Patch"
    out, why = apply_v4a(FILE, patch)
    assert why is None and "  norm_num\n  done" in out


def test_a_v4a_hunk_goes_to_its_first_match_and_one_found_nowhere_changes_nothing():
    twice = "@@\n-theorem\n"
    f = "theorem\nx\ntheorem\n"
    out, why = apply_v4a(f, twice)
    assert why is None and out == "x\ntheorem\n"           # V4A's rule: the first match after the hunk before
    out, why = apply_v4a(FILE, "@@\n-  simp\n+  rfl\n")
    assert out is None and "not found" in why
    out, why = apply_v4a(FILE, "@@\nnot a patch line\n")
    assert out is None and "could not be read" in why


def test_several_hunks_apply_in_order():
    patch = ("@@\n theorem t (a b : ℝ) (h : 0 < a) : a ^ 2 + b ^ 2 ≥ 2 * a * b := by\n-  nlinarith [sq_nonneg (a - b)]\n+  positivity\n"
             "@@\n theorem u : (1 : ℕ) + 1 = 2 := by\n-  norm_num\n+  rfl\n")
    out, why = apply_v4a(FILE, patch)
    assert why is None and "positivity" in out and "  rfl" in out and "norm_num" not in out


def test_the_smallest_edits_between_two_files_turn_one_into_the_other():
    b = FILE.replace("  norm_num", "  decide").replace("import Mathlib\n", "import Mathlib\n\nopen Real\n")
    a = FILE
    cur = a
    for old, new in minimal_replacements(a, b):
        cur, why = str_replace(cur, old, new)
        assert why is None, why
    assert cur == b
    out, why = apply_v4a(a, minimal_v4a(a, b))
    assert why is None and out == b


def test_the_nearest_lines_show_a_very_long_line_cut_rather_than_nothing():
    f = "import Mathlib\n" + "def d := " + "x" * 3000 + "\ntheorem t : True := trivial\n"
    out, why = str_replace(f, "def d := y", "z")
    assert out is None and "2| def d := xxx" in why and " …" in why


def test_a_patch_cut_short_at_its_end_marker_or_already_applied_is_taken():
    once = "@@\n-  norm_num\n+  decide\n***"
    out, why = apply_v4a(FILE, once)
    assert why is None and "  decide" in out
    again, why = apply_v4a(out, "@@\n-  norm_num\n+  decide\n")           # the same change once more: already done
    assert why is None and again == out


def test_lines_of_the_compiled_file_map_back_to_the_models_own():
    from agents.edits import CODE_ADDED, line_map, to_own
    own = "theorem t : True := by\n  sorry\n"
    compiled = "import Mathlib\n\nnamespace Page\ndef d := 1\ntheorem t : True := by\n  (trace_state; sorry)\nend Page\n"
    m = line_map(own, compiled)
    assert m[5] == 1 and m[6] == 2 and m[1] is None and m[4] is None
    got = to_own([{"line": 6, "text": "unsolved goals"}, {"line": 4, "text": "bad def"}, {"line": 0, "text": "x"}], m)
    assert got[0]["line"] == 2 and got[1]["line"] == 0 and got[1]["text"].startswith(CODE_ADDED) and got[2]["line"] == 0
