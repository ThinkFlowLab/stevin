"""Shapes of what the agents must return, enforced in code (gates in code, not prompts). A reply that
does not parse is retried once by the caller; a second failure becomes a question or a stop, never a
guess."""

from __future__ import annotations

import ast
import json
import re

from kernel import leanid
from stevin_ink.mathematics import KINDS, is_assumption, settle_kind  # noqa: F401  (the kinds' rules, re-exported)
from stevin_ink.mathematics import parse as _parse_mathematics
from stevin_ink.replies import extract_json, fix_latex_escapes  # noqa: F401  (re-exported for every agent)
from stevin_ink.replies import text_field as _str

from corpus import reference
from agents.views import marked
from server.marks import FURTHER_KINDS, STEP_KINDS, STEP_LABELS
from server.refs import parse_ref
from server.lean_names import name_re

# `note`: text the mathematician addresses to the agents, an instruction, a hint, a pointer to another row.
# It offers no verb and starts no job; the fold attaches it to the rows it is about (server/refs.applies_to) and every job
# on those rows is shown it (agents/context.note_block). A proposal only: no note unlocks what a gate refuses.
# `computation` is withdrawn: nothing acted on it, no rule said what it was, and a wrong computation could
# never be refuted. Rows written with it keep it, and their identifier letter (server/refs.REF_PREFIX); a reply that
# still names it is read as a claim.
KINDS_OF_INK = KINDS
# `assumption`: "Let $a, b \in \mathbb{N}$ with $a, b > 0$" fixes variables and assumes something of
# them; it names no notion. As a definition row it could only be declarations, and a model invents `def a : ℕ := 1`. Its
# Lean is binders, signed once, and code puts them into every claim on the page that uses its variables (agents/assumptions.py).
# "right" and "wrong reading" are not offered: a wrong reading is corrected by changing the ink and
# lassoing it again; a wrong formalisation by re-formalising it from the read-back. Prove only on claims and worked
# examples; Formalise on definitions too (server/marks.FORMALISABLE_KINDS). No "more" overflow for verbs not shown:
# nothing acts on those yet, so it is not offered until they work.
BUTTONS = {
    "claim":       ["test examples", "formalise", "prove", "attack", "ideas", "literature"],
    "diagram":     ["redraw", "describe", "test examples", "ideas", "literature"],     # "redraw": drawn again from the ink
    "example":     ["check my example", "formalise", "prove", "attack", "more examples", "ideas", "literature"],
    "definition":  ["formalise", "ideas", "literature"],    # its Lean, signed once for the page (R-155)
    "assumption":  ["formalise"],               # its binders, signed once, in every claim that uses its variables
    "question":    ["ideas", "literature"],     # the Genius answers a question unasked (R-53); "ideas" asks what it would try next
    "other":       ["ideas", "literature"],     # "literature" on every row: the Librarian searches on a tap, never unasked
    "note":        [],                          # a note is read by the agents, never worked
}


def name_too_long(field: str, name) -> str | None:
    """Why a name a model gave cannot be stored, or None: a name is refused when too long, never cut (R-111)."""
    from server.store import NAME_MAX
    n = NAME_MAX[field]
    if isinstance(name, str) and len(name) > n:
        return f"{field} is a name of at most {n} characters, and {name[:n]!r}… is {len(name)}: give the name alone, as written"
    return None


def parse_reading(text: str):
    """A Conjecturer reply as the library's Parsed (stevin_ink.mathematics.parse), with this workspace's gates: a row
    identifier is one server/refs.parse_ref reads, and a name longer than the store keeps is refused."""
    return _parse_mathematics(text, is_ref=lambda x: parse_ref(x) is not None, check_name=name_too_long)


def claims_of(parsed) -> dict:
    """The library's Parsed or Items as the Conjecturer's rows: {"reading", "agrees", "disagreement", "claims": [{"short",
    "prose", "symbols", "dependsOn", "kind", "buttons", "defines"?, "fixes"?, "about"?, "editing"?}]}."""
    return {"reading": parsed.reading, "agrees": parsed.agrees, "disagreement": parsed.disagreement,
            "claims": [{"short": i.name, "prose": i.text, "symbols": i.fields["symbols"], "dependsOn": i.fields["depends_on"],
                        "kind": i.kind, "buttons": BUTTONS[i.kind],
                        **{k: i.fields[k] for k in ("defines", "fixes", "about", "editing") if k in i.fields}} for i in parsed.items]}


def parse_claims(text: str) -> dict:
    """Conjecturer reply: {"reading": str, "agrees_with_record": bool, "disagreement": str|null,
    "claims": [{"short", "prose", "symbols": {..}, "depends_on": [shorts], "kind"}]}"""
    return claims_of(parse_reading(text))


def parse_pick(text: str) -> dict | None:
    """Librarian reply: {"paragraph": k, "quote": str, "polarity": "states"|"negates"} or {"paragraph": null}."""
    d = extract_json(text)
    if not isinstance(d, dict) or d.get("paragraph") is None:
        return None
    try:
        k = int(d["paragraph"])
    except (TypeError, ValueError):
        return None
    quote = d.get("quote")
    pol = d.get("polarity")
    if not isinstance(quote, str) or pol not in ("states", "negates"):
        return None
    restated = d.get("restated")
    return {"paragraph": k, "quote": quote.strip(), "polarity": pol,
            "restated": restated.strip() if isinstance(restated, str) and restated.strip() else None}


_LEAN_FENCE = re.compile(r"```(?:lean4?|lean)?\s*\n(.*?)```", re.S)


def extract_lean(text: str) -> str:
    """The Lean file in a reply: the largest fenced lean block, else the whole text."""
    blocks = _LEAN_FENCE.findall(text or "")
    return (max(blocks, key=len) if blocks else (text or "")).strip() + "\n"


def has_lean(text: str) -> bool:
    """Whether a prover's reply holds a Lean file at all: a fenced block, or a line that starts a declaration or an
    import (a reply in prose compiled as Lean gives only parse errors, turn after turn).
    A rule on text (R-237) that only tells a reply in prose from one with Lean; the file is read by Lean's outline and
    compiled."""
    return bool(_LEAN_FENCE.search(text or "")) or bool(re.search(r"^\s*(?:import|theorem|lemma|example|open)\b", text or "", re.M))


def theorem_names(source: str) -> list[str]:
    """A rule on lines (R-237) for the census scripts (`scripts/attempts-census.py`, `scripts/lean-readers-replay.py`),
    never for a decision."""
    return re.findall(rf"^\s*theorem\s+({leanid.IDENT})", source, re.M)


FORBIDDEN = re.compile(r"\b(sorry|admit|axiom|native_decide)\b")


def forbidden_tokens(source: str) -> list[str]:
    """A rule on text (R-237) that only refuses (R-253: what Lean's tools say may refuse, never accept; so may this)."""
    return sorted(set(FORBIDDEN.findall(source)))


# ---- the Experimenter (R-7): a program, its last line, and the text the page shows ----

PROGRAM_LANGUAGES = ("python", "sage", "gap", "gp", "maxima", "singular")
RESULT_STATUS = ("agrees", "disagrees", "no counterexample", "counterexample", "value", "inconclusive")
_CODE = re.compile(r"```([A-Za-z]*)[ \t]*\n(.*?)```", re.S)


def extract_program(text: str) -> tuple[str, str] | None:
    """(language, code) of the first fenced program in a reply; an untagged or `py` fence is Python."""
    if not isinstance(text, str):
        return None
    for tag, code in _CODE.findall(text):
        lang = {"": "python", "py": "python", "python3": "python", "sagemath": "sage", "pari": "gp", "parigp": "gp"}.get(tag.lower(), tag.lower())
        if lang in PROGRAM_LANGUAGES and code.strip():
            return lang, code.strip() + "\n"
    return None


def program_json(line: str):
    """A program's printed JSON. Python prints an infinite or undefined float as Infinity or NaN, which JSON has not: they
    are kept as the strings "Infinity", "-Infinity" and "NaN", so that no event carries one (a page holding one could not
    be loaded by the browser)."""
    return json.loads(line, parse_constant=lambda c: c)


def parse_result_line(stdout: str) -> dict | None:
    """The contract's last line: a JSON object with a status we know. Anything else is no result."""
    for line in reversed((stdout or "").strip().splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            d = program_json(line)
        except json.JSONDecodeError:
            return None
        if isinstance(d, dict) and d.get("status") in RESULT_STATUS:
            return d
        return None
    return None


CONFIRM_VERDICTS = ("confirmed", "not confirmed", "not an instance")
SAME_VERDICTS = ("same", "not the same", "undecided")


def parse_confirm_line(stdout: str) -> dict | None:
    """The last line of the program that re-checks a counterexample: a JSON object with a verdict we know."""
    lines = [l.strip() for l in (stdout or "").strip().splitlines() if l.strip()]
    try:
        d = program_json(lines[-1]) if lines else None
    except json.JSONDecodeError:
        return None
    return d if isinstance(d, dict) and d.get("verdict") in CONFIRM_VERDICTS else None


def parse_same_line(stdout: str) -> dict | None:
    """The last line of the program that compares a step with the named theorem it quotes: a verdict we know. A Python
    dict printed with `print(d)` counts as well: a program can get the algebra exactly right (the symbolic difference
    0) and lose its turn over single quotes. A gate belongs in code, not in a prompt,
    and there is nothing ambiguous about `{'verdict': 'same'}`."""
    lines = [l.strip() for l in (stdout or "").strip().splitlines() if l.strip()]
    if not lines:
        return None
    d = None
    for read in (program_json, ast.literal_eval):
        try:
            d = read(lines[-1])
            break
        except (ValueError, SyntaxError):
            continue
    return d if isinstance(d, dict) and d.get("verdict") in SAME_VERDICTS else None


# A re-run of a worked example ("agrees"/"disagrees") lists its checks, each a value computed against the value the page or
# the answer states; the status is code's, from them: a model once printed "disagrees" over checks that all matched, and
# argued from what it expected a random draw to be (doc/spec/5-agents/experimenter-and-figures.md).
EXAMPLE_STATUS = ("agrees", "disagrees")


def checks_of(result: dict) -> list[dict] | None:
    """The result's checks when they are a list of {name, ok: bool, …}; None when there are none or one is malformed."""
    cs = result.get("checks")
    if not isinstance(cs, list) or not cs:
        return None
    if not all(isinstance(c, dict) and isinstance(c.get("ok"), bool) and str(c.get("name") or "").strip() for c in cs):
        return None
    return cs


def status_from_checks(checks: list[dict]) -> str:
    return "agrees" if all(c["ok"] for c in checks) else "disagrees"


def failing_checks(result: dict) -> str:
    """The checks that did not match, one line each, for the second program and the page's small print."""
    return "; ".join(f"{c['name']}: computed {c.get('got')!s}, stated {c.get('claimed')!s}"
                     for c in (checks_of(result) or []) if not c["ok"])


def settle_example(result: dict) -> dict:
    """An "agrees"/"disagrees" result with its status set from its checks, and what code changed said in `notes`; a figure
    checked from its image (`source: "image"`) is at most inconclusive, since points read off a drawing are estimates."""
    if result.get("status") not in EXAMPLE_STATUS or checks_of(result) is None:
        return result
    out = dict(result)
    got = status_from_checks(out["checks"])
    if got != out["status"]:
        out["notes"] = (f"the program said {out['status']}, and its checks say {got}"
                        + (f"; {out['notes']}" if out.get("notes") else ""))
        out["status"] = got
    if out["status"] == "disagrees" and out.get("source") == "image":
        out["status"] = "inconclusive"
        out["notes"] = ("read off the drawn figure, not from the program that drew it: an estimate cannot show a figure wrong"
                        + (f"; {out['notes']}" if out.get("notes") else ""))
    return out


def result_flaw(result: dict) -> str | None:
    """What a result says against itself, checked here and not left to a reader: a counterexample without a witness, or a
    witness under another status. (Whether a witness is one is not decided here: experimenter.recheck runs it.)"""
    witness = result.get("counterexample")
    has = witness is not None and str(witness).strip().lower() not in ("", "none", "null")
    if result.get("status") == "counterexample" and not has:
        return "the status is \"counterexample\" and no counterexample is given"
    if result.get("status") in ("no counterexample", "agrees") and has:
        return f"the status is \"{result.get('status')}\" and a counterexample is given"
    if result.get("status") in EXAMPLE_STATUS and checks_of(result) is None:
        return ("a re-run of an example must list its checks: each value computed, the value stated on the page or in the "
                "answer, and whether they match")
    return None


def _clip(s: object, n: int) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 1] + "…"


EVIDENCE_MAX = 160                  # server/store.py refuses a longer evidence text


def _fit(head: str, tail: str = "") -> str:
    """head clipped so that head + tail stays within EVIDENCE_MAX: the tail (what checked it, what it is not) is kept whole"""
    return _clip(head, EVIDENCE_MAX - len(tail)) + tail


def evidence_text(result: dict, *, confirmed: bool = False) -> str:
    """What the small print says about a run, written here from the program's own numbers and never by the model
    (R-7: the bound tested is stated; a counterexample that no kernel has seen is said to be just that)."""
    status = result.get("status")
    bound, checked = result.get("bound"), result.get("checked")
    n = f"{checked:,}".replace(",", " ") + " cases" if isinstance(checked, int) and not isinstance(checked, bool) else None
    scope = " · ".join(x for x in (_clip(bound, 70) if bound else None, n) if x)
    if status == "counterexample":                  # the Experimenter reports one only after a second program confirmed it
        return _fit(f"counterexample {_clip(result.get('counterexample'), 90)}", (" · re-run by a second program" if confirmed else "") + " · not kernel-checked")
    if result.get("withdrawn"):
        return _fit(f"inconclusive: a reported counterexample ({_clip(result['withdrawn'], 60)}) did not survive a second program")
    if status == "no counterexample":
        return _fit("no counterexample" + (f": {scope}" if scope else ""), " · evidence")
    if status == "agrees":
        return _fit("your example checks out" + (f": {_clip(result.get('value'), 80)}" if result.get("value") is not None else ""))
    if status == "disagrees":
        said = failing_checks(result) or result.get("value") or result.get("notes") or "?"
        return _fit(f"your example does not check out: {_clip(said, 100)}", " · recomputed by a second program" if confirmed else "")
    if status == "value":
        return _fit(f"computed {_clip(result.get('value'), 90)}", " · not kernel-checked")
    return _fit("inconclusive" + (f": {_clip(result.get('notes'), 100)}" if result.get("notes") else ""))


# ---- the Genius and the Critic's verification ----

REPLY_OUTCOMES = ("answered", "unanswered", "ill-posed")
def loads_tex(s: str):
    """json.loads with LaTeX backslashes repaired first, as it came if that fails."""
    try:
        return json.loads(fix_latex_escapes(s))
    except ValueError:
        return json.loads(s)


def extract_json_tex(text: str):
    """extract_json, which repairs LaTeX backslashes itself; kept for its callers."""
    return extract_json(text)


def settle_step(kind, label: str, text: str) -> tuple[str, str]:
    """The kind and label of a step of the Genius's argument: the kind is what the step becomes when it is adopted,
    settled by the rules the Conjecturer's rows go by (settle_kind), except that a step is never a question. A definition is
    "defined" or "remembered", never "derived" or "assumed", since nothing is argued for it; "defined" on what the rules make a
    claim or an example says nothing was argued, which is "assumed"."""
    kind = kind if kind in STEP_KINDS else "claim"
    if label == "defined":
        kind = "definition"
    settled = settle_kind(kind, text)
    settled = "definition" if settled == "assumption" else settled      # a step is self-contained: no assumption rows
    kind = settled if settled in STEP_KINDS else kind
    if kind == "definition" and label in ("derived", "assumed"):
        label = "defined"
    elif kind != "definition" and label == "defined":
        label = "assumed"
    return kind, label


TITLE_CHARS = 48             # a node's title takes no more room than about five words


def step_title(t) -> str | None:
    """A step's or a node's title, bounded by code: at most TITLE_CHARS, cut at a word with an ellipsis; never Lean."""
    if not isinstance(t, str) or not t.strip():
        return None
    t = " ".join(t.split())
    if len(t) <= TITLE_CHARS:
        return t
    cut = t[:TITLE_CHARS - 1]
    if cut.count("$") % 2:                  # never a formula cut in half: drop it
        cut = cut[:cut.rfind("$")]
    return (cut.rsplit(" ", 1)[0] if " " in cut else cut).rstrip(" ,;:") + "…"


STEP_ITEM = re.compile(r"s[1-9][0-9]?")


def parse_genius(text: str, outcomes: tuple[str, ...] = REPLY_OUTCOMES) -> dict:
    """The Genius's final answer, normalised; ValueError says what is wrong (the caller asks once more). Tool calls are
    read by agents/tools.parse_call before this is reached. `outcomes`: an attack's are its own (parse_attack)."""
    d = extract_json_tex(text)
    if not isinstance(d, dict):
        raise ValueError("the reply holds no JSON object")
    outcome = d.get("outcome")
    if outcome not in outcomes:
        raise ValueError(f"outcome must be one of {outcomes}")
    steps = []
    for s in d.get("steps") or []:
        if not isinstance(s, dict) or s.get("label") not in STEP_LABELS or not isinstance(s.get("text"), str) or not s["text"].strip():
            raise ValueError(f"every step needs a label in {STEP_LABELS} and a text")
        hyp = [h.strip() for h in (s.get("hypotheses") or []) if isinstance(h, str) and h.strip()]
        kind, label = settle_step(s.get("kind"), s["label"], s["text"])
        uses = [u.strip() for u in (s.get("uses") or []) if isinstance(u, str) and STEP_ITEM.fullmatch(u.strip())]
        steps.append({"kind": kind, "label": label, "text": s["text"].strip(), "hypotheses": hyp,
                      # the plan's graph: the steps whose conclusions this one uses
                      **({"uses": uses} if uses else {}),
                      # where the difficulty lies, whatever the label, and a title of about five words
                      **({"hard": True} if s.get("hard") is True else {}),
                      **({"title": t} if (t := step_title(s.get("title"))) else {}),
                      "source": s["source"].strip() if isinstance(s.get("source"), str) and s["source"].strip() else None,
                      # a remembered publication's parts, checked one by one against zbMATH, Crossref and arXiv
                      **({"ref": ref} if label == "remembered" and (ref := reference.clean(s.get("ref"))) else {})})
    further = [{"kind": (k if (k := settle_kind(f["kind"] if f.get("kind") in FURTHER_KINDS else "question", f["text"])) != "assumption" else "definition"),
                "text": f["text"].strip()}
               for f in d.get("further") or [] if isinstance(f, dict) and isinstance(f.get("text"), str) and f["text"].strip()][:6]
    testable = d.get("testable") if isinstance(d.get("testable"), dict) and isinstance(d["testable"].get("statement"), str) else None
    responses = [r for r in d.get("responses") or [] if isinstance(r, dict) and isinstance(r.get("objection"), str)]
    # the rows an ill-posed answer finds at fault: shown on those rows
    blames = [x.strip() for x in (d.get("blames") or []) if isinstance(x, str) and parse_ref(x.strip())][:4] if outcome == "ill-posed" else []
    n = len(steps)
    for i, st in enumerate(steps, 1):              # no step uses itself or one that is not there
        if st.get("uses"):
            st["uses"] = [u for u in dict.fromkeys(st["uses"]) if u != f"s{i}" and int(u[1:]) <= n] or None
            if not st["uses"]:
                st.pop("uses")
    claim_from = [u.strip() for u in (d.get("claim_from") or []) if isinstance(u, str) and STEP_ITEM.fullmatch(u.strip()) and int(u.strip()[1:]) <= n]
    return {"restated": _str(d, "restated"), "outcome": outcome, **({"claimFrom": list(dict.fromkeys(claim_from))} if claim_from else {}), **({"blames": blames} if blames else {}), "short": _str(d, "short"), "steps": steps[:20], "further": further,
            "testable": testable and {"statement": testable["statement"].strip(), "domain": str(testable.get("domain") or "")},
            "responses": responses}


ATTACK_OUTCOMES = ("counterexample", "hole", "stands", "unanswered")


def parse_attack(text: str) -> dict:
    """The Critic's attack on a row: the reply's shape with outcomes of its own, and for a counterexample the
    witness, concrete enough for a second program to evaluate the statement at it."""
    d = parse_genius(text, ATTACK_OUTCOMES)
    raw = extract_json_tex(text)
    w = raw.get("witness") if isinstance(raw, dict) else None
    d["witness"] = " ".join(w.split()) if isinstance(w, str) and w.strip() else None
    if d["outcome"] == "counterexample" and not d["witness"]:
        raise ValueError('a counterexample needs "witness": the values at which the statement fails, concretely')
    return d


def parse_refute(text: str) -> dict:
    d = extract_json_tex(text)
    if not isinstance(d, dict):
        return {"faithful": True, "testable": False, "experiment": None, "suspect": []}
    exp = d.get("experiment") if isinstance(d.get("experiment"), str) and d["experiment"].strip() else None
    return {"faithful": d.get("restated_faithfully") is not False, "testable": bool(d.get("testable")) and exp is not None,
            "experiment": exp and exp.strip(),
            "suspect": [s for s in d.get("suspect") or [] if isinstance(s, dict) and isinstance(s.get("why"), str)][:5]}


def parse_verdict(text: str) -> dict | None:
    """None when the verifier's reply cannot be read: the caller then shows the answer as not verified, never as passed."""
    d = extract_json_tex(text)
    if not isinstance(d, dict) or d.get("verdict") not in ("pass", "objections"):
        return None
    objections = [{"step": o.get("step") if isinstance(o.get("step"), int) else None, "text": o["text"].strip(),
                   "severity": o.get("severity") if o.get("severity") in ("fatal", "gap", "minor") else "gap"}
                  for o in d.get("objections") or [] if isinstance(o, dict) and isinstance(o.get("text"), str) and o["text"].strip()][:8]
    # a plan's reading: easier routes, advice and never an objection
    suggestions = [{"step": s.get("step") if isinstance(s.get("step"), int) else None, "text": s["text"].strip()}
                   for s in d.get("suggestions") or [] if isinstance(s, dict) and isinstance(s.get("text"), str) and s["text"].strip()][:4]
    return {"verdict": "objections" if objections else d["verdict"], "objections": objections,
            "resolved": [r for r in d.get("resolved") or [] if isinstance(r, str)], **({"suggestions": suggestions} if suggestions else {})}


def parse_quick(text: str) -> dict | None:
    """The first stage's answer, or None when the Genius does not know at once (or the reply is anything but a clean answer):
    every doubt sends the question to the thorough stage."""
    d = extract_json_tex(text)
    if not isinstance(d, dict) or d.get("known") is not True or d.get("outcome") != "answered":
        return None
    try:
        a = parse_genius(text)
    except ValueError:
        return None
    if not a.get("steps") or len(a["steps"]) > 4 or "tool" in a:
        return None
    # A gate in code: without reasoning the model thinks aloud inside its answer ("No. … Let me be exact … Actually
    # it IS sum-free", and the Critic may agree with where it ends up). An answer that is long, hedges or changes
    # its mind was not known at once, whatever it says of itself.
    said = " ".join([a["short"]] + [s["text"] for s in a["steps"]])
    if len(a["short"]) > 320 or len(said) > 1500 or _THINKING_ALOUD.search(said):
        return None
    return a


_THINKING_ALOUD = re.compile(r"\b(let me|actually|wait|hmm+|on second thought|i need to|i think|i believe|not sure|let's check|re-?check|"
                             r"correction|scratch that|no,|rather,)\b|\?\s", re.I)


def parse_quick_verdict(text: str) -> dict:
    d = extract_json_tex(text)
    if isinstance(d, dict) and d.get("verdict") in ("agree", "disagree", "unsure"):
        return {"verdict": d["verdict"], "why": str(d.get("why") or "")}
    # a verdict whose "why" broke the JSON (a quote, a formula) is still a verdict; the word is what routes the question
    m = re.search(r'"verdict"\s*:\s*"(agree|disagree|unsure)"', text or "")
    why = re.search(r'"why"\s*:\s*"(.*)', text or "", re.S)
    if m:
        return {"verdict": m.group(1), "why": " ".join((why.group(1) if why else "").split()).rstrip('"} ')}
    return {"verdict": "unsure", "why": "the Critic's quick reading could not be read"}
