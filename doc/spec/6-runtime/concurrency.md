---
title: "Concurrent work"
order: 20
---
# Concurrent work

Jobs are isolated per row and lane, but what they produce is shared by the page: its definitions, statements and rows, the day's money, the kernel's slots. Many jobs run at once, and the mathematician taps while they run. Invariant 9 (`8-invariants/invariant-9.md`) says that concurrent work behaves as if it had happened in some order; this module states what that requires of the code. What a job is told about other jobs lowers collisions and guarantees nothing; the check at the write does the guaranteeing. No race can reach a mark, since every result passes the certificate check against the signed statement (invariant 1): these rules protect the mathematician's time and trust.

## Design

What depends on another job's work is decided when it is written, against the page as it then stands, not when it was read (R-198, R-199). Every job can see what is running (R-200). Every running thing has an owner that can stop it: a reset, a hold and a cancel reach everything that writes to the page (R-202, R-204). A tap says what the mathematician saw, and a tap on something since changed is refused or asked about, never acted on (R-201). An undo takes back one job's work and nothing signed (R-202). The Chair speaks of jobs on the driver's word (R-203), and shared resources near their limits are taken in turn (R-205).

A job may wait for a job, and then says so in its row's note (`6-runtime/jobs-waits-and-failures.md`). Parallel work stays: no rule here runs jobs one after another. Every race found becomes a test that states its interleaving, as every exploit route is a fixture.

## Calls

| Call | What it is told | What it is not told |
|---|---|---|
| Every job, at its first prompt; every Chair turn | "At work now": what else is at work on the page, as agent, verb, row and seconds (R-200). Every call given the page tools may ask for the list as it stands with `page.at_work` (`5-agents/context.md`). | Those jobs' prompts and replies. |

## Requirements

### R-198 · What a formalisation proposes is decided at the write

What a formalisation job proposes MUST be decided at the write: under one lock per page, held for reading and writing and never over a model call, the definitions MUST be read again before a proposed row is published and before its claim is read back and frozen. A name that is free is written. A name or a term another job wrote meanwhile is that job's: first write wins, there MUST NOT be a second row, and the claim is put together on the row that exists, by code, else by one call of the statement stage (`3-statements/sign-off.md`). Two definitions the mathematician asked for remain a clash, theirs to choose (`3-statements/definitions-and-assumptions.md`).

### R-199 · A definition row keeps to its own names

A definition row MUST NOT declare a name beyond its own words that another definition row owns. A statement left resting on a version of a definition other than the one signed MUST be stated again on the signed one, by code first; a signed or proved statement MUST NOT be touched. A row stated by another job meanwhile MUST NOT be stated a second time. An offer to replace a definition extends to a row not yet signed, where the tap writes the Lean on the row and opens no review.

### R-200 · The register of running work

The driver MUST keep one record per running thing, in memory and not in the page's log. A job's first prompt MUST carry an "at work now" block of at most 400 characters, left out when nothing else runs; `page.at_work` MUST give the list as it stands. The Chair MUST see it on every turn and MUST NOT start a job on a row a job is producing, whether or not that row carries a progress note.

### R-201 · A signature names the newest statement, and a tap carries what it saw

A signature MUST name the row's newest statement, or the one signed already; a signature of another MUST be refused. A tap MUST carry what it saw (the statement, the lanes at work). Prove on a statement since replaced MUST be refused. A tap that saw no job running MUST NOT be taken for a second tap on one (R-76): it starts nothing, and the row says so. An event sent again (a lost acknowledgement, a reconnecting tablet) MUST be acknowledged and not applied.

### R-202 · Undo by job, and the queue of waiting verbs

Events carry the identifier of the job that wrote them. An undo MUST take back the work of the job it stops, by that identifier, and nothing signed; an event without one falls back on the rule of the clock, the events on the row since the tap that started the job. Verbs waiting on a lane MUST be a list; a cancel, a hold and a reset take them back with their requests. A request of the driver's own MUST NOT count as a second tap. Replies and evidence (an attack, a counterexample, a test) MUST name the statement they are about and say so when it is no longer the row's.

### R-203 · What the Chair may say of a job

The Chair MUST NOT say a job started except on the driver's word. What landed on the page during its turn and that it could not have read MUST be said under its reply, by code, with no model call.

### R-204 · A review's job, resets and late writes

A review's job MUST stop when its review closes, and MUST read each row as it stands when it reaches it. Accepting a review MUST check its gate and write its events in one step under the page's lock, and a signature carried by a review MUST pass the gates of any signature. A reset MUST cut everything that writes to the page, the Chair, reports and detached tasks included; a hold MUST reach detached tasks. A late write to a page deleted or archived MUST write nothing. What a branch inherited MUST survive a reset of its parent, and a gate MUST read the fold of the branch its socket is on. A report's facts MUST be those of the moment its prose read.

### R-205 · Shared resources near their limits

Near the day's limit a model call MUST wait, for a bounded time, behind the calls in flight that may reach the limit, and is then checked as any call is. A certificate of another text than the challenge MUST be refused. A Lean run takes a token of the machine's pool of Lean runs (R-186); a run frozen by the hold MUST give its token back and take one again before it is thawed. Consent and the central log MUST be changed as one step across processes, and a paper's index MUST be written whole.

## Not built / open

- **The races of a proof tree** are not covered here: a toolkit read, extended over a long planner call and written back (the last writer wins); siblings that share no compiled facts; a proof arriving from elsewhere that stops nothing; an adoption or a selection during a tree; two searches of one negation; sibling restatements that each pass alone and fail together. `4-proof/hidden-step-trees.md` and `4-proof/assembly-and-reuse.md` say what is built there.
- **Egress limits per account** are not shared between the accounts of one machine: each account's gateway counts its own requests.
- **The row's ticker** does not show a job waiting for a job: the wait is said in the row's note, and the Chair can say the rest.
- The path taken when two jobs do collide on a definition's name (R-198) is covered by tests only; it has not been seen to fire on a live page (unconfirmed, checked 2026-10-30).
