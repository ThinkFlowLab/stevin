# Releasing Stevin

A release is the code at a tag with the index files a basic install downloads attached to it. Tags are calendar names:
`YYYY.MM-rcN` for a release candidate, `YYYY.MM` for a release. `scripts/release.sh` makes one, in three steps:

1. `scripts/release.sh <tag>` says what the release would carry;
2. `--write` stamps the files' sha256, the tag (in the README's Windows install too, for a release, and for a candidate while no release is out) and the version in a pull request;
3. `--publish`, after that pull request is merged, tags `main` and makes the GitHub release.

This file is the **release checklist**: what is tried before `--publish`, so that the most basic uses work for someone
who has just cloned the repository. It is about whether Stevin works. Whether the repository shares only what it
should is a separate check, kept with the project's records.

## How it is used

Copy the checklist below into the description of the release's `--write` pull request, and tick each box there as it is
done, with what was seen (a number, a screenshot, the line that failed). That pull request is the release's record.

- **Order.** The automatic part runs first. The by-hand part runs on a computer that has never had Stevin, or under a
  HOME of its own (`scripts/fresh-install.sh` makes one).
- **A failure** is fixed before the release, or written down in the pull request as known, with an issue. A candidate's
  notes name it too; a release's notes name it only when it can stop someone from installing or using Stevin.
- **What only some can try.** An item that needs a machine the maintainer does not have (macOS, a given tablet) says
  who tried it, or that nobody did.
- **A release candidate** may go out with items open, each named in its notes.
- **A release** has the code of a candidate that was tried, with nothing changed but its name. An item that was done on
  that candidate counts for the release. An item that was not is done before the release, or the pull request says
  under it on which version it was last tried, or that nobody has tried it, and gives the reason for not waiting. Open
  issues do not hold a release back.

## The checklist

### 1. On the release's commit, automatically

- [ ] CI is green on `main` at the commit to be tagged.
- [ ] `scripts/check.sh all --here` on a machine with many cores: every suite's verdict line in the pull request, and
      every failure either fixed or shown to fail on the previous release too.
- [ ] `scripts/check.sh net` passes (the model client and the proxy, against the live model service).
- [ ] `scripts/fresh-install.sh --branch main`: a clean clone under a HOME of its own. Setup finishes, the kernel's
      self-test passes, and the whole certificate check of the replayed proof passes. Write down setup's minutes and
      the disk it took.
- [ ] `./stevinctl --version` names the version the tag will have.

### 2. Installing, by hand, following README.md and nothing else

- [ ] **Linux desktop** (Ubuntu LTS or similar). `git clone`, then `./stevinctl setup` answered interactively:
  - it names what the computer lacks, with the command for each;
  - it asks for the model service, and the key, pasted with a mark shown per character and none of it in sight, is stored with mode 600;
  - it shows the consent preview and turns consent on only on a yes;
  - it ends with Stevin running and the page's address.
- [ ] **WSL2 on Windows 11**, the same.
- [ ] **A headless Linux server over SSH**, the same.
- [ ] **macOS or native Windows**: setup refuses in one sentence and changes nothing.
- [ ] **Setup a second time** over the first: it finishes in seconds and changes nothing.
- [ ] **The index files** are downloaded from the release and checked against their sha256, not built. Done after
      `--publish`, on a fresh clone of the tag, for every release except the very first.
- [ ] **What is missing is said:** with Go removed, without user namespaces, or with Landlock refused (a seccomp filter
      on `landlock_create_ruleset`), setup says at step 1, before any download, what is missing and how to add it; on a
      distribution that is not Debian's (Fedora), with that distribution's command.
- [ ] **An old Python:** on Ubuntu 22.04 (Python 3.10), setup gets a Python through uv and goes on.

- [ ] **The WSL distribution:** `vm/build-wsl.sh` on the release's commit; on a Windows 11 computer that has no Stevin,
      `install-stevin.ps1` from the release's files installs it. Before `--publish` it runs from the folder
      `vm/build-wsl.sh` wrote, copied to the computer, in PowerShell in that folder (Windows' default policy refuses to
      run a script file; `Get-ChildItem . | Unblock-File` first when the files were downloaded):
      `powershell -ExecutionPolicy Bypass -File .\install-stevin.ps1 -From .`
      The first launch asks for a password, the model service, its key, the models
      and the consent, and opens the page in the Windows browser. Closing its last window stops Stevin (the page
      no longer answers); opening `Stevin` again starts it, and so does opening it after `wsl --shutdown`.
- [ ] **Updating from the previous release:** in an installation of the previous release (the WSL distribution, and a
      Linux install from its tag) with a page on it, `./stevinctl update` after `--publish` names this release, updates
      to it and starts Stevin again, and the page is there as it was. Done for every release except the very first.

### 3. Basic use, in the computer's own browser

- [ ] A new board and page. Write with the mouse or a pen, type text, and lasso it: a reading and a row appear in
      the margin.
- [ ] **The Chair:** a question typed to it is answered, and the Stop button stops a long answer.
- [ ] **A simple claim to `proved`:**
  - Formalise gives a statement with a read-back;
  - after the signature, Prove ends in `proved` with a certificate;
  - the Critic's breakdown is shown.
- [ ] **A well-known theorem:** Literature finds it, and the row is marked `known` with its passage.
- [ ] **The Experimenter:** a small numerical check runs in the sandbox, and a plot is drawn as ink.
- [ ] **Money:**
  - the daily limit is shown on the status strip;
  - with a small limit set in the gear, the hold appears and waits for continue or cancel.
- [ ] **The record:** export the page, and `./stevinctl recheck <archive>` passes on the computer.
- [ ] **The gear's model dialog:** it lists the models; a shortlist saved there appears on the toolbar; a page's model
      changed there is the one its next job runs on.

### 4. A tablet

- [ ] **On a home network:**
  - `./stevinctl door on`, `./stevinctl restart`, `./stevinctl door pair`;
  - the tablet opens the link, installs the computer's root from the pairing page, and pairs;
  - the pen writes, a lasso is read, and the Chair answers.
- [ ] **Unpaired:** another device on the same network reaches only the pairing page, and a spent link is refused.
- [ ] **Taking a device off:** a device taken off in the gear is refused at its next request.
- [ ] **Consent from the tablet:** a consent turned on there waits until it is confirmed on the computer.
- [ ] **Voice**, where consent allows it: the talk button on the tablet works over the door.
- [ ] **On a network that keeps devices apart**, the hotspot how-to followed as written:
  - Linux: `scripts/tablet/hotspot-linux.sh`;
  - Windows with WSL: `./stevinctl tablet up`;
  - its *Undo* section leaves nothing behind.
- [ ] **Removing the root:** the tablet's root is removed as the how-to says.

### 5. Model services

- [ ] **OpenRouter**, the default: every call charged, and the status strip shows the day's spend.
- [ ] **A second model service** where one is at hand (another router, a provider's own API, or a vLLM or SGLang
      server of one's own):
  - a page's model set to `<name>:<model>` runs there and is charged;
  - a model with no price on a service that reports no cost is refused with its sentence.
- [ ] **Without consent to models**, nothing is sent, and the page says why.

### 6. Then

- [ ] **The release notes**:
  - of a candidate, for the people who test it: what changed since the version before, the items left open, and the
    known failures with their issues;
  - of a release, for someone who has never seen Stevin: what it does, or what is new since the last release, and what
    can stop an installation (a kernel that is too old, a slow download) with what to do about it. Open items and other
    known failures stay in the pull request and the issues.
- [ ] **Publishing:** `scripts/release.sh <tag> --publish`, on the maintainer's word, from `main` at the merged
      `--write` pull request.
- [ ] **The published release:** a fresh clone of the tag installs with the index files downloaded from it.

## stevin-ink on PyPI

The recognition library in `ink/` is published to PyPI as `stevin-ink`, with versions of its own: `MAJOR.MINOR.PATCH`, by
semantic versioning, released when the library changes, not with every release of Stevin. The workflow `.github/workflows/publish-ink.yml` uploads
it by PyPI's trusted publishing, so no token is kept anywhere; a version once on PyPI can never be replaced, only
yanked, so a mistake is mended by the next version.

Once, before the first release, the maintainer:

- has an account on PyPI and one on TestPyPI, each with two-factor login;
- registers on each a trusted publisher for the project `stevin-ink`: owner `ThinkFlowLab`, repository `stevin`,
  workflow `publish-ink.yml`, environment `pypi` (on TestPyPI `testpypi`);
- makes the two environments in the repository's settings: `pypi`, with the maintainer as required reviewer and
  deployments from tags `ink-v*` only, and `testpypi`.

Each release:

1. A pull request sets the version in `ink/pyproject.toml` and adds its entry to `ink/CHANGELOG.md`, raising MAJOR,
   and saying first, if it breaks code written for the version before; MINOR for a new feature; PATCH for a fix. The workflow `ink-package` builds the package and tests it
   installed, on every Python the package names.
2. After the merge, the workflow `publish-ink` run by hand on `main` uploads that version to TestPyPI. Its page is
   looked at there, and it is installed once, in an empty environment:
   `uv pip install --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ stevin-ink==<version>`.
3. The tag on that commit, `git tag -a ink-v<version> -m "stevin-ink <version>" && git push origin ink-v<version>`,
   starts the upload to PyPI, which waits for the maintainer's approval in the run.
4. The PyPI page says the version, and `pip install stevin-ink==<version>` in an empty environment installs it.

What the library promises across versions is its interface as `ink/README.md` describes it: `read_items`, `read`,
`items`, `Model`, `Profile`, `Context`, `Row`, and the fields of a `Reading`, an `Items` and an `Item`. A change to them is said in the changelog;
one that breaks code written for the version before is a new MAJOR version, and is avoided where a deprecation over
one MINOR version will do.
