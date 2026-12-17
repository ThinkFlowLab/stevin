#!/usr/bin/env python3
"""A model from Hugging Face into the cache HF_HOME names, and where it went: run where huggingface_hub is installed
(the vLLM image, by search/vm/deploy.sh; the embedding venv, by hosted/leansearch-worker.sh).

    python3 hf_download.py <model id>"""

import sys

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    from huggingface_hub import snapshot_download
    print("at", snapshot_download(sys.argv[1]))
