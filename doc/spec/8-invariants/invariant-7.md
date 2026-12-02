---
title: "Invariant 7 · Readable output is part of the deliverable"
order: 80
---
# Invariant 7 · Readable output is part of the deliverable

A proof that no human can explain is treated as incomplete. The kernel's acceptance says a proof exists; a mathematician needs to know why the statement is true.

## The rules

1. **A breakdown behind every `proved`.** The Critic writes the breakdown behind every `proved` mark; a certificate without it is shown as incomplete (R-8; Critic (`5-agents/critic-and-attack.md`)).
2. **The breakdown names what was used.** When the Lemma retriever closed the statement with a theorem of Mathlib, the breakdown names that theorem, and the certified file of a closing attempt is the explicit term, without a search in it (R-70).
3. **A proof in parts is read in parts.** A proof certified as modules is read by the Critic as its parts in order, each with what it proves, the parts it uses and its module; one certified as a single file is read as that file.
