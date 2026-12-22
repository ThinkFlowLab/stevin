"""Proof search on a signed statement: short compile turns against the goal state, restart from the
proof file, helper lemmas cached, gates in code. Only the kernel decides: a clean
compile goes to /certify and the certificate event is what the mark rule reads."""

from __future__ import annotations

import asyncio
import hashlib
import re

import json

from agents import work
from agents import assemble, edits as edits_mod, leanfile, well_formed, faults, lean_read, lean_tools, lean_uses, page_lean
from agents.llm import may_edit
from agents.responses_api import APPLY_PATCH, NOT_APPLIED
from agents.tools import params, via_responses
from kernel import leanid, outline
from kernel.certificate import PERMITTED_AXIOM_SET as PERMITTED
from agents.views import marked, output_event
from agents.bus import PageBus, new_id
from agents.ledger import Budget, Ledger
from agents.prompts import PROVER_RULES
from agents.schemas import extract_lean, forbidden_tokens, has_lean

MODEL_ERRORS = 3        # calls in a row that came back without a reply before a search gives up on the model

IDLE_RESTART = 8


def module_key(claim: dict, statement: dict) -> str:
    """The kernel project one search's turns share (its stub modules built once): by the claim and the statement."""
    import hashlib
    return "s" + hashlib.sha256(f"{claim.get('id')}:{statement.get('id')}".encode()).hexdigest()[:20]


def turn_module(claim: dict, statement: dict) -> str:
    return "T" + module_key(claim, statement)[1:13].upper()


def theorem_command(lean: str, theorem: str) -> dict:
    """The command that declares `theorem` (as `theorem` or `lemma`, behind `open … in` or not), as Lean's parser read
    it (`agents/lean_read.py`: the async caller asked Lean first). ValueError when Lean reads no single such theorem
    with a value."""
    cmd = outline.declaring(lean_read.cached(lean), theorem, ("theorem", "lemma"))
    if cmd is None or not cmd.get("val") or not cmd.get("cmd"):
        raise ValueError(f"Lean's parser reads no single theorem {theorem} with a proof in the statement")
    return cmd


def theorem_parts(lean: str, theorem: str) -> tuple[str, str, str]:
    """(what stands before the theorem, its frozen header, what stands after it): the header is the command from its
    first token (a docstring, an attribute, `open … in` included) to the `:=` of its value, as Lean's parser places them,
    ended `:= by`, so that code can write a tactic proof under it. A universe list on the name, a `let … :=` or a default
    argument in the header, a header repeated in a comment: each is read as Lean reads it."""
    cmd = theorem_command(lean, theorem)
    # the command begins where the outline's `from` places it: `cmd` is the declaration's own span, which an
    # `open … in` stands before
    line, col = int(cmd["from"][0]), int(cmd["from"][1])
    a = len("".join(lean.splitlines(keepends=True)[:line - 1])) + col       # Lean's column counts characters
    v, e = outline.char_at(lean, cmd["val"][0]), outline.char_at(lean, cmd["cmd"][1])
    return lean[:a], lean[a:v].rstrip() + " := by", lean[e:]


def theorem_opens(lean: str, theorem: str) -> list[str]:
    """The `open`s the signed theorem's command is under (`open Real in theorem …`), each as a plain `open`: taken
    from what stands between where the outline's `from` places the command and its declaration's own span, which holds
    only `… in` combinators (`open`, `set_option`, `variable`, `include`); a `set_option … in` stays the theorem's
    alone. A rule on that span's text (R-237): Lean gives no span per combinator; what is written from it is compiled
    with the plan (`planner.judge`). Tests: tests/test_planner.py, scripts/public-lean.py over Mathlib."""
    cmd = theorem_command(lean, theorem)
    line, col = int(cmd["from"][0]), int(cmd["from"][1])
    a = len("".join(lean.splitlines(keepends=True)[:line - 1])) + col
    span = lean[a:outline.char_at(lean, cmd["cmd"][0])]
    return [f"open {m.group(1).strip()}" for m in re.finditer(r"\bopen\s+([\s\S]+?)\s+in\b", span)]


def frozen_header(lean: str, theorem: str) -> str:
    """The signed theorem's header, `… := by` (`theorem_parts`)."""
    return theorem_parts(lean, theorem)[1]


def scope_note(lines: list[str]) -> str:
    """What the prover is told when code dropped scope lines from its file."""
    said = ", ".join(f"`{l}`" for l in dict.fromkeys(lines))
    return ("Code writes `namespace Page`, `end Page` and the section markers itself, and every declaration is put inside "
            f"the page's namespace once; what your file wrote of them ({said}) was removed. Write only your declarations, "
            "with plain names.")


async def restore_header(kernel, candidate: str, lean: str, theorem: str, *, preludes: list[str] = ()) -> tuple[str, bool]:
    """The model's file with the frozen header of `lean`'s theorem in place of its own, if it changed it: (file,
    was_modified). Both are read by Lean's parser (`preludes`: the files whose macros the model's file uses), so a header
    kept in a comment while the real one changed is no header, and `lemma` for `theorem` is the same declaration. The
    model's proof, from its `:=` on, is kept as written; a file with no such theorem gets the header and `sorry`
    appended."""
    header = frozen_header(lean, theorem)
    got = (await lean_read.outlines(kernel, [candidate], {0: list(preludes)}))[0]
    cmd = outline.declaring(got, theorem, ("theorem", "lemma"))
    if cmd is None or not cmd.get("cmd"):
        return candidate.rstrip() + "\n\n" + header + "\n  sorry\n", True
    a, e = outline.char_at(candidate, cmd["cmd"][0]), outline.char_at(candidate, cmd["cmd"][1])
    head = header.removesuffix(" := by")
    if not cmd.get("val"):
        return candidate[:a] + header + "\n  sorry" + candidate[e:], True
    v = outline.char_at(candidate, cmd["val"][0])
    if " ".join(candidate[a:v].split()) == " ".join(head.split()):
        return candidate, False
    return candidate[:a] + head + " " + candidate[v:], True


# a compile's own failures that a second run may not have (`well_formed.RUN_FAILURES`); a timeout is the prover's to
# hear (its proof is too slow), not one of these
RUN_FAILURES = well_formed.RUN_FAILURES


def helper_lemmas(source: str, theorem: str, cmds: list[dict]) -> list[tuple[str, int, int, str, int]]:
    """(name, first line, last line, text, holes) of the `theorem`s and `lemma`s above the frozen theorem, as Lean's
    outline of `source` lists them (`cmds`): their names, where they begin and end, how many `sorry` and `admit` each
    has."""
    from agents import lean_shape as sh
    lines = source.splitlines()
    out = []
    for c in sh.theorems(cmds):
        if c.get("name") == theorem:
            break
        a, b = c["from"][0], c["to"][0]
        out.append((c["name"], a, b, leanfile._slice(lines, c["from"], c["to"]), int(c.get("holes") or 0)))
    return out


def compiled_helpers(source: str, theorem: str, errors: list[dict], axioms: dict[str, list[str]] | None = None,
                     *, stubs: bool = False, cmds: list[dict]) -> dict[str, str]:
    """The helpers above the theorem that compiled and are complete. Since files with `sorry` are compiled, a
    helper with no error may still rest on `sorry`: kept only when Lean's outline finds none in it and, where the
    kernel reported its axioms (`#print axioms` for every helper), they are the permitted ones (and `sorryAx` from a
    plan's stubs, R-91)."""
    err_lines = {int(e.get("line", 0)) for e in errors}
    allowed = PERMITTED | ({"sorryAx"} if stubs else set())
    out = {}
    for name, a, b, text, holes in helper_lemmas(source, theorem, cmds):
        if any(a <= l <= b for l in err_lines) or holes:
            continue
        if axioms is not None and not (name in axioms and set(axioms[name]) <= allowed):
            continue
        out[name] = text
    return out


PROVED_LEMMAS = 6           # proved claims of the page offered to one search
PROVED_CHARS = 8000         # and how much Lean of them, newest kept first


def proved_on_page(claims: list[dict], *, exclude: str = "", limit: int | None = PROVED_LEMMAS) -> list[dict]:
    """[{short, theorem, lean, solution}] for every claim of the page the kernel has accepted a proof of, newest first,
    except `exclude`; `limit` of them (None: all). The accepted file is on the record (`record.certificate.solution`); a
    claim without one is skipped."""
    out = []
    for c in claims:
        r = c.get("record") or {}
        cert, st = r.get("certificate") or {}, r.get("statement") or {}
        if c.get("id") == exclude or "proved" not in (c.get("marks") or []) or not cert.get("solution") or not st.get("theorem"):
            continue
        out.append({"short": c.get("short") or c["id"], "claimId": c["id"], "ref": c.get("ref"), "theorem": st["theorem"], "lean": st.get("lean") or "",
                    "solution": cert["solution"], "t0": int(cert.get("t0") or 0)})
    return sorted(out, key=lambda d: -d["t0"])[:limit]


# One statement of the page used as it stands, before any search: a row can restate a proved row with `midpoint ℝ A D`
# for `(1/2) • (A + D)`, and a prover shown the proved row may never use it. `apply` against the proved statement, every
# goal left closed by a hypothesis or by unfolding the notation.
PAGE_CLOSE = ("first | assumption | (subst_vars; simp only [midpoint_eq_smul_add, invOf_eq_inv]; norm_num) "
              "| simp_all [midpoint_eq_smul_add] | (norm_num [midpoint_eq_smul_add] at *; done)")
PAGE_CLOSE_TIMEOUT_S = 60


def page_tactic(theorem: str) -> str:
    return (f"first\n    | (apply {theorem} <;> ({PAGE_CLOSE}))\n"
            f"    | (intros; apply {theorem} <;> ({PAGE_CLOSE}))")


def page_closing(statement: dict, proved: dict, *, whole: bool) -> str:
    """The signed statement proved by one statement of the page: above it that statement as a stub (`whole=False`, the
    quick fit, a few seconds) or its accepted file (`whole=True`, what is compiled clean and certified)."""
    pre, header, _ = theorem_parts(statement["lean"], statement["theorem"])
    above = proved["solution"] if whole else proved["lean"]
    # both files are code's (a signed statement, a certified proof): the proved one as it stands, then this row's signed
    # sections it does not hold word for word, the statement's own lines above its theorem (after code's
    # `-- the statement`), and the theorem by the other one's name. Nothing is cut out of either file; a section of one
    # name in two wordings is a second declaration Lean refuses, so the fit fails and nothing is accepted
    missing = [b for s in page_lean.parse(statement["lean"])["sections"]
               if (b := page_lean.section(s["names"], s["decl"])) not in above]
    own_pre = pre.split(page_lean.STATEMENT, 1)[1].strip() if page_lean.STATEMENT in pre else ""
    head = above.rstrip()[:-len("end Page")].rstrip()
    return "\n\n".join([head, *missing, *([own_pre] if own_pre else []),
                         header + "\n  " + page_tactic(proved["theorem"])]) + "\n\nend Page\n"


async def close_from_page(bus: PageBus, kernel, claim: dict, statement: dict, proved: list[dict], *, progress=None, log=print,
                          later=None) -> dict | None:
    """Is the signed statement one the page has proved already, up to notation? Each proved statement is tried at once
    as a stub; the first that fits is compiled again with its accepted proof above, and that file goes through the whole
    certificate check against this row's signed statement (invariants 1 and 4: nothing of the other row is trusted).
    The accepted certificate, or None; with `later` (the driver's `certify_later`), its compiled event, the certificate
    in the background (R-272)."""
    from agents import tentative
    proved = [d for d in proved if d.get("lean") and d["theorem"] != statement["theorem"]
              and leanid.namespaced(d["lean"]) and leanid.namespaced(d.get("solution") or "")]
    if not proved or not leanid.namespaced(statement["lean"]):
        return None
    await lean_read.outlines(kernel, [statement["lean"]], log=log)
    if progress:
        await progress("Formaliser", f"is this already proved on the page? · {len(proved)} statements tried at once")
    name = statement["theorem"]
    fits = await asyncio.gather(*[kernel.compile(page_closing(statement, d, whole=False), [name], timeout_s=PAGE_CLOSE_TIMEOUT_S) for d in proved])
    for d, c in zip(proved, fits):
        if any(m.get("severity") == "error" for m in c.get("messages") or []) or name not in (c.get("axioms") or {}):
            continue
        source = page_closing(statement, d, whole=True)
        if forbidden_tokens(source):
            continue
        again = await kernel.compile(source, [name])
        axioms = set((again.get("axioms") or {}).get(name, ["?"]))
        if any(m.get("severity") == "error" for m in again.get("messages") or []) or not axioms <= PERMITTED:
            log(f"{claim['short']}: fits {d['short']}, but with its proof above it does not compile clean")
            continue
        if progress:
            await progress("Formaliser", f"proved on this page already as {d.get('ref') or d['short']} · certificate check"
                           + (" in the background" if later is not None else ""))
        shown = [(d.get("short") or d["theorem"], d.get("solution") or d["lean"])]
        bad = None
        if later is not None:
            bad, _ = await well_formed.put_together_refusal(kernel, statement, source, parts=shown)
        if bad is not None:
            cert = await bus.append(tentative.certificate_event(claim, statement, bad, solution=source, axioms=axioms,
                                                                extra={"fromPage": d.get("ref") or d["short"]}))
        else:
            cert = await tentative.certified(
                later, bus, claim, statement, solution=source, axioms=axioms,
                inline=lambda: well_formed.certify_put_together(kernel, statement, source, parts=shown),
                check=lambda background: well_formed.certify_whole(kernel, statement, source, background=background),
                extra={"fromPage": d.get("ref") or d["short"]}, note=f"proved on this page already as {d.get('ref') or d['short']}",
                log=log)
        if not is_compiled(cert):
            log(f"{claim['short']}: proved on this page already as {d['short']}; the certificate check " + ("passed" if cert["accepted"] else "refused it"))
        if proved_by(cert):
            return cert
    return None


PROVED_TOTAL = 16000       # characters of proved rows offered to one search, pasted proofs and statements together


def proved_text(d: dict) -> str:
    """A proved row as the prover is shown it to paste: the declarations of its accepted proof, its helpers and its
    theorem with the proof, without the page's frame and the page's definitions (`leanfile.declarations`)."""
    return leanfile.declarations(d["solution"]).strip()


def rests_on_more(d: dict, own: str) -> bool:
    """Whether a proved row's accepted proof was accepted under a page definition that the searched statement `own`
    does not sign in the same words. Its declarations, pasted without the frame, would name a definition the prover's
    file does not have; it goes by its statement instead, whose definition sections the turn's `Defs` module carries
    (`assemble.compose_modules`), or is left out by `assemble.compatible` when it words one of the row's own otherwise.
    The sections are code's own format (R-235), compared as `compatible` compares them."""
    if not own or not leanid.namespaced(own):
        return False
    mine = {page_lean.normal(s["decl"]) for s in page_lean.parse(own)["sections"]}
    p = leanfile.known(d["solution"])
    theirs = p.scope if p is not None else page_lean.parse(d["solution"])["sections"]
    return any(page_lean.normal(s["decl"]) not in mine for s in theirs)


def split_proved(proved: list[dict], *, named: list[str] = (), total: int = PROVED_TOTAL,
                 chars: int = PROVED_CHARS, own: str = "") -> tuple[list[dict], list[dict], list[dict]]:
    """(pasted, by statement, left out) of the page's proved rows for one search on the signed file `own`. The rows the
    row itself names (its prose, its notes, its dependencies: `named`, claim ids) come first and always go, even past
    `total`; then the newest. A row goes as its accepted proof's declarations (`proved_text`, what `proved_block` shows)
    while they stay within `chars` and rest on no definition `own` lacks (`rests_on_more`), else as its signed statement,
    a stub above the prover's file, used by name and put together with its proof afterwards (R-91's assembly); the rest,
    past `total`, are left out and named in one line: nothing is dropped without a word."""
    order = {cid: i for i, cid in enumerate(named)}
    rows = sorted(proved, key=lambda d: (order.get(d.get("claimId"), len(order)), -int(d.get("t0") or 0)))
    pasted, stubs, left = [], [], []
    pasted_used = used = 0
    for d in rows:
        must = d.get("claimId") in order
        body = "" if rests_on_more(d, own) else proved_text(d)
        stub = assemble.stub_of(d.get("lean") or "")
        # every proved row reaches the prover, as its proof while the pasted proofs fit `chars`, else as its statement,
        # used by name (a stub is not a cut: the prover needs the statement, code puts the proof together); `total`
        # leaves no row out
        if body and pasted_used + len(body) <= chars:
            pasted.append(d)
            pasted_used += len(body)
            used += len(body)
        elif stub and d.get("claimId"):
            stubs.append({"claimId": d["claimId"], "ref": d.get("ref"), "theorem": d["theorem"], "lean": d["lean"], "proved": True})
            used += len(stub)
        else:
            left.append(d)
    return pasted, stubs, left


def proved_block(proved: list[dict], *, chars: int = PROVED_CHARS, left: list[dict] = ()) -> str:
    """What the page has already proved, as Lean the prover may paste into its file.

    A search that sees only Mathlib and what it has written itself proves each step of a decomposed page and then
    re-derives every one of them inside the next. Each block is the declarations of the proof the kernel accepted for
    that claim (`proved_text`): its helpers and its theorem with the proof, without the page's frame and the page's
    definitions, which code writes around the prover's file (R-235); a row that rests on a definition the searched
    statement lacks goes by its statement instead (`split_proved`).

    This trusts nothing. A pasted lemma is ordinary text in the new solution file: it is elaborated again, and the whole
    file goes through the same certificate check against the new claim's signed statement, so a lemma that did not hold
    could not compile there (invariant 1). The gain is that it compiled once already."""
    parts, used = [], 0
    for d in proved:
        body = proved_text(d)
        if not body or used + len(body) > chars:
            continue
        used += len(body)
        parts.append(f"-- {d['short']} (`{d['theorem']}`), accepted by the kernel on this page:\n{body}")
    out = []
    if parts:
        out.append("Already proved on this page and accepted by the kernel. Paste any of these into your file, above the frozen "
                   "theorem, and use them; rename one if its name clashes. They are re-checked with your proof, like everything "
                   "else you write:\n```lean\n" + "\n\n".join(parts) + "\n```")
    if left:
        out.append(left_line(left))
    return "\n\n".join(out)


def left_line(left: list[dict]) -> str:
    """The proved rows not given to a search, named so that nothing is dropped without a word."""
    return (f"{len(left)} more proved row{'s' if len(left) != 1 else ''} of this page not shown here: "
            + ", ".join(d.get("ref") or d["short"] for d in left) + ".")


def stubs_note(stubs: list[dict], theorem: str) -> str:
    """What the prover is told of the stubs (R-91): statements it may use by name and must not write itself; the plan's
    earlier steps, and proved rows of the page too long to paste."""
    stubs = [s for s in stubs or [] if not s.get("toolkit")]      # the plan's toolkit is told by its listing (agents/toolkit.py)
    if not stubs:
        return ""
    steps = [s for s in stubs if not s.get("proved")]
    done = [s for s in stubs if s.get("proved")]
    parts = []
    if steps:
        parts.append("The signed statements of the earlier steps of this plan stand above your file; the verifier puts them "
                     "there. Each is proved separately:\n```lean\n" + assemble.stub_block(steps) + "\n```")
    if done:
        parts.append("These statements are already proved on this page and accepted by the kernel; they stand above your file, "
                     "the verifier puts them there, and their accepted proofs are put in when yours is checked:\n```lean\n"
                     + assemble.stub_block(done) + "\n```")
    return ("\n\n".join(parts) + "\n\nUse any of them by name as a lemma, and do not restate them. Name your own helper lemmas "
            "as you like, except by a name Mathlib already has: code keeps them apart from the other steps' when the proofs "
            "are put together.")


DECLINED = ", declined"      # the end of the `tool` of a prover's reply in words, kept as an output (`is_decline`)


def is_compiled(ev: dict | None) -> bool:
    """A search that ended in a file the kernel compiled clean, its certificate pending (R-272)."""
    return bool(ev) and ev.get("type") == "search" and ev.get("status") == "compiled"


def proved_by(ev: dict | None) -> bool:
    """What a search or a closing stage returned proves the statement: an accepted certificate, or a compiled file whose
    certificate is pending (R-272)."""
    return bool(ev) and (ev.get("type") == "certificate" and bool(ev.get("accepted")) or is_compiled(ev))


def is_decline(ev: dict | None) -> bool:
    """Whether a kept output is a prover's reply with no Lean in it (a decline), never a file: code's own label on the
    output it wrote (`search`)."""
    return bool(ev) and ev.get("type", "output") == "output" and str(ev.get("tool") or "").endswith(DECLINED)


UNREAD_TURNS = 2            # turns in a row whose file Lean printed no outline for, after which a search stops
FILE_MAX = 2**20            # bytes of one reply's file, or of its words where it has none: past it the reply is a
                            # model that ran on, never a proof (the largest proof file recorded is 136 kB), and a quarter
                            # of what the kernel service takes in one request
GAVE_UP = 5                 # turns in a row of `sorry` (or another forbidden token) after which a search stops
ASK_AT = 3                  # turns in a row without progress after which code asks the planner for the prover
ASK_MARK = re.compile(r"^\s*ASK PLANNER:\s*(.+)", re.M | re.S)
ASK_NOTE = ("If you are stuck (a lemma you need, a Mathlib name you cannot find, the way past an error), you may ask the "
            "planner, a stronger model: reply with a line `ASK PLANNER: <your question>` and no Lean file. Its answer is added "
            "to what you see. You may ask {n} time{s} in this search; a question costs a turn.")

def _in_mathlib(name: str) -> bool:
    """Whether the pinned Mathlib declares `name` (kernel/mathlib_index); False when the index cannot say."""
    try:
        from kernel import mathlib_index
        return bool(mathlib_index.get(name))
    except Exception:  # noqa: BLE001
        return False


def gave_up_note(cmds: list[dict], theorem: str, turns: int, bad: list[str]) -> str:
    """Why a search stopped after GAVE_UP refused turns, in the page's words: the prover declined (its file is the
    statement alone), or it left named steps unproved (a prover may answer in prose that it cannot, or prove the helpers
    and leave the main theorem `sorry`). `cmds`: Lean's outline of its last file."""
    from agents import lean_shape as sh
    left = [c["name"] for c in sh.theorems(cmds) if c.get("holes")]
    others = [c["name"] for c in sh.theorems(cmds) if c.get("name") != theorem]
    if "sorry" in bad and left and others:
        return (f"the prover gave up: {turns} turns in a row it left {', '.join(left[:4])} unproved (sorry); "
                f"{len(others)} helper lemma{'s' if len(others) != 1 else ''} around it; a finer breakdown of the step may help")
    if "sorry" in bad:
        return f"the prover gave up: {turns} turns in a row it wrote no proof (it declined, or left the statement as it stands)"
    return f"the prover gave up: {turns} turns in a row it wrote {', '.join(bad)} instead of a proof"


# The prover's edit turns: with `edits`, a compile turn that has a current file
# may change it with the edit tool in the model's trained form (the str_replace contract, or apply_patch on the Responses
# API) instead of writing it whole; code applies the edits to the current file, and the turn goes on as a whole file would.
EDIT_TOOL = {"type": "function", "function": {"name": "str_replace", "description":
             "Change the current proof file: old_str must be its text exactly as it stands (spaces and line breaks count), "
             "occurring once; new_str replaces it (empty to delete). Several calls in one reply are applied in order.",
             "parameters": params(("old_str", "new_str"), path="The file: current.", old_str="Text of the current file, once.",
                                  new_str="What replaces it.")}}
EDIT_NOTE = ("\n\nInstead of the whole file you may send only the changes to the current file, with your edit tool (several "
             "calls in one reply, applied in order); send the whole file when most of it changes.")


def apply_edits(base: str, calls: list[dict]) -> tuple[str | None, list[str]]:
    """The current file with a turn's edits applied in order, and each call's answer; None when one did not apply (then
    none of them is: the turn changes nothing)."""
    cur, out = base, []
    for c in calls:
        try:
            args = json.loads(c.get("arguments") or "{}")
        except ValueError:
            args = None
        if not isinstance(args, dict):
            new, why = None, "its arguments are not a JSON object"
        elif c.get("name") == APPLY_PATCH or "diff" in args:
            new, why = edits_mod.apply_v4a(cur, str(args.get("diff") or ""))
        elif c.get("name") == "str_replace" or "old_str" in args:
            new, why = edits_mod.str_replace(cur, args.get("old_str") if isinstance(args.get("old_str"), str) else "",
                                             args.get("new_str") if isinstance(args.get("new_str"), str) else None)
        else:
            new, why = None, f"there is no tool {c.get('name')}"
        if new is None:
            out.append(f"{NOT_APPLIED} {why}")
            out += [f"{NOT_APPLIED} an earlier edit of this reply was not applied."] * (len(calls) - len(out))
            return None, out
        cur = new
        out.append("Applied.")
    return cur, out


def fresh_context(statement: dict, cache: dict[str, str], current: str | None, last_message: str | None, lemmas: str = "",
                  proved: str = "", notes: str = "", stubs: list[dict] | None = None, route: str = "", sheet: str = "") -> list[dict]:
    """The prover's context at the first turn and after each restart. A statement in the page's namespace is shown
    without the frame, which code writes (R-235): its signed definitions, then its theorem (`page_lean.unframed`).
    `current`: the file the prover goes on from, as its edits apply to it (a file code wrote is passed without its frame,
    `leanfile.declarations`)."""
    header = statement["lean"]
    if leanid.namespaced(header):
        sys_msg = (f"You are proving a Lean 4 theorem over Mathlib.\n{PROVER_RULES}\n\nThe frozen statement: the page's "
                   "definitions as signed, then the theorem. Code writes the definitions and the page's frame around every "
                   f"file you return:\n```lean\n{page_lean.unframed(header)}```")
    else:
        sys_msg = (f"You are proving a Lean 4 theorem over Mathlib.\n{PROVER_RULES}\n\nThe frozen statement (file as given):\n```lean\n{header}```")
    parts = [notes] if notes else []             # the mathematician's notes for this row (a hint, a route), a proposal only
    if leanid.namespaced(header):                # the page's namespace (R-155): its names, and the Mathlib names they hide
        hidden = list(statement.get("shadows") or [])
        # the page's frame is code's (R-235): the model is asked for its declarations only, as `scope_note` tells it
        parts.append("The file is inside `namespace Page`, after the page's definitions (signed, frozen with the statement). "
                     "Code writes the page's frame around every file you return (`import Mathlib`, `namespace Page`, the page's "
                     "definitions as signed, `end Page`): the whole file you return is your declarations only, your helper lemmas "
                     "above the theorem; never restate or change the page's definitions."
                     + (f" The page's {', '.join(f'`{n}`' for n in hidden)} hide Mathlib's of the same name: a bare "
                        f"`{hidden[0]}` here is the page's; write Mathlib's in full (`_root_.{hidden[0]}`)." if hidden else ""))
    if route:
        parts.append(route)                      # the argument behind the row, in words (context.route_block)
    if sheet:
        parts.append(sheet)                      # the capable model's cheat sheet for a cheaper prover (agents/sheet.py)
    if stubs:
        parts.append(stubs_note(stubs, statement["theorem"]))     # the plan's earlier steps, signed, not yet proved (R-91)
    if lemmas:
        parts.append(lemmas)                     # the Lemma retriever's: declarations that exist in the pinned Mathlib
    if proved:
        parts.append(proved)                     # and the page's own, accepted by the kernel (proved_block)
    if cache:
        parts.append("Helper lemmas that compiled earlier, kept verbatim:\n```lean\n" + "\n\n".join(cache.values()) + "\n```")
    if current:
        parts.append("Current proof file:\n```lean\n" + current + "```")
    if last_message:
        parts.append("Compiler's last message:\n" + last_message)      # whole
    parts.append("Return the whole file, the proof as far as you can take it.")
    return [{"role": "system", "content": sys_msg}, {"role": "user", "content": "\n\n".join(parts)}]


def with_traces(composed: str) -> tuple[str, int, int]:
    """The file with `trace_state` before each `sorry`, so that the goal there comes back (as lean.try does), and where
    the lines it added stand: (file, the line after which lines were added, how many)."""
    from agents.lean_tools import prepared
    text = prepared(composed)
    lines, before = composed.splitlines(), text.splitlines()
    at = max((i for i, l in enumerate(lines, 1) if l.startswith("import ")), default=0)
    return text, at, max(0, len(before) - len(lines))


def untraced(messages: list[dict], at: int, extra: int) -> list[dict]:
    """Compile messages back on the lines of the file before `with_traces`."""
    if not extra:
        return list(messages)
    return [{**m, "line": int(m.get("line") or 0) - extra} if int(m.get("line") or 0) > at + extra else m for m in messages]


NO_GOALS = re.compile(r"^no goals to be (?:solved|proved)\b", re.IGNORECASE)
SEPARATOR = re.compile(r"\s*(?:<;>|;)\s*$")


def spanned(m: dict) -> dict:
    """A message with the width of Lean's span on its line (`width`), when the span starts and ends on one line; taken
    before the lines are mapped back to the prover's file, which moves `line` and leaves the columns."""
    line, end = int(m.get("line") or 0), int(m.get("end_line") or 0)
    col, end_col = int(m.get("col") or 0), int(m.get("end_col") or 0)
    return {**m, "width": end_col - col} if line and end == line and end_col > col else m


def no_goals_repair(text: str, errors: list[dict]) -> tuple[str, list[str]] | None:
    """The file with every tactic Lean said ran with no goals left deleted, at the span Lean gave (`spanned`), with the
    `;` or `<;>` that joined it to the tactic before, and its line when nothing else is left on it. Code's repair of a
    mistake the prover is slow to mend (test2/1: one `ring_nf` after a closed goal, seven turns). None when no error
    qualifies. Only a proposal: the repaired file is compiled like any other, and Lean judges it."""
    spans = sorted({(int(e["line"]), int(e["col"]), int(e["width"])) for e in errors
                    if NO_GOALS.match(str(e.get("text") or "")) and e.get("width") and int(e.get("line") or 0) > 0},
                   reverse=True)
    lines = text.split("\n")
    removed: list[str] = []
    for line, col, width in spans:
        if line > len(lines) or col + width > len(lines[line - 1]):
            return None
        row = lines[line - 1]
        gone = row[col:col + width]
        if not gone.strip():
            return None
        before, after = row[:col], row[col + width:]
        if SEPARATOR.search(before):
            before = SEPARATOR.sub("", before)
        elif not before.strip():
            after = re.sub(r"^\s*(?:<;>|;)\s*", "", after)
        removed.append(f"`{gone.strip()}` (line {line})")
        if not before.strip() and not after.strip():
            del lines[line - 1]
        else:
            lines[line - 1] = before + after
    if not removed:
        return None
    return "\n".join(lines), removed[::-1]


class Once:
    """The kernel, with each compile's answer kept for the search: Lean says the same of the same file, so a file sent
    again is not compiled again. A run that failed on its own (`infra`) is not kept. Everything else is the kernel's."""

    def __init__(self, kernel):
        self.kernel = kernel
        self.answers: dict[str, dict] = {}

    def __getattr__(self, name):
        return getattr(self.kernel, name)

    async def compile(self, source, names=None, *args, **kw):
        key = json.dumps([source, names, args, kw], sort_keys=True, default=str)
        if key in self.answers:
            return self.answers[key]
        c = await self.kernel.compile(source, names, *args, **kw)
        if not c.get("infra"):
            self.answers[key] = c
        return c


def resent_note(turn: int, said: str) -> str:
    return (f"This file is the same as the one you sent at turn {turn}, so it was not compiled again. What the compiler "
            f"said of it then:\n\n{said}\n\nChange the file where those errors are; sending it unchanged again gives the same errors.")


def format_errors(errors: list[dict]) -> str:
    if not errors:
        return "No errors."
    # every error, whole: the prover has no tools and practically one look
    return "Compiler errors:\n" + "\n\n".join(f"line {e['line']}:{e['col']}: {e['text']}" for e in errors)


async def search(bus: PageBus, llm, kernel, ledger: Ledger, claim: dict, statement: dict, *, max_turns: int = 40,
                 log=print, lemmas: str = "", proved: str = "", notes: str = "", stubs: list[dict] | None = None,
                 own_names: bool = False, taken: frozenset = frozenset(), facts=None, start: str | None = None, on_turn=None, turn_key: str | None = None,
                 route: str = "", briefing: dict | None = None, repair=None, negation: bool = False,
                 left_out: list[dict] | None = None, certify: bool = True, sheet: str = "", ask=None, asks: int = 0,
                 prover_asks: bool = False, edits: bool = True, whole_after_refusal: bool = False,
                 decline_ends: bool = False, restart: bool = True, certify_later=None) -> dict | None:
    """Returns the certificate event if the kernel accepted a proof; the `search` event of a conditional proof when
    `stubs` were given and the proof used some (R-91); else None (a stopped search event is appended). `own_names`:
    the file may not restate a stub or take another step's name (a row of a plan, whose proof is put together with
    others; its helpers' names are its own, R-252). `start`: a
    file to begin from (an assembly the kernel refused). `on_turn(turn, declined=False)`: awaited after every turn, with
    `declined` on a turn whose reply had no Lean (the driver starts the
    refutation from it). `turn_key`: whose turns these are in the ledger, the row's own by default; the refutation counts
    its turns apart, so that it is not starved by the proof search it runs beside. `briefing`: {"tools", "calls"}, the
    tools the first turn and every turn after a restart may use before writing the file (R-79: the
    compile turns in between have none). `repair`: errors -> (text, record), the name check appended to the compiler's
    message (lean_tools.repair_names by default; tests pass their own). `left_out`: [{ref, names}], the stubs
    `assemble.compatible` left out; every `search` record carries them as `leftOut`, for the row's small print.
    `certify` false: a hidden step of a tree (agents/tree.py), which compiles and is never certified on its own: a clean
    compile ends the search with a `search` record of status "closed" carrying the file (invariant 1: only the parent's
    assembled proof goes to the certificate check). `ask(question, file, message, who)` -> the planner's answer or "":
    at most `asks` times, when the prover asks (`prover_asks`: it is told it may, by `ASK PLANNER: …`) or, without
    `prover_asks`, when code sees ASK_AT turns in a row without progress; every answer stays in the prover's context.
    `decline_ends`: the first reply with no Lean ends the search, as on the negation, and the search returns its
    `stopped` event, whose `declined` holds the words (a hidden step, whose prover is told that a step it finds false is
    said so in words: the tree attacks the step with them, `tree.Tree._run`, and the sheet's writer and the planner read
    them, `driver.last_attempt`).
    `whole_after_refusal` (off; to be measured before any default): after a
    refused edit the next turn is offered no edit tool and asked for the whole file; the refusal still counts.
    `edits` (on by default; a cheap model is offered no edit tool unless the gear allows it, llm.may_edit): a compile
    turn with a current file may send edits to it instead of the whole file (EDIT_TOOL, or apply_patch on the Responses
    API); a refused edit is a spent turn, nothing compiled; the whole file stays allowed.
    `restart` false: one context, as a row's and a step's search run now (`agents/contexts.py`): IDLE_RESTART turns
    without progress stop it ("no progress in … turns") instead of restarting it, and the caller opens the next context.
    `certify_later(event)`: a clean compile with the permitted axioms ends the search at once with a `search` event of
    status "compiled" carrying the file (a tentative proof, R-272), which the caller certifies in the background;
    without it, the certificate check runs here and a refusal is told to the prover."""
    if repair is None:
        from agents.lean_tools import repair_names as repair
    theorem = statement["theorem"]
    kernel = kernel if isinstance(kernel, Once) else Once(kernel)
    stubs = list(stubs or [])
    # the statement and the stubs, read by Lean once: the header, the stubs the prover is shown (`stubs_note`)
    await lean_read.outlines(kernel, [statement["lean"], *assemble.stub_texts(stubs)], log=log)
    header = frozen_header(statement["lean"], theorem)
    signed = assemble.signed_names(statement["lean"], theorem)   # the signed preamble's names are not the prover's helpers
    own_names = own_names or bool(stubs)
    cache: dict[str, str] = {}
    told: list[str] = []                     # the planner's answers (ask), kept through every restart beside the sheet
    asks_left = asks if ask else 0
    if asks_left and prover_asks:
        notes = "\n\n".join(x for x in (notes, ASK_NOTE.format(n=asks_left, s="" if asks_left == 1 else "s")) if x)

    def helped() -> str:
        return "\n\n".join(x for x in (sheet, *told) if x)

    async def consult(question: str, file: str, message: str, who: str) -> str:
        nonlocal asks_left
        asks_left -= 1
        try:
            got = await ask(question, file, message, who) or ""
        except Exception as e:  # noqa: BLE001  (an answer that failed is no answer; the search goes on)
            log(f"search: {claim['short']}: the planner's answer failed: {e!r}"[:200])
            got = ""
        if got:
            told.append(got)
        await progress("running", turn, f"asked the planner ({who}): {question[:120]}" + ("" if got else " · no answer"))
        return got
    framed = leanid.namespaced(statement["lean"])
    # a file code wrote (an assembly the kernel refused, an earlier proof) is shown without the page's frame, as the
    # statement is; what the prover is shown as its file is what its edits apply to (`mine`)
    shown = leanfile.declarations(start) if start and framed else start
    context = fresh_context(statement, cache, shown, None, lemmas, proved, notes, stubs, route, helped())
    best = 10**9
    gave_up = 0                              # turns in a row whose file was refused for `sorry` or another forbidden token
    whole_next = False                       # the next turn asked for the whole file after a refused edit
    idle = 0
    restarts = 0
    current = start or statement["lean"]
    # the model's own file, as it wrote it: code restores the frozen header and the page's definitions
    # into what it compiles (`current`), but the model sees only what it wrote, so its edits apply to `mine` and every line
    # number it reads is a line of `mine`; before its first file, what it was shown: the file it starts from, else the
    # statement, each without the frame
    mine = shown if start else page_lean.unframed(statement["lean"]) if framed else current
    last_msg = ""
    spent = {"tokens": 0, "cost": 0.0}       # this search's own calls; other jobs run concurrently on the same ledger
    fresh = True                             # the context was just made: the briefing turn's (turn 1, after a restart)
    restarted_on: tuple | None = None        # the first error the last restart was made on: its first line, where it stood
    names_record: list[dict] = []

    class _Spent:
        @staticmethod
        def add(r: dict) -> None:
            u = r.get("usage") or {}
            spent["tokens"] += int(u.get("prompt_tokens", 0) or 0) + int(u.get("completion_tokens", 0) or 0)
            spent["cost"] += float(r.get("cost", 0.0) or 0.0)

    async def brief(context: list[dict]) -> tuple[dict, list[dict]]:
        """The briefing turn: the same request, with the tools to look names and rows up first; the reply is the file. The
        compile turns after it go on from the fresh context, the briefing's findings in it as text (no tool messages: the
        compile turns are offered no tools)."""
        from agents.prompts import PROVER_BRIEFING
        from agents.tools import run_with_tools
        calls = int(briefing.get("calls", 6))
        msgs = [{**context[0], "content": context[0]["content"] + "\n\n" + PROVER_BRIEFING.format(calls=calls)}, *context[1:]]
        n0 = len(msgs)
        r, why = await run_with_tools(llm, msgs, list(briefing.get("tools") or []), tag="prover", spent=_Spent,
                                      lean_calls=calls, page_calls=calls, paper_calls=calls, log=log, retries=0,
                                      reasoning={"enabled": False})
        found = [m["content"] for m in msgs[n0:] if m.get("role") in ("tool", "user") and m.get("content")]
        if r is None:
            r = {"content": None, "error": why}
        if not found:
            return r, context
        looked = "What you looked up before writing the file (the briefing turn):\n" + "\n\n".join(found)   # whole
        return r, [context[0], {**context[1], "content": context[1]["content"] + "\n\n" + looked}]

    async def progress(status: str, turn: int, note: str, **extra) -> dict:
        ev = await bus.append({"type": "search", "id": new_id("se"), "claimId": claim["id"], "statementId": statement["id"],
                               "author": "formaliser", "status": status, "turn": turn, "maxTurns": max_turns,
                               "lastMessage": last_msg, "note": note,
                               "tokens": spent["tokens"], "cost": round(spent["cost"], 4),
                               **({"leftOut": left_out} if left_out else {}), **extra})
        if status == "running" and work.current() in ("proof", "negation"):     # the row's overview (R-291)
            await work.note(work.current(), "running", turn=turn, of=max_turns, note=note[:200], **work.where())
        return ev

    async def working(text: str) -> None:
        """What the formal lane is waiting for, while it waits (invariant 8: every wait left is on the page, with the
        agent, the stage and the seconds elapsed). The driver opens one note when the search starts, and this lane's own
        `search` record ends it (marks.LANE_ENDS) — so without more, from the second turn on a search has no note at all
        and the strip counts no agent at work while searches queue behind a long compile. One note per wait re-opens
        it."""
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim["id"], "author": "Formaliser",
                          "agent": "Formaliser", "lane": "formal", "text": text, "done": False})

    unread = 0                               # turns in a row whose file Lean printed no outline for

    async def spent_turn(line: str, told: str, said: list[dict]) -> bool:
        """A turn whose reply is no file to compile: the prover is told why and writes the whole file again, at most
        UNREAD_TURNS such turns in a row; False past that, and the search stops."""
        nonlocal unread, context, last_msg, whole_next
        if unread >= UNREAD_TURNS:
            return False
        unread += 1
        whole_next = True
        last_msg = line[:300]
        await progress("running", turn, last_msg[:160])
        if on_turn:
            await on_turn(turn, declined=True)
        context = context + said + [{"role": "user", "content": told}]
        return True

    async def unread_turn(e: Exception) -> bool:
        """A file Lean ran on and printed no outline for costs its turn (`spent_turn`). A kernel that cannot be reached
        is no turn's fault: False, and the search stops."""
        if not isinstance(e, lean_read.NoOutline):
            return False
        return await spent_turn(f"Lean could not read the file: {e}",
                                "Lean could not read that file: it printed no outline of its "
                                f"commands ({str(e)[:300]}). Reply with the whole Lean file again.",
                                edit_msgs or [{"role": "assistant", "content": r["content"]}])

    turn, model_errors = 0, 0
    sent_files: dict[str, tuple[int, str]] = {}  # every file compiled or refused this search: its turn and what the prover was told
    repaired: dict | None = None                 # the file code repaired (`no_goals_repair`): the next turn's, with no model call
    try:
        while turn < max_turns:
            ledger.allow_turn(turn_key or claim["id"])
            turn += 1
            by_code = repaired is not None
            if by_code:
                r, repaired = repaired, None
                await working(f"proof search · turn {turn} of {max_turns} · code removed a tactic that had no goal left")
            else:
                await working(f"proof search · turn {turn} of {max_turns} · writing the next proof")
            if by_code:
                pass
            elif fresh and briefing and briefing.get("tools"):
                await working(f"proof search · turn {turn} of {max_turns} · looking things up, then writing the proof")
                r, context = await brief(context)
            else:
                offer = None
                if edits and mine and getattr(llm, "native_tools", False) is True and not whole_next and may_edit(llm):     # a client that takes tool calls; a cheap model only by the gear's choice
                    offer = {"type": "openrouter:apply_patch"} if via_responses(llm) else EDIT_TOOL
                    if context[-1]["role"] == "user" and EDIT_NOTE not in str(context[-1]["content"]):
                        context = context[:-1] + [{**context[-1], "content": str(context[-1]["content"]) + EDIT_NOTE}]
                r = await llm.chat(context, reasoning={"enabled": False}, tag="prover",
                                   **({"tools": [offer]} if offer else {}))
                _Spent.add(r)
            fresh = fresh and by_code              # a code turn after a restart leaves the briefing to the prover's next turn
            whole_next = False
            edit_msgs, n_edits = None, 0
            if r.get("tool_calls") and edits and mine:
                applied, answers = apply_edits(mine, r["tool_calls"])
                edit_msgs = [r.get("message") or {"role": "assistant", "content": r.get("content") or None}] + [
                    {"role": "tool", "tool_call_id": c["id"], "content": a} for c, a in zip(r["tool_calls"], answers)]
                if applied is None:
                    why = next(a for a in answers if a.startswith(NOT_APPLIED) and "earlier edit" not in a)[len(NOT_APPLIED):].strip()
                    last_msg = f"edit not applied: {why}"
                    log(f"search: {claim['short']} turn {turn}: {last_msg}")
                    await progress("running", turn, last_msg[:150])
                    idle += 1
                    if on_turn:
                        await on_turn(turn)
                    whole_next = whole_after_refusal
                    context = context + edit_msgs + [{"role": "user", "content": "Your edits were not applied, so nothing was "
                                                      "compiled: " + why + ("\nSend the whole file now, corrected, in one ```lean "
                                                      "block: no edits this turn." if whole_next else
                                                      "\nSend the edits again quoting the current file exactly, or the whole file.")}]
                    continue
                n_edits = len(r["tool_calls"])
                r = {**r, "content": "```lean\n" + applied.rstrip("\n") + "\n```"}       # from here on, as a whole file
            if r.get("content") is None:
                # A model that did not answer says nothing about the proof, and must not end the search for good: one
                # provider stall would throw away the turns of work before it, with a tap the only way on. The attempt
                # costs its turn, so max_turns still bounds the loop; only a run of failures stops the search.
                model_errors += 1
                last_msg = f"model error: {r.get('error')}"
                if model_errors <= MODEL_ERRORS and turn < max_turns:
                    await progress("running", turn, f"{last_msg[:150]} · asking again ({model_errors} of {MODEL_ERRORS})")
                    await asyncio.sleep(min(30.0, 5.0 * 2 ** (model_errors - 1)))
                    continue
                await progress("stopped", turn, last_msg[:200])
                return None
            model_errors = 0
            body = extract_lean(r["content"]) if has_lean(r["content"]) else r["content"]
            size = len(body.encode())
            if size > FILE_MAX:
                # a reply that ran on (to the model's own limit, megabytes of it) is no proof: nothing of it goes to
                # Lean or into the next turn's context; it is kept whole, costs its turn, and the prover is told
                kept = output_event(body, "prover", claim["id"], tool=f"prover turn {turn}, too large to compile")
                await bus.append(kept)
                line = f"the reply was {size:,} bytes, more than the {FILE_MAX:,} a proof file may have; not compiled"
                log(f"search: {claim['short']} turn {turn}: {line}")
                if not await spent_turn(line, f"Your last reply was {size:,} bytes long, more than the {FILE_MAX:,} a proof "
                                        "file may have, so nothing of it was compiled and you are not shown it again. "
                                        "Reply with the whole Lean file, far shorter: no repeated passages.",
                                        [{"role": "assistant", "content": body[:2000] + f"\n… [the rest of {size:,} bytes is not shown]"}]):
                    await progress("stopped", turn, line[:200], file=kept["id"])
                    return None
                continue
            if not has_lean(r["content"]):
                # a reply with no Lean in it is a decline, never compiled (a negation search's prover may argue in
                # prose, rightly, that the statement holds; compiled, its prose gives only parse errors). The first
                # decline ends a search on the negation and a hidden step's (`decline_ends`); the proof search keeps its
                # five in a row.
                said = " ".join(r["content"].split())
                q = ASK_MARK.search(r["content"])
                if q and prover_asks:
                    # the prover's question to the planner: answered into its context, the turn spent
                    await bus.append(output_event(r["content"], "prover", claim["id"], tool=f"prover turn {turn}, asked the planner"))
                    got = await consult(q.group(1).strip()[:1500], current, last_msg, "the prover") if asks_left > 0 else ""
                    context = context + [{"role": "assistant", "content": r["content"]}, {"role": "user", "content": (
                        ("The planner's answer:\n" + got if got else "No answer: you have no questions left, or the planner gave none.")
                        + "\n\nNow reply with the whole Lean file.")}]
                    continue
                kept = output_event(r["content"], "prover", claim["id"], tool=f"prover turn {turn}{DECLINED}")
                await bus.append(kept)
                gave_up += 1
                if asks_left > 0 and not prover_asks and gave_up >= ASK_AT:
                    got = await consult("it made no progress for several turns: what does it need to get past where it is stuck?",
                                        current, f"declined: {marked(said, 3000)}", "code")
                    if got:
                        gave_up = 0
                        context = context + [{"role": "assistant", "content": r["content"]}, {"role": "user", "content":
                                             "The planner's answer:\n" + got + "\n\nNow reply with the whole Lean file."}]
                        continue
                last_msg = f"declined: {said}"
                if negation or decline_ends or gave_up >= GAVE_UP:
                    ev = await progress("stopped", turn, f"declined at turn {turn}: {said[:200]}", file=kept["id"], declined=said)
                    # a hidden step's decline is put to the test by its tree (`tree.Tree._run`): its stop, with the words
                    return ev if decline_ends else None
                await progress("running", turn, f"declined: {said[:120]}", file=kept["id"])
                if on_turn:
                    await on_turn(turn, declined=True)
                context = context + [{"role": "assistant", "content": r["content"]},
                                     {"role": "user", "content": "That reply had no Lean file. Reply with the whole Lean file, "
                                      "its proof as far as you can take it, `sorry` where you cannot."}]
                continue
            cand = extract_lean(r["content"])
            mine = cand                                  # what the model now takes its file to be
            sent_key = cand.strip()
            again = sent_files.get(sent_key)         # the same file as an earlier turn's: (that turn, what it was told)
            try:
                cand, modified = await restore_header(kernel, cand, statement["lean"], theorem,
                                                      preludes=[s["lean"] for s in stubs if s.get("lean")])
            except lean_read.Unread as e:
                # the file Lean could not read is kept, so that what stopped Lean can be found
                await bus.append(output_event(mine.strip(), "source", claim["id"],
                                              tool=f"prover turn {turn}, as written; Lean could not read it"))
                if not await unread_turn(e):
                    raise
                continue
            # the page's scope is code's to write: what the model wrote of it is dropped and it is told
            scoped = page_lean.scope_lines(cand, statement["lean"]) if leanid.namespaced(statement["lean"]) else []
            cand, _ = page_lean.restore_page(cand, statement["lean"])     # the page's definitions as signed, put back by code
            # every turn's file kept whole: a turn refused before compiling leaves more than its status, and can be
            # replayed
            kept = output_event(cand, "prover", claim["id"], tool=f"prover turn {turn}" + (f" ({n_edits} edits)" if n_edits else "")
                                + (", code's repair of the turn before" if by_code else ""))
            await bus.append(kept)
            if mine.strip() != cand.strip():             # what the model wrote, beside what code made of it (R-212)
                await bus.append(output_event(mine.strip(), "source", claim["id"], tool=f"prover turn {turn}, as written"))
            # as Lean's parser reads the file: a file with `sorry` in a declaration of the prover's own (the statement's
            # own declarations, a negation's signed theorem among them, are not the prover's) is compiled, never
            # certified: its complete helpers are cached and the goals it left come back; `admit` and `axiom` stay
            # refused, and `native_decide` is refused by the axiom it leaves (the compile's)
            from agents import lean_shape as sh
            try:
                cmds = (await lean_read.outlines(kernel, [cand], {0: [s["lean"] for s in stubs if s.get("lean")]}))[0]
            except lean_read.Unread as e:
                if not await unread_turn(e):
                    raise
                continue
            unread = 0
            given = {c["name"] for c in sh.declarations(lean_read.cached(statement["lean"]))} - {theorem}
            mine_ = [c for c in sh.declarations(cmds) if c.get("name") not in given]
            left = any(c.get("holes", 0) > c.get("admits", 0) for c in mine_)
            bad = sorted({"admit" for c in mine_ if c.get("admits")} | {sh.word(c) for c in sh.declarations(cmds)
                                                                         if c.get("keyword") in ("axiom", "opaque")})
            clash = assemble.name_problems(cand, theorem, stubs, signed, in_mathlib=_in_mathlib, taken=taken, cmds=cmds) \
                if own_names and not bad else None
            gained: list[str] = []
            if bad or clash:
                last_msg = f"refused before compiling: {', '.join(bad)}" if bad else f"refused before compiling: {clash}"
                feedback = last_msg + (". These are refused by the verifier; remove them." if bad else ".")
                errors = [{"line": 0, "col": 0, "text": last_msg}]
                bad = bad or ["names"]
            else:
                # the kernel runs a few Lean at a time (one by default), so this covers any queue as well as the compile itself
                await working(f"proof search · turn {turn} of {max_turns} · at the kernel")
                # closed facts the file names (`page.closed_facts`): their proofs go above it and with it, nothing
                # unused
                pulled = await facts(cand) if facts else []
                # the stubs as modules the file imports, never pasted into it
                # the file's own options above its `namespace Page`, as acceptance writes them (`render`)
                if stubs or pulled:
                    await assemble.read_for(kernel, None, [*stubs, *pulled], statement["lean"])
                as_mods = assemble.compose_modules(cand, [*stubs, *pulled], statement["lean"], turn_module(claim, statement),
                                                   options=leanfile.options_of(cand, cmds), outline=cmds) \
                    if (stubs or pulled) else None
                if as_mods is not None:
                    composed, turn_mods, lmap = as_mods
                elif stubs or pulled:
                    raise assemble.OutsidePage(assemble.OUTSIDE)
                else:
                    composed, turn_mods, lmap = cand, None, None
                helpers = [n for n, *_ in helper_lemmas(cand, theorem, cmds)]
                sent, extra_at, extra = with_traces(composed) if left else (composed, 0, 0)
                # the theorem by its name, which is code's; every other declaration's axioms as Lean reads the file
                # (`own`), never by a name read from the text
                c = await kernel.compile(sent, [theorem], own=True,
                                         **({"modules": turn_mods, "key": module_key(claim, statement)} if turn_mods else {}))
                if c.get("infra") in RUN_FAILURES:      # the kernel's own failure says nothing of the file: run it again once
                    c = await kernel.compile(sent, [theorem], own=True,
                                             **({"modules": turn_mods, "key": module_key(claim, statement)} if turn_mods else {}))
                    if c.get("infra") in RUN_FAILURES:
                        said_k = str((c.get("messages") or [{}])[0].get("text") or "")
                        faults.fault("Formaliser (proof search)", f"the kernel failed on its own ({c['infra']}): {said_k[:300]}", cls="service")
                        await progress("stopped", turn, f"the kernel failed on its own ({c['infra']}), twice: {said_k[:150]}",
                                       file=kept["id"])
                        return None
                # an error past the file is the kernel's own `#print axioms` (kernel/service.py), which no file the
                # prover writes can mend (a correct proof resubmitted against it turn after turn): the search stops, on
                # the row's warning sign
                past = len(sent.rstrip().splitlines())
                asked = [theorem]
                harness = [m for m in c["messages"] if m.get("severity") == "error" and int(m.get("line") or 0) > past
                           and any(f"Unknown constant `{n}`" in str(m.get("text") or "") for n in asked)]
                if harness:
                    c = {**c, "messages": [m for m in c["messages"] if m not in harness]}
                    if not any(m.get("severity") == "error" for m in c["messages"]):
                        said_k = str(harness[0].get("text") or "")
                        faults.fault("Formaliser (proof search)", f"the kernel could not check {theorem} by its name: {said_k[:300]}", cls="service")
                        await progress("stopped", turn, f"the kernel could not check the theorem by its name: {said_k[:150]}",
                                       file=kept["id"])
                        return None
                msgs = untraced([spanned(m) for m in c["messages"]], extra_at, extra)   # lines back to the composed file
                back = (lambda ms: assemble.map_errors(ms, lmap)) if lmap is not None else (lambda ms: list(ms))
                errors = back([m for m in msgs if m["severity"] == "error"])
                said = [m for m in back([m for m in msgs if m["severity"] in ("information", "info")])
                        if not str(m.get("text") or "").startswith("in the stubs")]       # the stubs' own goals are not the prover's
                new_cache = compiled_helpers(cand, theorem, errors, c.get("axioms") if "axioms" in c else None, stubs=bool(stubs),
                                             cmds=cmds)
                gained = [n for n in new_cache if n not in cache]
                cache.update(new_cache)
                if not errors:
                    axioms = set(c.get("axioms", {}).get(theorem, []))
                    # a file that will be kept is made a Part by Lean's outline once, here: what is kept is its
                    # canonical file, which compiled with the stubs as the prover's did
                    keeping = not left and ((stubs and "sorryAx" in axioms and axioms - {"sorryAx"} <= PERMITTED)
                                            or (axioms <= PERMITTED and not lean_tools.lookups_left(cand)))
                    part, canon, refused = (await well_formed.accept(kernel, cand, statement, theorem, stubs=[*stubs, *pulled],
                                                                     conditional="sorryAx" in axioms, log=log,
                                                                     module=(turn_module(claim, statement), module_key(claim, statement)))
                                            if keeping else (None, None, None))
                    sol = canon or cand
                    glued = {"part": part.as_dict()} if part else {}
                    if refused:
                        last_msg = f"compiled, but code cannot keep the file as written: {refused}"
                        errors = [{"line": 0, "col": 0, "text": last_msg}]
                    elif left:
                        # it compiled, but the prover's own text has `sorry`: never certified and never conditional, since
                        # assemble.py takes every `sorryAx` for a stub's, which holds only when the prover wrote none
                        on = [n for n in [*helpers, theorem] if "sorryAx" in (c.get("axioms") or {}).get(n, [])] or [theorem]
                        last_msg = f"compiled, but {', '.join(on)} rest{'s' if len(on) == 1 else ''} on sorry"
                        errors = [{"line": 0, "col": 0, "text": last_msg + ": replace each sorry by a proof"}]
                    elif stubs and "sorryAx" in axioms and axioms - {"sorryAx"} <= PERMITTED:
                        # proved from the earlier steps' statements: it holds when they do, and is put together then (R-91)
                        on = await lean_uses.used(kernel, cand, theorem, stubs, statement_lean=statement["lean"])     # what Lean says it uses
                        last_msg = "proved from " + ", ".join(s.get("ref") or s["theorem"] for s in on) + (
                            "; put together with their proofs next" if all(s.get("proved") for s in on) else "; waiting for their proofs")
                        ev = await progress("conditional", turn, last_msg, assumes=[s["claimId"] for s in on], solution=sol, **glued)
                        log(f"search: {claim['short']} conditional at turn {turn} on {[s['theorem'] for s in on]}")
                        return ev
                    elif axioms <= PERMITTED and (asks := lean_tools.lookups_left(cand)):
                        # a lookup left in a finished file: replaced by what Lean found, never certified
                        last_msg = f"compiled, but the file still has {', '.join(asks)}: replace each by the term or tactic Lean suggested"
                        errors = [{"line": 0, "col": 0, "text": last_msg + " (shown below), and remove #check and the like"}]
                    elif axioms <= PERMITTED and not certify:
                        last_msg = "compiles, no sorry: closed in the tree"
                        log(f"search: {claim['short']} closed at turn {turn}")
                        if pulled:              # the facts' proofs read by Lean as Parts before they are joined
                            await well_formed.read_parts(kernel, [well_formed.item(p["lean"], p["theorem"]) for p in pulled], log=log)
                        whole = assemble.assemble([p["lean"] for p in pulled], sol) if pulled else sol
                        known = leanfile.known(whole)
                        return await progress("closed", turn, last_msg, file=kept["id"], solution=whole,
                                              **({"part": known.as_dict()} if known else {}))
                    elif axioms <= PERMITTED and certify_later is not None:
                        # a tentative proof (R-272): the row is proved, dashed, now; the certificate check runs in the
                        # background and makes it final, or takes it back
                        last_msg = "compiled; the certificate check runs in the background"
                        ev = await progress("compiled", turn, f"compiled clean at turn {turn}, axioms {sorted(axioms)} · certificate pending",
                                            file=kept["id"], solution=sol, axioms=sorted(axioms),
                                            solutionSha=hashlib.sha256(sol.encode()).hexdigest()[:16], **glued)
                        log(f"search: {claim['short']} compiled at turn {turn}; certificate pending")
                        certify_later(ev)
                        return ev
                    elif axioms <= PERMITTED:
                        last_msg = "compiled; sending to the certificate check"
                        await progress("running", turn, f"clean compile, axioms {sorted(axioms)}")
                        # the longest wait of the whole search: comparator, both kernels and leanchecker, about a minute
                        await working(f"proof search · turn {turn} of {max_turns} · the certificate check")
                        cert = await kernel.certify(statement["name"], sol, [theorem], challenge=statement.get("lean"))
                        ev = {"type": "certificate", "id": new_id("ce"), "claimId": claim["id"], "statementId": statement["id"],
                              "author": "kernel", "accepted": bool(cert.get("accepted")), "steps": cert.get("steps", []),
                              "seconds": cert.get("seconds", {}), "axioms": sorted(axioms), "sandbox": cert.get("sandbox"),
                              "solution": sol, "solutionSha": hashlib.sha256(sol.encode()).hexdigest()[:16], "turns": turn,
                              "machine": cert.get("machine"), "env": cert.get("env"), "failure": cert.get("failure"),
                              "log": (cert.get("log") or "")[-3000:], **glued}
                        ev = await bus.append(ev)
                        if ev["accepted"]:
                            log(f"search: {claim['short']} certified at turn {turn}")
                            return ev
                        if (ev.get("failure") or {}).get("kind") == "statement":
                            # the challenge does not declare the theorem: no file can mend that, and certifying file
                            # after file costs hours, so the search stops, on the row's warning sign
                            said_s = ev["failure"]["message"]
                            faults.fault("Formaliser (proof search)", f"{said_s}: re-formalise the statement", cls="workspace")
                            faults.outcome(f"{said_s}: re-formalise the statement")
                            await progress("stopped", turn, f"{said_s}: re-formalise the statement", file=kept["id"])
                            return None
                        failing = next((s["name"] for s in ev["steps"] if s.get("ok") is False), "?")
                        last_msg = f"certificate refused at {failing}"
                        errors = [{"line": 0, "col": 0, "text": last_msg + ": " + str(next((s.get('detail') for s in ev['steps'] if s.get('ok') is False), ''))}]
                    else:
                        last_msg = f"forbidden axioms: {sorted(axioms - PERMITTED)}"
                        errors = [{"line": 0, "col": 0, "text": last_msg}]
                else:
                    last_msg = "\n\n".join(e["text"] for e in errors)   # every error, whole: the record, and what later prompts quote
                to_mine = edits_mod.line_map(mine, cand)     # every line the model reads is a line of its own file
                feedback = format_errors(edits_mod.to_own(errors, to_mine))
                if said:                # what lean.try gives the Chair, the prover gets too
                    feedback += "\n\n" + lean_tools.information(edits_mod.to_own(said, to_mine), mine)
                if errors and not left:
                    # the names the file declares, as Lean's outline read them
                    own = {c["name"] for c in sh.declarations(cmds) if c.get("name")} | {theorem}
                    hint, names_record = repair(errors, own)
                    if hint:
                        feedback += "\n\n" + hint
                if modified:
                    feedback = "The theorem declaration was modified and has been restored.\n" + feedback
                if gained:
                    feedback += f"\n\nHelper lemmas now cached: {', '.join(gained)}."
            sent_files.setdefault(sent_key, (turn, feedback))
            if again:
                # compiled again it says the same (test2/1: 5 of 14 turns), and the kernel's answer was reused (`Once`):
                # the prover is told which turn it repeats, and what it was told then
                feedback = resent_note(*again)
                log(f"search: {claim['short']} turn {turn}: the same file as turn {again[0]}")
            if scoped:
                feedback = scope_note(scoped) + "\n" + feedback
            # a prover that writes `sorry` turn after turn has given up: stopped, said so
            # a turn with `sorry` compiles; it counts towards giving up unless it cached a new helper (progress)
            # a turn that looked names up (`#check`, `exact?`) is not giving up: the compile turns have no other way to look
            # (a search that spends turns on `#check` lines must not be stopped as having given up)
            looked = left and not bad and bool(lean_tools.lookups_left(cand))
            gave_up = gave_up if looked else gave_up + 1 if (bad and bad != ["names"]) or (left and not gained) else 0
            stuck = gave_up >= ASK_AT or idle + 1 >= IDLE_RESTART
            if asks_left > 0 and not prover_asks and stuck:
                # code asks for the prover, which does not ask (on a bench, most failed searches ended "5 turns in a row
                # it wrote no proof"); the answer comes with the compiler's message, and the count starts again
                got = await consult("it made no progress for several turns: what does it need to get past where it is stuck?",
                                    cand, last_msg, "code")
                if got:
                    feedback += "\n\nThe planner's answer:\n" + got
                    gave_up, idle = 0, -1
            if gave_up >= GAVE_UP:
                await progress("stopped", turn, gave_up_note(cmds, theorem, gave_up, bad or ["sorry"]), file=kept["id"])
                return None
            n_err = len(errors)
            gained = [] if bad else gained
            improved = n_err < best or bool(gained)
            best = min(best, n_err)
            idle = 0 if improved else idle + 1
            current = cand
            note = f"{n_err} errors, restart {restarts}, {len(cache)} helper(s) cached" + (f", the same file as turn {again[0]}" if again else "")
            log(f"search: {claim['short']} turn {turn}: {note}: {last_msg.splitlines()[0][:80] if last_msg else ''}")
            await progress("running", turn, note, file=kept["id"], **({"names": names_record} if names_record else {}))
            names_record = []
            if on_turn:
                await on_turn(turn)
            fix = no_goals_repair(cand, errors) if errors and not bad and not left else None
            if fix and fix[0].strip() not in sent_files:
                # code mends what Lean located exactly, and the next turn compiles the result with no model call
                repaired = {"content": "```lean\n" + fix[0].rstrip("\n") + "\n```", "by_code": True}
                feedback += ("\n\nCode removed " + ", ".join(fix[1]) + ", where the compiler said no goals were left, and "
                             "compiles the file again: the reply after this message is that file.")
                log(f"search: {claim['short']} turn {turn}: code removes {', '.join(fix[1])}")
            if idle >= IDLE_RESTART and repaired is None and not restart:
                # one context: what a restart would do, the caller's next context does, with what it is given
                await progress("stopped", turn, f"no progress in {IDLE_RESTART} turns: {(last_msg.splitlines() or [''])[0][:120]}", file=kept["id"])
                return None
            if idle >= IDLE_RESTART and repaired is None:     # a repair pending is tried before any restart
                first_line = (last_msg.splitlines() or [""])[0]
                # the same error is the same text at the same place in the prover's file: the text alone repeats ("omega
                # could not prove the goal:", "unsolved goals") in searches that go on to a proof; an error code made
                # (line 0) compares by its text
                where = (int(errors[0].get("line") or 0), int(errors[0].get("col") or 0)) if errors else (0, 0)
                key = (first_line, *where)
                if restarted_on is not None and key == restarted_on:
                    # a restart that did not change the error: stopped, said so
                    at = f" (line {where[0]})" if where[0] else ""
                    await progress("stopped", turn, f"the same error after a restart{at}: {first_line[:120]}", file=kept["id"])
                    return None
                restarted_on = key
                restarts += 1
                idle = 0
                fresh = True
                context = fresh_context(statement, cache, mine, last_msg, lemmas, proved, notes, stubs, route, helped())
                log(f"search: restart {restarts} from the proof file")
            else:
                context = context + (edit_msgs or [{"role": "assistant", "content": r["content"]}]) + [{"role": "user", "content": feedback}]
        # said plainly on the row: the search's own turns, all used, and the error it ended on
        await progress("stopped", turn, f"no proof in its {max_turns} turns; last error: {last_msg.splitlines()[0][:80] if last_msg else 'none'}")
    except Budget as b:
        await progress("stopped", turn, f"budget: {b}")
    return None
