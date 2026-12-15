"""A figure for the page: the Experimenter's plots and the Genius's diagrams.

A model writes one Python program that draws with sandbox/stevindraw (matplotlib through `stevindraw.capture`, plane figures
with `stevindraw.Drawing`, solids with `stevindraw_solid`); the modules go to the sandbox as input files with every run, so the
tool venv needs nothing new. The program leaves figure.json; the short-turn loop of the Experimenter
(experimenter._program) runs it and sends a failure back, and the figure is checked here by the same rules the server
applies (server/figures.check) before anything goes to the page.

On the page an agent appends one `figure` event: the polylines in the drawing's own units and nothing about where they
go. The server places it in the mathematician's view, cuts it into short strokes and writes its row, kind `diagram`,
ref f<n> (server/figures.py). A figure is ink: it carries no mark and proves nothing.

Redraw, a tap on any `diagram` row: the ink as it is now goes to the model as an image, with what the figure
was drawn for and, for an agent's figure, its last program; whoever drew it draws it again (the Experimenter its plots,
the Genius its diagrams and every sketch in the mathematician's hand). The new figure is placed beside the old one like
any figure, with a row of its own whose `from` is the tapped row; the old ink stays until the mathematician erases it."""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path

from agents.bus import PageBus, new_id
from agents.context import note_block
from agents.experimenter import _program
from agents.llm import sees_images
from agents.prompts import DRAW, FIGURE_FIX, STEVINDRAW_API, PLOT, REDRAW, REDRAW_PROGRAM, page_tools_block
from stevin_ink.render import enclosed
from server.figures import check, loop

STEVINDRAW = Path(__file__).resolve().parent.parent / "sandbox" / "stevindraw"
FIGURE_FILE = "figure.json"
TASK_CHARS = 2000                  # no longer a cap: a figure's `task` is kept whole for a Redraw


def stevindraw_files() -> dict[str, bytes]:
    """The drawing library, as the sandbox's input files (read at every call: a change is live without a restart), with
    `jmdraw` and `jmdraw_solid`, its names in programs recorded on earlier pages."""
    return {p.name: p.read_bytes() for p in sorted(STEVINDRAW.glob("*.py"))}


def read_figure(rep: dict) -> tuple[dict | None, str | None]:
    """The figure a run left, checked; or why there is none."""
    b64 = (rep.get("files") or {}).get(FIGURE_FILE)
    if b64 is None:
        return None, "It left no figure.json: end with d.write(caption=...) or stevindraw.capture(fig, caption)."
    try:
        fig = json.loads(base64.b64decode(b64))
    except (ValueError, TypeError) as e:
        return None, f"figure.json could not be read: {e}"
    if not isinstance(fig, dict):
        return None, "figure.json is not an object"
    why = check({**fig, "kind": "plot", "claimId": "-"})
    if why:
        return None, f"The figure cannot become ink: {why}."
    return {k: fig[k] for k in ("caption", "width", "height", "polylines")}, None


async def _nop(_text: str) -> None:
    return None


async def make_figure(llm, sandbox, task: str, *, kind: str, turns: int = 3, wall_s: float = 60,
                      log=print, progress=_nop, tools=None, page_calls: int = 8, image_png: bytes | None = None) -> dict:
    """One figure from a task. Always returns a dict: `figure` ({caption, width, height, polylines}) or `problem`, and
    the program, its output, the sandbox's numbers, turns, model, seconds and cost for the record."""
    system = (PLOT if kind == "plot" else DRAW).format(wall_s=int(wall_s), api=STEVINDRAW_API)
    if tools:
        system += "\n" + page_tools_block(page_calls)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": task}]
    spent = {"usd": 0.0, "model": None}
    t0 = time.monotonic()
    tag = "experimenter.plot" if kind == "plot" else "genius.draw"
    run = await _program(llm, sandbox, messages, parse=read_figure, parse_rep=True, tags=(tag, tag + ".fix"), turns=turns, wall_s=wall_s,
                         spent=spent, what="a figure program", log=log, progress=progress, tools=tools,
                         page_calls=page_calls, files=stevindraw_files(), fix=FIGURE_FIX, languages=("python",),
                         reasoning={"enabled": False}, image_png=image_png)      # short turns against the sandbox, as the prover's compile turns
    out = {"kind": kind, "figure": run["result"], "problem": run["problem"], "code": run["code"], "stdout": run["stdout"][-2000:],
           "sandbox": run["sandbox"], "turns": run["turns"], "model": spent["model"], "seconds": round(time.monotonic() - t0, 2),
           "cost": round(spent["usd"], 6)}
    log(f"figure ({kind}): " + (f"{len(run['result']['polylines'])} polylines, “{run['result']['caption'][:80]}”" if run["result"] else f"none: {run['problem']}"))
    return out


def figure_event(claim_id: str, res: dict, *, author: str, reply_id: str | None = None, evidence_id: str | None = None,
                 request_id: str | None = None, task: str | None = None, redraw: bool = False) -> dict:
    fig = res["figure"]
    ev = {"type": "figure", "id": new_id("fg"), "claimId": claim_id, "author": author, "kind": res.get("kind") or "plot",
          "caption": fig["caption"], "width": fig["width"], "height": fig["height"], "polylines": fig["polylines"],
          **{k: res.get(k) for k in ("code", "stdout", "sandbox", "turns", "model", "seconds", "cost")}}
    for k, v in (("replyId", reply_id), ("evidenceId", evidence_id), ("requestId", request_id)):
        if v:
            ev[k] = v
    if task:                                # what it was asked to show, kept for a later Redraw
        ev["task"] = task
    if redraw:
        ev["redraw"] = True
    return ev


def programs_told(events: list[dict], claim_id: str, cap: int = 6000) -> str:
    """The programs that drew a row's figures, for a check of that row: a figure a program drew is checked by running
    that program, never by reading points off its ink. Empty when the row has none."""
    figs = [e for e in events if e.get("type") == "figure" and e.get("claimId") == claim_id and e.get("code")]
    if not figs:
        return ""
    parts = [f"Figure \u201c{e.get('caption') or e['id']}\u201d was drawn by this program (its data are here; re-run it to check the "
             f"figure):\n```python\n{e['code'][:cap]}\n```" for e in figs[-3:]]
    return "\n\n".join(parts)


def from_files(files: dict, code: str | None = None) -> dict | None:
    """A figure an experiment left beside its result (the Experimenter's own plot), checked; None if there is none."""
    fig, _ = read_figure({"files": files or {}})
    return {"kind": "plot", "figure": fig, "code": code} if fig else None


async def put_on_page(bus: PageBus, claim_id: str, res: dict, *, author: str, log=print, **ids) -> tuple[str | None, str | None]:
    """Append the figure; the server places it and writes its row. Returns (the row's ref, None) or (None, why)."""
    ev = figure_event(claim_id, res, author=author, **ids)
    try:
        await bus.append(ev)
    except (RuntimeError, TimeoutError) as e:
        log(f"figure refused: {e}")
        return None, str(e)[:300]
    # The server acknowledges the figure before it writes the figure's row: wait for the row's broadcast, then read its
    # identifier from the fold (a read between the two finds no row, and a redraw would report "redrawn as f?").
    wait = getattr(bus, "wait_for", None)
    if wait is not None:
        await wait(lambda m: m.get("type") == "claim" and m.get("figureId") == ev["id"], 10)
    try:
        state = await bus.state(strokes=True)
    except Exception as e:  # noqa: BLE001 (the figure is on the page; only its name is unknown)
        return "f?", None
    row = next((c for c in state.get("claims") or [] if c.get("figureId") == ev["id"]), None)
    return (row or {}).get("ref") or "f?", None


def figure_of(claim: dict, state: dict) -> str | None:
    """The agent's figure a diagram row is about: its own (a row the server wrote), or the one figure whose ink a lasso
    took in (the mathematician wrote into a figure and lassoed it again); None for a sketch in the mathematician's hand."""
    if claim.get("figureId"):
        return claim["figureId"]
    ids = set(claim.get("strokeIds") or [])
    figs = {s["figureId"] for s in state.get("strokes") or [] if s["id"] in ids and s.get("figureId")}
    return figs.pop() if len(figs) == 1 else None


def redraw_plan(claim: dict, state: dict, fig: dict | None) -> dict:
    """What a Redraw of this row reads, and who draws it: pure, from the fold and the figure's own event.

    The ink: a figure row's live strokes and every pen stroke written inside its loop since (the stale region, redrawn
    without a new lasso); a lassoed row's strokes still on the page. The description: what the figure was drawn for (its
    `task`, else its caption and the prose of the row it was drawn for) or, for a sketch, the Conjecturer's reading and the
    recogniser's description; the mathematician's notes on the row (R-78), which say what to change. Whoever drew the
    figure draws it again; a sketch is the Genius's."""
    live = {s["id"]: s for s in state.get("strokes") or []}
    ids = [i for i in claim.get("strokeIds") or [] if i in live]
    if claim.get("figureId") and fig and fig.get("at"):
        ids += [s["id"] for s in enclosed([s for s in live.values() if s["id"] not in ids], loop(fig))]
    lines = []
    if fig:
        src = next((c for c in state.get("claims") or [] if c["id"] == fig.get("claimId")), None)
        lines.append(f"What the figure was drawn for: {fig.get('task') or fig.get('caption')}")
        if fig.get("task"):
            lines.append(f"Its caption: {fig.get('caption')}")
        px = (fig.get("at") or {}).get("textPx")
        if px:                          # what the page made of its labels: the numbers to fix, not a guess
            lines.append(f"On the page its smallest label came out {px:g} px high (the page keeps labels at least 12 px; "
                         f"the figure was {fig['at'].get('w'):g} px wide, at most 900).")
        if src and src.get("figureId") is None:
            lines.append(f"The row it was drawn for ({src.get('ref') or src.get('short')}): {src.get('prose')}")
    if not claim.get("figureId"):
        lines.append(f"The mathematician's drawing, as the Conjecturer read it: {claim.get('prose')}")
        if claim.get("reading"):
            lines.append(f"The recogniser's description of the ink: {claim['reading']}")
    author = (fig or {}).get("author") or "genius"
    return {"strokeIds": ids, "author": author, "kind": (fig or {}).get("kind") or "diagram", "task": (fig or {}).get("task"),
            "description": "\n".join(lines), "code": (fig or {}).get("code"), "notes": note_block(claim, state.get("claims") or [])}


# Redraw where the model reads text only: the corrections drawn on a figure are seen only as an image.
NO_REDRAW = "not redrawn: Redraw reads the ink as an image, and this installation's model reads text only"

async def redraw(bus: PageBus, claim: dict, *, llm_for, sandbox, request_id: str | None = None, log=print, progress=None,
                 figure_kw: dict | None = None) -> str:
    """A tap on Redraw: the row's ink read again, and the figure drawn again beside it. Returns the job's status line."""
    state = await bus.state(strokes=True)
    cur = next((c for c in state["claims"] if c["id"] == claim["id"]), None)
    if not cur:
        return "gone"
    if sandbox is None:
        return "no sandbox is configured"
    fid = figure_of(cur, state)
    fig = await bus.event(fid) if fid else None
    plan = redraw_plan(cur, state, fig)
    if not plan["strokeIds"]:
        return "nothing to redraw: its ink is gone"
    agent = {"experimenter": "Experimenter", "chair": "Chair"}.get(plan["author"], "Genius")
    if not sees_images(llm_for(plan["author"])):          # Redraw reads the ink as an image
        return NO_REDRAW

    async def note(text: str) -> None:
        if progress:
            await progress(agent, text)
    await note("reading the ink again")
    png = await bus.render(plan["strokeIds"])
    task = REDRAW.format(description=plan["description"], notes=f"\n\n{plan['notes']}" if plan["notes"] else "",
                         program=REDRAW_PROGRAM.format(code=plan["code"]) if plan["code"] else "")
    res = await make_figure(llm_for(plan["author"]), sandbox, task, kind=plan["kind"], log=log, progress=note, image_png=png,
                            **(figure_kw or {}))
    if res["figure"] is None:
        return f"no figure: {res['problem']}"[:160]
    ref, why = await put_on_page(bus, cur["id"], res, author=plan["author"], log=log, request_id=request_id,
                                 task=plan["task"] or cur.get("prose"), redraw=True)
    return f"redrawn as {ref}" if ref else f"the page refused the figure: {why}"[:160]
