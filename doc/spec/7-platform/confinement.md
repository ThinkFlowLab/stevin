---
title: Confinement of every program a model wrote
order: 40
---
# Confinement of every program a model wrote

The agents write programs: the Experimenter's Python and computer-algebra scripts, the prover's Lean, the Chair's Python over the page's records, the report's LaTeX. Any of them may be wrong or hostile, since a model's output can be steered by what it read, and Lean executes code while it elaborates. So every such program runs behind walls, and the services that run them refuse to work unless the walls hold (R-63). This is what makes "programs a model wrote have no network" true whatever is consented (`8-invariants/invariant-6.md`), and it is one half of the adversarial prover: the proof is built inside these walls, and its statement is compared outside them (`8-invariants/invariant-4.md`).

## Design

The mathematician does not see the walls; they see their effect: a program that reaches outside fails, a program over a cap is ended, and a service whose self-test failed runs nothing, each saying so (R-63). Where a run may happen is consent (`7-platform/consent.md`) (experiments, kernel checks); the storage hold that freezes a run is money and storage (`6-runtime/money-and-storage.md`).

## How it works

**One chain of walls** serves the sandbox service and the kernel service. From the outside in: a transient unit with the memory, task and input-output limits and a filter that refuses every socket family; a trusted supervisor outside the walls that keeps the wall clock, clips the output and reads the memory peak; fresh user, mount, network, inter-process and process namespaces with their own `/proc`; a second user namespace in which every capability is gone; and a file allow-list. What is inside differs with the work:

| Shape | For | The file view |
|---|---|---|
| The sandbox | The Experimenter's programs, the Chair's Python, the reading of a fetched or attached document, the report's compile | Python in a virtual environment of its own (never the server's), or a container without network for Sage, GAP, PARI/GP, Maxima and Singular; one scratch directory |
| A Lean compile | A compile turn, a replay by a checker | The Lean project, the toolchain and Mathlib read-only; nothing writable, or the run's own build directory; only the toolchain's programs executable when Lean reads a model's file, so its code starts no program |
| A certification | `lake comparator`, which confines the code it builds with a sandbox of its own (bwrap) | A new root that holds only what the allow-list would grant (the system's programs, a few system files, `/dev`, a fresh `/proc`, the certification's own project, the toolchain and Mathlib; read-only but the project), into which the walls pivot before any code runs |

The certification shape exists because bwrap cannot start under a file allow-list enforced by Landlock. Every certification runs in a Lean project of its own (R-5 in `3-statements/certificate-and-kernel.md`).

## Requirements

### R-63 · Every model-written program runs confined, Lean included

Every program a model wrote MUST run confined, Lean included:

- no network and no socket of any family, sockets being refused as such because file rules do not stop a connection to a socket file (a container daemon's);
- a file view by allow-list: the system's programs and libraries read-only, the tools the run needs and one writable scratch directory; the home directory and the repository out of reach, the model key with them;
- a memory cap with swap forbidden, so that a run over its cap is killed and never swapped; a task cap; a wall clock; clipped output;
- a cap on what it writes: the run's directory MUST be measured while it runs, every half second, and the run killed past its cap;
- for Lean reading a model's file in a compile, no program but the toolchain's executable: the code a file runs while it is elaborated MUST NOT start a program there (in a certification, `lake comparator`'s own sandbox needs the system's programs, which stay executable inside the same walls); and for every Lean run an environment that holds only what Lean needs, no key, token or secret of the workspace's, directly or through `/proc`.

A kernel configured without its walls (`[kernel] sandbox = false`) MUST NOT start, outside the test suite.

A program that tries to reach outside fails and its output says so; a run ended at a cap says on its row which cap. Every step of the walls MUST fail closed: if a namespace or a rule cannot be set up, the program does not run. The service that runs such programs MUST send the known escapes through its own walls at start (reading the home directory and the model key, opening a socket of each family, reaching the container daemon, writing outside the scratch directory, paths outside the allow-list); the slow test suite's attack set also reads the environment's key and token variables and the workspace's tokens, starts a program, and reads another account's home and MUST NOT run anything unless every one is refused; the button that needs the service then says why. A new escape MUST be added to the self-test and to the attack set of the slow test suite, as every exploit route of the certificate check is a fixture. What a run finds is evidence for the small print, never a mark (R-7).

A certification on `lake comparator` MUST run in walls of a shape of its own: the same unit, limits and namespaces, and in place of the file rules a new root that holds only what those rules would grant (an allow-list), into which the walls pivot before the code runs. The one socket family bwrap needs for its loopback MAY be allowed there, in an empty network namespace where it reaches nothing; sockets to files stay refused. The escapes MUST be sent through that shape at start twice, as a challenge and as a solution, and a write bwrap lets into its own temporary file system MUST NOT be found outside afterwards.

A job's compiles MAY go to a warm Lean of that job alone (R-270); it runs in the shape of a Lean compile like a cold one.

The Chair's Python MUST run here too, over a read-only copy of the page's records sent beside the program, and only in a sandbox on a machine the mathematician controls, whatever the consent for experiments, because the records stay where the workspace runs. At the storage hold a run MUST be frozen, not killed, and its wall clock MUST count only its unfrozen seconds; it finishes after the mathematician says continue.

### R-270 · A job's warm Lean

A compile that names a session MAY go to a warm Lean, a Lean process that imported its first file's imports once and
elaborates each later file with the same imports against them (`kernel/lean/Warm.lean`): it MUST answer what a cold
`lean --json` would for the same file, its exit code included, and every file MUST start from the imported environment
alone. A file whose imports differ MUST be compiled cold, since Lean cannot import twice in one process. A session MUST
be one job's (a row's formalisation, plan and proof search), never shared between jobs, pages or accounts, since a
file's code runs in its process and could change what it says of a later file; it MUST run behind the walls of a Lean
compile (R-63), its standard input and output the kernel's, and MUST be stopped when its process ends, when it prints
outside a request, when an answer does not end with its request's nonce, when a request runs past its clock, and when
idle. Its answers are as untrusted as a cold run's (R-253): nothing is accepted on them; a certification stays cold, in
a project of its own (R-5). A freeze that names a session is checked there too (R-14).
