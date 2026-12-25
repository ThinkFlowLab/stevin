"""The Conjecturer: recognised text plus the image of the ink into structured claim records
(R-9, R-29). It may set no mark; it writes claims and questions.

The step from a reading to rows is the recognition library's (stevin_ink.items with the mathematics profile): the
prompt, the messages, the retry and the parsing are there. What is the workspace's stays here: the call through the
agents' model client, the question when two readings differ, the rows written to the page, the faults."""

from __future__ import annotations

from dataclasses import replace

from stevin_ink import MATHEMATICS, Context, Reading, Reply, Row
from stevin_ink import items as read_items

from agents.bus import PageBus, new_id
from agents.faults import fault
from agents.llm import sees_images
from agents.schemas import claims_of, parse_reading
from server.refs import REF_RE, refs_in
from server.store import reading

# The mathematics profile with this workspace's gates on a reply (agents/schemas.parse_reading).
PROFILE = replace(MATHEMATICS, parse=parse_reading)


class Caller:
    """The agents' model client as the library's caller: every call goes through agents/llm.py (the metering proxy,
    the ledger, consent, the reasoning setting), with the client's own sampling."""

    def __init__(self, llm, tag: str):
        self.llm, self.tag = llm, tag
        self.vision = sees_images(llm)

    async def complete(self, messages, *, image=None, mime="image/png", sampling=None) -> Reply:
        r = await self.llm.chat(messages, image_png=image, tag=self.tag,
                                **({"image_mime": mime} if image is not None and mime != "image/png" else {}))
        return Reply(r.get("content"), error=r.get("error"), model=r.get("model"), seconds=r.get("seconds"),
                     usage=r.get("usage"), data=r)


def context_of(page_claims: list[dict], known: list[dict] | None = None) -> Context:
    """The rows already on the page, and the typed texts held whole in the lasso, as the library takes them."""
    return Context(rows=[Row(c.get("ref"), c["short"], c["prose"]) for c in page_claims],
                   exact=[k["source"] for k in known or []])


class Answers:
    """Scripted answers for a headless run (in the UI they are tap choices, R-31)."""

    def __init__(self, spec: dict | None):
        self.spec = spec or {}

    def choose(self, question: str, options: list[str]) -> int | None:
        for rule in self.spec.get("questions", []):
            if rule.get("match", "") in question:
                return int(rule.get("choice", 0))
        d = self.spec.get("default_choice")
        return int(d) if d is not None else None

    def rule(self, claim: dict) -> dict:
        key = f"{claim.get('short', '')} {claim.get('prose', '')}".lower()
        for r in self.spec.get("claims", []):
            if r.get("match", "").lower() in key:
                return r
        return {}


async def _ask(llm, ink: Reading, context: Context, tag: str, log, settled: str | None = None) -> tuple[dict, dict | None]:
    """One Conjecturer call and its parsed reply, asked again once when the JSON is not of the required shape. A failed
    call is a fault the model client has logged already (agents/faults.py)."""
    got = await read_items(Caller(llm, tag), ink, profile=PROFILE, context=context, settled=settled,
                           log=lambda m: log(f"conjecturer: {m}"))
    r = got.reply.data if got.reply is not None else {"error": got.error}
    if got.unparsed is not None:
        fault("Conjecturer", f"its reply was not the JSON of the required shape, twice ({tag})", cls="service")
    return r, (claims_of(got) if got.ok else None)


async def read(bus: PageBus, llm, recognition: dict, page_claims: list[dict], answers: Answers, *, log=print) -> list[dict]:
    """Produce claim events for one recognition. Returns the appended claim events (possibly none)."""
    text = reading(recognition)
    typed = recognition.get("model") == "typed"          # typed with the text tool and read exactly (server/typed.py)
    png = await bus.render(recognition["strokeIds"]) if not typed and sees_images(llm) else None
    # the transcription whole (the writing and the drawing, as the record shows them); typed text is exact
    ink = Reading(kind=recognition.get("kind", "group"), text=text, exact=typed, image=png, mime="image/png")
    context = context_of(page_claims, recognition.get("known"))
    r, parsed = await _ask(llm, ink, context, "conjecturer", log)
    if parsed is None:
        return []

    if not parsed["agrees"] and parsed.get("disagreement"):     # R-29: ask before the record is written
        # whole, never cut: the difference is often one letter late in a long reading, and a cut at 120 characters
        # would remove it from both options ("BVC" against "BNC")
        options = [f"the transcription: {text}", f"the Conjecturer's reading: {parsed['reading']}", "neither"]
        q = await bus.append({"type": "question", "id": new_id("q"), "claimId": "", "author": "conjecturer",
                              "reason": "R-29 disagreement", "text": parsed["disagreement"], "options": options,
                              "recognitionId": recognition["id"]})
        choice = answers.choose(parsed["disagreement"], options)
        if choice is None:
            ev = await bus.wait_for(lambda m: m.get("type") == "answer" and m.get("questionId") == q["id"], 600)
            choice = ev.get("choice") if ev else None
        else:
            await bus.append({"type": "answer", "id": new_id("a"), "questionId": q["id"], "choice": choice, "author": "script"})
        log(f"conjecturer: disagreement -> choice {choice}")
        if choice is None or choice == 2:
            return []
        if choice == 0:
            # The transcription is right: the rows above were written from the other reading, so they are written again from
            # the transcription, without the image that misled the first call.
            r, parsed = await _ask(llm, ink, context, "conjecturer.record", log, settled=parsed["disagreement"])
            if parsed is None:
                return []
    return await _write_rows(bus, recognition, parsed, page_claims, r, log)


def answers_to(parsed: dict, page_claims: list[dict]) -> list[str]:
    """The exercises a lasso answers, so that an answer is not marked as a claim: those of
    the page's exercise rows that its reading or one of its rows names (w2, outside formulas). Its rows are then notes on
    them, the answer that Check answer checks, whatever kind the model gave them; a question stays a question. Code, not
    the model, decides it."""
    exercises = {c.get("ref") for c in page_claims if c.get("kind") == "exercise" and c.get("ref")}
    if not exercises:
        return []
    named = refs_in(parsed.get("reading") or "") + [r for c in parsed.get("claims") or [] for r in refs_in(c.get("prose") or "")]
    return list(dict.fromkeys(r for r in named if r in exercises))[:8]


def editing_whole(parsed: dict) -> list[dict]:
    """The rows of a reading, with an editing note whole (R-282): ink read as an editing note is that one note, its
    prose the whole reading. What it says the section's sentences should say ("introduce it with an overview of …",
    "add a short note on …") is the Chair's to write when it writes the section, never a question, a claim or another
    row over the same ink; the rows any of the reading's rows named are the note's. Code, not the model, decides it."""
    rows = parsed.get("claims") or []
    note = next((c for c in rows if c.get("kind") == "note" and c.get("editing")), None)
    if note is None or len(rows) == 1:
        return rows
    whole = " ".join((parsed.get("reading") or "").split()) or " ".join(c.get("prose") or "" for c in rows)
    named = [*(note.get("about") or []), *refs_in(whole),
             *(x for c in rows if c is not note for x in [*(c.get("about") or []), *(c.get("dependsOn") or [])])]
    return [{**note, "prose": whole, "about": list(dict.fromkeys(x for x in named if REF_RE.match(x)))}]


def free_name(short: str, taken: set[str]) -> str:
    """A row's short name, with the first free number after it when another row has it: "circle-2". The name is cut to
    make room for the number, never the number."""
    name, n = short, 2
    while name in taken:
        end = f"-{n}"
        name, n = short[:30 - len(end)].rstrip("-") + end, n + 1
    return name


async def _write_rows(bus: PageBus, recognition: dict, parsed: dict, page_claims: list[dict], r: dict, log) -> list[dict]:
    """The claim events of one reading, each on the recognition's ink, with short names unique on the page."""
    seconds, model = r["seconds"], r.get("model", "?")
    answering = answers_to(parsed, page_claims)
    if not answering:
        parsed = {**parsed, "claims": editing_whole(parsed)}
    if answering:
        log(f"conjecturer: an answer to {', '.join(answering)}: its rows are notes on {'it' if len(answering) == 1 else 'them'}")
    out = []
    taken = {c["short"] for c in page_claims}
    if hasattr(bus, "state"):                   # the page as it stands now: a reading takes a while
        taken |= {c.get("short") for c in (await bus.state()).get("claims") or []}
    for c in parsed["claims"]:
        short = free_name(c["short"], taken)
        taken.add(short)
        ev = {"type": "claim", "id": new_id("c"), "author": "conjecturer", "strokeIds": recognition["strokeIds"],
              "recognitionId": recognition["id"], "short": short, "prose": c["prose"], "symbols": c["symbols"],
              "dependsOn": c["dependsOn"], "kind": c["kind"], "buttons": c["buttons"], "reading": parsed["reading"],
              **({"defines": c["defines"]} if c.get("defines") else {}),
              **({"about": c["about"]} if c.get("kind") == "note" else {}),
              **({"editing": True} if c.get("kind") == "note" and c.get("editing") and not answering else {}),   # R-282
              **({"kind": "note", "buttons": [], "about": answering, "answers": answering} if answering and c["kind"] != "question" else {}),
              "model": model, "seconds": seconds}
        out.append(await bus.append(ev))
        log(f"conjecturer: claim {short}: {c['prose'][:90]}")
    return out


# ---- reading the ink with no recogniser (R-29) ----
# What the Conjecturer is told then is the library's (stevin_ink.mathematics.READ_INK, in `compose`).


# A lasso of handwriting where the model reads text only: what to do instead.
NO_HANDWRITING = ("not read: this installation's model reads text only, so it cannot read handwriting. Write it with the "
                  "text tool and lasso the typed text alone, or say it to the Chair")


async def read_ink(bus: PageBus, llm, lasso: dict, page_claims: list[dict], *, known: list[dict] | None = None,
                   log=print) -> tuple[dict, list[dict]]:
    """A lasso read by the Conjecturer from its image alone: its reading becomes the record (a `recognition` event of the
    page's model, which the recognition records) and the rows are written from it. Typed text held whole in the lasso comes as
    `known`, exact. A reading that fails ends as a recognition with the error, so the region stops showing work."""
    ids = lasso.get("strokeIds") or []
    base = {"type": "recognition", "id": new_id("r"), "lassoId": lasso["lassoId"], "strokeIds": ids, "author": "conjecturer",
            "prompt": "conjecturer", **({"known": known} if known else {})}
    if not sees_images(llm):                             # said at once, and how to go on, instead of a refused call
        log(f"conjecturer: lasso {lasso['lassoId']} not read: the model reads text only")
        return await bus.append({**base, "kind": "group", "error": NO_HANDWRITING}), []
    png = await bus.render(ids)
    if png is None:
        rec = await bus.append({**base, "kind": "group", "error": "the ink could not be rendered"})
        return rec, []
    r, parsed = await _ask(llm, Reading.of_image(png, "image/png"), context_of(page_claims, known), "conjecturer", log)
    if parsed is None:
        rec = await bus.append({**base, "kind": "group", "error": f"the Conjecturer could not read it: {r.get('error') or 'no reply of the required shape'}"})
        return rec, []
    kind = "diagram" if any(c["kind"] == "diagram" for c in parsed["claims"]) else ("expression" if len(parsed["claims"]) == 1 and "\n" not in parsed["reading"] else "group")
    rec = await bus.append({**base, "kind": kind, "text": parsed["reading"] or "(nothing legible)", "description": "", "model": r.get("model", "?"),
                            "machine": "the page's model", "seconds": r.get("seconds")})
    log(f"conjecturer: read the ink: {parsed['reading'][:90]!r}")
    return rec, await _write_rows(bus, rec, parsed, page_claims, r, log)
