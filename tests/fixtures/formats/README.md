# tests/fixtures/formats/

The record's formats (`doc/spec/6-runtime/the-record.md`, R-244): pages recorded in an older format, and the state
each folds to once migrated to today's, recorded while the fold read both formats.

- `v0/`: the recorded fixture pages as they were in format 0. The pages themselves (`../pages/`, `../ink/`) are kept
  in today's format, as an installation keeps its records.
- `v1-older-shapes.jsonl`: a format-1 page with every shape step 1 → 2 writes out (a recognition without its lasso,
  open nodes whose failure has no class or is told only in their `why`, a row's citation without the Critic's
  reading, a row offering a retired verb).
- `v2-outside-namespace.jsonl`: a format-2 page (recorded, anonymised) whose statements were all signed outside
  `namespace Page`: step 2 → 3 drops its formalisations and proofs and keeps its ink and rows.
- `expected.json`: for each, the format it starts from and the one it was recorded for (`to`), its events, and the
  sha256 of its state after the migration to `to`
  (`server/migrate.states`). `tests/test_migrate.py` checks it.

A change to the shape of an event adds a format, its step, a page here in the older format, and its state.
