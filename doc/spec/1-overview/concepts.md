---
title: Concepts and vocabulary
order: 40
---
# Concepts and vocabulary

The words the other modules use without defining them again, each with the module that specifies it. This module
specifies nothing; where an entry and its module differ, the module holds.

## The page and its record

- **Board, page.** A board is a named collection of pages; a page is one sheet of ink with its margin.
  `2-page/canvas-and-ink.md`
- **Workspace server.** The process that keeps every page's log, folds it and alone computes marks; the browser and
  the agents are its clients. `7-platform/machines-and-processes.md`
- **Driver.** One process per page, started by the server at the first lasso or tap and stopped when idle; it runs
  every trigger as a job. `6-runtime/jobs-waits-and-failures.md`
- **Log, event, fold.** A page's record is an append-only log of events. Every state of the page is computed from
  it by a pure function, the fold. `2-page/canvas-and-ink.md` (R-34)
- **Ink, stroke.** What the page holds: pen strokes, shapes, typed text and agents' figures, all stored as
  strokes and never replaced by what was read from them. `2-page/canvas-and-ink.md`
- **Lasso, region.** A lasso is a loop drawn around ink; it makes a region, the unit of address for the agents,
  which goes stale when ink inside it changes. `2-page/regions-and-reading.md` (R-36)
- **Reading.** What the Conjecturer wrote down from a region's image, mistakes included; typed text is read by
  code. `2-page/regions-and-reading.md` (R-29)
- **Margin, row, detail.** The margin is the list beside the sheet; a row is one thing the page is about, with its
  mark, small print and verbs, its title the region's reading. A tap on a row opens its detail, which holds the work on
  it: the read-back and the Lean to sign, the answers, the evidence, the tree of hidden steps, the Chair's notes.
  `2-page/rows-and-margin.md`
- **Kind and identifier.** A row's identifier is its kind's letter and a number never reused: `c` claim, `d`
  definition, `a` assumption, `q` question, `e` example, `n` note, `f` diagram (a figure), `o` other, `x` computation, a
  withdrawn kind, and on a tutor page `y` the syllabus and `w` an exercise; `p1/c3` names a row of another page. `2-page/rows-and-margin.md` (R-77)
- **Note.** A row that instructs the agents on the rows it is attached to; it starts no job.
  `2-page/rows-and-margin.md` (R-78)
- **Forget, bin.** Every row carries a bin; forgetting a row removes it and every record naming it from the fold, as a
  tombstone in the log. `2-page/rows-and-margin.md` (R-39)
- **Adopt.** The tap that makes a step of an answer, or a row the Chair proposed, a row of the page; nothing an agent
  writes becomes a row without it. `5-agents/genius.md` (R-55)
- **Toolbar, status strip, gear.** The toolbar at the top holds every control that is not on a row; the status strip
  at the bottom says what runs, what is spent and what is unreachable; the gear opens the settings panel (consent,
  money, storage, models, lessons). `2-page/toolbar-strip-and-gear.md` (R-4)
- **The page's three models.** Agents (every agent's calls but the two below), Prover (the proof search's compile
  turns) and Critic, chosen per page on the toolbar. `6-runtime/models.md` (R-94, R-218)
- **Tutor page, syllabus, exercise.** A page on which the Chair is a tutor: it writes a syllabus, teaches from it and
  sets exercises, whose answers are checked and may be marked `answered`. `5-agents/tutor.md`
- **Study mode, discussion mode.** In study mode, the only one built, the workspace replies only on the page and never
  speaks; in discussion mode it would also speak. `2-page/voice.md` (R-16)
- **The Chair's thread, `say`.** The Chair's panel holds the page's conversation: what the mathematician writes or
  speaks there is a `say` event, the answer a `chair` event. Its fixed question asks where the page stands.
  `5-agents/chair.md` (R-102)
- **Commit, tag, branch.** The page's history, in its own log. `3-statements/page-history-and-review.md`

## Marks

- **Mark.** One of `known`, `proved`, `refuted`, `open` beside a row (`answered` on a tutor page's exercise),
  computed by the fold from records; no event carries one. `3-statements/marks.md` (R-41)
- **Small print.** The line under a mark that says what evidence exists and what is running.
  `3-statements/marks.md` (R-7)

## Work

- **Verb, tap.** A verb is a button on a row (Formalise, Sign, Prove, Ideas, Literature, Attack, …); a
  tap on it is the mathematician's request. `2-page/rows-and-margin.md`
- **Job, lane.** Every trigger starts a background job. A lane is a kind of work: formal, genius, experimenter,
  librarian, critic (where Attack runs), chair, papers, report, exercise and review; one job runs per row and lane.
  `6-runtime/jobs-waits-and-failures.md` (R-48)
- **Progress note.** A job's visible wait: agent, stage, seconds elapsed. `6-runtime/jobs-waits-and-failures.md`
  (R-73)
- **Stop.** A second tap on a verb at work stops that job and nothing else.
  `6-runtime/jobs-waits-and-failures.md` (R-76)
- **Warning sign.** On a row where a failure left work undone; it says how to recover and opens the central log.
  Beside a plan's forecast, in the hold's colour, it means "likely past the hold" (`4-proof/forecast.md`).
  `6-runtime/jobs-waits-and-failures.md`
- **Central log.** The one log every process writes, dated lines, a driver's with its page; a warning sign opens it at
  the failure. `6-runtime/jobs-waits-and-failures.md` (R-95)
- **Page index, pull.** A model call is given the page's index, not the page, and tools to pull a row's record or
  a paper's page. `5-agents/context.md` (R-79)
- **`told` record.** What every job leaves: what it was given and pulled, its calls and where they went, cost,
  seconds, how it ended. `5-agents/context.md` (R-80)
- **Agent.** One of the eight that share the work, each with fixed rights on the page: Conjecturer, Formaliser,
  Lemma retriever, Librarian, Experimenter, Critic, Genius, Chair. `5-agents/overview.md`
- **Gate.** A rule in code that refuses or holds something before a model's output can act (a statement that declares
  a name, a Prove before a signature, a reply that hedges); a gate is never a prompt.
- **Quick and thorough stages; Ideas, Try harder.** The Genius first answers at once if it can (the quick stage), then
  generates, verifies and revises (the thorough stage); Ideas asks it again on a row, Try harder takes a quick answer
  to the thorough stage. `5-agents/genius.md`
- **Lessons.** What the Chair proposes to remember from its work and the mathematician keeps, strikes or brings back
  in the gear; kept lessons are told to the agents they are about. `5-agents/chair.md` (R-116)
- **Model family, the verifier's family.** Models of one maker's line; the Critic's verifying calls go to a model of
  another family than the one it checks. `6-runtime/models.md`, `5-agents/critic-and-attack.md`
- **Model service, provider.** A service the metering proxy sends model calls to, with its key, account and
  catalogue: a routing service, a model maker's own API, or an inference server of the mathematician's; an
  installation may have several, configured as `[upstream.<name>]`, one of them the default. A provider is one of the
  companies behind a model service that serve a model. `6-runtime/models.md`
- **Role.** A kind of call that `config/endpoints.toml` names, with its endpoint, model and reasoning, its own or
  those of the role it falls back to: the `reader` of a paper's pages; the Formaliser's `prover`, `planner` and
  `sage`. A role is not an agent. `6-runtime/models.md`, `5-agents/overview.md`
- **Ledger.** The metering proxy's record of every call, with its tokens, money and seconds per call and per agent;
  the report, the forecast and telemetry read it. `6-runtime/money-and-storage.md`

## Statements and certificates

- **Statement.** The Lean theorem that says what a claim says; it declares nothing of its own.
  `3-statements/sign-off.md`
- **Statement stage, Sage.** Whichever pipeline the gear puts in force to write a row's statement: the Formaliser, or
  Sage, a pipeline of stages (Distiller, Preprocessor, Formalizer, Formatter, Rater, Corrector) after the paper of
  that name. Both pass the same gates and end at the same sign-off. Under either it is the Formaliser's work: Sage
  is one of its roles (`5-agents/overview.md`). `3-statements/sign-off.md` (R-134)
- **Re-formalize.** The verb (its label as on the button) that writes a row's statement again, told why.
  `3-statements/sign-off.md`
- **Read-back.** The statement in textbook notation, generated from the Lean. `3-statements/sign-off.md` (R-11)
- **Signature.** The mathematician's tap that accepts a read-back and freezes the statement; no proof search
  starts before it. `3-statements/sign-off.md` (R-10, R-14)
- **Definition row, assumption row.** Signed Lean for one notion, and signed binders ("let p be a prime"), shared
  by the page's statements. `3-statements/definitions-and-assumptions.md` (R-155, R-170)
- **Drift.** What a statement assumes beyond, or does without, of the signed assumptions it speaks of, computed by
  the kernel and shown before signing. `3-statements/definitions-and-assumptions.md` (R-173)
- **Clash, pending page, reviewed change.** A signed definition given another meaning under the same name; the
  page is pending until the change is reviewed. `3-statements/page-history-and-review.md` (R-160)
- **Kernel.** The Lean 4 / Mathlib installation, behind one service, that compiles and checks.
  `3-statements/certificate-and-kernel.md`
- **Slot.** One cold Lean run the kernel service may run at once (a compile, a build, one of a certificate check's comparator runs); how many follows from the machine's memory and cores unless the configuration sets it (`[kernel] slots`). A file in a job's REPL takes none.
  `3-statements/certificate-and-kernel.md`
- **Challenge.** The frozen file holding a signed statement, which the prover cannot write.
  `3-statements/certificate-and-kernel.md` (R-5)
- **Certificate check, certificate.** The adversarial check of a proof against its challenge, and its record.
  `3-statements/certificate-and-kernel.md`, `8-invariants/invariant-4.md`
- **Environment.** What graded a certificate (toolchain, package revisions, checking tools, permitted axioms,
  hashes), enough to grade the same way elsewhere. `8-invariants/invariant-5.md`
- **Archive, re-check.** A page exported as one archive, checkable on another machine without the workspace.
  `3-statements/certificate-and-kernel.md` (R-20)

## Proof

- **Answer, step.** The Genius answers in numbered steps labelled derived, remembered or assumed (a definition: defined or remembered); a step becomes
  a row only by adoption. `5-agents/genius.md` (R-54, R-55)
- **Proof plan.** An answer that proposes a proof, compiled as one file, the claim proved from its steps, before
  any search. `4-proof/proof-plans.md` (R-194)
- **Condition.** An adopted step a row's proof rests on: a row of its own, signed and proved on its own.
  `4-proof/proof-plans.md` (R-176)
- **Hidden step, node, tree.** The steps of a plan not adopted: never rows, never signed, searched as the nodes
  of a tree under the row. `4-proof/hidden-step-trees.md` (R-177, R-179)
- **Closed.** A hidden step or a lemma closes when its file compiles, or when the lemmas its plan's proof uses have
  closed; it is never `proved`, and only the row's assembled proof is certified. `4-proof/hidden-step-trees.md` (R-179)
- **Stub, conditional proof.** A stub is a step's statement with `sorry` for its proof, placed above a prover's file
  by code; a proof that uses stubs is conditional, sets no mark, and is put together with the steps' proofs once they
  have closed. `4-proof/proof-search.md` (R-91)
- **Lemma.** A node one level down, written by the planner for a node that is stuck.
  `4-proof/proof-search.md` (R-115)
- **Prover, planner.** Two roles of the Formaliser, not agents (`5-agents/overview.md`). The prover writes a proof
  search's turns. The planner is the call that plans a stuck search into lemmas (R-115); with a cheaper prover model,
  also the capable model in its role of helping that prover with a cheat sheet and a toolkit (R-196).
  `4-proof/proof-search.md`, `4-proof/prover-model-and-toolkit.md`
- **Residue.** The row code derives from the leaves a tree left open; proving it finishes the row it serves.
  `4-proof/hidden-step-trees.md` (R-180)
- **Closed fact.** A statement the kernel has closed on the page, which other work may rest on.
  `4-proof/hidden-step-trees.md` (R-208)
- **Assembly.** The file code puts together from accepted parts. `4-proof/assembly-and-reuse.md` (R-219)
- **Part.** A model's accepted Lean as Lean's parser read it: the theorem it proves, its declarations with their exact
  text and the `open`s in force, its options, what code dropped from it. Every file code puts together is written from
  Parts. `4-proof/assembly-and-reuse.md` (R-254, R-252)
- **Bridge.** A fixed short proof, written by code, of a hidden step from an adopted row that says the same.
  `4-proof/hidden-step-trees.md`
- **Type hash.** The hash Lean computes of a declaration's type, prefixed by its toolchain: two statements with the
  same type hash say the same thing. `4-proof/assembly-and-reuse.md`
- **Glue.** The code that puts accepted parts together into a file for the kernel; its test replays every recorded
  part and assembly with today's code. `4-proof/assembly-and-reuse.md`
- **Port event.** The record on a row that its proof was compiled once on today's toolchain.
  `4-proof/assembly-and-reuse.md`
- **Cheat sheet, toolkit.** What the planner's model hands a cheaper prover: checked Mathlib facts, and compiled
  theorems and tactic macros. `4-proof/prover-model-and-toolkit.md` (R-197)
- **Forecast.** Where a plan's Prove will most likely end, in money and time; information only.
  `4-proof/forecast.md` (R-214)

## Money, consent and machines

- **Daily limit, hold, checkpoint.** One limit of money per day over all agents. The hold stops every agent when
  they have spent a set share of it, or written a set share of the storage budget, since the last checkpoint (any
  action of the mathematician). `6-runtime/money-and-storage.md` (R-50, R-108, R-112)
- **Consent component.** One of the ten things that may leave the mathematician's machines only with a check-mark:
  models, speech, Mathlib search, literature search, web research, experiments, kernel checks, the check
  for updates, telemetry, MCP. `7-platform/consent.md` (R-107)
- **Tier.** A kind of deployment and the consent its setup writes by default: Tier 1 hosted, an installation an
  operator runs for each person; Tier 2 basic, one command on the person's own computer, with online models and
  search; Tier 3 advanced, every component where the person chooses. `7-platform/tiers-and-install.md`,
  `7-platform/machines-and-processes.md`
- **Installation.** One workspace with its records, settings and consent, under one account.
  `7-platform/hosted-and-operations.md`
- **Operator, front, worker.** A hosted installation's operator runs it for other people: the front holds the door
  (HTTPS and each person's link) and nothing else; the worker runs every person's installation, one account each.
  `7-platform/hosted-and-operations.md` (R-117)
- **Restricted network zone.** An advanced deployment in which the worker and its front are one server inside a
  network that nothing may leave; the machine's administrator locks consent components off there.
  `7-platform/hosted-and-operations.md`, `7-platform/consent.md` (R-223)
- **The mathematician.** The person who works on the page and whose installation it is, who alone signs and
  consents; in a hosted installation each person has their own, on the operator's machine.
- **The maintainers.** The people who maintain Stevin; an invariant changes only by their written case.
- **The workspace's machine.** Where the workspace server, the agents and the records run; "the laptop" only
  where a laptop is meant. `7-platform/machines-and-processes.md`
- **A machine the mathematician controls.** One whose endpoint the configuration states as `controlled = true`.
  `7-platform/consent.md`
- **Metering proxy, egress gateway.** Where traffic leaves: model calls through the proxy, which counts the
  money; every other outside service through the gateway. `6-runtime/money-and-storage.md`,
  `7-platform/egress-and-search-services.md`
- **Mathlib index, index of named theorems, shelf.** What the agents search on the workspace's machine: every
  declaration of the pinned Mathlib by name and by words; named theorems and definitions from ProofWiki; and the
  Librarian's shelf of papers and reviews earlier lookups fetched. `5-agents/lemma-retriever-and-lean-tools.md`,
  `5-agents/librarian.md`
- **Sandbox.** Where every program a model wrote runs, confined and without network; Lean runs likewise.
  `7-platform/confinement.md` (R-63)
