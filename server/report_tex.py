"""A page as a technical report in LaTeX (artifact mode, doc/spec/5-agents/report.md): code builds every fact,
prose only goes around them. Pure: no aiohttp, no model; a function of the page's log, the prose and the versions.

The prose of each section (a model's in the writer job, `default_prose` without one) is LaTeX in which the facts are
macros that code expands here, never text a model typed:

    \\row{c3}          the row's identifier and its mark, inline
    \\rowtext{c3}      the row's prose, quoted, with identifier and mark
    \\result{c3}       a result: the read-back of its signed statement (else its prose), the mark as the fold computes it,
                      the Lean statement's place in Appendix B, the Critic's breakdown as the proof sketch when `proved`
    \\answer{q1}       the Genius's answer to a question, its steps labelled
    \\experiment{c3}   a table of the row's experiments, each program's file in the bundle
    \\fig{f1}          the diagram row's figure, drawn by code from its ink
    \\cite{key}        only keys of the bibliography code built (`bibliography`)

On a tutor page (R-149) the report is a learning report: why the subject was learnt, what
was covered, what the exercises showed and the sources (`LEARNING_SECTIONS`), with two macros of its own:

    \\syllabus{y1}     the syllabus row, its sections in order, those taught ticked
    \\exercise{w2}     an exercise: its words, its mark (`answered` or `open`), its level and section, the hints taken and
                      the Critic's remarks on the answer (each a gap or a nitpick); its Lean, unsigned, in the appendix

`check_prose` refuses everything else that could say more than the record: an unknown row or key, a theorem-like
environment written by hand, a mark word set as one, and every command that reads or writes a file or redefines one.
Every `proved`, `refuted` and `known` in the PDF therefore comes from `server/marks.py` through the fold (invariants 1
and 2). The compile runs confined and offline as well (server/report_build.py); the gates are for what the report says.
"""

from __future__ import annotations

import re
import unicodedata

from server.marks import axioms_said
from server.store import fold

SECTIONS = ("abstract", "introduction", "related", "background", "results", "discussion", "conclusion")
HEADINGS = {"introduction": "Introduction", "related": "Related work", "background": "Background",
            "results": "Main result and experiments", "discussion": "Discussion", "conclusion": "Conclusion"}
# a tutor page's report (R-149): what was learnt and why
LEARNING_SECTIONS = ("abstract", "why", "covered", "exercises", "sources", "conclusion")
LEARNING_HEADINGS = {"why": "Why this subject", "covered": "What was covered", "exercises": "What the exercises showed",
                     "sources": "Sources", "conclusion": "Conclusion"}
MARK_WORDS = ("proved", "refuted", "known", "open", "answered")
ROW_MACROS = ("row", "rowtext", "result", "answer", "experiment", "fig", "syllabus", "exercise")


def learning(p) -> bool:
    """A tutor page's report is a learning report (R-149)."""
    return ((p.state.get("page") or {}).get("kind")) == "tutor"


def sections_of(p) -> tuple:
    return LEARNING_SECTIONS if learning(p) else SECTIONS


def headings_of(p) -> dict:
    return LEARNING_HEADINGS if learning(p) else HEADINGS


def facts_section(p) -> str:
    """The section that holds the tables code writes (resultstable, howworked)."""
    return "exercises" if learning(p) else "results"

# Commands a page's text or the writer's prose may not use: they read or write files, run programs, change how TeX reads
# its input, or redefine what the style defines. The compile's walls stop the first two anyway (no shell escape,
# openin_any=p, no network); a hit here is a refusal with a reason, so the writer can repair it.
FORBIDDEN = ("input", "include", "includeonly", "InputIfFileExists", "openin", "openout", "read", "readline", "write",
             "immediate", "special", "directlua", "latelua", "catcode", "lccode", "uccode", "def", "edef", "gdef", "xdef",
             "let", "futurelet", "newcommand", "renewcommand", "providecommand", "DeclareRobustCommand", "newenvironment",
             "renewenvironment", "csname", "endcsname", "expandafter", "makeatletter", "makeatother", "usepackage",
             "RequirePackage", "documentclass", "includegraphics", "pdfximage",
             "pdfobj", "pdfliteral", "pdfinclude", "scantokens", "everyjob", "everypar", "output", "jobname", "endinput",
             "lowercase", "uppercase", "newread", "newwrite", "closein", "closeout", "shipout", "bibliography",
             "bibliographystyle", "nocite", "addcontentsline", "label", "url", "href", "stevinmark")
HAND_ENVS = ("theorem", "lemma", "proposition", "corollary", "proof", "claim", "conjecture", "definition", "example")

# Unicode the page's text uses that pdflatex's utf8 does not know: declared in the style (\DeclareUnicodeCharacter), so it
# works in text and in mathematics alike; anything else outside Latin letters becomes a visible [U+XXXX] (`unknown_chars`).
UNICODE = {
    "ℝ": r"\mathbb{R}", "ℕ": r"\mathbb{N}", "ℤ": r"\mathbb{Z}", "ℚ": r"\mathbb{Q}", "ℂ": r"\mathbb{C}", "𝕜": r"\Bbbk",
    "≤": r"\le", "≥": r"\ge", "≠": r"\neq", "→": r"\to", "←": r"\leftarrow", "↦": r"\mapsto", "↔": r"\leftrightarrow",
    "⇒": r"\Rightarrow", "⇔": r"\Leftrightarrow", "⟹": r"\Longrightarrow", "⟶": r"\longrightarrow", "↑": r"\uparrow",
    "↓": r"\downarrow", "∈": r"\in", "∉": r"\notin", "∋": r"\ni", "⊆": r"\subseteq", "⊂": r"\subset", "⊇": r"\supseteq",
    "⊃": r"\supset", "∪": r"\cup", "∩": r"\cap", "⋃": r"\bigcup", "⋂": r"\bigcap", "∀": r"\forall", "∃": r"\exists",
    "∄": r"\nexists", "¬": r"\neg", "∧": r"\wedge", "∨": r"\vee", "∞": r"\infty", "·": r"\cdot", "⋅": r"\cdot",
    "×": r"\times", "÷": r"\div", "√": r"\surd", "∑": r"\sum", "∏": r"\prod", "∫": r"\int", "∂": r"\partial",
    "∇": r"\nabla", "∘": r"\circ", "≈": r"\approx", "≡": r"\equiv", "≅": r"\cong", "≃": r"\simeq", "∼": r"\sim",
    "⊢": r"\vdash", "⟨": r"\langle", "⟩": r"\rangle", "‖": r"\|", "∣": r"\mid", "⌊": r"\lfloor", "⌋": r"\rfloor",
    "⌈": r"\lceil", "⌉": r"\rceil", "∅": r"\emptyset", "⊥": r"\bot", "⊤": r"\top", "±": r"\pm", "∓": r"\mp",
    "′": r"{}^{\prime}", "≪": r"\ll", "≫": r"\gg", "⋯": r"\cdots", "ℓ": r"\ell", "∠": r"\angle", "△": r"\triangle",
    "⊗": r"\otimes", "⊕": r"\oplus", "⊓": r"\sqcap", "⊔": r"\sqcup", "∗": r"\ast", "•": r"\bullet", "≺": r"\prec",
    "≻": r"\succ", "⊊": r"\subsetneq", "∖": r"\setminus", "↪": r"\hookrightarrow", "↠": r"\twoheadrightarrow",
    "⁻": r"{}^{-}", "⁺": r"{}^{+}", "¹": r"{}^{1}", "²": r"{}^{2}", "³": r"{}^{3}", "⁰": r"{}^{0}", "⁴": r"{}^{4}",
    "⁵": r"{}^{5}", "⁶": r"{}^{6}", "⁷": r"{}^{7}", "⁸": r"{}^{8}", "⁹": r"{}^{9}", "ⁿ": r"{}^{n}", "ᶜ": r"{}^{c}",
    "₀": r"{}_{0}", "₁": r"{}_{1}", "₂": r"{}_{2}", "₃": r"{}_{3}", "₄": r"{}_{4}", "₅": r"{}_{5}", "₆": r"{}_{6}",
    "₇": r"{}_{7}", "₈": r"{}_{8}", "₉": r"{}_{9}", "ᵢ": r"{}_{i}", "ⱼ": r"{}_{j}", "ₙ": r"{}_{n}", "ₖ": r"{}_{k}",
    "ₘ": r"{}_{m}", "ₓ": r"{}_{x}", "𝓝": r"\mathcal{N}", "∮": r"\oint", "⨆": r"\bigsqcup", "∁": r"\complement",
    "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta", "ε": r"\varepsilon", "ϵ": r"\epsilon", "ζ": r"\zeta",
    "η": r"\eta", "θ": r"\theta", "ϑ": r"\vartheta", "ι": r"\iota", "κ": r"\kappa", "λ": r"\lambda", "μ": r"\mu",
    "ν": r"\nu", "ξ": r"\xi", "π": r"\pi", "ρ": r"\rho", "σ": r"\sigma", "ς": r"\varsigma", "τ": r"\tau",
    "υ": r"\upsilon", "φ": r"\varphi", "ϕ": r"\phi", "χ": r"\chi", "ψ": r"\psi", "ω": r"\omega", "Γ": r"\Gamma",
    "Δ": r"\Delta", "Θ": r"\Theta", "Λ": r"\Lambda", "Ξ": r"\Xi", "Π": r"\Pi", "Σ": r"\Sigma", "Υ": r"\Upsilon",
    "Φ": r"\Phi", "Ψ": r"\Psi", "Ω": r"\Omega", "…": r"\ldots", "✓": r"\checkmark", "⚠": r"\triangle",
    "−": "-", "↥": r"\uparrow", "⇑": r"\Uparrow", "⬝": r"\cdot", "ᵥ": r"{}_{v}",
}
LIGATURES = {"ﬁ": "fi", "ﬀ": "ff", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "˝": '"'}   # a PDF's text layer, as a paper's passage has it
TEXT_OK = set("—–“”‘’«»°§¶£€")          # utf8.def knows these in text


def known_char(ch: str) -> bool:
    if ord(ch) < 128 or ch in UNICODE or ch in TEXT_OK:
        return True
    return unicodedata.category(ch).startswith("L") and ord(ch) < 0x180      # Latin letters with accents (T1 fonts)


def unknown_chars(s: str) -> str:
    return "".join(LIGATURES.get(ch) or (ch if known_char(ch) else f"[U+{ord(ch):04X}]") for ch in s)


TEXT_ESC = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}",
            "~": r"\textasciitilde{}", "^": r"\textasciicircum{}", "$": r"\$", "<": r"\textless{}", ">": r"\textgreater{}",
            "|": r"\textbar{}"}


def esc(s) -> str:
    """Plain text, every special character escaped."""
    return "".join(TEXT_ESC.get(ch, ch) for ch in unknown_chars(str(s or "")))


MATH = re.compile(r"(\$\$.+?\$\$|\$[^$]+?\$|\\\(.+?\\\)|\\\[.+?\\\])", re.S)
CODE = re.compile(r"`([^`\n]+)`")
BOLD = re.compile(r"\*\*([^*\n]+)\*\*")
CS = re.compile(r"\\([A-Za-z@]+|.)")


def forbidden_in(s: str) -> list[str]:
    found = []
    for m in CS.finditer(s):
        name = m.group(1)
        if name in FORBIDDEN or (name in ("begin", "end") and s[m.end():m.end() + 10].startswith("{document}")):
            found.append("\\" + name)
    if "^^" in s:
        found.append("^^")
    return found


def balanced(s: str) -> bool:
    depth = 0
    for m in re.finditer(r"\\.|[{}]", s):
        t = m.group(0)
        if t == "{":
            depth += 1
        elif t == "}":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def math_ok(m: str) -> str:
    """A formula from the page, as LaTeX; one that could do harm or would not compile is set as text instead."""
    body = unknown_chars(m)
    if forbidden_in(body) or not balanced(body) or "\n\n" in body:
        return r"\texttt{" + esc(m) + "}"
    if body.startswith("$$") or body.startswith(r"\["):
        inner = body[2:-2]
        return r"\[" + inner + r"\]"
    if body.startswith(r"\("):
        return "$" + body[2:-2] + "$"
    return body


def tex_text(s) -> str:
    """Text the page carries (a row's prose, a read-back, a breakdown): mathematics between dollars kept as LaTeX, the rest
    escaped; `code` in typewriter, **bold** in bold, blank lines as paragraphs."""
    s = str(s or "")
    out = []
    for i, part in enumerate(MATH.split(s)):
        if i % 2:
            out.append(math_ok(part))
            continue
        pos, chunk = 0, []
        for m in re.finditer(r"`([^`\n]+)`|\*\*([^*\n]+)\*\*", part):
            chunk.append(esc(part[pos:m.start()]))
            chunk.append(r"\texttt{" + esc(m.group(1)) + "}" if m.group(1) is not None else r"\textbf{" + esc(m.group(2)) + "}")
            pos = m.end()
        chunk.append(esc(part[pos:]))
        out.append("".join(chunk))
    return "".join(out).replace("\n\n", "\n\n\\noindent ").strip()


def clip(s, n: int) -> str:
    """At most n characters, never cutting a formula: a cut inside one moves to before it."""
    s = " ".join(str(s or "").split())
    if len(s) <= n:
        return s
    cut = n - 1
    for m in MATH.finditer(s):
        if m.start() < cut < m.end():
            cut = m.start()
            break
    return s[:cut].rstrip() + "…"


def breakable(tex: str, every: int = 10, longer: int = 28) -> str:
    """Escaped text whose long unbroken words (a container digest, a hash) may break across lines."""
    def cut(m):
        w = m.group(0)
        return "\\allowbreak{}".join(w[i:i + every] for i in range(0, len(w), every))
    return re.sub(rf"[A-Za-z0-9:@]{{{longer},}}", cut, tex)


def path_tex(path: str) -> str:
    """A file's path in typewriter, breakable after / - _ ."""
    return r"\texttt{" + re.sub(r"(/|-|\\_|\.)", r"\1\\allowbreak{}", esc(path)) + "}"


def lean_tex(code: str) -> str:
    """Lean source as typewriter text that keeps its indentation and breaks only at spaces; Unicode as declared."""
    lines = []
    for line in (code or "").rstrip().splitlines():
        lead = len(line) - len(line.lstrip(" "))
        body = esc(line.lstrip(" ")).replace(" ", r"\ ")
        lines.append((rf"\hspace*{{{lead * 0.5:g}em}}" if lead else "") + (body or r"\mbox{}"))
    return "\\begin{leancode}\n" + "\\\\\n".join(lines) + "\n\\end{leancode}"


# ---- the page, as facts ----

LANG_EXT = {"python": "py", "sage": "sage", "gap": "g", "gp": "gp", "maxima": "mac", "singular": "sing"}


def slug(s: str, n: int = 40) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(s or "").lower()).strip("-")[:n] or "x"


class Page:
    """The facts a report may state, from the log: the fold's rows with their marks, the full programs, the figures, the
    papers, the Chair's thread, the jobs."""

    def __init__(self, board: str, page: str, events: list[dict]):
        self.board, self.page, self.events = board, page, events
        self.state = fold(events)
        self.seq = self.state["seq"]
        self.rows = sorted((c for c in self.state["claims"] if not c.get("forgotten") and c.get("ref")),
                           key=lambda c: (c.get("place") if c.get("place") is not None else 10 ** 6, c.get("seq") or 0))
        self.by_ref = {c["ref"]: c for c in self.rows}
        self.ref_of = {c["id"]: c["ref"] for c in self.state["claims"] if c.get("ref")}
        by_id = {e.get("id"): e for e in events if e.get("id")}
        self.outputs = {e["id"]: e for e in events if e.get("type") == "output"}
        # every experiment on the record with its program, in order; the fold keeps only the last few and no code
        self.experiments: dict[str, list[dict]] = {}
        for e in events:
            if e.get("type") == "evidence" and e.get("code") and self.ref_of.get(e.get("claimId")) in self.by_ref:
                self.experiments.setdefault(self.ref_of[e["claimId"]], []).append(e)
        self.figures = {e["id"]: e for e in events if e.get("type") == "figure"}
        self.signed = {e.get("statementId") for e in events if e.get("type") == "signature"}
        self.statements = {e["id"]: e for e in events if e.get("type") == "statement"}
        self.tolds = [e for e in events if e.get("type") == "told"]
        self.by_id = by_id
        self.papers = [p for p in self.state.get("papers") or [] if not p.get("forgotten")]
        self.thread = self.state.get("thread") or []
        self.certificates = {e["id"]: e for e in events if e.get("type") == "certificate"}

    def exercise_statement(self, ref: str) -> dict | None:
        """An exercise's statement the Critic agreed with (not signed: R-148), or None."""
        agreed = {e.get("statementId") for e in self.events if e.get("type") == "check" and e.get("stage") == "statement"
                  and e.get("agree") is True and self.ref_of.get(e.get("claimId")) == ref}
        sts = [s for s in self.statements.values() if s["id"] in agreed]
        return sts[-1] if sts else None

    def exercise_rows(self) -> list[str]:
        return [c["ref"] for c in self.rows if c.get("kind") == "exercise"]

    def small_print(self, ref: str) -> str:
        """The row's small print, as the fold computes it (it names the toolchain, never the machine)."""
        return str(self.by_ref[ref].get("smallPrint") or "")

    def mark(self, ref: str) -> list[str]:
        if self.by_ref[ref].get("kind") == "assumption":      # assumed, not open; no mark word, so no swatch
            return ["assumed"]
        return list(self.by_ref[ref].get("marks") or ["open"])

    def signed_statement(self, ref: str) -> dict | None:
        c = self.by_ref[ref]
        sid = c.get("signedStatementId") or c.get("readStatementId")     # read in place of a signature: a tutor's derived result
        return self.statements.get(sid) if sid in self.signed or sid == c.get("readStatementId") else None

    def ink_strokes(self, ref: str) -> list[dict]:
        """The mathematician's own handwriting of a row still on the page, for `\\ink{ref}`: as strokes_pdf takes them. Not
        an agent's figure, and not typed text, which is the row's text already."""
        ids = set(self.by_ref[ref].get("strokeIds") or []) if ref in self.by_ref else set()
        return [{"colour": s.get("colour"), "weight": float(s.get("size") or 2) / 2, "points": s["points"]}
                for s in self.state.get("strokes") or [] if s["id"] in ids and not s.get("figureId") and not s.get("typed") and s.get("points")]

    def lean_rows(self) -> list[str]:
        """The rows whose signed statement Appendix B lists, in reading order."""
        return [r for r in self.by_ref if self.signed_statement(r)]

    def program_files(self) -> dict[str, dict]:
        """experiments/<ref>/<n>-<purpose>-<status>.<ext> for every experiment and figure program: path -> its event and output."""
        files: dict[str, dict] = {}
        for ref, evs in self.experiments.items():
            for n, e in enumerate(evs, 1):
                stem = f"experiments/{ref}/{n}-{slug(e.get('purpose'), 12)}-{slug(e.get('status'), 20)}"
                out = (self.outputs.get(e.get("outputId")) or {}).get("text") or e.get("stdout") or ""
                files[f"{stem}.{LANG_EXT.get(e.get('language') or 'python', 'txt')}"] = {"event": e, "stdout": out, "ref": ref, "stem": stem}
        for c in self.rows:
            fg = self.figures.get(c.get("figureId") or "")
            if fg and fg.get("code"):
                stem = f"experiments/{c['ref']}/figure"
                files[f"{stem}.py"] = {"event": fg, "stdout": fg.get("stdout") or "", "ref": c["ref"], "stem": stem, "figure": True}
        return files


# ---- the bibliography: only what the record identifies ----

def _bib_field(s) -> str:
    return "{" + esc(clip(s, 400)) + "}"


def bibliography(p: Page, versions: dict) -> dict[str, dict]:
    """key -> {"bib": the entry, "what": one line}. Papers attached and identified by code, the sources of verified
    citations, and the tools that graded the proofs; nothing from a model's memory."""
    out: dict[str, dict] = {}
    for paper in p.papers:
        idf = paper.get("identified") or {}
        key = f"paper-{paper.get('ref') or slug(paper.get('name'))}"
        authors = paper.get("authors") or []
        fields = {"title": paper.get("title") or paper.get("name"), "author": " and ".join(authors) if authors else None}
        if idf.get("status") == "published":
            fields.update(doi=idf.get("doi"), note=idf.get("journalRef"))
        elif idf.get("status") == "preprint":
            fields.update(note=f"arXiv:{idf.get('arxiv')}{idf.get('version') or ''}, preprint")
        else:
            fields.update(note="not identified; attached to the page as " + str(paper.get("name") or "a file"))
        out[key] = {"fields": fields, "what": f"paper {paper.get('ref')} attached to the page", "kind": "misc"}
    for c in p.rows:
        for ci in (c.get("record") or {}).get("citations") or []:
            pid = str(ci.get("paperId") or "")
            if pid.startswith("page:"):
                continue                         # an attached paper: already above
            key = "cite-" + slug(pid, 60)
            if key in out:
                continue
            authors = ci.get("authors")
            fields = {"title": ci.get("title") or pid, "author": " and ".join(authors) if isinstance(authors, list) else authors,
                      "year": ci.get("year"), "note": ci.get("venue"), "howpublished": ci.get("url") or (f"arXiv:{pid}" if re.match(r"^\d{4}\.\d{4,5}", pid) else None)}
            out[key] = {"fields": fields, "what": f"source of a verified passage on {c['ref']}", "kind": "misc"}
    import json as _json
    for td in p.tolds:                       # the named theorems the tutor read in full: ProofWiki, CC BY-SA
        for u in td.get("pulled") or []:
            if u.get("tool") != "named.get":
                continue
            try:
                title = str(_json.loads(u.get("args") or "{}").get("title") or "").strip()
            except ValueError:
                title = ""
            if title and f"named-{slug(title, 60)}" not in out:
                out[f"named-{slug(title, 60)}"] = {"fields": {"title": title, "author": "{ProofWiki contributors}",
                                                              "howpublished": "https://proofwiki.org/wiki/" + title.replace(" ", "_"),
                                                              "note": "CC BY-SA 3.0, via the NaturalProofs dataset"},
                                                   "what": "an entry of the index of named theorems the tutor quoted", "kind": "misc"}
    v = versions or {}
    out["lean4"] = {"fields": {"title": "The Lean 4 theorem prover", "author": "{Lean FRO}", "note": f"toolchain {v.get('toolchain') or '?'}",
                               "howpublished": "https://lean-lang.org"}, "what": "the kernel", "kind": "misc"}
    out["mathlib"] = {"fields": {"title": "The Lean mathematical library", "author": "{The mathlib Community}",
                                 "note": f"revision {str(v.get('mathlib_rev') or '?')[:12]}", "howpublished": "https://github.com/leanprover-community/mathlib4"},
                      "what": "Mathlib", "kind": "misc"}
    if v.get("checker") == "lake comparator":     # since Lean v4.35.0, part of the toolchain (invariant 4)
        out["comparator"] = {"fields": {"title": "lake comparator: checking a proof against a frozen statement", "author": "{Lean FRO}",
                                        "note": f"part of Lean {v.get('toolchain') or '?'}{', --paranoid' if v.get('paranoid') else ''}",
                                        "howpublished": "https://lean-lang.org"},
                             "what": "the certificate check", "kind": "misc"}
    else:
        out["comparator"] = {"fields": {"title": "comparator: checking a proof against a frozen statement", "author": "{Lean FRO}",
                                        "note": f"tag {v.get('comparator_tag') or '?'}", "howpublished": "https://github.com/leanprover/comparator"},
                             "what": "the certificate check", "kind": "misc"}
    return out


def bib_text(bib: dict[str, dict]) -> str:
    entries = []
    for key, b in bib.items():
        fields = ",\n".join(f"  {k} = {_bib_field(v) if not str(v).startswith('{') else '{' + str(v) + '}'}"
                            for k, v in b["fields"].items() if v)
        entries.append(f"@{b['kind']}{{{key},\n{fields}\n}}")
    return "\n\n".join(entries) + "\n"


# ---- the macros ----

def mark_tex(p: Page, ref: str) -> str:
    c = p.by_ref[ref]
    marks = p.mark(ref)
    preprint = "known" in marks and any(((ci.get("identified") or {}).get("status") == "preprint")
                                        for ci in (c.get("record") or {}).get("citations") or [])
    return " + ".join(rf"\stevinmark{{{m}}}" for m in marks if m in MARK_WORDS) + (r"\,\textsf{(preprint)}" if preprint else "")


def row_tex(p: Page, ref: str) -> str:
    return rf"\textsf{{{ref}}}\,({mark_tex(p, ref)})"


def rowtext_tex(p: Page, ref: str) -> str:
    c = p.by_ref[ref]
    return ("\\begin{rowquote}\n" + rf"\textsf{{{ref}}} \textsf{{{esc(c.get('kind') or 'row')}}} \hfill {mark_tex(p, ref)}\par" + "\n"
            + tex_text(c.get("prose")) + "\n\\end{rowquote}")


def result_tex(p: Page, ref: str, lean_no: dict[str, int]) -> str:
    c = p.by_ref[ref]
    rec = c.get("record") or {}
    st = p.signed_statement(ref)
    kind = {"example": "Example", "definition": "Definition", "assumption": "Assumption", "question": "Question"}.get(c.get("kind"), "Claim")
    lines = [rf"\begin{{stevinresult}}{{{kind} {ref}}}{{{mark_tex(p, ref)}}}\label{{res-{ref}}}"]
    if st:
        lines.append(tex_text(st.get("readback")))
        lines.append(rf"\par\smallskip{{\footnotesize Read back from the signed Lean statement \texttt{{{esc(st.get('name'))}}}, "
                     rf"Appendix~\ref{{lean-{ref}}}. As written on the page: {tex_text(clip(c.get('prose'), 600))}}}")
    else:
        lines.append(tex_text(c.get("prose")))
    lines.append(rf"\par\smallskip{{\footnotesize\itshape {esc(p.small_print(ref))}}}")
    lines.append(r"\end{stevinresult}")
    marks = p.mark(ref)
    bd = rec.get("breakdown")
    ce = rec.get("certificate")
    if "proved" in marks and bd:
        env = (p.by_id.get(ce.get("id")) or {}).get("env") if ce else None
        envnote = ""
        if ce and ce.get("pending"):
            # a tentative proof (R-272): a proof in the report, said not to have passed the certificate check yet
            envnote = (r"\footnote{Compiled by the Lean kernel against the signed statement, with the permitted axioms "
                       rf"({esc(axioms_said(ce))}); the certificate check, with its paranoid replay, had not finished when "
                       r"this report was written.}")
        elif isinstance(env, dict):
            envnote = (rf"\footnote{{Kernel-checked under {esc(env.get('toolchain'))}, Mathlib {esc(str(env.get('mathlib') or '')[:12])}; "
                       rf"axioms {esc(axioms_said(ce or {}))}; the proof is "
                       rf"\texttt{{lean/Solutions/{esc(st.get('name') if st else '?')}.lean}} in the bundle.}}")
        lines.append(rf"\begin{{proofsketch}}{envnote}" + "\n" + tex_text(bd.get("text")) + "\n" + r"\end{proofsketch}")
    for ci in rec.get("citations") or []:
        if ci.get("passage") and "known" in marks:
            loc = ci.get("locator") or {}
            where = (f", p.~{loc.get('page')}" if loc.get("page") is not None else "")
            lines.append(r"\begin{quote}\small ``" + tex_text(clip(ci.get("passage"), 900)) + "''" + esc(where) + r"\end{quote}")
    return "\n".join(lines)


def answer_tex(p: Page, ref: str) -> str:
    rec = p.by_ref[ref].get("record") or {}
    rp = (rec.get("replies") or {}).get("answer") or next(iter((rec.get("replies") or {}).values()), None)
    if not rp:
        return rowtext_tex(p, ref)
    lines = [rowtext_tex(p, ref) + rf"\label{{res-{ref}}}", r"\begin{stevinanswer}", tex_text(rp.get("short"))]
    steps = rp.get("steps") or []
    if steps:
        lines.append(r"\begin{enumerate}\small")
        for s in steps:
            label = s.get("label") or "step"
            adopted = f" (adopted as \\textsf{{{p.ref_of.get(s['adopted'].get('claimId'), '?')}}})" if s.get("adopted") else ""
            rf = s.get("reference") or {}
            ref = (rf"{{\footnotesize\ (the reference exists: {esc(rf.get('label'))}"
                   + (f", under the title {esc(chr(8220) + rf['otherTitle'] + chr(8221))}" if rf.get("otherTitle") else "")
                   + ("; " + esc("; ".join(f"{d['part']} differs" for d in rf["differs"])) if rf.get("differs") else "")
                   + ("" if s.get("citation") else "; passage not checked") + ")}") if rf.get("exists") else ""
            lines.append(rf"\item \emph{{{esc(label)}}}: {tex_text(s.get('text'))}{ref}{adopted}")
        lines.append(r"\end{enumerate}")
    for o in rp.get("objections") or []:
        lines.append(r"\par\noindent{\small\itshape The Critic, an open objection: " + tex_text(o.get("text")) + "}")
    lines.append(r"\par{\footnotesize\itshape " + esc(rp.get("provenance")) + "}")
    lines.append(r"\end{stevinanswer}")
    return "\n".join(lines)


def experiment_tex(p: Page, ref: str, files: dict[str, dict]) -> str:
    mine = [(path, f) for path, f in files.items() if f["ref"] == ref and not f.get("figure")]
    if not mine:
        return ""
    rows = []
    for path, f in mine:
        e = f["event"]
        sb = e.get("sandbox") or {}
        rows.append(rf"{path_tex(path.split('/', 1)[1])} & {esc(e.get('purpose'))} & {esc(e.get('status'))} & "
                    rf"{tex_text(clip(e.get('text'), 260))} & {esc(sb.get('wallS'))} \\")
    return longtable(r"p{0.25\linewidth}p{0.09\linewidth}p{0.13\linewidth}p{0.38\linewidth}r",
                     r"program & purpose & outcome & what it found & s", "\n".join(rows),
                     rf"Experiments on \textsf{{{ref}}}: every program the Experimenter ran on it, in order. Each file is in the bundle; "
                     r"Appendix~\ref{app-bundle} says how to run it again." + rf"\label{{exp-{ref}}}")


def fig_tex(p: Page, ref: str, figure_files: dict[str, str]) -> str:
    """A diagram row's figure: drawn again by its own program when that re-run left the same ink (`plot-<ref>.pdf`, real
    text), else its ink as the page shows it (`fig-<ref>.pdf`)."""
    name = figure_files.get(ref)
    if not name:
        return ""
    c = p.by_ref[ref]
    src = p.ref_of.get(c.get("from") or "")
    by = esc(str((p.figures.get(c.get("figureId") or "") or {}).get("author") or "an agent").capitalize())
    how = (" Drawn again for this report by its program, which the bundle carries." if name.startswith("plot-")
           else " Its ink as the page shows it." if c.get("figureId") else " The mathematician's sketch.")
    return ("\\begin{figure}[htbp]\\centering\n" + rf"\includegraphics[width=0.85\linewidth,height=0.45\textheight,keepaspectratio]{{{name}}}" + "\n"
            + rf"\caption{{\textsf{{{ref}}}: {tex_text(clip(c.get('prose'), 400))} Drawn by the {by}"
            + (rf" for \textsf{{{src}}}" if src else "") + "." + how + rf"}}\label{{fig-{ref}}}" + "\n\\end{figure}")


def ink_tex(p: Page, ref: str, figure_files: dict[str, str]) -> str:
    """`\\ink{ref}`: the mathematician's handwriting of a row, as written, inline in the text's width."""
    name = figure_files.get(f"ink:{ref}")
    if not name:
        return ""
    return ("\\begin{center}" + rf"\includegraphics[width=0.7\linewidth,height=0.18\textheight,keepaspectratio]{{{name}}}"
            + "\\\\[2pt]" + rf"{{\small\itshape \textsf{{{ref}}} in the mathematician's hand}}" + "\\end{center}")


def syllabus_tex(p: Page, ref: str) -> str:
    """`\\syllabus{y1}`: the tutor's sections in order, each that a reply taught ticked (server/tutor.taught)."""
    c = p.by_ref[ref]
    done = set(c.get("taught") or [])
    items = "\n".join((r"\item " + (r"$\checkmark$ " if i in done else "") + tex_text(s)) for i, s in enumerate(c.get("sections") or []))
    return (rf"\begin{{rowquote}}\textsf{{{ref}}} \textsf{{syllabus}}\par" + "\n\\begin{enumerate}\n" + (items or r"\item (no sections)")
            + "\n\\end{enumerate}" + rf"{{\footnotesize\itshape {len(done)} of {len(c.get('sections') or [])} sections taught.}}" + "\n\\end{rowquote}")


def exercise_tex(p: Page, ref: str) -> str:
    """`\\exercise{w2}`: the exercise, its mark as the fold computes it, what Check answer found, the hints taken."""
    c = p.by_ref[ref]
    rec = c.get("record") or {}
    meta = ", ".join(x for x in (f"section {c['section']}" if c.get("section") else "", c.get("level") or "") if x)
    lines = [rf"\begin{{stevinresult}}{{Exercise {ref}{(' (' + esc(meta) + ')') if meta else ''}}}{{{mark_tex(p, ref)}}}\label{{ex-{ref}}}",
             tex_text(c.get("prose")), rf"\par\smallskip{{\footnotesize\itshape {esc(p.small_print(ref))}}}", r"\end{stevinresult}"]
    st = p.exercise_statement(ref)
    if st:
        lines.append(rf"{{\footnotesize In Lean, not signed: the Critic read it against the exercise's words and agreed "
                     rf"(Appendix~\ref{{lean-{ref}}}). Read back: {tex_text(clip(st.get('readback'), 500))}}}")
    comps = [k for k in rec.get("checks") or [] if k.get("stage") == "comparison"]
    if comps:
        items = comps[-1].get("items") or []
        holds = [it for it in items if it.get("label") == "holds"]
        rest = [it for it in items if it.get("label") != "holds"]
        if rest:
            basis = ("the exercise (the prover wrote no Lean proof; not backed by Lean)" if comps[-1].get("unproved")
                     else "the proof the kernel accepted")
            lines.append(rf"\par\noindent{{\small The Critic, comparing the answer with {basis}:}}" + "\n" + r"\begin{itemize}\small")
            for it in rest:       # the record is redacted (server/tutor.redacted): a gap's step only when it was revealed
                at = rf" at ``{tex_text(it.get('where'))}''" + (f" ({esc(it['note'])})" if it.get("note") else "") if it.get("where") else ""
                lines.append(rf"\item \emph{{{esc(it.get('label'))}}}{at}: {tex_text(it.get('text'))}"
                             + (rf" \emph{{Instance:}} {tex_text(it.get('counterexample'))}" if it.get("counterexample") else "")
                             + (rf" \emph{{The missing step:}} {tex_text(it.get('step'))}" if it.get("revealed") and it.get("step") else "")
                             + (rf" \emph{{To improve:}} {tex_text(it.get('improve'))}" if it.get("improve") else ""))
            lines.append(r"\end{itemize}")
            if holds:
                lines.append(rf"\par\noindent{{\small {len(holds)} further step{'s' if len(holds) != 1 else ''} of the answer hold as written.}}")
        elif holds:
            lines.append(r"\par\noindent{\small The Critic went through the answer step by step: every step holds.}")
        else:
            lines.append(r"\par\noindent{\small The Critic found every step of the proof in the answer.}")
    hints = rec.get("hints") or []
    if hints:
        lines.append(r"\par\noindent{\small Hints taken:}" + "\n" + r"\begin{enumerate}\small")
        lines += [rf"\item {tex_text(h.get('text'))}" for h in hints]
        lines.append(r"\end{enumerate}")
    return "\n".join(lines)


MACRO = re.compile(r"\\(row|rowtext|result|answer|experiment|fig|ink|syllabus|exercise)\{([^}]*)\}")
CITE = re.compile(r"\\cite[tp]?\{([^}]*)\}")
BEGIN = re.compile(r"\\begin\{([^}]*)\}")
MARK_LIKE = re.compile(r"\\(?:textsf|texttt|textbf|textsc|emph|underline|fbox|colorbox)\{\s*(proved|refuted|known|answered)\s*\}", re.I)


def check_prose(text: str, p: Page, bib: dict, section: str | None = None) -> list[str]:
    """Why this section's prose cannot go into the report, one reason per problem; empty when it can."""
    why = []
    home = facts_section(p)
    if section not in (None, home):
        for ph in (r"\resultstable", r"\howworked"):
            if ph in text:
                why.append(f"{ph}: only in the {home} section")
    if section == "abstract":
        for m in MACRO.finditer(text):
            if m.group(1) in BLOCKS:
                why.append(f"\\{m.group(1)}{{{m.group(2)}}}: the abstract names rows with \\row only")
    for m in MACRO.finditer(text):
        if m.group(2) not in p.by_ref:
            why.append(f"\\{m.group(1)}{{{m.group(2)}}}: there is no row {m.group(2)} on the page")
        elif m.group(1) == "fig" and p.by_ref[m.group(2)].get("kind") != "diagram":
            why.append(f"\\fig{{{m.group(2)}}}: {m.group(2)} is not a diagram")
        elif m.group(1) in ("syllabus", "exercise") and p.by_ref[m.group(2)].get("kind") != m.group(1):
            why.append(f"\\{m.group(1)}{{{m.group(2)}}}: {m.group(2)} is not {'the syllabus' if m.group(1) == 'syllabus' else 'an exercise'}")
        elif m.group(1) == "ink" and not p.ink_strokes(m.group(2)):
            why.append(f"\\ink{{{m.group(2)}}}: {m.group(2)} has no handwriting of the mathematician on the page")
    for m in CITE.finditer(text):
        for k in (x.strip() for x in m.group(1).split(",")):
            if k not in bib:
                why.append(f"\\cite{{{k}}}: not in the bibliography (keys: {', '.join(bib)})")
    for m in BEGIN.finditer(text):
        if m.group(1).rstrip("*") in HAND_ENVS:
            why.append(f"\\begin{{{m.group(1)}}}: results are typeset by \\result{{ref}}, never by hand")
    for f in sorted(set(forbidden_in(text))):
        why.append(f"{f}: not allowed in the report's prose")
    for m in MARK_LIKE.finditer(text):
        why.append(f"{m.group(0)}: a mark is typeset only by \\row, \\rowtext or \\result, from the page")
    if not balanced(text):
        why.append("unbalanced braces")
    return why


BLOCKS = ("result", "answer", "experiment", "fig", "ink", "syllabus", "exercise")


def pointer_tex(p: Page, name: str, ref: str) -> str:
    """A block fact named again: a pointer to where it stands, inline."""
    if name in ("result", "answer"):
        return row_tex(p, ref) + rf" (p.~\pageref{{res-{ref}}})"
    if name == "experiment":
        return rf"the experiments on \textsf{{{ref}}} (p.~\pageref{{exp-{ref}}})"
    if name == "fig":
        return rf"Figure~\ref{{fig-{ref}}}"
    if name == "exercise":
        return row_tex(p, ref) + rf" (p.~\pageref{{ex-{ref}}})"
    return rf"\textsf{{{ref}}}"


def expand(text: str, p: Page, lean_no: dict[str, int], files: dict[str, dict], figure_files: dict[str, str],
           seen: set | None = None) -> str:
    """The macros replaced by what code says. A block fact (a result, an answer, an experiment's table, a figure, the
    handwriting) is typeset where it is first named in the report (`seen`, shared by the sections in order); named
    again, it is a pointer to it."""
    seen = set() if seen is None else seen

    def one(m):
        name, ref = m.group(1), m.group(2)
        if name in BLOCKS:
            key = ("result" if name == "answer" else name, ref)
            if key in seen:
                return pointer_tex(p, name, ref)
            seen.add(key)
        return {"row": lambda: row_tex(p, ref), "rowtext": lambda: rowtext_tex(p, ref),
                "result": lambda: result_tex(p, ref, lean_no), "answer": lambda: answer_tex(p, ref),
                "experiment": lambda: experiment_tex(p, ref, files), "fig": lambda: fig_tex(p, ref, figure_files),
                "ink": lambda: ink_tex(p, ref, figure_files), "syllabus": lambda: syllabus_tex(p, ref),
                "exercise": lambda: exercise_tex(p, ref)}[name]()
    return MACRO.sub(one, unknown_chars(text))


# ---- prose without a model ----

def _count(words: dict[str, int]) -> str:
    parts = [f"{n} {w}{'' if n == 1 else 's'}" for w, n in words.items() if n]
    return ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + (parts[-1] if parts else "none")


def default_prose(p: Page, bib: dict) -> dict[str, str]:
    """Each section's prose from code alone (`./stevinctl artifact --no-model`, and the writer job's fall-back): no narrative,
    every fact a macro."""
    if learning(p):
        return default_prose_learning(p, bib)
    kinds: dict[str, int] = {}
    for c in p.rows:
        kinds[c.get("kind") or "row"] = kinds.get(c.get("kind") or "row", 0) + 1
    marks = {m: sum(1 for c in p.rows if m in (c.get("marks") or [])) for m in MARK_WORDS}
    claims = [c["ref"] for c in p.rows if c.get("kind") in ("claim", "example")]
    questions = [c["ref"] for c in p.rows if c.get("kind") == "question"]
    defs = [c["ref"] for c in p.rows if c.get("kind") == "definition"]
    diagrams = [c["ref"] for c in p.rows if c.get("kind") == "diagram"]
    pro = {}
    pro["abstract"] = (rf"This report collects the work on page {esc(p.page)} of the board \emph{{{esc(p.board)}}} as it stood at "
                       rf"event {p.seq}. The page holds {_count(kinds)}. Of its rows, {marks['proved']} carry the mark \stevinmark{{proved}}, "
                       rf"{marks['refuted']} \stevinmark{{refuted}} and {marks['known']} \stevinmark{{known}}; the others are \stevinmark{{open}}. "
                       r"Every mark was computed by the workspace from the record; a \stevinmark{proved} one rests on a Lean~4 kernel check "
                       r"of the signed statement, which the bundle lets anyone repeat.")
    intro = []
    if questions:
        intro.append("The page asks:\n" + "\n".join(rf"\rowtext{{{r}}}" for r in questions))
    if claims:
        intro.append("It states:\n" + "\n".join(rf"\rowtext{{{r}}}" for r in claims))
    intro.append(r"Section~\ref{sec-results} gives what was established, with the experiments; Appendix~\ref{app-bundle} lists the "
                 r"programs and proofs that come with this report and how to run them.")
    pro["introduction"] = "\n\n".join(intro)
    cites = [k for k in bib if k.startswith(("paper-", "cite-"))]
    pro["related"] = (("The literature this page used: " + ", ".join(rf"\cite{{{k}}}" for k in cites) + ".") if cites
                      else "No literature was consulted on this page.") + \
                     r" The statements were formalised against Mathlib~\cite{mathlib} and checked by the Lean~4 kernel~\cite{lean4} through comparator~\cite{comparator}."
    pro["background"] = ("The definitions on the page:\n" + "\n".join(rf"\rowtext{{{r}}}" for r in defs)) if defs else "The page states no definitions of its own."
    res = [r"\resultstable"]
    for r in claims:
        res.append(rf"\result{{{r}}}")
    for r in questions:
        res.append(rf"\answer{{{r}}}")
    for r in [r for r in p.by_ref if p.experiments.get(r)]:
        res.append(rf"\experiment{{{r}}}")
    for r in diagrams:
        res.append(rf"\fig{{{r}}}")
    res.append(r"\howworked")
    pro["results"] = "\n\n".join(res)
    still = [c["ref"] for c in p.rows if c.get("kind") in ("claim", "example") and (c.get("marks") or ["open"]) == ["open"]]
    pro["discussion"] = ("Still \\stevinmark{open}: " + ", ".join(rf"\row{{{r}}}" for r in still) + ". Each row's small print in "
                         r"Section~\ref{sec-results} says what evidence it has.") if still else "No claim on the page is left without a mark."
    pro["conclusion"] = (rf"Of {len(claims)} claims and examples, {sum(1 for r in claims if 'proved' in p.mark(r))} are \stevinmark{{proved}}, "
                         rf"{sum(1 for r in claims if 'refuted' in p.mark(r))} \stevinmark{{refuted}} and {sum(1 for r in claims if 'known' in p.mark(r))} \stevinmark{{known}}.")
    return pro


def first_answers(p: Page) -> list[str]:
    """What the mathematician said before the syllabus was written, the opening message left out: what they knew of the
    subject and what they wanted it for, in their own words (or the tap choices they took)."""
    syl = next((c for c in p.rows if c.get("kind") == "syllabus"), None)
    until = int((syl or {}).get("seq") or 10 ** 12)
    return [m.get("text") or "" for m in p.thread if m.get("type") == "say" and not m.get("opens") and not m.get("critic")
            and int(m.get("seq") or 0) < until][:6]


def default_prose_learning(p: Page, bib: dict) -> dict[str, str]:
    """A tutor page's report from code alone (R-149): why, what was covered, what the exercises showed, the sources."""
    page = p.state.get("page") or {}
    subject = page.get("subject") or "a subject"
    origin = page.get("origin") or {}
    syl = [c["ref"] for c in p.rows if c.get("kind") == "syllabus"]
    exs = p.exercise_rows()
    answered = [r for r in exs if "answered" in p.mark(r)]
    sections = sum(len(p.by_ref[r].get("sections") or []) for r in syl)
    taught = sum(len(p.by_ref[r].get("taught") or []) for r in syl)
    defs = [c["ref"] for c in p.rows if c.get("kind") == "definition"]
    read = [m for m in p.thread if m.get("type") == "chair" and m.get("checked")]
    objected = [m for m in read if (m["checked"].get("objections") or [])]
    gaps = [r for r in exs if any(i.get("label") == "gap" for k in (p.by_ref[r].get("record") or {}).get("checks") or []
                                  if k.get("stage") == "comparison" for i in k.get("items") or [])]
    pro = {}
    pro["abstract"] = (rf"This report records what was learnt on page {esc(p.page)} of the board \emph{{{esc(p.board)}}}, a tutor page "
                       rf"on {tex_text(subject)}" + (rf", opened from page {esc(origin.get('page'))}" if origin.get("page") else "")
                       + rf". The tutor wrote a syllabus of {sections} sections, of which {taught} were taught, and set {len(exs)} "
                       rf"exercise{'' if len(exs) == 1 else 's'}, of which {len(answered)} carry the mark \stevinmark{{answered}}: the kernel "
                       r"proved the exercise from the mathematician's answer, and the Critic found no gap in the answer.")
    why = [rf"The subject: {tex_text(subject)}."]
    goal = next(((p.by_ref[r].get("plan") or {}).get("goal") for r in syl if (p.by_ref[r].get("plan") or {}).get("goal")), None)
    if goal:                            # the learning plan's goal (R-146), and how far the syllabus got towards it
        why.append(rf"The goal the learner set: {tex_text(goal)}. Of the syllabus towards it, {taught} of {sections} sections were taught.")
    if origin.get("page"):
        why.append(rf"The tutor page was opened from page {esc(origin['page'])} of this board"
                   + (rf", for its paper {esc(origin['paper'])}" if origin.get("paper") else "") + ".")
    said = first_answers(p)
    if said:
        why.append("Asked what they already knew and what they wanted it for, the mathematician said:\n\\begin{quote}\\small\n"
                   + "\\par\n".join(tex_text(clip(s, 600)) for s in said) + "\n\\end{quote}")
    pro["why"] = "\n\n".join(why)
    cov = [rf"\syllabus{{{r}}}" for r in syl] or ["The tutor wrote no syllabus."]
    if defs:
        cov.append("The definitions written on the page:\n" + "\n".join(rf"\rowtext{{{r}}}" for r in defs))
    if read:
        cov.append(rf"{len(read)} of the tutor's replies stated a result and were read by the Critic, on another family of models, "
                   rf"before the mathematician saw them; {len(objected)} still carried an objection when shown. Appendix~\ref{{app-chair}} "
                   r"gives the conversation.")
    pro["covered"] = "\n\n".join(cov)
    pro["exercises"] = "\n\n".join([r"\resultstable"] + [rf"\exercise{{{r}}}" for r in exs] + [r"\howworked"]) if exs else \
        r"No exercise was set on this page." + "\n\n" + r"\howworked"
    cites = [k for k in bib if k.startswith(("paper-", "cite-", "named-"))]
    pro["sources"] = (("The sources the tutor used: " + ", ".join(rf"\cite{{{k}}}" for k in cites) + ".") if cites
                      else "The tutor quoted no source from the record.") + \
                     r" The exercises were stated against Mathlib~\cite{mathlib} and checked by the Lean~4 kernel~\cite{lean4} through comparator~\cite{comparator}."
    pro["conclusion"] = (rf"Of {len(exs)} exercise{'' if len(exs) == 1 else 's'}, {len(answered)} {'is' if len(answered) == 1 else 'are'} \stevinmark{{answered}}"
                         + (". Where the answers fell short: " + ", ".join(rf"\row{{{r}}}" for r in gaps) + ", each with the Critic's remarks above." if gaps else ".")
                         + (rf" Of the syllabus, {sections - taught} section{'' if sections - taught == 1 else 's'} remain{'s' if sections - taught == 1 else ''} to be taught." if sections > taught else ""))
    return pro


def complete_learning(prose: dict[str, str], p: Page, bib: dict) -> dict[str, str]:
    """A learning report's prose with what code guarantees: every exercise, and the tables, wherever the writer left them."""
    out = {**default_prose_learning(p, bib), **{k: v for k, v in prose.items() if k in LEARNING_SECTIONS and (v or "").strip()}}
    used = {(m.group(1), m.group(2)) for text in out.values() for m in MACRO.finditer(text or "")}
    ex = out["exercises"]
    if r"\resultstable" not in ex:
        ex = r"\resultstable" + "\n\n" + ex
    more = [rf"\exercise{{{r}}}" for r in p.exercise_rows() if ("exercise", r) not in used]
    if more:
        ex += "\n\n" + r"\subsection{The other exercises}" + "\n" + "\n\n".join(more)
    if r"\howworked" not in ex:
        ex += "\n\n" + r"\howworked"
    out["exercises"] = ex
    if not any(m.group(1) == "syllabus" for text in out.values() for m in MACRO.finditer(text or "")):
        out["covered"] = "\n\n".join([*(rf"\syllabus{{{c['ref']}}}" for c in p.rows if c.get("kind") == "syllabus"), out.get("covered") or ""])
    return out


def exercise_lean_appendix(p: Page) -> str:
    out = []
    for ref in p.exercise_rows():
        st = p.exercise_statement(ref)
        if not st:
            continue
        cert = next((c for c in reversed(list(p.certificates.values())) if c.get("statementId") == st["id"] and c.get("accepted")), None)
        out.append(rf"\subsection{{\texorpdfstring{{\textsf{{{ref}}}: \texttt{{{esc(st.get('name'))}}}}}{{{ref}}}}}\label{{lean-{ref}}}" + "\n"
                   + rf"Not signed: an exercise's statement is read by the Critic against its words instead. The file "
                   + rf"\texttt{{lean/Challenges/{esc(st.get('name'))}.lean}} of the bundle"
                   + (rf"; the proof from the answer, \texttt{{lean/Solutions/{esc(st.get('name'))}.lean}}" if cert else "; no accepted proof")
                   + ". Read back: " + tex_text(st.get("readback")) + "\n" + lean_tex(st.get("lean") or ""))
    return "\n\n".join(out) if out else "No exercise on this page was stated in Lean."


# ---- tables code always writes ----

def complete(prose: dict[str, str], p: Page, bib: dict) -> dict[str, str]:
    """The writer's prose with what code guarantees: a section it did not write is code's (`default_prose`), and the
    results section has the table of every row, every claim's result, every question's answer and how the page was
    worked, wherever the writer put them or left them out. Nothing on the page is left out of its report."""
    if learning(p):
        return complete_learning(prose, p, bib)
    out = {**default_prose(p, bib), **{k: v for k, v in prose.items() if k in SECTIONS and (v or "").strip()}}
    if "results" not in prose:
        return out
    used = {(m.group(1), m.group(2)) for text in out.values() for m in MACRO.finditer(text or "")}
    res = out["results"]
    if r"\resultstable" not in res:
        res = r"\resultstable" + "\n\n" + res
    more = [rf"\result{{{c['ref']}}}" for c in p.rows if c.get("kind") in ("claim", "example") and ("result", c["ref"]) not in used]
    more += [rf"\answer{{{c['ref']}}}" for c in p.rows if c.get("kind") == "question" and ("answer", c["ref"]) not in used]
    if more:
        res += "\n\n" + r"\subsection{The other results}" + "\n" + "\n\n".join(more)
    if r"\howworked" not in res:
        res += "\n\n" + r"\howworked"
    out["results"] = res
    return out


def results_table(p: Page) -> str:
    rows = []
    for c in p.rows:
        if c.get("kind") in ("note", "syllabus"):
            continue
        rec = c.get("record") or {}
        behind = []
        if p.signed_statement(c["ref"]):
            behind.append("signed statement")
        if rec.get("certificate"):
            behind.append("compiled, certificate pending" if rec["certificate"].get("pending") else "certificate")
        if p.experiments.get(c["ref"]):
            behind.append(f"{len(p.experiments[c['ref']])} experiments")
        if rec.get("replies"):
            behind.append("answered by the Genius")
        if rec.get("hints"):
            behind.append(f"{len(rec['hints'])} hints")
        if rec.get("citations"):
            behind.append("cited passage")
        rows.append(rf"\textsf{{{c['ref']}}} & {esc(c.get('kind'))} & {mark_tex(p, c['ref'])} & {tex_text(clip(c.get('prose'), 110))} & {esc(', '.join(behind))} \\")
    return longtable(r"lllp{0.42\linewidth}p{0.2\linewidth}", r"row & kind & mark & as written & behind it", "\n".join(rows),
                     "Every row of the page in reading order (notes to the agents left out), with its mark as the workspace computes "
                     "it and what stands behind it.")


def longtable(cols: str, head: str, rows: str, caption: str) -> str:
    cap = (rf"\caption{{{caption}}}\\" + "\n") if caption else ""
    return ("{\\small\\begin{longtable}{@{}" + cols + "@{}}\n" + cap + r"\toprule " + head + r" \\\midrule\endhead" + "\n"
            + rows + "\n" + r"\bottomrule\end{longtable}}")


AGENT_OF = {"formal": "Formaliser", "genius": "Genius", "experimenter": "Experimenter", "librarian": "Librarian",
            "critic": "Critic", "chair": "Chair", "papers": "Librarian", "reading": "Conjecturer"}


TIMELINE = "timeline.pdf"


def timeline_tex(figure_files: dict[str, str]) -> str:
    if TIMELINE not in figure_files.values():
        return ""
    return ("\\begin{figure}[htbp]\\centering\n" + rf"\includegraphics[width=\linewidth]{{{TIMELINE}}}" + "\n"
            r"\caption{The page's history, from the record. A bar is a job of the agent on its row, from the start to the end "
            r"its record gives (red when it failed); on the mathematician's row a grey tick is ink, an orange one a message to "
            r"the Chair, a black one a tap on a row, a green one a signature. Pauses of more than twenty minutes are cut out "
            r"where the axis is broken.}\label{fig-timeline}" + "\n\\end{figure}")


def how_worked(p: Page, figure_files: dict[str, str] | None = None) -> str:
    """Who did what: the jobs per agent from the `told` records, the Chair's turns, the mathematician's messages, and
    the timeline of all of it (Figure fig-timeline)."""
    figure_files = figure_files or {}
    per: dict[str, dict] = {}
    for t in p.tolds:
        a = t.get("agent") or AGENT_OF.get(t.get("lane"), t.get("lane") or "?")
        d = per.setdefault(a, {"jobs": 0, "calls": 0, "seconds": 0.0, "cost": 0.0})
        d["jobs"] += 1
        d["calls"] += t.get("calls") or 0
        d["seconds"] += t.get("seconds") or 0
        d["cost"] += t.get("cost") or 0
    says = sum(1 for m in p.thread if m.get("type") == "say")
    chairs = sum(1 for m in p.thread if m.get("type") == "chair" and m.get("role") != "critic")
    rows = "\n".join(rf"{esc(a)} & {d['jobs']} & {d['calls']} & {d['seconds']:.0f} & {d['cost']:.3f} \\" for a, d in sorted(per.items()))
    total = sum(d["cost"] for d in per.values())
    return (r"\subsection{How the page was worked}" + "\n"
            rf"The mathematician wrote on the page and sent {says} messages to the Chair, which answered {chairs} times; Appendix~\ref{{app-chair}} "
            r"gives the conversation. Table~\ref{tab-jobs} counts the jobs the agents ran, from the record each job leaves of what it was "
            r"told and what it cost" + (r", and Figure~\ref{fig-timeline} shows when each ran." if TIMELINE in figure_files.values() else ".") + "\n"
            + timeline_tex(figure_files) + "\n"
            "\\begin{table}[htbp]\\centering\\small\n" r"\caption{The agents' jobs on this page.}\label{tab-jobs}" + "\n"
            r"\begin{tabular}{@{}lrrrr@{}}\toprule agent & jobs & model calls & seconds & dollars \\\midrule" + "\n" + rows
            + rf"\\\midrule total & {sum(d['jobs'] for d in per.values())} & {sum(d['calls'] for d in per.values())} & "
            rf"{sum(d['seconds'] for d in per.values()):.0f} & {total:.3f} \\" + "\n\\bottomrule\\end{tabular}\n\\end{table}")


def chair_appendix(p: Page) -> str:
    items = []
    for m in p.thread:
        if m.get("type") == "say":
            who = esc(m.get("author") or "The mathematician")
        elif m.get("type") == "chair":
            who = "The Critic, on the Chair's reply" if m.get("role") == "critic" else "The Chair"
        else:
            continue
        items.append(rf"\item[{who}] {tex_text(clip(m.get('text'), 1500))}")
    if not items:
        return "The page has no conversation with the Chair."
    return "\\begin{description}\\small\n" + "\n".join(items) + "\n\\end{description}"


def lean_appendix(p: Page) -> str:
    out = []
    for ref in p.lean_rows():
        st = p.signed_statement(ref)
        out.append(rf"\subsection{{\texorpdfstring{{\textsf{{{ref}}}: \texttt{{{esc(st.get('name'))}}}}}{{{ref}}}}}\label{{lean-{ref}}}" + "\n"
                   + rf"Theorem \texttt{{{esc(st.get('theorem'))}}}, the file \texttt{{lean/Challenges/{esc(st.get('name'))}.lean}} of the bundle. "
                   + "Read back: " + tex_text(st.get("readback")) + "\n" + lean_tex(st.get("lean") or ""))
    return "\n\n".join(out) if out else "No statement on this page was signed."


def bundle_appendix(listing: list[tuple[str, str]], how: str) -> str:
    rows = "\n".join(rf"{path_tex(path)} & {esc(what)} \\" for path, what in listing)
    return how + "\n\n" + longtable(r"p{0.48\linewidth}p{0.48\linewidth}", r"file & what it is", rows, "")


STY = r"""\NeedsTeXFormat{LaTeX2e}
\ProvidesPackage{stevin}[2026/10/15 Stevin report]
\RequirePackage[T1]{fontenc}
\RequirePackage[utf8]{inputenc}
\RequirePackage{lmodern}
\RequirePackage{amsmath,amssymb,amsthm}
\RequirePackage{graphicx,booktabs,xcolor,array,longtable}
\RequirePackage[margin=2.5cm]{geometry}
\RequirePackage{microtype}
\RequirePackage[hidelinks]{hyperref}
\setlength{\emergencystretch}{3em}
\renewcommand{\ttdefault}{lmtt}
\definecolor{markproved}{HTML}{2E7D32}
\definecolor{markrefuted}{HTML}{B3261E}
\definecolor{markknown}{HTML}{1F5FA8}
\definecolor{markopen}{HTML}{6B6F76}
\definecolor{markanswered}{HTML}{6A3D9A}
\newcommand{\stevinmark}[1]{\textsf{\textbf{\color{mark#1}#1}}}
\newenvironment{stevinresult}[2]{\par\medskip\noindent\textbf{#1.}\hfill #2\par\nopagebreak\itshape}{\par\medskip}
\newenvironment{proofsketch}{\par\noindent\textit{Proof sketch, the Critic's reading of the kernel-checked proof.}\ }{\hfill$\square$\par\medskip}
\newenvironment{stevinanswer}{\par\noindent\textit{The Genius's answer.}\ }{\par\medskip}
\newenvironment{rowquote}{\begin{quote}\small}{\end{quote}}
\newenvironment{leancode}{\par\begin{flushleft}\small\ttfamily}{\end{flushleft}\par}
"""


def sty_text() -> str:
    decl = "\n".join(rf"\DeclareUnicodeCharacter{{{ord(ch):04X}}}{{\ensuremath{{{cmd}}}}}" for ch, cmd in UNICODE.items())
    return STY + decl + "\n"


def document(p: Page, prose: dict[str, str], *, title: str, author: str, date: str, commit: str, bib: dict,
             files: dict[str, dict], figure_files: dict[str, str], listing: list[tuple[str, str]], how: str,
             notes: dict[str, list[str]] | None = None) -> str:
    """`notes`: per section, what code says under the writer's prose (the Critic's open objections, a section the writer
    could not get through the gates), set as text."""
    lean_no = {r: i for i, r in enumerate(p.lean_rows(), 1)}
    notes = notes or {}

    seen: set = set()

    def noted(sec: str) -> str:
        return "".join("\n\n" + r"\noindent{\small\itshape " + tex_text(n) + "}" for n in notes.get(sec) or [])
    abstract = expand(prose.get("abstract") or "", p, lean_no, files, figure_files, seen) + noted("abstract")
    body = []
    page = p.state.get("page") or {}
    for sec in sections_of(p)[1:]:
        text = expand(prose.get(sec) or "", p, lean_no, files, figure_files, seen)
        text = text.replace(r"\resultstable", results_table(p)).replace(r"\howworked", how_worked(p, figure_files))
        if sec == "background" and page.get("tutorPages"):      # the background studied on a tutor page of the board (R-149)
            text += "\n\n" + "Background studied on a tutor page of this board: " + "; ".join(
                rf"page {esc(t.get('page'))} ({tex_text(t.get('subject'))})" for t in page["tutorPages"]) + "."
        label = r"\label{sec-results}" if sec == facts_section(p) else ""
        body.append(rf"\section{{{headings_of(p)[sec]}}}{label}" + "\n" + text + noted(sec))
    return "\n".join([
        r"\documentclass[11pt,a4paper]{article}", r"\usepackage{stevin}",
        rf"\title{{{tex_text(title)}}}", rf"\author{{{esc(author)}}}",
        rf"\date{{{esc(date)}\\[2pt]\small Written with Stevin {esc(commit)} from page {esc(p.board)}/{esc(p.page)} at event {p.seq}}}",
        r"\begin{document}", r"\maketitle",
        r"\begin{abstract}", abstract, r"\end{abstract}",
        *body,
        r"\bibliographystyle{plain}", r"\nocite{*}", r"\bibliography{refs}",
        r"\appendix",
        r"\section{The bundle and how to run it}\label{app-bundle}", bundle_appendix(listing, how),
        *((r"\section{The exercises in Lean}\label{app-lean}", exercise_lean_appendix(p),
           r"\section{The conversation with the tutor}\label{app-chair}", chair_appendix(p)) if learning(p) else
          (r"\section{The signed Lean statements}\label{app-lean}", lean_appendix(p),
           r"\section{The conversation with the Chair}\label{app-chair}", chair_appendix(p))),
        r"\end{document}", ""])


# ---- what the macros say, as plain text: for the writer, who refers to it, and for the Critic, who reads the draft ----

def fact_of(p: Page, ref: str) -> str:
    """One row as the report states it: mark, kind, text, read-back, small print, and what stands behind it."""
    c = p.by_ref[ref]
    rec = c.get("record") or {}
    st = p.signed_statement(ref)
    lines = [f"{ref} [{' + '.join(p.mark(ref))}] {c.get('kind') or 'claim'}: {clip(c.get('prose'), 600)}"]
    if st:
        lines.append(f"  read back from its signed Lean statement {st.get('name')}: {clip(st.get('readback'), 600)}")
    if c.get("smallPrint"):
        lines.append(f"  small print: {p.small_print(ref)}")
    ce = rec.get("certificate")
    if ce and ce.get("pending") and "proved" in p.mark(ref):
        lines.append(f"  proof: compiled by the Lean kernel against the signed statement, axioms {axioms_said(ce)}; the certificate "
                     "check, with its paranoid replay, has not finished yet (a tentative proof: say so wherever it is called proved)")
    elif ce and ("proved" in p.mark(ref) or "refuted" in p.mark(ref)):
        env = (p.by_id.get(ce.get("id")) or {}).get("env") or {}
        lines.append(f"  certificate: the kernel accepted the proof and the certificate check (comparator: the statement compared "
                     f"with the signed one, the axioms, a replay) passed; axioms {axioms_said(ce)}; "
                     f"{env.get('toolchain') or 'Lean'}, Mathlib {str(env.get('mathlib') or '?')[:12]}")
    if "proved" in p.mark(ref) and rec.get("breakdown"):
        lines.append(f"  the Critic's breakdown of the kernel-checked proof: {clip(rec['breakdown'].get('text'), 2500)}")
    rp = (rec.get("replies") or {}).get("answer") or next(iter((rec.get("replies") or {}).values()), None)
    if rp:
        lines.append(f"  answered by the Genius: {clip(rp.get('short'), 600)}" + (f" ({len(rp.get('steps') or [])} steps)" if rp.get("steps") else ""))
    for e in p.experiments.get(ref) or []:
        out = (p.outputs.get(e.get("outputId")) or {}).get("text") or e.get("stdout") or ""
        tail = " | ".join(l for l in out.strip().splitlines()[-3:])
        lines.append(f"  experiment ({e.get('purpose')}, {e.get('status')}): {clip(e.get('text'), 800)}"
                     + (f"; its output ends: {clip(tail, 600)}" if tail else ""))
    for ci in rec.get("citations") or []:
        if ci.get("passage"):
            lines.append(f"  cited passage ({ci.get('title') or ci.get('source') or '?'}): {clip(ci.get('passage'), 300)}")
    if c.get("kind") == "diagram":
        lines.append(f"  a figure (\\fig{{{ref}}})")
    if c.get("kind") == "syllabus":
        done = set(c.get("taught") or [])
        lines.append("  sections: " + "; ".join(f"{i + 1}. {s}{' (taught)' if i in done else ''}" for i, s in enumerate(c.get("sections") or [])))
    if c.get("kind") == "exercise":
        comps = [k for k in rec.get("checks") or [] if k.get("stage") == "comparison"]
        if comps:
            items = comps[-1].get("items") or []
            lines.append("  the Critic on the answer: " + ("; ".join(f"{i.get('label')}" + (f' at "{clip(i.get("where"), 80)}"' if i.get("where") else "")
                                                                  + f": {clip(i.get('text'), 300)}" for i in items if i.get("label") != "holds")
                                                        or "every step is in it"))
        if rec.get("hints"):
            lines.append(f"  {len(rec['hints'])} hints taken")
    if p.ink_strokes(ref) and c.get("kind") != "diagram":
        lines.append(f"  written by hand on the page (\\ink{{{ref}}} shows the handwriting)")
    return "\n".join(lines)


def bib_line(bib: dict, key: str) -> str:
    """A bibliography entry as the writer and the Critic read it: what it is, its title, author, year and where."""
    e = bib.get(key) or {}
    f = e.get("fields") or {}
    parts = [f.get("title"), f.get("author"), f.get("year"), f.get("howpublished") or f.get("journal"), f.get("note")]
    return (f"{e.get('what')}: " if e.get("what") else "") + ", ".join(str(x) for x in parts if x) or "?"


def facts(p: Page) -> str:
    return "\n".join(fact_of(p, c["ref"]) for c in p.rows) or "(no rows)"


def plain(text: str, p: Page, bib: dict) -> str:
    """A section's prose with every macro replaced by what it will say, as plain text: what the Critic reads."""
    def one(m):
        name, ref = m.group(1), m.group(2)
        if ref not in p.by_ref:
            return m.group(0)
        mk = " + ".join(p.mark(ref))
        c = p.by_ref[ref]
        return {"row": f"{ref} [{mk}]",
                "rowtext": f"{ref} [{mk}]: “{clip(c.get('prose'), 400)}”",
                "result": f"[the result {ref}, typeset by code: {fact_of(p, ref)}]",
                "answer": f"[the question {ref} with its answer, typeset by code: {fact_of(p, ref)}]",
                "experiment": f"[a table of the {len(p.experiments.get(ref) or [])} experiments on {ref}, typeset by code]",
                "fig": f"[Figure {ref}: {clip(c.get('prose'), 300)}]",
                "ink": f"[{ref} in the mathematician's handwriting]",
                "syllabus": f"[the syllabus {ref}, typeset by code: {fact_of(p, ref)}]",
                "exercise": f"[the exercise {ref}, typeset by code: {fact_of(p, ref)}]"}[name]

    def cite(m):
        return "[" + "; ".join(f"{k}: {bib_line(bib, k)}" for k in (x.strip() for x in m.group(1).split(","))) + "]"
    out = MACRO.sub(one, text or "")
    out = CITE.sub(cite, out)
    return (out.replace(r"\resultstable", "[the table of every row with its mark, typeset by code]")
               .replace(r"\howworked", "[how the page was worked: the jobs per agent and the timeline figure, typeset by code]"))


# ---- the Critic's open objections, each on the sentence it quotes ----

SENTENCE_END = re.compile(r"(?<=[.!?])(?:''|\"|”|\))?(?=\s+(?:[A-Z\\(`“\"$]|\Z))|(?<=[.!?])\s*\Z")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[“”\"'`$]", "", s or "")).strip().lower()


def sentences(text: str) -> list[tuple[int, int]]:
    """The spans of a section's sentences in its LaTeX source, outside formulas: (start, end) with `end` just after the
    full stop, where a footnote mark goes."""
    math = [(m.start(), m.end()) for m in MATH.finditer(text)]
    inside = lambda i: any(a <= i < b for a, b in math)
    out, start = [], 0
    for m in SENTENCE_END.finditer(text):
        if inside(m.start() - 1):
            continue
        out.append((start, m.end()))
        start = m.end()
    if text[start:].strip():
        out.append((start, len(text)))
    return out


def place_objections(prose: dict[str, str], objections: list[dict], p: Page, bib: dict) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Each open objection as a footnote on the sentence it quotes: the Critic read the prose with the macros as plain
    text (`plain`), so each sentence of the source is read the same way and the one whose reading holds the quote (or is
    closest to it) gets the footnote. One whose sentence is not found is left as a note under its section. Returns the
    prose with the footnotes, and those notes."""
    import difflib
    out = dict(prose)
    left: dict[str, list[str]] = {}
    for o in objections:
        sec, quote = o.get("section"), _norm(o.get("quote"))
        text = out.get(sec)
        note = "The Critic objects: " + str(o.get("text") or "")
        best, score = None, 0.0
        if text and quote:
            for a, b in sentences(text):
                said = _norm(plain(text[a:b], p, bib))
                if not said:
                    continue
                r = 1.0 if (quote in said or said in quote and len(said) > 40) else difflib.SequenceMatcher(None, said, quote).ratio()
                if r > score:
                    best, score = (a, b), r
        if best is None or score < 0.6:
            left.setdefault(sec, []).append(f"The Critic, an open objection: “{clip(o.get('quote'), 300)}” {o.get('text')}")
            continue
        end = best[1]
        while end > best[0] and text[end - 1].isspace():
            end -= 1
        out[sec] = text[:end] + r"\footnote{" + tex_text(note) + "}" + text[end:]
    return out, left
