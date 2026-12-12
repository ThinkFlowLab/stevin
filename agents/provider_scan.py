"""Which providers serve a model badly, for which kind of call: `./stevinctl providers scan | ls | probe | use-again`.

OpenRouter routes one open-weight model to many providers. The scan asks a fixed set of probes of each provider alone
(`provider.only`, no fallback), several times, reads every reply as it streams and names what happened
(agents/serving.py): answered, silent, runaway, cut, empty, unread, or unreachable. A provider that failed a kind of
call (`text`, `image`) twice or more, and in a tenth of its samples or more, is excluded for it, and the agents' calls of that kind leave it out
(server/providers.py); `--report-only` changes nothing.

    ./stevinctl providers scan --dry-run                      what would be asked, and what it could cost at most
    ./stevinctl providers scan                                every model of the installation that several providers serve
    ./stevinctl providers scan --model deepseek/deepseek-v4.1-flash --kind image --provider digitalocean alibaba
    ./stevinctl providers scan --from-page <board>/<page> --tag genius        a page's own call, of every provider
    ./stevinctl providers scan --from-page <board>/<page> --tag reader --image formula.png --model deepseek/deepseek-v4.1-flash
    ./stevinctl providers ls                                  the providers left out now, with their reasons
    ./stevinctl providers probe <model> <provider> text|image            check one again now, by the scan's standard
    ./stevinctl providers use-again <model> <provider> text|image        put one back unchecked, from the next call

The probes: the Genius's first turn on fixed questions, with its tools, as the agent asks it (`text`), and the reader's
call on a typeset formula whose transcription must hold the formula's pieces (`image`); `--probes FILE` adds probes
({id: {"messages", "tools"?, "kind"?, "reasoning"?, "temperature"?, "expect"?}}). `--from-page` asks instead the first
call of that tag of a page's last job that made one, from its `told` record: its messages as text, without the tools
the agent had and, unless `--image` gives it, without the image; it never changes the list.

No call goes through LLM.chat: its second askings would hide the failure being measured. Every call goes through the
metering proxy as the agents' application and counts against the day's limit. The scan stops at `--max-usd` by its own
count and at a spending hold, which it never releases. The model service's list of a model's providers gives the
candidates only: a provider that refuses the call is `unreachable`, and nothing is concluded about it.

Results append to `<out>/results.jsonl` (default logs/benches/provider-scan-<date>/); a sample already there is not
asked again, so a scan that stopped goes on where it was. Each sample's reasoning is kept beside it.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import copy
import json
import sys
import time
from datetime import date
from pathlib import Path

import aiohttp

from agents import serving
from server.paths import inside
from agents.llm import IDLE_S, app_token
from server import providers
from server.config import load_config, provider_probes, quick_models, upstream, upstream_kind

ROOT = Path(__file__).resolve().parent.parent
PROBES = Path(__file__).resolve().parent / "probes"
SAMPLES = 3                      # per probe and provider: enough for a failure to repeat
# A provider is excluded for a kind of call when it failed it EXCLUDE_FROM times or more (one may be a passing outage)
# and in EXCLUDE_SHARE of its samples or more. On 24 text samples each, the providers of one model that served it well
# failed 0, 0, 0, 0 and 2, and the others 3 to 15.
EXCLUDE_FROM = 2
EXCLUDE_SHARE = 0.1
PASS_FROM = 3                    # answers of one kind before a provider is said to have passed it
MAX_USD = 10.0
PER_PROVIDER, AT_ONCE = 2, 32    # samples at once: of one provider, and in all
RETRIES = 3                      # of a sample the provider or the proxy turned away for now (HTTP 429, 502, 503)
MOST_TOKENS = 131_072            # asked of a provider that names no smaller most

# The questions of the text probes, each asked as the Genius's first turn.
# T: a question with a known answer that a few hundred tokens of thought reach. Every provider that serves the model
#    at all answers it, so it shows who is reachable and nothing more: a control (`verdict`).
# P: a sequence with a hidden rule that is found only by trying rules, most of them on the digits of well-known numbers.
# H: a search with no rule to find, which the model has to end by itself.
# P and H are the turns on which a badly served reasoning loops or is ended mid-thought. Measured on 51 providers of
# two models, three samples each: T1 failed 0 of 150 times, these P 8% to 43% and these H 0% to 45%, by model; puzzles
# with an easier rule (the first letters of the numbers' names, the letters with a curve) failed 0% to 7% and are not
# among them. A page's own call that failed (`--probes`, `--from-page`) can still find more.
QUESTIONS = {
    "T1": "The sequence begins 1, 11, 21, 1211, 111221, 312211. What rule produces it, and what are the next two terms?",
    "P2": "Complete the sequence $1, 2, 4, 8, 16, 23, 28, 38, \\ldots$ and explain why.",
    "P4": "Complete the sequence $B, C, D, G, J, O, P, Q, R, \\ldots$ and explain why.",
    "P7": "Complete the sequence $2, 4, 8, 61, 23, 46, 821, \\ldots$ and explain why.",
    "P8": "Complete the sequence $1, 8, 72, 46, 521, 612, \\ldots$ and explain why.",
    "P9": "Complete the sequence $2, 3, 5, 7, 11, 31, 71, 91, 32, \\ldots$ and explain why.",
    "H1": "The sequence begins 23, 61, 47, 85, 29, 67. What rule produces it, and what are the next two terms?",
    "H2": "What is special about the number 7260184935? Find a property that singles it out, and prove it.",
}


def genius_probe(question: str, control: bool = False) -> dict:
    """The Genius's first thorough turn on a question, as the agent composes it: its prompt and its tools."""
    from agents.genius import registry_for
    from agents.prompts import GENIUS, page_tools_block, tool_form
    from agents.tools import page_tools, specs

    class Bus:                                   # the registry is only listed for its specs; no tool runs in a scan
        page = None

        async def append(self, ev):
            raise RuntimeError("no tool runs in a scan")
    bus = Bus()
    registry = registry_for({"kernel": object(), "search": object()}, reply_id="rp", claim_id="c", bus=bus, progress=None,
                            log=lambda *_a: None, page=page_tools(bus))
    system = GENIUS.format(tool_calls=6, page_tools=page_tools_block(8))
    user = f"The mathematician's question, as written on the page (question):\n{question}"
    return {"kind": "text", **({"control": True} if control else {}),
            "messages": [{"role": "system", "content": tool_form(system, True)}, {"role": "user", "content": tool_form(user, True)}],
            "tools": specs(registry), "reasoning": {"effort": "low"}, "temperature": 0.4}


def reader_probe() -> dict:
    """The reader's call on a typeset formula, as the agent asks it."""
    from agents.reader import READER
    return {"kind": "image", "messages": [{"role": "system", "content": READER}, {"role": "user", "content": "Transcribe page 1."}],
            "image": str(PROBES / "formula.png"), "reasoning": {"enabled": False}, "temperature": 0.0, "max_tokens": 2000,
            "expect": json.loads((PROBES / "formula.json").read_text())["expect"]}


def builtin_probes() -> dict[str, dict]:
    return {**{pid: genius_probe(q, control=pid.startswith("T")) for pid, q in QUESTIONS.items()}, "I1": reader_probe()}


def file_probes(path: Path) -> dict[str, dict]:
    """Probes from a JSON file, {id: {"messages", "tools"?, "kind"?, …}}."""
    out = {}
    for pid, p in json.loads(path.read_text()).items():
        out[pid] = {"kind": p.get("kind") or "text", "messages": p["messages"], "tools": p.get("tools"),
                    "reasoning": p.get("reasoning") or {"effort": "low"}, "temperature": p.get("temperature", 0.4),
                    **{k: p[k] for k in ("image", "expect", "max_tokens") if p.get(k)}}
    return out


def page_probe(root: Path, where: str, tag: str, image: str | None) -> dict[str, dict]:
    """The first call of `tag` in the last job of a page that made one, from its `told` record."""
    board, _, page = where.partition("/")
    log = inside(root, "server", "pages", board, f"{page}.jsonl")
    found = None
    for line in log.read_text().splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") != "told":
            continue
        texts = {p.get("tag"): p.get("prompt") for p in ev.get("prompts") or []}
        if tag in texts:
            found = (ev.get("seq"), texts[tag])
        elif ev.get("prompt") and tag in (ev.get("byPurpose") or {}):
            # the job's first call is kept as `prompt`, and its tag is the one the job's other kept prompts do not name
            found = (ev.get("seq"), ev["prompt"])
    if not found:
        raise SystemExit(f"no told record of {where} keeps a prompt of the tag {tag!r}")
    seq, text = found
    messages = []
    for part in ("\n" + text).split("\n[")[1:]:
        role, _, content = part.partition("]\n")
        if role in ("system", "user", "assistant"):
            messages.append({"role": role, "content": content.rstrip("\n")})
        elif messages:
            messages[-1]["content"] += "\n[" + part
    probe = {"kind": "image" if image else "text", "messages": messages, "reasoning": {"effort": "low"}, "temperature": 0.4}
    if image:
        probe.update(image=image, reasoning={"enabled": False}, temperature=0.0)
    return {f"{board}-{page}-s{seq}-{tag}": probe}


async def open_weight(s: aiohttp.ClientSession, base: str, headers: dict) -> set[str] | None:
    """The ids of the models whose weights are published, from the model service's catalogue (its `hugging_face_id`),
    asked through the proxy; None when the catalogue does not come. Anybody may serve such a model, which is why its
    providers differ; a closed model is served by its maker or by resellers of the maker's own serving."""
    try:
        async with s.get(f"{base}/models", headers=headers) as r:
            if r.status != 200:
                return None
            return {m["id"] for m in (await r.json(content_type=None)).get("data") or [] if m.get("id") and m.get("hugging_face_id")}
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return None


def by_provider(listing: dict) -> dict[str, dict]:
    """{slug: {name, quant, in, out, most}} from the model service's list of a model's endpoints: prices in dollars a
    token, `most` the fewest tokens any endpoint of the provider writes."""
    out: dict[str, dict] = {}
    for e in ((listing.get("data") or {}).get("endpoints") or []):
        slug = str(e.get("tag") or providers.slug(e.get("provider_name") or "")).split("/")[0]
        if not slug:
            continue
        p = out.setdefault(slug, {"name": e.get("provider_name") or slug, "quant": set(), "in": 0.0, "out": 0.0, "most": MOST_TOKENS})
        p["quant"].add(e.get("quantization") or "unknown")
        price = e.get("pricing") or {}
        p["in"], p["out"] = max(p["in"], float(price.get("prompt") or 0)), max(p["out"], float(price.get("completion") or 0))
        p["most"] = min(p["most"], int(e.get("max_completion_tokens") or MOST_TOKENS))
    return {s: {**p, "quant": "/".join(sorted(p["quant"]))} for s, p in out.items()}


def verdict(outcomes: list[str], controls: list[str] | None = None) -> dict:
    """One provider's record for one kind of call, from its samples' outcomes; `controls`: those of the easy probes,
    which every provider answers. They count as asked, answered and failed, but a provider's share of failures is taken
    of the other samples: easy questions added to a scan must not make a bad provider pass."""
    controls = controls or []
    measured = [o for o in [*outcomes, *controls] if o != "unreachable"]
    failed = [o for o in measured if o in serving.FAILURES]
    answered = measured.count("answered")
    counts = ", ".join(f"{o} {failed.count(o)}" for o in serving.FAILURES if o in failed)
    hard = sum(o != "unreachable" for o in outcomes) or len(measured)
    bad = len(failed) >= EXCLUDE_FROM and len(failed) >= EXCLUDE_SHARE * hard
    v = "excluded" if bad else "passed" if answered >= PASS_FROM else "unmeasured"
    return {"asked": len(measured), "answered": answered, "failed": len(failed), "verdict": v,
            **({"why": f"{counts} of {len(measured)}"} if failed else {}),
            **({"unreachable": outcomes.count("unreachable")} if "unreachable" in outcomes else {})}


class Stop(Exception):
    """The scan may not go on: a spending hold, the day's limit, or its own ceiling."""


class Scan:
    def __init__(self, base: str, token: str, out: Path, max_usd: float, idle_s: float = IDLE_S, say=print):
        self.base, self.token, self.out, self.max_usd, self.idle_s, self.say = base, token, out, max_usd, idle_s, say
        self.spent, self.stopped = 0.0, ""
        self.asked, self.flying = 0, 0            # samples that came back, and those being asked now
        self.per: dict[str, asyncio.Semaphore] = {}
        self.all = asyncio.Semaphore(AT_ONCE)
        self.write = asyncio.Lock()

    @property
    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token}"}

    async def listing(self, s: aiohttp.ClientSession, model: str) -> dict[str, dict]:
        """The candidates: the providers the model service lists for the model, asked through the proxy."""
        async with s.get(f"{self.base}/models/{model}/endpoints", headers=self.headers) as r:
            if r.status == 423:
                raise Stop("the agents' work is on hold (the scan never releases a hold)")
            if r.status != 200:
                return {}
            return by_provider(await r.json(content_type=None))

    def body(self, model: str, probe: dict, slug: str, most: int, strict: bool = True) -> dict:
        msgs = copy.deepcopy(probe["messages"])
        if probe.get("image"):
            png = Path(probe["image"]).read_bytes()
            mime = "image/png" if png[:4] == b"\x89PNG" else "image/jpeg"
            msgs[-1]["content"] = [{"type": "image_url", "image_url": {"url": f"data:{mime};base64," + base64.b64encode(png).decode()}},
                                   {"type": "text", "text": msgs[-1]["content"]}]
        body = {"model": model, "messages": msgs, "temperature": probe.get("temperature", 0.4), "reasoning": probe.get("reasoning") or {"effort": "low"},
                "max_tokens": min(int(probe.get("max_tokens") or serving.CAP_TOKENS), serving.CAP_TOKENS, most),
                "stream": True, "stream_options": {"include_usage": True},
                "provider": {"only": [slug], "allow_fallbacks": False, **({"require_parameters": True} if strict else {})}}
        if probe.get("tools"):
            body.update(tools=probe["tools"], tool_choice="auto")
        return body

    async def sample(self, s: aiohttp.ClientSession, model: str, pid: str, probe: dict, slug: str, info: dict, i: int) -> dict:
        rec = {"model": model, "probe": pid, "kind": probe["kind"], "provider": slug, "i": i, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        body = self.body(model, probe, slug, info.get("most") or MOST_TOKENS)
        reasoning, answer, called, served, usage, finish, why = [], [], False, None, None, None, None
        t0, first, checked = time.monotonic(), None, 0
        for attempt in range(RETRIES + 1):
            async with s.post(f"{self.base}/chat/completions", json=body, headers=self.headers) as r:
                if r.status == 423:
                    raise Stop("the agents' work is on hold (the scan never releases a hold)")
                if r.status == 402:
                    raise Stop("the day's limit is reached")
                if r.status in (429, 502, 503) and attempt < RETRIES:
                    await asyncio.sleep(10 * (attempt + 1))
                    continue
                if r.status != 200:
                    said = " ".join((await r.text()).split())
                    if r.status == 404 and "parameters" in said and "require_parameters" in body["provider"]:
                        # the provider does not take every parameter of the call: asked as the agents ask, which do not
                        # require that it does
                        body = self.body(model, probe, slug, info.get("most") or MOST_TOKENS, strict=False)
                        rec["loose"] = True
                        continue
                    why = f"HTTP {r.status}: {said[:200]}"
                    break
                buf, last = b"", time.monotonic()         # `last`: when a line last added to the reply
                try:
                    while why is None:
                        # silence is measured on the reply, not on bytes: a keep-alive comment is no part of it
                        chunk = await asyncio.wait_for(r.content.readany(), max(0.01, self.idle_s - (time.monotonic() - last)))
                        if not chunk:
                            break
                        buf += chunk
                        *lines, buf = buf.split(b"\n")
                        for raw in lines:
                            line = raw.decode("utf-8", "replace").strip()
                            if not line.startswith("data:") or line == "data: [DONE]":
                                continue
                            try:
                                d = json.loads(line[5:])
                            except ValueError:
                                continue
                            if d.get("error"):
                                why = f"stream error: {json.dumps(d['error'])[:200]}"
                            served = d.get("provider") or served
                            usage = d.get("usage") or usage
                            for c in d.get("choices") or []:
                                delta = c.get("delta") or {}
                                if delta.get("reasoning") or delta.get("reasoning_content") or delta.get("content") \
                                        or delta.get("tool_calls") or c.get("finish_reason"):
                                    last = time.monotonic()
                                rz = delta.get("reasoning") or delta.get("reasoning_content")
                                if rz:
                                    reasoning.append(rz)
                                    first = first or time.monotonic() - t0
                                if delta.get("content"):
                                    answer.append(delta["content"])
                                    first = first or time.monotonic() - t0
                                if delta.get("tool_calls"):
                                    called = True
                                    first = first or time.monotonic() - t0
                                finish = c.get("finish_reason") or finish
                        n = sum(map(len, reasoning))
                        if not answer and not called and n - checked >= 4000:      # the detectors, every 4 000 characters of reasoning
                            checked = n
                            why = why or serving.runaway("".join(reasoning))
                        if why is None and time.monotonic() - last >= self.idle_s:
                            why = f"silent {self.idle_s:g} s"
                except asyncio.TimeoutError:
                    why = f"silent {self.idle_s:g} s"
            break
        thought, said = "".join(reasoning), "".join(answer)
        outcome, why = serving.classify(answer=said, called=called, reasoning=thought, finish=finish, why=why, expect=probe.get("expect"))
        tin = int((usage or {}).get("prompt_tokens") or len(json.dumps(probe["messages"])) // 4)
        tout = int((usage or {}).get("completion_tokens") or round((len(thought) + len(said)) / serving.CHARS_PER_TOKEN))
        cost = 0.0 if outcome == "unreachable" and not usage else \
            float((usage or {}).get("cost") or 0) or tin * info.get("in", 0.0) + tout * info.get("out", 0.0)
        self.spent += cost
        if thought or said:
            keep = self.out / "replies"
            keep.mkdir(parents=True, exist_ok=True)
            inside(keep, f"{model.replace('/', '_')}-{pid}-{slug}-{i}.txt").write_text(
                f"{model} · {pid} · {slug} (served by {served}) · {outcome} · {why} · {tout} tokens out\n" + "-" * 80 + "\n"
                + thought + ("\n" + "=" * 80 + "\n" + said if said else ""))
        return {**rec, "served": served, "outcome": outcome, "why": why, "seconds": round(time.monotonic() - t0, 1),
                "first_s": round(first, 1) if first else None, "in": tin, "out": tout, "cost": round(cost, 6)}

    async def one(self, s, model, pid, probe, slug, info, i) -> dict | None:
        async with self.per.setdefault(slug, asyncio.Semaphore(PER_PROVIDER)), self.all:
            if self.stopped:
                return None
            # the samples being asked now will cost too, each about what a sample has cost so far: without them the
            # scan passes its ceiling by all that is in flight
            if self.spent + self.flying * (self.spent / self.asked if self.asked else 0.0) >= self.max_usd:
                self.stopped = f"the scan's own ceiling of ${self.max_usd:.2f} is reached"
                return None
            self.flying += 1
            try:
                res = await self.sample(s, model, pid, probe, slug, info, i)
            except Stop as e:
                self.stopped = str(e)
                return None
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                res = {"model": model, "probe": pid, "kind": probe["kind"], "provider": slug, "i": i, "outcome": "unreachable",
                       "why": f"not asked: {type(e).__name__}: {e}"[:200]}
            finally:
                self.flying -= 1
            self.asked += 1
            async with self.write:
                with open(self.out / "results.jsonl", "a") as f:
                    f.write(json.dumps(res, ensure_ascii=False) + "\n")
            self.say(f"{time.strftime('%H:%M:%S')} {model} {pid} {slug:16} #{i} {res['outcome']:11} {str(res.get('why'))[:44]:44} "
                     f"{res.get('out', '-'):>6} out {res.get('seconds', '-'):>6} s  ${self.spent:.3f} so far")
            return res


def results(out: Path) -> list[dict]:
    f = out / "results.jsonl"
    return [json.loads(l) for l in f.read_text().splitlines() if l.strip()] if f.exists() else []


def scans(rows: list[dict], listings: dict[str, dict], probes: dict[str, dict], today: str) -> dict:
    """{model: its scan} from the samples: every provider's record for every kind asked of it."""
    out: dict = {}
    for model in sorted({r["model"] for r in rows}):
        mine = [r for r in rows if r["model"] == model]
        provs = {}
        for slug in sorted({r["provider"] for r in mine}):
            info = (listings.get(model) or {}).get(slug) or {}
            entry = {"name": info.get("name") or slug, **({"quant": info["quant"]} if info.get("quant") else {}),
                     **({"maker": True} if slug == model.split("/")[0] else {})}
            for kind in providers.KINDS:
                rows_ = [r for r in mine if r["provider"] == slug and r["kind"] == kind]
                if rows_:
                    easy = [r["outcome"] for r in rows_ if (probes.get(r["probe"]) or {}).get("control")]
                    entry[kind] = verdict([r["outcome"] for r in rows_ if not (probes.get(r["probe"]) or {}).get("control")], easy)
            provs[slug] = entry
        out[model] = {"scanned": today, "probes": sorted({r["probe"] for r in mine if r["probe"] in probes} or {r["probe"] for r in mine}),
                      "providers": provs}
    return out


def merged(before: dict, new: dict) -> dict:
    """The new scans laid over what was known: a model scanned in part keeps its other providers and kinds."""
    out = {}
    for model, scan in new.items():
        old = copy.deepcopy(before.get(model) or {})
        provs = old.get("providers") or {}
        for slug, entry in scan["providers"].items():
            provs[slug] = {**(provs.get(slug) or {}), **entry}
        out[model] = {**old, **scan, "probes": sorted(set(old.get("probes") or []) | set(scan["probes"])), "providers": provs}
    return out


def table(scan_by_model: dict) -> str:
    lines = []
    for model, scan in scan_by_model.items():
        lines.append(f"{model}, scanned {scan.get('scanned')}, probes {', '.join(scan.get('probes') or [])}")
        for slug, e in sorted(scan["providers"].items()):
            cells = []
            for kind in providers.KINDS:
                v = e.get(kind)
                if v:
                    cells.append(f"{kind}: {v['verdict']} ({v['answered']} of {v['asked']} answered" + (f"; {v['why']}" if v.get("why") else "")
                                 + (f"; {v['unreachable']} unreachable" if v.get("unreachable") else "") + ")")
            lines.append(f"  {slug:18} {e.get('quant', ''):10} {'maker ' if e.get('maker') else ''}{' · '.join(cells)}")
    return "\n".join(lines)


def installation_models(cfg: dict, root: Path) -> list[str]:
    """The models the installation's agents and its shortlist name, each once, those of another model service left out."""
    named = [t.get("model") for t in (cfg.get("agents") or {}).values() if isinstance(t, dict) and t.get("model")]
    names = set((cfg.get("upstream") or {}))
    return sorted({m for m in [*named, *quick_models(root)] if isinstance(m, str) and m.partition(":")[0] not in names})


async def scan(a: argparse.Namespace, root: Path = ROOT, say=print) -> int:
    cfg = load_config(root)
    if upstream_kind(upstream(cfg)) != "openrouter":
        say("the default model service is not OpenRouter: it has no providers to choose among, so there is nothing to scan")
        return 0
    base = f"{cfg['proxy']['url'].rstrip('/')}/{cfg['proxy']['application']}/v1"
    out = Path(a.out) if a.out else root / "logs" / "benches" / f"provider-scan-{date.today():%Y%m%d}"
    report_only = a.report_only or bool(a.from_page)
    if a.from_page:
        if not a.tag:
            raise SystemExit("--from-page needs --tag")
        probes = page_probe(root, a.from_page, a.tag, a.image)
    else:
        probes = builtin_probes()
        for f in a.probes or []:
            probes.update(file_probes(Path(f)))
    if a.probe:
        probes = {k: v for k, v in probes.items() if k in a.probe}
    if a.kind:
        probes = {k: v for k, v in probes.items() if v["kind"] in a.kind}
    if not probes:
        raise SystemExit("no probe is left to ask")
    run = Scan(base, app_token(cfg["proxy"]), out, a.max_usd, say=say)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_read=IDLE_S + 30)) as s:
        listings, todo = {}, []
        try:
            opened = None if a.model else await open_weight(s, base, run.headers)
            for model in a.model or installation_models(cfg, root):
                if opened is not None and model not in opened:
                    continue                     # a closed model: its providers are its maker's serving
                found = await run.listing(s, model)
                if len(found) < 2 and not a.model:
                    continue                     # one provider, or a model the service does not list: nothing to choose
                if not found:
                    say(f"{model}: the model service lists no provider for it")
                    continue
                listings[model] = found
                for slug in a.provider or sorted(found):
                    if slug not in found:
                        say(f"{model}: {slug} is not among its providers ({', '.join(sorted(found))})")
                        continue
                    todo += [(model, pid, p, slug, found[slug], i) for pid, p in probes.items() for i in range(a.n)]
        except Stop as e:
            say(f"stopped: {e}")
            return 1
        done = {(r["model"], r["probe"], r["provider"], r["i"]) for r in results(out)}
        ask = [t for t in todo if (t[0], t[1], t[3], t[5]) not in done]
        worst = sum(len(json.dumps(p["messages"])) // 4 * info["in"]
                    + min(int(p.get("max_tokens") or serving.CAP_TOKENS), serving.CAP_TOKENS) * info["out"] for _m, _pid, p, _s, info, _i in ask)
        say(f"{len(ask)} samples to ask ({len(todo) - len(ask)} already in {out / 'results.jsonl'}) of "
            f"{len({(t[0], t[3]) for t in ask})} providers of {len({t[0] for t in ask})} models, probes {', '.join(probes)}; at most ${worst:.2f} "
            f"if every sample ran to its cap; the scan stops at ${a.max_usd:.2f}" + ("; the list is not changed" if report_only else ""))
        if a.dry_run:
            for model, found in listings.items():
                for slug in sorted({t[3] for t in ask if t[0] == model}):
                    say(f"  {model} {slug:18} {found[slug]['quant']:10} out ${found[slug]['out'] * 1e6:.3f}/M  "
                        f"{sum(1 for t in ask if t[0] == model and t[3] == slug)} samples")
            return 0
        out.mkdir(parents=True, exist_ok=True)
        await asyncio.gather(*(run.one(s, *t) for t in ask))
    wanted = {(t[0], t[1], t[3]) for t in todo}
    rows = [r for r in results(out) if (r["model"], r["probe"], r["provider"]) in wanted]
    found = scans(rows, listings, probes, f"{date.today():%Y-%m-%d}")
    say(table(found))
    say(f"spent about ${run.spent:.3f}")
    if run.stopped:
        say(f"stopped: {run.stopped}; nothing is written from a scan that did not finish (run it again to go on)")
        return 1
    if report_only:
        return 0
    path = providers.write_scan(merged(providers.load(root), found), root)
    for model in found:
        for kind in providers.KINDS:
            left = providers.ignored(model, kind, root)
            say(f"{model}, {kind}: " + (f"left out: {', '.join(left)}" if left else "no provider left out"))
    say(f"written to {path}")
    return 0


# -- probes: a provider checked again, by the scan's standard ----------------------------------------------------------

def probe_plan(model: str, provider: str, kind: str, root: Path = ROOT) -> list[tuple[str, dict]]:
    """The askings of a provider's probe run, in order: the call it was convicted on, SAMPLES times, if one is kept;
    then each built-in probe of the kind that needs a search, SAMPLES times. It is the scan's own measure of one
    provider, with the call that is known to have failed there asked first."""
    plan: list[tuple[str, dict]] = []
    kept = providers.kept_prompt(model, provider, kind, root)
    if kept:
        own = {"kind": kind, "messages": kept["messages"], "tools": kept.get("tools"),
               "reasoning": kept.get("reasoning") or {"effort": "low"}, "temperature": kept.get("temperature", 0.4)}
        plan += [("its own call", own)] * SAMPLES
    for pid, p in builtin_probes().items():
        if p["kind"] == kind and not p.get("control"):
            plan += [(pid, p)] * SAMPLES
    return plan


async def ask_probe(model: str, provider: str, kind: str, n: int = 1, *, root: Path = ROOT, who: str = "probe", say=print) -> str:
    """The next `n` askings of a provider's probe run, each judged as a scan's sample is. Returns what the run has come
    to: "running"; "passed" (every asking made with fewer than two failures: the provider is used again); "failed"
    (two failures: it stays out, or is left out); or why nothing was asked: "unreachable", "held", "no probe"."""
    cfg = load_config(root)
    if upstream_kind(upstream(cfg)) != "openrouter":
        return "no probe"
    plan = probe_plan(model, provider, kind, root)
    if not plan:
        return "no probe"
    slug = providers.slug(provider)
    base = f"{cfg['proxy']['url'].rstrip('/')}/{cfg['proxy']['application']}/v1"
    out = root / "logs" / "benches" / "provider-probes"
    out.mkdir(parents=True, exist_ok=True)
    run = Scan(base, app_token(cfg["proxy"]), out, float("inf"), say=lambda _l: None)
    came = "running"
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_read=IDLE_S + 30)) as s:
        try:
            info = (await run.listing(s, model)).get(slug)
            if info is None:
                return "unreachable"             # the model service no longer lists it for this model
            for _ in range(n):
                i = len(providers.probe_state(model, slug, kind, root).get("asked") or [])
                if i >= len(plan):
                    break
                pid, probe = plan[i]
                res = await run.sample(s, model, pid, probe, slug, info, int(time.time()))
                say(f"probe of {slug} for {model} ({kind}), asking {i + 1} of {len(plan)}, {pid}: {res['outcome']} ({res.get('why')}), "
                    f"{res.get('out', 0)} tokens, ${res.get('cost', 0):.4f}")
                if res["outcome"] == "unreachable":
                    return "unreachable"         # nothing is known of its serving: the run waits
                came = providers.probed(model, slug, kind, res["outcome"], len(plan), root=root, who=who)
                if came != "running":
                    say(f"probe of {slug} for {model} ({kind}): {came}"
                        + ("; it is used again" if came == "passed" else "; it is left out"))
                    break
        except Stop as e:
            say(f"probe of {slug} for {model}: not asked, {e}")
            return "held"
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            say(f"probe of {slug} for {model}: not asked, {type(e).__name__}: {e}")
            return "unreachable"
    return came


POOL = 3                         # a model with fewer trusted providers than this has those left out probed
RECHECK_S = 30 * 86400           # a trusted provider measured longer ago than this is probed again
RETRY_S = 7 * 86400              # a provider that failed a probe is not probed again sooner than this


def next_probe(models: set[str] | None, root: Path = ROOT, now: float | None = None) -> tuple[str, str, str] | None:
    """(model, provider, kind) of the probe asking most worth making, or None: a run in progress first; then, for a
    model with fewer than POOL trusted providers, the provider left out that answered most in its last measurement;
    then the trusted provider measured longest ago, if that is more than RECHECK_S. Only for the models in `models`
    (those with published weights), when it is given."""
    now = time.time() if now is None else now
    known = sorted({*providers.load(root), *providers.learned(root)})
    known = [m for m in known if models is None or m in models]
    for model in known:
        for kind in providers.KINDS:
            for p in providers.known(model, kind, root):
                if providers.probe_state(model, p, kind, root).get("asked"):
                    return model, p, kind
    for model in known:
        for kind in providers.KINDS:
            trusted = [p for p, t in providers.ranked(model, kind, root, now) if t > providers.UNMEASURED]
            if len(trusted) >= POOL:
                continue
            best = None
            for p, why in providers.excluded(model, kind, root, now).items():
                if why.get("source") == "learned":
                    continue                     # a passing outage: it comes back by itself
                asked, bad, when = providers.measured(model, p, kind, root)
                rec = (((providers.learned(root).get(model) or {}).get(p) or {}).get(kind) or {}).get("probed") or {}
                if rec and now - float(rec.get("at") or 0) < RETRY_S:
                    continue
                rate = (asked - bad) / asked if asked else 0.0
                if best is None or rate > best[0]:
                    best = (rate, p)
            if best:
                return model, best[1], kind
    oldest = None
    for model in known:
        for kind in providers.KINDS:
            for p, t in providers.ranked(model, kind, root, now):
                asked, _bad, when = providers.measured(model, p, kind, root)
                if asked and t > providers.UNMEASURED and now - when > RECHECK_S and (oldest is None or when < oldest[0]):
                    oldest = (when, model, p, kind)
    return oldest[1:] if oldest else None


async def hourly_probe(root: Path | None = None, say=print) -> str | None:
    """One probe asking, when the gear allows probes and none was asked in the last hour: called when a job starts, so
    probes are made only while the installation is used. Never raises: a job does not depend on it. `root`: the
    installation, by default the one whose providers' list this process reads."""
    try:
        root = root or providers.ROOT
        if not (root / "config" / "endpoints.toml").exists() or not provider_probes(root):
            return None
        cfg = load_config(root)
        if upstream_kind(upstream(cfg)) != "openrouter" or not providers.probe_due(root):
            return None
        base = f"{cfg['proxy']['url'].rstrip('/')}/{cfg['proxy']['application']}/v1"
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
            opened = await open_weight(s, base, {"Authorization": f"Bearer {app_token(cfg['proxy'])}"})
        if opened is None:
            return None
        choice = next_probe(opened, root)
        if choice is None:
            return None
        return await ask_probe(*choice, 1, root=root, who="the hourly probe", say=say)
    except Exception as e:  # noqa: BLE001
        say(f"the hourly probe was not made: {type(e).__name__}: {e}")
        return None


def ls(a: argparse.Namespace, root: Path = ROOT, say=print) -> int:
    known = providers.load(root)
    for model in a.model or sorted({*known, *providers.learned(root)}):
        scan_ = known.get(model)
        say(f"{model}, scanned {scan_.get('scanned')}" if scan_ else f"{model}, not scanned")
        for kind in providers.KINDS:
            out = providers.excluded(model, kind, root)
            say(f"  {kind}: " + ("; ".join(
                f"{p} ({v.get('why')}; " + (f"learned {v.get('since')}, until {v.get('until')})" if v.get("source") == "learned"
                                           else f"scan of {v.get('since')})") for p, v in sorted(out.items())) if out else "no provider left out"))
    if not known and not providers.learned(root):
        say("no scan on record and nothing learned: every model's calls go to any provider")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="./stevinctl providers", description=__doc__.split("\n\n")[0],
                                 epilog=__doc__.split("\n\n", 1)[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sc = sub.add_parser("scan", help="ask the probes of every provider and write who is left out (spends money)")
    sc.add_argument("--model", nargs="*", help="model ids (default: the installation's models that several providers serve)")
    sc.add_argument("--provider", nargs="*", help="provider slugs (default: every provider of the model)")
    sc.add_argument("--kind", nargs="*", choices=providers.KINDS, help="kinds of call (default: both)")
    sc.add_argument("--probes", nargs="*", help="files of more probes")
    sc.add_argument("--probe", nargs="*", help="only the probes of these ids")
    sc.add_argument("--from-page", metavar="BOARD/PAGE", help="ask a page's own call instead of the probes; never changes the list")
    sc.add_argument("--tag", help="with --from-page: the call's tag (reader, genius, formaliser.prover, …)")
    sc.add_argument("--image", help="with --from-page: the image the call carried")
    sc.add_argument("--n", type=int, default=SAMPLES, help=f"samples per probe and provider (default {SAMPLES})")
    sc.add_argument("--max-usd", type=float, default=MAX_USD, help=f"stop when the scan has spent this much (default {MAX_USD:g})")
    sc.add_argument("--report-only", action="store_true", help="say what was found and change nothing")
    sc.add_argument("--dry-run", action="store_true", help="say what would be asked and its most cost; ask nothing but the providers' list")
    sc.add_argument("--out", help="where the results go (default logs/benches/provider-scan-<date>)")
    l = sub.add_parser("ls", help="the providers left out now, with their reasons")
    l.add_argument("--model", nargs="*")
    pr = sub.add_parser("probe", help="check one provider again by the scan's standard, now (spends money); passed, it is used again")
    pr.add_argument("model")
    pr.add_argument("provider")
    pr.add_argument("kind", choices=providers.KINDS)
    u = sub.add_parser("use-again", help="put a provider that is left out back unchecked, from the next call")
    u.add_argument("model")
    u.add_argument("provider")
    u.add_argument("kind", choices=providers.KINDS)
    a = ap.parse_args(argv)
    if a.cmd == "use-again":
        back = providers.restore(a.model, a.provider, a.kind, who="./stevinctl providers use-again")
        print(f"{a.provider} is used again for {a.model}'s {a.kind} calls" if back
              else f"{a.provider} is not left out of {a.model}'s {a.kind} calls")
        return 0 if back else 1
    if a.cmd == "probe":
        plan = probe_plan(a.model, a.provider, a.kind)
        print(f"{len(plan)} askings, at most {serving.CAP_TOKENS} tokens each; it ends at the second failure")
        came = asyncio.run(ask_probe(a.model, a.provider, a.kind, len(plan), who="./stevinctl providers probe"))
        print(came)
        return 0 if came == "passed" else 1
    return asyncio.run(scan(a)) if a.cmd == "scan" else ls(a)


if __name__ == "__main__":
    sys.exit(main())
