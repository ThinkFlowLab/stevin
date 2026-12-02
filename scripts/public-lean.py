#!/usr/bin/env python3
"""The Lean readers run over public Lean: Mathlib's own sources (this installation's copy, read in place, nothing
copied), and as a library for runners over other public Lean, kept with the installation's private records.

What it checks, by Lean's outline (agents/lean_read.py, in a store of its own, never the cache every process loads):
- per file: the commands come in order and do not overlap, and what lies between them is whitespace and comments;
  each declaration's spans (`id`, `sig`, `binders`, `type`, `val`, `kw`) lie inside its command; between where the
  outline places the command (`from`) and the declaration's own span (`cmd`) stands nothing but `… in` combinators
  (`open`, `set_option`, `variable`, `include`, `omit`);
- per theorem (a sample per file): the theorem written as a prover's file (`page_lean.page_file`, the file's `open`s
  above it), read by the outline again, and through every reader that takes an outline: `search.theorem_parts`,
  `theorem_opens`, `frozen_header`; `leanfile.normalise` (a refusal with its reason is a result), then `render_part`
  read again and normalised again (the same declarations, word for word); `planner.written_proofs`; the turn's
  composition (`assemble.compose_modules` with a stub above it: every line of the file mapped back to the same line);
- a differential: the text rules kept (`page_lean.chunks`, `page_lean.declared`) against the outline on the same file.

A crash, a span out of place, a round trip that changes a declaration or a line mapped wrong is a failure (exit 1); a
refusal, a theorem that needs its file's own syntax, or a text rule that disagrees with the outline is a finding,
counted and reported. A finding enters the public tests only as a reproduction written by us, never Mathlib's text.

usage: scripts/public-lean.py [--sample N] [--seed S] [--all] [--per-file K] [--slots N] [--mathlib DIR] [--out F]"""

from __future__ import annotations

import argparse
import asyncio
import collections
import hashlib
import importlib.util
import json
import random
import re
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agents import assemble, lean_read, leanfile, page_lean, planner, search  # noqa: E402
from kernel import outline  # noqa: E402

STORE = ROOT / "logs" / "public-lean" / "outline-cache.jsonl"
THEOREMS = ("theorem", "lemma")


def mathlib_dir() -> Path:
    """This installation's Mathlib sources (the kernel's project, `kernel/lean/mathlib-project`)."""
    return (ROOT / "kernel" / "lean" / "mathlib-project").resolve() / ".lake" / "packages" / "mathlib" / "Mathlib"


# ---- text helpers for the checks themselves (a test's own reading, never the product's) -----------------------------

def strip_comments(text: str) -> str:
    """`text` with Lean's comments removed (`--` to the line's end, `/- … -/` nested), strings kept as they are."""
    out, i, depth, n = [], 0, 0, len(text)
    while i < n:
        if depth == 0 and text.startswith('"', i):
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("/-", i):
            depth += 1
            i += 2
        elif depth and text.startswith("-/", i):
            depth -= 1
            i += 2
        elif depth:
            i += 1
        elif text.startswith("--", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def char_of(text: str, pos: list[int]) -> int:
    """The character index of an outline position [line, column] (1-based line, column in characters)."""
    lines = text.splitlines(keepends=True)
    return len("".join(lines[:pos[0] - 1])) + pos[1]


# Lean's `<command> in <command>`: any command before `in` (`open`, `set_option`, `variable`, `include`, `omit`,
# `attribute [local …]`, `unseal`, `universe`, …), scoped to the command after it
_IN_RUN = re.compile(r"^(?:\s*[a-z_]+\b[\s\S]*?\s+in\b)*\s*$")


# ---- per file ---------------------------------------------------------------------------------------------------

def check_file(text: str, cmds: list[dict]) -> list[str]:
    """The span invariants of one file's outline: a list of failures, empty when it holds."""
    bad = []
    data = text.encode()
    prev_end = None
    if any(c.get("error") for c in cmds):
        return []                           # a file Lean did not parse whole: counted by the caller, not checked here
    for c in cmds:
        a, b = char_of(text, c["from"]), char_of(text, c["to"])
        if b < a:
            bad.append(f"line {c['from'][0]}: a command ends before it starts")
        if prev_end is not None:
            if a < prev_end:
                bad.append(f"line {c['from'][0]}: overlaps the command before it")
            elif strip_comments(text[prev_end:a]).strip():
                bad.append(f"line {c['from'][0]}: text between commands: {strip_comments(text[prev_end:a]).strip()[:60]!r}")
        prev_end = max(prev_end or 0, b)
        cmd = c.get("cmd")
        if not cmd or c.get("error"):
            continue
        ca, cb = outline.char_at(text, cmd[0]), outline.char_at(text, cmd[1])
        if not (a <= ca <= cb <= max(b, cb)) or cb > len(text):
            bad.append(f"line {c['from'][0]}: `cmd` outside the command")
            continue
        for k in ("id", "sig", "binders", "type", "val", "body", "kw"):
            s = c.get(k)
            if s and not (cmd[0] <= s[0] <= s[1] <= cmd[1] <= len(data)):
                bad.append(f"line {c['from'][0]} {c.get('name')}: `{k}` outside `cmd`")
        if c.get("type") and c.get("sig") and not (c["sig"][0] <= c["type"][0] <= c["type"][1] <= c["sig"][1]):
            bad.append(f"line {c['from'][0]} {c.get('name')}: `type` outside `sig`")
        if c.get("val") and c.get("keyword") in THEOREMS:
            v = outline.text_of(text, c["val"])
            if not (v.startswith(":=") or v.startswith("|") or v.startswith("where")):
                bad.append(f"line {c['from'][0]} {c.get('name')}: `val` starts {v[:12]!r}")
        if not _IN_RUN.match(strip_comments(text[a:ca])):
            bad.append(f"line {c['from'][0]} {c.get('name')}: before `cmd` stands more than `<command> in`: "
                       f"{strip_comments(text[a:ca]).strip()[:60]!r}")
    return bad


def theorems_of(text: str, cmds: list[dict]) -> list[tuple[dict, list[str]]]:
    """Each theorem with a value, and the plain `open`s in force above it (the file's top-level `open` commands since
    the last `end` that could close them; parse only, a reader's input, not a judgement)."""
    out, opens = [], []
    for c in cmds:
        k = c.get("kind")
        if k == "open":
            opens.append(" ".join(text[char_of(text, c["from"]):char_of(text, c["to"])].split()))
        elif k == "end":
            opens = []                      # a section's `open`s end with it (an over-approximation at a namespace's)
        elif c.get("keyword") in THEOREMS and c.get("val") and c.get("name") and not c.get("error"):
            out.append((c, list(opens)))
    return out


def as_prover_file(text: str, c: dict, opens: list[str]) -> tuple[str, str]:
    """(a prover's file holding the theorem of `c` with the file's `open`s above it, the theorem's name)."""
    body = text[char_of(text, c["from"]):char_of(text, c["to"])]
    return page_lean.page_file([], "\n".join(opens) + ("\n\n" if opens else "") + body), c["name"]


# ---- per theorem, through the product's readers ------------------------------------------------------------------

STUB_STATEMENT = page_lean.page_file([], "theorem zz_public_statement : True := by\n  sorry")
STUB = {"theorem": "zz_public_stub", "lean": page_lean.page_file([], "theorem zz_public_stub : 1 = 1 := by\n  sorry")}


def check_part(synth: str, name: str, cmds: list[dict], again, lemma: dict | None = None
               ) -> tuple[list[str], list[str], str | None]:
    """(failures, findings, refusal) for one theorem written as a prover's file, read by the outline (`cmds`).
    `again(text)` gives the outline of a text the check writes (`render_part`'s), read beforehand; `lemma`: the theorem
    as a planner's lemma (its whole command), with its header read by `planner.read_lemmas`."""
    bad, found = [], []
    if any(c.get("error") for c in cmds):
        return [], ["needs its file's own syntax (the wrapped file does not parse)"], None
    bad += [f"wrapped: {b}" for b in check_file(synth, cmds)]
    # the header and the opens
    try:
        pre, header, rest = search.theorem_parts(synth, name)
        opens = search.theorem_opens(synth, name)
        c = next(x for x in cmds if x.get("name") == name)
        a, ca = char_of(synth, c["from"]), outline.char_at(synth, c["cmd"][0])
        want = re.findall(r"\bopen\s+([\s\S]+?)\s+in\b", strip_comments(synth[a:ca]))
        if [o[len("open "):] for o in opens] != [w.strip() for w in want]:
            bad.append(f"theorem_opens {opens} against {want}")
        if not synth[len(pre):].startswith(header[:-len(" := by")].rstrip()[:40]):
            bad.append("theorem_parts: the header is not where the command starts")
        if search.frozen_header(synth, name) != header:
            bad.append("frozen_header differs from theorem_parts")
    except Exception as e:  # noqa: BLE001
        bad.append(f"theorem_parts/opens crashed: {e!r}"[:200])
    # normalise, render, read again, normalise again
    refusal = None
    try:
        p = leanfile.normalise(synth, cmds, theorem=name)
    except leanfile.Refused as e:
        refusal = re.sub(r"`[^`]*`", "`…`", str(e))[:80]
        p = None
    except Exception as e:  # noqa: BLE001
        bad.append(f"normalise crashed: {e!r}"[:200])
        p = None
    if p is not None:
        try:
            r = leanfile.render_part(p)
            p2 = leanfile.normalise(r, again(r), theorem=name)
            if [(d.name, d.text.strip()) for d in p.decls] != [(d.name, d.text.strip()) for d in p2.decls]:
                bad.append("render → normalise changed the declarations")
        except leanfile.Refused as e:
            bad.append(f"its own rendering refused: {e}"[:200])
        except Exception as e:  # noqa: BLE001
            bad.append(f"render/normalise again crashed: {e!r}"[:200])
    # the planner's kept proofs, the theorem as a lemma of a plan
    try:
        c = next(x for x in cmds if x.get("name") == name)
        if c.get("keyword") in THEOREMS and c.get("kw") and not c.get("holes"):
            k, v = outline.char_at(synth, c["kw"][1]), outline.char_at(synth, c["val"][0])
            if lemma is not None and not lemma.get("source"):
                found.append("read_lemmas: Lean parses the lemma neither as written nor with a value added")
            elif synth[v:].startswith(":=") and lemma is not None:
                # the theorem as a planner's lemma, its header read by Lean (`planner.read_lemmas`, before the check)
                if planner._flat(planner.lemma_source(lemma)) != planner._flat("theorem " + synth[k:v]):
                    bad.append(f"lemma_source: {planner.lemma_source(lemma)[:80]!r} is not the header Lean reads")
                elif not planner.written_proofs([synth], [lemma]):
                    found.append("written_proofs: a complete proof not found")
    except Exception as e:  # noqa: BLE001
        bad.append(f"written_proofs crashed: {e!r}"[:200])
    # the turn's composition, every line mapped back
    try:
        got = assemble.compose_modules(synth, [STUB], STUB_STATEMENT, "PUB", outline=cmds)
        if got is not None:
            file, _, lmap = got
            src = synth.splitlines()
            for i, line in enumerate(file.splitlines()):
                if i < len(lmap) and lmap[i] and src[lmap[i] - 1] != line:
                    bad.append(f"compose_modules: line {i + 1} mapped to {lmap[i]}, another line")
                    break
            # every command of the theorem's own lines is in the composed file
            if src and name.rsplit(".", 1)[-1] not in file:
                bad.append("compose_modules: the theorem left the file")
    except Exception as e:  # noqa: BLE001
        bad.append(f"compose_modules crashed: {e!r}"[:200])
    # a differential: the text rules kept, against the outline
    try:
        lean_names = sorted({x["name"] for x in cmds if x.get("name") and x.get("keyword")})
        chunk_names = sorted({n for n, kw, _ in page_lean.chunks(page_lean.parse(synth)["body"]) if n})
        if chunk_names != lean_names:
            found.append("page_lean.chunks names differ from the outline's")
        declared = sorted(set(page_lean.declared(page_lean.parse(synth)["body"])))
        if declared != lean_names:
            found.append("page_lean.declared differs from the outline's")
    except Exception as e:  # noqa: BLE001
        found.append(f"a text rule crashed: {type(e).__name__}")
    return bad, found, refusal


# ---- the run -----------------------------------------------------------------------------------------------------

def sample(files: list[Path], n: int, seed: int, base: Path) -> list[Path]:
    """About `n` files, stratified by the top directory, each stratum's share proportional and at least one."""
    by = collections.defaultdict(list)
    for f in files:
        by[f.relative_to(base).parts[0]].append(f)
    rnd = random.Random(seed)
    out = []
    for k in sorted(by):
        fs = sorted(by[k])
        take = max(1, round(n * len(fs) / len(files)))
        out += rnd.sample(fs, min(take, len(fs)))
    return sorted(out)


async def read_all(kernel, texts: list[str], slots: int, log, preludes: list[str] = (),
                   each: list[list[str]] | None = None) -> list[list[dict]]:
    """The outline of each text (read after `preludes`, or after its own `each[i]`), `slots` parse-only Lean runs at
    once, kept in this run's own store."""
    pres = each if each is not None else [list(preludes)] * len(texts)
    todo = {}
    lean_read._load()
    for t, p in zip(texts, pres):
        k = lean_read.key(t, p)
        if k not in lean_read.CACHE:
            todo.setdefault(k, (t, p))
    items = list(todo.items())
    gate = asyncio.Semaphore(slots)

    async def one(chunk):
        async with gate:
            try:
                got = await lean_read._batch(kernel, [(t, list(p)) for _, (t, p) in chunk])
            except lean_read.Unread as e:
                log(f"  a batch was not read: {e}"[:200])
                return
            for (k, (t, p)), o in zip(chunk, got):
                lean_read.remember(t, o, p)
    await asyncio.gather(*[one(items[i:i + 20]) for i in range(0, len(items), 20)])
    return [lean_read.CACHE.get(lean_read.key(t, p)) for t, p in zip(texts, pres)]


async def run(files: list[Path], *, per_file: int, slots: int, seed: int, log=print) -> dict:
    glue = importlib.util.spec_from_file_location("glue_replay", ROOT / "scripts" / "glue-replay.py")
    gr = importlib.util.module_from_spec(glue)
    glue.loader.exec_module(gr)
    lean_read.use_store(STORE)
    t0 = time.monotonic()
    runner, kernel = await gr.start_kernel(slots)
    rep: dict = {"files": len(files), "failures": [], "findings": collections.Counter(), "refusals": collections.Counter(),
                 "theorems": 0, "unread": 0, "file_failures": 0}
    try:
        texts = [f.read_text() for f in files]
        outs = await read_all(kernel, texts, slots, log)
        log(f"  outlines: {sum(1 for o in outs if o is not None)} of {len(files)} files read ({time.monotonic() - t0:.0f} s)")
        rnd = random.Random(seed)
        parts = []
        for f, t, o in zip(files, texts, outs):
            if o is None:
                rep["unread"] += 1
                continue
            if any(c.get("error") for c in o):
                rep["findings"]["a file Lean's parser reads with errors on top of Mathlib (its own scoped syntax)"] += 1
            for b in check_file(t, o):
                rep["failures"].append(f"{f.name}: {b}")
                rep["file_failures"] += 1
            ths = theorems_of(t, o)
            for c, opens in rnd.sample(ths, min(per_file, len(ths))):
                synth, name = as_prover_file(t, c, opens)
                parts.append((f, synth, name))
        outs2 = await read_all(kernel, [s for _, s, _ in parts], slots, log)
        # the renderings each check reads again
        renders = []
        for (f, s, name), o in zip(parts, outs2):
            if o is None or any(c.get("error") for c in o):
                continue
            try:
                renders.append(leanfile.render_part(leanfile.normalise(s, o, theorem=name)))
            except Exception:  # noqa: BLE001
                pass
        await read_all(kernel, renders + [STUB_STATEMENT, STUB["lean"]], slots, log)
        # each theorem as a planner's lemma of its own file (the file its prelude, as a plan's statement is): its
        # command from the keyword, a name without dots (a planner's lemma names one declaration of the page)
        lemmas = {}
        for j, ((f, s, name), o) in enumerate(zip(parts, outs2)):
            c = next((x for x in o or [] if x.get("name") == name and x.get("kw") and x.get("cmd")), None)
            if c and "." not in name:
                text = s[outline.char_at(s, c["kw"][0]):outline.char_at(s, c["cmd"][1])]
                lemmas[j] = ({"name": name, "statement": re.sub(r"^\S+", "theorem", text, count=1)}, s)
        # read here in parallel, as `read_lemmas` reads them (each in its file's preamble), so that it finds them read
        tail = " := by\n  sorry"
        wrapped = []
        for j, (x, s) in list(lemmas.items()):
            st = {"lean": s, "theorem": x["name"]}
            try:
                pre, post = planner.preamble_of(st) + "\n", "\n" + planner.trailer_of(st)
            except Exception:  # noqa: BLE001
                del lemmas[j]
                continue
            lt = planner.lemma_text(x)
            wrapped += [pre + lt + post, pre + lt + tail + post]
        await read_all(kernel, wrapped, slots, log)
        for x, s in lemmas.values():
            try:
                await planner.read_lemmas(kernel, {"lean": s, "theorem": x["name"]}, [x])
            except lean_read.Unread as e:
                log(f"  a lemma not read: {e}"[:200])
        lemmas = {k: x for k, (x, _) in lemmas.items()}
        for j, ((f, s, name), o) in enumerate(zip(parts, outs2)):
            if o is None:
                rep["unread"] += 1
                continue
            rep["theorems"] += 1
            try:
                bad, found, refusal = check_part(s, name, o, lambda r: lean_read.cached(r), lemmas.get(j))
            except Exception:  # noqa: BLE001
                bad, found, refusal = [f"the check crashed: {traceback.format_exc(limit=2)[-200:]}"], [], None
            rep["failures"] += [f"{f.name} {name}: {b}" for b in bad]
            for x in found:
                rep["findings"][x] += 1
            if refusal:
                rep["refusals"][refusal] += 1
    finally:
        await runner.cleanup()
    rep["seconds"] = round(time.monotonic() - t0)
    return rep


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", type=int, default=500)
    ap.add_argument("--seed", type=int, default=None, help="default: the day's number, so the sample rotates daily")
    ap.add_argument("--all", action="store_true", help="every file")
    ap.add_argument("--per-file", type=int, default=3, help="theorems checked per file")
    ap.add_argument("--slots", type=int, default=48)
    ap.add_argument("--mathlib", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args()
    base = a.mathlib or mathlib_dir()
    files = sorted(base.rglob("*.lean"))
    if not files:
        print(f"public-lean: no Mathlib sources under {base}", file=sys.stderr)
        return 2
    seed = a.seed if a.seed is not None else int(time.time() // 86400)
    chosen = files if a.all else sample(files, a.sample, seed, base)
    print(f"public-lean: {len(chosen)} of {len(files)} Mathlib files (seed {seed}), {a.per_file} theorems each")
    rep = asyncio.run(run(chosen, per_file=a.per_file, slots=a.slots, seed=seed))
    print(f"  theorems checked: {rep['theorems']}; files unread: {rep['unread']}; span failures in files: {rep['file_failures']}")
    for k, v in rep["refusals"].most_common(12):
        print(f"  refused by normalise: {v}: {k}")
    for k, v in rep["findings"].most_common():
        print(f"  finding: {v}: {k}")
    for f in rep["failures"][:40]:
        print(f"  FAILURE {f}")
    out = a.out or ROOT / "logs" / "public-lean" / f"{time.strftime('%Y-%m-%d-%H%M')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({**rep, "findings": dict(rep["findings"]), "refusals": dict(rep["refusals"]),
                               "seed": seed, "sha": hashlib.sha256("".join(map(str, chosen)).encode()).hexdigest()[:12]},
                              indent=1))
    print(f"  -> {'FAILED' if rep['failures'] else 'passed'}: {len(rep['failures'])} failures ({rep['seconds']} s); {out}")
    return 1 if rep["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
