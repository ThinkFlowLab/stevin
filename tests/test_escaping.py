"""Text crossing from one syntax into another (the escaping audit): a model's JSON with
LaTeX whose backslashes are single, JSON found with prose around it, a program's NaN or Infinity, the Chair's proposals."""

import json

import pytest

from agents import chair
from agents.schemas import extract_json, fix_latex_escapes, parse_claims, parse_pick, parse_result_line
from server.store import validate

# (what the model wrote inside a JSON string, what it meant)
CASES = [
    (r"$\gcd(m,n)$", r"$\gcd(m,n)$"),                                  # not JSON at all
    (r"$\frac{1}{2}$", r"$\frac{1}{2}$"),                              # JSON, with a form feed: silently wrong before
    (r"$\{x : x>0\}$", r"$\{x : x>0\}$"),                              # set braces: the whole reply was lost
    (r"$a\,b$ and $\|v\|$", r"$a\,b$ and $\|v\|$"),
    (r"$\bigl(\frac{a}{b}\bigr)^2 \nleq 1$", r"$\bigl(\frac{a}{b}\bigr)^2 \nleq 1$"),   # \b, \n words outside the old list
    (r"$a \ne b$ and $\to$", r"$a \ne b$ and $\to$"),                  # short commands inside mathematics
    (r"\textit{x}, \therefore, \top", r"\textit{x}, \therefore, \top"),  # known commands outside mathematics
    (r"$\mathbb{N}\setminus\{0\}$", r"$\mathbb{N}\setminus\{0\}$"),
    (r"price \$5", r"price \$5"),
    (r"line\ne.g. this", "line\ne.g. this"),                          # a real newline before "e.g." stays one
    (r"tab\there", "tab\there"),                                       # and a real tab before a word
    (r"already $\\frac{1}{2}$", r"already $\frac{1}{2}$"),             # doubled as JSON wants: left alone
    (r"été", "été"),
]


@pytest.mark.parametrize("written, meant", CASES)
def test_latex_backslashes_are_read_as_meant(written, meant):
    raw = '{"t": "' + written + '"}'
    assert json.loads(fix_latex_escapes(raw))["t"] == meant
    assert extract_json(raw) == {"t": meant}
    assert fix_latex_escapes(fix_latex_escapes(raw)) == fix_latex_escapes(raw)        # idempotent


def test_json_with_prose_around_it_is_found():
    assert extract_json('The answer is $x^{2}$.\n{"outcome": "answered"}') == {"outcome": "answered"}
    assert extract_json('{"a": 1} and then see {x}') == {"a": 1}
    assert extract_json("no JSON here, only {x}") is None


def test_the_conjecturer_and_the_librarian_read_single_backslashes():
    claims = parse_claims(r'{"reading": "x", "claims": [{"short": "s", "prose": "Let $S = \{1, 2, 3\} \subseteq \mathbb{N}$.", "kind": "definition"}]}')
    assert claims["claims"][0]["prose"] == r"Let $S = \{1, 2, 3\} \subseteq \mathbb{N}$."
    pick = parse_pick(r'{"paragraph": 2, "quote": "$\frac{a}{b} \neq 0$", "polarity": "states"}')
    assert pick["quote"] == r"$\frac{a}{b} \neq 0$"


def test_the_chairs_proposals_keep_their_latex():
    st = {"claims": [{"id": "c-c", "ref": "c1", "kind": "claim"}]}
    text, _, props, dropped = chair.actions('Here.\n```actions\n[{"propose": "row", "kind": "claim", "text": "$\\gcd(m,n)=1$ and $\\frac{a}{b}$", '
                                            '"beside": "c1"}]\n```', st["claims"])
    assert dropped == [] and props[0]["text"] == r"$\gcd(m,n)=1$ and $\frac{a}{b}$"


def test_a_programs_infinity_is_kept_as_a_word_and_no_event_carries_one():
    r = parse_result_line('{"status": "value", "value": Infinity, "notes": [NaN]}')
    assert r == {"status": "value", "value": "Infinity", "notes": ["NaN"]}
    ev = {"type": "say", "id": "sy-1", "board": "t", "page": "1", "author": "w", "text": "x", "source": "keyboard", "x": float("nan")}
    assert validate(ev) == "an event may not carry NaN or Infinity"


def test_a_reply_that_is_json_as_a_whole_is_read_whole_whatever_fences_its_strings_hold():
    """A cheat sheet whose `lemmas` hold a ```lean fence and whose sketch names `!₂[1, 1, 1]` is not read as the
    list [1, 1, 1], which would lose the whole sheet."""
    import json
    from agents.schemas import extract_json
    reply = json.dumps({"declarations": [{"name": "dist_comm"}], "sketch": "the vertex !₂[1, 1, 1] first",
                        "lemmas": "```lean\ntheorem c_x : (!₂[1, 1, 1] : EuclideanSpace ℝ (Fin 3)) 0 = 1 := by simp\n```",
                        "pitfalls": ["\\\\sqrt is not Lean"]}, ensure_ascii=False)
    assert extract_json(reply)["declarations"] == [{"name": "dist_comm"}]
    assert extract_json("Here it is:\n```json\n" + reply + "\n```")["sketch"].startswith("the vertex")
