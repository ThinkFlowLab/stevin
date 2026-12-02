"""Reading a model's reply: the JSON in it, with the LaTeX backslashes a model forgets to double repaired, and a
text field of it. Standard library only."""

from __future__ import annotations

import json
import re

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def extract_json(text: str):
    r"""The first JSON object or array in a reply, fenced or bare; None if there is none. LaTeX backslashes are repaired
    first (fix_latex_escapes), the reply as it came after that: read without it, `\{x\}` or `\gcd` loses a whole reply.
    Prose around an unfenced object is passed over: each `{` is tried in turn when the widest span is not JSON."""
    if not isinstance(text, str):
        return None
    found = [d for t in dict.fromkeys((fix_latex_escapes(text), text)) if (d := _extract(t)) is not None]
    # an object from either reading before a list from either (a reply valid as it came can be "repaired" into invalid
    # JSON, and the `[1, 1, 1]` of a `!₂[1, 1, 1]` inside it is not the reply)
    return next((d for d in found if isinstance(d, dict)), found[0] if found else None)


def _extract(text: str):
    try:                                        # a reply that is JSON as a whole is itself, whatever fences its strings hold
        d = json.loads(text.strip())            # (a ```lean fence inside a string is not the reply)
        if isinstance(d, (dict, list)):
            return d
    except json.JSONDecodeError:
        pass
    m = _FENCE.search(text)
    candidates = [m.group(1)] if m else []
    candidates.append(text)
    dec = json.JSONDecoder()
    candidates = [c.strip() for c in candidates]
    # the widest span of every candidate before any scan: a fence closed early by one inside a string yields a piece of
    # the reply; and an object from any candidate before a list from any (a fenced reply with ``` in its proof closes
    # the fence there, and its own "lemmas" list is not the reply)
    for opener, closer in (("{", "}"), ("[", "]")):
        for c in candidates:
            i, j = c.find(opener), c.rfind(closer)
            if 0 <= i < j:
                try:
                    return json.loads(c[i:j + 1])
                except json.JSONDecodeError:
                    pass
    for c in candidates:
        for opener in ("{", "["):
            at = c.find(opener)
            while at >= 0:                      # "The answer is $x^{2}$.\n{...}": the first brace is the formula's
                try:
                    d, _ = dec.raw_decode(c, at)
                    if isinstance(d, (dict, list)) and d:
                        return d
                except json.JSONDecodeError:
                    pass
                at = c.find(opener, at + 1)
    return None


def text_field(d: dict, k: str, required: bool = True) -> str | None:
    """The field `k` of a reply as stripped text; None when absent or blank, or ValueError("missing k") when required."""
    v = d.get(k)
    if isinstance(v, str) and v.strip():
        return v.strip()
    if required:
        raise ValueError(f"missing {k}")
    return None


_LATEX_WORDS = frozenset("""alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu xi pi rho sigma tau
 upsilon phi varphi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma Phi Psi Omega frac tfrac dfrac sqrt sum prod int oint lim sup inf
 max min log ln exp sin cos tan tanh gcd lcm deg dim ker det binom tbinom dbinom in ni notin subset subseteq supset supseteq cup cap
 setminus emptyset le leq ge geq ne neq lt gt ll gg approx sim simeq cong equiv to mapsto rightarrow Rightarrow leftarrow Leftarrow iff
 implies forall exists nexists neg land lor times cdot cdots ldots dots pm mp infty partial nabla mathbb mathcal mathrm mathbf mathfrak
 mathit mathsf boldsymbol operatorname text textbf textit textrm texttt textsf left right big Big bigg Bigg bigl bigr Bigl Bigr biggl
 biggr langle rangle lfloor rfloor lceil rceil lvert rvert lVert rVert vert Vert bar hat tilde vec overline underline overbrace
 underbrace widehat widetilde begin end quad qquad not mid nmid parallel perp circ bullet star oplus otimes ell Re Im Pr bmod pmod mod
 top bot flat natural sharp triangle triangleleft triangleright therefore because backslash blacksquare square boxed nleq ngeq nless
 ngtr ncong nsubseteq nsupseteq nsubset newline nolimits limits restriction rightharpoonup hookrightarrow twoheadrightarrow
 rightrightarrows longrightarrow longmapsto uparrow downarrow updownarrow nearrow searrow uplus bigcup bigcap bigoplus bigotimes
 bigvee bigwedge wedge vee frak tfrac dfrac binom label tag displaystyle textstyle scriptstyle phantom hspace vspace""".split())
_BACKSLASH = re.compile(r'\\(\\|u[0-9a-fA-F]{4}|[A-Za-z]+|.)', re.S)


def fix_latex_escapes(s: str) -> str:
    r"""A model that was told to double its backslashes often does not: `"$\gcd$"` is not JSON, and `"$\frac12$"` is JSON
    with a form feed in it, silently. Each backslash is read in turn:
    - `\\` stays a pair, `\"`, `\/` and `\u` with four hex digits stay JSON's escapes;
    - before any other character JSON does not allow (`\{`, `\,`, `\|`, `\$`, `\ `, `\(`), the backslash is doubled;
    - before letters it is LaTeX, and doubled, inside mathematics (an odd number of `$` since the last `"`), or where the
      letters are a LaTeX command of three or more; otherwise it stays JSON's (`\n` before "e.g.", `\t` before a word).
    Idempotent: a doubled backslash is a pair and stays."""
    def fix(m: re.Match) -> str:
        tok = m.group(1)
        if tok == "\\" or tok in ('"', "/") or (len(tok) == 5 and tok[0] == "u" and re.fullmatch(r"u[0-9a-fA-F]{4}", tok)):
            return m.group(0)
        if not tok[0].isalpha():
            return "\\\\" + tok
        if tok[0] not in "bfnrtu":
            return "\\\\" + tok
        start = s.rfind('"', 0, m.start()) + 1
        dollars = len(re.findall(r"(?<!\\)\$", s[start:m.start()]))
        if dollars % 2 == 1 or (tok in _LATEX_WORDS and len(tok) >= 3):
            return "\\\\" + tok
        return m.group(0)
    return _BACKSLASH.sub(fix, s) if isinstance(s, str) else s
