"""A model service's catalogue as rows: what the gear's dialog lists (through the proxy, server/app.catalogue_route) and
what setup's model picker lists (server/model_picker.py), which reads the service directly, before the proxy runs.
Standard library only, beside server/store's pattern of a model's id."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from server.store import MODEL_ID

TIMEOUT_S = 20
ANTHROPIC_VERSION = "2023-06-01"


def trim(data: dict) -> list[dict]:
    """A /models reply (every upstream's through the proxy, proxy/upstreams.py, or one service's own) to rows: id, name,
    context, dollars per million tokens in and out, whether the model takes a reasoning effort, whether its reasoning
    cannot be turned off (`mandatory`: the short turns then run at its lowest effort, agents/llm.py), whether it reads
    images (`vision`), its maker (the id's part before `/`), and the upstream it is reached through with that upstream's
    kind. `reasoning` and `vision` are what the catalogue says, None when it does not (OpenAI's own catalogue lists no
    parameters): never guessed. Ids the record would refuse (server/store.MODEL_ID) are left out, and OpenRouter's
    `:batch` variants, which its chat endpoint refuses ("cannot be used with the chat/completions endpoint"), while every
    agent call is a chat."""
    def per_m(v):
        try:
            return round(float(v) * 1e6, 4)
        except (TypeError, ValueError):
            return None
    out = []
    for m in (data or {}).get("data") or []:
        mid = str(m.get("id") or "")
        if not MODEL_ID.match(mid) or len(mid) > 100 or mid.endswith(":batch"):
            continue
        p = m.get("pricing") or {}
        up = m.get("stevin") if isinstance(m.get("stevin"), dict) else {}
        kind = str(up.get("kind") or "openrouter")
        modalities = (m.get("architecture") or {}).get("input_modalities")
        bare = mid.split(":", 1)[1] if ":" in mid.split("/", 1)[0] else mid      # `local:Qwen/…`: the maker after the upstream
        out.append({"id": mid, "name": str(m.get("name") or m.get("display_name") or mid)[:120], "context": m.get("context_length"),
                    "in": per_m(p.get("prompt")), "out": per_m(p.get("completion")),
                    "reasoning": ("reasoning" in m["supported_parameters"]) if isinstance(m.get("supported_parameters"), list) else None,
                    "mandatory": bool((m.get("reasoning") or {}).get("mandatory")),
                    "vision": ("image" in modalities) if isinstance(modalities, list) else None,
                    "maker": bare.split("/", 1)[0] if "/" in bare else "",
                    "upstream": str(up.get("upstream") or ""), "kind": kind})
    return sorted(out, key=lambda x: x["id"])


def request(url: str, kind: str, key: str | None) -> tuple[str, dict]:
    """The GET of a service's model list and its headers. OpenRouter's list is public: no key is sent to it. OpenAI's
    and Anthropic's lists ask for the key, in the header each of them reads."""
    headers = {"Accept": "application/json", "User-Agent": "stevin-setup"}
    if kind == "anthropic" and key:
        headers |= {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}
    elif kind != "openrouter" and key:
        headers["Authorization"] = "Bearer " + key
    return url.rstrip("/") + "/models", headers


def sends_key(kind: str) -> bool:
    return kind != "openrouter"


def fetch(url: str, kind: str, key: str | None, *, opener=urllib.request.urlopen) -> dict:
    """The service's /models reply as JSON; raises OSError (urllib's errors are) or ValueError on a reply that is not."""
    u, headers = request(url, kind, key)
    with opener(urllib.request.Request(u, headers=headers), timeout=TIMEOUT_S) as r:
        data = json.loads(r.read() or b"{}")
    if not isinstance(data, dict):
        raise ValueError("the model list is not a JSON object")
    return data


def key_request(url: str, kind: str, key: str) -> tuple[str, dict]:
    """The GET that tells whether a service takes this key, and its headers: OpenRouter's own key route (its model list
    is public and would take any key), else the model list, which OpenAI and Anthropic answer only with a key."""
    if kind == "openrouter":
        return url.rstrip("/") + "/key", {"Accept": "application/json", "User-Agent": "stevin-setup",
                                          "Authorization": "Bearer " + key}
    return request(url, kind, key)


def check_key(url: str, kind: str, key: str, *, opener=urllib.request.urlopen) -> tuple[bool | None, str]:
    """(True, "") when the service takes the key; (False, why) when it refuses it (HTTP 401 or 403); (None, why) when
    the service could not be asked, which says nothing about the key."""
    u, headers = key_request(url, kind, key)
    try:
        with opener(urllib.request.Request(u, headers=headers), timeout=TIMEOUT_S):
            return True, ""
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, f"HTTP {e.code}"
        return None, f"HTTP {e.code}"
    except OSError as e:
        return None, str(getattr(e, "reason", e))


# ---- the speech model: which spelling the service transcribes with ------------------------------------------------
# A service's model list does not answer this: OpenRouter's lists no transcription model although it transcribes with
# OpenAI's. So a second of silence is sent to /audio/transcriptions under each spelling until one is taken.

def silence(seconds: float = 1.0, rate: int = 16000) -> bytes:
    """A WAV of silence, mono, 16-bit: what the check sends, so that nothing of the mathematician's leaves."""
    import io
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\0\0" * int(seconds * rate))
    return buf.getvalue()


def spellings(*models: str) -> list[str]:
    """The names to try for a speech model, in order: each as written, then without its maker in front
    (`openai/gpt-transcribe`, `gpt-transcribe`), for a service that names its own models without one."""
    out: list[str] = []
    for m in models:
        for name in (m, m.split("/", 1)[1] if "/" in m else ""):
            if name and name not in out:
                out.append(name)
    return out


def transcription_request(url: str, key: str, model: str, audio: bytes) -> urllib.request.Request:
    """A POST of `audio` to the service's OpenAI-compatible /audio/transcriptions, multipart, with the key as a bearer."""
    boundary = "stevin-" + "0" * 8
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="model"\r\n\r\n{model}\r\n'.encode(),
             f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="silence.wav"\r\n'
             f"Content-Type: audio/wav\r\n\r\n".encode() + audio + b"\r\n",
             f"--{boundary}--\r\n".encode()]
    return urllib.request.Request(url.rstrip("/") + "/audio/transcriptions", data=b"".join(parts), method="POST",
                                  headers={"Content-Type": f"multipart/form-data; boundary={boundary}",
                                           "Accept": "application/json", "User-Agent": "stevin-setup",
                                           "Authorization": "Bearer " + key})


def check_speech(url: str, kind: str, key: str, models: list[str], *,
                 opener=urllib.request.urlopen) -> tuple[str | None, str]:
    """(the spelling the service transcribes with, "") for the first of `models` it takes; ("", why) when it offers
    none of them; (None, why) when it could not be asked, which says nothing about the model. Anthropic has no speech
    recognition, so it is not asked."""
    if kind == "anthropic":
        return "", "it has no speech recognition"
    audio = silence()
    for m in models:
        try:
            with opener(transcription_request(url, key, m, audio), timeout=TIMEOUT_S):
                return m, ""
        except urllib.error.HTTPError as e:
            if e.code in (400, 404, 422):          # this name is not a model of the service's: the next spelling
                continue
            return None, f"HTTP {e.code}"
        except OSError as e:
            return None, str(getattr(e, "reason", e))
    return "", f"it knows none of {', '.join(models)}"


# ---- prices from a model service's own price page --------------------------------------------------------------------
# OpenAI's and Anthropic's model lists carry no prices, and their replies report no cost; each publishes its prices as a
# Markdown page. The page, and the heading of the section whose first table holds the standard prices per million tokens:
PRICE_PAGES = {
    "anthropic": ("https://platform.claude.com/docs/en/about-claude/pricing.md", "Model pricing"),
    "openai": ("https://developers.openai.com/api/docs/pricing.md", "Standard pricing data"),
}
_INPUT = re.compile(r"^(base |short context )?input( tokens)?$", re.I)
_OUTPUT = re.compile(r"^(short context )?output( tokens)?$", re.I)
_DOLLARS = re.compile(r"\$\s*([0-9]+(?:\.[0-9]+)?)")


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _model_name(cell: str) -> str:
    """A table's model cell as a name: links to their text, footnotes and parentheses dropped, spaces collapsed."""
    cell = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", cell)
    cell = re.sub(r"<sup>.*?</sup>", "", cell)
    cell = re.sub(r"\([^)]*\)", "", cell)
    return " ".join(cell.split()).lower()


def page_prices(markdown: str, heading: str) -> dict[str, tuple[float, float]]:
    """{model name, lowercase: (input, output) dollars per million tokens} from every table of the section under
    `heading`, up to the next heading of the same or a higher level. A table's columns are found by their headings
    ("Base input tokens", "Short context input", "Input"; "Output tokens", "Output"), never by their place; a row
    without a price in either is left out."""
    lines = markdown.splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.lstrip("#").strip().lower() == heading.lower() and ln.startswith("#")),
                 None)
    if start is None:
        return {}
    level = len(lines[start]) - len(lines[start].lstrip("#"))
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith("#") and len(lines[i]) - len(lines[i].lstrip("#")) <= level), len(lines))
    out: dict[str, tuple[float, float]] = {}
    i = start + 1
    while i < end:
        if not (lines[i].lstrip().startswith("|") and i + 1 < end and set(lines[i + 1].replace("|", "").strip()) <= set(":- ")):
            i += 1
            continue
        head = _cells(lines[i])
        cin = next((j for j, h in enumerate(head) if _INPUT.match(h)), None)
        cout = next((j for j, h in enumerate(head) if _OUTPUT.match(h)), None)
        i += 2
        while i < end and lines[i].lstrip().startswith("|"):
            row = _cells(lines[i])
            i += 1
            if cin is None or cout is None or len(row) <= max(cin, cout):
                continue
            a, b = _DOLLARS.search(row[cin]), _DOLLARS.search(row[cout])
            name = _model_name(row[0])
            if a and b and name and name not in out:
                out[name] = (float(a.group(1)), float(b.group(1)))
    return out


def with_page_prices(rows: list[dict], prices: dict[str, tuple[float, float]]) -> list[dict]:
    """The rows with `in` and `out` from the price page where the list gave none: a row matches by its id (OpenAI's
    page names ids; an id dated at its end, `-YYYY-MM-DD`, by the id before the date) or by its name (Anthropic's page
    names models as their `display_name`)."""
    out = []
    for r in rows:
        if r.get("in") is None and r.get("out") is None:
            mid = r["id"].lower()
            got = prices.get(mid) or prices.get(re.sub(r"-\d{4}-\d{2}-\d{2}$", "", mid)) or prices.get(_model_name(r.get("name") or ""))
            if got:
                r = {**r, "in": got[0], "out": got[1], "priced_from": "page"}
        out.append(r)
    return out


def fetch_page(url: str, *, opener=urllib.request.urlopen) -> str:
    """A price page's Markdown; raises OSError (urllib's errors are)."""
    req = urllib.request.Request(url, headers={"Accept": "text/markdown, text/plain", "User-Agent": "stevin-setup"})
    with opener(req, timeout=TIMEOUT_S) as r:
        return r.read().decode("utf-8", "replace")
