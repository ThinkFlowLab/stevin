"""The certificate check of a file code put together, after Lean has said the file is well formed. The one place where
glue meets the kernel: every assembled file (a row's proof from its steps, a bridge, a page's closing, a plan's proof, a
recertification) is compiled with `inspect` first, and a malformed one never reaches comparator."""

from __future__ import annotations

from agents import assemble


def _bare(theorem: str) -> str:
    return theorem[5:] if theorem.startswith("Page.") else theorem


async def put_together(kernel, texts: list[str], public: set[str], *, log=print) -> tuple[str, list[leanfile.Part], set[str]] | None:
    """The one file of an assembly whose every text Lean has read as a Part, each part with a namespace of its own
    (`leanfile.render_namespaced`), with the Parts it holds and the names it declares at `Page`; None when a text has no
    Part or the parts cannot be put together so (said in the log): the caller then joins them as before. `public`: the
    names declared at `Page` besides the parts' theorems. Lean reads every declaration's outline first, for the place
    of its name."""
    _load()
    ps = [leanfile.known(t) for t in texts]
    if not all(ps):
        why = sorted({UNREAD.get(leanfile.sha(t), "not read") for t, p in zip(texts, ps) if not p})
        log(f"glue: {sum(1 for p in ps if not p)} of {len(ps)} texts have no Part ({'; '.join(why)[:200]}): joined as before")
        return None
    from agents import lean_read
    decls = sorted({d.text for p in ps for d in p.decls})
    try:
        await lean_read.outlines(kernel, decls, log=log)
    except Exception as e:  # noqa: BLE001  (the old glue stays; Lean is asked again at the next assembly)
        log(f"glue: Lean could not read the parts' declarations: {e!r}"[:200])
        return None

    def outline_of(text: str):
        try:
            return lean_read.cached(text)
        except lean_read.Unread:
            return None
    try:
        return leanfile.render_namespaced(ps, public, outline_of)
    except leanfile.Refused as e:
        log(f"glue: the parts cannot be put together with a namespace each ({e}): joined as before")
        return None


async def certify_put_together(kernel, statement: dict, whole: str, *, parts: list[tuple[str, str]] = (),
                               expected: dict[str, str | None] | None = None, timeout_s: float | None = None,
                               at_page: set[str] | None = None) -> dict:
    # `at_page`: for a file with a namespace per part, the helpers' names written inside the parts' namespaces
    """The certificate check of a file code put together from parts, after Lean has said the file is well formed:
    compiled with `inspect`, every expected theorem at `Page.<name>` with the type it was accepted with, nothing inside
    a second `namespace Page`, no error. A malformed file never reaches comparator: the answer is a refusal of kind
    `assembly` (final for the file, as any refusal but the runtime's and a type-hash refusal of steps hashed on another
    toolchain, which is code's own misreading), naming the part that broke it, so the row's warning sign says what code
    got wrong. `parts`: (label, text) of each part put in."""
    names = {_bare(statement["theorem"]): None, **{_bare(k): v for k, v in (expected or {}).items()}}
    asked = timeout_s or assemble.wall_s(whole)
    c = await kernel.compile(whole, list(names), timeout_s=asked, inspect=True)
    errors = [m for m in c.get("messages") or [] if m.get("severity") == "error"]
    found = c.get("inspect")
    why, kind = None, "assembly"
    if errors:
        e = errors[0]
        text = str(e.get("text") or "")
        if int(e.get("line") or 0) == 0 and "time" in text.lower():
            kind = "runtime"                           # the compile ran out of its clock: another run may finish
            had = c.get("wall_s")
            if isinstance(had, (int, float)) and had < asked:
                # the kernel's ceiling cut the clock this file asked for: no verdict on the proof, and the same run
                # again ends the same way until the ceiling is raised
                text = (f"{text.splitlines()[0] if text else 'timeout'}: the kernel allows a compile at most {had:.0f} s "
                        f"and this file needs about {asked:.0f} s ([kernel] max_timeout_s)")
        at = max((d for d in (found or {}).items() if int(d[1].get("line") or 0) <= int(e.get("line") or 0)),
                 key=lambda d: int(d[1].get("line") or 0), default=None)
        who = assemble.owner(at[0], list(parts)) if at else None
        why = f"the assembled proof does not compile: line {e.get('line')}: {text.splitlines()[0][:300] if text else ''}" + (
            f" (in {at[0]}, from {who})" if at and who else f" (in {at[0]})" if at else "")
    elif found is not None:
        bad = assemble.postcondition(found, names)
        if bad is None and at_page is not None:
            # a file with a namespace per part (`put_together`): no helper code wrote inside a part's namespace is
            # declared at `Page` (`at_page`: those helpers' names)
            extra = sorted(n for n in found if "." not in n and n in at_page and n not in names)
            if extra:
                bad = f"Page.{extra[0]} is a part's helper and is declared at Page"
        if bad:
            name_of = bad.split(" ", 1)[0].rsplit(".", 1)[-1]
            who = assemble.owner(name_of, list(parts))
            why = f"the assembled proof is malformed: {bad}" + (f", from {who}" if who else "")
    if why is None:
        # the file is certified as it is: it is the proof the record keeps and the archive gives (R-252)
        return await kernel.certify(statement["name"], whole, [statement["theorem"]], challenge=statement.get("lean"),
                                    **({"timeout_s": timeout_s} if timeout_s else {}))
    steps = [{"name": "build_solution", "ok": False, "detail": why}] + [
        {"name": n, "ok": None, "detail": ""} for n in ("statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")]
    return {"accepted": False, "steps": steps, "failure": {"kind": kind, "site": "postcondition", "message": why},
            "seconds": {"precheck": c.get("seconds")}, "machine": c.get("machine"), "env": None, "precheck": True,
            "log": why}


# ---- Parts read by Lean ----------------------------------------------------------------------------------------------

import json as _json
from pathlib import Path as _Path

from agents import leanfile, page_lean
from kernel import leanid, outline

_STORE = _Path(__file__).resolve().parent.parent / "logs" / "leanfile-cache.jsonl"
UNREAD: dict[str, str] = {}             # sha of a text Lean could not make a Part of: why (reported once, never retried)
_loaded = False


def _load() -> None:
    """The Parts read before, by the text's sha and the glue's version (a record is read by Lean once)."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    try:
        for line in _STORE.read_text().splitlines():
            try:
                d = _json.loads(line)
            except ValueError:
                continue
            if d.get("version") == leanfile.VERSION and d.get("part"):
                leanfile.CACHE.setdefault(d["sha"], leanfile.Part.from_dict(d["part"]))
    except OSError:
        pass


def _store(text: str, part: leanfile.Part) -> None:
    try:
        _STORE.parent.mkdir(parents=True, exist_ok=True)
        with _STORE.open("a") as f:
            f.write(_json.dumps({"sha": leanfile.sha(text), "version": leanfile.VERSION, "part": part.as_dict()}) + "\n")
    except OSError:
        pass


def item(text: str, theorem: str, statement: str = "", *, preludes: list[str] = (), stubs: set[str] | frozenset = frozenset()) -> dict:
    return {"text": text, "theorem": theorem, "statement": statement, "preludes": list(preludes), "stubs": set(stubs)}


async def read_parts(kernel, items: list[dict], *, log=print, batch: int = 60) -> int:
    """Each text of `items` not yet a Part made one, by one parse-only Lean run per batch (`kernel/outline.py`): old
    records and files code did not see accepted (a kept lemma, the planner's file, a toolkit). A text that cannot be one
    is remembered in UNREAD with why, and its assembly takes the old glue, checked by Lean before any certificate.
    Returns how many were read."""
    _load()
    todo, seen = [], set()
    for it in items:
        t = it["text"]
        if not t or not leanid.namespaced(t) or leanfile.known(t) or leanfile.sha(t) in UNREAD or leanfile.sha(t) in seen:
            continue
        seen.add(leanfile.sha(t))
        todo.append(it)
    done = 0
    for run in outline.batches([x["text"] for x in todo], {k: x["preludes"] for k, x in enumerate(todo)}, most=batch):
        chunk = [todo[k] for k in run]
        try:
            c = await kernel.compile(outline.program([x["text"] for x in chunk], {k: x["preludes"] for k, x in enumerate(chunk)}),
                                     [], timeout_s=600)
        except Exception as e:  # noqa: BLE001  (the old glue stays; nothing waits on this)
            log(f"glue: Lean could not read {len(chunk)} files: {e!r}"[:200])
            continue
        if c.get("infra") == "service":
            # the kernel did not run Lean (a request over its limit): no verdict on the texts, read again next time
            log(f"glue: the kernel did not read {len(chunk)} files (HTTP {c.get('status')}): kept as text this time")
            continue
        got = outline.parse(c.get("messages") or [])
        for k, x in enumerate(chunk):
            sha = leanfile.sha(x["text"])
            if k not in got:
                UNREAD[sha] = "no outline"
                continue
            try:
                # without its statement (a proved row's certificate as a part, a toolkit), the file's own definition
                # sections, which code wrote, are the signed ones
                p = leanfile.normalise(x["text"], got[k], theorem=x["theorem"], statement=x["statement"] or x["text"],
                                       stubs=x["stubs"])
            except leanfile.Refused as e:
                UNREAD[sha] = str(e)
                log(f"glue: {x['theorem'] or 'a toolkit'}: kept as text, not as a part: {e}")
                continue
            leanfile.remember(x["text"], p)
            _store(x["text"], p)
            done += 1
    return done


# a compile's own failures (kernel/certificate.CompileResult.infra) that a second run may not have
RUN_FAILURES = ("build", "olean")
# said when acceptance could not ask Lean because the kernel failed on its own twice: no verdict on the file
INFRA_SAID = "the kernel failed on its own, twice, not on the file"


async def accept(kernel, cand: str, statement: dict, theorem: str, *, stubs: list[dict] = (), conditional: bool = False,
                 log=print, module: tuple[str, str] | None = None) -> tuple[leanfile.Part | None, str | None, str | None]:
    """A prover's file that compiled, made a Part at acceptance: (the Part, its canonical file, None), or (None,
    None, why) when it cannot be kept as one, said to the prover, or (None, None, None) when Lean could not be asked (the
    file is then kept as it stands, as before). The canonical file, `render` of the Part with its signed definitions, is
    compiled with the stubs above it and must compile as the prover's did, with the same axioms.

    The stubs go in as modules the file imports (`assemble.compose_modules`), as everywhere code compiles with them:
    pasted as text by `compose`, they go before the first theorem at section depth 0, and a rendered Part wraps its
    theorem in `noncomputable section … end`, so they would land after it, and every step that uses its plan's toolkit
    or a proved row would be refused here for an unknown identifier. `module`: (module name, project key) of the
    search's turns, so that the modules its last turn built are not built again; by default named after the theorem."""
    from agents import assemble
    if not leanid.namespaced(cand):
        return None, None, None
    pre = [s.get("lean") or "" for s in stubs if s.get("lean")]
    try:
        c = await kernel.compile(outline.program([cand], {0: pre}), [], timeout_s=600)
    except Exception as e:  # noqa: BLE001
        log(f"glue: Lean could not read the accepted file: {e!r}"[:200])
        return None, None, None
    got = outline.parse(c.get("messages") or [])
    if 0 not in got:
        return None, None, None
    try:
        p = leanfile.normalise(cand, got[0], theorem=theorem, statement=statement.get("lean") or "",
                               stubs={s.get("theorem") for s in stubs if s.get("theorem")})
    except leanfile.Refused as e:
        return None, None, str(e)
    text = leanfile.render_part(p)
    name, key = module or (_module_name(theorem), "a" + leanfile.sha(theorem)[:20])
    if stubs:
        await assemble.read_for(kernel, text, list(stubs), statement.get("lean") or "")
    as_mods = assemble.compose_modules(text, list(stubs), statement.get("lean") or "", name, options=p.options) if stubs else None
    if as_mods is not None:
        composed, mods, _ = as_mods
        chk = await kernel.compile(composed, [theorem], modules=mods, key=key)
        if chk.get("infra") in RUN_FAILURES:    # the kernel's own failure, once: run again before judging the file
            chk = await kernel.compile(composed, [theorem], modules=mods, key=key)
        how = "with its stubs as modules"
    elif stubs:                             # a statement from before the page's namespace: never pasted
        return None, None, assemble.OUTSIDE
    else:
        chk = await kernel.compile(text, [theorem])
        how = "alone"
    if chk.get("infra") in RUN_FAILURES:
        log(f"glue: {theorem}: {INFRA_SAID} ({chk['infra']}): kept as it stands")
        return None, None, None
    errors = [m for m in chk.get("messages") or [] if m.get("severity") == "error"]
    axioms = set((chk.get("axioms") or {}).get(theorem, ["?"]))
    allowed = {"propext", "Classical.choice", "Quot.sound"} | ({"sorryAx"} if conditional else set())
    if errors or not axioms <= allowed:
        what = f"line {errors[0].get('line')}: {str(errors[0].get('text'))[:200]}" if errors else f"axioms {sorted(axioms)}"
        log(f"glue: {theorem}'s file as code writes it did not compile as the prover's did, {how} ({what}): kept as it stands")
        return None, None, None
    leanfile.remember(text, p)
    leanfile.remember(cand, p)
    _store(text, p)
    return p, text, None


def _module_name(theorem: str) -> str:
    """A module name for one acceptance's stubs, `Parts.<name>.Defs`: plain, capitalised, from the theorem."""
    return "A" + leanfile.sha(theorem)[:12].upper()
