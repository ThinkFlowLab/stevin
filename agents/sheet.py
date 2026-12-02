"""A cheat sheet for the prover, written by the capable model (R-196).

When the page's prover runs on a cheaper model than its planner (`prover_model`, server/config.CHEAP_ROLES), the cheap
model knows less Mathlib. So before each search, and again after a failure, the capable model (role `planner`) reads the
step and writes a short sheet: the Mathlib declarations the proof needs, the tactics, a sketch, the pitfalls. Its names
are checked by code against the pinned Mathlib (`kernel/mathlib_index`): a name's statement is the index's, never the
model's, and a name that does not exist is dropped with its nearest existing names offered. Published work on
distillation finds that a short, focused sheet beats longer ones, and that what the kernel can decide belongs in a tool,
not a prompt (agents/toolkit.py).
"""

from __future__ import annotations

import re

from agents.schemas import extract_json
from agents.views import marked

SHEET_CHARS = 16000         # the length the planner is asked to keep to; never a cut: the prover reads the sheet whole
MAX_DECLS = 16              # asked for in the prompt; every declaration written is kept
HEAD = ("A cheat sheet from the planner for this step. Every name under Declarations exists in the pinned Mathlib (or the "
        "plan's toolkit), its statement as Mathlib has it, and the helper lemmas below compile as written: paste them as "
        "they are. Follow the sketch, and keep its tactic lines as written (a `simp` narrowed to `simp only` loses what it "
        "needed), unless the compiler says otherwise.")


def parse(text: str) -> dict:
    """The sheet as the model wrote it, whole (the prover reads all of it; brevity is asked for in the prompt)."""
    d = extract_json(text or "") or {}
    if not isinstance(d, dict):
        return {}
    strs = lambda xs: [str(x).strip() for x in (xs or []) if isinstance(x, (str, int, float)) and str(x).strip()]
    decls = [{"name": str(x.get("name") or "").strip().strip("`"), "use": " ".join(str(x.get("use") or "").split())}
             for x in d.get("declarations") or [] if isinstance(x, dict) and x.get("name")]
    return {"declarations": decls, "tactics": strs(d.get("tactics")), "sketch": str(d.get("sketch") or "").strip(),
            "lemmas": str(d.get("lemmas") or "").strip(), "pitfalls": strs(d.get("pitfalls"))}


def own_names(lean: str) -> dict[str, str]:
    """{name: its declaration's first line} for what the step's own file declares: the page's definitions and the plan's
    notions above its theorem (else, named `Page.…`, they are dropped as "not in Mathlib", and the sheet tells the
    prover the opposite of the truth)."""
    from agents import lean_read, lean_shape as sh
    from kernel import outline
    if not lean:
        return {}
    lines = lean.splitlines()
    out = {}
    # each declaration as Lean's outline lists it (the async caller asked Lean first), said by the line of its keyword
    for c in sh.declarations(lean_read.cached(lean)):
        if c.get("name") and c.get("kw"):
            at = lean[:outline.char_at(lean, c["kw"][0])].count("\n")
            out[c["name"]] = " ".join(lines[at].split())
    return out


def check(sheet: dict, *, get, near, own: dict[str, str] | None = None) -> tuple[list[dict], list[dict]]:
    """(kept, dropped): each declaration with the index's statement, or with its own (`own`: {name: statement}, the
    toolkit's and the step's file's, named with or without `Page.`); a name that exists in none is dropped with up to
    three near names that do."""
    own = own or {}
    kept, dropped = [], []
    for d in sheet.get("declarations") or []:
        name = d["name"]
        bare = name[len("Page."):] if name.startswith("Page.") else name
        if bare in own:
            kept.append({**d, "statement": own[bare], "toolkit": True})
            continue
        row = get(name)
        if row:
            kept.append({**d, "statement": " ".join(str(row.get("statement") or "").split())})
            continue
        dropped.append({"name": name, "near": [r["name"] for r in (near(name) or [])][:3]})
    return kept, dropped


def render(sheet: dict, kept: list[dict], dropped: list[dict], head: str = HEAD) -> str:
    """The block the prover reads: the sketch, the helper lemmas in Lean, the declarations with Mathlib's statements, the
    tactics, the pitfalls, and what was dropped with the near names that exist. Whole: the prover practically gets one
    look at it; keeping it concise is the planner's obligation, asked for in its prompt.
    It writes the prover's sheet, dropping a lemma's `theorem <name>` by a rule on text (R-237) for showing only."""
    lines = [head]
    if sheet.get("sketch"):
        lines.append("Sketch:\n" + sheet["sketch"])
    if sheet.get("lemmas"):
        lines.append("Helper lemmas to state and prove in your file (they are not above it):\n```lean\n" + sheet["lemmas"] + "\n```")
    if kept:
        lines.append("Declarations:")
        for d in kept:
            st = re.sub(r"^theorem\s+\S+\s*", "", d["statement"])
            lines.append(f"- `{d['name']}`{' (the page or the toolkit)' if d.get('toolkit') else ''} : {st}" + (f" · {d['use']}" if d.get("use") else ""))
    if sheet.get("tactics"):
        lines.append("Tactics:\n" + "\n".join(f"- {t}" for t in sheet["tactics"]))
    if sheet.get("pitfalls"):
        lines.append("Pitfalls:\n" + "\n".join(f"- {p}" for p in sheet["pitfalls"]))
    if dropped:
        lines.append("Not in Mathlib, dropped: " + "; ".join(d["name"] + (f" (nearest: {', '.join(d['near'])})" if d["near"] else "")
                                                            for d in dropped))
    return "\n".join(lines)


async def write(llm, statement: dict, *, step_text: str = "", route: str = "", attempt: dict | None = None,
                toolkit: str = "", own: dict[str, str] | None = None, get=None, near=None, log=print, kernel=None,
                stubs: list[dict] | None = None, given_again: bool = False) -> dict:
    """{"text", "kept", "dropped", "cost"} or {} when the call failed or said nothing usable: the search goes on without
    a sheet, never waits on one. One call, no tools (a loop of lookups costs many times what the prover does); code
    checks the names after it. `attempt`: {"file", "message"}, the prover's last file and the compiler's last message
    after a failure. `given_again`: the prover is given that file and message again (a row's own search, told where the
    last one stopped); otherwise the sheet must carry whatever of it is worth keeping (`request`)."""
    if get is None or near is None:
        from kernel import mathlib_index
        get, near = get or mathlib_index.get, near or mathlib_index.near
    if kernel is not None and statement.get("lean"):
        from agents import lean_read
        await lean_read.outlines(kernel, [statement["lean"]])          # `own_names` reads it from Lean's outline
    messages = request(statement, step_text=step_text, route=route, attempt=attempt, toolkit=toolkit, given_again=given_again)
    r = await llm.chat(messages, tag="planner.sheet", temperature=0.2)
    if not r.get("content"):
        log(f"sheet: {statement.get('theorem')}: not written: {r.get('error')}"[:200])
        return {}
    cost = r.get("cost") or 0.0
    got = accept(r.get("content") or "", statement, own=own, get=get, near=near, log=log)
    if got and kernel is not None:
        got = await rescue(kernel, got, statement, own=own, get=get, near=near)
        # the sheet compiled, not only its names checked (else a helper lemma that does not compile is pasted as it
        # stands, and a sketch rests on a lemma the name check dropped); sent back once with what failed
        problems = await compile_check(kernel, statement, got, stubs=stubs)
        if problems:
            log(f"sheet: {statement.get('theorem')}: sent back: {'; '.join(problems)}"[:200])
            r2 = await llm.chat(revise_request(messages, r.get("content") or "", problems), tag="planner.sheet", temperature=0.2)
            cost += r2.get("cost") or 0.0
            again = accept(r2.get("content") or "", statement, own=own, get=get, near=near, log=log) if r2.get("content") else {}
            again = await rescue(kernel, again, statement, own=own, get=get, near=near) if again else again
            got = again or got
            if await compile_check(kernel, statement, got, stubs=stubs, names=False):
                got = without_lemmas(got, statement, own=own, get=get, near=near)
    return {**got, "cost": cost} if got else {}


async def rescue(kernel, got: dict, statement: dict, *, own=None, get, near) -> dict:
    """A name the pinned index lacks may still exist: Lean's core declares some the index does not hold
    (`not_forall`). The dropped names are looked up with `#check` in one compile; the
    ones Lean knows are kept, with Lean's statement."""
    names = [d["name"] for d in got.get("dropped") or [] if re.fullmatch(r"[A-Za-z_][\w'.]*", d["name"])]
    if not names:
        return got
    c = await kernel.compile("import Mathlib\n\n" + "\n".join(f"#check @{n}" for n in names) + "\n", [])
    known = {}
    for m in c.get("messages") or []:
        line = int(m.get("line") or 0) - 3
        if 0 <= line < len(names) and m.get("severity") in ("information", "info"):
            known[names[line]] = " ".join(str(m.get("text") or "").split()).split(" : ", 1)[-1]
        elif 0 <= line < len(names) and m.get("severity") == "error":
            known.pop(names[line], None)
    if not known:
        return got
    sheet = got.get("sheet") or {}
    kept, dropped = check(sheet, get=lambda n: {"statement": known[n]} if n in known else get(n), near=near,
                          own={**own_names(statement.get("lean") or ""), **(own or {})})
    return {**got, "text": render(sheet, kept, dropped), "kept": [d["name"] for d in kept], "dropped": dropped}


async def compile_check(kernel, statement: dict, got: dict, *, stubs: list[dict] | None = None, names: bool = True) -> list[str]:
    """What is wrong with an accepted sheet, by code: the names the check dropped (with the near ones), and its helper
    lemmas compiled where the prover pastes them, above the step's theorem (its proof `sorry`) and below the toolkit:
    failing. Their names are the planner's to choose (R-252). [] when nothing is."""
    from agents import assemble
    from agents.schemas import forbidden_tokens
    problems = []
    if names and got.get("dropped"):
        problems.append("these names are not in the pinned Mathlib: " + "; ".join(
            d["name"] + (f" (nearest that exist: {', '.join(d['near'])})" if d.get("near") else "") for d in got["dropped"]))
    lemmas = (got.get("sheet") or {}).get("lemmas") or ""
    if not lemmas.strip():
        return problems
    theorem, lean = statement["theorem"], statement["lean"]
    from agents import lean_read, lean_shape as sh
    await lean_read.outlines(kernel, [lemmas])       # read by Lean once: what follows asks the cache
    if bad := forbidden_tokens(lemmas):
        problems.append(f"the helper lemmas must be complete: no {', '.join(bad)}")
    from agents import lean_read
    from agents.search import theorem_parts
    await lean_read.outlines(kernel, [lean])
    try:
        pre, header, post = theorem_parts(lean, theorem)          # where Lean's parser places the theorem
    except ValueError:
        return problems
    rest = lean[len(pre):]
    file = pre + lemmas.strip() + "\n\n" + rest
    composed, extra, back = await assemble.with_stubs(kernel, file, list(stubs or []), lean, f"sheet {theorem}")
    c = await kernel.compile(composed, [], **extra)
    start = len(pre.splitlines()) + 1                              # the lemmas' lines in `file`
    end = start + len(lemmas.strip().splitlines())
    errs = [e for e in back([x for x in c.get("messages") or [] if x.get("severity") == "error"])
            if start <= int(e.get("line") or 0) < end]
    if errs:
        problems.append("the helper lemmas do not compile: " + "; ".join(
            f"line {int(e['line']) - start + 1} of `lemmas`: {' '.join(str(e.get('text')).split())}" for e in errs))
    return problems


def revise_request(messages: list[dict], reply: str, problems: list[str]) -> list[dict]:
    """The sheet's call once more, told what code found wrong with it."""
    return messages + [{"role": "assistant", "content": reply},
                       {"role": "user", "content": "Code checked your sheet:\n- " + "\n- ".join(problems)
                        + "\nFix these and reply with the whole JSON object again. Do not lean on a name that does not exist."}]


def without_lemmas(got: dict, statement: dict, *, own=None, get, near) -> dict:
    """A sheet whose helper lemmas still do not compile, without them: better none than a wrong one pasted as it stands."""
    sheet = {**(got.get("sheet") or {}), "lemmas": ""}
    sheet["pitfalls"] = list(sheet.get("pitfalls") or []) + ["the planner's helper lemmas did not compile and were left out"]
    kept, dropped = check(sheet, get=get, near=near, own={**own_names(statement.get("lean") or ""), **(own or {})})
    return {"text": render(sheet, kept, dropped), "kept": [d["name"] for d in kept], "dropped": dropped, "sheet": sheet}


def request(statement: dict, *, step_text: str = "", route: str = "", attempt: dict | None = None, toolkit: str = "",
            given_again: bool = False) -> list[dict]:
    """The sheet's call, as messages: what the capable model is given (agents/prover_bench.py writes it to a file).
    `given_again`: the attempt's head says the prover is given that file and the compiler's message again, which the
    prompt (`SHEET`) reads as: name its compiled helpers, do not copy them."""
    from agents.prompts import SHEET
    user = "\n\n".join(x for x in [
        "The step, as the prover must prove it:\n```lean\n" + statement["lean"].strip() + "\n```",
        f"In words: {step_text}" if step_text else "",
        route,
        ("The plan's toolkit, compiled above every file (use these by name):\n" + toolkit) if toolkit else "",
        attempt_told(attempt, given_again) if attempt else ""] if x)
    return [{"role": "system", "content": SHEET.format(chars=SHEET_CHARS)}, {"role": "user", "content": user}]


def attempt_told(attempt: dict, given_again: bool = False) -> str:
    """The failed attempt as the sheet's writer is told it: the prover's file and the compiler's message, or its reply
    in words when it gave no Lean (`declined`, `driver.last_attempt`), never shown as a file."""
    if attempt.get("declined"):
        return ("The prover's last attempt ended with a reply in words, with no Lean file (a hidden step's prover is told to "
                "reply so when it finds the step false as stated):\n" + (attempt.get("file") or "").strip()
                + (" The prover is given this reply again." if given_again else ""))
    return (("The prover's last attempt, which failed (the prover is given this file and the compiler's message again):"
             if given_again else "The prover's last attempt, which failed:") + "\n```lean\n" + (attempt.get("file") or "")
            + "\n```\nThe compiler's last message: " + (attempt.get("message") or ""))


ASK_CHARS = 3000            # an answer to one question: asked to be brief (a sheet costs what it says); never cut
ASK_HEAD = "The planner's answer to {what}. Every name under Declarations exists in the pinned Mathlib (or the toolkit or this file)."


def ask_request(statement: dict, question: str, *, file: str = "", message: str = "", toolkit: str = "", earlier: list[str] = ()) -> list[dict]:
    """The planner's call answering the prover's question (or code's, when the prover is stuck and did not ask), as
    messages: the step, the question, the prover's file and the compiler's message, the toolkit, what it was told before."""
    from agents.prompts import ASK
    user = "\n\n".join(x for x in [
        "The step, as the prover must prove it:\n```lean\n" + statement["lean"].strip() + "\n```",
        ("The plan's toolkit, compiled above every file (use these by name):\n" + toolkit) if toolkit else "",
        ("What the prover was told before (do not repeat it):\n" + "\n\n".join(earlier)) if earlier else "",
        "The prover's current file:\n```lean\n" + file + "\n```" if file else "",
        "The compiler's last message: " + message if message else "",
        "The prover asks: " + question] if x)
    return [{"role": "system", "content": ASK.format(chars=ASK_CHARS)}, {"role": "user", "content": user}]


def ask_accept(reply: str, statement: dict, *, what: str, own: dict[str, str] | None = None, get, near, log=print) -> dict:
    """An answer as the prover reads it: checked as a sheet is, under its own head and its own limit."""
    sheet = parse(reply)
    if not any(sheet.get(k) for k in ("declarations", "sketch", "lemmas", "tactics", "pitfalls")):
        return {}
    kept, dropped = check(sheet, get=get, near=near, own={**own_names(statement.get("lean") or ""), **(own or {})})
    text = render(sheet, kept, dropped, head=ASK_HEAD.format(what=what))
    return {"text": text, "kept": [d["name"] for d in kept], "dropped": dropped}


def accept(reply: str, statement: dict, *, own: dict[str, str] | None = None, get, near, log=print) -> dict:
    """What code makes of the model's reply: {"text", "kept", "dropped"}, or {} when it said nothing usable."""
    sheet = parse(reply)
    if not (sheet.get("declarations") or sheet.get("sketch")):
        return {}
    kept, dropped = check(sheet, get=get, near=near, own={**own_names(statement.get("lean") or ""), **(own or {})})
    if dropped:
        log(f"sheet: {statement.get('theorem')}: dropped, not in Mathlib: {', '.join(d['name'] for d in dropped)}"[:200])
    return {"text": render(sheet, kept, dropped), "kept": [d["name"] for d in kept], "dropped": dropped, "sheet": sheet}
