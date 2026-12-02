"""The report's bundle (artifact mode, doc/spec/5-agents/report.md): the LaTeX sources, the figures, every
program on the record, the R-20 archive's Lean files and record, a README, the manifest; and the compile of the PDF in
the sandbox, confined and offline.

    report.pdf                                   when TeX compiled it
    report/report.tex, refs.bib, stevin.sty, build.sh, and the figures: plot-<ref>.pdf (a plot drawn again by its program),
        fig-<ref>.pdf (a figure's ink), ink-<ref>.pdf (the mathematician's hand, \\ink), timeline.pdf (the page's history)
    experiments/<ref>/<n>-<purpose>-<status>.<ext>, .out.txt; experiments/stevindraw/; run.py; requirements.txt
    lean/…, certificates.json, events.jsonl, page.json, papers.json, claims.md, ink.png   as server/archive.py writes them
    README.md, manifest.json                     the manifest as the archive's, so `./stevinctl recheck` reads this bundle too

`build_files` is pure apart from reading the repository's own files (stevindraw, the sandbox's dependency list);
`camera_ready` re-runs the plot programs in the sandbox for their PDFs; `compile_pdf` sends the sources to the sandbox
service as one run."""

from __future__ import annotations

import json
import re
import subprocess
import time
import tomllib
from pathlib import Path

from server import report_tex as rt
from server.archive import archive_files, checker_line, manifest_of, versions_from
from server.report_figures import strokes_pdf, timeline_pdf

ROOT = Path(__file__).resolve().parent.parent
STEVINDRAW = ROOT / "sandbox" / "stevindraw"
TEX_WALL_S = 120
PLOT_WALL_S = 60
MAX_PLOTS = 16                   # plot programs re-run for one report; the rest keep their ink


class ProseRefused(ValueError):
    """Prose that fails a gate (`rt.check_prose`): the writer's to revise. Only this is a gate refusal on the report
    routes; any other error is the workspace's fault and answered as one, never sent back to the writer as
    a gate."""


RUN_PY = r'''"""Run every Python program of this report again and compare its last line of output with the one on the record.

    python experiments/run.py [--only c3]

Needs the packages of requirements.txt (the sandbox's tool venv of the workspace that ran them). Programs in another
language (.sage, .g, .gp, .mac, .sing) are listed with the command that runs them; the workspace ran them in the
SageMath image named in README.md. A figure's program writes figure.json, the ink the page shows."""

import json, pathlib, shutil, subprocess, sys, tempfile, time

HERE = pathlib.Path(__file__).resolve().parent
OTHER = {".sage": "sage", ".g": "gap -q", ".gp": "gp -q", ".mac": "maxima --very-quiet --batch", ".sing": "Singular -q"}


def last_line(text):
    """The last line that is a JSON object, parsed (an Experimenter's program ends on one); else the last line."""
    lines = [l.strip() for l in (text or "").strip().splitlines() if l.strip()]
    for line in reversed(lines):
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                break
    return lines[-1] if lines else None


def main():
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    rows = []
    for prog in sorted(HERE.glob("*/*")):
        if prog.parent.name == "stevindraw" or prog.suffix in (".txt",) or (only and prog.parent.name != only):
            continue
        rel = prog.relative_to(HERE)
        if prog.suffix != ".py":
            rows.append((str(rel), "not run here", f"{OTHER.get(prog.suffix, '?')} {rel}"))
            continue
        recorded = last_line((prog.with_suffix(".out.txt")).read_text(encoding="utf-8") if prog.with_suffix(".out.txt").exists() else "")
        with tempfile.TemporaryDirectory() as tmp:
            for f in (HERE / "stevindraw").glob("*.py"):
                shutil.copy(f, tmp)
            shutil.copy(prog, pathlib.Path(tmp) / "main.py")
            t = time.time()
            try:
                r = subprocess.run([sys.executable, "main.py"], cwd=tmp, capture_output=True, text=True, timeout=600)
                out, code = r.stdout, r.returncode
            except subprocess.TimeoutExpired:
                out, code = "", "timeout"
            secs = time.time() - t
        now = last_line(out)
        verdict = "nothing recorded to compare" if recorded is None else "same last line" if now == recorded else "differs"
        rows.append((str(rel), f"exit {code}, {secs:.1f} s", verdict))
    w = max((len(r[0]) for r in rows), default=10)
    for r in rows:
        print(f"{r[0]:<{w}}  {r[1]:<22}  {r[2]}")
    sys.exit(1 if any(r[2] == "differs" for r in rows) else 0)


if __name__ == "__main__":
    main()
'''

BUILD_SH = """#!/bin/sh
# Compile the report offline: pdflatex and bibtex from TeX Live (base, recommended, fonts-recommended), no shell escape.
set -e
cd "$(dirname "$0")"
pdflatex -interaction=nonstopmode -no-shell-escape report.tex >/dev/null || true
bibtex report >/dev/null || true
pdflatex -interaction=nonstopmode -no-shell-escape report.tex >/dev/null || true
pdflatex -interaction=nonstopmode -no-shell-escape report.tex
"""

# One run in the sandbox: the three passes and bibtex, the errors read from the log, the PDF left for collect_files.
COMPILE_PY = r'''
import json, os, re, shutil, subprocess
env = dict(os.environ, TEXMFVAR=os.getcwd(), TEXMFCONFIG=os.getcwd(), TEXMFHOME=os.getcwd(),
           openin_any="p", openout_any="p", shell_escape="f")
if not shutil.which("pdflatex"):
    print(json.dumps({"pdf": False, "why": "no TeX: pdflatex is not installed on the sandbox's machine (./stevinctl setup tex)"}))
    raise SystemExit(0)
TEX = ["pdflatex", "-interaction=nonstopmode", "-no-shell-escape", "report.tex"]
for argv in (TEX, ["bibtex", "report"], TEX, TEX):
    subprocess.run(argv, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=100)
log = open("report.log", encoding="latin-1").read() if os.path.exists("report.log") else ""
errors = []
lines = log.splitlines()
for i, line in enumerate(lines):
    if line.startswith("!"):
        errors.append(" ".join(l.strip() for l in lines[i:i + 3])[:300])
for f in list(os.listdir(".")):
    if f not in ("report.pdf", "report.log") and not f.startswith("main"):
        os.remove(f)
pages = re.search(r"Output written on report\.pdf \((\d+) page", log)
print(json.dumps({"pdf": os.path.exists("report.pdf"), "pages": int(pages.group(1)) if pages else None, "errors": errors[:20]}))
'''


def commit_of() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5).stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def requirements() -> str:
    deps = tomllib.loads((ROOT / "sandbox" / "pyproject.toml").read_text())["project"]["dependencies"]
    return "# the sandbox's tool venv of the workspace that ran these programs (sandbox/pyproject.toml)\n" + "\n".join(deps) + "\n"


def sage_image() -> str:
    m = re.search(r"^FROM (\S+)", (ROOT / "sandbox" / "Dockerfile").read_text(), re.M)
    return m.group(1) if m else "?"


def how_to(versions: dict, n_lean: int, n_prog: int) -> tuple[str, str]:
    """Appendix A's introduction (LaTeX) and the README's (Markdown), from the same facts."""
    v = versions
    steps = [
        ("Compile the report", "sh report/build.sh",
         "TeX Live with the base, recommended and recommended-fonts collections; offline, no shell escape."),
        ("Run the experiments again", "python experiments/run.py",
         f"{n_prog} program(s); Python with the packages of experiments/requirements.txt. Each Python program runs in a "
         f"fresh directory and its last line of output is compared with the one on the record. Programs in Sage, GAP, PARI/GP, "
         f"Maxima or Singular are listed with their command; the workspace ran them in {sage_image()}."),
        ("Re-check the proofs", "./stevinctl recheck <this bundle>",
         f"{n_lean} signed statement(s) in lean/Challenges, the accepted proofs in lean/Solutions. In a clone of the Stevin "
         f"repository after ./stevinctl setup; or by hand with the Lake project of lean/environments/<key>: Lean {v.get('toolchain') or '?'}, "
         f"Mathlib {str(v.get('mathlib_rev') or '?')[:12]}, {checker_line(v)}, permitted axioms "
         f"{', '.join(v.get('permitted_axioms') or []) or '?'}. A proof counts only for the statement it was checked against, "
         f"byte for byte."),
    ]
    tex = "\n".join([r"\begin{description}"] + [rf"\item[{rt.esc(t)}] \texttt{{{rt.esc(c)}}}. {rt.breakable(rt.esc(d))}" for t, c, d in steps]
                    + [r"\end{description}", "The bundle holds these files; manifest.json gives the SHA-256 of each."])
    md = "\n".join(f"- **{t}**: `{c}`. {d}" for t, c, d in steps)
    return tex, md


FILE_WHAT = [
    (r"^report\.pdf$", "this report"),
    (r"^report/report\.tex$", "the report's LaTeX source"), (r"^report/refs\.bib$", "its bibliography, built from the record"),
    (r"^report/stevin\.sty$", "its style"), (r"^report/fig-(.+)\.pdf$", "the figure of row {0}, from its ink"),
    (r"^report/plot-(.+)\.pdf$", "the plot of row {0}, drawn again by its program"),
    (r"^report/ink-(.+)\.pdf$", "row {0} in the mathematician's hand"),
    (r"^report/timeline\.pdf$", "the page's history: who worked when, from the record"),
    (r"^report/build\.sh$", "compiles the report"),
    (r"^experiments/run\.py$", "re-runs the programs and compares their output"),
    (r"^experiments/requirements\.txt$", "the Python packages the programs may import"),
    (r"^experiments/stevindraw/(.+)$", "the drawing library the figure programs import"),
    (r"^experiments/([^/]+)/figure\.py$", "the program that drew figure {0}"),
    (r"^experiments/([^/]+)/(.+)\.out\.txt$", "its output on the record"),
    (r"^experiments/([^/]+)/(.+)$", "a program the Experimenter ran on {0}"),
    (r"^lean/Challenges/(.+)\.lean$", "a statement as the kernel froze it: signed, or an exercise's, which the Critic read instead"),
    (r"^lean/Solutions/(.+)\.lean$", "the accepted proof of that statement"),
    (r"^lean/certify/(.+)\.json$", "the certificate check's configuration"),
    (r"^lean/environments/([^/]+)/", "the environment that graded a proof, as a Lake project"),
    (r"^lean/", "the Lake project the statements are compiled in"),
    (r"^events\.jsonl$", "the page's whole record"), (r"^page\.json$", "the record folded: rows, marks, the conversation"),
    (r"^papers\.json$", "the papers attached to the page, by what identifies them"),
    (r"^certificates\.json$", "every certificate"), (r"^claims\.md$", "the rows' records, readable"),
    (r"^ink\.png$", "the page's ink"), (r"^README\.md$", "what is here and how to run it"),
    (r"^manifest\.json$", "the SHA-256 of every file"),
]


def what_is(path: str) -> str:
    for pat, what in FILE_WHAT:
        m = re.match(pat, path)
        if m:
            return what.format(*m.groups())
    return ""


IMPORT_HERE = "import sys; sys.path.insert(0, '.')  # the modules sent beside this program (stevindraw)\n"   # agents/experimenter.py


def stevindraw_files() -> dict[str, bytes]:
    return {src.name: src.read_bytes() for src in sorted(STEVINDRAW.glob("stevindraw*.py"))}


def same_ink(fig: dict | None, placed: dict, tol: float = 1.0, share: float = 0.995) -> bool:
    """Whether a re-run's figure.json makes the ink the record placed. The log keeps the placed strokes, not the
    polylines (server/figures.placed), so the new polylines are cut at the same place and scale, and the two inks
    compared as pictures: nearly every point of each within `tol` page units of a point of the other. Stroke for stroke
    is too strict: the scale on the record is rounded, which moves where a dashed line is cut."""
    from server.figures import cut
    at = placed.get("at") or {}
    if not fig or not fig.get("polylines") or not at:
        return False
    if abs(float(fig.get("width") or 0) - float(placed.get("width") or 0)) > 0.05 or abs(float(fig.get("height") or 0) - float(placed.get("height") or 0)) > 0.05:
        return False
    new = [(q[0], q[1], st["colour"]) for st in cut(fig, at["x"], at["y"], at["scale"]) for q in st["points"]]
    old = [(q[0], q[1], st.get("colour")) for st in placed.get("strokes") or [] for q in st.get("points") or []]

    def near(a: list, b: list) -> bool:
        grid = {(round(x / tol), round(y / tol), c) for x, y, c in b}
        hit = sum(1 for x, y, c in a if any((round(x / tol) + dx, round(y / tol) + dy, c) in grid for dx in (-1, 0, 1) for dy in (-1, 0, 1)))
        return hit >= share * len(a)
    return bool(new) and bool(old) and near(new, old) and near(old, new)


async def camera_ready(events: list[dict], sandbox) -> tuple[dict[str, bytes], dict[str, str]]:
    """Each plot on the page drawn again by its own program, unchanged, in the sandbox, with the flag file under which
    stevindraw.capture also writes the matplotlib figure as a PDF (real text, its own colours). Kept only when the re-run left
    the same ink as the record: ({ref: pdf}, {ref: why not}) — a figure without a PDF here keeps its ink."""
    p = rt.Page("", "", events)
    plots: dict[str, bytes] = {}
    why: dict[str, str] = {}
    for c in [c for c in p.rows if c.get("kind") == "diagram"]:
        fg = p.figures.get(c.get("figureId") or "") or {}
        code = fg.get("code") or ""
        if "capture(" not in code:
            continue                         # a Drawing or a solid: its ink is the drawing itself
        if len(plots) + len(why) >= MAX_PLOTS:
            why[c["ref"]] = f"more than {MAX_PLOTS} plots"
            continue
        try:
            # as the Experimenter ran it: the one line that puts the modules sent beside it on the path, then the program
            rep = await sandbox.run(IMPORT_HERE + code, wall_s=PLOT_WALL_S, files={**stevindraw_files(), "stevindraw-pdf": b"1"})
        except Exception as e:  # noqa: BLE001 (a figure keeps its ink)
            why[c["ref"]] = f"the sandbox: {type(e).__name__}: {e}"
            continue
        got = rep.get("files") or {}
        import base64
        try:
            ink = json.loads(base64.b64decode(got["figure.json"])) if "figure.json" in got else None
        except ValueError:
            ink = None
        if rep.get("exit") != 0 or "figure.pdf" not in got:
            why[c["ref"]] = f"the re-run ended with exit {rep.get('exit')} and no PDF: {(rep.get('stderr') or rep.get('error') or '')[-200:]}"
        elif not same_ink(ink, fg):
            why[c["ref"]] = "the re-run drew something else than the record"
        else:
            plots[c["ref"]] = base64.b64decode(got["figure.pdf"])
    return plots, why


def build_files(board: str, page: str, events: list[dict], *, info: dict | None = None, fallback: dict | None = None,
                prose: dict[str, str] | None = None, title: str | None = None, author: str | None = None,
                commit: str | None = None, plots: dict[str, bytes] | None = None, notes: dict[str, list[str]] | None = None,
                objections: list[dict] | None = None) -> dict:
    """{"files": path -> bytes (everything but report.pdf and manifest.json), "tex_inputs": name -> bytes (what the compile
    needs, flat), "page": the Page, "versions": …}. Prose that fails `check_prose` raises ValueError with the reasons."""
    fallback = fallback or {}
    versions = versions_from(info, fallback)
    env = next((e["env"] for e in reversed(events) if e.get("type") == "certificate" and isinstance(e.get("env"), dict)), None)
    if env:                       # the environment that graded the page's last proof, where the kernel did not answer
        versions["toolchain"] = versions.get("toolchain") or env.get("toolchain")
        versions["mathlib_rev"] = versions.get("mathlib_rev") or env.get("mathlib")
    archive =archive_files(board, page, events, info, fallback)
    head = json.loads(archive.pop("manifest.json"))
    archive.pop("README.md", None)
    p = rt.Page(board, page, events)
    bib = rt.bibliography(p, versions)
    if prose is None:
        prose = rt.default_prose(p, bib)
    else:
        why = [f"{sec}: {w}" for sec, text in prose.items() for w in rt.check_prose(text, p, bib, sec)]
        if why:
            raise ProseRefused("; ".join(why))
        if objections:                # the Critic's open objections, each a footnote on the sentence it quotes
            prose, left = rt.place_objections(prose, objections, p, bib)
            notes = {**(notes or {})}
            for sec, more in left.items():
                notes[sec] = [*notes.get(sec, []), *more]
        prose = rt.complete(prose, p, bib)
    programs = p.program_files()
    files: dict[str, bytes] = dict(archive)
    for path, f in programs.items():
        files[path] = (f["event"].get("code") or "").encode("utf-8")
        files[f"{f['stem']}.out.txt"] = (f["stdout"] or "").encode("utf-8")
    if any(f.get("figure") for f in programs.values()):
        for src in sorted(STEVINDRAW.glob("stevindraw*.py")):
            files[f"experiments/stevindraw/{src.name}"] = src.read_bytes()
    if programs:
        files["experiments/run.py"] = RUN_PY.encode("utf-8")
        files["experiments/requirements.txt"] = requirements().encode("utf-8")
    figure_files: dict[str, str] = {}
    tex_inputs: dict[str, bytes] = {}
    for c in p.rows:
        if (plots or {}).get(c["ref"]):
            figure_files[c["ref"]] = f"plot-{c['ref']}.pdf"
            tex_inputs[f"plot-{c['ref']}.pdf"] = plots[c["ref"]]
            continue
        fg = p.figures.get(c.get("figureId") or "")
        pdf = strokes_pdf(fg.get("strokes") or []) if fg else strokes_pdf(p.ink_strokes(c["ref"])) if c.get("kind") == "diagram" else None
        if pdf:
            figure_files[c["ref"]] = f"fig-{c['ref']}.pdf"
            tex_inputs[f"fig-{c['ref']}.pdf"] = pdf
    for ref in sorted({m.group(2) for text in prose.values() for m in rt.MACRO.finditer(text or "") if m.group(1) == "ink"}):
        pdf = strokes_pdf(p.ink_strokes(ref))
        if pdf:
            figure_files[f"ink:{ref}"] = f"ink-{ref}.pdf"
            tex_inputs[f"ink-{ref}.pdf"] = pdf
    if (tl := timeline_pdf(events)) is not None:
        figure_files["*timeline"] = rt.TIMELINE
        tex_inputs[rt.TIMELINE] = tl
    tex_inputs["refs.bib"] = rt.bib_text(bib).encode("utf-8")
    tex_inputs["stevin.sty"] = rt.sty_text().encode("utf-8")
    n_lean = sum(1 for k in files if k.startswith("lean/Challenges/"))
    how_tex, how_md = how_to(versions, n_lean, len(programs))
    listing_paths = sorted([*files, "report.pdf", "README.md", "manifest.json", *(f"report/{n}" for n in [*tex_inputs, "report.tex", "build.sh"])])
    listing = [(path, what_is(path)) for path in listing_paths if not path.startswith("lean/environments/") or path.endswith("lakefile.toml")]
    tex = rt.document(p, prose, title=title or f"{board}, page {page}", author=author or "The mathematician",
                      date=time.strftime("%Y-%m-%d"), commit=commit or commit_of(), bib=bib, files=programs,
                      figure_files=figure_files, listing=listing, how=how_tex, notes=notes)
    tex_inputs["report.tex"] = tex.encode("utf-8")
    for name, data in tex_inputs.items():
        files[f"report/{name}"] = data
    files["report/build.sh"] = BUILD_SH.encode("utf-8")
    files["README.md"] = readme(board, page, p.seq, versions, how_md, listing).encode("utf-8")
    return {"files": files, "tex_inputs": tex_inputs, "page": p, "versions": versions, "head": head}


def readme(board: str, page: str, seq: int, versions: dict, how_md: str, listing: list[tuple[str, str]]) -> str:
    rows = "\n".join(f"| `{path}` | {what} |" for path, what in listing)
    return f"""# Stevin report: `{board}/{page}`

The page as it stood at event {seq}, written up as a report (`report.pdf`, its source in `report/`), with every program the
Experimenter ran on it (`experiments/`) and the signed Lean statements with their accepted proofs (`lean/`). Every mark in
the report was computed by the workspace from the record; a `proved` one rests on the Lean kernel's check of the signed
statement, which the files here let anyone repeat. Kernel: {versions.get('kernel')} {versions.get('toolchain')}, Mathlib
{str(versions.get('mathlib_rev') or '?')[:12]}.

## How to run it

{how_md}

## What is here

| file | what it is |
|---|---|
{rows}
"""


def finish(built: dict, pdf: bytes | None, *, compile_note: dict | None = None) -> dict[str, bytes]:
    """The bundle's files with the PDF (when there is one) and the manifest, whose certificates `./stevinctl recheck` reads."""
    files = dict(built["files"])
    if pdf:
        files["report.pdf"] = pdf
    head = {k: v for k, v in built["head"].items() if k != "files"}
    head.update(kind="report", compile=compile_note or {})
    files["manifest.json"] = manifest_of(files, **head)
    return files


async def compile_pdf(tex_inputs: dict[str, bytes], sandbox) -> dict:
    """{"pdf": bytes | None, "pages", "errors": [...], "why": str | None, "seconds"}: one run in the sandbox (agents' or the
    CLI's SandboxClient), whose walls let pdflatex read only its own tree and the run's directory."""
    import base64
    t = time.time()
    rep = await sandbox.run(COMPILE_PY, wall_s=TEX_WALL_S, files=tex_inputs)
    secs = round(time.time() - t, 1)
    if rep.get("error") or rep.get("exit") != 0:
        return {"pdf": None, "errors": [], "why": rep.get("error") or f"the compile ended with exit {rep.get('exit')}, killed {rep.get('killed')}: "
                                                                        f"{(rep.get('stderr') or rep.get('stdout') or '')[-300:]}", "seconds": secs}
    lines = (rep.get("stdout") or "").strip().splitlines()
    try:
        out = json.loads(lines[-1]) if lines else {}
    except ValueError:
        out = {}
    got = (rep.get("files") or {}).get("report.pdf")
    pdf = base64.b64decode(got) if got else None
    why = out.get("why") or (None if pdf else "TeX wrote no PDF: " + "; ".join(out.get("errors") or [])[:400])
    return {"pdf": pdf, "pages": out.get("pages"), "errors": out.get("errors") or [], "why": why, "seconds": secs}


def main(argv=None) -> int:
    """./stevinctl artifact --board B --page P [--out file.zip] [--last]: the running server's quick report of a page (prose by
    code), or with --last the newest report the Chair wrote, saved and summarised."""
    import argparse
    import io
    import urllib.request
    import zipfile

    from server.config import load_config
    ap = argparse.ArgumentParser(prog="./stevinctl artifact")
    ap.add_argument("--board", required=True)
    ap.add_argument("--page", required=True)
    ap.add_argument("--out", help="where to write the zip (default: <board>-<page>-report-<when>.zip here)")
    ap.add_argument("--last", action="store_true", help="the newest report the Chair wrote (the Report button's), not a quick one")
    ap.add_argument("--server")
    args = ap.parse_args(argv)
    server = args.server or f"http://127.0.0.1:{load_config()['server']['port']}"
    t = time.time()
    url = f"{server}/api/pages/{args.board}/{args.page}/report.zip"
    if args.last:
        with urllib.request.urlopen(f"{server}/api/pages/{args.board}/{args.page}/reports", timeout=30) as r:
            done = [x for x in json.loads(r.read())["reports"] if x["status"] == "done"]
        if not done:
            print(f"no written report on {args.board}/{args.page}: the Report button's 'Write the report' makes one")
            return 1
        url = f"{server}/api/pages/{args.board}/{args.page}/reports/{done[-1]['id']}/bundle.zip"
    with urllib.request.urlopen(url, timeout=600) as r:
        data = r.read()
    out = Path(args.out or f"{args.board}-{args.page}-report-{time.strftime('%Y%m%d-%H%M%S')}.zip")
    out.write_bytes(data)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        root = z.namelist()[0].split("/", 1)[0]
        manifest = json.loads(z.read(f"{root}/manifest.json"))
    note = manifest.get("compile") or {}
    files = manifest.get("files") or {}
    print(f"{out}: {len(data):,} bytes, {len(files)} files, {time.time() - t:.1f} s")
    print(f"  report.pdf: {'%s pages' % note.get('pages') if 'report.pdf' in files else 'none: ' + str(note.get('why'))}"
          + (f", {len(note.get('errors') or [])} TeX errors" if note.get("errors") else ""))
    print(f"  programs: {sum(1 for f in files if f.startswith('experiments/') and not f.endswith(('.txt', 'run.py')) and '/stevindraw/' not in f)}"
          f" · Lean statements: {sum(1 for f in files if f.startswith('lean/Challenges/'))}"
          f" · proofs: {sum(1 for f in files if f.startswith('lean/Solutions/'))}")
    for e in (note.get("errors") or [])[:5]:
        print("  " + e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
