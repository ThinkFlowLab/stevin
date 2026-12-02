#!/usr/bin/env python3
"""The glue replay suite: every recorded part and assembly done again with
today's glue, and judged by Lean. Run regularly, on the worker: after any change to the glue, and in `check.sh all --here`.

  uv run python scripts/glue-replay.py [--slots 48] [--budget 1.00] [--shapes 30] [--recertify 30] [--seed N]
                                       [--no-model] [--json FILE] [--dry-run]

What it does, with no model and no API tokens unless --budget > 0:
  1. reads every proof file on record in place (agents/glue_corpus.py: this account and the nightly copies), and makes
     each a Part by Lean's parse (kernel/outline.py) in batches;
  2. oracle 1, by code: every assembly done again from its Parts makes a well-formed file (one namespace, each theorem
     once, the signed definitions word for word, no part's theorem lost);
  3. oracle 2, Lean: every accepted certificate's file, normalised and written again by `render`, compiles with the
     permitted axioms and declares its theorem in the page's namespace;
  3a. oracle A, Lean: every closed step's acceptance done again with what it was given live (the prover's
     file, the plan's toolkit, the proved rows Lean says it uses) makes a Part, or is refused with a reason; never kept
     as text for a check of code's own (tests/fixtures/glue/found/);
  4. oracle 3, Lean: every assembly done again compiles and passes the postcondition of step 1 (agents/well_formed.py);
     oracle N beside it: the same assembly as one file with a namespace per part (R-252) compiles, every step at Page
     with its accepted hash, no part's helper there;
     a rotating sample of the assemblies (--certify) is certified again as the driver would certify it (the file with a
     namespace per part, or the joined file where the writer refuses) and must be accepted, and so is a sample of the
     accepted certificates (--recertify, rotating with --seed);
  5. oracle 4: an assembly refused then for the glue (its check found no theorem) must be accepted now;
  6. oracle 5: where an assembly accepted then fails now, the recorded file and the new one are compared and the first
     declaration that differs is named;
  7. fresh shapes, at most --budget dollars (default $1): a cheap model rewrites real accepted files of this account in
     the shapes a prover writes; each variant that compiles goes through acceptance, a Part and `render`, and must still
     compile with its theorem in place, or be refused with a reason. A variant that finds a bug is written to
     tests/fixtures/glue/found/.

Lean runs go to a kernel of the script's own, in this process and in a Lean project of its own (.glue-lean, emptied
at the end: no other user's statement stays copied), with --slots runs at once (default 48: the worker has 64
cores and 247 GB), each also taking a token of the machine's shared pool, so the live accounts keep
the rest. --slots is lowered to what the free memory holds (3 GB a run). Results are cached in
logs/glue-replay-cache.jsonl by (the file's hash, the toolchain, the glue's code): a run with the glue unchanged takes a
minute or two. Exit 0: every oracle holds; 1: a failure, listed. --dry-run lists the cases and runs no Lean."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agents import assemble, glue_corpus, lean_uses, leanfile, page_lean, well_formed  # noqa: E402
from kernel import leanid, outline  # noqa: E402

CACHE = ROOT / "logs" / "glue-replay-cache.jsonl"
FOUND = ROOT / "tests" / "fixtures" / "glue" / "found"
GB_PER_RUN = 3.0
PERMITTED = {"propext", "Classical.choice", "Quot.sound"}


class Infra(Exception):
    """A compile the kernel failed on its own, twice (kernel/certificate.CompileResult.infra): no verdict on the file."""


def glue_hash() -> str:
    h = hashlib.sha256()
    for f in ("agents/leanfile.py", "agents/assemble.py", "agents/page_lean.py", "agents/well_formed.py", "kernel/decls.py",
              "kernel/outline.py", "kernel/lean/lean-toolchain"):
        h.update((ROOT / f).read_bytes())
    # and the Mathlib the kernel links to: the toolchain alone lets a run made with a stale link to an earlier Mathlib
    # stand for the next one
    try:
        h.update(((ROOT / "kernel" / "lean" / "mathlib-project").resolve() / "lake-manifest.json").read_bytes())
    except OSError:
        pass
    return h.hexdigest()[:16]


def free_gb() -> float:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) / 1024 / 1024
    return 0.0


class Cache:
    def __init__(self, tag: str):
        self.tag, self.got = tag, {}
        try:
            for line in CACHE.read_text().splitlines():
                d = json.loads(line)
                if d.get("tag") == tag:
                    self.got[d["key"]] = d["result"]
        except (OSError, ValueError):
            pass

    def get(self, key: str):
        return self.got.get(key)

    def put(self, key: str, result) -> None:
        self.got[key] = result
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        with CACHE.open("a") as f:
            f.write(json.dumps({"tag": self.tag, "key": key, "result": result}) + "\n")


PROJECT = ROOT / ".glue-lean"     # outside .run/, which the storage budget counts: a test run must not hold the agents


def project() -> Path:
    """A Lean project of the run's own beside the kernel's (same toolchain, same shared Mathlib by its link): a challenge
    and a solution written here can never be the live kernel's, which certifies `Solutions/<name>.lean` under a lock of
    its own process; and the other users' statements copied here are deleted when the run ends (`clean`)."""
    src = ROOT / "kernel" / "lean"
    PROJECT.mkdir(parents=True, exist_ok=True)
    for f in ("lakefile.toml", "lake-manifest.json", "lean-toolchain"):
        (PROJECT / f).write_bytes((src / f).read_bytes())
    link = PROJECT / "mathlib-project"
    want = (src / "mathlib-project").resolve()
    if link.is_symlink() and link.resolve() != want:     # the kernel moved to another Mathlib
        link.unlink()
    if not link.exists():
        link.symlink_to(want)
    for d in ("Challenges", "Solutions", "Scratch"):
        (PROJECT / d).mkdir(exist_ok=True)
    return PROJECT


def clean() -> None:
    import shutil
    for d in ("Challenges", "Solutions", "Scratch", ".certify", ".lake/build"):
        shutil.rmtree(PROJECT / d, ignore_errors=True)


async def start_kernel(slots: int):
    """A kernel service of this run's own, on a free port, in its own Lean project: the agents' client speaks to it as
    to any kernel."""
    from aiohttp import web
    from agents.kernel_client import KernelClient
    from kernel.service import load_config, make_app
    from server import bearer
    cfg = {**load_config(), "slots": slots}
    app = make_app(cfg, project())
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    return runner, KernelClient(f"http://127.0.0.1:{port}", timeout_s=3600, headers=bearer.headers(cfg))


def first_difference(a: str, b: str) -> str:
    da = {n: t for n, _, t in page_lean.chunks(a) if n}
    db = {n: t for n, _, t in page_lean.chunks(b) if n}
    for n in list(da) + [n for n in db if n not in da]:
        if page_lean.normal(da.get(n, "")) != page_lean.normal(db.get(n, "")):
            return n
    return "(the order or the scope)"


async def run(slots: int = 48, budget: float = 1.0, shapes: int = 30, recertify: int = 3, seed: int | None = None,
              dry: bool = False, log=lambda *a: print(*a, flush=True), certify: int = 4) -> dict:
    t0 = time.monotonic()
    seed = int(time.time() // 86400) if seed is None else seed
    room = int(free_gb() // GB_PER_RUN)
    if room < slots:
        log(f"glue replay: {slots} Lean runs at once asked, room for {room} in the free memory: {max(1, room)}")
        slots = max(1, room)
    cases = [c for c in glue_corpus.corpus() if leanid.namespaced(c.text) or (c.last and leanid.namespaced(c.last))]
    parts = [c for c in cases if c.kind == "part"]
    asms = [c for c in cases if c.kind == "assembly"]
    report: dict = {"slots": slots, "seed": seed, "parts": len({c.sha for c in parts}), "assemblies": len(asms),
                    "failures": [], "findings": [], "counts": {}, "spent": 0.0}
    if dry:
        report["dry"] = True
        return report

    def fail(oracle: str, what: str, where: str) -> None:
        report["failures"].append({"oracle": oracle, "what": what[:400], "where": where})

    def count(k: str, n: int = 1) -> None:
        report["counts"][k] = report["counts"].get(k, 0) + n

    cache = Cache(glue_hash())
    runner, kernel = await start_kernel(slots)
    try:
        # 1. every text a Part, by Lean's parse
        items, seen = [], set()

        def add(text: str, theorem: str, statement: str, pre: list[str]) -> None:
            if text and leanid.namespaced(text) and leanfile.sha(text) not in seen:
                seen.add(leanfile.sha(text))
                items.append(well_formed.item(text, theorem, statement, preludes=pre))
        for c in parts:
            add(c.text, c.theorem, c.statement, c.preludes)
        for c in [*parts, *asms]:
            for t in c.preludes:                # the claim's toolkits: a node's file uses their theorems
                add(t, "", "", [x for x in c.preludes if x != t])
        for c in asms:
            for t in c.parts:
                add(t, "", "", c.preludes)
            add(c.last, c.theorem, c.statement, c.preludes)
        g = min(slots, max(1, len(items) // 20))
        groups = [items[i::g] for i in range(g)]
        await asyncio.gather(*[well_formed.read_parts(kernel, g, log=lambda *a: None, batch=40) for g in groups])
        count("files read as parts", sum(1 for it in items if leanfile.known(it["text"])))
        for it in items:
            why = well_formed.UNREAD.get(leanfile.sha(it["text"]))
            if why:
                report["findings"].append({"what": f"not a part: {why}", "theorem": it["theorem"]})
        count("files not read as parts", len(report["findings"]))
        log(f"glue replay: {len(items)} files read by Lean in {time.monotonic() - t0:.0f}s")

        sem = asyncio.Semaphore(slots)

        async def compiled(text: str, names: list[str]) -> dict:
            key = f"compile:{leanfile.sha(text)}:{','.join(names)}"
            if (hit := cache.get(key)) is not None:
                return hit
            c = await run_once_more(lambda: kernel.compile(text, names, timeout_s=assemble.wall_s(text), inspect=True))
            out = {"errors": [m for m in c.get("messages") or [] if m.get("severity") == "error"][:3], "axioms": c.get("axioms") or {},
                   "inspect": {k: {"typeHash": v.get("typeHash"), "uses": v.get("uses") or []} for k, v in (c.get("inspect") or {}).items()}}
            if c.get("infra"):                  # the run's own failure is no verdict: never cached, said as the kernel's
                raise Infra(f"the kernel failed on its own ({c['infra']}): {str((c.get('messages') or [{}])[0].get('text'))[:200]}")
            cache.put(key, out)
            return out

        async def guarded(job, c) -> None:
            """An oracle on one case; the kernel's own failure, twice, is reported as such and not as the glue's."""
            try:
                await job
            except Infra as e:
                d = c if isinstance(c, dict) else vars(c)
                where = f"{d.get('page')} seq {d.get('seq')}"
                fail("infra", str(e), where)

        async def run_once_more(go):
            """A compile, run again once when it failed on its own (kernel/certificate.CompileResult.infra)."""
            async with sem:
                c = await go()
            if c.get("infra") in well_formed.RUN_FAILURES:
                count("compiles run again: the kernel's own failure")
                async with sem:
                    c = await go()
            return c

        async def certified(name: str, text: str, theorem: str, challenge: str) -> bool:
            # a challenge's name is unique within an account, not across them: the replay's own name per statement
            name = f"{name}G{leanfile.sha(challenge)[:10].upper()}"
            key = f"certify:{leanfile.sha(text)}:{name}"
            if (hit := cache.get(key)) is not None:
                return hit
            async with sem:
                c = await kernel.certify(name, text, [theorem], challenge=challenge, timeout_s=assemble.wall_s(text))
            ok = bool(c.get("accepted"))
            cache.put(key, ok)
            return ok

        async def as_recorded(text: str, theorem: str, stubs: list[dict] = (), statement: str = "") -> bool:
            """Whether a recorded file compiles on today's Lean as it was recorded, with its stubs as modules where it had
            any. One that does not is set aside, not failed (no backward compatibility, every test on the
            kernel's Lean): nothing the glue does now can make it compile. Cached as any compile."""
            if stubs and statement:
                await assemble.read_for(kernel, text, list(stubs), statement)
            mods = assemble.compose_modules(text, list(stubs), statement, "R" + leanfile.sha(text)[:12].upper()) if stubs and statement else None
            if mods is None:
                return not (await compiled(text, [theorem]))["errors"]
            key = f"recorded:{leanfile.sha(text + ''.join(sorted(mods[1].values())))}:{theorem}"
            if (hit := cache.get(key)) is not None:
                return hit
            c = await run_once_more(lambda: kernel.compile(mods[0], [theorem], timeout_s=assemble.wall_s(mods[0]), modules=mods[1],
                                                           key="r" + leanfile.sha(text)[:20]))
            if c.get("infra"):
                raise Infra(f"the kernel failed on its own ({c['infra']}): {str((c.get('messages') or [{}])[0].get('text'))[:200]}")
            ok = not [m for m in c.get("messages") or [] if m.get("severity") == "error"]
            cache.put(key, ok)
            return ok

        def set_aside(what: str, where: str) -> None:
            count("set aside: does not compile on today's Lean as recorded")
            report["findings"].append({"what": f"set aside, as recorded it does not compile on today's Lean: {what}"[:300], "theorem": where})

        def judged(c: dict, theorem: str, steps: dict[str, str] | None = None) -> str | None:
            if c["errors"]:
                e = c["errors"][0]
                return f"does not compile: line {e.get('line')}: {str(e.get('text'))[:200]}"
            # the steps with the hashes they were accepted with, as the driver's assembly compares them
            bad = assemble.postcondition(c["inspect"], {theorem: None, **(steps or {})}) if theorem else None
            if bad:
                return bad
            ax = set(c["axioms"].get(theorem, [])) if theorem else set()
            return f"axioms {sorted(ax)}" if ax - PERMITTED else None

        # 2. oracle 2: accepted certificates' files, normalised and written again
        certs = {}
        for c in parts:
            if c.what == "certificate" and c.theorem and leanfile.known(c.text) and c.sha not in certs:
                certs[c.sha] = c

        async def oracle2(c) -> None:
            text = leanfile.render_part(leanfile.known(c.text))
            why = judged(await compiled(text, [c.theorem]), c.theorem)
            count("certificates written again")
            if why and not await as_recorded(c.text, c.theorem):
                set_aside(why, f"{c.page} seq {c.seq} ({c.what})")
            elif why:
                fail("2", why, f"{c.page} seq {c.seq} ({c.what})")
        await asyncio.gather(*[guarded(oracle2(c), c) for c in certs.values()])
        log(f"glue replay: oracle 2 on {len(certs)} certificates, {time.monotonic() - t0:.0f}s")

        # oracle A: every closed step's acceptance done again with what it was given live must make a Part,
        # or say why; a step whose file does not compile on today's Lean as recorded is set aside
        accs = [a for name, f in glue_corpus.pages().items() for a in glue_corpus.acceptances(name, glue_corpus.events_of(f))
                if leanid.namespaced(a["file"])]
        sem_a = asyncio.Semaphore(slots)            # its own: `as_recorded` takes `sem`

        async def oracleA(a) -> None:
            async with sem_a:
                where = f"{a['page']} seq {a['seq']} (step accepted)"
                ukey = f"uses:{leanfile.sha(a['file'] + ''.join(x.get('lean') or '' for x in [*a['toolkit'], *a['facts']]))}:{a['theorem']}"
                if (hit := cache.get(ukey)) is not None:
                    pulled = [f for f in a["facts"] if f["theorem"] in hit]
                else:
                    try:
                        pulled = (await lean_uses.used(kernel, a["file"], a["theorem"], a["facts"], context=a["toolkit"])
                                  if a["facts"] else [])
                    except lean_uses.LeanUnread:
                        pulled = []                 # as the driver does (facts_named): none above a file Lean cannot read
                    cache.put(ukey, [f["theorem"] for f in pulled])
                said: list[str] = []
                stubs = [*a["toolkit"], *pulled]
                key = f"accept:{leanfile.sha(a['file'] + a['statement'] + ''.join(x.get('lean') or '' for x in stubs))}:{a['theorem']}"
                if (hit := cache.get(key)) is not None:      # a run with the glue unchanged asks Lean nothing again
                    part, why, said = (True if hit["part"] else None), hit["why"], hit["said"]
                else:
                    got, _, why = await well_formed.accept(kernel, a["file"], {"lean": a["statement"], "theorem": a["theorem"]},
                                                           a["theorem"], stubs=stubs, log=said.append)
                    part = True if got is not None else None
                    if any(well_formed.INFRA_SAID in x for x in said):
                        # the kernel failed on its own twice: no verdict on the step, and none cached
                        fail("infra", " ".join(said)[:300], where)
                        return
                    cache.put(key, {"part": part is not None, "why": why, "said": said})
                count("steps accepted again")
                if part is not None:
                    count("steps accepted as parts")
                elif why is not None:
                    count("steps refused with a reason")
                elif not await as_recorded(a["file"], a["theorem"], [*a["toolkit"], *pulled], a["statement"]):
                    set_aside(" ".join(said), where)
                else:
                    fail("A", "acceptance kept the file as text: " + " ".join(said)[:300], where)
        async def oracle_a(a) -> None:
            try:
                await oracleA(a)
            except Infra:
                raise                                # the kernel's own, reported by `guarded`
            except Exception as e:  # noqa: BLE001  (a fault of the rebuild or of the glue: said, and the run goes on)
                fail("A", f"{type(e).__name__}: {e}"[:300], f"{a['page']} seq {a['seq']} (step accepted)")

        async def all_a() -> None:
            await asyncio.gather(*[guarded(oracle_a(a), a) for a in accs])
            log(f"glue replay: oracle A on {len(accs)} closed steps, {time.monotonic() - t0:.0f}s")
        running_a = asyncio.ensure_future(all_a())      # beside oracles 1, 3 and 4, not before them

        # 3–5. assemblies
        async def oracleN(c, known, where) -> str | None:
            # a row's steps as the files they are made of (`tree.leaves`), each with a namespace, when every one is a Part
            from_leaves = [leanfile.known(t) for t in [*c.leaves, c.last]] if c.leaves else []
            if from_leaves and all(from_leaves):
                known = from_leaves
                count("namespaced: assemblies from their steps' leaves")
            """Oracle N, Lean: the assembly written as one file with a namespace per part (R-252) compiles, declares
            the row's theorem and every step at `Page` with the hash it was accepted with, and no part's helper there.
            The writer's refusal (two texts of one name at Page) is counted: the driver then joins as before. The file,
            when it compiles as it should; else None."""
            from agents import lean_read
            public = set(c.expected) | set(c.own_defs) | {c.theorem}
            await lean_read.outlines(kernel, sorted({d.text for p in known for d in p.decls}), log=lambda *_: None)

            def outline_of(text):
                try:
                    return lean_read.cached(text)
                except lean_read.Unread:
                    return None
            try:
                text, _, inside = leanfile.render_namespaced(known, public, outline_of)
            except leanfile.Refused:
                count("namespaced: the writer refused, joined as before")
                return None
            count("namespaced: assemblies written")
            done = await compiled(text, [c.theorem, *c.expected])
            why = judged(done, c.theorem, c.expected)
            if why is None:
                helper = sorted(n for n in done.get("inspect") or {} if "." not in n and n in inside)
                why = f"Page.{helper[0]} is a part's helper and is declared at Page" if helper else None
            if why and not await as_recorded(c.text, c.theorem):
                count("namespaced: set aside, as recorded it does not compile on today's Lean")
            elif why:
                fail("N", why, where)
            else:
                count("namespaced: compiled, every step's hash as accepted")
                return text
            return None

        async def oracle3(c) -> None:
            where = f"{c.page} seq {c.seq} ({c.what})"
            # a node's file never held the toolkit (the row's assembly adds it): judged with the claim's toolkit above it
            extra = c.preludes if c.what == "node file" else []
            known = [leanfile.known(t) for t in [*extra, *c.parts, c.last]]
            if not all(known):
                count("assemblies on the old glue")
                return
            live = await oracleN(c, known, where)
            new = leanfile.render_part(leanfile.join_part(known))
            bad = glue_corpus.structure(new, c.theorem, statement=c.statement, parts=c.parts)
            if bad:
                fail("1", "; ".join(bad), where)
                return
            count("assemblies done again")
            if c.expected:
                count("step hashes compared", len(c.expected))
            if c.stale_hashes:
                count("step hashes not compared: restated before a restatement took its own hash", c.stale_hashes)
            done = await compiled(new, [c.theorem, *c.expected])
            why = judged(done, c.theorem, c.expected)
            if why and not await as_recorded(c.text, c.theorem):
                set_aside(why, where)
                return
            if why:
                fail("3", why, where)
                return
            # what the certificate check's statement comparison asks of the glue, by the kernel's hash: the rebuilt theorem
            # states what its signed statement states (so that the check itself need run on a sample only)
            if c.statement and c.theorem:
                signed = ((await compiled(c.statement, [c.theorem])).get("inspect") or {}).get(c.theorem, {}).get("typeHash")
                got = (done.get("inspect") or {}).get(c.theorem, {}).get("typeHash")
                if signed and got and signed != got:
                    fail("3", "the rebuilt theorem states something else than its statement (its type hash differs)", where)
                    return
            glue_refused = c.failure and c.failure.get("kind") in ("solution", "assembly")
            if c.what == "assembled certificate" and c.name and (c.accepted or glue_refused) and c.sha in to_certify:
                # the certificate check as the driver runs it: the file with a namespace per part, else the joined one
                ok = await certified(c.name, live or new, c.theorem, c.statement)
                count("assemblies certified again, " + ("a namespace per part" if live else "joined"))
                if not ok:
                    fail("4" if glue_refused else "3", f"refused by the certificate check; first difference from the recorded "
                                                        f"file: {first_difference(c.text, new)}", where)
                elif glue_refused:
                    count("assemblies refused then for the glue, accepted now")
        # the sample certified again, from assemblies of under 800 lines: one of 2 600 lines certified for 8 to 12 minutes and set the
        # run's wall clock; the large ones are certified live, and their glue is judged by compile and hash here
        pool3 = sorted({c.sha: c for c in asms if c.what == "assembled certificate" and c.name
                        and len(c.text.splitlines()) < 800}.values(), key=lambda c: c.sha)
        random.Random(seed).shuffle(pool3)
        to_certify = {c.sha for c in pool3[:certify]}
        await asyncio.gather(*[guarded(oracle3(c), c) for c in asms])
        log(f"glue replay: oracles 1, 3 and 4 on {len(asms)} assemblies, {time.monotonic() - t0:.0f}s")
        await running_a

        # the sample of accepted certificates certified again
        pool = sorted(certs.values(), key=lambda c: c.sha)
        random.Random(seed).shuffle(pool)

        async def recert(c) -> None:
            ok = await certified(c.name, leanfile.render_part(leanfile.known(c.text)), c.theorem, c.statement)
            count("certificates certified again")
            if not ok:
                fail("3", "refused by the certificate check, accepted then", f"{c.page} seq {c.seq} ({c.what})")
        await asyncio.gather(*[recert(c) for c in pool[:recertify] if c.name])

        # 7. fresh shapes, at most `budget` dollars
        if budget > 0 and shapes > 0:
            report["spent"] = await fresh_shapes(kernel, [c for c in pool if c.page.startswith(glue_corpus.account() + "/")],
                                                 budget, shapes, seed, compiled, judged, report, log)
    finally:
        await runner.cleanup()
        clean()
    report["seconds"] = round(time.monotonic() - t0)
    report["oldGlue"] = sum(1 for n in assemble.OLD_GLUE if n)
    return report


SHAPES_PROMPT = """You rewrite a Lean 4 proof file the way another prover might have written it, to test the code that puts
proof files together. Keep every proof exactly as it is; change only the file's top-level layout, in the ways provers do:
- put `namespace Page` / `end Page` in other places, or twice; write a name as `Page.<name>`;
- add or drop `open … in` and bare `open` lines, `set_option … in`, `noncomputable section … end`;
- add docstrings, attributes such as `@[simp]`, comments (also ones that mention `end Page`), blank lines;
- copy the page's definition into the file, as written or reformatted; write `lemma` for `theorem`;
- anything else a prover might write at the top level of a file (a `section Foo`, a `variable`, an `example`, …).
Write {k} variants. Answer with each whole file in its own ```lean block, nothing else."""


async def fresh_shapes(kernel, bases, budget, shapes, seed, compiled, judged, report, log) -> float:
    from agents.coverage_spike import make_llm  # noqa: F401  (the cheap model's table, as the spike builds it)
    from agents.ledger import Ledger
    from agents.llm import LLM
    from agents.schemas import extract_lean  # noqa: F401
    from server.config import load_config, role_config
    cfg = load_config()
    table = role_config(cfg["agents"], "librarian", {}, hosts=cfg.get("hosts"))
    table["reasoning"] = {"enabled": False}
    ledger = Ledger(max_turns_per_claim=10_000)
    llm = LLM(table, cfg["proxy"], ledger, name="glue-replay", log=lambda *_: None)
    rng = random.Random(seed)
    rng.shuffle(bases)
    variants = []
    for c in bases[:shapes]:
        if ledger.cost_usd >= budget * 0.9:
            break
        r = await llm.chat([{"role": "system", "content": SHAPES_PROMPT.format(k=3)},
                            {"role": "user", "content": f"The file (its theorem is {c.theorem}):\n```lean\n{c.text}\n```"}],
                           tag="glue-replay", usd_left=max(0.0, budget - ledger.cost_usd))
        for block in re.findall(r"```lean\n(.*?)```", r.get("content") or "", re.S):
            variants.append((c, block.strip() + "\n"))
    log(f"glue replay: {len(variants)} fresh shapes for ${ledger.cost_usd:.3f}")
    from agents import lean_read
    from agents.search import restore_header

    async def one(c, v) -> None:
        await lean_read.outlines(kernel, [c.statement], log=lambda *_: None)
        kept, _ = await restore_header(kernel, v, c.statement, c.theorem, preludes=c.preludes)
        kept, _ = page_lean.restore_page(kept, c.statement)
        if judged(await compiled(kept, [c.theorem]), c.theorem):
            report["counts"]["fresh shapes the prover itself broke"] = report["counts"].get("fresh shapes the prover itself broke", 0) + 1
            return
        got = await kernel.compile(outline.program([kept], {0: c.preludes}), [], timeout_s=600)
        o = outline.parse(got.get("messages") or [])
        try:
            p = leanfile.normalise(kept, o.get(0) or [], theorem=c.theorem, statement=c.statement)
        except leanfile.Refused as e:
            report["counts"]["fresh shapes refused with a reason"] = report["counts"].get("fresh shapes refused with a reason", 0) + 1
            report["findings"].append({"what": f"fresh shape refused: {e}", "theorem": c.theorem})
            return
        why = judged(await compiled(leanfile.render_part(p), [c.theorem]), c.theorem)
        report["counts"]["fresh shapes judged"] = report["counts"].get("fresh shapes judged", 0) + 1
        if why:
            FOUND.mkdir(parents=True, exist_ok=True)
            path = FOUND / f"{leanfile.sha(kept)}.lean"
            path.write_text(f"-- found by scripts/glue-replay.py {time.strftime('%Y-%m-%d')}: {why[:200]}\n-- theorem: {c.theorem}\n" + kept)
            report["failures"].append({"oracle": "fresh", "what": why, "where": str(path.relative_to(ROOT))})
    await asyncio.gather(*[one(c, v) for c, v in variants])
    return round(ledger.cost_usd, 4)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--slots", type=int, default=48, help="Lean runs at once (default 48; lowered to the free memory)")
    ap.add_argument("--budget", type=float, default=1.0, help="dollars for the fresh shapes (default 1.00)")
    ap.add_argument("--shapes", type=int, default=30, help="accepted files the model rewrites (3 variants each)")
    ap.add_argument("--recertify", type=int, default=3, help="accepted certificates certified again, a rotating sample")
    ap.add_argument("--certify", type=int, default=4, help="assemblies certified again as the driver would, a rotating sample")
    ap.add_argument("--seed", type=int, default=None, help="the sample's seed (default: the day)")
    ap.add_argument("--no-model", action="store_true", help="no fresh shapes: no API tokens at all")
    ap.add_argument("--json", default=None, help="write the report here as well")
    ap.add_argument("--dry-run", action="store_true", help="list the cases, run no Lean and no model")
    a = ap.parse_args()
    r = asyncio.run(run(a.slots, 0.0 if a.no_model else a.budget, a.shapes, a.recertify, a.seed, a.dry_run, certify=a.certify))
    if a.json:
        Path(a.json).write_text(json.dumps(r, indent=1) + "\n")
    print(f"glue replay: {r['parts']} parts, {r['assemblies']} assemblies, {r['slots']} Lean at once, "
          f"{r.get('seconds', 0)}s, ${r['spent']:.3f} on fresh shapes")
    for k, v in sorted(r["counts"].items()):
        print(f"  {k}: {v}")
    for f in r["findings"][:20]:
        print(f"  finding: {f['what']} ({f['theorem'] or 'a toolkit or part'})")
    for f in r["failures"]:
        print(f"  FAILED oracle {f['oracle']}: {f['what']} — {f['where']}")
    print("  -> glue " + ("passed" if not r["failures"] else f"FAILED: {len(r['failures'])}"))
    return 1 if r["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
