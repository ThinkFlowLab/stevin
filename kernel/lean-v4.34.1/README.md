# The kernel project of v4.34.1, kept for re-checks

Certificates graded with Lean v4.34.1, Mathlib `d13f23b` and `leanprover/comparator` `d03acab` are re-checked here, by
`./stevinctl recheck`, until the recipe each archive carries (`lean/environments/`) takes its place and this directory goes.

The same lakefile and manifest as `kernel/lean` had under v4.34.1. `mathlib-project` is a link to the Mathlib project of
that revision (on the worker `/srv/stevin/mathlib`), made by `kernel/tools/earlier.sh`; comparator, lean4export and
nanoda are the ones `kernel/tools/setup.sh` built for v4.34.1. Named in the configuration as
`[kernel] earlier = [{ lean_dir = "kernel/lean-v4.34.1", mathlib_project = "/srv/stevin/mathlib" }]`.
