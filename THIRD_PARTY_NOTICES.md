# Third-party notices

Stevin is licensed under Apache-2.0 (`LICENSE`). This file lists every upstream work Stevin carries, installs, builds,
pulls or calls, with how it reaches the user, its licence, and how that licence stands with Apache-2.0. Each licence is
read from the upstream's own licence file or official page at the URL given, or, for a Python package, from the
metadata of the installed distribution (`License-Expression`, `License` or the licence classifier, and the licence
file in its `dist-info`). Everything here was checked on 2026-11-18.

How a work reaches the user:

- **in this repository**: the file is in the tree and is redistributed with Stevin;
- **installed at setup**: `./stevinctl setup` or `uv sync` fetches it from its upstream onto the user's machine; Stevin does
  not redistribute it;
- **built at setup**: cloned from its upstream and built on the user's machine (`kernel/tools/setup.sh`);
- **pulled image**: a container image pulled from its registry by its tag or digest;
- **search machine**: fetched or built on the machine that runs the search services (`search/vm/deploy.sh`), never on
  the workspace's machine and never redistributed;
- **service**: a remote service Stevin sends requests to, with the consent of the installation's author.

## 1. In this repository

| Work | Where | Licence | With Apache-2.0 |
|---|---|---|---|
| KaTeX 0.18.7: module, stylesheet and woff2 fonts | `client/vendor/katex/` | MIT, its `LICENSE` beside it ([KaTeX/KaTeX](https://github.com/KaTeX/KaTeX/blob/main/LICENSE); fonts: [KaTeX/katex-fonts](https://github.com/KaTeX/katex-fonts/blob/master/LICENSE), MIT) | compatible; its notice is kept beside it |
| perfect-freehand | `client/vendor/perfect-freehand.mjs` | MIT, its licence in `client/vendor/perfect-freehand.LICENSE` ([steveruizok/perfect-freehand](https://github.com/steveruizok/perfect-freehand/blob/main/LICENSE)) | compatible; its notice is kept beside it |
| Lean's input-method table, `abbreviations.json` of vscode-lean4 0.0.240 | `client/vendor/lean-abbreviations.json` | Apache-2.0, its licence in `client/vendor/lean-abbreviations.LICENSE` ([leanprover/vscode-lean4](https://github.com/leanprover/vscode-lean4/blob/master/LICENSE)); the repository has no `NOTICE` file | same licence |
| Hershey fonts, Roman simplex and Greek simplex, glyph data | `sandbox/stevindraw/stevindraw_font.py` | data of A. V. Hershey (U.S. National Bureau of Standards, 1967), use unrestricted with the origin acknowledged; taken from the Hershey-Fonts 2.1.0 package, MIT ([apshu/HersheyFonts](https://github.com/apshu/HersheyFonts/blob/master/LICENSE)); its notice is at the end of this file | compatible |
| The model vendors' logos | `client/vendor/logos/` | trademarks of their vendors, used only to say which vendor a model is from (`client/vendor/logos/README.md`); no licence was given with them | not a licence question: redistributed as trademarks, each naming its own vendor |

## 2. Python packages of the workspace (`uv.lock`)

Installed at setup from PyPI by `uv sync`. *Runtime* is what the workspace imports; *dev* is the test suite and the
linter only.

| Package | Version | Use | Licence | With Apache-2.0 |
|---|---|---|---|---|
| aiohappyeyeballs | 2.7.1 | runtime | PSF-2.0 | compatible |
| aiohttp | 3.14.3 | runtime | Apache-2.0 AND MIT (llhttp vendored, MIT) | compatible |
| aiosignal | 1.4.0 | runtime | Apache-2.0 | same licence |
| attrs | 26.1.0 | runtime | MIT | compatible |
| fonttools | 4.65.0 | runtime | MIT | compatible |
| frozenlist | 1.8.0 | runtime | Apache-2.0 | same licence |
| idna | 3.19 | runtime | BSD-3-Clause | compatible |
| markdown-it-py | 4.3.0 | runtime | MIT | compatible |
| mdurl | 0.1.2 | runtime | MIT | compatible |
| multidict | 6.8.0 | runtime | Apache-2.0 | same licence |
| pillow | 12.3.0 | runtime | MIT-CMU | compatible |
| propcache | 0.5.2 | runtime | Apache-2.0 (ships a `NOTICE`) | same licence; Stevin does not redistribute it |
| pypdf | 6.18.1 | runtime | BSD-3-Clause | compatible |
| segno | 1.6.6 | runtime | BSD-3-Clause | compatible |
| typing-extensions | 4.16.0 | runtime, Python below 3.13 only | PSF-2.0 | compatible |
| yarl | 1.24.5 | runtime | Apache-2.0 (ships a `NOTICE`) | same licence; Stevin does not redistribute it |
| colorama | 0.4.6 | dev, Windows only | BSD-3-Clause (PyPI classifier; not installed here) | compatible |
| iniconfig | 2.3.0 | dev | MIT | compatible |
| packaging | 26.3 | dev | Apache-2.0 OR BSD-2-Clause | compatible |
| pluggy | 1.6.0 | dev | MIT | compatible |
| pygments | 2.21.0 | dev | BSD-2-Clause | compatible |
| pytest | 9.1.1 | dev | MIT | compatible |
| pytest-aiohttp | 1.1.1 | dev | Apache-2.0 | same licence |
| pytest-asyncio | 1.4.0 | dev | Apache-2.0 | same licence |
| ruff | 0.14.3 | dev | MIT | compatible |

## 3. Python packages of the sandbox (`sandbox/uv.lock`)

Installed at setup from PyPI into a venv of their own (`sandbox/.venv`), which only the programs a model writes import;
no Stevin module imports them.

| Package | Version | Licence | With Apache-2.0 |
|---|---|---|---|
| contourpy | 1.4.0 | BSD-3-Clause | compatible |
| cycler | 0.12.1 | BSD-3-Clause | compatible |
| cypari2 | 2.2.4 | **GPL-2.0-or-later** | copyleft; not combined with Stevin's code, not redistributed |
| cysignals | 1.12.6 | **LGPL-3.0-or-later** | weak copyleft; not combined with Stevin's code, not redistributed |
| fonttools | 4.65.0 | MIT | compatible |
| galois | 0.4.11 | MIT | compatible |
| gmpy2 | 2.3.1 | **LGPL-3.0-or-later** | weak copyleft; not combined with Stevin's code, not redistributed |
| kiwisolver | 1.5.1 | BSD-3-Clause | compatible |
| llvmlite | 0.49.0 | BSD-2-Clause AND Apache-2.0 WITH LLVM-exception | compatible |
| matplotlib | 3.11.2 | the Matplotlib licence (PSF-style) | compatible |
| more-itertools | 11.1.0 | MIT | compatible |
| mpmath | 1.3.0 | BSD-3-Clause | compatible |
| networkx | 3.6.1 | BSD-3-Clause | compatible |
| numba | 0.67.0 | BSD-2-Clause | compatible |
| numpy | 2.5.3 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | compatible |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause | compatible |
| pillow | 12.3.0 | MIT-CMU | compatible |
| primecountpy | 0.2.1 | **GPL-2.0** (its `LICENSE` file; no "or later" in its metadata) | copyleft; not combined with Stevin's code, not redistributed |
| pyparsing | 3.3.2 | MIT | compatible |
| pypdf | 6.19.0 | BSD-3-Clause | compatible |
| pypdfium2 | 5.14.0 | BSD-3-Clause, Apache-2.0, and its dependencies' licences (CC-BY-4.0 among them) | compatible |
| python-dateutil | 2.9.0.post0 | Apache-2.0 OR BSD-3-Clause | compatible |
| python-flint | 0.9.0 | MIT AND **LGPL-3.0-or-later** (FLINT 3.6.0, GMP 6.3.0 and MPFR 4.2.2 bundled in the wheel) | weak copyleft; not combined with Stevin's code, not redistributed |
| python-sat | 1.9.dev15 | MIT | compatible |
| scipy | 1.18.1 | BSD-3-Clause | compatible |
| six | 1.17.0 | MIT | compatible |
| sympy | 1.14.0 | BSD-3-Clause | compatible |
| typing-extensions | 4.16.0 | PSF-2.0 | compatible |
| z3-solver | 5.1.0.0 | MIT | compatible |

## 4. Lean, Mathlib and the Lake packages

The toolchain is installed at setup by elan; Mathlib and the packages it requires are fetched at setup at the
revisions of `hosted/mathlib-manifest-v4.35.0.json` (`kernel/lean/lake-manifest.json` points at them by path).

| Work | Revision | Licence | With Apache-2.0 |
|---|---|---|---|
| Lean 4 ([leanprover/lean4](https://github.com/leanprover/lean4/blob/master/LICENSE)), with `lake comparator` from v4.35.0 | `leanprover/lean4:v4.35.0` | Apache-2.0 | same licence |
| elan ([leanprover/elan](https://github.com/leanprover/elan/blob/master/LICENSE)) | latest release | Apache-2.0 | same licence |
| Mathlib ([leanprover-community/mathlib4](https://github.com/leanprover-community/mathlib4/blob/master/LICENSE)) | v4.35.0 | Apache-2.0 | same licence |
| Batteries ([leanprover-community/batteries](https://github.com/leanprover-community/batteries/blob/main/LICENSE)) | manifest | Apache-2.0 | same licence |
| Qq ([leanprover-community/quote4](https://github.com/leanprover-community/quote4/blob/master/LICENSE)) | manifest | Apache-2.0 | same licence |
| Aesop ([leanprover-community/aesop](https://github.com/leanprover-community/aesop/blob/master/LICENSE)) | manifest | Apache-2.0 | same licence |
| ProofWidgets ([leanprover-community/ProofWidgets4](https://github.com/leanprover-community/ProofWidgets4/blob/main/LICENSE)) | manifest | Apache-2.0 | same licence |
| importGraph ([leanprover-community/import-graph](https://github.com/leanprover-community/import-graph/blob/main/LICENSE)) | manifest | Apache-2.0 | same licence |
| LeanSearchClient ([leanprover-community/LeanSearchClient](https://github.com/leanprover-community/LeanSearchClient/blob/main/LICENSE)) | manifest | Apache-2.0 | same licence |
| plausible ([leanprover-community/plausible](https://github.com/leanprover-community/plausible/blob/main/LICENSE)) | manifest | Apache-2.0 | same licence |
| Cli ([leanprover/lean4-cli](https://github.com/leanprover/lean4-cli/blob/main/LICENSE)) | v4.35.0 | MIT | compatible |

## 5. Tools built or installed at setup

| Tool | How | Licence | With Apache-2.0 |
|---|---|---|---|
| comparator ([leanprover/comparator](https://github.com/leanprover/comparator/blob/master/LICENSE)) | built at setup, for re-checks on v4.34.1 | Apache-2.0 | same licence |
| lean4export ([leanprover/lean4export](https://github.com/leanprover/lean4export/blob/master/LICENSE)) | built at setup with comparator | Apache-2.0 | same licence |
| nanoda_lib ([ammkrn/nanoda_lib](https://github.com/ammkrn/nanoda_lib/blob/master/LICENSE)) | built at setup (`cargo build`) | Apache-2.0 | same licence |
| landrun ([zouuup/landrun](https://github.com/Zouuup/landrun/blob/main/LICENSE)) | `go install` at setup | MIT | compatible |
| bubblewrap ([containers/bubblewrap](https://github.com/containers/bubblewrap/blob/main/LICENSE)) | the system's package, which `lake comparator` needs | **LGPL-2.0-or-later** (its `LICENSE` is the LGPL 2.1 text) | weak copyleft; a separate program the user installs, not redistributed |
| Go and Rust toolchains | the user's own, to build landrun and nanoda_lib | BSD-3-Clause (Go); MIT OR Apache-2.0 (Rust) | build tools only |

## 6. Container images

| Image | How | Licence | With Apache-2.0 |
|---|---|---|---|
| `sagemath/sagemath`, pinned by digest (`sandbox/Dockerfile`), with GAP, PARI/GP, Maxima and Singular | pulled image, by `./stevinctl setup sage` | Sage: **GPL-3.0** as a whole, its own library GPL-2.0-or-later ([COPYING.txt](https://github.com/sagemath/sage/blob/develop/COPYING.txt)); GAP: **GPL-2.0-or-later** ([gap-system.org](https://www.gap-system.org/Download/copyright.html)); PARI/GP: **GPL-2.0-or-later** ([pari.math.u-bordeaux.fr](https://pari.math.u-bordeaux.fr/)); Maxima: **GPL** ([maxima.sourceforge.io](https://maxima.sourceforge.io/)); Singular: **GPL-2.0 or GPL-3.0** ([COPYING](https://github.com/Singular/Singular/blob/spielwiese/COPYING)) | copyleft; separate programs in a container, not combined with Stevin's code, not redistributed |
| `vllm/vllm-openai:v0.29.0` ([vllm-project/vllm](https://github.com/vllm-project/vllm/blob/main/LICENSE)) | pulled image, on the speech machine (`speech/vm/`) and the search machine | Apache-2.0 (vLLM); the image carries further components under their own licences, not checked here | same licence for vLLM; not redistributed |

## 7. Search services, their data and models

| Work | How | Licence | With Apache-2.0 |
|---|---|---|---|
| Loogle ([nomeata/loogle](https://github.com/nomeata/loogle/blob/master/LICENSE)) | search machine, built from source | Apache-2.0 | same licence |
| The zbMATH Open Knowledge Graph dump ([doi:10.5281/zenodo.21497975](https://zenodo.org/records/21497976)) | search machine, downloaded and indexed for the zbMATH mirror | CC-BY-4.0 (the Zenodo record) | data, not combined with the code; attribution is owed where its records are shown |
| The zbMATH Open API (`api.zbmath.org`), reviews the Librarian keeps with a locator | service | CC-BY-SA-4.0: "All data are allowed to be used under a CC-BY-SA 4.0 license" (the API's terms and conditions, June 2021, §2(2), https://static.zbmath.org/legal/api-terms-and-conditions.html, read 2026-11-19); the same terms ask that the entries' notices are kept with any extraction | data, kept with its licence in the user's own records, not redistributed with Stevin |
| LeanSearch's published descriptions, `FrenzyMath/lsv2-mathlib-v4.28.0-rc1-jsonl` ([Hugging Face](https://huggingface.co/datasets/FrenzyMath/lsv2-mathlib-v4.28.0-rc1-jsonl)) | search machine, one download into the self-hosted LeanSearch index | Apache-2.0 (the dataset card) | same licence |
| Qwen3-Embedding-8B ([Hugging Face](https://huggingface.co/Qwen/Qwen3-Embedding-8B)) | search machine, weights pulled for the self-hosted LeanSearch | Apache-2.0 (the model card) | same licence; not redistributed |
| LeanSearch, the public service (`leansearch.net`) | service, through the egress gateway | the page states no terms of use or licence (checked 2026-11-18); its code, [frenzymath/LeanSearch](https://github.com/frenzymath/LeanSearch/blob/main/LICENSE), is Apache-2.0 | a service; nothing of it is redistributed |
| NaturalProofs, `naturalproofs_proofwiki.json` ([Zenodo 4902044](https://zenodo.org/records/4902044)) | installed at setup (`corpus/names/`, the index of named theorems) | the record: CC-BY-4.0; its code ([wellecks/naturalproofs](https://github.com/wellecks/naturalproofs/blob/master/LICENSE.txt)): MIT; its entries are ProofWiki's, published under **CC-BY-SA-3.0** ([ProofWiki:Copyrights](https://proofwiki.org/wiki/ProofWiki:Copyrights)) | data, not relicensable and kept out of the repository; each entry shown carries its licence (`corpus/names.py`) |
| Whisper large-v3 ([Hugging Face](https://huggingface.co/openai/whisper-large-v3)) | weights pulled on the speech machine (`speech/vm/`) | Apache-2.0 (the model card); the code, [openai/whisper](https://github.com/openai/whisper/blob/main/LICENSE), MIT | not redistributed |
| Qwen3-VL-8B-Instruct ([Hugging Face](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct)) | weights pulled by a self-hosted recogniser, when one is configured (`config/endpoints.toml`, commented out) | Apache-2.0 (the model card) | not redistributed |

The hosted models reached through the metering proxy are services under their providers' terms; nothing of them is
redistributed and no licence of theirs bears on Stevin's code.

## 8. A hosted installation's own tools

| Tool | How | Licence | With Apache-2.0 |
|---|---|---|---|
| Caddy ([caddyserver/caddy](https://github.com/caddyserver/caddy/blob/master/LICENSE)) | downloaded release, on the front (`hosted/caddy-install.sh`) and for a local front (`scripts/caddy-local.sh`) | Apache-2.0 | same licence |
| GitHub CLI ([cli/cli](https://github.com/cli/cli/blob/trunk/LICENSE)) | downloaded release, in a developer's account on the worker (`hosted/developer-setup.sh`) | MIT | compatible |

## Notice of Hershey-Fonts 2.1.0

The glyph data in `sandbox/stevindraw/stevindraw_font.py` was taken from this package, whose licence asks for this notice:

```
MIT License

Copyright (c) 2020 apshu

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
