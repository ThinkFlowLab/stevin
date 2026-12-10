"""Voice for the Chair (server/speech.py): a recording kept beside the page's log, transcribed by the [speech]
endpoint and answered to the browser, nothing rewriting it (no condensing); the Chair reads it as a
transcript; the proxy meters a transcription's cost; the `say` that carries it."""

import io
import json
import wave

import pytest
from aiohttp import web

from server.app import make_app
from server.store import validate


def wav(seconds=0.5, rate=16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"\0\0" * int(seconds * rate))
    return buf.getvalue()


@pytest.fixture
async def asr(aiohttp_server):
    seen = []

    async def transcriptions(request):
        form = await request.post()
        seen.append({"model": form["model"], "language": form.get("language"), "bytes": len(form["file"].file.read())})
        if form["model"] == "broken":
            return web.json_response({"error": {"message": "Invalid or unsupported audio file."}}, status=400)
        return web.json_response({"text": " for all n in N, n squared plus n is even", "usage": {"type": "duration", "seconds": 1}})
    app = web.Application()
    app.router.add_post("/v1/audio/transcriptions", transcriptions)
    server = await aiohttp_server(app)
    return server, seen


def page_app(tmp_path, url, model="whisper-large-v3-turbo"):
    return make_app(pages_root=tmp_path, recogniser={}, speech_cfg={"url": url, "model": model, "language": "en", "timeout_s": 5})


async def test_a_recording_is_kept_and_transcribed_and_nothing_rewrites_it(aiohttp_client, asr, tmp_path):
    server, seen = asr
    client = await aiohttp_client(page_app(tmp_path, f"http://127.0.0.1:{server.port}/v1"))
    r = await client.post("/api/pages/t/1/speech", data=wav(), headers={"Content-Type": "audio/wav"})
    body = await r.json()
    assert r.status == 200, body
    assert body["transcript"] == "for all n in N, n squared plus n is even" and "condensed" not in body
    assert seen == [{"model": "whisper-large-v3-turbo", "language": "en", "bytes": len(wav())}]
    kept = tmp_path / "t" / "1.audio"
    assert (kept / f"{body['audioId']}.wav").read_bytes() == wav()
    assert json.loads((kept / f"{body['audioId']}.json").read_text())["transcript"] == body["transcript"]   # the bench builds itself


async def test_a_failed_transcription_says_so_and_keeps_the_recording(aiohttp_client, asr, tmp_path):
    server, _ = asr
    client = await aiohttp_client(page_app(tmp_path, f"http://127.0.0.1:{server.port}/v1", model="broken"))
    r = await client.post("/api/pages/t/1/speech", data=wav())
    body = await r.json()
    assert r.status == 502 and "Invalid" in body["error"] and (tmp_path / "t" / "1.audio" / f"{body['audioId']}.wav").exists()


async def test_not_a_wav_and_no_endpoint_are_refused(aiohttp_client, tmp_path):
    client = await aiohttp_client(page_app(tmp_path, "http://127.0.0.1:9/v1"))
    assert (await client.post("/api/pages/t/1/speech", data=b"OggS" + b"\0" * 100)).status == 400
    bare = make_app(pages_root=tmp_path, recogniser={}, speech_cfg={})
    client2 = await aiohttp_client(bare)
    assert (await client2.post("/api/pages/t/1/speech", data=wav())).status == 503


def test_the_chair_reads_a_spoken_message_as_its_transcript():
    """A condensing turn can put its prompt's examples ("∀ n ∈ ℕ, n² + n ≤ ∑ (c17, d28, n6, q2)") before a spoken
    problem and drop the instruction at its end. The Chair reads the transcript, told that it is one, and an older
    message's condensed text is set aside for its transcript."""
    from agents import chair
    heard = ("So I have this problem here. There are 2026 integers greater than 1 written on a blackboard. "
             "I want you to write it down as I told you, as a definition and a claim.")
    old = {"id": "sy-1", "type": "say", "source": "voice", "text": "∀ n ∈ ℕ, n² + n ≤ ∑ (c17, d28, n6, q2) → 2026 integers",
           "transcript": heard, "condensed": "∀ n ∈ ℕ, n² + n ≤ ∑ (c17, d28, n6, q2) → 2026 integers", "seq": 2}
    msgs = chair.turn_messages([], {"claims": []}, [], [old], page_calls=6)
    assert f"The mathematician says now:\n(spoken) {heard}" in msgs[1]["content"] and "c17" not in msgs[1]["content"]
    assert "A message marked (spoken) is a speech recogniser's transcript" in msgs[0]["content"]
    typed = {"id": "sy-2", "type": "say", "source": "keyboard", "text": "Is c1 right?", "seq": 3}
    assert chair.said(typed) == "Is c1 right?" and "(spoken) " + heard in chair.thread_block([old, typed])


def test_the_proxy_meters_a_transcription_by_its_cost(monkeypatch, tmp_path):
    """OpenRouter's reply to a transcription, as it comes: seconds and cost, no tokens."""
    import importlib
    import sys
    monkeypatch.setenv("UPSTREAM", "https://openrouter.ai/api")          # the proxy reads its configuration at import
    monkeypatch.setenv("API_TOKEN", "test-not-a-key")
    monkeypatch.setenv("STATE_PATH", str(tmp_path / "state.json"))
    sys.modules.pop("proxy.broker", None)
    usage_from = importlib.import_module("proxy.broker").usage_from
    u = usage_from({"text": "…", "usage": {"seconds": 9.501, "cost": 0.0000712575}})
    assert u["cost"] == pytest.approx(0.0000712575) and u["input"] == 0 and u["output"] == 0


@pytest.mark.parametrize("audio, ok", [("au-1791204491000-ab12", True), ("../../etc/passwd", False), ("au-x", False)])
def test_a_say_names_its_recording_by_id(audio, ok):
    ev = {"type": "say", "id": "sy-1", "text": "for all n", "source": "voice", "transcript": "for all n", "audio": audio}
    assert (validate(ev) is None) == ok


async def test_without_consent_speech_goes_nowhere_outside_and_says_so(aiohttp_client, tmp_path, monkeypatch):
    """Invariant 6: no consent to speech and no Whisper of the author's: refused before the recording is kept."""
    p = tmp_path / "consent.toml"
    p.write_text("[consent]\nspeech = false\n")
    monkeypatch.setenv("CONSENT_FILE", str(p))
    app = make_app(pages_root=tmp_path, recogniser={}, speech_cfg={"url": "http://127.0.0.1:9/v1", "model": "m", "controlled": False})
    client = await aiohttp_client(app)
    r = await client.post("/api/pages/t/1/speech", data=wav())
    body = await r.json()
    assert r.status == 503 and body["off"] == "speech" and body["error"].startswith("No locally hosted speech recognition")
    assert not list(tmp_path.rglob("*.wav"))
