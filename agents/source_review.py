"""The review of a theorem of a Lean source (R-290), on the simple path; anything else is handed off.

1. **Code decides whether the source is on the simple path**, before any Lean runs on its files: Lean 3 is off it.
   Then the theorem's file and the files of the source it imports, read breadth first: their lines are counted before
   Lean is asked anything about them, and the review leaves the path as soon as they pass `[source_review] max_lines`.
   Which modules a file imports is asked of Lean's header parser (`kernel/imports.py`, R-235), which imports `Lean`
   only, never Mathlib; a module neither in the source nor of Mathlib's family is off the path, as a package's when
   the source's `lake-manifest.json` names packages beyond Mathlib's. A package the manifest names that these files do
   not import (a repository's tool for its own development) does not matter.
2. **The prover assembles one file** in compile turns, given those files and both toolchains, up to `[review]
   max_turns` and `max_dollars`.
3. **The kernel judges it** (invariant 1): it compiles, it declares the theorem, and the theorem's axioms (a `sorry`
   among them) are Lean's.
4. **The Formaliser reads its statement back**, the statement found by Lean's outline of the assembled file, and
   compares it with a paper's theorem when the review was asked with one.
5. **The notice says what was checked**: that a single-file version, edited by the prover, compiles on our Lean, not
   that the source builds as published; the read-back; whether the statement is the source's as written (both read by
   Lean's parser); and the differences between the source's files and the assembled one.

A review sets no mark. Off the path, the notice says why and gives a brief for the mathematician's own coding agent
(section 6.3 of the plan): Stevin sends nothing to it and does not call it.

What runs on the kernel: one header read per breadth-first level (a program that imports `Lean`, seconds), each turn's
file (one Lean run, under the kernel's limits of memory and time like every compile), and one outline at the end. No
repository is built."""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import json
import re
import time

from agents import faults
from agents.bus import new_id
from agents.schemas import extract_lean
from agents.views import output_event
from kernel import imports as lean_imports
from kernel import outline
from kernel.certificate import PERMITTED_AXIOM_SET as PERMITTED

# Mathlib's own Lake packages, and the module roots they and Lean provide: a source that needs only these is on the path
MATHLIB_PACKAGES = frozenset({"mathlib", "batteries", "aesop", "qq", "proofwidgets", "importgraph", "leansearchclient",
                              "plausible", "cli"})
LIBRARY_ROOTS = frozenset({"Mathlib", "Batteries", "Aesop", "Qq", "ProofWidgets", "ImportGraph", "LeanSearchClient",
                           "Plausible", "Lean", "Init", "Std", "Lake"})
HEADER_BATCH = 40                       # texts per header read
MISSING_MODULE = re.compile(r"of module (\S+) does not exist")
DIFF_SHOWN = 120                        # lines of the differences in the notice; all of them are kept as an output


class Off(Exception):
    """Off the simple path: `reason` one of source_reviews.REASONS, `why` the sentence the notice says."""

    def __init__(self, reason: str, why: str):
        super().__init__(why)
        self.reason, self.why = reason, why


# ---- the simple path, decided by code ----

def is_lean3(paths: list[str], toolchain: str | None) -> bool:
    """Lean 3 by its toolchain; without one, by Lean 3's `leanpkg.toml` (a Lean 4 repository may keep an old one)."""
    if toolchain:
        return "lean4" not in toolchain and ("lean:3" in toolchain or toolchain.strip().startswith("3."))
    return "leanpkg.toml" in paths


def nearest(paths: list[str], under: str, name: str) -> str | None:
    """The file `name` in the theorem's directory or the nearest one above it: a repository whose Lean project sits in a
    folder of its own (`lean4/`) keeps its `lean-toolchain` and `lake-manifest.json` there."""
    have, parts = set(paths), under.split("/")[:-1]
    for i in range(len(parts), -1, -1):
        p = "/".join(parts[:i] + [name])
        if p in have:
            return p
    return None


def foreign_packages(manifest: str | None) -> list[str]:
    """The packages a `lake-manifest.json` names beyond Mathlib's own; a manifest that is not JSON names none (the
    imports then decide)."""
    if not manifest:
        return []
    try:
        d = json.loads(manifest)
    except ValueError:
        return []
    pk = d.get("packages") if isinstance(d, dict) else None
    names = [str(p.get("name")) for p in pk if isinstance(p, dict) and p.get("name")] if isinstance(pk, list) else []
    return [n for n in names if n.lower() not in MATHLIB_PACKAGES]


def module_index(paths: list[str]) -> tuple[dict[str, str], dict[str, list[str]]]:
    """(the module each .lean file is as its path says, {every shorter suffix of that: the files it may be}): a
    repository whose Lean sits under a directory of its own (`src/`) imports `Foo.Bar` for `src/Foo/Bar.lean`."""
    full: dict[str, str] = {}
    suffix: dict[str, list[str]] = {}
    for p in paths:
        if not p.endswith(".lean"):
            continue
        parts = p[:-5].split("/")
        full[".".join(parts)] = p
        for i in range(1, len(parts)):
            suffix.setdefault(".".join(parts[i:]), []).append(p)
    return full, suffix


def resolve_module(mod: str, full: dict[str, str], suffix: dict[str, list[str]]) -> str | None:
    """The source's file for a module, "" for a module of Mathlib's family or Lean's, None for neither."""
    if mod in full:
        return full[mod]
    if mod.split(".")[0] in LIBRARY_ROOTS:
        return ""
    hits = suffix.get(mod) or []
    return hits[0] if len(hits) == 1 else None


def lines_of(text: str) -> int:
    return text.count("\n") + (0 if text.endswith("\n") or not text else 1)


async def headers(kernel, texts: list[str]) -> list[dict]:
    """Lean's reading of each text's header, in batches; a text Lean gave no answer for is off the path."""
    out: list[dict] = []
    for i in range(0, len(texts), HEADER_BATCH):
        part = texts[i:i + HEADER_BATCH]
        c = await kernel.compile(lean_imports.program(part), [], timeout_s=180)
        if c.get("infra"):
            raise Off("kernel", f"the kernel could not read the files' imports ({c.get('infra')})")
        got = lean_imports.parse(c.get("messages") or [])
        for j in range(len(part)):
            if j not in got:
                raise Off("file", "Lean gave no reading of one of the files' headers")
            out.append(got[j])
    return out


async def closure(kernel, read, start: str, paths: list[str], cap: int, *, single: bool,
                  packages: list[str] = ()) -> tuple[list[str], int]:
    """The theorem's file and the source's files it imports, the first one last (each file after what it imports, as
    one file would hold them), and their lines; raises Off. `read(path)` is a file's text or None. `single`: the
    source is one file, so an import of its repository was not fetched. `packages`: those the source's manifest names
    beyond Mathlib's, one of which an unknown module is then likely of."""
    full, suffix = module_index(paths)
    seen, order, lines = {start}, [start], 0
    level = [start]
    while level:
        texts = []
        for p in level:
            t = await read(p)
            if t is None:
                raise Off("file", f"{p} is not a text file of the source")
            texts.append(t)
            lines += lines_of(t)
        if lines > cap:
            raise Off("lines", f"the theorem's file and the files of the source it imports are over {cap} lines "
                               f"({lines} in the {len(order)} read so far), the most one review assembles")
        nxt = []
        for p, h in zip(level, await headers(kernel, texts)):
            if h.get("error"):
                raise Off("file", f"Lean could not read the header of {p}")
            for m in h["imports"]:
                q = resolve_module(m, full, suffix)
                if q is None and packages:
                    raise Off("package", f"{p} imports {m}, which is neither in the source nor Mathlib's: it is likely of a "
                              f"package the source depends on ({', '.join(packages[:5])})")
                if q is None:
                    raise Off("import", f"{p} imports {m}, which is neither in the source nor Mathlib's"
                              + ("; it is a module of the repository the file comes from, so fetching the whole repository "
                                 "may bring it" if single else ""))
                if q and q not in seen:
                    seen.add(q)
                    order.append(q)
                    nxt.append(q)
        level = nxt
    return list(reversed(order)), lines


# ---- the assembly ----

def assembly_input(theorem: str, files: list[tuple[str, str]], theirs: str | None, ours: str, mathlib: str | None) -> str:
    parts = [f"The theorem: `{theorem}`, in {files[-1][0]}.",
             f"The source's toolchain: {theirs or 'not given (no lean-toolchain file)'}. Ours: {ours}"
             + (f", with Mathlib at commit {mathlib}" if mathlib else "") + ".",
             "Its file, and the files of the source it imports (each after what it imports):"]
    parts += [f"--- {p} ---\n```lean\n{t.rstrip()}\n```" for p, t in files]
    return "\n\n".join(parts)


def theorem_in(own: dict, theorem: str) -> tuple[str, dict] | None:
    """The kernel's own declaration that is the theorem: its full name, or one that ends in `.<theorem>`, or whose last
    part is the theorem's last part when that is the only one."""
    if theorem in own:
        return theorem, own[theorem]
    tail = [(k, v) for k, v in own.items() if k.endswith("." + theorem) or theorem.endswith("." + k)]
    if len(tail) == 1:
        return tail[0]
    last = theorem.rsplit(".", 1)[-1]
    hits = [(k, v) for k, v in own.items() if k.rsplit(".", 1)[-1] == last]
    return hits[0] if len(hits) == 1 else None


async def assemble(llm, kernel, theorem: str, files: list[tuple[str, str]], *, theirs: str | None, ours: str, mathlib: str | None,
                   max_turns: int, max_dollars: float, timeout_s: float, log=print) -> dict:
    """{file, turns, cost, decl (full name), axioms, sorry} once the kernel compiled a file that declares the theorem;
    raises Off("ceiling") when the turns or dollars run out first. A file that compiled resting on `sorry` is asked
    once to do without it where the source does; if the turns run out after that, the file that compiled is the
    answer, and the notice says the kernel checked the statement, not the proof. An import of a module our Mathlib
    does not have (the kernel's `olean`, a run's own failure for the files it builds) is the file's error here."""
    from agents.prompts import REVIEW_ASSEMBLE
    from agents.search import format_errors
    msgs = [{"role": "system", "content": REVIEW_ASSEMBLE.format(theorem=theorem)},
            {"role": "user", "content": assembly_input(theorem, files, theirs, ours, mathlib)}]
    cost, last, pushed_sorry, best = 0.0, "", False, None
    for turn in range(1, max_turns + 1):
        r = await llm.chat(msgs, tag="review.assemble", cache=False)
        cost += float(r.get("cost") or 0)
        content = r.get("content") or ""
        if not content.strip():
            raise Off("model", f"the prover gave no answer ({r.get('error') or 'empty'})")
        msgs.append({"role": "assistant", "content": content})
        lean = extract_lean(content)
        c = await kernel.compile(lean, [], timeout_s=timeout_s, own=True)
        if c.get("infra") and c["infra"] != "olean":
            raise Off("kernel", f"the kernel could not compile the assembled file ({c.get('infra')}): no verdict on it")
        errors = [m for m in c.get("messages") or [] if m.get("severity") == "error"]
        if c.get("infra") == "olean":
            gone = sorted(set(MISSING_MODULE.findall(" ".join(str(m.get("text")) for m in errors))))
            errors = [{"line": 1, "col": 0, "text": f"our Mathlib has no module {', '.join(gone) or 'of that name'}: import Mathlib "
                                                    "(or the module's name in our version) instead"}]
        found = theorem_in(c.get("own") or {}, theorem) if not errors else None
        log(f"review: turn {turn}: {len(errors)} errors" + (f", {found[0]} declared" if found else "") + f", ${cost:.4f}")
        if found:
            axioms = sorted(found[1].get("axioms") or [])
            sorry = "sorryAx" in axioms
            best = {"file": lean, "turns": turn, "decl": found[0], "axioms": axioms, "sorry": sorry}
            if sorry and not pushed_sorry and turn < max_turns and cost < max_dollars:
                pushed_sorry = True
                msgs.append({"role": "user", "content": "It compiles, but the theorem rests on `sorry`. Where the source's proof "
                             "has no `sorry`, prove it as the source does; where the source itself has `sorry`, keep it. If it "
                             "already is so, send the same file again."})
                last = lean
                continue
            return {"file": lean, "turns": turn, "cost": round(cost, 5), "decl": found[0], "axioms": axioms, "sorry": sorry}
        if not errors and lean == last:
            return {"file": lean, "turns": turn, "cost": round(cost, 5), "decl": None, "axioms": [], "sorry": False}
        last = lean
        if cost >= max_dollars:
            break
        said = format_errors(errors) if errors else (
            f"The file compiles but declares no theorem `{theorem}`: keep the source's name for it, in its namespace.")
        msgs.append({"role": "user", "content": said})
    if best:
        return {**best, "turns": turn, "cost": round(cost, 5)}
    raise Off("ceiling", f"the prover did not assemble a file that compiles in {turn} turns ({cost:.2f} USD), the most a review takes")


# ---- what Lean's parser reads of the statement ----

async def statements(kernel, texts: list[str], theorem: str) -> list[str | None]:
    """The theorem's statement in each text, binders and type, as Lean's outline reads it; None where the parser does not
    find one declaration of that name (a repository's own command, such as compfiles' `problem`, is no declaration)."""
    c = await kernel.compile(outline.program(texts), [], timeout_s=300)
    got = outline.parse(c.get("messages") or [])
    last = theorem.rsplit(".", 1)[-1]
    out: list[str | None] = []
    for i, t in enumerate(texts):
        cmds = [x for x in got.get(i) or [] if x.get("keyword") in ("theorem", "lemma", "example", "definition", "abbrev")]
        hits = [x for x in cmds if x.get("name") == theorem or x.get("name") == last or theorem.endswith("." + str(x.get("name")))]
        out.append(outline.text_of(t, hits[0].get("sig")) if len(hits) == 1 and hits[0].get("sig") else None)
    return out


def same(a: str | None, b: str | None) -> bool | None:
    return None if a is None or b is None else " ".join(a.split()) == " ".join(b.split())


def differences(files: list[tuple[str, str]], assembled: str) -> str:
    joined = "".join(f"-- {p}\n{t if t.endswith(chr(10)) else t + chr(10)}" for p, t in files)
    return "".join(difflib.unified_diff(joined.splitlines(keepends=True), assembled.splitlines(keepends=True),
                                        fromfile="the source's files, joined", tofile="the assembled file", n=2))


# ---- the brief for a coding agent ----

def brief(src: dict, review: dict, why: str, toolchain: str | None, ours: str, board: str, page: str) -> str:
    at = f" at commit {src['commit']}" if src.get("commit") else ""
    return "\n".join([
        "Review a theorem of a Lean source and bring back one Lean file that compiles on Stevin's kernel.",
        f"Source: {src.get('url')}{at}",
        f"File: {review['path']}",
        f"Theorem: {review['theorem']}",
        f"The source's toolchain: {toolchain or 'not given'}; Stevin's kernel: {ours}",
        f"Why Stevin hands it over: {why}",
        "Bring back: one file that imports only Mathlib, states the theorem as the source does, and proves it as the source "
        "does; check it with stevin-mcp's lean_compile and write it on the page "
        f"(board {board}, page {page}) as a note, saying what you changed from the source and why.",
    ])


HANDOFF = ("I cannot review `{theorem}` of {ref} here: {why}.\n\n"
           "Your own coding agent can, on this computer (Claude Code, Codex or OpenCode, for instance): turn on MCP in the "
           "Services tab, give the agent `stevin-mcp`'s address and token (Settings, or `./stevinctl mcp url` and "
           "`./stevinctl mcp token`), and give it the brief below. Stevin sends it nothing; the file it brings back is "
           "judged by our kernel.")


# ---- the job ----

class Review:
    def __init__(self, ctx: dict, review: dict, limits: dict):
        self.ctx, self.review, self.limits = ctx, review, limits
        self.bus, self.log, self.kernel = ctx["bus"], ctx["log"], ctx["kernel"]
        self.base = f"{self.bus.http}/api/pages/{self.bus.board}/{self.bus.page}/sources/{review['sourceId']}"
        self.texts: dict[str, str | None] = {}

    async def state(self, **fields) -> None:
        await self.bus.append({"type": "reviewState", "id": new_id("rs"), "reviewId": self.review["id"], "author": "formaliser",
                               "t0": int(time.time() * 1000), **fields})

    async def notice(self, text: str, **extra) -> None:
        await self.bus.append({"type": "chair", "id": f"notice-review-{self.review['id']}", "author": "chair", "role": "notice",
                               "reviewId": self.review["id"], "text": text, **extra})

    async def files(self) -> tuple[dict, list[str]]:
        async with self.bus.session.get(self.base + "/files") as r:
            d = await r.json()
            if r.status != 200:
                raise Off("file", d.get("error") or f"the source's files could not be listed ({r.status})")
        return d.get("source") or {}, [f["path"] for f in d.get("files") or []]

    async def read(self, path: str) -> str | None:
        if path not in self.texts:
            async with self.bus.session.get(self.base + "/file", params={"path": path}) as r:
                d = await r.json()
            self.texts[path] = d.get("text") if r.status == 200 else None
        return self.texts[path]

    async def ours(self) -> tuple[str, str | None]:
        try:
            info = await self.kernel.info()
        except Exception:  # noqa: BLE001
            info = {}
        return str(info.get("toolchain") or "the kernel's Lean"), (str(info["mathlib_rev"])[:12] if info.get("mathlib_rev") else None)

    async def run(self) -> str:
        rv, lim = self.review, self.limits
        await self.state(state="running")
        src, paths = await self.files()
        ours, mathlib = await self.ours()
        toolchain = None
        if at := nearest(paths, rv["path"], "lean-toolchain"):
            toolchain = (await self.read(at) or "").strip() or None
        try:
            if rv["path"] not in paths:
                raise Off("file", f"the source has no file {rv['path']}")
            if is_lean3([p.rsplit("/", 1)[-1] for p in paths], toolchain):
                raise Off("lean3", "it is Lean 3, which our kernel does not run")
            manifest = await self.read(at) if (at := nearest(paths, rv["path"], "lake-manifest.json")) else None
            order, lines = await closure(self.kernel, self.read, rv["path"], paths, int(lim.get("max_lines", 3000)),
                                         single=src.get("kind") == "file", packages=foreign_packages(manifest))
            files = [(p, self.texts[p] or "") for p in order]
            got = await assemble(self.ctx["llm_for"]("prover"), self.kernel, rv["theorem"], files, theirs=toolchain, ours=ours,
                                 mathlib=mathlib, max_turns=int(lim.get("max_turns", 8)), max_dollars=float(lim.get("max_dollars", 0.5)),
                                 timeout_s=float(lim.get("compile_timeout_s", 600)), log=self.log)
            if not got.get("decl"):
                raise Off("ceiling", f"the prover's file compiles but does not declare `{rv['theorem']}`")
        except Off as off:
            await self.state(state="handoff", reason=off.reason, error=off.why[:1200], **({"toolchain": toolchain[:200]} if toolchain else {}), ours=ours[:200])
            text = HANDOFF.format(theorem=rv["theorem"], ref=src.get("ref") or "the source", why=off.why)
            await self.notice(text, handoff=brief(src, rv, off.why, toolchain, ours, self.bus.board, self.bus.page))
            return f"handed off: {off.reason}"
        return await self.report(src, files, lines, got, toolchain, ours)

    async def report(self, src: dict, files: list[tuple[str, str]], lines: int, got: dict, toolchain: str | None, ours: str) -> str:
        rv = self.review
        theirs_st, ours_st = await statements(self.kernel, [files[-1][1], got["file"]], rv["theorem"])
        alike = same(theirs_st, ours_st)
        statement = ours_st or got["file"]
        from agents import formaliser
        llm = self.ctx["llm_for"]("formaliser")
        read_back = await formaliser.readback(llm, statement)
        verdict = None
        if rv.get("against"):
            cmp = await formaliser.compare(llm, f"```lean\n{statement.strip()}\n```", rv["against"], readback_text=read_back)
            verdict = cmp.get("verdict")
            cmp_line = f"\n\nCompared with the statement asked about: {verdict}. {cmp.get('why') or ''}".rstrip()
        else:
            cmp_line = ""
        diff = differences(files, got["file"])
        own = differences(files[-1:], got["file"])         # the theorem's own file: what the notice shows first
        kept_file = output_event(got["file"], "proof", tool="review", args=f"{rv['theorem']} assembled")
        kept_diff = output_event(diff or "(no differences)", "other", tool="review", args=f"{rv['theorem']} differences")
        for ev in (kept_file, kept_diff):
            await self.bus.append({**ev, "author": "formaliser"})
        extra = sorted(set(got["axioms"]) - PERMITTED - {"sorryAx"})
        shown = own.splitlines()[:DIFF_SHOWN]
        more = f"\n… {len(own.splitlines()) - DIFF_SHOWN} more lines" if len(own.splitlines()) > DIFF_SHOWN else ""
        text = "\n".join([
            f"Review of `{rv['theorem']}` ({src.get('ref')}, {rv['path']}"
            + (f", at commit {str(src['commit'])[:10]}" if src.get("commit") else "") + ")",
            "",
            f"A single-file version, edited by the prover in {got['turns']} turn{'s' if got['turns'] != 1 else ''} ({got['cost']:.2f} USD) "
            f"from {len(files)} file{'s' if len(files) != 1 else ''} of {lines} lines, compiles on our Lean ({ours}); the source names "
            f"{toolchain or 'no toolchain'}. Whether the source builds as published was not tested.",
            "",
            ("The theorem rests on `sorry`, so the kernel checked its statement, not its proof: the differences show where."
             if got["sorry"] else "The theorem has no `sorry`.")
            + f" Its axioms: {', '.join(got['axioms']) or 'none'}" + (f" (beyond Lean's usual three: {', '.join(extra)})" if extra else "") + ".",
            {True: "Its statement is the source's as written (both read by Lean's parser).",
             False: "Its statement differs from the source's as written: see the differences below.",
             None: "Whether its statement is the source's as written could not be read by Lean's parser (the source states it "
                   "with a command of its own): see the differences below."}[alike],
            "",
            f"Read back: {read_back}" + cmp_line,
            "",
            f"The assembled file is kept as {kept_file['id']}, and its differences from all {len(files)} of the source's files "
            f"as {kept_diff['id']}. Its differences from the theorem's own file, {rv['path']}:",
            "```diff\n" + ("\n".join(shown) or "(no differences)") + more + "\n```",
        ])
        await self.state(state="checked", files=len(files), lines=lines, turns=got["turns"], cost=got["cost"], compiled=True,
                         sorry=got["sorry"], axioms=got["axioms"][:50], **({"sameStatement": alike} if alike is not None else {}),
                         **({"verdict": verdict[:200]} if verdict else {}), **({"toolchain": toolchain[:200]} if toolchain else {}), ours=ours[:200])
        await self.notice(text[:60000])
        return "checked" + (" (rests on sorry)" if got["sorry"] else "")


async def run(ctx: dict, review: dict, limits: dict) -> str:
    """The job: its status, whichever way it ended; a failure of the workspace's own ends the review failed, with why."""
    failed = faults.collect()
    job = Review(ctx, review, limits)
    t0, status = time.monotonic(), "failed"
    try:
        status = await job.run()
    except asyncio.CancelledError:
        status = "cancelled"
        with contextlib.suppress(Exception):
            await asyncio.shield(job.state(state="failed", reason="stopped", error="stopped before it ended"))
        raise
    except Exception as e:  # noqa: BLE001
        faults.fault(f"Formaliser (reviewing {review.get('theorem')})", f"{type(e).__name__}: {e}")
        why = faults.summary(failed) or f"{type(e).__name__}: {e}"
        try:
            await job.state(state="failed", reason="model" if "llm" in why.lower() or "model" in why.lower() else "kernel", error=why[:1200])
            await job.notice(f"The review of `{review.get('theorem')}` failed: {why[:600]}. Ask the Chair again to retry.")
        except Exception as e2:  # noqa: BLE001
            ctx["log"](f"review {review['id']}: closing it failed: {type(e2).__name__}: {e2}")
    ctx["log"](f"review {review.get('ref')} {review.get('theorem')}: {status} · {time.monotonic() - t0:.1f} s")
    return status
