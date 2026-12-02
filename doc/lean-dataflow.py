"""Writes the figures of doc/spec/4-proof/assembly-and-reuse.md that show how Lean flows through the workspace, as
built: where Lean text comes from, the structures it is held in, the files and modules code writes from them, what the
kernel is asked and what it answers, and where a proof is recorded, reused and shown.

    uv run python doc/lean-dataflow.py [<directory>]

Each figure has two bands: the flow, one box per stage, and below it a running example, the same tiny proof at each
stage, in the column of the stage it illustrates. The example is a claim `c1`, n² + n is even, planned as two steps
whose provers both name a helper `aux`; a later row `c2` rests on it. Its Lean, its Part, the namespaced files and
Lean's answers are what the workspace's code and the kernel produced for it (names and hashes as Lean reported them),
with `…` where text is left out. The figures carry no number of their own (the module numbers them) and point to each
other as the previous and the next figure.

Regenerated whenever the flow changes (a new reader of a proof, a new way of putting one together); where a figure and
the module's text differ, the text holds. Plain SVG with placed coordinates, one figure per file
(`doc/spec/figures/lean-flow-<n>-<name>.svg`); check them by rendering (headless Chrome, as `./stevinctl shot`) before
committing: labels are placed by eye, and a panel's lines are wrapped by hand to its width."""
import sys
import textwrap
from html import escape as esc
from pathlib import Path

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "doc/spec/figures")
INK, GREY, PAPER = "#1d1d1f", "#5f6368", "#ffffff"
MONO = "'DejaVu Sans Mono', Menlo, Consolas, monospace"
KIND = {
    "text": ("#1f5fbf", "#e7effb", "Lean text"),
    "struct": ("#2e7d32", "#e8f5e9", "what Lean read, held as data"),
    "module": ("#b35300", "#fdf0e3", "a Lean module"),
    "lean": ("#6a3fb5", "#f1eafa", "the kernel, and what Lean answers"),
    "record": ("#455a64", "#eceff1", "the page's record"),
    "code": ("#a0321a", "#fbeae6", "code that decides"),
}
BW, GAP_X = 320, 170
EXAMPLE = ("Running example. The claim c1, “n² + n is even for every natural number n”, is planned as two steps, "
           "c1_s1: n² + n = n(n + 1), and c1_s2: n(n + 1) is even; each step's prover names a helper `aux`.")


def colx(col: int) -> int:
    return 40 + col * (BW + GAP_X)


class Fig:
    def __init__(self, title: str, desc: str):
        self.title, self.desc, self.out, self.boxes, self.kinds = title, desc, [], {}, set()

    def A(self, s: str) -> None:
        self.out.append(s)

    def text(self, x, y, s, size=12.0, weight="normal", fill=INK, anchor="start", style="", family=""):
        st = f' font-style="{style}"' if style else ""
        fm = f' font-family="{family}"' if family else ""
        self.A(f'<text x="{x:.0f}" y="{y:.0f}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
               f'text-anchor="{anchor}"{st}{fm} xml:space="preserve">{esc(s)}</text>')

    def bottom(self) -> float:
        return max(by + bh for _, by, _, bh in self.boxes.values())

    def right(self) -> float:
        return max(bx + bw for bx, _, bw, _ in self.boxes.values())

    def box(self, key, col, y, kind, title, lines=(), sub="", w=BW, x=None):
        """A stage in column `col` (or at `x`), its top at `y`: its title, the code that does it (`sub`, small), what
        it does in words. Returns its bottom."""
        c, bg, _ = KIND[kind]
        self.kinds.add(kind)
        x = colx(col) if x is None else x
        subs = textwrap.wrap(sub, int((w - 24) / 6.4)) if sub else []
        # a code span is written plainly: the box is prose, its Lean in the panels below
        wrapped = [ln for line in lines for ln in (textwrap.wrap(line.replace("`", ""), int((w - 24) / 5.75)) or [""])]
        h = 34 + 14 * len(subs) + 15.5 * len(wrapped) + (8 if wrapped else 0)
        self.A(f'<rect x="{x}" y="{y}" width="{w}" height="{h:.0f}" rx="8" fill="{bg}" stroke="{c}" stroke-width="1.5"/>')
        self.text(x + 12, y + 22, title, 13.5, "bold", c)
        yy = y + 38
        for ln in subs:
            self.text(x + 12, yy, ln, 10, "normal", GREY, family=MONO)
            yy += 14
        yy += 4
        for ln in wrapped:
            self.text(x + 12, yy, ln, 11.5, "normal", INK)
            yy += 15.5
        self.boxes[key] = (x, y, w, h)
        return y + h

    def panel(self, key, col, y, kind, title, lines, span=1, x=None):
        """A panel of the running example under the stage it illustrates: monospace lines as written, a line starting
        `·` (an explanation) and a trailing `-- ` comment in grey. Returns its bottom."""
        c, bg, _ = KIND[kind]
        self.kinds.add(kind)
        x = colx(col) if x is None else x
        w = BW * span + GAP_X * (span - 1)
        h = 32 + 14.2 * len(lines) + 6
        self.A(f'<rect x="{x}" y="{y}" width="{w}" height="{h:.0f}" rx="6" fill="{PAPER}" stroke="{c}" '
               f'stroke-width="1.3" stroke-dasharray="4 3"/>')
        self.A(f'<rect x="{x + 1}" y="{y + 1}" width="{w - 2}" height="23" rx="5" fill="{bg}"/>')
        self.text(x + 10, y + 16.5, title, 11.5, "bold", c)
        yy = y + 40
        for ln in lines:
            assert len(ln) * 6.05 <= w - 16, f"{title}: a line too long for its panel: {ln!r}"
            if ln.startswith("·"):
                self.text(x + 10, yy, ln, 10, "normal", GREY, style="italic")
            else:
                code, _, comment = ln.partition("  -- ")
                self.text(x + 10, yy, code, 10, "normal", INK, family=MONO)
                if comment:
                    self.text(x + 10 + 6.02 * (len(code) + 2), yy, "-- " + comment, 10, "normal", GREY, family=MONO)
            yy += 14.2
        self.boxes[key] = (x, y, w, h)
        return y + h

    def band(self, y: float, s: str) -> float:
        """The running example's band: a rule across the figure and its sentence; returns where its panels start."""
        self.A(f'<line x1="40" y1="{y:.0f}" x2="{self.right():.0f}" y2="{y:.0f}" stroke="{GREY}" stroke-width="1" '
               f'stroke-dasharray="2 3"/>')
        lines = textwrap.wrap(s.replace("`", ""), int((self.right() - 40) / 6.7))
        for i, ln in enumerate(lines):
            self.text(40, y + 24 + i * 17, ln, 12.5, "normal", INK)
        return y + 24 + 17 * len(lines) + 2

    def arrow(self, a, b, label=None, side="h", dashed=False, kind="code", lx=None, ly=None, pd=0.0, qd=0.0, mx=None):
        """An arrow from box a to box b: `h` from a's right edge to b's left, `v` from a's bottom to b's top, `hb`
        from a's left to b's right, `vu` from a's top to b's bottom; `pd`/`qd` move its ends along their edges; a
        label beside its middle, or at (lx, ly); `mx` where a horizontal arrow turns."""
        ax, ay, aw, ah = self.boxes[a]
        bx, by, bw, bh = self.boxes[b]
        if side == "h":
            p, q = (ax + aw, ay + ah / 2 + pd), (bx, by + bh / 2 + qd)
        elif side == "hb":
            p, q = (ax, ay + ah / 2 + pd), (bx + bw, by + bh / 2 + qd)
        elif side == "v":
            p, q = (ax + aw / 2 + pd, ay + ah), (bx + bw / 2 + qd, by)
        else:
            p, q = (ax + aw / 2 + pd, ay), (bx + bw / 2 + qd, by + bh)
        c = KIND[kind][0]
        self.kinds.add(kind)
        if side in ("h", "hb") and abs(p[1] - q[1]) > 2:
            mx = (p[0] + q[0]) / 2 if mx is None else mx
            d = f"M{p[0]:.0f},{p[1]:.0f} L{mx:.0f},{p[1]:.0f} L{mx:.0f},{q[1]:.0f} L{q[0]:.0f},{q[1]:.0f}"
        elif side in ("v", "vu") and abs(p[0] - q[0]) > 2:
            my = (p[1] + q[1]) / 2
            d = f"M{p[0]:.0f},{p[1]:.0f} L{p[0]:.0f},{my:.0f} L{q[0]:.0f},{my:.0f} L{q[0]:.0f},{q[1]:.0f}"
        else:
            d = f"M{p[0]:.0f},{p[1]:.0f} L{q[0]:.0f},{q[1]:.0f}"
        dash = ' stroke-dasharray="6 4"' if dashed else ""
        self.A(f'<path d="{d}" fill="none" stroke="{c}" stroke-width="1.7" marker-end="url(#m-{kind})"{dash}/>')
        lines = label if isinstance(label, list) else [label] if label else []
        if lines and lx is None and side in ("h", "hb") and abs(p[1] - q[1]) > 2:
            # beside the bend's vertical segment, on the side away from the boxes it joins, so the line runs on
            y = (p[1] + q[1]) / 2 - 7.5 * (len(lines) - 1) + 4 if ly is None else ly
            for i, s in enumerate(lines):
                self.text(mx + 6, y + i * 15, s, 11, "bold" if i == 0 else "normal", c)
        elif lines:
            x = lx if lx is not None else (p[0] + q[0]) / 2
            y = ly if ly is not None else (p[1] + q[1]) / 2 - 6
            wmax = max(len(s) for s in lines) * 6.3 + 10
            self.A(f'<rect x="{x - wmax / 2:.0f}" y="{y - 13:.0f}" width="{wmax:.0f}" height="{15 * len(lines) + 4:.0f}" '
                   f'rx="3" fill="{PAPER}" fill-opacity="0.94"/>')
            for i, s in enumerate(lines):
                self.text(x, y + i * 15, s, 11, "bold" if i == 0 else "normal", c, "middle")

    def note(self, s: str, size=11.5) -> None:
        """A note below everything, as wide as the figure."""
        y = self.bottom() + 34
        lines = textwrap.wrap(s.replace("`", ""), int((self.right() - 40) / (size * 0.53)))
        for i, ln in enumerate(lines):
            self.text(40, y + i * size * 1.35, ln, size, "normal", GREY, style="italic")
        self.end = y + len(lines) * size * 1.35

    def write(self, path: Path) -> None:
        W = int(self.right() + 40)
        H = int(getattr(self, "end", self.bottom()) + 30)
        head = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
                f'aria-labelledby="t d" font-family="Inter, \'Segoe UI\', Helvetica, Arial, sans-serif">',
                f'<title id="t">{esc(self.title)}</title>', f'<desc id="d">{esc(self.desc)}</desc>', "<defs>"]
        for k, (c, _, _) in KIND.items():
            head.append(f'<marker id="m-{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7.5" markerHeight="7.5" '
                        f'orient="auto"><path d="M0,0.8 L10,5 L0,9.2 z" fill="{c}"/></marker>')
        head.append("</defs>")
        head.append(f'<rect width="{W}" height="{H}" fill="{PAPER}"/>')
        head.append(f'<text x="40" y="34" font-size="18" font-weight="bold" fill="{INK}">{esc(self.title)}</text>')
        # the key: the kinds this figure shows, then what an arrow's colour and a dashed panel mean
        x = 40
        for k, (c, bg, what) in KIND.items():
            if k not in self.kinds:
                continue
            head.append(f'<rect x="{x}" y="48" width="14" height="14" rx="3" fill="{bg}" stroke="{c}" stroke-width="1.5"/>')
            head.append(f'<text x="{x + 20}" y="60" font-size="11.5" fill="{GREY}">{esc(what)}</text>')
            x += 30 + len(what) * 6.2
        head.append(f'<text x="{x}" y="60" font-size="11.5" fill="{GREY}" font-style="italic">an arrow has the colour of '
                    f'what flows along it; a dashed panel is the running example</text>')
        path.write_text("\n".join(head + self.out + ["</svg>", ""]), encoding="utf-8")


def fig1() -> None:
    f = Fig("From a model's reply to a Part",
            "A model's Lean is read by Lean's own parser (the outline) and kept as a Part: its declarations with their "
            "exact text, options and opens; what code writes itself is dropped, what a proof may not hold is refused with "
            "the reason the model is told. The running example: the reply of step c1_s2's prover, its outline, its Part "
            "and the event that records it.")
    y0 = 90
    f.box("reply", 0, y0, "text", "A model's reply", [
        "Lean a model wrote: a prover's file for a step or a row, a planner's lemmas and its plan's proof, a statement, "
        "a toolkit's lemmas, a definition"])
    f.box("scope", 0, 230, "code", "Code writes the page's scope", [
        "`import Mathlib`, `namespace Page`, the frozen signed statement and the page's definitions, around the "
        "model's declarations"], sub="restore_header, restore_page")
    f.box("cand", 1, 160, "text", "The candidate file", ["one Lean text: the model's declarations inside the page's scope"])
    f.box("outline", 1, 300, "lean", "Lean's outline", [
        "Lean's own parser lists the file's top-level commands: each one's kind, the name it declares, the lines and "
        "columns it spans, where its name is written, its keyword, whether its body is `sorry`. Cached by the text's "
        "hash, so a text is read once"], sub="kernel/outline.py, agents/lean_read.py")
    f.box("norm", 2, y0, "code", "Normalise", [
        "cuts the text where Lean's outline says each command starts and ends, then keeps declarations, "
        "`set_option`s and `open`s; drops what code writes itself (`namespace Page`, `end Page`, a copy of a signed "
        "definition or of a stub); refuses what cannot be carried into another file (`variable`, `universe`, "
        "`attribute`, another `namespace`, a `_root_.` name, which only code writes, `#eval`)"], sub="leanfile.normalise")
    f.box("part", 2, 360, "struct", "A Part", [
        "theorem: the theorem it proves (none for a toolkit)",
        "decls: its declarations, each a name, its exact text and the `open`s in force",
        "options: its `set_option`s; scope: the signed definitions it was accepted against; dropped: what code took out"],
        sub="leanfile.Part")
    f.box("told", 3, y0, "code", "The model is told", [
        "on its next turn: why its file was refused, or what code dropped from it"])
    f.box("rec", 3, 250, "record", "Recorded", [
        "the event that accepted the file (a step's `subgoal`, a row's `search` or `certificate`) keeps the file as "
        "`solution` and its Part as `part`, once the step closes or the row is proved (the next figures); read back as "
        "Parts when a driver starts"], sub="leanfile.learn")
    f.arrow("reply", "cand", ["the Lean", "it holds"], kind="text", qd=-12)
    f.arrow("scope", "cand", ["written", "around it"], kind="code", qd=12)
    f.arrow("cand", "outline", "read by Lean's parser", side="v", kind="lean")
    f.arrow("outline", "norm", ["the text and", "its commands"], kind="lean", qd=40)
    f.arrow("norm", "part", "read", side="v", kind="struct")
    f.arrow("norm", "told", ["refused, or", "what was", "dropped"], kind="code")
    f.arrow("part", "rec", ["kept beside", "the file"], kind="record")
    y = f.band(f.bottom() + 40, EXAMPLE + " Here: c1_s2's prover replies; Lean reads the reply and code keeps it as a "
               "Part, before the turn compiles it (next figure).")
    f.panel("e-reply", 0, y, "text", "c1_s2's prover replies", [
        "import Mathlib",
        "namespace Page",
        "theorem aux (n : ℕ) : Even (n * (n + 1)) :=",
        "  Nat.even_mul_succ_self n",
        "theorem c1_s2 (n : ℕ) : Even (n * (n + 1)) :=",
        "  aux n",
        "end Page",
        "· the other step, c1_s1, is not restated:",
        "· it stands above the file as a stub"])
    f.panel("e-outline", 1, y, "lean", "Lean's outline of it", [
        "lines  kind         name   keyword",
        "2      namespace",
        "3–4    declaration  aux    theorem",
        "5–6    declaration  c1_s2  theorem",
        "7      end",
        "· with each one's span, to the column;",
        "· an import is not a command it lists"])
    f.panel("e-part", 2, y, "struct", "Its Part", [
        "theorem  c1_s2",
        "decls    aux    “theorem aux (n : ℕ) : …”",
        "         c1_s2  “theorem c1_s2 (n : ℕ) : …”",
        "options  none",
        "scope    none (no signed definitions)",
        "dropped  namespace Page, end Page",
        "· aux keeps the name its prover gave it:",
        "· no rule says how a helper is named"])
    f.panel("e-rec", 3, y, "record", "On the step's event", [
        '{"type": "subgoal", "theorem": "c1_s2",',
        ' "state": "closed",',
        ' "solution": "import Mathlib …",',
        ' "part": {"theorem": "c1_s2",',
        '          "decls": [{"name": "aux", …},',
        '                    {"name": "c1_s2", …}],',
        '          "dropped": [ … ]}, …}',
        "· written when the step closes (next",
        "· figure), the Part beside the file"])
    f.note("A Part is built once per text, from Lean's report, and never again from the text by rules on its "
           "characters (R-254, R-235). Code never cuts a recorded file up again: every file it writes from Parts is "
           "written by one function and read by Lean before anything rests on it (the next two figures).")
    f.write(OUT / "lean-flow-1-in.svg")


def fig2() -> None:
    f = Fig("A prover's turn: its file, its stubs as modules, and what Lean says",
            "A turn's file imports the other steps' statements as modules; the kernel builds them in a Lean project of "
            "their own, reads the file with a few commands appended that ask Lean what it declares, uses and rests on, "
            "and the answers go to the gates and back to the prover. The running example: step c1_s2's turn.")
    f.box("cand", 0, 90, "text", "The prover's declarations", [
        "the file for this step as the previous figure read it: its Part's declarations, what code drops left out"])
    f.box("stubs", 0, 210, "struct", "Its stubs", [
        "the other steps' statements with `sorry` for a proof, the proved rows and closed facts it names, the plan's "
        "toolkit, the page's signed definitions"])
    f.box("compose", 1, 140, "code", "Build the turn", [
        "splits what the turn needs into two modules and the turn's file, each text taken command by command as Lean's "
        "outline lists them; <X> is a name code gives the row's turns"],
        sub="assemble.compose_modules")
    f.box("defs", 2, 90, "module", "Parts.<X>.Defs", ["the page's signed definitions and the statement's own notions"])
    f.box("stubm", 2, 190, "module", "Parts.<X>.Stubs", ["the stubs' statements; imports Defs"])
    f.box("turn", 2, 290, "text", "The turn's file", ["imports Defs and Stubs; then the prover's declarations"])
    f.box("kernel", 3, 90, "lean", "The kernel compiles", [
        "builds the two modules in a Lean project of their own (named by a hash of their texts, so a turn with the "
        "same stubs reuses it), then reads the turn's file with commands appended that report what it declares (each "
        "declaration's kind, the hash of its type, the constants it uses), the axioms each rests on, the constants it "
        "refers to and the declarations it imports: the report's commands"], sub="/compile; kernel/decls.py")
    f.box("ans", 3, 430, "lean", "What Lean answers", [
        "errors and goal states; each declaration's axioms, type hash and uses; or that the run itself failed (a "
        "build, a timeout), which is no verdict on the file"])
    f.box("map", 2, 470, "code", "The gates", [
        "Lean's errors moved to the prover's own line numbers; refused: a stub restated, another step's name, a Mathlib "
        "name declared again, `sorry` beside the theorem, an axiom other than Lean's standard three"],
        sub="assemble.map_errors, name_problems")
    f.box("next", 1, 420, "code", "Back to the prover", ["Lean's errors and the gates' reasons, on its next turn"])
    f.box("acc", 1, 560, "struct", "The step closes", [
        "the file compiles without `sorry` and passes the gates: its Part is compiled once more on its own with the "
        "stubs as modules, and recorded. No mark: a row is proved only by the certificate check (next figure)"],
        sub="well_formed.accept")
    f.arrow("cand", "compose", kind="text", qd=-14)
    f.arrow("stubs", "compose", kind="struct", qd=14)
    f.arrow("compose", "defs", kind="module")
    f.arrow("compose", "stubm", kind="module")
    f.arrow("compose", "turn", kind="text")
    f.arrow("defs", "kernel", "built first", kind="module", qd=-40, mx=colx(3) - 60, lx=colx(3) - 118, ly=124)
    f.arrow("stubm", "kernel", kind="module", qd=-14, mx=colx(3) - 90)
    f.arrow("turn", "kernel", ["read with", "the report's", "commands"], kind="text", qd=30, mx=colx(3) - 120)
    f.arrow("kernel", "ans", side="v", kind="lean")
    f.arrow("ans", "map", side="hb", kind="lean")
    f.arrow("map", "next", "refused", side="hb", kind="code", pd=-14)
    f.arrow("map", "acc", "passes", side="hb", kind="code", pd=14)
    y = f.band(f.bottom() + 40, EXAMPLE + " Here: the turn of c1_s2 (its declarations from the previous figure), with "
               "c1_s1 its one stub; <X> stands for the name code gives the turn.")
    f.panel("e-stub", 0, y, "struct", "Its stubs", [
        "the other step, as a stub:",
        "theorem c1_s1 (n : ℕ) :",
        "    n ^ 2 + n = n * (n + 1) := by",
        "  sorry",
        "· no signed definitions on this page,",
        "· so Parts.<X>.Defs declares nothing"])
    f.panel("e-stubm", 1, y, "module", "Parts.<X>.Stubs", [
        "import Mathlib",
        "import Parts.<X>.Defs",
        "namespace Page",
        "noncomputable section",
        "theorem c1_s1 (n : ℕ) :",
        "    n ^ 2 + n = n * (n + 1) := by",
        "  sorry",
        "end",
        "end Page"])
    f.panel("e-turn", 2, y, "text", "The turn's file", [
        "import Mathlib",
        "import Parts.<X>.Defs",
        "import Parts.<X>.Stubs",
        "namespace Page",
        "noncomputable section",
        "theorem aux (n : ℕ) : Even (n * (n + 1)) :=",
        "  Nat.even_mul_succ_self n",
        "theorem c1_s2 (n : ℕ) : Even (n * (n + 1)) :=",
        "  aux n",
        "end",
        "end Page"])
    f.panel("e-ans", 3, y, "lean", "What Lean answers", TURN_ANSWER)
    f.note("What these commands report is Lean's report about a file a model wrote: it guides, gates or refuses, and "
           "never accepts; only the certificate check (next figure) can lead to a mark. The stub modules hold "
           "statements only, never another step's proof.")
    f.write(OUT / "lean-flow-2-turn.svg")


def fig3() -> None:
    f = Fig("A row's proof: from the steps' Parts to the certified file",
            "The Parts of the steps a row's proof rests on, the toolkit and the row's own proof are written as one file "
            "with a namespace per part, read by Lean, checked, and certified by lake comparator; the file is the record "
            "and the archive's proof. The running example: c1's file and its certificate.")
    f.box("parts", 0, 90, "struct", "The Parts it rests on", [
        "each step's accepted Part (a step planned into lemmas: its lemmas' Parts and its plan's proof, up to three "
        "levels down), the plan's toolkit, the proved rows it uses, the row's own proof from its steps",
        "Public names: the steps' theorems, the definitions their statements declare, the row's theorem"])
    f.box("writer", 1, 90, "code", "Write one file", [
        "Lean reads each declaration's outline; each part with a theorem goes inside a namespace of its own, "
        "Page.<its theorem>_<8 hex of its declarations>; its public names are declared at Page (`_root_.Page.` "
        "written where the outline puts the name); a toolkit at Page; a declaration two parts carry with the same text, "
        "once at Page. No text inside a declaration is changed"],
        sub="well_formed.put_together, leanfile.render_namespaced")
    f.box("fallback", 1, 440, "code", "If it cannot be written so", [
        "a text recorded without its Part, or one name at Page with two texts: the texts joined into one file as R-256 "
        "says, each name once (a clashing theorem renamed in its own part), and that file read and certified"],
        sub="leanfile.join")
    f.box("file", 2, 90, "text", "The proof: one Lean file", [
        "self-contained: what the certificate check grades, the archive gives, and the mathematician can open in "
        "their own Lean"])
    f.box("pre", 2, 260, "lean", "Read by Lean first", [
        "it compiles; every step is at Page.<its name> with the type hash it was accepted with; no part's helper is "
        "at Page"], sub="/compile with inspect")
    f.box("refused", 2, 440, "code", "Refused: the row's warning sign", [
        "says which check failed; the certificate check is not asked, and no mark changes"])
    f.box("cert", 3, 90, "lean", "The certificate check", [
        "in a project of its own, everything built from source: the frozen signed statement against this file, "
        "compared as elaborated terms; the axioms checked; replayed by Lean's kernel and five independent ones "
        "(3-statements/certificate-and-kernel.md)"],
        sub="/certify: lake comparator --paranoid")
    f.box("event", 3, 290, "record", "The certificate event", [
        "accepted, or refused with its class; the file and its hash; the Parts it holds, in order, and that they "
        "were written with a namespace each; the rows it assumes; the environment that graded it"])
    f.box("archive", 3, 450, "record", "The mark, the archive, the re-check", [
        "the row's mark is computed from the certificate; the archive's lean/Solutions/<name>.lean is this file; the "
        "re-check certifies it again on another machine"])
    f.arrow("parts", "writer", kind="struct")
    f.arrow("writer", "file", ["one", "file"], kind="text")
    f.arrow("writer", "fallback", "cannot be written so", side="v", dashed=True, kind="code")
    f.arrow("fallback", "pre", side="h", dashed=True, kind="text", pd=-24, qd=14)
    f.arrow("file", "pre", side="v", kind="lean")
    f.arrow("pre", "cert", ["well", "formed"], side="h", kind="lean")
    f.arrow("pre", "refused", "not", side="v", kind="code")
    f.arrow("cert", "event", "its verdict", side="v", kind="record")
    f.arrow("event", "archive", side="v", kind="record")
    y = f.band(f.bottom() + 40, EXAMPLE + " Here: c1's file, its two helpers `aux` in their parts' namespaces, the "
               "row's own proof naming the steps by their names at Page (one comment and some blank lines left out).")
    f.panel("e-parts", 0, y, "struct", "c1's Parts", [
        "part    its declarations",
        "c1_s1   aux, c1_s1",
        "c1_s2   aux, c1_s2",
        "c1      c1    (the row's own proof)",
        "public  c1_s1, c1_s2, c1",
        "· two helpers named aux: each part",
        "· keeps the name its prover gave it"])
    f.panel("e-file", 1, y, "text", "c1's proof: the file certified", FILE1, span=2)
    below = f.panel("e-pre", 3, y, "lean", "What Lean reports first", [
        "no errors",
        "Page.c1_s1  type hash as accepted",
        "Page.c1_s2  type hash as accepted",
        "Page.c1     uses c1_s1, c1_s2",
        "the two aux: Page.c1_s1_2177393d.aux",
        f"  and Page.{NS_S2}.aux; none at Page"])
    f.panel("e-event", 3, below + 16, "record", "c1's certificate event", [
        '{"type": "certificate", "accepted": true,',
        ' "solution": "import Mathlib …",',
        ' "parts": [<c1_s1\'s Part>,',
        "           <c1_s2's Part>, <c1's Part>],",
        ' "namespaced": true, …}'])
    f.note("Only this check leads to `proved` (invariant 1, R-5); a bad link costs work (a refusal on the row's "
           "warning sign), never a mark. The steps' helpers, the names Lean generates for them and their anonymous "
           "instances live in their part's namespace, so two steps' helpers of one name never meet, and no body is "
           "renamed (R-252).")
    f.write(OUT / "lean-flow-3-certified.svg")


def fig4() -> None:
    f = Fig("Where a recorded proof goes: reuse, display, and what Lean is asked about it",
            "A proof on record is reused in later work, shown to the mathematician and the agents, and asked about by "
            "Lean; a row's proof takes each reused proof as the Parts it is made of. The running example: a later row "
            "c2 that rests on c1.")
    f.box("rec", 0, 90, "record", "On record", [
        "a step's accepted file and its Part; a row's certificate: its file and the Parts it holds; the toolkit's "
        "entries; the caches of outlines and Parts"])
    f.box("reuse", 1, 90, "code", "Reused in later work", [
        "a step planned into lemmas (its lemmas and its plan's proof, up to three levels down); a step that says the "
        "same as an adopted row (that row's proof, and a short proof from it); a proved row that a later row's proof "
        "uses, or whose open leaves a residue row finishes; re-proving a row from its old proof; carrying a proof "
        "across a review; copying a row to another board; checking a proof on a new Lean"])
    f.box("relink", 2, 90, "code", "Into a row's proof: relinked", [
        "each reused proof enters as the Parts it is made of, each written in a namespace of its own (previous "
        "figure), as R-252 requires; a certified file is never read back as a Part"],
        sub="tree.leaves, driver.proof_files")
    f.box("whole", 2, 300, "code", "Not into a row's proof: taken whole", [
        "re-proving a row's own proof (one put together from a tree is repaired step by step, R-220), a review, a copy "
        "to another board, the check on a new toolchain take a proof whole, as one Part: the Part recorded beside the "
        "file, its parts joined as R-256 joins them"])
    f.box("shown", 0, 300, "text", "Shown", [
        "the row's detail (“Lean, as the kernel accepted it”), the agents' context, the report and the archive: the "
        "file exactly as certified"])
    f.box("asked", 3, 90, "lean", "Asked of Lean", [
        "which proved rows a file uses (the constants Lean reports it uses); type hashes, to tell whether a step and "
        "an adopted row, or a stub and what was accepted, say the same; the glue replay: every recorded part and "
        "assembly put together again with today's code and judged by Lean on the kernel's toolchain"],
        sub="lean_uses.used, inspect")
    f.arrow("rec", "reuse", kind="record")
    f.arrow("reuse", "relink", ["into a", "row's proof"], kind="code", qd=-10)
    f.arrow("reuse", "whole", ["taken", "whole"], kind="code", pd=40)
    f.arrow("rec", "shown", "the file", side="v", kind="text")
    f.arrow("relink", "asked", "the new file", kind="lean", lx=colx(3) - 100, ly=147)
    y = f.band(f.bottom() + 40, EXAMPLE + " Here: a later row c2, “n² + n + 2 is even”, is proved from c1; its file "
               "takes c1 as the three Parts c1's certificate records.")
    f.panel("e-rec", 0, y, "record", "c1's certificate, on record", [
        '"parts": [<c1_s1\'s Part>,',
        "          <c1_s2's Part>,",
        "          <c1's Part>]",
        "· the Parts, not the file that was",
        "· certified, are what reuse takes"])
    f.panel("e-c2", 1, y, "struct", "c2's own Part", [
        "theorem  c2",
        "decls    c2  “theorem c2 (n : ℕ) :",
        "                Even (n ^ 2 + n + 2) :=",
        "              (c1 n).add even_two”"])
    f.panel("e-file2", 2, y, "text", "c2's file, relinked from c1's Parts", FILE2)
    f.panel("e-asked", 3, y, "lean", "What Lean reports", [
        "no errors",
        "Page.c2  uses c1",
        "Page.c1  type hash as in c1's file",
        "· so c2 rests on the proved row c1,",
        "· whose three parts are written as",
        "· they were, each in its namespace"])
    f.note("Every file reuse produces is read by Lean before anything rests on it (the previous figure's first check); "
           "a proof certified on another toolchain is compiled on the kernel's once before it is reused (R-220).")
    f.write(OUT / "lean-flow-4-reuse.svg")


# The running example as the workspace's code and the kernel produced it on Lean v4.35.0: the replies normalised by
# leanfile.normalise, the turn by assemble.compose_modules, the files by leanfile.render_namespaced, each compiled by
# the kernel with inspect and c1's file certified; namespaces and type hashes as they came out.
NS_S2 = "c1_s2_ab027592"
TURN_ANSWER = [
    "errors  none",
    "c1_s2   theorem, no sorry",
    "        type hash  v4.35.0:3408337297",
    "        uses       aux",
    "aux     theorem",
    "axioms  propext, Classical.choice,",
    "        Quot.sound",
    "· the gates pass: c1_s2 closes, and",
    "· its Part is recorded (previous figure)"]
FILE1 = [
    "import Mathlib",
    "namespace Page",
    "noncomputable section",
    "",
    "namespace c1_s1_2177393d  -- c1_s1's part",
    "theorem aux (n : ℕ) : n ^ 2 = n * n := by ring",
    "theorem _root_.Page.c1_s1 (n : ℕ) : n ^ 2 + n = n * (n + 1) := by",
    "  rw [aux]; ring  -- this part's own aux",
    "end c1_s1_2177393d",
    "",
    f"namespace {NS_S2}  -- c1_s2's part",
    "theorem aux (n : ℕ) : Even (n * (n + 1)) :=",
    "  Nat.even_mul_succ_self n",
    "theorem _root_.Page.c1_s2 (n : ℕ) : Even (n * (n + 1)) := aux n",
    f"end {NS_S2}",
    "",
    "namespace c1_134f663f  -- the row's own proof",
    "theorem _root_.Page.c1 (n : ℕ) : Even (n ^ 2 + n) := by",
    "  rw [c1_s1]; exact c1_s2 n  -- the steps, by their names at Page",
    "end c1_134f663f",
    "",
    "end",
    "end Page"]
FILE2 = [
    "import Mathlib",
    "namespace Page",
    "noncomputable section",
    "namespace c1_s1_2177393d",
    "  …  -- c1_s1's part, as in c1's file",
    "end c1_s1_2177393d",
    f"namespace {NS_S2}",
    "  …",
    f"end {NS_S2}",
    "namespace c1_134f663f",
    "theorem _root_.Page.c1 (n : ℕ) : … := …",
    "end c1_134f663f",
    "namespace c2_b89794a0  -- c2's own part",
    "theorem _root_.Page.c2 (n : ℕ) :",
    "    Even (n ^ 2 + n + 2) :=",
    "  (c1 n).add even_two",
    "end c2_b89794a0",
    "end",
    "end Page"]

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    fig1()
    fig2()
    fig3()
    fig4()
    print(f"wrote {OUT}/lean-flow-1-in.svg … lean-flow-4-reuse.svg")
