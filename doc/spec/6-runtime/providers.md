---
title: "Providers: trust, the trial of a provider that loops, probes"
order: 45
---
# Providers: trust, the trial of a provider that loops, probes

A routing service sends one model to many providers. Anybody may serve a model whose weights are published, and some serve it worse than its maker intended: the reasoning loops, the reply ends in the middle of its thought, comes back empty, or a call with an image gets no answer. A looping call is the costly one: with no token limit of the workspace's own (R-109) it writes until the model's most or the money left. This module says how a call that loops is cut, how it is decided whether the provider or the call is the cause, how far each provider is trusted, and how a provider that was left out comes back. Who is left out by measurement, and the scan that measures, are R-246 and R-247 in `6-runtime/models.md`; a call that fails in passing is R-245 in `6-runtime/jobs-waits-and-failures.md`.

## Design

**Kind of call, and task.** Two properties of a call are used, and they are not the same. The **kind of call** is `text` or `image`: whether the call carries an image. Exclusion, trust and probes are kept for one model, one provider and one kind of call, since a provider can serve one kind well and fail the other. The **task** is which agent's or role's work the call is for, named by the call's tag: the Genius's turn, the prover's turn, the reader's transcription. Only soft evidence uses it: a reply's reasoning is compared with the replies kept for the same model and task, since what a healthy reasoning looks like differs from task to task.

**Two kinds of evidence, kept apart.** *Hard evidence* is one sign that no healthy reasoning shows: one passage said fifty times. It is seen on the stream, cuts the call, and starts a trial (R-249). *Soft evidence* is what a reply's reasoning looks like beside other replies on the same task: how often it repeats, how far it compresses, how long it runs. It is confounded (providers do not get the same calls, and some tasks reason long and in Lean), so it only moves trust and never leaves a provider out (R-250).

**The trial.** Whether a loop is the provider's doing or the call's cannot be told from one reply. So the provider is arrested, which only means that it does not get the call again, and the same call, with nothing changed, is asked of the most trusted provider. If that one answers, the arrested provider is convicted and left out. If that one loops too, the call is the cause: the arrested provider is released, and both lose a little trust, the trusted one included, so that a provider that degrades stops being the one trials are held before. It is the one controlled comparison there is: one call, two providers.

**Trust.** A number from 0 to 1 for each provider: the share of its measured samples it answered, pulled towards the trust of a provider nobody measured the fewer the samples are and the older the measurement is, plus what its live calls added or took, which fades. Thirty answers of thirty rank above three of three, and a provider nobody measured ranks behind both. Trust orders who is asked first; it excludes nobody.

**Coming back.** A convicted provider comes back by passing a probe: the call it was convicted on and the scan's own probes, by the scan's standard (R-251). Probes are asked one at a time while the installation is used, so that an installation left alone spends nothing.

**A model with one provider** has nobody to hold a trial before. Its loop is the model's: the call is asked again with the remedy of R-129, and a model that keeps looping is no longer asked, with the advice to choose another (R-249).

**Related work.** Checking a worker with work whose good outcome is known, removing one that is caught, and a per-worker credibility that grows with the checks passed are the spot-checking, blacklisting and credibility of volunteer computing (Sarmenta). A suspicion that is a level rising with evidence and falling with time, not a yes or no, is the accrual failure detector (Hayashibara et al.), after the failure detectors that may suspect wrongly and take it back (Chandra and Toueg). Leaving a failing party out for a time and letting it back on probation is the circuit breaker (Nygard). Auditing a party by running its input again on a reference is PeerReview's (Haeberlen et al.), which needs deterministic replies; replies here are sampled, which is why the trial has a branch for both providers failing. The trial held before the most trusted provider, the call blamed when both fail, trust lost in part and regained with time, calls ordered by trust, and a reply judged by itself and not by comparison with another are this specification's own. All in `9-project/references.md`.

## How it works

`server/providers.py` keeps the trust and the exclusions, `agents/llm.py` asks the calls and holds the trial, `agents/provider_scan.py` asks the probes. The protocol follows as pseudo-code: the words it uses, its constants, what is stored, what is defined in another module, then the procedures in the order a call meets them.

### Words

- A **call** is what an agent asks of a model: its messages, its tools, its reasoning setting and its temperature. `call.model` is the model.
- `call.kind` is the call's **kind of call**: `image` when the call carries an image, otherwise `text`. There are no other kinds.
- `call.task` is the call's **task**: which agent's or role's work it is for, by the call's tag (`genius`, `prover`, `reader`, …; `untagged` when it has none). Two calls of one task may be of different kinds, and one kind holds calls of many tasks.
- An **asking** is one request for a call, sent to the router. A call takes one asking when all goes well, and a few when a provider fails it.
- A **reply** is what one asking brings back. `reply.provider` is the provider that served it, `reply.reasoning` its reasoning text, and `reply.outcome` one of: `answered` (an answer or a tool call); `looped` (cut by `watch` below); `silent`, `broken`, `empty`, `cut_mid_thought` (the four passing failures of R-245); `only_reasoned` (it reasoned to its end without an answer and without a loop, R-129); `no_trial` (no asking was made: the arrest left the router no provider).
- **In use** says of a provider that it is known for the model and kind (a scan measured it, or a call met it) and is not excluded.

### Constants

Constants are in capitals; every other name is a parameter, a local value or a stored value from the table below.

```
# the loop, seen on the stream
LOOP_REPEATS       = 50          # one passage this many times in a reasoning is a loop
LOOK_EVERY         = 4 000       # characters of reasoning between two looks for a loop
LOOPS_STOP         = 3           # loops of a model with no trial possible, within LOOPS_WINDOW, before it is no longer asked
LOOPS_WINDOW       = 30 minutes

# trust
UNMEASURED         = 0.5         # the trust of a provider nobody measured
PRIOR_SAMPLES      = 4           # imagined samples, half of them answered, that every measurement is added to
MEASURED_HALF_LIFE = 60 days     # a measurement's samples lose half their weight in this time
ADJUST_HALF_LIFE   = 14 days     # what live calls added or took loses half in this time
ADJUST_MOST        = 0.4         # the most live calls move a trust, up or down
TIER               = 0.05        # providers this close to the most trusted are asked first
TRIAL_WON          = 0.02        # added to the provider that answers a trial
TRIAL_LOST         = 0.05        # taken from both providers when both loop on one call

# soft evidence
BUCKET_KEEP        = 200         # the latest replies kept for one model and task
BUCKET_FROM        = 20          # replies kept before a new one is compared with them
TAIL               = 0.95        # a reply beyond this share of its bucket, 19 in 20, is in a bad tail
HEALTHY_REPEATS    = 16          # the most a healthy reasoning was seen to repeat one passage
COMPRESS_FROM      = 8 000       # characters of reasoning from which its compression is measured
SOFT_DOWN          = 0.01        # taken for each bad tail a reply is in
SOFT_UP            = 0.002       # added for a reply in none

# passing failures (R-247)
FAILURES_TO_EXCLUDE = 2          # passing failures of one kind, with no answer between, that exclude
FAILURES_WINDOW     = 7 days     # an older failure is not counted
FAILURES_EXPIRE     = 14 days    # how long such an exclusion lasts

# probes
SAMPLES            = 3           # askings of each probe in a probe run
PROBE_FAILURES     = 2           # failures that end a probe run
CAP_TOKENS         = 32 000      # the most a scan's or a probe's reply may write
PROBE_EVERY        = 1 hour      # at most one unasked probe asking in this time
POOL               = 3           # a model with fewer trusted providers in use has an excluded one probed
RECHECK_AFTER      = 30 days     # a trusted provider measured longer ago is probed again
RETRY_AFTER        = 7 days      # a provider whose probe run ended is not chosen again sooner
```

### What is stored

| Name | Kept for | Holds |
|---|---|---|
| `measurement` | one model, provider and kind | `(asked, failed, when)`: the samples asked of the provider alone, how many it failed, and when; from the later of the scan and a probe run that ended on this installation; none for a provider nobody measured |
| `excluded` | one model, provider and kind | none, or `(source, reason, until)`; `source` is `scan`, `trial`, `probe` or `failures`; `until` is a time for `failures` and none for the others |
| `adjustment` | one model, provider and kind | `(amount, when)`: what live calls added to or took from the trust, and when it was last moved; `(0, now)` when nothing is stored |
| `recent_failures` | one model, provider and kind | the passing failures since the provider last answered a call of that kind |
| `kept_call` | one model, provider and kind | the call the provider was convicted on: messages, tools, reasoning setting, temperature |
| `probe_run` | one model, provider and kind | the outcomes of the askings made so far in a probe run in progress; none when no run is in progress |
| `probe_ended` | one model, provider and kind | when the provider's last probe run ended, passed or failed |
| `bucket` | one model and task | the latest `BUCKET_KEEP` replies of that model and task, over all providers and both kinds: of each, its repeats, its compression, its length |
| `probes_allowed` | the installation | whether unasked probes are on (the gear's Models tab) |
| `last_probe_asking` | the installation | when the last unasked probe asking was made, over all processes |
| `loops_alone` | one model, in one process | the times at which the model looped with no trial possible |
| `call.avoid` | one call, while it is answered | the providers that do not get this call again: arrested, or failed it in passing |
| `call.moved` | one call, while it is answered | whether it was already asked once more after a passing failure (R-245 allows one) |
| `call.on_trial` | one call, while it is answered | whether the asking being made is a trial's |
| `call.asked_of_all` | one call, while it is answered | whether the exclusions left it no provider, so that it is asked of all of them (R-246) |
| `call.told` | one call, while it is answered | whether it is the remedy's asking: the call with R-129's note; false until `with_note` sets it |

The rows down to `last_probe_asking` are files of the installation, which every process reads again when they change; the others live in the process that asks the call.

### Defined elsewhere

| Name | Returns | Where |
|---|---|---|
| `router(call, ignore, order)` | the stream of the call's reply from one provider not in `ignore`, those in `order` tried first and every other provider after them; or `nobody` when `ignore` leaves no provider | the routing service; R-246 |
| `repeats(text)` | how many times the most repeated passage occurs in `text`; a passage is a sentence or a line of 30 characters or more, compared without its spacing and case | R-129; `agents/reasoning.py` |
| `read_to_end(stream)` | the reply, with the outcome `answered`, `silent`, `broken`, `empty`, `cut_mid_thought` or `only_reasoned` | R-50, R-129, R-245 |
| `with_note(call, reply)` | the call with `call.told` true and a note on the failed reply (how long it reasoned, the shape of its loop, never its words), and with reasoning off, or at the lower effort the agent's endpoint names for a second attempt | R-129 |
| `scan_probes(kind)` | the scan's fixed probes of that kind, each a call, the easy controls marked | R-246 |
| `scan_sample(model, provider, call)` | the outcome of one asking pinned to that provider alone, capped at `CAP_TOKENS`, named as a scan names it: `answered`, `silent`, `runaway`, `cut`, `empty`, `unread`, or `unreachable` | R-246; `agents/serving.py` |
| `published(models)` | those of `models` whose weights are published, by the model service's catalogue | R-246 |

A scan writes `measurement` and, with the source `scan`, `excluded` (R-246); the mathematician's `use-again` clears `excluded` (R-251).

### When each procedure runs

| Runs | Procedures |
|---|---|
| once for each call an agent makes | `answer`, and through it `on_loop`, `loop_alone` and `remedy` at most once each |
| once for each asking | `ask`, `route`, `watch` |
| once for each reply read to its end | `soft_evidence`; `answered` or `passing_failure` by its outcome |
| once for each trial | `convict` or `release`, or neither |
| when a job starts | `when_a_job_starts`, which makes at most one `probe_asking` in `PROBE_EVERY` |
| once for each probe asking | `probe_asking` |
| wherever a trust is wanted | `trust`, `in_use`, `preferred`, `most_trusted`, `move_trust` |

Every procedure names what it reads as a parameter, `now` included, or reads the stored values above.

### 1. A call is asked

```
answer(call, now) -> reply                                     # once for each call
    looped_lately := the times in loops_alone[call.model] later than now - LOOPS_WINDOW
    if count(looped_lately) >= LOOPS_STOP:                     # no model call is made
        return a failure: "<model> keeps looping and there is no other provider to ask: choose a different model"
    call.avoid := {};  call.moved := false;  call.on_trial := false;  call.asked_of_all := false;  call.told := false
    reply := ask(call, none, now)
    if reply.outcome = looped:         return on_loop(call, reply, now)
    if reply.outcome = only_reasoned:  return remedy(call, reply, now)
    return reply

ask(call, first, now) -> reply                                 # one asking, and one more after a passing failure
    (ignore, order) := route(call, first, now)
    stream := router(call, ignore, order)
    if stream = nobody and call.on_trial:                      # the arrest left nobody: the model has one provider
        return a reply with outcome = no_trial                 # for on_loop; the looping provider is not asked the call unchanged
    if stream = nobody:                                        # never without a provider (R-246)
        call.asked_of_all := true;  call.avoid := {}
        return ask(call, none, now)
    reply := watch(stream)
    if reply.outcome = looped:
        return reply                                           # hard evidence: for on_loop
    if reply.outcome = cut_mid_thought and (call.moved or call.asked_of_all or call.told):
        reply.outcome := only_reasoned                         # it may not be moved again: R-129's
    if reply.reasoning is not empty:
        soft_evidence(call, reply, now)
    if reply.outcome = answered:
        answered(call.model, reply.provider, call.kind)
    if reply.outcome is one of silent, broken, empty, cut_mid_thought and not call.moved:
        passing_failure(call.model, reply.provider, call.kind, reply.outcome, now)
        call.moved := true;  call.avoid := call.avoid + {reply.provider}
        return ask(call, first, now)                           # the call unchanged, elsewhere (R-245)
    return reply                                               # answered, only_reasoned, or a failure

route(call, first, now) -> (ignore, order)                     # what the router is told for one asking
    if call.asked_of_all:
        return (call.avoid, [first] if first is not none else [])
    left_out    := every provider with excluded[call.model, provider, call.kind] not none
    ignore      := left_out + call.avoid
    asked_first := preferred(call.model, call.kind, now) without the providers in ignore
    if first is not none:
        return (ignore, [first] followed by asked_first without first)
    return (ignore, asked_first rotated by a number fixed for the conversation: a hash of the model and the call's first two messages)
```

A reply that names no provider moves no trust and records no failure: a procedure given `none` for a provider does nothing, and `none` is never added to `call.avoid`. Where the installation names the only providers a model may go to (`[hosts]`, R-246), `route` keeps to them and never ignores all of them. The order turns with the conversation so that one provider does not take every call and a conversation stays with the provider that holds its cache.

### 2. The stream is watched

```
watch(stream) -> reply                                         # once for each asking, while its reply streams
    looked := 0
    while the stream goes on and neither an answer nor a tool call has begun:
        reasoning := the reasoning text so far
        if length(reasoning) - looked >= LOOK_EVERY:
            looked := length(reasoning)
            if repeats(reasoning) >= LOOP_REPEATS:             # hard evidence
                cut the stream; charge what was written; keep the reasoning in a file (R-129)
                return a reply with outcome = looped, provider = the provider the stream named, reasoning = reasoning
    return read_to_end(stream)
```

### 3. Arrest and trial

```
on_loop(call, looped_reply, now) -> reply                      # at most once for each call
    arrested := looped_reply.provider
    if arrested is none or call.asked_of_all or the model's calls are not routed among providers
       or leaving arrested out would leave none of the providers the installation allows the model:
        return loop_alone(call, looped_reply, now)             # no trial can be held
    call.avoid := call.avoid + {arrested}                      # the arrest: it does not get this call again
    before := most_trusted(call.model, call.kind, call.avoid, now)
    call.on_trial := true
    reply  := ask(call, before, now)                           # the trial: the call unchanged; with before = none, the router chooses
    call.on_trial := false
    if reply.outcome = no_trial:                               # the model has no other provider
        call.avoid := call.avoid without arrested              # the remedy is asked of it: there is nobody else
        return loop_alone(call, looped_reply, now)
    if reply.outcome = answered:                               # the provider is the cause
        if reply.provider is not none:
            convict(call, arrested, reply.provider, now)
        return reply
    if reply.outcome = looped:                                 # the call is the cause
        release(call, arrested, reply.provider, now)
        return remedy(call, reply, now)
    if reply.outcome = only_reasoned:                          # no verdict: arrested stays in use
        return remedy(call, reply, now)
    return reply                                               # a failure; no verdict

loop_alone(call, looped_reply, now) -> reply                   # a loop with nobody to hold a trial before
    loops_alone[call.model] := loops_alone[call.model] + {now}
    return remedy(call, looped_reply, now)

remedy(call, failed_reply, now) -> reply                       # R-129; at most once for each call
    reply := ask(with_note(call, failed_reply), none, now)     # another call: what it shows convicts nobody
    if reply.outcome is looped or only_reasoned:
        return a failure that says both attempts
    return reply
```

### 4. The verdicts

```
convict(call, arrested, answered_by, now)                      # the trial is won by answered_by
    excluded[call.model, arrested, call.kind]  := (trial, "its reasoning looped; <answered_by> answered the same call", none)
    kept_call[call.model, arrested, call.kind] := call
    recent_failures[call.model, arrested, call.kind] := {}
    probe_run[call.model, arrested, call.kind] := none
    move_trust(call.model, answered_by, call.kind, +TRIAL_WON, now)
    log: convicted, now, call.model, arrested, answered_by, call.kind, the reason

release(call, arrested, looped_too, now)                       # both looped: arrested stays in use
    move_trust(call.model, arrested, call.kind, -TRIAL_LOST, now)
    if looped_too is not none:
        move_trust(call.model, looped_too, call.kind, -TRIAL_LOST, now)
    log: released, now, call.model, arrested, looped_too, call.kind, the reason
```

### 5. Trust

```
trust(model, provider, kind, now) -> a number from 0 to 1
    if measurement[model, provider, kind] is none:
        base := UNMEASURED
    else:
        (asked, failed, when) := measurement[model, provider, kind]
        weight := 0.5 ^ ((now - when) / MEASURED_HALF_LIFE)                # an old measurement says less
        base   := ((asked - failed) · weight + PRIOR_SAMPLES · UNMEASURED) / (asked · weight + PRIOR_SAMPLES)
                                                                           # measured today: 30 of 30 gives 0.94, 3 of 3 gives 0.71
    (amount, when_moved) := adjustment[model, provider, kind]
    faded := amount · 0.5 ^ ((now - when_moved) / ADJUST_HALF_LIFE)
    return clamp(base + faded, 0, 1)

move_trust(model, provider, kind, by, now)                     # what a live call adds or takes
    (amount, when_moved) := adjustment[model, provider, kind]
    faded := amount · 0.5 ^ ((now - when_moved) / ADJUST_HALF_LIFE)
    adjustment[model, provider, kind] := (clamp(faded + by, -ADJUST_MOST, +ADJUST_MOST), now)

in_use(model, kind, now) -> list of providers                  # the most trusted first; equal trust by name
    return the providers known for (model, kind) with excluded[model, provider, kind] none,
           sorted by trust(model, provider, kind, now), the highest first

preferred(model, kind, now) -> list of providers               # who is asked first
    providers := in_use(model, kind, now)
    if providers is empty:  return []
    best := trust(model, providers[0], kind, now)
    if best <= UNMEASURED:  return []
    top := the providers with trust > UNMEASURED and trust >= best - TIER, sorted by name
    if top holds every provider of providers:  return []       # nobody to put them before
    return top

most_trusted(model, kind, except, now) -> provider or none     # whom a trial is held before
    for provider in in_use(model, kind, now), in order:
        if provider is not in except:
            return provider if trust(model, provider, kind, now) > UNMEASURED else none
    return none
```

### 6. Soft evidence

```
soft_evidence(call, reply, now)                                # once for each reply read to its end that reasoned; never an exclusion
    kept := bucket[call.model, call.task]                      # the task, not the kind: over all providers
    mine := (repeats     = repeats(reply.reasoning),
             compression = compressed size / size of reply.reasoning (less is worse), or none under COMPRESS_FROM characters,
             length      = the reply's reasoning tokens)
    if count(kept) >= BUCKET_FROM:
        hits := 0
        if mine.repeats > HEALTHY_REPEATS and mine.repeats > tail(the repeats in kept, TAIL):    hits := hits + 1
        if mine.length > tail(the lengths in kept, TAIL):                                        hits := hits + 1
        if mine.compression is not none and kept holds BUCKET_FROM compressions or more
           and mine.compression < tail(the compressions in kept, 1 - TAIL):                      hits := hits + 1
        move_trust(call.model, reply.provider, call.kind, -SOFT_DOWN · hits if hits > 0 else +SOFT_UP, now)
    add mine to kept; drop the oldest beyond BUCKET_KEEP

tail(values, share) -> a number                                # the value that this share of the values lie below
    return sorted(values)[min(count(values) - 1, floor(share · count(values)))]
```

### 7. Passing failures

```
passing_failure(model, provider, kind, why, now)               # once for each asking failed in passing; R-247
    if excluded[model, provider, kind] is not none:  return
    failures := the failures in recent_failures[model, provider, kind] later than now - FAILURES_WINDOW, and (now, why)
    recent_failures[model, provider, kind] := failures
    another := some other provider with excluded none for (model, kind) passed the scan for it, or answered a call of it here
    if count(failures) >= FAILURES_TO_EXCLUDE and another:
        excluded[model, provider, kind] := (failures, the failures and their days, now + FAILURES_EXPIRE)
        recent_failures[model, provider, kind] := {}
        log: excluded, now, model, provider, kind, the reason

answered(model, provider, kind)                                # once for each reply with an answer
    recent_failures[model, provider, kind] := {}               # its earlier failures were an outage
```

An exclusion whose `until` has passed is none.

### 8. Probes

```
when_a_job_starts(now)                                         # beside the job; the job never waits for it
    if not probes_allowed:  return
    if now - last_probe_asking < PROBE_EVERY:  return
    last_probe_asking := now                                   # the hour's turn is taken, whatever follows
    choice := next_probe(published(every model with a measurement or anything learned), now)
    if choice is not none:
        (model, provider, kind) := choice
        probe_asking(model, provider, kind, now)

next_probe(models, now) -> (model, provider, kind) or none     # the probe asking most worth making
    if some (model, provider, kind) with model in models has probe_run not none:
        return it                                              # a run in progress goes on first
    for each model in models and each kind, with fewer than POOL providers of in_use(model, kind, now) trusted above UNMEASURED:
        candidates := the providers with excluded[model, provider, kind].source one of scan, trial, probe,
                      and probe_ended[model, provider, kind] none or earlier than now - RETRY_AFTER
        if candidates is not empty:
            return (model, the candidate whose measurement has the largest share answered, kind)
    stale := every (model, provider, kind) with model in models, provider in in_use(model, kind, now),
             trust(model, provider, kind, now) > UNMEASURED and measurement.when earlier than now - RECHECK_AFTER
    return the one of stale measured longest ago, or none

probe_plan(model, provider, kind) -> list of calls             # a provider's probe run, in order
    plan := []
    if kept_call[model, provider, kind] is not none:
        plan := plan + SAMPLES times kept_call[model, provider, kind]
    for each probe in scan_probes(kind) that is not an easy control:
        plan := plan + SAMPLES times probe
    return plan

probe_asking(model, provider, kind, now)                       # one asking of the run; a run takes many
    plan := probe_plan(model, provider, kind)
    made := probe_run[model, provider, kind], or [] when none
    outcome := scan_sample(model, provider, plan[count(made)])
    if outcome = unreachable:  return                          # nothing is known of its serving: the run waits
    made   := made + [outcome]
    failed := the count of outcomes in made other than answered
    if failed >= PROBE_FAILURES:                               # the run is over: it stays out, or is left out
        if excluded[model, provider, kind] is none:
            excluded[model, provider, kind] := (probe, "failed <failed> of <count(made)> probe askings", none)
        measurement[model, provider, kind] := (count(made), failed, now)
        probe_run[model, provider, kind] := none;  probe_ended[model, provider, kind] := now
        log: probe failed, now, model, provider, kind
    else if count(made) = count(plan):                         # passed: it is used again
        excluded[model, provider, kind] := none
        adjustment[model, provider, kind] := (0, now)
        recent_failures[model, provider, kind] := {}
        measurement[model, provider, kind] := (count(made), failed, now)
        probe_run[model, provider, kind] := none;  probe_ended[model, provider, kind] := now
        log: probe passed, now, model, provider, kind
    else:
        probe_run[model, provider, kind] := made
```

`./stevinctl providers probe <model> <provider> <kind>` repeats `probe_asking` until the run ends: one provider's whole probe, asked at once.

What each rule is for:

- **Kind and task are two keys.** A provider's fault shows by kind of call: it can answer text and fail images. What a healthy reasoning looks like differs by task: a proof search reasons long and in Lean, a transcription does neither. So exclusion, trust and probes are by kind, and replies are compared by task.
- **The loop is seen on the stream**, not when the reply ends: the difference is the money. In a scan of 51 providers the detectors cut runaways at a median of 16 000 tokens of reasoning.
- **Only repeats cut.** Text that compresses to little is a loop's sign too, but Lean's own text compresses nearly as far (Mathlib in windows of 8 000 characters: a median of 0.30, a tenth under 0.25), so compression is soft evidence, and the scan, whose probes hold no Lean, is the only place it ends a reply.
- **The trial is the call unchanged.** A call asked again with a note or with less reasoning is another call, and what it shows says nothing of the first provider. `remedy` comes only after the trial is lost, or where none can be held.
- **Conviction on one trial.** The providers that serve a model well looped in none of 30 samples each in the scan, the others in 4 to 19 of 30: one comparison with a trusted provider is strong evidence.
- **Who answers gains, whoever it is.** The trial is asked first of the most trusted provider; when that one fails in passing and another answers, the answer still convicts, and the trust goes to the provider that gave it.
- **Passing failures are not tried.** No answer, an empty reply and a reply cut mid-thought are often outages: they leave a provider out only when they repeat, and only for a time (R-247), and such a provider comes back by itself, without a probe.

## Requirements

### R-249 · A reasoning that loops is cut, and its provider is tried against the most trusted one on the same call

While a reply streams and until its answer begins, its reasoning MUST be looked at for a loop, and the call MUST be cut when one passage occurs fifty times; nothing else about a reasoning cuts a call (R-50). The reasoning cut MUST be kept (R-129).

Where the model has another provider that can be asked, the provider that served the loop MUST NOT be asked that call again, and the same call, with its messages, tools, reasoning and limits unchanged and no note added, MUST be asked of the most trusted provider, or, where none is trusted above a provider nobody measured, of any other. If that reply answers, the first provider MUST be excluded for that model and kind of call (R-246) until it passes a probe (R-251) or the mathematician puts it back, with the loop and the provider that answered as its reason, and the call MUST be kept on the installation to probe it with. If that reply loops too, the first provider MUST stay in use, both providers MUST lose a little trust (R-250), and the call MUST be asked again as R-129 says. A model's price MUST NOT keep a call with a provider that looped.

Where the model has no other provider, there is no trial, and the call MUST NOT be asked unchanged of the provider that looped on it: it MUST be asked again as R-129 says. A model that loops three times within half an hour with no other provider to ask MUST NOT be asked again in that time: a call to it MUST fail at once, without a model call, saying on its row that the model keeps looping and advising the mathematician to choose a different model (R-94, R-130).

Every arrest, conviction and release MUST be logged with its time, the model, the providers, the kind of call and the reason.

### R-250 · Each provider has a trust, from what was measured and what its calls showed; it orders and never excludes

For each model, provider and kind of call there MUST be a trust from 0 to 1, computed from records by a fixed rule: the share of the provider's measured samples it answered, drawn towards the trust of a provider nobody measured the fewer the samples and the older the measurement, plus what its live calls added to or took from it, which MUST be bounded and MUST fade with time in both directions. A provider nobody measured MUST rank behind a provider measured and found good, whatever the count.

A call MUST ask first the providers trusted above an unmeasured one and within a small margin of the most trusted, in an order that turns with the conversation, the others remaining as fallbacks; no order is given when that is every provider known.

The reasoning of every reply MUST be compared with the replies kept for the same model and task, over all providers, once twenty are kept: how often it repeats one passage, how far it compresses, and how long it is. A reply in the bad tail of its task MUST take a little trust from its provider and an ordinary one add less; neither MUST exclude a provider or cut a call. The comparison MUST be within the task, never across tasks.

### R-251 · A provider left out comes back by a probe, asked while the installation is used

A provider excluded by a trial (R-249) or by a scan (R-246) MUST come back when it passes a probe: the call it was convicted on, if one is kept, and each of the scan's probes of that kind but its easy controls, three times each, every asking pinned to that provider alone, capped as a scan's reply is, and named as a scan names a reply. The probe MUST end at the second failure, and the provider then stays out; with every asking made and fewer than two failures the provider MUST be used again. A probe that ended, passed or failed, is the provider's measurement (R-250). A provider in use that fails a probe twice MUST be left out.

Unasked, the workspace MUST ask at most one probe asking in an hour, over all its processes, and only when a job starts, so that an installation that is not used spends nothing; and only for models whose weights are published. It MUST choose a probe in progress first, then a provider left out of a model with fewer than three trusted providers (never one left out for passing failures, which comes back by itself, nor one whose probe ended within the last seven days), then a trusted provider measured more than thirty days ago. An hour in which nothing is found to probe has had its turn. The mathematician MUST be able to turn these probes off (the gear's Models tab, where the most one hour can cost for the page's models is said), and to have one provider's whole probe asked at once. A probe spends from the day's one limit (R-50) and stops at a hold (R-108).

`./stevinctl providers use-again` MUST put a provider back without a probe: an override for the person who answers for the installation.

## Not built / open

A share of calls sent on purpose to providers that are not the most trusted, so that soft evidence compares providers on like calls: today the trusted providers get nearly every first asking, and the others mostly the calls that failed elsewhere.
