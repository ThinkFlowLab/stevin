"""Edits to a file a model wrote, applied by code: instead of sending a whole file
again, a model names what changes, in the form it was trained on, and code makes the whole file, which the kernel then
compiles as any file (invariant 1: an edit can do nothing a whole file could not).

Two forms, never one of our own:
- `str_replace` (old text, new text): the contract of Anthropic's text editor tool, which the open agent harnesses copy:
  the old text must occur exactly once, as written; otherwise nothing changes and the answer says why.
- a V4A patch (`apply_v4a`): OpenAI's `apply_patch` (`openrouter:apply_patch` on the Responses API), hunks of context,
  `-` and `+` lines after `@@`, located by their context, never by line numbers; a hunk's lines may differ from the
  file's in trailing whitespace only.

Pure: no I/O. Each function returns (the new text, None) or (None, why), `why` a sentence for the model that shows the
nearest stretch of the file with its line numbers, so that the next try can quote it right."""

from __future__ import annotations

import difflib

NEAR_CHARS = 1500           # at most this much of the file shown with a refusal


def numbered(lines: list[str], start: int, end: int) -> str:
    """Lines start..end-1 (0-based) of a file, numbered from 1, cut at NEAR_CHARS."""
    out, n = [], 0
    per = max(200, NEAR_CHARS // max(1, min(len(lines), end) - max(0, start)))
    for i in range(max(0, start), min(len(lines), end)):
        line = lines[i] if len(lines[i]) <= per else lines[i][:per] + " …"      # a very long line is shown cut, never left out
        s = f"{i + 1:>5}| {line}"
        if out and n + len(s) > NEAR_CHARS:
            out.append("  …")
            break
        out.append(s)
        n += len(s) + 1
    return "\n".join(out)


def nearest(text: str, wanted: str) -> str:
    """The stretch of `text` most like `wanted`, as numbered lines with a line of context each side; "" for an empty file."""
    lines, want = text.split("\n"), wanted.split("\n")
    if not lines or not text:
        return ""
    k = max(1, len(want))
    best, at = -1.0, 0
    for i in range(0, max(1, len(lines) - k + 1)):
        r = difflib.SequenceMatcher(None, "\n".join(lines[i:i + k]), wanted, autojunk=False).quick_ratio()
        if r > best:
            best, at = r, i
    return numbered(lines, at - 1, at + k + 1)


def _occurrences(text: str, old: str) -> list[int]:
    out, i = [], text.find(old)
    while i >= 0:
        out.append(i)
        i = text.find(old, i + 1)
    return out


def str_replace(text: str, old: str, new: str) -> tuple[str | None, str | None]:
    """`old` replaced by `new` in `text`, when `old` occurs exactly once."""
    if not isinstance(old, str) or old == "":
        return None, ("old_str is empty: quote the exact text to replace (to add something, quote the line it goes "
                      "next to and repeat it in new_str)")
    if not isinstance(new, str):
        return None, "new_str must be text (empty to delete)"
    at = _occurrences(text, old)
    if len(at) == 1:
        return text[:at[0]] + new + text[at[0] + len(old):], None
    if not at:
        near = nearest(text, old)
        return None, ("old_str was not found in the file, character for character (spaces and line breaks count); nothing "
                      "was changed." + (f" The nearest lines are:\n{near}" if near else ""))
    lines = [text.count("\n", 0, i) + 1 for i in at]
    return None, (f"old_str occurs {len(at)} times (lines {', '.join(map(str, lines[:8]))}{' …' if len(lines) > 8 else ''}); "
                  "nothing was changed. Quote more of the text around it, so that it occurs once.")


# ---- V4A -----------------------------------------------------------------------------------------------------------

def _hunks(diff: str) -> list[tuple[str, list[str], list[str]]] | str:
    """The patch's hunks as (anchor, old lines, new lines), or why it cannot be read."""
    hunks: list[tuple[str, list[str], list[str]]] = []
    anchor, old, new, open_ = "", [], [], False
    for raw in diff.split("\n"):
        if raw.startswith("***"):                   # *** Begin Patch, *** Update File: …, *** End of File, *** End Patch, or
            continue                                # a marker cut short ("***")
        if raw.startswith("@@"):
            if open_ and (old or new):
                hunks.append((anchor, old, new))
            anchor, old, new, open_ = raw[2:].strip(), [], [], True
            continue
        if not open_:
            if raw.strip() == "":
                continue
            open_ = True                            # a patch whose first hunk has no @@
        if raw.startswith("+"):
            new.append(raw[1:])
        elif raw.startswith("-"):
            old.append(raw[1:])
        elif raw.startswith(" "):
            old.append(raw[1:])
            new.append(raw[1:])
        elif raw == "":
            old.append("")                          # a blank context line whose space was lost
            new.append("")
        else:
            return f"the line {raw[:80]!r} starts with neither ' ', '-', '+' nor '@@'"
    if open_ and (old or new):
        hunks.append((anchor, old, new))
    # trailing blank context lines are what a lost final newline leaves
    out = []
    for a, o, n in hunks:
        while o and n and o[-1] == "" and n[-1] == "":
            o, n = o[:-1], n[:-1]
        out.append((a, o, n))
    return out


def _find(lines: list[str], block: list[str], start: int) -> list[int]:
    """Where `block` occurs in `lines` from `start` on: exactly first, else ignoring trailing whitespace."""
    k = len(block)
    exact = [i for i in range(start, len(lines) - k + 1) if lines[i:i + k] == block]
    if exact:
        return exact
    b = [x.rstrip() for x in block]
    return [i for i in range(start, len(lines) - k + 1) if [x.rstrip() for x in lines[i:i + k]] == b]


def _keep_context(found: list[str], old: list[str], new: list[str]) -> list[str]:
    """The hunk's new lines, its context lines as the file has them (a match that forgave trailing whitespace must not
    change the lines it only stood beside)."""
    ops = difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
    out: list[str] = []
    for tag, i1, i2, j1, j2 in ops:
        out += found[i1:i2] if tag == "equal" else new[j1:j2]
    return out


def apply_v4a(text: str, diff: str) -> tuple[str | None, str | None]:
    """A V4A `update_file` patch applied to `text`: every hunk located by its context, at its first match after its `@@`
    anchor line when it names one and after the hunk before it, as V4A says; a hunk found nowhere changes nothing."""
    hunks = _hunks(diff or "")
    if isinstance(hunks, str):
        return None, f"The patch could not be read: {hunks}; nothing was changed."
    if not hunks:
        return None, "The patch has no hunks; nothing was changed."
    lines, cursor = text.split("\n"), 0
    for n, (anchor, old, new) in enumerate(hunks, 1):
        start = cursor
        if anchor:
            hit = [i for i in range(cursor, len(lines)) if lines[i].strip() == anchor.strip()]
            if len(hit) == 1:
                start = hit[0] + (0 if old and lines[hit[0]].strip() == old[0].strip() else 1)
            elif not hit:
                hit = [i for i in range(cursor, len(lines)) if anchor.strip() in lines[i]]
                if len(hit) == 1:
                    start = hit[0] + 1
        if not old:                                 # an insertion with no context: after the anchor, or at the end
            at = start if anchor else len(lines)
            lines[at:at] = new
            cursor = at + len(new)
            continue
        at = _find(lines, old, start)
        if not at and start != cursor:              # the anchor misled: the context alone decides
            at = _find(lines, old, cursor)
        # V4A's own rule, which OpenAI's apply_patch implements: a hunk goes to its first match after the hunk before it (or
        # its @@ line), not only to a unique one: models write hunks that match many places and expect the first
        at = at[:1]
        if len(at) == 1:
            i = at[0]
            got = _keep_context(lines[i:i + len(old)], old, new)
            lines[i:i + len(old)] = got
            cursor = i + len(got)
            continue
        if not at and new and _find(lines, new, cursor):
            # the hunk's result is in the file already: the same change sent twice in one reply (a second patch with
            # the first's change in another form), done, not a failure
            cursor = _find(lines, new, cursor)[0] + len(new)
            continue
        if not at:
            near = nearest("\n".join(lines), "\n".join(old))
            return None, (f"Hunk {n} of the patch: its context and '-' lines were not found in the file; nothing was "
                          "changed." + (f" The nearest lines are:\n{near}" if near else ""))
        return None, (f"Hunk {n} of the patch matches {len(at)} places (lines {', '.join(str(i + 1) for i in at[:8])}); "
                      "nothing was changed. Give it more context lines, or an @@ line naming the declaration.")
    return "\n".join(lines), None


# ---- the smallest edits between two files (the bench's lower bound) ------------------------------------------------

def minimal_replacements(a: str, b: str) -> list[tuple[str, str]]:
    """str_replace edits that turn `a` into `b`, each (old, new) with as many lines of context as make `old` unique in
    the file as the earlier edits leave it, applied in order."""
    al, bl = a.split("\n"), b.split("\n")
    ops = [op for op in difflib.SequenceMatcher(None, al, bl, autojunk=False).get_opcodes() if op[0] != "equal"]
    edits: list[tuple[str, str]] = []
    cur = list(al)
    shift = 0                                       # lines added minus removed by the edits so far
    for tag, i1, i2, j1, j2 in ops:
        i1s, i2s = i1 + shift, i2 + shift
        new_mid = bl[j1:j2]
        ctx = 0 if tag == "replace" else 1          # a deletion or an insertion takes a line beside it, so that its line break goes too
        while True:
            lo, hi = max(0, i1s - ctx), min(len(cur), i2s + ctx)
            old = "\n".join(cur[lo:hi])
            text = "\n".join(cur)
            if old and len(_occurrences(text, old)) == 1:
                break
            if lo == 0 and hi == len(cur):
                break
            ctx += 1
        new = "\n".join(cur[lo:i1s] + new_mid + cur[i2s:hi])
        edits.append((old, new))
        cur[lo:hi] = cur[lo:i1s] + new_mid + cur[i2s:hi]
        shift += (j2 - j1) - (i2 - i1)
    return edits


def minimal_v4a(a: str, b: str, context: int = 3) -> str:
    """A V4A patch (as `difflib.unified_diff`'s hunks, line numbers dropped) that turns `a` into `b`."""
    out = []
    for k, line in enumerate(difflib.unified_diff(a.split("\n"), b.split("\n"), lineterm="", n=context)):
        if k < 2:                                   # the ---/+++ header (a removed Lean comment also starts with ---)
            continue
        out.append("@@" if line.startswith("@@") else line)
    return "\n".join(out)


# ---- the model's own lines (a model sees only what it wrote) -------------------------------------------------------

CODE_ADDED = "in what code added to your file (the page's definitions, the frozen header, or the import), not your text: "


def line_map(own: str, compiled: str) -> dict[int, int | None]:
    """Each line of the file compiled (1-based) to its line in the model's own file, None for a line code added. Code
    restores the frozen header and the page's definitions, puts `import Mathlib` and `trace_state` in; a line it only
    rewrote in place (`sorry` as `(trace_state; sorry)`) keeps its number."""
    a, b = own.split("\n"), compiled.split("\n")
    out: dict[int, int | None] = {}
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            out.update({j1 + k + 1: i1 + k + 1 for k in range(j2 - j1)})
            continue
        # a block rewritten with lines added or dropped: each compiled line to the most like own line after the last one
        # matched, when they are alike (`sorry` rewritten beside an added `end Page`); otherwise code's
        nxt = i1
        for j in range(j1, j2):
            best, at = 0.0, None
            for i in range(nxt, i2):
                x, y = a[i].strip(), b[j].strip()
                r = 0.0 if not x else 1.0 if x in y else difflib.SequenceMatcher(None, x, y, autojunk=False).ratio()
                if r > best:
                    best, at = r, i
            if at is not None and best >= 0.5:
                out[j + 1], nxt = at + 1, at + 1
            else:
                out[j + 1] = None
    return out


def to_own(messages: list[dict], mapping: dict[int, int | None]) -> list[dict]:
    """Compiler messages with their lines in the model's own file; one on a line code added says so, at line 0."""
    out = []
    for m in messages:
        line = int(m.get("line") or 0)
        if not line or line not in mapping:
            out.append(m)
        elif mapping[line] is None:
            out.append({**m, "line": 0, "text": CODE_ADDED + str(m.get("text") or "")})
        else:
            out.append({**m, "line": mapping[line]})
    return out


# ---- the reply loops (edits everywhere a model revises its own text, the whole still allowed) ----------------------

def hint(llm, what: str, after: str) -> str:
    """EDIT_HINT for a model that may edit (agents/llm.may_edit), else nothing: a cheap model is not offered
    file.edit unless the gear allows it, so it is not told of it either."""
    from agents.llm import may_edit
    return EDIT_HINT.format(what=what, after=after) if may_edit(llm) else ""


EDIT_HINT = ("Or, instead of all of it again, change your last {what} with file.edit (old_str exactly as it stands, once; "
             "several calls in order), sending only what changes, then reply {after}.")


def text_tool(holder: dict, *, what: str):
    """`file.edit`: the model's last text (`holder["text"]`, the text as it wrote it) changed in place by the `str_replace`
    contract, or by a V4A patch (`apply_patch` on the Responses API); the loop that offers it checks the result as it
    checks a text sent whole. A Tool of the shared tool loop, which answers each call in the API's order."""
    from agents.responses_api import APPLY_PATCH, NOT_APPLIED
    from agents.tools import Tool, params

    async def handler(args: dict):
        base = holder.get("text") or ""
        if "diff" in args:
            new, why = apply_v4a(base, str(args.get("diff") or ""))
        else:
            new, why = str_replace(base, args.get("old_str") if isinstance(args.get("old_str"), str) else "",
                                   args.get("new_str") if isinstance(args.get("new_str"), str) else None)
        if new is None:
            return f"{NOT_APPLIED} {why}"
        holder["text"] = new
        return f"Applied: your {what} is now {len(new.splitlines())} lines; it is checked when you reply."
    return Tool("file.edit", handler, pool="lean", kind="view",
                description=(f"Change your last {what} as you wrote it: old_str must be its text exactly as it stands (spaces "
                             "and line breaks count), occurring once; new_str replaces it. Send only what changes."),
                parameters=params(("old_str", "new_str"), path=f"Your last {what}.", old_str="Its text, once.", new_str="What replaces it."),
                responses_spec={"type": "openrouter:apply_patch"}, responses_name=APPLY_PATCH)


def with_edit(d: dict, key: str, holder: dict, before: str | None, last: dict | None = None) -> dict:
    """A reply's JSON with `key` filled from the edited text when the reply left it out after file.edit changed it (the
    other fields from the reply, else from the last reply)."""
    if isinstance(d, dict) and not d.get(key) and before is not None and holder.get("text") and holder["text"] != before:
        return {**(last or {}), **{k: v for k, v in d.items() if k != "done"}, key: holder["text"]}
    return d if isinstance(d, dict) else {}
