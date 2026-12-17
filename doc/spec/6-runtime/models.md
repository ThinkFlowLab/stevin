---
title: "Models: endpoints, reasoning, the page's three models, edits"
order: 40
---
# Models: endpoints, reasoning, the page's three models, edits

No agent is tied to a model. Every model is an address in the configuration, the mathematician chooses the page's models from the toolbar, and a mark never depends on which model wrote the proof or where that model runs (invariant 5, `8-invariants/invariant-5.md`). This module says how a model is reached, how its reasoning is set, how the page's three models are chosen and shown, how a model that revises a file sends its changes, and what is done for a model that cannot read images.

## Design

Every model is one endpoint in `config/endpoints.toml` (R-27), as the kernel service (`3-statements/certificate-and-kernel.md`, R-92) and every search service (`7-platform/egress-and-search-services.md`) are. Each endpoint states whether it is on a machine the mathematician controls, which is what consent is enforced against (`7-platform/consent.md`, R-107). All agent calls go through the metering proxy (`6-runtime/money-and-storage.md`); the Critic's verifying calls go to a model of another family than the model it verifies (`5-agents/critic-and-attack.md`); speech is in `2-page/voice.md`. No agent knows which API its model speaks.

A model is reached through a **model service**, configured as `[upstream.<name>]`: a routing service (OpenRouter, the default and the best supported, or another), a model maker's own API, or an inference server on a machine the mathematician controls (vLLM, SGLang). One installation may mix them, a model's id saying which (`local:Qwen/Qwen3-32B`), and every call still passes the metering proxy, which puts the call in the form its model service takes and meters it (R-228).

A routing service sends one model to many **providers**, and some serve an open-weight model worse than its maker intended: the reasoning loops, the reply ends in the middle of its thought, comes back empty, or a call with an image gets no answer. A model's calls go to any provider except those excluded for that kind of call, each exclusion with its reason, and the exclusions are measured by a scan that asks each provider alone (R-246). A call a provider fails all the same is asked once more of another (R-245 in `6-runtime/jobs-waits-and-failures.md`), and a call whose reasoning loops is cut and its provider tried against the most trusted one; how far each provider is trusted and how one left out comes back are `6-runtime/providers.md`. Probing each provider with calls whose good outcome is known, leaving out one that is caught, and trusting a provider by the checks it has passed are the spot-checking, blacklisting and credibility of volunteer computing (Sarmenta, `9-project/references.md`), applied to providers that are careless and not malicious.

Reasoning is decided per call, not per model (R-52): short turns against the compiler's goal state do better than long reasoning. What is kept of a reasoning that gave no answer, and what its retry is told, is R-129 (`6-runtime/jobs-waits-and-failures.md`); an effort a model does not offer becomes the nearest lower one (R-109).

A page has three models: **Agents** (every agent's calls except the two below), **Prover** (the proof search's compile turns, `4-proof/prover-model-and-toolkit.md`, and the Experimenter's programs) and **Critic** (its breakdown and its verification of the Genius). The mathematician sees them as three buttons on the toolbar and chooses each from a shortlist made in the gear's Models tab, where the reasoning effort is set too (R-94, R-218).

A model that revises a file it wrote may send only its changes; code applies them, and what is compiled is always the whole file (R-212). A model that reads text only is never sent an image, and what would have needed one says at once what to do instead (R-222; `2-page/regions-and-reading.md`, `5-agents/papers.md`, `5-agents/experimenter-and-figures.md`).

## How it works

The tools a model sees for edits are `lean.edit` beside `lean.try`, `file.edit` in the loops over other texts, and `plan.edit` for a refused plan (`4-proof/proof-plans.md`). Which contract is offered follows from the API the endpoint speaks.

The gear's dialog lists every model service's models with one line of help above the list; its info button says what the signs after a name mean: ⚙, the model takes a reasoning effort (as its catalogue says; nothing is guessed where a catalogue does not), and the kind of model service a model is reached through when it is not the default, with what that kind lacks and how its calls are charged. OpenRouter's `:batch` variants are left out, since its chat endpoint refuses them.

Reasoning is sent as the model service's `reasoning` field on every agent call. Models differ in what they take: some an on/off switch, some an effort (DeepSeek takes `reasoning = {effort = …}`).

## Requirements

### R-27 · Every model through one configurable endpoint

The runtime MUST reach each model (language model, speech recognition) through one configurable endpoint with a standard API, so that moving a model between a provider and a machine the mathematician controls changes configuration and no code. The kernel service too is one configurable endpoint (R-92). Speech recognition is one OpenAI-compatible transcription endpoint (`[speech]`); an endpoint's table MAY name a second, on a machine the mathematician controls, used when the first may not be (R-107).

An agent's endpoint speaks Chat Completions, the default and the API every local inference server speaks, or the Responses API, where a model's maker offers through it what Chat Completions does not carry (OpenAI's `apply_patch`). By default an OpenAI model on an endpoint not on the mathematician's machines is asked through the Responses API and every other model through Chat Completions, and a model whose providers refuse the Responses API is asked through Chat Completions. Inside the workspace every call and conversation MUST keep one shape, translated at the edge both ways, and the metering proxy MUST meter both APIs alike.

### R-228 · Models through any mix of model services, each metered, each saying what it lacks

An installation MUST be able to reach its models through several model services at once (`[upstream.<name>]` in `config/endpoints.toml`, one of them the default): a routing service, a model maker's own API, or an inference server on a machine the mathematician controls. A model id that begins with a model service's name and a colon MUST go to that model service without the prefix; any other id MUST go to the default as it is. Every call MUST pass the metering proxy whichever model service serves it.

Each model service MUST state its kind (or have it read from its URL), and the kind says what it takes: reasoning effort, provider routing, prompt caching, the web-search plugin, the Responses API with its tools, the catalogue's prices. The proxy MUST put each call in the form its model service takes, so that no model service refuses a call for a field it does not know, and MUST refuse, with a sentence naming the model service, a call asking for what its model service cannot do at all (web search, the Responses API) rather than send it without. The agents MUST ask over Chat Completions, and MUST NOT cut a slow stream to be routed elsewhere, on a model service other than OpenRouter unless the endpoint's table says otherwise.

The daily limit and the hold (R-50, R-108) MUST hold for every model service: a reply that reports no cost MUST be charged at the price the installation states for the model (`[upstream.<name>.prices]`, dollars per million tokens, a model on the mathematician's own machine stating 0), else at the model service's catalogue prices; a call to a model service whose replies report no cost, of a model with neither price, MUST be refused before it is sent, saying where to state the price. The model catalogue the proxy answers MUST be every model service's at once, each id as a page's setting would name it and each entry naming its model service; the consent of R-107 MUST be asked per model service, a model service with `controlled = true` needing none. The Critic's other model family (R-57) MAY be met by models on different model services.

### R-52 · Reasoning set per call

Whether a model reasons before it replies MUST be set per call: off for compile turns and short structured calls, on for the Genius (its quick stage excepted, R-94). A model whose reasoning cannot be turned off, as the model service's catalogue states it or as its refusal says, MUST be asked for its lowest effort where a call would turn reasoning off. The catalogue says which efforts each model offers; a model it does not list, or a catalogue that cannot be reached, is found out by the model's refusal, which is asked once more and remembered. A reply that is all reasoning and no content MUST be retried once, with the reasoning the endpoint names for that retry (`retry_reasoning`: off unless the endpoint names a lower effort, as some endpoints of the shipped configuration name low), and told the shape of its loop (R-129).

### R-94 · The page's models and the reasoning effort are the mathematician's choice

The mathematician MUST be able to choose, per page, three language models (the Critic's, for its breakdown and its verification of the Genius; the prover's, by default the Agents' chosen on the page, else the model the configuration names for the prover; and one for every other call of an agent) on the toolbar (R-218), each from a shortlist of one to ten models chosen for the machine in the settings panel from the catalogue of every model service (R-228), which is fetched through the metering proxy, each model naming its model service where it is not the default's; and one reasoning effort (off, low, medium, high) for the calls that reason at length (the Genius's thorough stage and the Critic's verification), in the settings panel.

Each choice MUST be an event in the page's record; a job MUST run on the choice in force when it began, and its `told` record MUST name it. A new page MUST start with the choices in force on the page open where it was made (the New page button, the Tutor button, the Chair's offer of a tutor page), copied once as its own events: from then on each page's choices are its own, and a change on one does not reach the other. A page without a choice runs on the configuration, whose three models are chosen at setup or with `./stevinctl models` from the model service's list (`7-platform/tiers-and-install.md`, R-96). After the model service changes, nothing of the one before MAY be offered as if it were there: the status strip names the service the calls go to (R-4), the shortlist made on the service before is not offered, and a page's choice of a model the service does not list is refused saying so and where to choose again. The calls R-52 sets off (compile turns, short structured calls, the quick stage) MUST stay off whatever the effort, or at the lowest effort of a model that cannot turn its reasoning off. The Critic's list SHOULD warn, and does not refuse, when the Critic's model and the model it verifies are of one family (`5-agents/genius.md`, R-57).

### R-212 · Edits instead of whole files, in each model's trained form

A model that revises a file in a loop MUST be able to send only its changes, in the form its maker trained it on: on Chat Completions the `str_replace` contract (text of the file exactly as it stands, occurring once, and what replaces it), on the Responses API the `apply_patch` V4A patch, never a format of the workspace's own. Every loop in which a model revises its own text MUST offer its edit tool: `lean.try` in the planner, the toolkit, the tree, the Formaliser, the Genius and the Chair; the prover's compile turns; the Formaliser's statement and definition attempts; the Experimenter's fixes; the statement stage's corrector. A refused plan (the tree's plan as one file, the planner's skeleton) MUST be editable by its pieces as the model wrote them (the skeleton, the proof, each lemma's statement) with `plan.edit`, which checks the whole plan at once.

Every compiled file MUST carry a label (`f1`, `f2`, … within the job) that names one text for good: an edit names the file it changes, and two lines of work in one conversation that start from the same file may each change it without touching the other's. Code MUST apply the edit and MUST refuse one that does not match exactly once, saying where the nearest lines are and compiling nothing. The whole file MUST stay allowed in every loop, and what is compiled is always the whole file code assembled (invariants 1 and 4: an edit can do nothing a whole file could not). An edit, and every line number a model reads, MUST be relative to the file the model itself wrote, never to the file code made of it by restoring the frozen header or the page's definitions or by preparing it for the compiler; what code adds is said to be code's. No argument that is a whole file MAY be cut before it is used.

Every file a model sends, and every edit with the hashes of its file and of the file it made, MUST be kept in the page's records, so that every compiled file can be rebuilt.

A model whose output costs less than $1 per million tokens in the catalogue MUST NOT be offered an edit tool, nor told of one, unless the gear's Models tab allows it ("Allow cheap models (< $1 / M out tokens) to edit", off by default, for the whole installation); it then writes whole texts. A model whose price the catalogue does not say is offered edits.

### R-218 · The page's three models on the toolbar, with price signs

The page's three models (Agents, Prover, Critic) MUST be visible on the toolbar at all times, as three buttons after the Chair's, each its vendor's logo with its output price as dollar signs on a logarithmic scale: no sign below $1 per million tokens, one from $1, two from $10, three from $100, coloured bronze, silver and gold for the steps 1, 2 and 5 of each decade (from $1, $2, $5; from $10, $20, $50; from
$100, $200, $500). A tap on one MUST show the model in full with its prices in and out and the shortlist with theirs, and a tap there MUST be the setting event of R-94. The logos MUST be files of the workspace, never fetched by the page (invariant 6); a vendor without one is drawn as its initial. The settings panel SHOULD say that the effort is logarithmic too: a step up can multiply a call's cost by nearly ten.

### R-222 · A text-only model is never sent an image

An endpoint whose model reads text only MUST say so in its configuration (`vision = false`), and no call to it MAY carry an image. A lasso of handwriting where the Conjecturer's model reads text only MUST end at once, without a model call, on its region with what to do instead (write it with the text tool and lasso the typed text alone, or say it to the Chair); typed text alone is read by the server as always (R-101). A transcription of the ink made by another model, where one exists, MUST be given to such a model without the image. A paper MUST then be read from its text layer or its source, the reason said in its detail, and Redraw MUST say why it cannot. No mark depends on it.

### R-246 · A model's calls go to any provider but those excluded for that kind of call, and a scan measures who is

Where a model's calls are routed among several providers, a call MUST go to any of them except those excluded for that model and that kind of call: a call that carries an image, or one that does not. An exclusion MUST carry its reason, its counts (how many calls of that kind were asked of the provider alone, how many it answered, and what became of the others) and the date it was measured. The exclusions MUST NOT leave a call without a provider: when they leave out every provider, or every provider the installation's own list allows, the call MUST be asked of all of them. Among the providers not excluded, the most trusted are asked first (R-250 in `6-runtime/providers.md`). A change to the exclusions MUST take effect at the next call of every process, without a restart.

The exclusions MUST come from a scan that asks fixed probes of each provider alone, several times each, with no second asking, and names what became of each reply: answered; silent for the time a call may be silent (R-50); a reasoning that loops or passes its cap without an answer; ended in the middle of its thought; empty; an image answered without what it shows; or not reachable. The probes MUST be calls as the agents make them: for text, the Genius's first turn, with its tools, on fixed questions that need a search (a puzzle with a hidden rule, a search with nothing to find) and on easy ones that show who is reachable; for an image, the reader's call on a typeset formula whose transcription must hold the formula's pieces. A provider MUST be excluded for a kind of call when it failed that kind twice or more and in a tenth or more of its samples of the probes that need a search (the easy ones show who is reachable and MUST NOT make a provider pass), and MUST NOT be judged by calls it refused or could not be reached for.

The scan MUST reach the model service only through the metering proxy, as the agents do (R-50, `7-platform/consent.md`); its replies MUST be capped at 32 000 tokens, a reasoning that reaches the cap without an answer being a runaway; it MUST stop at a ceiling of its own, counting what the samples being asked will cost, and at a hold (R-108), and MUST NOT release a hold. It MUST be able to say what it would ask and what that could cost at most without asking it, to report without changing the exclusions, and to ask a page's own call (from its `told` record) of every provider, which never changes them. A scan that stopped MUST change nothing, and goes on from where it stopped when run again.

Unasked, the scan MUST take only models whose weights are published (the model service's catalogue says which): anybody may serve those, which is why their providers differ. An installation MUST start with the result of the scan made for its release; a scan run on the installation replaces that result for the models it scanned. An installation MAY name the only providers a model may go to (`[hosts]` in `config/endpoints.toml`); none is named as shipped.

### R-247 · A provider that fails the same kind of call in passing twice is left out for a time

No answer, a broken or an empty reply, and a reply ended in the middle of its thought (R-245) are taken for passing failures. A provider that fails a kind of call for a model in one of these ways twice within a week, with no call of that kind answered by it between, MUST be excluded for that model and kind as a scan's exclusion is (R-246), with the failures and their days as its reason. One failure MUST NOT exclude. An exclusion MUST be learned only while another provider is known to serve that kind of call for the model: one that passed the scan, or one that answered on this installation. It MUST end after two weeks, when the provider is tried again. A reasoning that loops is no passing failure: it is tried (R-249 in `6-runtime/providers.md`).

Every exclusion learned and every provider put back MUST be logged with its time, the model, the provider, the kind of call and the reason or who did it.

What an installation learns MUST stay in that installation: on a hosted worker, an account's failures, trials and probes exclude nothing in another account (R-117).

## Not built / open

- **OpenRouter is the best-supported model service.** Through another (R-228) the calls are put in its form and metered, and
  the gear's dialog says what it lacks; but a key's weekly limit and the wallet (R-210) and the web search (R-165) are
  OpenRouter's alone, the catalogue's reasoning details (whether a model's reasoning can be turned off, R-52) come only
  from OpenRouter's catalogue, and a model maker's own reasoning switches beyond OpenAI's effort (Anthropic's thinking
  budget, a server's chat-template switch other than the endpoint's `reasoning_off_body`) are not sent. The kinds
  `openai` and `anthropic` are built from the providers' documentation and checked against OpenRouter spoken to in their
  form, not against the providers themselves.
- **R-222's transcription clause**: no reading in the workspace makes a transcription of the ink by another model (one model reads the image, R-29), so the clause applies only to records that carry one.
