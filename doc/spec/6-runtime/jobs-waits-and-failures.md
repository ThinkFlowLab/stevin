---
title: "Nothing blocks the mathematician: jobs, waits and failures"
order: 10
---
# Nothing blocks the mathematician: jobs, waits and failures

A mathematician thinks in any order: writes the next line while a region is being read, signs a statement an hour after it was read back, never answers a question an agent asked. The workspace therefore never makes the page wait on an agent, nor an agent on the mathematician. This module states what invariant 8 (`8-invariants/invariant-8.md`) requires of the runtime: every piece of agent work is a background job, every wait that remains is shown where it happens, a job can be stopped at any moment, and a job that failed or ended without what it was asked for says so on its row.

## Design

A job belongs to one row and one **lane**, a kind of work: `formal` (formalise, prove), `genius`, `experimenter`, `librarian`, `critic` (on which Attack runs), `exercise` on a tutor page (`5-agents/tutor.md`), `review` (the review of a changed signed definition on the rows it reaches, `3-statements/page-history-and-review.md`), and the lanes of the page as a whole: `chair` (the Chair's conversation), `papers` and `report`. Jobs run concurrently, bounded only by the Lean runs the kernel service allows at once (R-48; `3-statements/certificate-and-kernel.md`). The two waits on the mathematician, both shown on the whole page, are the hold (`6-runtime/money-and-storage.md`) and a pending change of a signed definition, which holds Formalise, Re-formalize and Prove on the rows that reach the changing name (`3-statements/page-history-and-review.md`). A job may also wait for a job, visibly (`6-runtime/concurrency.md`).

What the mathematician sees: a row at work says who works, at what and for how long (R-49, R-73), with every streaming model call live and stoppable (R-128). A result is on its row as soon as it exists, marked as unchecked while its checks run (R-233). A second tap on the verb at work is an undo (R-76). A job that ended without its result says why (R-130), and where a failure left work undone the row's marker becomes a warning sign with the central log behind it (R-95). A call that reasoned without end is asked again, told the shape of its loop (R-129). The times of R-21 are measured, never enforced; what makes them checkable is R-51.

## How it works

The agents are a client of the workspace server, as the browser is. The server starts one **driver** process per page at the first lasso or tap and stops it when idle; the driver takes every trigger as a job of its own, keyed by row and lane. Progress notes, error notes and withdrawals are events the driver appends to the page's log, and the margin is folded from them. At the end of every job the driver writes the job's `told` record (`5-agents/context.md`, R-80): what the job was given, what it pulled, its calls and their cost, and how it ended. That record is evidence, and no second tap withdraws it.

The server finds a page whose driver ended with it (a power cut, a crash, a kill) by the driver's stale process file, and removes the file once it has ended the work left open (R-95).

## Requirements

### R-21 · Latency targets

Ink MUST appear within 20 ms of the pen. A lasso's reading SHOULD appear within 2 s; the transcript of a recording SHOULD appear in the Chair's panel within a target time after the recording ends, the number to be set from a measurement; a background kernel check of a small claim SHOULD return within 10 s and MUST NOT block the pen. These are targets against which times are measured, not limits that cut a job.

### R-22 · Battery (withdrawn)

Required the tablet to last a working day of eight hours on one charge; withdrawn as a target that is not measured. Nothing replaces it.

### R-48 · Every trigger is its own background job

An element of the page MUST NOT wait on an agent, and an agent MUST NOT wait on the mathematician: a question, a read-back awaiting its signature and a running search are standing elements, which the mathematician may act on now, later or never. Every trigger (a lasso, a tap on a verb, a signature, an answer to a tap choice, a question the Conjecturer found, a message to the Chair) MUST be its own background job. Jobs on different rows, and on different lanes of one row, MUST run concurrently, one job per row and lane at a time, and only the kernel's slots bound them. The waits on the mathematician are those of R-108, R-112 and R-160 and no other.

### R-49 · Every remaining wait is visible

Every wait that remains MUST be visible on the page, in the row's small print, with the agent, the stage and the seconds elapsed. A region MUST show that it is being read. The status strip shows that agents are at work, and the collapsed margin counts the rows at work. A failure MUST be recorded and shown where the result would have been. Each lane of a row MUST keep a progress note of its own, which only its own result or its own end may close, and a job MUST close its note however it ended (R-73).

### R-51 · Response times on the record

Response times MUST be kept on the record: per reading of a lasso, the model's seconds and the time spent queueing and rendering; per agent call, its seconds, a call that returned nothing counted as an error with its seconds; from the client, the pen latency and the time from a lasso's pen-up to its reading. A session's report MUST be computable from the record alone.

### R-73 · A progress note belongs to one lane of one row

A progress note MUST belong to one lane of one row. A record of another lane on the same row MUST NOT end it, and the small print and the status strip MUST show every lane that is running.

### R-76 · A tapped verb is its cancel, and a row has one Stop

A verb tapped while its lane is already at work on that row MUST stop the job and leave the row as it stood before the tap that started it; that tap MUST NOT start anything, and a third asks again. Other lanes of the same row MUST NOT be disturbed (R-48). The record is append-only, so the withdrawal MUST be an event of its own, which names the job whose work it takes back (R-202); it takes back only what the job itself wrote, and MUST NOT take back a kernel certificate, its breakdown, a verified citation or a signature, none of which is the agent's to withdraw, nor the statement of a residue a Stop writes and the conditional proof it finishes (R-180).

A tapped verb and the row around it behave as follows while its work is pending:

- **The cancel.** A tapped verb MUST stay where it is and become its cancel at once, before the server answers, drawn
  "🛑 Prove": from the tap until the job it started has ended, or for 30 s while no agent has taken the tap up. A tap
  on the cancel names the tap it cancels; a running job is stopped as by the second tap above.
- **A tap waiting behind another.** A tap waiting behind another job on its lane is withdrawn by its cancel, and that
  job goes on.
- **A tap not yet taken up.** A tap not taken up yet is never started once cancelled. A tap of a verb the agents do
  not act on for that row MUST be answered at once with a withdrawal, so that its cancel gives way.
- **The greyed verbs.** Only the verb at work MUST be drawn as its cancel; the other verbs of its lane MUST be greyed
  and say when they become available (Prove: after the signature; Ideas on a question: after its first answer).
- **The row's Stop.** Every row MUST have one Stop, in a fixed place first on its live line (R-128), shown for as long
  as any job of the row is at work, whatever started it and whether or not a model call is running; it stops every
  job of that row, each as by a second tap, withdraws its taps not yet taken up, and touches no other row.

A tap that saw no job running is not a second tap (R-201). Forgetting a row, deleting a page or closing the session
stops the jobs behind it.

### R-95 · The warning sign, and the central log behind it

A failure anywhere in a job's chain (a call to a model, the kernel, the sandbox, a search service or the egress gateway that failed or did not answer, a reply that could not be read after its retry, an exception, the page's driver ending other than on purpose) that leaves the job, or a hidden step of a row's tree, without what it was asked for MUST end that lane on the row with an error note, and the row's marker MUST become a warning sign, a triangle with an exclamation mark, until that lane is asked again, whoever failed. A job that did what it was asked despite faults (a slow reply asked again, a service down and worked around) MUST count them instead and MUST NOT show the sign.

The sign MUST NOT be a mark and MUST NOT change one; the marks earned stand beside it. A lasso whose reading failed MUST leave a row with the sign, the reading and the reason.

The row's small print MUST name the step that failed and how the job ended. A model call refused MUST be said with the refusal's reason, the provider's own where the model service relays one, and not only the model service's word that a provider refused. It MUST say how to recover (the tap that runs the work again, Continue in the hold, the component to turn on in the gear) or, when a tap cannot help, why not: the workspace's own code failing the same way twice on the same work is a bug in the workspace, that work is skipped, and the note says so.

A driver that ended with the workspace server has ended other than on purpose: when the server next starts, before or while the page is opened again, it MUST end every lane and every region being read that the driver left at work, each lane on an error note ("stopped: the workspace restarted"), so that no wait counts for ever.

A tap on "the log", a link in the small print, MUST open a scrollable view of the log, and a tap elsewhere on the row MUST NOT: it only selects the row. The view MUST open at the failure itself, not at the job's last note, with the traceback of a failure of the workspace's own code. The log MUST be one file on the workspace's machine (`logs/stevin.jsonl`) that every process there writes (the page drivers, the workspace server, the kernel service, the sandbox service), each line with its date and time, its process and, for a page's driver, its page. The view MUST show the page's own lines and the lines of the services of every page, never another page's. A token or a key MUST NOT reach the log: they are removed before a line is written.

### R-128 · Every model call of a job live on its row, beside the row's Stop

Every model call of a job MUST be visible on its row while it streams: the tokens thought and written, the money, the rate in tokens per second and the seconds. The line MUST begin with the row's Stop (R-76), which stays in its place while the counts beside it come and go with the calls: it stops every job of the row, a job no tap started (the Chair's, the driver's) and a planning stage included, starts nothing and stops no other row; a Stop the server refuses MUST say so on its button. The rows' verbs are their own cancels (R-76).

When several calls of a job are at work on a row at once, as the nodes of a tree of hidden steps are (`4-proof/hidden-step-trees.md`), the row MUST show them added up, under the row's text, in a slot two lines high whatever it says, with Stop, who, time and money first; the calls one by one are in its tooltip.

The counts go to the page's browsers and MUST NOT be logged.

### R-129 · A runaway call's reasoning is kept, and its retry is told the loop's shape

The reasoning of a call that writes more than 10 000 tokens of it, that ends without an answer, or that is stopped after 2 000 tokens of it MUST be kept in a file that the call's log line and the job's `told` record name, with its repeats counted by code, the model, the provider and how it was asked. A call that only reasoned MUST be asked again with a note that says how long the failed attempt reasoned and the shape of its loop (from which token, one passage how many times), and never a word of what it wrote; no call reads the failed reasoning. The note MUST stay with that agent for the rest of the job. A reasoning in which one passage occurs 50 times is cut while it streams, and the same call is first asked, unchanged, of the most trusted provider (R-249 in `6-runtime/providers.md`); the note is for the asking after that. No token limit is added (R-109).

### R-130 · A job that ends without what it was asked says why on its row

A job that ends without what it was asked for MUST say why on its row, in place of a line that only says it was requested: the last attempt's line and error for a statement that did not compile, the reason for no plan, the turns used and the last error for a search. The attempts MUST be kept whole and open from the row, and the Chair's `page.get` names them (`5-agents/chair.md`). A service a job worked around (a search service down, the local index used instead) MUST NOT be the row's warning sign: it is said once in the status strip.

### R-233 · A result is shown as soon as it exists, marked with what is still being done to it

A result an agent has produced (an answer or a verdict on a question, a counterexample, a plan, a passage) MUST be shown on its row as soon as it exists, and MUST NOT wait for the checks that follow it. Until they end it MUST say that it is not yet checked and which agent is checking it at what stage (R-49), and it MUST carry no mark. When the checks end, the checked result MUST take its place, with the objections still standing; a result the checks withdraw or reverse MUST stay readable as withdrawn, with the reason. A verdict that a question cannot be answered as asked (ill-posed, data missing) MUST be shown first of all, since the mathematician can act on it at once. The exception is a tutor page, whose replies stating a result are read before they are shown (R-145).

### R-245 · A call its provider fails is asked once more of another, and the failure names the provider

Where a model's calls are routed among several providers, a call MUST be asked once more, with the provider that served it left out, when its reply is silent for the set time (R-50), when its stream breaks, when it comes back with nothing in it, or when it ends in the middle of its reasoning as if finished. The second asking MUST be the first one again, with its tools, its plugins and its limits, and with no note about a failed attempt; it MUST say on its row why it is a second asking (R-128). A call MUST NOT be asked a third time for these reasons, and the last provider a model is allowed MUST NOT be left out: the call is then asked of all of them.

The provider MUST be named from the stream where the stream says it, and otherwise from the model service's record of the call; a failure nothing names is asked again wherever it is routed. A call that fails twice MUST say both failures and both providers on its row. A model's price MUST NOT keep a call with the provider that failed it: a failed reply costs more than the conversation's cache.

The driver's report MUST count, per model and provider, the calls and those that failed there (R-51).

## Not built / open

- R-21's target for voice, the time from the end of a recording to its transcript in the Chair's panel (`2-page/voice.md`), has no number yet: it is to be set from a measurement.
- The row's ticker does not show which job a waiting job waits for; the row's note says that it waits (`6-runtime/concurrency.md`).
