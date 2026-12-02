"""Lean identifiers, in one place.

Lean's identifiers are not ASCII: `ρ`, `Zₙ`, `x'` and `«fractal dimension»` are all names, and an ASCII-only pattern
makes them invisible to `declared()`, `name_problems` and the theorem-name checks. The character classes follow Lean's
own `isLetterLike` and `isSubScriptAlnum` (Init/Meta, v4.34.1). Pure, standard library only; `agents/leanid.py` adds the
page's naming rule on top.

Every page's definitions and statements live in the namespace `Page`, the same on every page, so that a copied row
hashes the same at the source and the target. `qualify` and `unqualify` are what the kernel client uses to speak to Lean
about a constant inside it.
"""

from __future__ import annotations

import re

PAGE = "Page"

# Lean's isLetterLike: Greek without λ, Π, Σ; Coptic; polytonic Greek; letter-like symbols; mathematical alphanumerics
LETTER_LIKE = "α-κμ-ωΑ-ΟΡΤ-Ωϊ-ϻἀ-῾℀-⅏\U0001d49c-\U0001d59f"
SUBSCRIPT = "₀-₉ₐ-ₜᵢ-ᵪⱼ"
FIRST = f"A-Za-z_{LETTER_LIKE}"
REST = f"A-Za-z0-9_'!?{LETTER_LIKE}{SUBSCRIPT}"

ATOM = rf"(?:[{FIRST}][{REST}]*|«[^»\n]+»)"
IDENT = rf"{ATOM}(?:\.{ATOM})*"
# for a lookaround: a character that may continue an identifier
CONT = rf"[{REST}.»«]"

_ATOM_RE = re.compile(rf"^{ATOM}$")
_IDENT_RE = re.compile(rf"^{IDENT}$")
_PLAIN = re.compile(rf"^[{FIRST}][{REST}]*$")


def valid(name: object) -> bool:
    """A Lean name, dotted or not, each component plain or in guillemets."""
    return isinstance(name, str) and bool(_IDENT_RE.match(name))


def components(name: str) -> list[str]:
    """`Page.«fractal dimension».x` → ['Page', 'fractal dimension', 'x']: the components as Lean stores them."""
    return [a[1:-1] if a.startswith("«") else a for a in re.findall(ATOM, name)]


def plain(name: str) -> str:
    """The name as Lean prints it in messages: guillemets only where a component needs them."""
    return ".".join(c if _PLAIN.match(c) and c not in KEYWORDS else f"«{c}»" for c in components(name))


def same(a: str, b: str) -> bool:
    """`«r»` and `r` are the same constant."""
    return components(a) == components(b)


def qualify(name: str) -> str:
    """The constant a bare name inside `namespace Page` is: `claim_c19` → `Page.claim_c19`. Idempotent."""
    cs = components(name)
    if cs and cs[0] == PAGE:
        return name
    return f"{PAGE}.{name}"


def unqualify(name: str) -> str:
    """`Page.claim_c19` → `claim_c19`; a name outside the namespace is left as it is."""
    if name.startswith(PAGE + "."):
        return name[len(PAGE) + 1:]
    return name


def qualified(source: str, names: list[str]) -> tuple[list[str], dict[str, str]]:
    """The names to give Lean for a file, and the way back. Inside `namespace Page` a bare `claim_c19` is
    `Page.claim_c19` (`#print axioms` runs after `end Page`, comparator reads the constant); callers keep bare names.
    A file without the namespace, an older page's statement, keeps them bare."""
    if not namespaced(source):
        return list(names), {}
    sent = [qualify(n) for n in names]
    return sent, {plain(q): n for q, n in zip(sent, names)}


def unqualified(found: dict, back: dict[str, str]) -> dict:
    """`{Page.claim_c19: …}` from Lean back to the caller's `{claim_c19: …}`."""
    if not back:
        return found
    return {back.get(plain(k), k): v for k, v in found.items()}


def namespaced(source: str) -> bool:
    """Whether a file puts its declarations in `namespace Page`. Old pages' statements do not, and keep bare names.
    A rule on lines (R-237): asked where no outline is at hand (the kernel's side, a record's text before any read),
    and only to choose how a file is put together; what is put together is compiled, and the page's theorem is looked
    for at `Page.<name>` by `inspect`. Tests: tests/test_page_lean.py."""
    return bool(re.search(rf"^namespace\s+{PAGE}\s*$", source, re.M))


# Lean 4's keywords that cannot be a bare identifier (a selection that covers what a reading names: `fun`, `at`, …)
KEYWORDS = frozenset("""
at by calc deriving do else end example fun have if in inductive instance let local match mutual namespace
open private protected rec section show structure suffices then theorem universe variable where with abbrev
axiom class def from import lemma noncomputable opaque partial set_option termination_by decreasing_by
unsafe attribute export macro syntax notation infix infixl infixr prefix postfix scoped this nomatch nofun
""".split())


# ---- the page's naming rule ----
GREEK = {"alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ", "eta": "η",
         "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "rho": "ρ",
         "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
         "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Xi": "Ξ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω", "Upsilon": "Υ"}
_SUB = dict(zip("0123456789aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ"))


# what a mathematician's notation says around a name, as words a Lean identifier can carry: the page keeps the
# notation, Lean gets a name one can expect
_WRAPS = frozenset("mathrm mathit mathbf mathcal mathfrak mathsf mathtt mathscr mathbb boldsymbol bm operatorname text "
                   "textrm textit textbf textsf".split())
_ACCENTS = {"hat": "Hat", "widehat": "Hat", "bar": "Bar", "overline": "Bar", "tilde": "Tilde", "widetilde": "Tilde",
            "dot": "Dot", "ddot": "DDot", "vec": "Vec", "check": "Check", "breve": "Breve", "underline": "Under"}
_SUPS = {"*": "Star", "\\ast": "Star", "\\star": "Star", "T": "T", "\\top": "T", "\\intercal": "T", "\\mathsf{T}": "T",
         "\\mathrm{T}": "T", "-1": "Inv", "\\dagger": "Dagger", "+": "Plus", "\\perp": "Perp", "\\circ": "Circ",
         "\\prime": "'", "\\prime\\prime": "''"}
_SPACING = frozenset(", ! ; : quad qquad left right big Big bigl bigr Bigl Bigr displaystyle limits".split() + [" "])


def _arg(s: str, i: int) -> tuple[str, int]:
    """The TeX argument at `i`: a braced group's inside, a command, or one character; and the index after it."""
    while i < len(s) and s[i] == " ":
        i += 1
    if i >= len(s):
        return "", i
    if s[i] == "{":
        depth = 0
        for j in range(i, len(s)):
            depth += {"{": 1, "}": -1}.get(s[j], 0)
            if depth == 0:
                return s[i + 1:j], j + 1
        return s[i + 1:], len(s)
    if s[i] == "\\":
        m = re.match(r"\\([A-Za-z]+|.)", s[i:])
        j = i + len(m.group(0))
        if m.group(1) in _WRAPS or m.group(1) in _ACCENTS:     # `_\\text{causal}`: the command with its own argument
            _, j = _arg(s, j)
        return s[i:j], j
    return s[i], i + 1


def _closes_at_end(s: str, i: int) -> bool:
    """Whether the bracket at `i` closes at the very end of `s`: a name written with its arguments, `r(n)`, `d(x, y)`."""
    depth = 0
    for j in range(i, len(s)):
        depth += 1 if s[j] in "([" else -1 if s[j] in ")]" else 0
        if depth == 0:
            return not s[j + 1:].strip()
    return False


def _script(kind: str, a: str, sup: str) -> str:
    a = a.strip()
    if kind == "^":
        if a in _SUPS:
            return _SUPS[a]
        if re.fullmatch("'+", a):
            return a
        body = re.sub(rf"[^{REST}]", "", _tex(a, sup, top=False))
        return sup + body if body else ""
    body = _tex(a, sup, top=False)
    if body and all(ch in _SUB for ch in body):
        return "".join(_SUB[ch] for ch in body)
    body = re.sub(rf"[^{REST}]", "", body)
    return "_" + body if body else ""


def _tex(s: str, sup: str = "_", *, top: bool = True) -> str:
    """A name in TeX as the text of a Lean identifier: Greek kept (`\\rho` → ρ), a subscript of letters Lean has kept
    (`Z_n` → Zₙ) and any other `_…` (`M_{\\text{causal}}` → M_causal), a superscript as a word (`x^*` → xStar, `X^\\top`
    → XT, `f^{-1}` → fInv) or after `sup` (`A^{(M)}` → A_M), an accent after its base (`\\hat f` → fHat), the arguments
    a name is written with dropped (`r(n)` → r). Words stay apart for `lean_name` to join."""
    out, i = "", 0
    while i < len(s):
        c = s[i]
        if c == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", s[i:])
            cmd, i = m.group(1), i + len(m.group(0))
            if cmd in _WRAPS:
                a, i = _arg(s, i)
                out += _tex(a, sup, top=False)
            elif cmd in _ACCENTS:
                a, i = _arg(s, i)
                out += _tex(a, sup, top=False) + _ACCENTS[cmd]
            elif cmd in GREEK:
                out += GREEK[cmd]
            elif cmd in _SPACING:
                out += " " if cmd in (" ", "quad", "qquad") else ""
            else:
                out += cmd                     # \\cdot → cdot, \\infty → infty: a command's word
        elif c in "_^":
            a, i = _arg(s, i + 1)
            out += _script(c, a, sup)
        elif c in "([" and top and out.strip() and not re.search(r"\s", out.strip()) and _closes_at_end(s, i):
            break                              # the arguments a name of one word is written with: "$r(n)$" is r
        elif c in "{}":
            i += 1
        else:
            out += c
            i += 1
    return out


def lean_name(prose_name: str, *, sup: str = "_") -> str:
    """The Lean identifier a definition row's name becomes, by rule: always a
    plain identifier, so that the mathematician writes any notation and Lean gets a name one can expect. A name of one
    word is kept as Lean can write it (`r`, `ρ`, `Zₙ`, `x'`), its decorations as words (`A^{(M)}` → `A_M`, `x^*` →
    `xStar`, `\\hat f` → `fHat`); a name of several words becomes one identifier, lowerCamel ("fractal dimension" →
    `fractalDimension`). `sup="_sup_"` is the explicit form a superscript takes when the short one is another notation's
    on the page (`A^{(M)}` → `A_sup_M` beside `A_M`). Empty when nothing of a name is left."""
    s = (prose_name or "").strip().strip("$").strip()
    # a name that is a norm or an absolute value with its argument: `\\|x\\|_2` → norm₂, `|x|` → abs
    s = re.sub(r"^\\(?:\||lVert)[^\s]*?\\(?:\||rVert)(?=[_^]|$)", "norm", s)
    s = re.sub(r"^(?:\\(?:lvert|vert)[^\s]*?\\(?:rvert|vert)|\|[^|\s]*\|)(?=[_^]|$)", "abs", s)
    s = _tex(s, sup)
    words = [w for w in re.split(r"[\s\-–—/,;:()\[\]]+", s) if w]
    clean = [w for w in (re.sub(rf"[^{REST}]", "", w.strip(".\"`")) for w in words) if w]
    if not clean:
        return ""
    if len(clean) == 1:
        out = clean[0]
    else:
        first = clean[0][:1].lower() + clean[0][1:] if clean[0][:1].isupper() and not clean[0][1:2].isupper() else clean[0]
        out = first + "".join(w[:1].upper() + w[1:] for w in clean[1:])
    out = re.sub(rf"^[^{FIRST}]+", "", out)
    return out if _PLAIN.match(out) else ""


def lean_names(prose_names: str, *, sup: str = "_") -> list[str]:
    """The Lean names of a definition row that defines several notions, each by `lean_name`: "$p$, $K$, $F$ and $F_n$" →
    [p, K, F, Fₙ]; one name → [its name]. Split at commas, semicolons and "and" outside brackets, so "$d(x, y)$" stays
    one name (as one name, "p, K, F, F_n" would become `pKFFₙ`, and the Formaliser would declare a tuple of that name to
    pass gate 4)."""
    return [n for _, n in notations(prose_names, sup=sup)]


def notations(prose_names: str, *, sup: str = "_") -> list[tuple[str, str]]:
    """Each notation a row defines with its Lean name, `lean_names` paired with the words it came from:
    "$p$ and $F_n$" → [("$p$", "p"), ("$F_n$", "Fₙ")]; what the page shows a read-back and an audit."""
    parts, depth, cur = [], 0, ""
    for tok in re.split(r"(\s+and\s+|[,;()\[\]{}])", prose_names or ""):
        if tok in ("(", "[", "{"):
            depth += 1
        elif tok in (")", "]", "}"):
            depth = max(0, depth - 1)
        if depth == 0 and (tok in (",", ";") or re.fullmatch(r"\s+and\s+", tok or "")):
            parts.append(cur)
            cur = ""
        else:
            cur += tok or ""
    parts.append(cur)
    pairs = [(x.strip(), lean_name(x, sup=sup)) for x in parts if x.strip(" $")]
    if len(pairs) < 2:
        whole = (prose_names or "").strip()
        return [(whole, n) for n in [lean_name(whole, sup=sup)] if n]
    return [(x, n) for x, n in pairs if n]


def page_name(written: str) -> str | None:
    """The form a page keeps a declared name in (components joined by dots, written in guillemets by `decl_name`), or
    None when a component is no plain identifier: `«A^»` kept as `A^` is no Lean name, and read again
    it loses characters (`components("A^")` is `["A"]`). A page's names are plain, by rule (`lean_name`); a keyword in
    guillemets (`«fun»`) is plain here, since the generated Lean writes every page name in guillemets.
    It reads a name, not a file: guillemets around an identifier (R-237)."""
    cs = components(written)
    if not cs or not all(_PLAIN.match(c) for c in cs) or ".".join(cs) != re.sub(r"[«»]", "", written):
        return None
    return ".".join(cs)


def decl_name(name: str) -> str:
    """How the generated Lean writes a page name: always in guillemets (§2), the same constant as without."""
    return ".".join(f"«{c}»" for c in components(name)) if name else name
