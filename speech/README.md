# speech/

Speech to text for voice (`doc/spec/2-page/voice.md`) on a GPU machine the author controls: the way to voice when
speech may not leave the author's machines. None is configured by default, so without the speech consent voice is off.

- `vm/docker-compose.yml`, `vm/Dockerfile`: Whisper large-v3 (MIT) on vLLM's official image with its audio extras
  (av, scipy, soundfile, soxr, mistral_common[audio]: vLLM 0.29.0's own `audio` extra, which its image leaves out),
  OpenAI-compatible `/v1/audio/transcriptions` on the machine's loopback port 8003, at 20 % of the GPU. Weights from the
  machine's Hugging Face cache.
- Deployed by copying `vm/` to `~/stevin-speech/` on the machine and `docker compose build && docker compose up -d` there;
  then `[speech.local] url` in `config/endpoints.local.toml` names it (through an SSH tunnel if the workspace runs
  elsewhere).

The laptop's side is `server/speech.py` (keep, transcribe) and `client/voice.js` (push to talk, WAV). The
endpoint is `[speech]` in `config/endpoints.toml`; a Tier 2 install names OpenRouter through the proxy instead.
