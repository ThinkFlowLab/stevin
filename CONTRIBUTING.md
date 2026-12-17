# Contributing to Stevin

Thank you for helping. Stevin is licensed under Apache-2.0 (`LICENSE`); a contribution is made under the same licence.

A question, an idea or feedback on how Stevin answered goes to Discussions or the Lean Zulip, and a security problem
is reported privately: `SUPPORT.md` and `SECURITY.md` say where.

## Conduct

Stevin follows the [Contributor Covenant, version 3.0](https://www.contributor-covenant.org/version/3/0/code_of_conduct/).
To report a possible violation, write by direct message on the Lean Zulip (<https://leanprover.zulipchat.com>) to the
maintainer `SUPPORT.md` names. A report is handled in private.

## Every change: an issue and a pull request

The route we recommend: an issue first, on the form of its kind (`.github/ISSUE_TEMPLATE/`); then a branch, and a pull
request on the template, squash-merged after review. The issue says why and the pull request says how, and a reviewer
reads both. The pull request explains the change in plain English to someone who has not seen the work: the problem
first, then what changed in each file and why, then how it was tested. Its title is one short sentence that says what
changes. For a small fix of your own (a typo, a broken link, a plain bug) a short pull request is enough: the problem
in a sentence, what each changed file does, and the fast suite's verdict line (*Tests*, below). When a change alters what Stevin does, the modules of
`doc/spec/` it touches change in the same pull request.

`AGENTS.md` is how to work here: the procedure in full, the rules for comments, the design invariants, the suites and
the writing conventions. A contribution made with a coding assistant follows that procedure in full, with no short
route: the issue first, and every section of the template filled in.

## Coding assistants

Use any you like; its instructions are `AGENTS.md`. You answer for what you submit, so the record names you, not the
tool: no `Co-authored-by:` trailer or "Generated with" footer for an assistant in a commit, a pull request, an issue
or a comment, and no commit under an assistant's identity (`AGENTS.md`, *Attribution*). A co-author who is a person is
credited as usual. `python3 scripts/attribution.py install-hook` (done by `./stevinctl setup`) installs a `commit-msg`
hook that removes such a line, and CI's check `attribution` refuses a pull request that has one. Dependabot is not a
coding assistant: its updates of the lock files are the package manager's work and are merged under its own name.

## Tests

Stevin runs on Linux only (WSL 2 on Windows counts), and so do its tests: on macOS some of the fast tests fail. On
Linux the fast suite needs nothing but `uv` and runs in seconds:

```
uv sync
scripts/check.sh            # the fast suite, with a verdict line (or: uv run pytest)
uv run ruff check .
```

CI runs the fast suite on Python 3.12 and 3.14, the linter and a secrets scanner on every pull request. The other
suites (`slow`, `net`, `gpu`, `docker`, `browser`, `glue`) need a built Lean project, a model provider's key, the search
services or a browser; `AGENTS.md` (*Run and test*) says which suite covers which part of the code. Add a test with
every change; a behaviour that can only be seen live is the exception and the pull request says so.

## Sign your commits off (DCO)

Every commit is signed off under the Developer Certificate of Origin 1.1 (<https://developercertificate.org>): by the
sign-off you certify that you wrote the contribution, or otherwise have the right to submit it under the project's
licence, and that the record of it, your sign-off included, is public. Sign off with `-s`:

```
git commit -s -m "What the commit does"
```

which adds a last line `Signed-off-by: Your Name <your.address@example.org>` with the name and address of your git
configuration. To sign off commits already made on your branch: `git rebase --signoff origin/main`, then push again.

The check `attribution` refuses a pull request with a commit whose `Signed-off-by:` line does not carry the address of
the commit's author (`scripts/attribution.py signoff`). A commit made in GitHub's web interface is signed off for you.
