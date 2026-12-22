---
title: "Money and storage: the daily limit, the hold and what a row cost"
order: 30
---
# Money and storage: the daily limit, the hold and what a row cost

The agents spend the mathematician's money on model calls and fill the mathematician's disk with records. The workspace guards both in the same way: one budget for the whole installation, no smaller limit on any single job, and a **hold** on all agent work when the agents have used a set share of the budget since the mathematician last did anything. A mathematician can leave a long search running without watching it, and does not come back from a coffee to an emptied account or a full disk. What each row has cost is on the row.

## Design

Every model call passes the **metering proxy**, a process on the workspace's machine between the agents and their models. It does the counting and the holding, so the guard covers every page and every driver at once (R-50). The daily limit and the hold's share are set in the gear's Money tab or with `./stevinctl spending`, the storage budget in the gear's Storage tab or with `./stevinctl storage`. A key with a weekly limit is spread over the working week in place of the daily limit (R-210). The Money tab also says whether a row's plan starts beside its search once the search's first context fails, sooner and dearer, or after the search (`plan_early`, on by default; R-115 in `4-proof/proof-search.md`).

The mathematician meets money in three places: on every running job, what it has spent so far (`6-runtime/jobs-waits-and-failures.md`, R-128); on every open page, the hold's bar, when the agents have spent or written a set share since the mathematician last acted (R-108, R-112); and at the end of every row's small print, what the row has cost (R-213). The Prove forecast (`4-proof/forecast.md`) reads the same limits and says beforehand whether a Prove is likely to reach the hold.

A call carries no token limit of the workspace's own and is cut only when it goes silent (R-50, R-109). Near the day's limit it waits behind the calls in flight that could reach the limit (`6-runtime/concurrency.md`, R-205). The proxy meters both APIs alike, and every model service a model is reached through (`6-runtime/models.md`, R-27, R-228), and the provider's prompt cache is used wherever the prices say it pays (R-211).

## Requirements

### R-50 · The metering proxy: one limit, no limit per job, calls cut only on silence

Every model call of the agents MUST pass a metering proxy on the workspace's machine that keeps one daily limit over all agents, pages and drivers, and the hold of R-108. The proxy MUST count a call's cost before the caller has the end of its reply (the reply's body, a stream's `[DONE]` or its last event), so that the next call is checked against a total that holds it. When the model service answers that the account has no credit (a key it takes can belong to an account without credit, and only a call shows it), the proxy MUST say so in the failed call's reason, in plain words with where credit is added and the service's own words, and the status strip MUST say it until the service next answers a call. A money or time limit MUST NOT be set per job or per session; limits of shape (turns per claim, rounds, tool calls, lookups, concurrency) and the sandbox's and Lean's clocks per run stay. A research task's target of dollars and minutes (R-277 in `5-agents/librarian.md`) is no such limit: at it the task's loop is offered no more tools and writes up, and no call is cut.

A model call MUST stream and MUST be cut only when its reply has been silent for a set time, never while it is still coming. A keep-alive the provider sends is no part of the reply. A model hides its reasoning when a reply of it carries the reasoning encrypted, or when `[models] hidden_reasoning` names it; while such a model thinks, until its answer begins, its keep-alives and the pieces of its encrypted reasoning count as the reply arriving, and no rate is measured. A reply far slower than calls usually are is cut and asked again only for a model whose output costs less than $1 per million tokens (R-211). A call cut for its silence is asked once more of another provider (R-245). The one other thing that cuts a call is a reasoning that loops, one passage fifty times (R-249 in `6-runtime/providers.md`). The probes the workspace asks of providers unasked are no job's: they are at most one asking an hour of use, each capped, spend from the same daily limit, and can be turned off (R-251).

Every running job MUST show what it has spent so far, and a second tap on its verb stops it (R-76).

When the key has a weekly limit, the proxy MUST spread that limit over the working week in place of the daily limit (R-210).

The tablet MUST NOT fetch anything from outside the workspace's machine, fonts and the formula renderer included (`7-platform/consent.md`).

### R-108 · The hold

Every action of the mathematician (a stroke, a tap, a lasso, typing, a message, a signature, a change of a setting) MUST be a checkpoint. When all agents together have spent a set share of the daily limit since the last checkpoint (10% by default; the settings set it or turn the hold off), or the daily limit itself, every outstanding agent job MUST be held: calls already running finish, the next model call of any job waits, nothing is cancelled.

The page MUST ask once, in a bar under the toolbar on every open page, what was spent since the mathematician last acted and whether to continue or cancel all; at the daily limit it offers to raise the limit first. Only that answer releases a hold; continue starts the count from zero, and cancel all stops every running job as a second tap would (R-76). A hold is kept until it is answered, across a restart and a change of key; wherever the command line shows the spending settings it MUST also say a hold in force, its reason and since when, since the settings alone (the share hold off) do not, and the command line MAY answer continue as the page does. Rows at work MUST say they are on hold. The page, the Chair's panel and the kernel stay usable throughout. The daily limit and the share are settings of the installation.

The hold has a second reason, storage (R-112); one answer releases both.

A restricted network zone (`7-platform/hosted-and-operations.md`) has no money limit: a model there that has no
listed price costs nothing, so no call is held for money, and the hold guards storage only.

Under a weekly key budget (R-210) the share is of today's allowance, and the hold has four more reasons: this part's money is spent (continue takes a set amount from the rest of the week for this part); the key's week or the wallet is spent (no continue, only the time of the reset); this installation's share of the part is spent, on a key several installations share (no continue until the part ends); and an earlier part's hold that nobody has answered, which a new part does not lift.

### R-109 · No token limit of the runtime's own

A model call MUST NOT carry a token limit of the runtime's own choosing: a call MAY write what the money left before the hold or today's limit (R-108) buys at the model's listed output price, up to the model's own most. A call MUST NOT ask for less either, a short turn, the prover's compile turns and a report section's turn included: a reply cut at a limit is lost, and a runaway is a failure of how the model is served, not a reason for one. A short turn MUST say in its prompt how brief its reply is (its shape, a sentence, a word count). An effort the model does not offer MUST become the nearest lower one it offers. A reply that comes back with tokens and no cost MUST be charged at the price the installation states for the model, else at the listed prices and marked estimated, and a stream closed before its usage came (a stop, a cut) at the same prices, marked estimated, by the client and by the metering proxy, for what it had written; a stream closed before anything of the reply came back MUST be charged nothing by either, as the model service charges nothing for it; a model with neither price, on a model service whose replies report no cost, is refused before it is sent (R-228).

### R-112 · One storage budget, and the hold's second reason

What the workspace writes as it is used (the pages with their audio and kept outputs, the trash, archives, the Librarian's corpus, the logs, and the run directories while runs are in them) MUST count against one storage budget for the installation, 10 GB by default, set in the settings; what the mathematician installs (Mathlib, the environments, images, models) MUST NOT count. A run's directory is measured every half second while the run is in it, so that one program cannot fill the disk within its wall clock.

When the data has grown by a set share of the budget since the last checkpoint (10% by default; the settings set it or turn the hold off), or reached the budget, every agent job MUST be held as R-108 holds it, and running programs and Lean runs on the workspace's machine MUST be frozen with their clocks stopped; the hold's bar MUST say what was written and ask continue or cancel all, and at the budget offer to raise it. The workspace MUST NOT delete anything to make room.

### R-210 · A key's weekly limit spread over the working week

When the key at the model service has a weekly limit that resets on Monday at 00:00 UTC, the metering proxy MUST spread it over a working week: each working day gets what is left of the week at its start divided by the working days left (Monday 1/5, Tuesday 1/4, Wednesday 1/3, Thursday 1/2, Friday all of it), and each day is cut in two at the split marker, its first part getting half the day and its second what the day has left; Friday's second part runs to Monday 00:00. A working day runs from the day marker to the next day's, Monday from 00:00 to Tuesday's day marker. The two markers are whole UTC hours, 05:00 and 12:00 by default, set in the settings.

For example (illustrative numbers), with a weekly limit of $50 and the default markers: Monday gets $50/5 = $10, of
which its first part (00:00 to 12:00) gets $5; if that part spends $2, Monday's second part (12:00 to Tuesday 05:00)
gets the $8 the day has left. If Monday spends $6 in all, Tuesday starts at 05:00 with $44 left and gets $44/4 = $11,
$5.50 of it until 12:00. Whatever Thursday leaves is Friday's, its second part running from 12:00 to Monday 00:00.

What may be spent at any moment MUST be the smallest of what the part has left, what the key has left this week and the balance of the account it draws on (the wallet), all read from the model service at least once a minute, with the proxy's own calls since then added; every installation on one key is thereby budgeted as one. Where several installations share a key, each MAY be given a share of a part (more than 0, at most 1; the shares may add up to more than 1); such an installation's own calls MUST NOT spend more than that share of the part's allowance, and at it the installation is held with no continue until the part ends. The share is set by whoever runs the installations, not in the settings. A key without a weekly limit keeps the daily limit of R-50.

### R-211 · Prompt caching wherever the prices say it pays

Every model call MUST use the provider's prompt cache wherever the model service's catalogue prices for the model say a cache read is cheaper than the prompt, decided from those prices and never from a model's, a provider's or a family's name, for every model the page's settings choose for the agents, the prover and the Critic. Such a call MUST carry a session identifier derived from the model and the conversation's first two messages, so that a conversation, a continuation and a fork stay with the provider whose cache is warm; where a cache write costs more than the prompt, a call that is not a one-off MUST also ask for the cache, and a one-off does not.

A model whose output costs $1 per million tokens or more in the model service's catalogue is expensive, and its reply MUST NOT be cut for being slow (R-50); a cheaper model's slow reply is cut and asked of another provider.

The ledger, the call's log line and the session report (`agents/report.py`) MUST show the tokens read from and written to a cache, per agent.

### R-213 · A row's cost in its small print, by purpose

A row's small print MUST end with what the row has cost: the dollars, the calls, and the jobs that were stopped or failed, summed by the fold over every job's `told` record on the row (`5-agents/context.md`, R-80), stopped and failed jobs included, a tree's hidden steps counted once inside their row's job.

A job's `told` record MUST count every dollar charged inside its calls, the estimate charged for a call a stop or a cancel cut and the part of a slow reply cut before it was asked again included; MUST say how many calls a stop cut; and MUST keep its money by purpose, the tag each call carries (the prover's turns, the planner's sheets and toolkits, the Critic's attacks, and so on). A hidden step a stop or a hold's cancel cut MUST say what it was doing (its first search, its second round, being planned, waiting for its lemmas), so that it is not taken for a step whose searches had ended.

Asked what a row cost or why, the Chair MUST read it from the records with `page.costs` (each job with its status, calls, money and seconds, the money by purpose, the proof searches, the Lean errors that kept coming back with the names near each name Lean did not find in the pinned Mathlib, each hidden step with its searches' own ends and whether it ended by itself or a stop cut it, the stop, the failures recorded) and MUST name a cause only where the records show it; a name Lean did not find is not a fact Mathlib lacks until a lookup says so.

A record without a split by purpose counts a stopped call's money as zero.

## Not built / open

- No money is reserved for a call before it runs: near the limit a call waits, for a bounded time, behind the calls in flight (R-205), and is then checked as any call is.
