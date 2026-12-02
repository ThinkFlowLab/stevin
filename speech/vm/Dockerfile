# vLLM's official image has no audio extras ("Please install vllm[audio]"). These are its `audio` extra as vLLM 0.29.0 lists
# it (importlib.metadata.requires("vllm")): av, scipy, soundfile, soxr, mistral_common[audio]; nothing else changed.
FROM vllm/vllm-openai:v0.29.0
RUN pip install --no-cache-dir av scipy soundfile soxr "mistral_common[audio]"
