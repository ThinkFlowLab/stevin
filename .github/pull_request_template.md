<!-- AGENTS.md, "Every change: an issue and a pull request". Write for a reviewer who has not seen the work, in plain English and full sentences, as your own text: give a decision as its reason. Every section filled, or "none" with why. The title: one short sentence that says what changes, at most 72 characters, no colon or list of parts. No machine attribution (AGENTS.md, "Attribution"). -->

Closes #

## The problem

<!-- What went wrong or what was missing, as the person using Stevin meets it. For a fix, the cause. Why the change is made this way and not another. A plan over several pull requests is a file under doc/, pointed at here. -->

## The change, file by file

<!-- For each changed file: what changed and why, in a short paragraph. The tests are one entry. -->

## Left out

<!-- What was not done, and why; the risks. -->

## Test

<!-- The test that fails before this change and passes after it. -->

## Suites

<!-- Every suite's verdict line: scripts/check.sh all --here, and net or gpu where they apply. -->

## Seen live

<!-- What was done on the page after scripts/restart.sh and what was seen, with the numbers (uv run python -m agents.report --board B --page P); every number with the file it came from. Or why it can only be seen live later. -->

## Specification

<!-- The modules of doc/spec/ this changes (an interaction rule, a requirement, a mockup, a prompt's composition, Figure 9 or a module's Calls table, an invariant's written case), or "none". The edits are in the commits; a design invariant changes only with the maintainers' written case. -->

## Decisions

<!-- The decisions this makes, each with its why, or "none". -->
