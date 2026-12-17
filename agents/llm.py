"""The agents' language model, reached through the metering proxy (R-27: one configurable
OpenAI-compatible endpoint per agent; the proxy is the only process holding the upstream key).

Every call sends OpenRouter's `reasoning` field explicitly (the model is a reasoning model and
max_tokens counts its thinking). Usage and cost from each reply go to the
driver's ledger; a 423 from the proxy (all agent work held, R-108) is waited out, never failed.
"""

from __future__ import annotations

import asyncio
import collections
import base64
import hashlib
import json
import os
import time
import zlib
from pathlib import Path

import aiohttp

from agents import reasoning as reasoning_log
from agents.faults import fault
from agents.ledger import Ledger, cache_tokens
from agents.prompts import tool_form
from agents import responses_api as rapi
from agents.serving import LOOP_REPEATS
from server import providers as provider_list

ROOT = Path(__file__).resolve().parent.parent

# OpenRouter's catalogue says per model whether its reasoning can be turned off (`reasoning.mandatory`) and which efforts
# it takes; the agents' short turns ask for no reasoning, which such a model refuses with HTTP 400 (GPT-6 Astra
# chosen from the gear: every lasso after it would end in "no claim written"). Fetched once per
# process through the proxy, by model id; a 400 that says so is remembered here too, for a model the catalogue lacks.
EFFORT_ORDER = ("minimal", "low", "medium", "high", "xhigh", "max")
_CAPS: dict[str, dict] = {}
# The model's own limits, from the catalogue: the most it may write in one reply, and its price per output
# token. A call may write what the money left allows, up to that most; no fixed token number (DeepSeek's own advice is an
# effort and no cap). Without the catalogue, UNKNOWN_MAX_OUT, said in the log.
_LIMITS: dict[str, dict] = {}
UNKNOWN_MAX_OUT = 32768
MIN_OUT = 512
_TOOLS: dict = {}                       # model id -> whether it takes tools (the catalogue's supported_parameters, or a refusal)
_UPSTREAM: dict[str, dict] = {}         # model id -> {upstream, kind, controlled}: the upstream the proxy sends it to (its catalogue's `stevin`)
_RESPONSES: dict[str, bool] = {}        # model id -> False once its providers refused the Responses API (asked over Chat Completions)
_CAPS_LOADED: set[str] = set()          # the catalogue URLs already asked, answered or not
# Models that hide their reasoning: while they think the stream carries
# only keep-alives (GPT-6 Astra: 49.5 s of a 3 106-token think), then a short summary, the reasoning itself encrypted.
# Learned from a reply's encrypted reasoning, and seeded from [models] hidden_reasoning so that a driver's first call is
# covered. Not from usage far above the text: a host that drops DeepSeek's reasoning text would be taken for hiding, and
# its keep-alives for life, and a stalled call would run for minutes uncut.
_HIDDEN: dict[str, bool] = {}


def seed_hidden(models) -> None:
    """The models config names as hiding their reasoning ([models] hidden_reasoning in config/endpoints.toml)."""
    for m in models or []:
        _HIDDEN[str(m)] = True


def hidden_reasoning(model: str) -> bool:
    return bool(_HIDDEN.get(model))
# The proxy's hold report (R-108), per proxy, read at most every HOLD_POLL_S: how much a call may spend
# before today's limit or the hold, and whether all agent work is held now.
HOLD_POLL_S = 3.0
IDLE_S = 120.0                           # seconds without a byte of the reply before a call is given up
_HOLD: dict[str, tuple[float, dict | None]] = {}


def consent_refused(text: str) -> None:
    """The proxy's 403 for want of consent, typed (proxy/broker.py): the page's notice is written from it (R-107)."""
    try:
        said = json.loads(text).get("error")
    except (ValueError, AttributeError):
        return
    if isinstance(said, dict) and said.get("type") == "consent":
        from server import consent
        consent.refused(str(said.get("component")))


def upstream_message(text: str) -> str:
    """The reason in an error reply: OpenRouter's `error.message`, and, when that only says the provider refused
    ("Provider returned error"), the provider's own reason from `error.metadata` (its name and its raw reply, whose
    own `error.message` when it is JSON), else the body cut short."""
    try:
        d = json.loads(text)
        e = d.get("error") if isinstance(d, dict) else None
        m = e.get("message") if isinstance(e, dict) else None
        if isinstance(m, str) and m.strip():
            meta = e.get("metadata") if isinstance(e.get("metadata"), dict) else {}
            raw, who = meta.get("raw"), meta.get("provider_name")
            if isinstance(raw, str) and raw.strip():
                try:
                    r = json.loads(raw)
                    inner = (r.get("error") or {}).get("message") if isinstance(r, dict) and isinstance(r.get("error"), dict) else None
                    raw = inner if isinstance(inner, str) and inner.strip() else raw
                except ValueError:
                    pass
                return f"{m.strip()[:200]} ({who or 'the provider'}: {raw.strip()[:400]})"
            return m.strip()[:300]
    except ValueError:
        pass
    return text[:300]


def served(model: str, provider: str | None) -> str:
    """The end of a call's log line: which model answered and, when the stream said, which provider served it."""
    return f" · {model}" + (f" via {provider}" if provider else "")


def lowest_effort(caps: dict | None) -> str:
    efforts = [e for e in EFFORT_ORDER if e in ((caps or {}).get("supported_efforts") or [])]
    return efforts[0] if efforts else "low"


def reasoning_for(requested: dict, caps: dict | None) -> dict:
    """What to send: the request, unless it turns reasoning off on a model that cannot (then its lowest effort), or asks
    for an effort the model does not offer (then the nearest it does, the lower of two: DeepSeek offers low, high and
    max, and the gear may ask for medium)."""
    if requested == {"enabled": False} and (caps or {}).get("mandatory"):
        return {"effort": lowest_effort(caps)}
    offered = [e for e in EFFORT_ORDER if e in ((caps or {}).get("supported_efforts") or [])]
    want = requested.get("effort") if isinstance(requested, dict) else None
    if want and offered and want not in offered and want in EFFORT_ORDER:
        i = EFFORT_ORDER.index(want)
        best = min(abs(EFFORT_ORDER.index(e) - i) for e in offered)
        near = [e for e in offered if abs(EFFORT_ORDER.index(e) - i) == best]
        pick = near[0]                  # the lower of two: a level up can think for 100 000 tokens and minutes
        return {**requested, "effort": pick}
    return requested


def estimate_cost(model: str, tokens_in: int, tokens_out: int) -> float | None:
    """What a call cost at the catalogue's prices, for a reply that reports tokens and no cost (some
    providers report cost 0), and for the live count while a reply is written. At the list
    price, with no term for a prompt cache: an overestimate for a call whose prefix was read from a cache, so a cut call is
    never charged less than it may have cost."""
    lim = _LIMITS.get(model) or {}
    if not (lim.get("in_price") or lim.get("out_price")):
        return None
    return tokens_in * (lim.get("in_price") or 0.0) + tokens_out * (lim.get("out_price") or 0.0)


def out_limit(model: str, usd_left: float | None) -> tuple[int, str]:
    """How many tokens a call may write, and why: the model's own most, or less where the money left buys less."""
    lim = _LIMITS.get(model) or {}
    most = int(lim.get("max_out") or UNKNOWN_MAX_OUT)
    price = lim.get("out_price")
    if price and usd_left is not None:
        afford = max(MIN_OUT, int(max(0.0, usd_left) / price))
        if afford < most:
            return afford, f"the ${max(0.0, usd_left):.2f} left buys {afford} tokens"
    return most, "the model's own most" if lim.get("max_out") else "the catalogue did not say; a default"


# Prompt caching: wherever the model's catalogue prices say a cache read is
# cheaper than the prompt, every call carries a `session_id`, so that OpenRouter keeps a conversation with the provider whose
# cache is warm from its first call; where a cache write costs more than the prompt (an explicit cache), a call that is not a
# one-off also asks for it with a top-level `cache_control`. Nothing here names a model, a provider or a family.
EXPENSIVE_OUT_PRICE = 1e-6          # $ per output token: $1 per million or more is an expensive model


def may_edit(llm) -> bool:
    """Whether a model is offered edit tools (`str_replace`, `apply_patch`; R-212): always one whose output costs $1 per
    million tokens or more, or whose price the catalogue does not say; a cheaper one only with the gear's "Allow cheap
    models (< $1 / M out tokens) to edit" (`server/config.cheap_edits`, off by default): cheap models refuse many edit
    turns and close fewer searches with edits than with whole files. Without edits the whole text is asked for."""
    model = llm if isinstance(llm, str) else getattr(llm, "model", None)
    out = (_LIMITS.get(model) or {}).get("out_price") if model else None
    if out is None or float(out) >= EXPENSIVE_OUT_PRICE:
        return True
    from server.config import cheap_edits
    return cheap_edits()


EDIT_TOOLS = ("lean.edit", "plan.edit", "file.edit")


def expensive(model: str) -> bool:
    """A model whose output costs $1 per million tokens or more in the catalogue: never cut for slowness, always cached."""
    return float((_LIMITS.get(model) or {}).get("out_price") or 0.0) >= EXPENSIVE_OUT_PRICE


def priced(model: str) -> bool:
    """Does the catalogue give the model's output price? Without one, the model might be an expensive one, so it is not cut
    for slowness unless its endpoint sets `slow_tokens_per_s` itself."""
    return (_LIMITS.get(model) or {}).get("out_price") is not None


def session_key(model: str, msgs: list[dict]) -> str:
    """A conversation's id, derived from the model and its first two messages (the system prompt and the first user
    message), the key OpenRouter itself uses without one: a continuation and a fork (`messages + [...]`) keep it with no
    plumbing; conversations of one agent with different openings do not share it, so parallel ones are not pinned to one
    provider. A change of the system message mid-conversation (a lesson kept, the runaway note) loses the cache anyway, and
    the new key sticks from its next call. A hash: nothing of the page is in it."""
    h = hashlib.sha256(model.encode())
    for m in msgs[:2]:
        h.update(b"\0" + json.dumps(m.get("content"), sort_keys=True, ensure_ascii=False).encode())
    return h.hexdigest()[:32]


def cache_fields(model: str, msgs: list[dict], cache: bool) -> dict:
    """What a request carries for a prompt cache, from the model's catalogue prices: {} without a cheaper cache read;
    `session_id` with one; `cache_control` too when a write costs extra and the call is not a one-off (`cache`)."""
    lim = _LIMITS.get(model) or {}
    prompt, read, write = lim.get("in_price"), lim.get("cache_read"), lim.get("cache_write")
    if not (prompt and read is not None and read < prompt):
        return {}
    out: dict = {"session_id": session_key(model, msgs)}
    if cache and write is not None and write > prompt:
        out["cache_control"] = {"type": "ephemeral"}
    return out


def cache_note(usage: dict) -> str:
    """The call's prompt-cache reads and writes at the end of its log line, empty when there were none."""
    read, written = cache_tokens(usage)
    return f" · cached {read}, written {written}" if read or written else ""


def app_token(cfg_proxy: dict) -> str:
    p = Path(os.path.expanduser(cfg_proxy.get("app_token_file", "proxy/.app-token")))
    p = p if p.is_absolute() else ROOT / p
    return p.read_text().strip() if p.exists() else ""


# A stream far slower than calls usually are is cut and asked again: a reply can come at 8 tokens a second for half an
# hour, where the 5th percentile of calls that write 1 000 tokens or more is about 100 tokens a second. Once the reply
# has begun, its output over the last SLOW_WINDOW_S seconds is measured; below SLOW_TOKENS_PER_S the call is cut,
# charged at an estimate, and asked again with the provider that served it left out, so that OpenRouter routes it
# elsewhere. An endpoint may set its own `slow_tokens_per_s` and `slow_window_s`.
SLOW_TOKENS_PER_S = 100.0
SLOW_WINDOW_S = 60.0
SLOW_RETRIES = 2
STOPPED_KEEP_TOKENS = 2000               # a stopped call's reasoning is kept from this many tokens (estimated from its text)
# A call that failed before its stream named a provider is named by OpenRouter's record of the generation, asked by
# the id in the reply's headers. The record of a call cut before any data appeared between 7 and 17 s after the cut;
# it is asked after each of these waits, in seconds, until it names the provider.
WHO_SERVED_WAITS = (6.0, 4.0, 4.0, 4.0, 4.0)


# A reasoning is looked at for a loop every LOOK_EVERY characters of it, until the answer begins.
LOOK_EVERY = 4000
# A model that loops LOOPS_STOP times within LOOPS_WINDOW_S with no other provider to hold a trial before is not asked
# again for the rest of that time: each further call would spend money on the same loop.
LOOPS_STOP, LOOPS_WINDOW_S = 3, 1800.0
_LOOPS: dict[str, list[float]] = {}      # model -> when it looped with no other provider to ask (this process)


class Looping(Exception):
    """A reasoning in which one passage recurs LOOP_REPEATS times, seen while it streams: `rep` is
    agents.reasoning.repeats' count of it, `provider` who served it, `tokens` about how much was reasoned."""

    def __init__(self, rep: dict, provider: str | None, tokens: int):
        super().__init__(f"one passage {rep.get('count')} times")
        self.rep, self.provider, self.tokens = rep, provider, tokens


class SlowStream(Exception):
    """A reply that came slower than SLOW_TOKENS_PER_S over SLOW_WINDOW_S; `provider` is who served it, if the stream said."""

    def __init__(self, rate: float, provider: str | None):
        super().__init__(f"{rate:.1f} tokens a second")
        self.rate, self.provider = rate, provider


class LLM:
    native_tools = True                                  # takes `tools` (agents/tools.run_with_tools passes them)

    def __init__(self, agent_cfg: dict, proxy_cfg: dict, ledger: Ledger, *, name: str = "agent", log=None):
        self.url = agent_cfg["url"].rstrip("/") + "/chat/completions"
        self.responses_url = agent_cfg["url"].rstrip("/") + "/responses"
        # which API the endpoint speaks: "chat", "responses", or "auto": the
        # Responses API for an OpenAI model on an endpoint not on the author's machines (OpenRouter through the proxy), where
        # its maker's own tools are offered (apply_patch); Chat Completions for everything else (R-27: every local server)
        self.api = str(agent_cfg.get("api") or "auto")
        self.model = agent_cfg["model"]
        self.machine = agent_cfg.get("machine") or agent_cfg["url"]          # where its calls go, for the told record (invariant 6)
        self.controlled = agent_cfg.get("controlled") is True
        # `vision = false`: the endpoint's model reads text only; no call to it
        # carries an image, and the callers that need one say so on the page instead (sees_images)
        self.vision = agent_cfg.get("vision") is not False
        # `reasoning_off_body`: what this endpoint's model needs in the request to think no more, sent with every turn
        # that asks reasoning off (the prover's compile turns above all). OpenRouter's `reasoning` field means nothing
        # to a vLLM server; DeepSeek's own chat template takes `chat_template_kwargs = {thinking = false}` (without it,
        # a prover turn there thinks thousands of tokens where it would write under a hundred)
        self.reasoning_off_body = dict(agent_cfg.get("reasoning_off_body") or {})
        self.reasoning_default = agent_cfg.get("reasoning") or {"enabled": False}
        self.token = app_token(proxy_cfg)
        self.ledger = ledger
        self.name = name
        self.log = log or (lambda *a: None)
        # a call is cut only when its reply goes silent this long (R-50): every call streams, and a long reply that is
        # still coming is never cut; `timeout_s` is read as `idle_s`.
        self.idle_s = float(agent_cfg.get("idle_s") or agent_cfg.get("timeout_s") or IDLE_S)
        self.timeout = aiohttp.ClientTimeout(total=None, sock_read=self.idle_s)
        # no token cap of our own: a call writes what the money left allows, up to the model's own most
        # OpenRouter serves one model from providers of very different speed (35 to 390 tokens a second for the same
        # model); `provider = { sort = "throughput" }` in the agent's table is passed through as its routing preference.
        self.provider = agent_cfg.get("provider")
        # An endpoint on a machine the author controls is never cut for slowness unless its table says otherwise: the
        # cut exists to have OpenRouter route the call to a faster provider, and with one server there is none, so a cut
        # only throws the reply away and asks the same server again. A stream that falls silent is still ended after
        # `idle_s`.
        explicit = agent_cfg.get("slow_tokens_per_s")
        self.slow_explicit = explicit is not None
        self.slow_rate = float(explicit) if explicit is not None else (0.0 if self.controlled else SLOW_TOKENS_PER_S)
        self.slow_window = float(agent_cfg.get("slow_window_s", SLOW_WINDOW_S))
        # the proxy's hold report, where the endpoint is the proxy's (…/<application>/v1): GET …/<application>/hold
        self.hold_url = agent_cfg["url"].rstrip("/")[:-3] + "/hold" if agent_cfg["url"].rstrip("/").endswith("/v1") else None
        # what to ask for when a reply came back all thinking: off for the short structured turns; an agent whose answers
        # need the reasoning (the Genius) names a lower effort instead
        self.retry_reasoning = agent_cfg.get("retry_reasoning") or {"enabled": False}
        self.catalogue_url = agent_cfg["url"].rstrip("/") + "/models"
        self.generation_url = agent_cfg["url"].rstrip("/") + "/generation"

    def on_openrouter(self) -> bool:
        """Whether this model's calls are routed by OpenRouter among providers, so that a failed call can be asked of
        another one."""
        return not self.controlled and (_UPSTREAM.get(self.model) or {}).get("kind", "openrouter") == "openrouter"

    def _learn(self, provider: str | None, kind: str, why: str | None, tag: str = "") -> None:
        """Tell the list what this provider did with a call of `kind` (server/providers.py): `why` it failed, or None
        when it answered. Never raises: the call goes on whatever the list's file does."""
        if not provider or not self.on_openrouter():
            return
        try:
            if why is None:
                provider_list.served(self.model, provider, kind)
            elif provider_list.failed(self.model, provider, kind, why, where=f"{self.name} {tag}".strip()):
                self.log(f"{self.name} {tag}: {provider} is left out of {self.model}'s calls with "
                         f"{'an image' if kind == 'image' else 'text'} from now on: {why}, again")
        except OSError as e:
            self.log(f"{self.name} {tag}: the providers' list could not be written: {e}")

    async def _who_served(self, generation: str | None) -> str | None:
        """The provider of a call whose stream never said, from OpenRouter's record of the generation; None when the
        reply carried no id or the record does not come. Never raises."""
        if not generation:
            return None
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
                for wait in WHO_SERVED_WAITS:
                    await asyncio.sleep(wait)
                    async with s.get(self.generation_url, params={"id": generation},
                                     headers={"Authorization": f"Bearer {self.token}"}) as r:
                        if r.status != 200:
                            continue
                        who = ((await r.json(content_type=None)).get("data") or {}).get("provider_name")
                        if who:
                            return str(who)
        except (aiohttp.ClientError, TimeoutError, ValueError, AttributeError):
            pass
        return None

    def responses(self, model: str | None = None) -> bool:
        """Whether a call of this model goes to the Responses API."""
        model = model or self.model
        if self.api == "chat" or _RESPONSES.get(model) is False:
            return False
        # OpenRouter's Responses API with its tools; another upstream is asked over Chat Completions (proxy/upstreams.py)
        on_openrouter = (_UPSTREAM.get(model) or {}).get("kind", "openrouter") == "openrouter"
        return self.api == "responses" or (self.api == "auto" and not self.controlled and on_openrouter and model.startswith("openai/"))

    def slow_floor(self) -> float:
        """The speed under which a stream is cut and asked again elsewhere: none on an upstream other than OpenRouter,
        which has no other provider to route it to, unless the endpoint's table sets one."""
        if not self.slow_explicit and (_UPSTREAM.get(self.model) or {}).get("kind", "openrouter") != "openrouter":
            return 0.0
        return self.slow_rate

    async def _read_stream(self, r, msgs: list[dict], on_tokens, live: dict | None = None, events: "rapi.Events | None" = None) -> str:
        """A streamed reply (server-sent events) read to its end, counting as it comes; returns it as one reply's JSON
        text. `live` is this call's own record while it streams, read when it is cut or stopped: "served_by", "partial"
        (tokens in and out so far) and "reasoning" (the text so far). It is the call's, not the client's, which every
        role shares across its jobs: else a stopped call would report the size and the provider of whichever call began
        last."""
        live = {} if live is None else live
        finish = None
        content, reasoning, usage, model = [], [], {}, self.model
        calls: dict[int, dict] = {}                      # native tool calls, put together from their pieces by index
        details: dict = {}                               # reasoning_details, handed back with a tool call (OpenRouter)
        annotations: list = []                           # a web search's url_citation annotations
        tin = max(1, len(json.dumps(msgs, ensure_ascii=False)) // 4)          # until the usage says
        last, last_data, grown = 0.0, time.monotonic(), 0  # the last tick; the last line that added to the reply; its size then
        served_by, first_at, seen, chars = None, None, collections.deque(), 0      # who serves it, when its reply began, (time, chars), chars so far
        answering = False                                # the answer (content or a tool call) has begun
        thought, looked = 0, 0                           # characters reasoned, and how many of them were looked at for a loop

        def thinking_hidden() -> bool:
            # a model that hides its reasoning, still thinking (R-50): GPT-6 Astra sends keep-alives throughout, an
            # encrypted piece about every 10 s and summary text in bursts with gaps of 20 s or more between them, until
            # its answer begins; all of that is the reply going on, and no rate is measured
            return not answering and hidden_reasoning(self.model)
        live.update(served_by=None,                      # who serves this call, for the lines of a cut or a stop
                    partial=lambda: (tin, (sum(len(c) for c in content) + sum(len(c) for c in reasoning)) // 4),
                    reasoning=lambda: "".join(reasoning))
        note = {"note": live["note"]} if live.get("note") else {}        # why this call is a second asking, on its row

        def counts(final: bool = False) -> dict:
            tout_answer = (sum(len(c) for c in content) + sum(len(c["arguments"]) for c in calls.values())) // 4
            tout_think = sum(len(c) for c in reasoning) // 4
            if final and usage:
                t_in, t_out = int(usage.get("prompt_tokens") or tin), int(usage.get("completion_tokens") or 0)
                t_think = int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
                return {"in": t_in, "thinking": t_think, "answer": max(0, t_out - t_think),
                        "usd": float(usage.get("cost") or 0) or estimate_cost(model, t_in, t_out), "final": True, **note}
            return {"in": tin, "thinking": tout_think, "answer": tout_answer, "usd": estimate_cost(model, tin, tout_answer + tout_think), **note}
        async for raw in r.content:
            line = raw.decode("utf-8", "replace").strip()
            now = time.monotonic()
            chunk = None
            if line.startswith("data:"):
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    chunk = json.loads(payload)
                except ValueError:
                    pass
                if events is not None and isinstance(chunk, dict):
                    chunk = events.chunk(chunk)          # a Responses event as the chunk it stands for (agents/responses_api.py)
                    if chunk is not None and chunk.get("_progress"):
                        chars += chunk.pop("_progress")
                        answering = True
            if chunk is None and line.startswith(":") and thinking_hidden():
                last_data = now                          # real silence is still sock_read's
            if chunk is None and now - last_data >= self.idle_s:
                # a keep-alive comment (": OPENROUTER PROCESSING") is a byte but not the reply: it resets aiohttp's
                # sock_read, so silence is measured here from the last line of the reply (else a call on keep-alives is
                # cut by neither this nor the slow check, which runs only on data lines)
                raise TimeoutError(f"nothing of the reply came for {self.idle_s:g} s")
            if chunk is not None:
                model = chunk.get("model") or model
                served_by = chunk.get("provider") or served_by
                live["served_by"] = served_by
                if chunk.get("usage"):
                    usage = chunk["usage"]
                for ch in chunk.get("choices") or []:
                    if ch.get("finish_reason"):
                        finish = ch["finish_reason"]
                    d = ch.get("delta") or {}
                    if d.get("content"):
                        content.append(d["content"])
                        chars += len(d["content"])
                        answering = True
                    if d.get("reasoning") or d.get("reasoning_content"):
                        reasoning.append(d.get("reasoning") or d.get("reasoning_content"))
                        thought += len(reasoning[-1])
                        if not answering and thought - looked >= LOOK_EVERY:
                            # the one sign of a loop that no healthy reasoning shows: the call is cut here, not when
                            # the model's most is written
                            looked = thought
                            seen_twice = reasoning_log.repeats("".join(reasoning))
                            if seen_twice.get("count", 0) >= LOOP_REPEATS:
                                raise Looping(seen_twice, served_by, thought // 4)
                        chars += len(reasoning[-1])
                    annotations.extend(a for a in d.get("annotations") or [] if isinstance(a, dict))
                    for tc in d.get("tool_calls") or []:
                        c = calls.setdefault(int(tc.get("index") or 0), {"id": "", "name": "", "arguments": ""})
                        c["id"] = tc.get("id") or c["id"]
                        f = tc.get("function") or {}
                        c["name"] += f.get("name") or ""
                        c["arguments"] += f.get("arguments") or ""
                        chars += len(f.get("arguments") or "")
                        answering = answering or bool(f.get("arguments") or f.get("name"))
                    for rd in d.get("reasoning_details") or []:
                        if isinstance(rd, dict) and rd.get("type") == "reasoning.encrypted":
                            self._learn_hidden("its stream carries the reasoning encrypted")
                            if not answering:
                                last_data = now          # a piece of hidden thinking is the reply going on
                        if isinstance(rd, dict):
                            k = (rd.get("type"), rd.get("index", 0))
                            cur = details.setdefault(k, {kk: vv for kk, vv in rd.items() if kk not in ("text", "summary", "data")})
                            for kk in ("text", "summary", "data"):
                                if isinstance(rd.get(kk), str):
                                    cur[kk] = cur.get(kk, "") + rd[kk]
                            if not (d.get("reasoning") or d.get("reasoning_content")):       # reasoning sent only here: it counts
                                chars += len(rd.get("text") or rd.get("summary") or "")
                # only a line that adds to the reply is the reply (a stream can send megabytes of data lines with
                # nothing in them; each would reset the silence, and with no text the slow check would never begin)
                if chars > grown or usage or finish:
                    last_data, grown = now, chars
                elif now - last_data >= self.idle_s:
                    raise TimeoutError(f"nothing of the reply came for {self.idle_s:g} s")
            if chars and first_at is None and not thinking_hidden():
                first_at = now                           # a hidden model's rate is measured from its answer on
            if first_at is not None and self.slow_floor() > 0 and not thinking_hidden() and not (live or {}).get("patient"):
                seen.append((now, chars))
                while len(seen) > 1 and seen[1][0] <= now - self.slow_window:
                    seen.popleft()
                if now - first_at >= self.slow_window and seen[0][0] <= now - self.slow_window + 1.0:
                    rate = (chars - seen[0][1]) / 4 / max(0.001, now - seen[0][0])
                    if rate < self.slow_floor():
                        raise SlowStream(rate, served_by)
            if now - last >= 0.5:
                last = now
                try:
                    await on_tokens(counts())
                except Exception:  # noqa: BLE001  (a lost tick is nothing)
                    pass
        try:
            await on_tokens(counts(final=True))
        except Exception:  # noqa: BLE001
            pass
        message = {"content": "".join(content)}
        if reasoning:                                    # kept for the call's own use (agents/reasoning.py), never sent back
            message["reasoning_text"] = "".join(reasoning)
        if calls:
            message["tool_calls"] = [{"id": c["id"] or f"call_{i}", "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
                                     for i, c in sorted(calls.items())]
        if details:
            message["reasoning_details"] = list(details.values())
        if annotations:
            message["annotations"] = annotations
        return json.dumps({"choices": [{"message": message, "finish_reason": finish}], "usage": usage, "model": model,
                           **({"provider": served_by} if served_by else {})})

    def _learn_hidden(self, why: str) -> None:
        """Remember that this model hides its reasoning; said once per model."""
        if not hidden_reasoning(self.model):
            _HIDDEN[self.model] = True
            self.log(f"{self.name}: {self.model} hides its reasoning ({why}); keep-alives and encrypted pieces count as life until its answer begins")

    def _keep_stopped(self, text: str, *, tag: str, provider: str | None, reasoning: dict | None, temperature: float) -> None:
        """A call stopped while it reasoned keeps what it had reasoned, from STOPPED_KEEP_TOKENS on: a stop is
        what the mathematician does to a call that went on too long, and without its reasoning whether it had run away
        cannot be read. Never raises: the stop goes on."""
        tokens = len(text or "") // 4
        if tokens < STOPPED_KEEP_TOKENS:
            return
        try:
            path, rep = reasoning_log.keep(text, name=self.name, tag=tag, model=self.model, tokens=tokens, answered=False,
                                           provider=provider, reasoning=reasoning, temperature=temperature, finish="stopped")
            self.log(f"{self.name} {tag}: the stopped call's reasoning kept in {path}"
                     + (f"; it repeats {rep['count']}× from token {rep['fromToken']}: {rep['passage'][:100]}" if rep else ""))
        except Exception as e:  # noqa: BLE001
            self.log(f"{self.name} {tag}: the stopped call's reasoning could not be kept: {e}")

    async def caps(self) -> dict | None:
        """This model's reasoning as the catalogue states it ({mandatory, supported_efforts, …}), or None."""
        if self.catalogue_url not in _CAPS_LOADED:
            _CAPS_LOADED.add(self.catalogue_url)
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
                    async with s.get(self.catalogue_url, headers={"Authorization": f"Bearer {self.token}"}) as r:
                        data = await r.json(content_type=None) if r.status == 200 else {}
                for m in (data or {}).get("data") or []:
                    if isinstance(m, dict) and isinstance(m.get("stevin"), dict):
                        _UPSTREAM.setdefault(m.get("id"), m["stevin"])
                    if isinstance(m, dict) and isinstance(m.get("reasoning"), dict):
                        _CAPS.setdefault(m.get("id"), m["reasoning"])
                    if isinstance(m, dict) and isinstance(m.get("supported_parameters"), list):
                        _TOOLS.setdefault(m.get("id"), "tools" in m["supported_parameters"])
                    if isinstance(m, dict) and m.get("id"):
                        top = m.get("top_provider") or {}
                        def per_token(k):
                            try:
                                return float((m.get("pricing") or {}).get(k) or 0) or None
                            except (TypeError, ValueError):
                                return None
                        def price_of(k):            # 0 is a price here (a free read), unlike per_token's None
                            try:
                                v = (m.get("pricing") or {}).get(k)
                                return float(v) if v not in (None, "") else None
                            except (TypeError, ValueError):
                                return None
                        _LIMITS.setdefault(m["id"], {"max_out": top.get("max_completion_tokens") or m.get("context_length"),
                                                     "out_price": per_token("completion"), "in_price": per_token("prompt"),
                                                     "cache_read": price_of("input_cache_read"),
                                                     "cache_write": price_of("input_cache_write")})
            except Exception as e:  # noqa: BLE001  (without the catalogue the 400 below still teaches it)
                self.log(f"{self.name}: the model catalogue did not answer ({type(e).__name__}); reasoning as configured")
        return _CAPS.get(self.model)

    async def hold_report(self, fresh: bool = False) -> dict | None:
        """The proxy's hold report (None when this endpoint is not the proxy's, or it does not answer)."""
        if not self.hold_url:
            return None
        at, rep = _HOLD.get(self.hold_url, (0.0, None))
        if fresh or time.monotonic() - at >= HOLD_POLL_S:
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as s:
                    async with s.get(self.hold_url, headers={"Authorization": f"Bearer {self.token}"}) as r:
                        rep = await r.json(content_type=None) if r.status == 200 else None
            except Exception:  # noqa: BLE001
                rep = None
            _HOLD[self.hold_url] = (time.monotonic(), rep)
        return rep

    async def money_left(self) -> float | None:
        """What a call may spend: the smaller of what is left today and what is left before the hold; None when unknown."""
        rep = await self.hold_report()
        left = [x for x in ((rep or {}).get("left_today"), (rep or {}).get("left_before_hold")) if isinstance(x, (int, float))]
        return min(left) if left else None

    async def wait_out_hold(self, tag: str) -> None:
        """All agent work is held (a 423): wait, asking the proxy every few seconds, until the mathematician answers.
        Nothing is charged meanwhile; a cancel reaches this job as a stop does (the task is cancelled)."""
        self.log(f"{self.name} {tag}: on hold; waiting for the mathematician to continue or cancel")
        while True:
            await asyncio.sleep(HOLD_POLL_S)
            rep = await self.hold_report(fresh=True)
            if rep is not None and not rep.get("held"):
                self.log(f"{self.name} {tag}: the hold is lifted; going on")
                return

    async def chat(self, messages: list[dict], *, reasoning: dict | None = None,
                   temperature: float = 0.2, image_png: bytes | None = None, tag: str = "", _retry: bool = False,
                   usd_left: float | None = None, on_tokens=None, tools: list[dict] | None = None,
                   image_mime: str = "image/png", _slow: int = 0, _avoid: tuple = (), _patient: bool = False,
                   plugins: list[dict] | None = None, cache: bool = True, _elsewhere: int = 0, _note: str = "",
                   _trial: tuple = (), _first: str | None = None, _looped: int = 0) -> dict:
        """Returns {content, usage, cost, seconds, model, provider}. Failures return content=None with error; a hold is
        waited out. A call that goes silent, breaks or comes back empty on OpenRouter is asked once more with the provider
        that served it left out (`elsewhere` below), and its failure names that provider. A call whose reasoning loops
        is cut, and the same call is asked of the most trusted provider: the trial (`on_loop` below;
        doc/spec/6-runtime/providers.md). `_trial`: this asking is a trial, (the provider arrested, why); `_first`: the
        provider to ask first; `_looped`: how often this call has looped already.
        No call has a token limit of its own (R-109): every call may write what `usd_left` (the job's money left, else
        the session's) buys, up to the model's own most; a short turn asks for a brief reply in its prompt. `on_tokens`:
        the reply is streamed and the
        callback is given, about twice a second, {"in", "thinking", "answer", "usd"} as counted so far (estimates until the
        end, the usage then); cancelling the task closes the stream, which stops the model. `tools`: the provider's own tool
        calling (OpenAI's form); the reply's `tool_calls` come back as [{id, name, arguments}], arguments the JSON
        text the model wrote, with `message`, the assistant message to send back. A model or provider without tool calling
        is asked without them, and the caller falls back to the text protocol (agents/tools.py). `plugins`: OpenRouter's
        plugins, the web search's ([{"id": "web", "max_results": 5}]); the pages it found come back as
        `citations` [{url, title, content}]. The proxy refuses it without the consent to web search (proxy/broker.asks_web).
        `cache`: False for a one-off, a call whose prefix no other call sends again; it is then not written to a cache that
        costs extra to write (`cache_fields`)."""
        if image_png is not None and not self.vision:   # never sent: the endpoint refuses it (a vLLM text model: HTTP 400)
            return {"content": None, "error": NO_VISION, "seconds": 0.0, "usage": None, "cost": 0.0}
        recent = [t for t in _LOOPS.get(self.model, []) if time.monotonic() - t <= LOOPS_WINDOW_S]
        if len(recent) >= LOOPS_STOP and not _retry:
            # asked again, it would loop again and be paid for again: the job ends here, with what to do about it
            said = (f"{self.model} keeps looping ({len(recent)} times in {LOOPS_WINDOW_S / 60:.0f} minutes) and there is no other "
                    "provider to ask: choose a different model (the toolbar's model buttons)")
            fault(f"{self.name} {tag} ({self.model})", said, cls="service")
            return {"content": None, "error": said, "seconds": 0.0, "usage": None, "cost": 0.0, "stop": "model loops"}
        if not _retry:
            report_unreadable(messages, tag, self.name)
        caps = await self.caps()                         # loads the catalogue's limits too
        if usd_left is None:                             # what is left today, or before the hold (R-108)
            usd_left = await self.money_left()
        cap, why_cap = out_limit(self.model, usd_left)
        max_tokens = cap                                 # the money's limit, never one of the call's own (R-109)
        msgs = [dict(m) for m in messages]
        if image_png is not None and msgs and msgs[-1]["role"] == "user":
            text = msgs[-1]["content"]
            msgs[-1]["content"] = [
                {"type": "image_url", "image_url": {"url": f"data:{image_mime};base64," + base64.b64encode(image_png).decode()}},
                {"type": "text", "text": text}]
        asked = reasoning if reasoning is not None else self.reasoning_default
        sent = reasoning_for(asked, caps)
        if sent != asked and not _retry:
            self.log(f"{self.name} {tag}: {self.model} does not offer {asked}; asking for effort {sent.get('effort')}")
        body = {"model": self.model, "messages": msgs, "max_tokens": max_tokens, "temperature": temperature, "reasoning": sent}
        if self.reasoning_off_body and isinstance(sent, dict) and sent.get("enabled") is False:
            body.update(self.reasoning_off_body)
        if tools and _TOOLS.get(self.model, True):
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if plugins:
            body["plugins"] = plugins
        # the prompt's tools in the form that fits this call: the tools themselves are given, or calls are typed as text
        for m in msgs:
            if isinstance(m.get("content"), str):
                m["content"] = tool_form(m["content"], "tools" in body, may_edit(self))
        if self.provider:
            body["provider"] = dict(self.provider)
        # The providers this model's calls of this kind leave out (server/providers.py), read at every call: a scan
        # takes effect with no restart. Not on a patient asking, which is asked of all of them, and never when they
        # would leave none of the model's allowed hosts.
        kind = "image" if image_png is not None else "text"
        listed = provider_list.ignored(self.model, kind) if self.on_openrouter() and not _patient else []
        only = {_slug(h) for h in (self.provider or {}).get("only") or []}
        if only and only <= {_slug(x) for x in listed}:
            listed = []
        left_out = sorted(set(body.get("provider", {}).get("ignore", [])) | set(listed) | set(_avoid))
        if left_out:
            body["provider"] = {**body.get("provider", {}), "ignore": left_out}
        # The providers that passed the scan without a failure are asked first, the others staying as fallbacks
        # (`provider.order`). The order turns with the conversation, so that one provider does not take every call and
        # a conversation stays with the provider that holds its cache.
        gone = {_slug(x) for x in left_out}
        first = [p for p in (provider_list.preferred(self.model, kind) if self.on_openrouter() and not _patient else [])
                 if _slug(p) not in gone and (not only or _slug(p) in only)]
        if _first and _slug(_first) not in gone:
            # a trial is held before one provider: it is asked first, whatever the conversation's turn
            body["provider"] = {**body.get("provider", {}), "order": [_slug(_first)] + [p for p in first if _slug(p) != _slug(_first)]}
        elif first and "order" not in body.get("provider", {}):
            turn = int(session_key(self.model, msgs), 16) % len(first)
            body["provider"] = {**body.get("provider", {}), "order": first[turn:] + first[:turn]}
        # the call as it is asked, kept if a provider is convicted on it: its probe is this call again
        asked_as = {"messages": msgs, **({"tools": body["tools"]} if body.get("tools") else {}), "reasoning": sent, "temperature": temperature}
        if _avoid:                                       # the providers that served this call too slowly, or not at all
            # an earlier turn's encrypted reasoning is readable only by the provider that wrote it: asked without that provider,
            # OpenRouter refuses the whole call (HTTP 400); its summary stays
            strip_encrypted(msgs)
        body.update(cache_fields(self.model, msgs, cache))
        body["stream"] = True                            # every call streams: it is cut only when it goes silent
        body["stream_options"] = {"include_usage": True}
        via_responses = self.responses()
        url = self.url
        if via_responses:                                # translated at the edge (agents/responses_api.py)
            body, url = rapi.to_responses(body), self.responses_url
        if on_tokens is None:
            async def on_tokens(_counts):
                return None
        headers = {"Authorization": f"Bearer {self.token}", "content-type": "application/json"}
        t0 = time.monotonic()

        def again(msgs_again: list[dict] | None = None, **over) -> "asyncio.Future[dict]":
            """This call asked again, as it was asked but for what `over` names: every asking after the first goes
            through here, so that none loses a part of the call (its tools, its plugins)."""
            kw = {"reasoning": reasoning, "temperature": temperature, "image_png": image_png,
                  "image_mime": image_mime, "tag": tag, "_retry": _retry, "usd_left": usd_left, "on_tokens": on_tokens,
                  "tools": tools, "plugins": plugins, "cache": cache, "_slow": _slow, "_avoid": _avoid, "_patient": _patient,
                  "_elsewhere": _elsewhere, "_note": _note, "_trial": _trial, "_first": _first, "_looped": _looped, **over}
            return self.chat(messages if msgs_again is None else msgs_again, **kw)

        def all_left_out(avoid: list[str]) -> bool:
            """Would leaving these out, with the listed ones, leave none of the model's allowed hosts? Never all of them."""
            return bool(only) and only <= {_slug(a) for a in [*avoid, *listed]}

        async def elsewhere(what: str, who: str | None, spent: float = 0.0, files: tuple = ()) -> dict:
            """The call asked once more with the provider that failed it left out, so that OpenRouter routes it to
            another: `what` failed ("no answer for 120 s"), `who` served it (None when nothing named it: the call is
            then asked again wherever it is routed). The failed asking's wait and money are in what is returned."""
            waited = time.monotonic() - t0
            self._learn(who, kind, what, tag)
            avoid = list(_avoid) + ([who] if who else [])
            note = f"{what} from {who or 'the provider'}; asked elsewhere"
            if all_left_out(avoid):
                self.log(f"{self.name} {tag}: {what}{served(self.model, who)} after {waited:.0f} s; every allowed host of "
                         f"{self.model} has failed this call, so asked again with all of them")
                r = await again(_avoid=(), _patient=True, _elsewhere=_elsewhere + 1, _note=note)
            else:
                self.log(f"{self.name} {tag}: {what}{served(self.model, who)} after {waited:.0f} s; asked again"
                         + (f" without {', '.join(avoid)}" if avoid else " (nothing named the provider, so wherever it is routed)"))
                r = await again(_avoid=tuple(avoid), _elsewhere=_elsewhere + 1, _note=note)
            out = {**r, "cost": (r.get("cost") or 0.0) + spent, "seconds": round((r.get("seconds") or 0.0) + waited, 2)}
            if files or r.get("reasoning_files"):
                out["reasoning_files"] = [*files, *(r.get("reasoning_files") or [])]
            if r.get("content") is None and r.get("error"):
                out["error"] = f"{r['error']}; asked twice, the first time {what}" + (f" from {who}" if who else "")
            return out
        timeout = self.timeout                           # no wall over the call: only silence ends it (and a stop)
        # An expensive model is never cut for slowness: a cut throws away output already paid for and, asked elsewhere, the
        # conversation's cache. Nor is a model of unknown price, unless its endpoint sets its own floor. A silent stream is
        # still cut (idle_s), and a stop still stops it.
        async def told_and_asked_again(note: str, spent: float, waited: float, files: list) -> dict:
            """The remedy for a call that only reasoned: asked once more, told how long the failed attempt reasoned and
            the shape of its loop, never its words, with reasoning off or at the endpoint's lower effort. It is no trial: the call is changed."""
            off = (reasoning or self.reasoning_default) == {"enabled": False}
            second = await again(reasoning_log.with_note(messages, note), reasoning={"enabled": False} if off else self.retry_reasoning,
                                 _retry=True, _trial=(), _first=None)
            kept_files = [f for f in (*files, *(second.get("reasoning_files") or [])) if f]
            return {**second, "cost": (second.get("cost") or 0.0) + spent, "seconds": round((second.get("seconds") or 0.0) + waited, 2),
                    "runaway_note": note, **({"reasoning_files": kept_files} if kept_files else {})}

        async def on_loop(loop: Looping, spent: float, files: list) -> dict:
            """A reasoning that looped, cut. The provider that served it is arrested: it does not get the call again.
            The same call, unchanged, is asked of the most trusted provider. If that one answers, the arrested one is
            convicted (where the answer comes back, below). If that one loops too, the call is the cause: the arrested
            one is released, both lose a little trust, and the call is asked again with the remedy. With no other
            provider to ask there is no trial: the remedy, and the model's loops are counted."""
            who, waited = loop.provider, time.monotonic() - t0
            why = f"its reasoning looped: one passage {loop.rep.get('count')} times from token {loop.rep.get('fromToken')}"
            note = reasoning_log.note_text(loop.tokens, loop.rep)

            async def alone() -> dict:
                """No trial can be held: the loop is counted against the model, and the call is asked again, told."""
                _LOOPS.setdefault(self.model, []).append(time.monotonic())
                self.log(f"{self.name} {tag}: {self.model} looped{served(self.model, who)} ({why}) and there is no other provider to "
                         f"ask the same call of; asked again, told (loop {len(_LOOPS[self.model])} of {LOOPS_STOP} before it is no longer asked)")
                return await told_and_asked_again(note, spent, waited, files)
            if _retry:                                   # told, and it looped again: nothing more to try
                said = f"looped again after it was told: {why[len('its reasoning looped: '):]}" + (f", at {who}" if who else "")
                fault(f"{self.name} {tag} ({self.model})", said, cls="service")
                return {"content": None, "error": said, "usage": None, "cost": spent, "seconds": round(waited, 2), "provider": who,
                        **({"reasoning_files": files} if files else {})}
            if _trial:                                   # the trial was lost too: the call is the cause
                self.log(f"{self.name} {tag}: {who or 'the provider of the trial'} looped on the same call as {_trial[0]}: the call is "
                         f"the cause; {_trial[0]} is released, both lose a little trust, and the call is asked again, told")
                try:
                    provider_list.released(self.model, _trial[0], kind, who, why)
                except OSError as e:
                    self.log(f"{self.name} {tag}: the providers' list could not be written: {e}")
                return await told_and_asked_again(note, spent, waited, files)
            if who and self.on_openrouter() and not _looped and not _patient and not all_left_out([*_avoid, who]):
                before = provider_list.best_ranked(self.model, kind, but=(who, *_avoid))
                self.log(f"{self.name} {tag}: {who} is arrested ({why}); the same call is asked of "
                         f"{before or 'another provider (none is trusted yet)'}")
                r = await again(_avoid=(*_avoid, who), _trial=(who, why), _first=before, _looped=_looped + 1,
                                _note=f"{who} looped; the same call is asked of {before or 'another provider'}")
                if r.get("no_trial"):
                    return await alone()
                out = {**r, "cost": (r.get("cost") or 0.0) + spent, "seconds": round((r.get("seconds") or 0.0) + waited, 2)}
                if files or r.get("reasoning_files"):
                    out["reasoning_files"] = [*files, *(r.get("reasoning_files") or [])]
                return out
            return await alone()

        live: dict = {"served_by": None, "generation": None, "note": _note, "partial": lambda: (0, 0), "reasoning": lambda: "",
                      "patient": _patient or expensive(self.model) or (not self.slow_explicit and not priced(self.model))}
        try:
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.post(url, json=body, headers=headers) as r:
                    live["generation"] = r.headers.get("X-Generation-Id")
                    if r.status == 200 and "json" not in (r.headers.get("Content-Type") or ""):     # the stream (a plain reply is read whole)
                        try:
                            text = await self._read_stream(r, msgs, on_tokens, live, rapi.Events() if via_responses else None)
                        except Looping as loop:
                            tin, tout = live["partial"]()
                            est = estimate_cost(self.model, tin, tout) or 0.0
                            self.ledger.charge({"prompt_tokens": tin, "completion_tokens": tout, "cost": est, "cost_estimated": True},
                                               tag, time.monotonic() - t0, model=self.model, provider=loop.provider, bad=True)
                            files = []
                            try:
                                path, _rep = reasoning_log.keep(live["reasoning"](), name=self.name, tag=tag, model=self.model, tokens=loop.tokens,
                                                                answered=False, provider=loop.provider, reasoning=sent,
                                                                temperature=temperature, finish="cut: looping")
                                files = [path]
                            except OSError as e:
                                self.log(f"{self.name} {tag}: the reasoning could not be kept: {e}")
                            self.log(f"{self.name} {tag}: the reasoning loops{served(self.model, loop.provider)}: one passage "
                                     f"{loop.rep.get('count')} times from token {loop.rep.get('fromToken')}; cut after about {tout} tokens, "
                                     f"${est:.4f}" + (f"; kept in {files[0]}" if files else ""))
                            return await on_loop(loop, est, files)
                        except SlowStream as slow:
                            tin, tout = live["partial"]()
                            est = estimate_cost(self.model, tin, tout) or 0.0
                            self.ledger.charge({"prompt_tokens": tin, "completion_tokens": tout, "cost": est, "cost_estimated": True},
                                               tag, time.monotonic() - t0, model=self.model, provider=slow.provider, bad=True)
                            if _slow >= SLOW_RETRIES:
                                fault(f"{self.name} {tag} ({self.model})", f"the reply came at {slow.rate:.1f} tokens a second "
                                      f"{_slow + 1} times; cut after {time.monotonic() - t0:.0f} s", cls="service")
                                return {"content": None, "error": f"too slow: {slow.rate:.1f} tokens a second, {_slow + 1} times",
                                        "seconds": round(time.monotonic() - t0, 2), "usage": None, "cost": est, "provider": slow.provider}
                            avoid = list(_avoid) + ([slow.provider] if slow.provider else [])
                            if all_left_out(avoid):
                                # the model's every allowed host would be left out: never all of them
                                self.log(f"{self.name} {tag}: the reply came at {slow.rate:.1f} tokens a second{served(self.model, slow.provider)}; "
                                         f"every allowed host of {self.model} has been slow, so asked again with all of them, waiting however slow")
                                return await again(_slow=_slow + 1, _avoid=(), _patient=True)
                            self.log(f"{self.name} {tag}: the reply came at {slow.rate:.1f} tokens a second for "
                                     f"{self.slow_window:.0f} s (under {self.slow_rate:.0f}){served(self.model, slow.provider)}; cut after about {tout} tokens, "
                                     f"${est:.4f}, and asked again" + (f" without {', '.join(avoid)}" if avoid else ""))
                            return await again(_slow=_slow + 1, _avoid=tuple(avoid))
                        except asyncio.CancelledError:
                            # stopped while it was written: what was written is charged at an estimate, never free; stopped
                            # before anything came back, nothing is charged, as the model service and the proxy charge
                            # nothing for it (R-109)
                            tin, tout = live["partial"]()
                            est = (estimate_cost(self.model, tin, tout) or 0.0) if tout else 0.0
                            self.ledger.charge({"prompt_tokens": tin if tout else 0, "completion_tokens": tout, "cost": est,
                                                "cost_estimated": True}, tag, time.monotonic() - t0)
                            self.log(f"{self.name} {tag}: stopped after about {tout} tokens out, {time.monotonic() - t0:.0f} s; "
                                     + (f"charged ${est:.4f} at the catalogue's prices" if tout else "nothing came back, so nothing charged")
                                     + served(self.model, live["served_by"]))
                            self._keep_stopped(live["reasoning"](), tag=tag, provider=live["served_by"], reasoning=sent, temperature=temperature)
                            raise
                    else:
                        text = await r.text()
                    secs = time.monotonic() - t0
                    held = r.status == 423
                    if held:
                        pass
                    elif via_responses and r.status in (400, 404, 405, 501) and self.api != "responses":
                        # the model's providers do not take the Responses API: remember, and ask over Chat Completions
                        self.ledger.failed(tag, secs)
                        _RESPONSES[self.model] = False
                        self.log(f"{self.name} {tag}: {self.model} refused the Responses API ({upstream_message(text)}); Chat Completions")
                        return await again()
                    elif r.status in (400, 404) and body.get("tools") and "tool" in text.lower() and not _TOOLS.get(f"{self.model}:asked"):
                        # no provider of this model takes tools: remember, and ask again without them (the text protocol)
                        self.ledger.failed(tag, secs)
                        _TOOLS[self.model] = False
                        _TOOLS[f"{self.model}:asked"] = True
                        self.log(f"{self.name} {tag}: {self.model} takes no tools here ({upstream_message(text)}); the text protocol")
                        return await again()
                    elif left_out and r.status in (400, 404) and "providers have been ignored" in text.lower():
                        # every provider left out: OpenRouter refuses rather than routes ("All providers have been
                        # ignored"). Never all of them: asked again with every provider, the slow check off for this
                        # call
                        self.ledger.failed(tag, secs)
                        if _trial:
                            # the arrest left nobody to hold the trial before: the model has no other provider. The
                            # call is not asked unchanged of the provider that just looped on it; on_loop takes it up
                            return {"no_trial": True, "cost": 0.0, "seconds": round(secs, 2)}
                        self.log(f"{self.name} {tag}: without {', '.join(left_out)} no provider of {self.model} is left; "
                                 "asked again with all of them, waiting however slow")
                        # a trial with nobody to hold it before is none: whoever answers now convicts nobody
                        return await again(_avoid=(), _patient=True, _trial=(), _first=None)
                    elif r.status == 400 and "reasoning is mandatory" in text.lower() and not _retry:
                        # the catalogue did not say so (or was not reached): remember, and ask once more at the lowest effort
                        self.ledger.failed(tag, secs)
                        _CAPS.setdefault(self.model, {}).update(mandatory=True)
                        self.log(f"{self.name} {tag}: {self.model} refuses reasoning off; asking again at effort {lowest_effort(_CAPS[self.model])}")
                        return await again(_retry=True)
                    if held:
                        data = None
                    elif r.status != 200:
                        self.ledger.failed(tag, secs)
                        if r.status == 403:
                            consent_refused(text)
                        fault(f"{self.name} {tag} ({self.model})", f"HTTP {r.status} after {secs:.1f} s: {upstream_message(text)}", cls="service")
                        return {"content": None, "error": f"HTTP {r.status}: {upstream_message(text)}", "seconds": round(secs, 2), "usage": None, "cost": 0.0}
                    else:
                        data = json.loads(text)
        except (aiohttp.ClientError, TimeoutError, json.JSONDecodeError, rapi.UpstreamError) as e:
            secs = time.monotonic() - t0
            # a silence is said as one, whatever aiohttp calls it (asyncio.TimeoutError carries no message at all)
            silent = isinstance(e, (TimeoutError, aiohttp.ServerTimeoutError))
            why = (f"nothing came for {self.idle_s:g} s" if silent else str(e).strip()) or f"nothing came for {self.idle_s:.0f} s"
            # who failed it: the stream's own word, else OpenRouter's record of the generation (a stream that sent no
            # data names nobody)
            who = live["served_by"] or (await self._who_served(live["generation"]) if self.on_openrouter() else None)
            self.ledger.failed(tag, secs, model=self.model, provider=who)   # a timeout is the longest wait there is; it belongs in the numbers
            # the proxy itself not reached is no provider's failure: asking again reaches nothing either
            if not _elsewhere and self.on_openrouter() and not isinstance(e, aiohttp.ClientConnectorError):
                return await elsewhere(f"no answer for {self.idle_s:g} s" if silent else f"a broken reply ({type(e).__name__}: {why})", who)
            said = f"{type(e).__name__}: {why}" + (f" from {who}" if who else "")
            fault(f"{self.name} {tag} ({self.model})", said, cls="service")
            return {"content": None, "error": said, "seconds": round(secs, 2), "usage": None, "cost": 0.0, "provider": who}
        if held:                                         # all agent work is held: wait for the answer, then ask again
            _HOLD.pop(self.hold_url or "", None)
            await self.wait_out_hold(tag)
            return await again(usd_left=None)
        usage = data.get("usage") or {}
        if not float(usage.get("cost") or 0) and (usage.get("completion_tokens") or usage.get("prompt_tokens")):
            est = estimate_cost(self.model, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
            if est:                         # a reply without its cost is charged at the catalogue's prices, said so
                usage = {**usage, "cost": est, "cost_estimated": True}
                self.log(f"{self.name} {tag}: the reply gave no cost; charged ${est:.4f} at the catalogue's prices")
        used, provider = str(data.get("model") or self.model), data.get("provider")
        cost = self.ledger.charge(usage, tag, secs, model=self.model, provider=provider)
        message = (data.get("choices") or [{}])[0].get("message") or {}
        content = message.get("content")
        calls = [{"id": c.get("id") or f"call_{i}", "name": (c.get("function") or {}).get("name") or "",
                  "arguments": (c.get("function") or {}).get("arguments") or ""} for i, c in enumerate(message.get("tool_calls") or [])]
        reasoning_tokens = int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0)
        # the model as the reply names it (the gear may choose another per page) and who served it, at the end of the line
        # so that the counts before them parse as before
        finish = (data.get("choices") or [{}])[0].get("finish_reason")
        # a reply that stopped at the money's limit says so: it is the only limit a reply can reach (R-109)
        self.log(f"{self.name} {tag}: {usage.get('prompt_tokens', 0)} in, {usage.get('completion_tokens', 0)} out "
                 f"({reasoning_tokens} reasoning), ${cost:.4f}, {secs:.1f} s{served(used, provider)}{cache_note(usage)}"
                 + (f", stopped at the limit of {max_tokens} tokens ({why_cap})" if finish == "length" else ""))
        rtext = message.pop("reasoning_text", None) or (message.get("reasoning") if isinstance(message.get("reasoning"), str) else "") or ""
        # The model sometimes spends the whole cap thinking, whatever the effort asked (even at low effort). Ask once
        # more rather than lose the turn.
        #
        # This holds also where the endpoint asks for no reasoning at all: the empty reply proves the model ignored the
        # request, and skipping the retry would lose the turn (a breakdown left pending for good). The retry has the
        # same room, all the money's limit allows: there is no smaller limit of the call's own to raise (R-109).
        answered = bool((content or "").strip()) or bool(calls)
        out_tokens = int(usage.get("completion_tokens", 0) or 0)
        # HTTP 200 with nothing in it, no thought and no answer: the provider's failure, not the model's thinking. It is
        # asked elsewhere as it was asked, and told nothing: there was no attempt to tell it about. Where there is no other
        # provider it is a reply that only thought, below.
        empty = self.on_openrouter() and not answered and not rtext.strip() and not reasoning_tokens and out_tokens <= 2
        if empty:
            provider = provider or await self._who_served(live["generation"])       # a reply with no line in it names nobody
            self.ledger.provider_failed(self.model, provider)
            if not _elsewhere:
                return await elsewhere("an empty reply", provider, spent=cost)
            said = "an empty reply" + (f" from {provider}" if provider else "")
            fault(f"{self.name} {tag} ({self.model})", f"{said}: HTTP 200 with nothing in it", cls="service")
            return {"content": None, "error": said, "usage": usage, "cost": cost, "seconds": round(secs, 2),
                    "model": data.get("model", self.model), "provider": provider}
        thinking_only = not answered and reasoning_tokens >= max(1, out_tokens) - 2
        kept: dict = {}
        if reasoning_tokens >= reasoning_log.KEEP_TOKENS or (thinking_only and reasoning_tokens >= 2000):
            # the reasoning of a long or a failed call is kept, with its repeats counted (agents/reasoning.py)
            try:
                path, rep = reasoning_log.keep(rtext, name=self.name, tag=tag, model=used, tokens=reasoning_tokens,
                                               answered=not thinking_only, provider=provider, reasoning=sent,
                                               temperature=temperature, finish=finish)
                kept = {"reasoning_file": path, "repeats": rep}
                self.log(f"{self.name} {tag}: reasoning kept in {path}"
                         + (f"; it repeats {rep['count']}× from token {rep['fromToken']}: {rep['passage'][:100]}" if rep else ""))
            except OSError as e:
                self.log(f"{self.name} {tag}: the reasoning could not be kept: {e}")
        # May this call be moved off the provider that served it? Not a patient call's, and never off the last allowed
        # host. A model's price does not keep it: a failed reply costs more than the conversation's cache.
        movable = bool(provider) and self.on_openrouter() and not _elsewhere and not _patient and not all_left_out([*_avoid, provider])
        if thinking_only:
            self.ledger.provider_failed(self.model, provider)
        if rtext and provider and self.on_openrouter():
            # soft evidence: this reply's reasoning beside others' on the same task (server/providers.observed). It
            # moves the provider's trust a little; only a loop cut on the stream arrests it
            try:
                provider_list.observed(self.model, provider, kind, tag, repeats=int(((kept.get("repeats") or reasoning_log.repeats(rtext)) or {}).get("count") or 0),
                                       ratio=len(zlib.compress(rtext.encode(), 6)) / len(rtext.encode()) if len(rtext) >= 8000 else None,
                                       tokens=reasoning_tokens or len(rtext) // 4)
            except OSError as e:
                self.log(f"{self.name} {tag}: the providers' list could not be written: {e}")
        if thinking_only and not _retry and movable and finish == "stop":
            # the reply ended in the middle of its thought, as if finished: the provider cut it. Asked elsewhere as it
            # was asked, and told nothing: the attempt did not go wrong, it was ended
            return await elsewhere("a reply ended mid-thought", provider, spent=cost,
                                   files=tuple(f for f in [kept.get("reasoning_file")] if f))
        if thinking_only and not _retry:
            # the retry is told that the failed attempt went nowhere and the shape of its loop, never its words: a
            # quoted loop primes the retry to repeat it
            note = reasoning_log.note_text(reasoning_tokens, kept.get("repeats") or {})
            self.log(f"{self.name} {tag}: reply was all reasoning ({reasoning_tokens} of {max_tokens} tokens); asked again, told: {note[:200]}")
            second = await told_and_asked_again(note, cost, secs, [f for f in [kept.get("reasoning_file")] if f])
            if second.get("content") is None and str(second.get("error") or "").startswith("all reasoning"):
                second = {**second, "error": f"all reasoning, twice: {reasoning_tokens} and then {second['error'][len('all reasoning: '):]}"}
            return second
        if thinking_only:
            # the retry thought through its whole cap too: say so, instead of an empty reply that reads as "no answer" with no
            # reason
            if _retry:                      # the first time is asked again by the caller above; twice is the chain failing
                fault(f"{self.name} {tag} ({self.model})", f"all reasoning: {reasoning_tokens} of {max_tokens} tokens, no answer written", cls="service")
            return {"content": None, "error": f"all reasoning: {reasoning_tokens} of {max_tokens} tokens ({why_cap}), no answer written",
                    "usage": usage, "cost": cost, "seconds": round(secs, 2), "model": data.get("model", self.model),
                    "provider": provider, **({"reasoning_files": [kept["reasoning_file"]]} if kept.get("reasoning_file") else {})}
        if not thinking_only:
            self._learn(provider, kind, None, tag)
            if _trial and provider and _slug(provider) != _slug(_trial[0]):
                # the trial is won: the same call, unchanged, answered by another provider. The arrested one is left
                # out until it passes a probe, which is this call again
                self.log(f"{self.name} {tag}: {provider} answered the call {_trial[0]} looped on: {_trial[0]} is left out of "
                         f"{self.model}'s calls with {'an image' if kind == 'image' else 'text'} until it passes a probe")
                try:
                    provider_list.convict(self.model, _trial[0], kind, _trial[1], before=provider, prompt=asked_as,
                                          where=f"{self.name} {tag}".strip())
                except OSError as e:
                    self.log(f"{self.name} {tag}: the providers' list could not be written: {e}")
        out = {"content": content, "usage": usage, "cost": cost, "seconds": round(secs, 2), "model": data.get("model", self.model),
               "provider": provider, **({"reasoning_files": [kept["reasoning_file"]]} if kept.get("reasoning_file") else {}),
               # "length": the reply stopped at its token limit, not at its end (a read-back cut mid-formula)
               **({"finish": finish} if finish else {})}
        if url_citations(message.get("annotations")):
            out["citations"] = url_citations(message.get("annotations"))
        if calls:
            out["tool_calls"] = calls
            out["message"] = {"role": "assistant", "content": content or None, "tool_calls": [
                {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}} for c in calls],
                **({"reasoning_details": message["reasoning_details"]} if message.get("reasoning_details") else {})}
        return out


def url_citations(annotations: object) -> list[dict]:
    """A web search's pages, from the reply's annotations: [{url, title, content}], https only, each URL once."""
    out, seen = [], set()
    for a in annotations if isinstance(annotations, list) else []:
        c = a.get("url_citation") if isinstance(a, dict) and a.get("type") == "url_citation" else None
        url = c.get("url") if isinstance(c, dict) else None
        if isinstance(url, str) and url.startswith("https://") and url not in seen and len(url) <= 2000:
            seen.add(url)
            out.append({"url": url, "title": " ".join(str(c.get("title") or "").split()),
                        "content": " ".join(str(c.get("content") or "").split())})        # whole
    return out


def strip_encrypted(msgs: list[dict]) -> None:
    """Drop the encrypted pieces of every assistant message's `reasoning_details`, in place, keeping its summary and text."""
    for m in msgs:
        rd = m.get("reasoning_details")
        if not rd:
            continue
        kept = [d for d in rd if not (isinstance(d, dict) and d.get("type") in ("reasoning.encrypted", rapi.ITEM))]
        if kept:
            m["reasoning_details"] = kept
        else:
            m.pop("reasoning_details")


def _slug(provider: str) -> str:
    """A provider as OpenRouter's routing names it: "Atlas Cloud" and "atlas-cloud" are one host."""
    return "-".join(str(provider).lower().split())


NO_VISION = "this installation's model reads text only, and this needs an image"


def sees_images(llm) -> bool:
    """Whether the model behind this client reads images: False only for an endpoint that says `vision = false`.
    A wrapper (agents/papers.Counting) or a test's stand-in without the attribute counts as seeing."""
    return getattr(llm, "vision", True) is not False


def report_unreadable(messages: list[dict], tag: str, who: str) -> list[str]:
    """A cut the call cannot read past (R-111) goes to the central log as `cut-unreadable`, with the call's tag: the
    call goes on; a new site shows up the day it is first used."""
    from agents.views import unreadable_cuts
    from server import stevinlog
    bad = unreadable_cuts(messages)
    if bad:
        stevinlog.write(f"cut-unreadable {who} {tag}: {len(bad)} marker(s) the call cannot read past: " + " | ".join(bad[:3]),
                    level="warning")
    return bad


# ---- a run's model calls recorded, and served back (doc/plan/fast-simple-proofs.md, step 3) ----
# A replay times what the workspace does around the models without spending a token: each reply comes back after the
# wait a host at the given latency and output speed would take for its tokens.

REPLY_KEYS = ("content", "tool_calls", "message", "error", "citations", "stop", "reasoning")


class Recording:
    """A model client whose every call is appended whole to a JSONL file: the role, the tag, the request (messages, tool
    names, reasoning), the reply, its tokens, cost and seconds. Everything else is the client's."""

    def __init__(self, llm, path: Path, role: str):
        self.llm, self.path, self.role = llm, Path(path), role
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def __getattr__(self, name):
        return getattr(self.llm, name)

    async def chat(self, messages, **kw):
        t0 = time.time()
        r = await self.llm.chat(messages, **kw)
        row = {"role": self.role, "tag": kw.get("tag", ""), "t0": round(t0, 3), "model": r.get("model") or getattr(self.llm, "model", None),
               "seconds": r.get("seconds"), "usage": r.get("usage"), "cost": r.get("cost"), "provider": r.get("provider"),
               "request": {"messages": messages, "tools": [t.get("function", t).get("name", t.get("type")) for t in kw.get("tools") or []],
                           "reasoning": kw.get("reasoning")},
               "reply": {k: r[k] for k in REPLY_KEYS if k in r}}
        with self.path.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        return r


def thread(messages) -> str:
    """A conversation's mark: its first two messages, which a turn's later messages extend and never change."""
    return hashlib.sha256(json.dumps((messages or [])[:2], sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def last_text(messages) -> str:
    m = (messages or [{}])[-1]
    c = m.get("content")
    return c if isinstance(c, str) else json.dumps(c, ensure_ascii=False, default=str)


def closeness(recorded: list, asked: list, key: str) -> tuple:
    """How near a recorded request is to the one asked, for the replay to pick: the same conversation, the same number
    of messages, the number of leading messages that are the same, then how much of the first that differs is the same
    at its start and at its end (an id or the clock changed inside it); the earliest wins a tie (`max` keeps the first)."""
    def texts(ms):
        return [m.get("content") if isinstance(m.get("content"), str) else json.dumps(m.get("content"), default=str) for m in ms]
    same, near = 0, 0
    for a, b in zip(texts(recorded), texts(asked)):
        a, b = a or "", b or ""
        if a == b:
            same += 1
            continue
        head = len(os.path.commonprefix([a, b]))
        near = head + len(os.path.commonprefix([a[head:][::-1], b[head:][::-1]]))
        break
    return (thread(recorded) == key, len(recorded) == len(asked), same, near)


class Replaying:
    """A model client that serves a recorded run's replies (`Recording`) instead of calling a host: per role and tag, in
    the order they were recorded. Each reply waits `latency_s` plus its output tokens (reasoning included) at `tok_s`;
    a request whose last message differs from the recorded one is counted (`diverged`), since the run around it may have
    changed, and served all the same. A call with no recorded reply left fails as a host's would."""

    def __init__(self, llm, rows: list[dict], role: str, ledger: Ledger, *, latency_s: float, tok_s: float):
        self.llm, self.role, self.ledger = llm, role, ledger
        self.latency_s, self.tok_s = latency_s, tok_s
        # by conversation (`thread`: the proof search's and the negation's prover calls interleave as the clock has it),
        # and where none is the same (a prompt that names an id or the clock), by the closest request (`closeness`)
        self.rows = [r for r in rows if r.get("role") == role]
        self.served, self.diverged, self.missing = 0, 0, 0

    def __getattr__(self, name):
        return getattr(self.llm, name)

    def wait(self, usage: dict | None) -> float:
        out = int((usage or {}).get("completion_tokens") or 0)
        return self.latency_s + out / self.tok_s

    async def chat(self, messages, **kw):
        tag = kw.get("tag", "")
        key = thread(messages)
        same = [r for r in self.rows if r.get("tag", "") == tag]
        row = max(same, key=lambda r: closeness(r["request"]["messages"], messages, key), default=None)
        if row is None:
            self.missing += 1
            return {"content": None, "error": f"replay: no recorded reply for {self.role} {tag}", "usage": None, "cost": 0.0,
                    "seconds": 0.0}
        self.rows.remove(row)
        self.served += 1
        if thread(row["request"]["messages"]) != key or last_text(row["request"]["messages"]) != last_text(messages):
            self.diverged += 1
        secs = self.wait(row.get("usage"))
        await asyncio.sleep(secs)
        self.ledger.charge(row.get("usage") or {}, tag, 0.0)
        return {**row["reply"], "usage": row.get("usage"), "cost": 0.0, "seconds": round(secs, 3), "model": row.get("model"),
                "provider": "replay"}


class FakeLLM:
    """Canned replies for tests and the offline replay: a list of {match: substring of the last user
    message or the tag, reply: str}; the first match wins; an unmatched call returns its fallback. An item with `calls`
    ([{name, args}], the tools' own names) answers with native tool calls instead, when the call offered tools. An item
    with `wait` (an asyncio.Event) holds its reply until the test sets it, and with `began` (one) says the call has come, so
    that a test states an interleaving exactly (tests/test_races.py)."""
    native_tools = True
    vision = True                                        # a test sets False for a text-only model (sees_images)
    made: list = []                                      # every instance, for the tests' prefix check (tests/conftest.py)

    def __init__(self, script: list[dict], ledger: Ledger, fallback: str = "{}"):
        FakeLLM.made.append(self)
        self.script = script
        self.ledger = ledger
        self.fallback = fallback
        self.calls: list[dict] = []
        self.prompts: list[str] = []                     # the first message of each call, as the model would read it
        self.sent: list[dict] = []                       # every request whole: {tag, cache, messages, tools}
        self.unreadable: list[tuple[str, str]] = []       # (tag, marker): cuts the call could not read past

    async def chat(self, messages, *, reasoning=None, temperature=0.2, image_png=None, tag="", usd_left=None, on_tokens=None,
                   tools=None, image_mime="image/png", plugins=None, cache=True):
        messages = [{**m, "content": tool_form(m["content"], bool(tools), may_edit(self))} if isinstance(m.get("content"), str) else m
                    for m in messages]
        from agents.views import unreadable_cuts
        self.unreadable += [(tag, c) for c in unreadable_cuts(messages)]
        self.prompts.append(messages[0]["content"] if messages else "")
        # the whole request as a provider would see it, for the prefix tests
        self.sent.append({"tag": tag, "cache": cache, "messages": json.loads(json.dumps(messages, default=str)),
                          "tools": [t["function"]["name"] for t in tools or []]})
        last = messages[-1]["content"] if messages else ""
        if messages and messages[-1].get("role") == "tool":          # the results of the last calls, all of them
            tail = []
            for m in reversed(messages):
                if m.get("role") != "tool":
                    break
                tail.insert(0, m.get("content") or "")
            last = "\n\n".join(tail)
        last = last if isinstance(last, str) else json.dumps(last)
        reply, item_calls, chosen = self.fallback, None, None
        for item in self.script:
            m = item.get("match", "")
            # `match` is a substring of the last user message (or the tag itself); an item that also names a `tag` answers
            # only calls with that tag, so one script can hold a generator's and a verifier's replies to the same text
            if (m and (m == tag or (m in last and item.get("tag") in (None, "", tag)))) or (not m and item.get("tag") == tag):
                reply, item_calls, chosen = item.get("reply", ""), item.get("calls"), item
                if item.get("once"):
                    self.script.remove(item)
                break
        self.calls.append({"tag": tag, "reasoning": reasoning, "image": image_png is not None, "mime": image_mime if image_png is not None else None,
                           "chars": len(last), "last": last[:4000],
                           "tools": [t["function"]["name"] for t in tools or []], **({"plugins": plugins} if plugins else {})})
        if (chosen or {}).get("began") is not None:
            chosen["began"].set()
        if (chosen or {}).get("wait") is not None:
            await chosen["wait"].wait()
        delay = float((chosen or {}).get("delay") or 0)
        if delay:                                        # a model still writing: what comes meanwhile (a Stop, a message) meets it
            await asyncio.sleep(delay)
        usage = {"prompt_tokens": len(last) // 4, "completion_tokens": len(reply or "") // 4, "cost": 0.0}
        self.ledger.charge(usage, tag, 0.0)
        out = {"content": reply, "usage": usage, "cost": 0.0, "seconds": 0.0, "model": "fake"}
        if plugins and (chosen or {}).get("citations"):           # a web search's pages, as the script gives them
            out["citations"] = url_citations([{"type": "url_citation", "url_citation": c} for c in chosen["citations"]])
        if item_calls and tools:
            n = len(self.calls)
            calls = [{"id": f"call_{n}_{i}", "name": c["name"].replace(".", "_"),
                      "arguments": c["args"] if isinstance(c["args"], str) else json.dumps(c["args"], ensure_ascii=False)}
                     for i, c in enumerate(item_calls)]
            out.update(content=reply or None, tool_calls=calls, message={"role": "assistant", "content": reply or None, "tool_calls": [
                {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}} for c in calls]})
        return out
