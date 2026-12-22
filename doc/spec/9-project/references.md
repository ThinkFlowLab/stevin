---
title: References
order: 30
---
# References

What the specification cites, grouped by the question each group answers. Web sources were accessed on 2026-09-10
unless an entry says otherwise. An entry marked "unconfirmed" could not be verified on the date given and is not
relied on. Numbers quoted from these sources anywhere in the specification are their authors' own.

## How mathematicians think

Cited by `1-overview/motivation.md`.

- Hadamard, J. *An Essay on the Psychology of Invention in the Mathematical Field.* Princeton University Press,
  1945; Dover, 1954. press.princeton.edu
- Pólya, G. *How to Solve It.* Princeton, 1945. *Mathematics and Plausible Reasoning*, 2 vols. Princeton, 1954.
  en.wikipedia.org/wiki/How_to_Solve_It
- Thurston, W. P. "On proof and progress in mathematics." Bull. AMS 30(2), 1994, 161–177. arXiv:math/9404236
- Tao, T. "There's more to mathematics than rigour and proofs." terrytao.wordpress.com (undated; the date of first
  posting is unconfirmed, 2026-09-10)
- Barany, M. J. and MacKenzie, D. "Chalk: Materials and Concepts in Mathematics Research." In Coopmans et al.
  (eds), *Representation in Scientific Practice Revisited*, MIT Press, 2014, 107–130. Preprint: sps.ed.ac.uk
  (quotations are from the preprint)
- Giaquinto, M. *Visual Thinking in Mathematics.* OUP, 2007. Review: ndpr.nd.edu
- Lakoff, G. and Núñez, R. *Where Mathematics Comes From.* Basic Books, 2000.
- Burton, L. *Mathematicians as Enquirers.* Kluwer, 2004. link.springer.com (interview count and typology
  unconfirmed, 2026-09-10)
- Byers, W. *How Mathematicians Think.* Princeton, 2007. press.princeton.edu
- Lakatos, I. *Proofs and Refutations.* CUP, 1976. cambridge.org
- Mancosu, P. (ed.) *The Philosophy of Mathematical Practice.* OUP, 2008. De Toffoli, S. and Mancosu, P. "The
  Philosophy of Mathematical Practice." Stanford Encyclopedia of Philosophy. plato.stanford.edu
- Carter, J. "Diagrams and Proofs in Analysis." International Studies in the Philosophy of Science 24(1), 2010,
  1–14. doi:10.1080/02698590903467085
- De Toffoli, S. and Giardino, V. "Forms and Roles of Diagrams in Knot Theory." Erkenntnis 79(4), 2014, 829–842.
  doi:10.1007/s10670-013-9568-7
- Tao, T. "Mathematics in the age of AI." arXiv:2608.16753, Aug 2026.

## The running example

The sum-free problem is the example of the mockups and of several figures.

- Eberhard, S., Green, B. and Manners, F. "Sets of integers with no large sum-free subset." Ann. of Math. 180(2),
  2014, 621–652. arXiv:1301.4579
- Bedert, B. "Large sum-free subsets of sets of integers via L¹-estimates for trigonometric series."
  arXiv:2502.08624, Feb 2025.
- Quanta Magazine. "Graduate Student Solves Classic Problem About the Limits of Addition." 2025-05-22.
  quantamagazine.org (history: Erdős 1965, Alon and Kleitman 1990, Bourgain 1997)
- The mathematics shown in the Genius's example answer (`5-agents/genius.md`): Aistleitner, C., Berkes, I., Seip, K.
  "GCD sums from Poisson integrals and systems of dilated functions." arXiv:1210.0741, 2012 (abstract read
  2026-09-17). Gál, I. S. "A theorem concerning Diophantine approximations." Nieuw Arch. Wiskunde 23, 1949 (not
  seen; its bound is quoted from page 2 of the paper above).

## Pen interfaces and reading ink

Cited by `2-page/canvas-and-ink.md`, `2-page/regions-and-reading.md` and `2-page/voice.md`.

- LaViola, J. and Zeleznik, R. "MathPad²: a system for the creation and exploration of mathematical sketches."
  ACM TOG 23(3), 2004. cs.brown.edu
- Zeleznik, R., Bragdon, A., Adeputra, F. and Ko, H.-S. "Hands-On Math." UIST 2010. microsoft.com (final report)
- FERMAT, arXiv:2604.22774: general vision-language models tend to correct a writer's mistakes where they should
  transcribe them, which is why a reading is written as the ink stands, mistakes included (R-29).
- W3C Pointer Events, the stylus interface of the page (R-1).
- Speech to text: Whisper large-v3 where speech may not leave the mathematician's machines; whisper.cpp,
  ggml.ai/whisper.cpp; Moonshine v2, arXiv:2602.12241, for the direction of speech on the workspace's machine.

## Certificates in Lean and Mathlib

Cited by `3-statements/certificate-and-kernel.md`, `4-proof/offloaded-tasks.md` and `8-invariants/invariant-4.md`.

- Lean reference, *Validating Lean Proofs*, sections "Gold Standard: comparator and external checkers" and
  "Remaining Issues" (accessed 2026-09-11).
- `leanprover/comparator`, the judge that implements that gold standard, used up to Lean v4.34.1 and kept for
  re-checks; from Lean v4.35.0, Lean's own `lake comparator`, run with `--paranoid`, which replays the export
  with the Lean kernel, nanoda, leanchecker-paranoid, lean4lean, con-leche and con-ron.
- lean4#15289, a kernel bug through which a proof of `False` could be built on very large inputs, fixed in Lean
  v4.34.1 (nanoda was not affected); the reason the kernel requires v4.34.1 or later.
- Lean 4.29.0 release notes (per-computation axioms for `native_decide`); Lean RFC 12216.
- Mathlib docs: `Deriv.Basic`; `FunProp`; `FundThmCalculus`; `ODE.Gronwall`; `ODE.PicardLindelof`; `Polyrith`
  (retired); `Real.Pi.Bounds`; `ExponentialBounds`; `LinearCombination`.
- Interval arithmetic outside Mathlib: girving/interval; alerad/leancert; Gappa via DSLean, arXiv:2602.18657.
- Gröbner certificates from a computer algebra system: arXiv:2604.13514, Apr 2026.
- Searching for theorems in Mathlib (Loogle, LeanSearch, Moogle, LeanExplore):
  leanprover-community.github.io/blog.
- Mathlib releases: github.com/leanprover-community/mathlib4/releases.

## Formalising statements

Cited by `3-statements/sign-off.md`.

- Hirtz, T., Jafarrahmani, F., Sagueni, A., Zhou, X., Deng, W. and Zhang, L. "Sage: Formalization with Semantic
  Correction." Huawei Lagrange Center, arXiv:2609.35790, Sep 2026. The statement stage by default.
- Cornish, R., Ghinassi, I., Yeh, P.-H., Liu, S. et al. "FaithformBench." arXiv:2608.10916, Aug 2026.
- Leang, J. O. J., Li, H., Zhao, Z., Shang, X. et al. "Magenta: Closing the Loop Between Mathematical Reasoning
  and Lean Verification." arXiv:2609.11319, Sep 2026.
- Varambally, S., Voice, T., Sun, Y., Chen, Z. et al. "Hilbert: Recursively Building Formal Proofs with Informal
  Reasoning." arXiv:2509.22819, Sep 2025.
- Achim, T., Best, A., Bietti, A., Der, K. et al. "Aristotle: IMO-level Automated Theorem Proving."
  arXiv:2510.01346, Oct 2025.

## Natural-language mathematical reasoning

Cited by `1-overview/motivation.md`, `5-agents/genius.md` and `5-agents/critic-and-attack.md`. Every arXiv identifier in
this group was resolved against the arXiv API on 2026-09-17 (title, authors, date). Where the motivation quotes a
number, it is from the abstract unless a table or section is named there.

- Feng, T., Trinh, T. H., Bingham, G., Hwang, D. et al. "Towards Autonomous Mathematics Research."
  arXiv:2602.10177, Feb 2026 (Aletheia; the Erdős grading is its Table 6). Prompts and outputs:
  github.com/google-deepmind/superhuman.
- Feng, T., Trinh, T., Bingham, G., Kang, J. et al. "Semi-Autonomous Mathematics Discovery with Gemini: A Case
  Study on the Erdős Problems." arXiv:2601.22401, Jan 2026.
- Feng, T., Jung, J., Kim, S., Pagano, C. et al. "Aletheia tackles FirstProof autonomously." arXiv:2602.21201,
  Feb 2026.
- Abouzaid, M., Blumberg, A. J., Hairer, M., Kileel, J. et al. "First Proof." arXiv:2602.05192, Feb 2026.
- Abouzaid, M., Srivastava, N., Ward, R., Williams, L. "First Proof Second Batch." arXiv:2606.18119, Jun 2026 (the
  quoted sentence is from its summary of the referee reports; HTML read 2026-09-17).
- Banerjee, A. and Bhattacharjee, A. "Failure Modes of Large Language Models on Research-Level Mathematics: A
  Taxonomy and an Empirical Characterisation." arXiv:2606.24902, Jun 2026.
- Petrov, I., Dekoninck, J., Vechev, M. "BrokenMath: A Benchmark for Sycophancy in Theorem Proving with LLMs."
  arXiv:2510.04721, Oct 2025.
- Son, G., Kim, S., Arnett, C., Ko, H. et al. "Soohak." arXiv:2605.09063, May 2026.
- Dekoninck, J., Jovanović, N., Gehrunger, T., Rögnvaldsson, K. et al. "Beyond Benchmarks: MathArena as an
  Evaluation Platform for Mathematics with LLMs." arXiv:2605.00674, May 2026.
- Petrov, I., Dekoninck, J., Baltadzhiev, L., Drencheva, M. et al. "Proof or Bluff? Evaluating LLMs on 2025 USA
  Math Olympiad." arXiv:2503.21934, Mar 2025.
- Luong, T., Hwang, D., Nguyen, H. H., Ghiasi, G. et al. "Towards Robust Mathematical Reasoning" (IMO-Bench).
  arXiv:2511.01846, Nov 2025.
- Verification of natural-language proofs. Dang, X., Agarwal, R., Porto, R., Goyal, A. et al. "Escaping the
  Cognitive Well." arXiv:2602.16793, Feb 2026. Naik, A., Shabadi, G., Alur, R., Naik, M. "Do We Need Frontier
  Models to Verify Mathematical Proofs?" arXiv:2604.02450, Apr 2026. Barkallah, S., Bailey, L., Wen, K.,
  Abouzaid, M. et al. "Pseudo-Formalization for Automatic Proof Verification." arXiv:2605.20531, May 2026. Shao,
  Z., Luo, Y., Lu, C., Ren, Z. Z. et al. "DeepSeekMath-V2: Towards Self-Verifiable Mathematical Reasoning."
  arXiv:2511.22570, Nov 2025. Huang, Y. and Yang, L. F. "Winning Gold at IMO 2025 with a Model-Agnostic
  Verification-and-Refinement Pipeline." arXiv:2507.15855, Jul 2025.
- Khanmohammadi, R., Miahi, E., Kaur, S., Brugere, I. et al. "How Reliable are Confidence Estimators for Large
  Reasoning Models?" arXiv:2601.08134, Jan 2026.
- Workbenches and harnesses. Zheng, D., von Glehn, I., Zwols, Y., Beloshapka, I. et al. "AI co-mathematician:
  Accelerating mathematicians with agentic AI." arXiv:2605.06651, May 2026. Lin, H., Woodruff, D. P., Deng, Y.,
  Mao, J. et al. "Stellar Colosseum." arXiv:2609.15983, Sep 2026. Moshkov, I., Ge, S., Armstrong, G., Du, W. et
  al. "An Open Recipe for IMO Gold: Training Nemotron for Olympiad Mathematics." arXiv:2609.10712, Sep 2026.
  LM-Provers, Qu, Y., Setlur, A., Dekoninck, J. et al. "QED-Nano: Teaching a Tiny Model to Prove Hard Theorems."
  arXiv:2604.04898, Apr 2026.
- Retrieval. Alexander, L., Leonen, E., Szeto, S., Remizov, A. et al. "Semantic Search over 9 Million
  Mathematical Theorems." arXiv:2602.05216, Feb 2026 (retrieval by theorem, the granularity the Librarian needs
  for remembered steps).
- Models. DeepSeek-AI. "DeepSeek-V4: Towards Highly Efficient Million-Token Context Intelligence."
  arXiv:2606.19348. The benchmark figures in the motivation for DeepSeek-V4-Flash and Qwen3.6-27B are from the
  models' Hugging Face cards, read 2026-09-17 and unconfirmed by a second reading.

Unconfirmed on 2026-09-17: the AlphaProof paper in Nature (2025) and any publication behind OpenAI's 2025 IMO
result, neither of which could be reached and neither of which is relied on.

## Indexes and search services

Cited by `5-agents/librarian.md`, `5-agents/lemma-retriever-and-lean-tools.md` and
`7-platform/egress-and-search-services.md`.

- Welleck, S., Liu, J., Le Bras, R., Hajishirzi, H., Choi, Y., Cho, K. "NaturalProofs: Mathematical Theorem
  Proving in Natural Language." NeurIPS Datasets and Benchmarks, 2021. The ProofWiki data:
  doi:10.5281/zenodo.4632538 (record 4902044, version 2.0.0). The source of the index of named theorems.
- Mathlib's lists of named theorems: `docs/1000.yaml` (Freek Wiedijk's 1000+ theorems by Wikidata identifier),
  `100.yaml`, `undergrad.yaml`, `overview.yaml`, in the pinned checkout. leanprover-community.github.io/1000.html.
- The zbMATH Open Knowledge Graph, FIZ Karlsruhe, July 2026: doi:10.5281/zenodo.21497975 (CC BY 4.0; zbMATH
  Open's content CC BY-SA 4.0). Terms of the API and of OAI-PMH: api.zbmath.org, read on 2026-09-18 and accepted
  by the maintainers on the condition of R-72.
- TheoremSearch, UW Math AI Lab: "Semantic Search over 9 Million Mathematical Theorems", arXiv:2602.05216;
  api.theoremsearch.com, no key. Its privacy page (theoremsearch.com/privacy, read on 2026-12-17) says that it logs the
  text of a query and does not share it; it publishes no terms of use and no rate.
- Semantic Scholar's Academic Graph API: api.semanticscholar.org, the references and citations of a paper.
- Loogle, J. Breitner: github.com/nomeata/loogle (Apache-2.0), built against the pinned Mathlib.
- LeanSearch, Gao et al., "A Semantic Search Engine for Mathlib4", arXiv:2403.13310, and LeanSearch v2,
  github.com/frenzymath/LeanSearch-v2 (Apache-2.0); its published descriptions for Mathlib v4.28.0-rc1,
  FrenzyMath/lsv2-mathlib-v4.28.0-rc1-jsonl on Hugging Face (310 579 rows), reused for the declarations they
  cover; Qwen3-Embedding-8B as the embedding model.

Unconfirmed on 2026-09-18: the quality of the descriptions written by the agents' own model for the declarations
the published corpus lacks (46 960 of them; not compared by hand). OpenAlex was considered and postponed, since it
needs an API key.

## Trusting one of many providers

Cited by `6-runtime/models.md` and `6-runtime/providers.md`.

- Sarmenta, L. F. G. "Sabotage-Tolerance Mechanisms for Volunteer Computing Systems." First IEEE/ACM International
  Symposium on Cluster Computing and the Grid (CCGrid 2001), Brisbane, May 2001, 337–346.
  groups.csail.mit.edu/cag/bayanihan/papers/ccgrid01/ccgrid01.pdf, read on 2026-11-27 (the title and the author are
  the document's; the venue and the pages are researchr.org's record and the Bayanihan project's page, the document
  states neither). It defines spot-checking (a worker is given work whose correct result is known, at random), the
  blacklisting of a worker that is caught, and a worker's credibility, an estimate that grows with the spot-checks it
  has passed, used to decide how much a result must be checked again. It assumes malicious workers, a trusted master
  and work with one correct result, compared for equality. What the specification takes from it is those three ideas;
  a reply judged by itself and not by comparison, a provider tried against the most trusted one on the same prompt,
  the prompt blamed when both fail, trust that is lost in part and comes back with time, and calls routed by trust are
  not in it.
- Hayashibara, N., Défago, X., Yared, R. and Katayama, T. "The φ Accrual Failure Detector." 23rd IEEE International
  Symposium on Reliable Distributed Systems (SRDS 2004), Florianópolis, Oct 2004, 66–78. A suspicion that is a level,
  rising with evidence and falling with time, in place of a yes or no: what a provider's trust is.
- Chandra, T. D. and Toueg, S. "Unreliable Failure Detectors for Reliable Distributed Systems." Journal of the ACM
  43(2), 1996, 225–267. Detectors that may suspect a party wrongly and take it back: an arrest that can end in a
  release.
- Haeberlen, A., Kouznetsov, P. and Druschel, P. "PeerReview: Practical Accountability for Distributed Systems."
  SOSP 2007, 175–188. doi:10.1145/1294261.1294279. A party audited by running its input again on a reference
  implementation, which needs deterministic replies; a model's replies are sampled, which is why the trial of a
  provider has a branch for both failing.
- Nygard, M. T. *Release It! Design and Deploy Production-Ready Software.* Pragmatic Bookshelf, 2007: the circuit
  breaker, a failing party left out for a time and let back on probation. Envoy's outlier detection
  (envoyproxy.io/docs, "Outlier detection") is the same for one host among many, with ejection times that grow.

For the four entries after Sarmenta the bibliographic data were checked on 2026-11-27 against the publishers' and
bibliographies' records (researchr.org, dblp, the JAIST and Paris research portals, O'Reilly's listing); the works
themselves were not read for this specification, which cites each for the one idea named and for no result.

