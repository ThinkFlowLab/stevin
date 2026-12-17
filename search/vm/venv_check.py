#!/usr/bin/env python3
"""What the embedding service's venv holds (hosted/leansearch-worker.sh, after it installs torch): the versions, and
with --gpu the GPU, its compute capability and a product in float16 on it, which says whether the wheels carry kernels
for it.

    <venv>/bin/python venv_check.py [--gpu]"""

import sys

import numpy
import torch
import transformers

if __name__ == "__main__":
    if "--gpu" in sys.argv[1:]:
        print("torch", torch.__version__, "cuda", torch.version.cuda, "transformers", transformers.__version__,
              "numpy", numpy.__version__, "gpu", torch.cuda.get_device_name(0), torch.cuda.get_device_capability(0))
        x = torch.ones(64, 64, device="cuda", dtype=torch.float16)
        print("float16 on the GPU:", float((x @ x)[0, 0]))
    else:
        print("torch", torch.__version__, "transformers", transformers.__version__, "numpy", numpy.__version__,
              "threads", torch.get_num_threads())
