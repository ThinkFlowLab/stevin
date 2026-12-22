"""The tool loop the agents share, and the page tools. A model may reply, instead of its answer, with ONLY `{"tool":
"<name>", "args": {...}}`; the call is run in code, its result goes back as the next user message, and the loop goes on
until a reply that is not a call. It is a text protocol over one chat endpoint (R-27), shared so that the Genius, the
Critic, the Formaliser and the Experimenter can pull what they need from the page instead of being fed it: `page.get`
returns one row's full record (agents/context.row_text) and `page.search` finds rows on every page of the board. Page
calls count against no other budget and have a cap of their own. What was pulled goes onto the job's `Told` when the
model client carries one (agents/told.Counting), and so onto the `told` record.

The tools go through the provider's own tool calling where the model has it (`Tool.parameters`, `specs`;
OpenRouter and vLLM translate each model's own call format, DeepSeek's DSML or Qwen's tags, into OpenAI's): the calls come
back as data and the results go back as `tool` messages. The text protocol stays as the fallback, for a model without tool
calling and for one that writes a call as text all the same (DeepSeek's markup included, `native_calls`)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Awaitable, Callable

from agents.context import row_out
from agents.schemas import extract_json, fix_latex_escapes
from agents.views import Out, grep, handle_of, marked, output_event, view, window
from server.refs import parse_ref

ARG_CHARS = 8000            # of one argument a model writes, cut with a marker (a smaller cut loses a row's text's end)
# arguments that are a whole file and are never cut: a `lean.try` source cut at ARG_CHARS would be compiled with the
# cut's marker in it ("`end Pag` … [cut: 1 more characters]", "Expected `Page`"), the model shown errors of a file it
# never wrote
WHOLE_ARGS: dict[str, tuple[str, ...]] = {"lean.try": ("source",), "lean.edit": ("old_str", "new_str", "diff"),
                                          "plan.edit": ("old_str", "new_str"), "file.edit": ("old_str", "new_str", "diff")}
# an edit's text exactly, its line breaks too


def cut_args(tool: str, args: dict) -> dict:
    """A call's string arguments as the handler gets them: stripped, cut at ARG_CHARS with a marker, unless the argument is
    one the tool takes whole (WHOLE_ARGS)."""
    whole = WHOLE_ARGS.get(tool, ())
    return {str(k): ((v if k in whole else marked(v.strip(), ARG_CHARS)) if isinstance(v, str) else v) for k, v in args.items()}
# No cut of the loop's own (R-111): a cut here below a row's own cut and its marker would make a long row simply stop.
# A reply is kept whole in the page's log and the
# model reads its view (agents/views.py), cut by its kind, with the handle that `more` and `grep` read.
KEEP_INLINE = 500           # a reply this short is kept in the job's told record itself; a longer one as an `output` event
LOOKABLE = ("pdf", "ps", "jpg", "png")          # the formats with page images (corpus/parse.render)
IMAGE_TOOLS = ("paper.look",)                   # tools whose reply carries an image: never offered to a text-only model
PAGE_TOOLS = ("page.get", "page.search", "more", "grep", "page.proof", "page.at_work", "page.closed_facts")
# one sentence per pool of calls (`run_with_tools`): a pool that is spent leaves the others as they are
NO_CALLS_LEFT = "No calls of that tool's kind are left. Go on without it, and give the final answer when you can."
NO_LEAN_LEFT = "No Lean or Mathlib calls are left. Go on without them, and give the final answer when you can."
NO_PAGE_LEFT = "No page lookups are left. Go on without them, and give the final answer when you can."
NO_PAPER_LEFT = "No paper lookups are left. Go on without them, and give the final answer when you can."
NO_SOURCE_LEFT = "No source lookups are left. Go on without them, and give the final answer when you can."
# said after the pool's own sentence when no pool has a call left
NO_TOOLS_LEFT = "No tool calls of any kind are left: reply with the final answer now."
# replies in a row that only ask for what is no longer left before the loop gives up (a model may ask for a row again
# and again after its page lookups are spent, the context growing by each refusal)
REFUSED_MAX = 3


@dataclass
class Tool:
    name: str
    handler: Callable[[dict], Awaitable[str]]     # the arguments, as the model wrote them -> the text the model sees
    counted: bool = True                          # against `tool_calls`; a page tool counts against `page_calls` instead
    description: str = ""                         # for the provider's own tool calling
    parameters: dict | None = None                # its arguments as JSON Schema; None: one string argument per name the
                                                  # prompt gives, taken as it comes (additionalProperties)
    kind: str = "other"                           # what its reply is, for the cut (agents/views.py); "view": already a view
                                                  # of a kept output (more, grep), neither kept again nor cut
    keep: Callable | None = None                  # async (event) -> None: appends an `output` event to the page (page tools)
    pool: str = ""                                # a cap of its own instead ("lean", `lean_calls`, the Lean tools;
                                                  # "paper", `paper_calls`, the page's papers;
                                                  # "source", `source_calls`, the page's sources)
    responses_spec: dict | None = None            # offered in its place on the Responses API (lean.edit as
    responses_name: str = ""                      # OpenRouter's apply_patch), whose calls come back under this name


def params(required: tuple[str, ...] = (), **props) -> dict:
    """A JSON Schema of an object: `name="description"` a string, `name=("array", "description")` a list of strings,
    `name=("object", "description")` an object, `name=("boolean", "description")` true or false."""
    out = {}
    for k, v in props.items():
        if isinstance(v, tuple) and v[0] in ("object", "boolean"):
            out[k] = {"type": v[0], "description": v[1]}
        elif isinstance(v, tuple):
            out[k] = {"type": "array", "items": {"type": "string"}, "description": v[1]}
        else:
            out[k] = {"type": "string", "description": v}
    return {"type": "object", "properties": out, "required": list(required)}


def native_name(name: str) -> str:
    """A tool's name as providers allow it (letters, digits, _ and -): page.get is page_get."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


def specs(tools: list["Tool"], responses: bool = False) -> list[dict]:
    """The tools in the form of OpenAI's tool calling, which OpenRouter and vLLM take for every model that has tool calling;
    on the Responses API (`responses`) a tool with a server tool of its own is offered as that (lean.edit as apply_patch)."""
    return [t.responses_spec if responses and t.responses_spec else
            {"type": "function", "function": {"name": native_name(t.name), "description": (t.description or t.name)[:1000],
                                              "parameters": t.parameters or {"type": "object", "properties": {}, "additionalProperties": True}}}
            for t in tools]


def via_responses(llm) -> bool:
    """Whether the client sends its calls to the Responses API (agents/llm.LLM.responses)."""
    f = getattr(llm, "responses", None)
    try:
        return bool(f()) if callable(f) else False
    except Exception:  # noqa: BLE001
        return False


def native_args(raw: str, tool: str = "") -> dict | str:
    """A native call's arguments, or why they could not be read. JSON written by the model: a LaTeX backslash taken for a
    JSON escape (a form feed or a backspace in the text, which no row ever means) is read again with the backslashes
    repaired."""
    try:
        args = json.loads(raw or "{}")
    except ValueError:
        try:
            args = json.loads(fix_latex_escapes(raw))
        except ValueError:
            return "its arguments are not JSON"
    else:
        if any(isinstance(v, str) and ("\x0c" in v or "\x08" in v) for v in (args.values() if isinstance(args, dict) else [])):
            try:
                args = json.loads(fix_latex_escapes(raw))
            except ValueError:
                pass
    if not isinstance(args, dict):
        return "its arguments are not an object"
    return cut_args(tool, args)


_DSML_INVOKE = re.compile(r"<[|｜]\s*DSML\s*[|｜]\s*invoke\s+name=\"([^\"]+)\"\s*>(.*?)</[|｜]\s*DSML\s*[|｜]\s*invoke\s*>", re.S)
_DSML_PARAM = re.compile(r"<[|｜]\s*DSML\s*[|｜]\s*parameter\s+name=\"([^\"]+)\"([^>]*)>(.*?)</[|｜]\s*DSML\s*[|｜]\s*parameter\s*>", re.S)


def native_calls(text: str) -> str | None:
    """DeepSeek's own markup for tool calls (`<｜DSML｜ invoke name="page.write">` with its parameters), which its model falls
    back to now and then (else shown as the Chair's answer), rewritten as our calls, one JSON object
    a line; None when the text holds none."""
    if not isinstance(text, str) or "DSML" not in text:
        return None
    out = []
    for name, body in _DSML_INVOKE.findall(text):
        args: dict = {}
        for pname, attrs, value in _DSML_PARAM.findall(body):
            raw = value.strip()
            if 'string="true"' in attrs:
                val = raw
            else:
                val = extract_json(fix_latex_escapes(raw)) if raw[:1] in "{[" else None
                if val is None:
                    try:
                        val = json.loads(raw)
                    except ValueError:
                        val = raw
            if pname == "args" and isinstance(val, dict):
                args.update(val)
            else:
                args[pname] = val
        out.append(json.dumps({"tool": name, "args": args}, ensure_ascii=False))
    return "\n".join(out) or None


def parse_call(text: str, names: tuple[str, ...] | list[str]) -> dict | None:
    """{"tool", "args"} when the reply is a tool call, None when it is not one. A call to a tool that does not exist, or
    without its arguments, raises ValueError so the caller can ask once more."""
    text = native_calls(text) or text
    # LaTeX in an argument with its backslashes single ("$\\gcd(m,n)$") is not JSON; repaired as the agents' own parsers do
    # (else the Chair's writes are unreadable, and it then says the rows are up)
    d = extract_json(fix_latex_escapes(text)) if isinstance(text, str) else None
    if not isinstance(d, dict):
        d = extract_json(text)
    if not isinstance(d, dict) or "tool" not in d:
        return None
    if d["tool"] not in names or not isinstance(d.get("args"), dict):
        raise ValueError(f"tool must be one of {tuple(names)} with args")
    return {"tool": d["tool"], "args": cut_args(d["tool"], d["args"])}


def parse_calls(text: str, names: tuple[str, ...] | list[str]) -> list[dict] | None:
    """Several tool calls in one reply (_parse_calls), LaTeX backslashes repaired first; DeepSeek's own markup taken too."""
    text = native_calls(text) or text
    if isinstance(text, str):
        fixed = _parse_calls(fix_latex_escapes(text), names)
        if fixed:
            return fixed
    return _parse_calls(text, names)


def _parse_calls(text: str, names: tuple[str, ...] | list[str]) -> list[dict] | None:
    """Several tool calls in one reply, one JSON object after another and nothing else (a model may ask for six rows at
    once, and the six lines must not be shown as its answer). None when the reply is anything else."""
    dec, i, out = json.JSONDecoder(), 0, []
    s = (text or "").strip()
    if s.startswith("```"):
        s = s.strip("`").removeprefix("json").strip()
    while i < len(s):
        while i < len(s) and s[i] in " \t\r\n,":
            i += 1
        if i >= len(s):
            break
        try:
            obj, i = dec.raw_decode(s, i)
        except ValueError:
            return None
        if not (isinstance(obj, dict) and obj.get("tool") in names and isinstance(obj.get("args"), dict)):
            return None
        out.append({"tool": obj["tool"], "args": cut_args(obj["tool"], obj["args"])})
    return out if len(out) > 1 else None


def looks_like_calls(text: str) -> bool:
    """A final answer that is only tool-call JSON: never shown as an answer."""
    s = (text or "").strip().strip("`").removeprefix("json").strip()
    if "DSML" in s and ("invoke" in s or "calls" in s):          # a model's own tool-call markup, never an answer
        return True
    return s.startswith('{"tool"') or s.startswith("{'tool'") or s.startswith('{ "tool"')


async def deliver(tool: Tool, name: str, args: dict, out, *, keep=None, told=None, used=None, log=print, room: int | None = None,
                  uncut: bool = False) -> str:
    """What the model reads of a tool's reply: kept whole (in the told record when short, else as an `output` event on the
    page), cut by its kind with a marker naming the handle, and recorded as pulled with what was read of it. `uncut`: the
    call cannot read past a cut (no `more`, or nowhere to keep the reply), so it reads the reply whole (R-111)."""
    if not isinstance(out, Out):
        out = Out(out if isinstance(out, str) else json.dumps(out, ensure_ascii=False), tool.kind)
    whole = out.text
    asked = json.dumps(args, ensure_ascii=False)
    handle = None
    if tool.kind == "view":
        shown = whole
    elif uncut:
        shown = whole
        if len(whole) > KEEP_INLINE and keep is not None:
            handle = handle_of(whole)
            try:
                await keep(output_event(whole, out.kind, tool=name, args=asked))
            except Exception as e:  # noqa: BLE001  (read whole all the same)
                log(f"tool {name}: the output could not be kept: {type(e).__name__}: {e}")
                handle = None
    else:
        if len(whole) > KEEP_INLINE and keep is not None:
            handle = handle_of(whole)
            try:
                await keep(output_event(whole, out.kind, tool=name, args=asked))
            except Exception as e:  # noqa: BLE001  (not kept: the cut says so)
                log(f"tool {name}: the output could not be kept: {type(e).__name__}: {e}")
                handle = None
        shown = view(out, out.kind, handle, room=room)
    if used is not None:
        used.append({"tool": name, "asked": asked, "summary": whole[:200], "chars": len(whole), "read": len(shown),
                     **({"handle": handle} if handle else {}), "kind": out.kind})
    if told is not None:
        told.pull(name, args, whole, read=len(shown), handle=handle, kind=out.kind,
                  text=whole if len(whole) <= KEEP_INLINE and tool.kind != "view" else None)
    log(f"tool {name} {asked[:80]} -> {len(whole)} chars" + (f", {len(shown)} read" if len(shown) < len(whole) else ""))
    return shown


async def run_with_tools(llm, messages: list[dict], tools: list[Tool], *, tag: str, tool_calls: int = 0, page_calls: int = 8,
                         lean_calls: int = 12, paper_calls: int = 8, source_calls: int = 12, spent=None, used: list[dict] | None = None, log=print, retries: int = 1, between=None, unread: list | None = None,
                         **chat_kw) -> tuple[dict | None, str | None]:
    """Model turns until a reply that is not a tool call. Returns (that reply, as `llm.chat` gave it, None) or (None, why).
    `messages` grows with every call and result, so the caller goes on in the same conversation. `spent`, when given, is
    a Genius-style accumulator with `add(r)`; `used` collects {tool, asked, summary} for the record. No money or time
    limit here (R-50): a call is sized by what is left before the hold (agents/llm.money_left). `between`,
    when given, is asked before every call but the first for text that came meanwhile (the mathematician's messages during
    a Chair task, agents/chair.py); it goes in with the last result."""
    from agents.llm import EDIT_TOOLS, may_edit, sees_images
    if hasattr(llm, "caps"):
        try:
            await llm.caps()                    # the catalogue's prices, for whether this model may edit
        except Exception:  # noqa: BLE001
            pass
    if not may_edit(llm):                       # a cheap model writes whole texts (the gear)
        tools = [t for t in tools if t.name not in EDIT_TOOLS]
    if not sees_images(llm):                    # an image would be refused by the endpoint (agents/llm.NO_VISION)
        tools = [t for t in tools if t.name not in IMAGE_TOOLS]
    by_name = {t.name: t for t in tools}
    bad = 0
    caps = {"tool": tool_calls, "page": page_calls, "lean": lean_calls, "paper": paper_calls, "source": source_calls}
    made = dict.fromkeys(caps, 0)

    def pool(tool: Tool) -> str:
        return tool.pool or ("tool" if tool.counted else "page")

    def left(tool: Tool) -> bool:
        return made[pool(tool)] < caps[pool(tool)]

    def none_left(tool: Tool) -> str:
        own = {"page": NO_PAGE_LEFT, "paper": NO_PAPER_LEFT, "lean": NO_LEAN_LEFT, "source": NO_SOURCE_LEFT}.get(pool(tool), NO_CALLS_LEFT)
        return own if any(left(t) for t in tools) else f"{own} {NO_TOOLS_LEFT}"
    told = getattr(llm, "told", None)
    keep = next((t.keep for t in tools if t.keep is not None), None)     # the page's log, through the page tools' bus
    # a reply is cut only where the call can read past the cut (R-111): it has `more` and the reply is kept; else whole
    readable = keep is not None and any(t.name == "more" for t in tools)
    # the provider's own tool calling where the model has it: the model writes calls in the form it was trained
    # on and the provider hands them over as data, so no call reaches the page as text; the text protocol below stays for a
    # model without it, and for a model that writes a call as text all the same
    native = bool(by_name) and getattr(llm, "native_tools", False) is True
    responses = native and via_responses(llm)
    offered = {"tools": specs(tools, responses)} if native else {}
    of_native = {native_name(t.name): t.name for t in tools}
    if responses:
        of_native.update({t.responses_name: t.name for t in tools if t.responses_spec and t.responses_name})
    first = True
    refused = 0

    def given_up() -> str | None:
        return (f"it kept asking for tools that ran nothing, none left or none it could run ({refused} replies in a row)"
                if refused >= REFUSED_MAX else None)
    while True:
        news = between() if between is not None and not first else None
        if news:
            if messages[-1]["role"] == "user" and isinstance(messages[-1]["content"], str):
                messages[-1] = {**messages[-1], "content": f"{messages[-1]['content']}\n\n{news}"}
            else:
                messages.append({"role": "user", "content": news})
        first = False
        from agents.views import READERS
        token = READERS.set(frozenset(t.name for t in tools) if readable else frozenset(n for n in (t.name for t in tools) if n != "more"))
        try:
            r = await llm.chat(messages, tag=tag, **offered, **chat_kw)
        finally:
            READERS.reset(token)
        if spent is not None:
            spent.add(r)
        if r.get("tool_calls"):
            messages.append(r.get("message") or {"role": "assistant", "content": r.get("content")})
            spent_only = True
            seen: list[Out] = []                    # the images the calls returned, after the calls' results
            for c in r["tool_calls"]:
                name = of_native.get(c["name"], c["name"])
                tool = by_name.get(name)
                args = native_args(c.get("arguments") or "", name)
                if tool is None:
                    out = f"There is no tool {c['name']}; nothing was run."
                elif isinstance(args, str):
                    out = f"That call could not be read ({args}), so nothing was run. Call it again."
                elif not left(tool):
                    out = none_left(tool)
                else:
                    try:
                        raw = await tool.handler(args)
                    except ValueError as e:
                        out = f"That call could not be run: {e}. Nothing was done."
                    else:
                        # a reply in which no call ran counts towards REFUSED_MAX, a call its handler refused included:
                        # else a model that repeats such a call loops without end
                        spent_only = False
                        made[pool(tool)] += 1
                        out = await deliver(tool, name, args, raw, keep=keep, uncut=not readable, told=told, used=used, log=log)
                        seen += [raw] if isinstance(raw, Out) and raw.image else []
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": out})
            if seen:                                # a tool message carries text only: the images come as the next user message
                messages.append({"role": "user", "content": with_images("The images the calls above returned.", seen)})
            refused = refused + 1 if spent_only else 0
            if why := given_up():
                return None, why
            continue
        if r.get("content") is None:
            return None, f"the model did not answer: {r.get('error')}"
        many = parse_calls(r["content"], tuple(by_name)) if by_name else None
        if many:                                    # several calls in one reply: each is run, in order, within the caps
            messages.append({"role": "assistant", "content": r["content"]})
            results = []
            seen = []
            spent_only = True                       # no call of the reply ran (`given_up`)
            for call in many:
                tool = by_name[call["tool"]]
                if not left(tool):
                    results.append(f"{call['tool']} {json.dumps(call['args'], ensure_ascii=False)}: no calls of this kind are left")
                    continue
                try:
                    raw = await tool.handler(call["args"])
                except ValueError as e:
                    results.append(f"{call['tool']} {json.dumps(call['args'], ensure_ascii=False)}: could not be run: {e}")
                    continue
                spent_only = False
                made[pool(tool)] += 1
                out = await deliver(tool, call["tool"], call["args"], raw, keep=keep, uncut=not readable, told=told, used=used, log=log)
                seen += [raw] if isinstance(raw, Out) and raw.image else []
                results.append(f"Result of {call['tool']} {json.dumps(call['args'], ensure_ascii=False)}:\n{out}")
            messages.append({"role": "user", "content": with_images("\n\n".join(results) + "\n\nContinue: another tool call, or the final reply.", seen)})
            refused = refused + 1 if spent_only else 0
            if why := given_up():
                return None, why
            continue
        try:
            call = parse_call(r["content"], tuple(by_name)) if by_name else None
        except ValueError as e:
            bad += 1
            if unread is not None:
                unread.append(r["content"][:4000])
            if bad > retries:
                return None, f"the reply could not be read: {e}"
            messages += [{"role": "assistant", "content": r["content"]},
                         {"role": "user", "content": f"That could not be read: {e}, so nothing was run. Reply with ONLY the JSON object, every backslash doubled."}]
            continue
        if call is None:
            if by_name and looks_like_calls(r["content"]):          # tool calls the parse could not take: never an answer
                bad += 1
                if unread is not None:
                    unread.append(r["content"][:4000])
                if bad > retries:
                    return None, "the reply was tool calls that could not be read"
                messages += [{"role": "assistant", "content": r["content"]},
                             {"role": "user", "content": "That could not be read as tool calls, so NOTHING was run and nothing is on the page. "
                                                         "Make ONE call, as ONLY the JSON object, every backslash doubled; or give the final "
                                                         "reply without saying you did what was not run."}]
                continue
            return r, None
        tool = by_name[call["tool"]]
        messages.append({"role": "assistant", "content": json.dumps({"tool": call["tool"], "args": call["args"]}, ensure_ascii=False)})
        if not left(tool):
            messages.append({"role": "user", "content": none_left(tool)})
            refused += 1
            if why := given_up():
                return None, why
            continue
        refused = 0
        try:
            raw = await tool.handler(call["args"])
        except ValueError as e:                     # the handler's word that the arguments make no sense: asked once more
            bad += 1
            if bad > retries:
                return None, f"the tool call could not be read: {e}"
            messages.append({"role": "user", "content": f"That call could not be run: {e}. Reply with ONLY the JSON object."})
            continue
        made[pool(tool)] += 1
        out = await deliver(tool, call["tool"], call["args"], raw, keep=keep, uncut=not readable, told=told, used=used, log=log)
        messages.append({"role": "user", "content": with_images(f"Result of {call['tool']}:\n{out}\n\nContinue: another tool call, or the final reply.",
                                                                [raw] if isinstance(raw, Out) and raw.image else [])})


def with_images(text: str, outs: list[Out]) -> str | list[dict]:
    """A user message's content: the text alone, or the text and the images the tools returned, in OpenAI's parts (the
    Responses API's edge translates them, agents/responses_api._parts)."""
    if not outs:
        return text
    import base64
    return [{"type": "text", "text": text}] + [
        {"type": "image_url", "image_url": {"url": f"data:{o.image_mime};base64," + base64.b64encode(o.image).decode()}} for o in outs]


def one_arg(args: dict, key: str) -> str:
    """The one string argument a tool takes; ValueError when it is missing."""
    v = args.get(key)
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"the call needs a {key}")
    return v.strip()


def search_lines(query: str, pages: dict[str, list[dict]], *, limit: int = 20) -> list[str]:
    """The rows on every page whose identifier, short name or prose holds the words of the query, best first."""
    words = [w for w in query.lower().split() if w]
    if not words:
        return []
    hits = []
    for page, claims in pages.items():
        for c in claims:
            hay = f"{c.get('ref') or ''} {c.get('short') or ''} {c.get('prose') or ''}".lower()
            n = sum(1 for w in words if w in hay)
            if n:
                hits.append((-n, page, c))
    hits.sort(key=lambda h: (h[0], h[1], h[2].get("ref") or ""))
    rest = len(hits) - limit
    return [f"p{page}/{c.get('ref') or '?'} [{' + '.join(c.get('marks') or ['open'])}] ({c.get('kind') or 'claim'}) "
            f"{' '.join(str(c.get('prose') or '').split())[:120]}" for _, page, c in hits[:limit]] + (
        [f"… and {rest} more rows: narrow the words, or page.get a row by its identifier"] if rest > 0 else [])


def page_tools(bus, *, page: str | None = None) -> list[Tool]:
    """`page.get {ref, page?}` and `page.search {query}` over the board the bus is on; `more {handle, from?}` and
    `grep {handle, pattern}` over the outputs kept whole in this page's log; `page.proof {ref}`, the proof
    the kernel accepted. Every failure is a sentence to the model, never an exception: the page is one more thing a model
    may ask about and get a plain answer."""
    async def find(args: dict):
        ref = one_arg(args, "ref")
        parsed = parse_ref(ref)
        if not parsed:
            raise ValueError("ref must be an identifier such as c3, or p1/d2 for a row of page 1")
        where, r = parsed
        if where is None and isinstance(args.get("page"), (str, int)) and str(args["page"]).strip():
            where = str(args["page"]).strip()
        try:
            state = await (bus.state() if where is None or where == page else bus.state_of(where))
        except Exception as e:  # noqa: BLE001
            return None, where, None, f"The page could not be read: {type(e).__name__}: {e}"
        row = next((c for c in state.get("claims", []) if c.get("ref") == r), None)
        if row is None:
            return None, where, state, f"No row {ref} on {'this page' if where is None else 'page ' + where} of this board."
        return row, where, state, None

    async def get(args: dict):
        row, where, state, why = await find(args)
        if row is None:
            return why
        rec = row.get("record") or {}
        if rec.get("evidenceEarlier") and hasattr(bus, "evidence_of"):
            # the record holds the last few results; every one is read from the log (R-111)
            try:
                every = await bus.evidence_of(where or page or bus.page, row["id"])
                if len(every) > len(rec.get("evidence") or []):
                    row = {**row, "record": {**{k: v for k, v in rec.items() if k != "evidenceEarlier"}, "evidence": every}}
            except Exception:  # noqa: BLE001  (not read: row_out says how many were left out)
                pass
        return row_out(row, page=where, claims=state.get("claims", []))

    async def search(args: dict):
        query = one_arg(args, "query")
        try:
            names = await bus.pages()
            folds = {}
            for name in names:
                folds[name] = (await (bus.state() if name == page else bus.state_of(name))).get("claims", [])
        except Exception as e:  # noqa: BLE001
            return f"The board could not be read: {type(e).__name__}: {e}"
        lines = search_lines(query, folds)
        return Out("\n".join(lines), "search") if lines else f"No row on this board mentions “{query}”."

    async def kept(handle: str):
        try:
            ev = await bus.event(handle)
        except Exception as e:  # noqa: BLE001
            return None, f"The page could not be read: {type(e).__name__}: {e}"
        if not ev or ev.get("type") != "output":
            return None, f"No kept output {handle} on this page; a handle is what a cut names, such as out-3f9a2c1b7e04."
        return ev, None

    async def more(args: dict):
        handle = one_arg(args, "handle")
        ev, why = await kept(handle)
        if ev is None:
            return why
        at = args.get("from", 0)
        try:
            at = int(at)
        except (TypeError, ValueError):
            raise ValueError("from must be a character position, as the cut names it") from None
        return window(ev.get("text") or "", at, ev.get("kind") or "other", handle)

    async def grep_(args: dict):
        handle, pattern = one_arg(args, "handle"), one_arg(args, "pattern")
        ev, why = await kept(handle)
        return why if ev is None else grep(ev.get("text") or "", pattern, handle)

    async def proof(args: dict):
        row, _, _, why = await find(args)
        if row is None:
            return why
        cert = (row.get("record") or {}).get("certificate")
        marks = row.get("marks") or []
        if not cert or not ("proved" in marks or "refuted" in marks):
            return f"{row.get('ref')} has no proof the kernel accepted ({' + '.join(marks) or 'open'})."
        solution = (cert.get("solution") or "").strip()
        if not solution:
            return f"{row.get('ref')}'s certificate does not carry its proof."
        what = "its negation" if "refuted" in marks else "the signed statement"
        return Out(f"The proof of {what} of {row.get('ref')} that the kernel accepted:\n```lean\n{solution}\n```", "proof")

    async def keep(ev: dict) -> None:
        await bus.append(ev)

    ref_param = params(("ref",), ref="A row's identifier, such as c3; p1/d2 for a row of page 1.")
    return page_list(get, search, more, grep_, proof, keep, ref_param) + paper_tools(bus, keep=keep) + source_tools(bus, keep=keep)


def paper_tools(bus, *, keep=None) -> list[Tool]:
    """`paper.search {query, paper?}` and `paper.get {paper, at}` over the papers attached to the page,
    through the server, which keeps their index; offered only when the page has
    papers, counted in a pool of their own (`paper_calls`), so reading a paper never uses up the calls for reading rows.
    `paper.look {paper, at}`: the page's image, rendered in the job's sandbox as the vision reader's is (corpus/parse.render),
    for what a text reading loses (a figure is read as its caption); offered when the page has a paper with page images
    and the job has a sandbox, and kept from a model that reads text only (`run_with_tools`)."""
    from agents.context import page_papers, page_render
    if not page_papers() or not hasattr(bus, "session"):
        return []
    render = page_render()
    base = f"{bus.http}/api/pages/{bus.board}/{bus.page}/papers"

    async def asked(path: str, query: dict) -> tuple[int, dict]:
        try:
            async with bus.session.get(base + path, params=query) as r:
                return r.status, await r.json()
        except Exception as e:  # noqa: BLE001
            return 0, {"error": f"the page's papers could not be read: {type(e).__name__}: {e}"}

    async def search(args: dict):
        query = one_arg(args, "query")
        q = {"q": query, "k": "8", **({"paper": str(args["paper"]).strip()} if str(args.get("paper") or "").strip() else {})}
        status, d = await asked("/search", q)
        if status != 200:
            return d.get("error") or f"The papers could not be searched ({status})."
        hits = d.get("hits") or []
        if not hits:
            return f"No paragraph of the page's papers mentions “{query}”."
        lines = [f"{h['ref']}, p. {h['page']}" + (f", {h['label']}" if h.get("label") else "") + (" (as read)" if h.get("source") == "reading" else "")
                 + f": {' '.join(h['text'].split())}" for h in hits]
        return Out("\n\n".join(lines), "search")

    async def get(args: dict):
        paper, at = one_arg(args, "paper"), one_arg(args, "at")
        status, d = await asked(f"/{paper}/at", {"at": at})
        if status != 200:
            return d.get("error") or f"{paper} could not be read ({status})."
        head = f"{d.get('ref')}, {d.get('at')} (p. {d.get('page')}" + (", as read from the page's image" if d.get("source") == "reading" else "") + "):"
        return Out(head + "\n" + d.get("text", ""), "paper")

    async def look(args: dict):
        paper, at = one_arg(args, "paper"), one_arg(args, "at")
        found = next((p for p in page_papers() if p.get("ref") == paper or p.get("id") == paper), None)
        if found is None:
            return f"There is no paper {paper} on this page."
        fmt = found.get("format")
        if fmt not in LOOKABLE:
            return f"{paper} is a {fmt} file, which has no page images; read it with paper.get."
        status, d = await asked(f"/{paper}/at", {"at": at})
        if status != 200:
            return d.get("error") or f"{paper} could not be read ({status})."
        n = int(d.get("page") or 1)
        try:
            async with bus.session.get(f"{base}/{paper}/file") as r:
                if r.status != 200:
                    return f"{paper}'s file could not be fetched ({r.status})."
                data = await r.read()
        except Exception as e:  # noqa: BLE001
            return f"{paper}'s file could not be fetched: {type(e).__name__}: {e}"
        from corpus import parse as cparse
        images, _, why = await cparse.render(render, fmt, data, n, n)
        if why or n not in images:
            return f"p. {n} of {paper} could not be rendered: {why or 'no image came back'}."
        return Out(f"{d.get('ref') or paper}, p. {n}: the page's image is in the next message, as the paper shows it "
                   "(paper.get gives the text as read, which keeps a figure's caption only).", "paper", image=images[n])

    tools = [Tool("paper.search", search, pool="paper", kind="search", keep=keep,
                 description="Paragraphs of the papers attached to this page that mention the words.",
                 parameters=params(("query",), query="Words to look for.", paper="Optional: one paper, such as r1.")),
            Tool("paper.get", get, pool="paper", kind="paper", keep=keep,
                 description="A part of a paper attached to this page, in full: a result by its label (Lemma 4.1), a section (§2) or a page (p. 7).",
                 parameters=params(("paper", "at"), paper="The paper, such as r1.", at="Lemma 4.1, §2, or p. 7."))]
    if render is not None and any(p.get("format") in LOOKABLE for p in page_papers()):
        tools.append(Tool("paper.look", look, pool="paper", kind="paper", keep=keep,
                          description="The image of a page of a paper attached to this page (a photograph's only page is p. 1): "
                                      "what the page shows, figures, maps, diagrams and tables included, where the text reading "
                                      "has only a caption or [illegible].",
                          parameters=params(("paper", "at"), paper="The paper, such as r1.", at="p. 7, or the result or section whose page it is.")))
    return tools


SOURCE_GET_LINES = 400           # lines of a file source.get gives from `at`; a call names the line to read on from


def source_tools(bus, *, keep=None) -> list[Tool]:
    """`source.list {source, under?}`, `source.get {source, path, at?}` and `source.grep {source, text, under?}` over the
    page's sources (R-289), through the server, which keeps their files; offered only when the page has a ready source,
    counted in a pool of their own (`source_calls`). A source is data: nothing here runs it."""
    from agents.context import page_sources
    if not page_sources() or not hasattr(bus, "session"):
        return []
    base = f"{bus.http}/api/pages/{bus.board}/{bus.page}/sources"

    async def asked(path: str, query: dict) -> tuple[int, dict]:
        try:
            async with bus.session.get(base + path, params=query) as r:
                return r.status, await r.json()
        except Exception as e:  # noqa: BLE001
            return 0, {"error": f"the page's sources could not be read: {type(e).__name__}: {e}"}

    async def listed(args: dict):
        src, under = one_arg(args, "source"), str(args.get("under") or "").strip()
        status, d = await asked(f"/{src}/files", {"under": under} if under else {})
        if status != 200:
            return d.get("error") or f"{src} could not be listed ({status})."
        s = d.get("source") or {}
        files = d.get("files") or []
        head = (f"{s.get('ref') or src}: {s.get('url')}" + (f" at commit {s['commit']}" if s.get("commit") else "")
                + f", {len(files)} file{'s' if len(files) != 1 else ''}" + (f" under {under}" if under else "")
                + (f"; licence files: {', '.join(d['licences'])}" if d.get("licences") else ""))
        left = d.get("leftOut") or []
        tail = ("\nLeft out when unpacked (links and special files are never kept): " + ", ".join(f"{x['path']} ({x['why']})" for x in left[:20])) if left else ""
        return Out(head + "\n" + "\n".join(f"{f['path']}  {f['bytes']} bytes" for f in files) + tail, "search")

    async def get(args: dict):
        src, path = one_arg(args, "source"), one_arg(args, "path")
        status, d = await asked(f"/{src}/file", {"path": path})
        if status != 200:
            return d.get("error") or f"{src} {path} could not be read ({status})."
        if d.get("text") is None:
            return f"{src} {path}: {d.get('bytes')} bytes, {d.get('why')}."
        lines = d["text"].split("\n")
        try:
            at = max(1, int(str(args.get("at") or 1).strip()))
        except ValueError:
            at = 1
        part = lines[at - 1:at - 1 + SOURCE_GET_LINES]
        more = (f"\n[lines {at}–{at + len(part) - 1} of {len(lines)}; source.get with at={at + len(part)} reads on]"
                if at > 1 or at - 1 + len(part) < len(lines) else "")
        return Out(f"{src} {path}:\n" + "\n".join(part) + more, "paper")

    async def grep(args: dict):
        src, text, under = one_arg(args, "source"), one_arg(args, "text"), str(args.get("under") or "").strip()
        status, d = await asked(f"/{src}/grep", {"text": text, **({"under": under} if under else {})})
        if status != 200:
            return d.get("error") or f"{src} could not be searched ({status})."
        if not d.get("lines"):
            return f"No line of {src}'s text files contains “{text}”."
        n, shown = d.get("matches") or 0, d["lines"]
        return Out("\n".join(shown) + (f"\n[{n - len(shown)} more matches; narrow it with under or a longer text]" if n > len(shown) else ""), "search")

    src_doc = "The source, such as s1."
    return [Tool("source.list", listed, pool="source", kind="search", keep=keep,
                 description="The files of a source fetched for this page (a repository, a directory or one file), with their sizes and licence files.",
                 parameters=params(("source",), source=src_doc, under="Optional: only the files under this directory.")),
            Tool("source.get", get, pool="source", kind="paper", keep=keep,
                 description=f"A text file of a source, {SOURCE_GET_LINES} lines from line `at` (1 if not given).",
                 parameters=params(("source", "path"), source=src_doc, path="The file's path as source.list gives it.",
                                   at="Optional: the line to start at.")),
            Tool("source.grep", grep, pool="source", kind="search", keep=keep,
                 description="The lines of a source's text files that contain the text (plain text, any case), as path:line: text.",
                 parameters=params(("source", "text"), source=src_doc, text="The text to look for.",
                                   under="Optional: only the files under this directory, or one file."))]


async def at_work(args: dict) -> str:
    """The register of work as it stands (race-conditions W2): the job's first prompt gives it as it stood at the start."""
    from agents.context import at_work_lines
    return "\n".join(at_work_lines()) or "Nothing else is running on this page."


def page_list(get, search, more, grep_, proof, keep, ref_param) -> list[Tool]:
    return [Tool("page.get", get, counted=False, kind="row", keep=keep, description="A row's full record: its Lean statement and read-back, "
                 "its evidence, the steps of an answer, the cited passages, the notes on it, what its proof relies on.", parameters=ref_param),
            Tool("page.search", search, counted=False, kind="search", keep=keep, description="The rows on every page of this board that mention the words.",
                 parameters=params(("query",), query="Words to look for.")),
            Tool("more", more, counted=False, kind="view", keep=keep, description="More of an output that was cut: from the character "
                 "position the cut names.", parameters=params(("handle",), handle="The handle the cut names, such as out-3f9a2c1b7e04.",
                                                               **{"from": "The character position to read from, as the cut names it."})),
            Tool("grep", grep_, counted=False, kind="view", keep=keep, description="The lines of an output that was cut that match a pattern "
                 "(a regular expression or plain words), with the lines around them.",
                 parameters=params(("handle", "pattern"), handle="The handle the cut names.", pattern="What to look for.")),
            Tool("page.proof", proof, counted=False, kind="proof", keep=keep, description="The proof the kernel accepted for a proved or "
                 "refuted row, in Lean.", parameters=ref_param),
            Tool("page.at_work", at_work, counted=False, kind="view", keep=keep, description="What is running on this page right now: each "
                 "job with its row, its agent, its verb and how long it has run.", parameters=params(()))]
