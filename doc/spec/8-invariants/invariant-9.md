---
title: "Invariant 9 · Concurrent work behaves as if it had happened in some order"
order: 100
---
# Invariant 9 · Concurrent work behaves as if it had happened in some order

Jobs are isolated per row and lane, and they run in parallel (invariant 8); what they produce is shared by the page. The invariant is not "no races", which cannot be checked. It is that whatever happens concurrently, the page ends in a state that some order of the same work, one piece after another, would also have produced. How it is carried out is concurrency (`6-runtime/concurrency.md`) (R-198 to R-205).

## The rules

1. **Decided at the write.** Whatever depends on another job's work is decided when it is written, against the page as it then stands, not when it was read. For definitions: checked at the write, and the first write wins.
2. **Every job can see what is running.** A register of what is running is told to every job and to the Chair. What a job is told lowers collisions and guarantees nothing; the check at the write does the guaranteeing (gates in code, not prompts).
3. **Every running thing has an owner that can stop it.**
4. **A tap says what it saw.** What the mathematician signs or taps says what they saw; a tap on something since changed is refused or asked about, never acted on.
5. **A job may wait for a job, visibly** (invariant 8).
6. **A mark never depends on order** (invariant 1): every result goes through the certificate check against the signed statement.
7. **Parallel work stays.** The remedy for a race is never to run less at once.
8. **Every race found is a test**, as every exploit route is a fixture.

## Not covered

The races inside a proof tree are not covered by this invariant.
