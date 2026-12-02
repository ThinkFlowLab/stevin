---
title: "Invariant 8 · Nothing blocks the mathematician"
order: 90
---
# Invariant 8 · Nothing blocks the mathematician

The mathematician is thinking, and the page is where they think. Nothing the agents do may take the pen out of their hand: no element of the page waits on an agent, and no agent waits on the mathematician. How jobs run, how waits are shown and what a failure looks like is jobs, waits and failures (`6-runtime/jobs-waits-and-failures.md`).

## The rules

1. **Every trigger is its own background job**, one per row and lane. The mathematician goes on writing, lassoing and tapping while any number of jobs run (R-48).
2. **Jobs run concurrently.** Jobs on different rows run at the same time; only the kernel's slots bound them (one Lean at a time on a laptop, many on a server). A job may wait for a slot or for another job, visibly (invariant 9).
3. **Every wait that remains is visible**, with the agent, the stage and the seconds elapsed (R-49). There is one progress note per lane of a row, so that no agent's record hides another agent at work (R-73). Every job's model call is live on its row (R-128).
4. **Every running thing can be stopped.** A second tap on a running verb stops it and touches nothing else (R-76); a live call has a Stop on its row (R-76, R-128).
5. **Nothing is put in front of a tap.** No search or other unasked work runs in front of what the mathematician asked for.
6. **A wait never counts for ever.** A job that a restart cut off ends on its row's warning sign, which says what happened and how to recover (R-95).
7. **Two waits on the mathematician exist, by design, and no other.**
   - **The hold.** When all agents together have spent the set share of the daily limit since the mathematician last acted, or the limit itself, every agent job is held until the mathematician says continue or cancel (R-108). The hold has a second reason, the storage budget: when the workspace's data has grown by a set share of its budget since the mathematician last acted, or reached the budget, the same hold comes, running programs and Lean runs frozen with their clocks stopped (R-112). The page, the panel and the kernel stay usable, and the hold is shown on every open page with what was spent.
   - **A pending change of a signed definition.** The rows that reach the changing name hold their Prove, Formalise and Re-formalize until the review is accepted or the page goes back to a commit (R-160). It is shown the same way, on the whole page; every other row stays usable.
8. **An agent never holds the mathematician's rows unasked.** A replacement of a signed definition proposed by an agent is an offer, which holds nothing; only the mathematician's tap makes it a pending change (R-167).
9. **A screen the mathematician opened is theirs to leave.** During a review the page is read-only, in a screen the mathematician opened and leaves at any moment with Cancel; nothing waits on an agent, and Accept does not either (R-161). A notice, such as that of an update, blocks nothing (R-143).
10. **Every result is shown as soon as it exists.** What an agent has found (an answer, a verdict that a question is ill-posed or cannot be answered, a counterexample, a passage) is put on its row the moment it exists, marked with what is still being done to it and by whom, and the checks that follow replace it, or withdraw it with their reason, where the mathematician sees it. A check decides what a result may claim (a mark, "checked by the Critic"), never when it is seen; an unchecked result carries no mark (invariant 1). One exception: on a tutor page a reply that states a result is read by the Critic before the learner sees it (R-145), because a learner takes what the tutor states as taught (R-233).
