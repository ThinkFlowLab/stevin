---
title: Tiers, the installation and telemetry
order: 50
---
# Tiers, the installation and telemetry

A release to other people names three tiers, three kinds of deployment: **hosted**, where an operator runs an
installation for each person; **basic**, the one-command install on the person's own computer; and **advanced**, where
the person decides what runs where. Each component may be on a machine of its own, and where it is in each tier is
Table 10 in `7-platform/machines-and-processes.md`. A tier also says which consents the setup writes by
default. It never says how a mark is computed: in every tier the mark is the fold's, from the records, by the same
rules (`3-statements/marks.md`, `8-invariants/invariant-5.md`).

## Design

The tiers are numbered by how much runs on the mathematician's own machines: Tier 1 the least, Tier 3 what they
choose.

| | Tier 1 · hosted | Tier 2 · basic | Tier 3 · advanced |
|---|---|---|---|
| For | People an operator serves | Anyone with a computer: a workstation, a laptop or a headless server | Whoever wants every component on machines they choose |
| Install | None: a link from the operator | One command (R-96) | Documented, not one command |
| Models and search | The operator's | Online: a model endpoint the mathematician names and pays, the public search services | Wherever the mathematician puts them |
| Consent by default | Every component but telemetry, web research, the check for updates and MCP | Models, speech, Mathlib search, literature search, the check for updates | None |

*Table: the tiers. In Tiers 2 and 3 the mathematician installs and runs the workspace.*

`./stevinctl setup --tier N` chooses the tier; without `--tier` an existing consent stays, and with none setup shows every component, what it sends and every place outside it would go (`./stevinctl consent preview 2`), and asks, Enter turning on the shown defaults; without a yes nothing leaves the computer until the mathematician consents (`./stevinctl consent tier 2`, or the gear). The last row is only what the setup writes; the mathematician changes any check-mark at any time (`7-platform/consent.md`, which also says what each component sends).

- **Tier 2 is the first open-source release** because most people can install it (R-96). Everything runs on the mathematician's own computer but the models and the search services, which are online: the kernel and the certificate check run there, so a `proved` means there what it means anywhere. A pen tablet joins as a peripheral of that computer, or as a client over the same network (Table 10). A laptop's kernel runs one Lean at a time where memory allows no more; a plan's steps then queue, and every wait stays visible. The public search services index a Mathlib of their own choosing: their answers are kept only for declarations that exist at the pinned revision (R-71 in `7-platform/egress-and-search-services.md`), and a release pins the Mathlib revision of its kernel; a basic install runs no Loogle.
- **Tier 3** gives total control of what runs where: the search services, the kernel and the models on machines the mathematician controls, nothing consented by default. The workspace was built in this arrangement, and a restricted network zone is one: its own model, its own search services, nothing leaving but search queries and downloads (`7-platform/hosted-and-operations.md`).
- **Tier 1** is a hosted installation: nothing to install, the operator's machines hold the records and direct only to services the operator trusts. It is described in `7-platform/hosted-and-operations.md`.

In every tier the page's model reads images, since the agents' model reads a lasso from its image; an installation whose only model reads text says so at the lasso (R-222 in `6-runtime/models.md`).

Telemetry exists because a cost per session that a new mathematician can rely on needs more sessions than the maintainers' (R-97).

## How it works

`./stevinctl setup` on a fresh clone, Linux or WSL2 (`server/install.py`, each step saying what it does). A clone
whose setup starts without a configuration is self-contained: what setup installs goes into `local/` of the folder
(git-ignored), that is elan when there is none, Mathlib, Go's and uv's downloads and caches, a Python uv installs,
landrun and the key, and `./stevinctl` gives every process it starts the environment that points there
(`ELAN_HOME`, `GOPATH`, `XDG_CACHE_HOME`, `UV_PYTHON_INSTALL_DIR`). Deleting the folder removes Stevin. An
installation configured before (a hosted account, a worktree slot, an older one) keeps the paths its configuration
names, in the home directory. The walls hide `local/keys` as they hide the home directory, and both self-tests try it.


1. **What the computer lacks**, asked before anything is downloaded, one sentence each with the command that supplies
   it for the distribution `/etc/os-release` names (`apt`, `dnf`, `pacman`, `zypper`; a plain sentence for any other):
   git, curl, uv, Go, bubblewrap, `which` (Lake's comparator finds bwrap with it); Landlock, asked of the kernel itself
   (a kernel before 5.13, one built without it, or one where it is not among the boot's security modules, `lsm=`),
   and its version: ABI 2 or later (Linux 5.19), since ABI 1 lacks the `refer` right that landrun grants on every
   read-write directory, and its best effort then applies no rule at all (on Ubuntu 20.04 and 22.04, the HWE kernel);
   user namespaces, made both ways the confinement makes them, by bwrap and by `unshare` (Ubuntu's AppArmor
   restriction, whose profile lets bwrap through and not `unshare`, included); the account's systemd user manager and
   its D-Bus socket (the kernel confines every Lean run in a unit of it; over SSH, `loginctl enable-linger`; without
   the socket, Debian's `dbus-user-session`; under WSL, `systemd=true` in `/etc/wsl.conf`); 25 GB of disk and 8 GB of memory (a
   computer or VM of 8 GB passes, though the kernel counts less of it: below 7 GiB is refused; 16 GB is recommended, where a certificate check runs beside a proof search). Setup runs no
   `sudo`; it prints the line, and stops. A Python 3.11 or later is not asked for: where the computer's is older,
   `./stevinctl` takes one from uv (`uv python install`, at setup), so git, curl and uv are all a computer needs to
   begin. landrun's own test at step 5, that Landlock's rules bite with a directory granted read-write as every Lean
   run has one, stops setup too.
2. **The Python environments**: the workspace's and the sandbox's own.
3. **The configuration**, `config/endpoints.local.toml`, laid over the committed one: the model service asked for or
   given (`--model-service openrouter|openai|anthropic`) and its key, pasted or given (`--key-file`), kept readable by the
   account alone (pasted at systemd's prompt, a mark shown per character and none of the key, even when a paste
   arrives in pieces; a hidden prompt where systemd is not installed). The key is checked with its own service as soon
   as it is there, a pasted one and one already in place alike: a refused key is removed and asked for again, and a
   service that cannot be asked leaves it as it is. A key the service takes is then used to check whether the service
   transcribes speech and how it spells the speech model (`2-page/voice.md`): a second of silence goes to its
   transcription endpoint, the spelling it takes is written as `[speech] model`, and a service that takes none is
   written as `[speech] unavailable` with why and said: voice will be unavailable. `./stevinctl models` checks again,
   after saying so with the rest of what it sends. When the model service is OpenAI's or Anthropic's own and its list
   cannot be retrieved, setup says that the models left in place are OpenRouter's and cannot run there; the Mathlib project; the public LeanSearch and zbMATH Open through the egress gateway, no Loogle. An
   existing file is kept unless `--force-config`; over a kept file, a model service other than the configured one, or
   a key that would replace the one in place, stops setup, which says that `--force-config` writes the file again (and
   asks for the models again), that a single setting is changed in the file, and where the key goes. A key where none
   is yet goes to the configured key file. Then the three models pages run on without a choice of their own
   (Agents, Prover, Critic; R-94): given (`--models agents=ID,prover=ID,critic=ID`), or, in a terminal and only when the
   file was just written, chosen from the model service's list (`server/model_picker.py`), which is fetched after its
   address and what goes with it are shown and a yes is given (R-96). Each model's choice can go back to the previous
   one, and the three are shown together with their prices and confirmed before they are written; a no chooses again.
   A model service whose replies report no cost (OpenAI, Anthropic) MUST have each chosen model's price stated, or the
   daily limit cannot count its calls (R-50): it is read from the service's own price page, fetched after the same yes,
   or asked when the page does not have it, and written as `[upstream.<name>.prices]`. A page that comes but yields
   no price is said to have changed, and every price is asked. The pages are checked as setup reads them every night
   (`tests/test_price_pages.py`), since a service may change its page under a release already out. `./stevinctl
   models` chooses them again later.
4. **Lean and Mathlib** (`kernel/tools/mathlib.sh`): elan, the kernel's toolchain, a Lake project requiring Mathlib at
   that toolchain's tag with its packages at the commits of the manifest kept for it, and Mathlib's prebuilt files
   from its cache, in `local/mathlib-<tag>` unless `--mathlib DIR`. elan only when there is none; an elan of the
   person's own is used, with its shared toolchains. `--mathlib DIR` takes a project setup did not make only when it is
   built at the kernel's toolchain with Mathlib at the revision setup would fetch, checked at step 1, and never writes
   into it; else it writes only into a directory that is missing, empty or marked as its own.
5. **The certificate check's tools** (`kernel/tools/setup.sh`): landrun at its pinned version, the kernel's library.
6. **The index files** (`config/indexes.toml`): Lean's list of Mathlib's constants and the index of named theorems
   from the release they are attached to, checked against their sha256, else built on the computer; the Lemma
   retriever's index of Mathlib, always built there. A build first says how long it takes (the constants: about half
   an hour of one Lean's work, shared by as many as the computer runs side by side), and a download or a long build
   shows its progress with the time left at the computer's own rate: a bar in a terminal, a line at every tenth in a
   file.
7. **Consent**, as above.
8. **Start**, and the page's address. The kernel answers once its self-test has run the certificate check on its
   probes: a few minutes on the first start, seconds after.

Every setup keeps a log, `logs/setup-<date>-<time>.log`, enough to diagnose an installation that failed on a computer
nobody else has seen, and to measure one that did not: what the computer is (system, processor, memory, disk, the tools'
versions, the kernel's settings the sandbox needs, a proxy as its host), every step's output and time (a download that
fails says its URL), the outcome of what was asked (never what was typed), and at the end every step's time or
the step that stopped it. It holds no key and writes the home folder as `~`, so that it can be attached to a public
issue; setup ends with its path, and under WSL with the path from Windows.

`./stevinctl setup --prefetch` does steps 2, 4, 5 and 6 alone, for an image that another computer runs (a virtual
machine's): of step 1 only the tools and the disk, since the kernel, systemd and memory asked would be the building
computer's; no configuration, key, models or consent, and no start. It refuses the options that belong to them. What it builds
reads the Mathlib it installed, with no configuration to name it (`STEVIN_MATHLIB_PROJECT`), and an index file it
cannot build stops it, since an image without one would be without it wherever it is installed. The
setup that runs afterwards where Stevin runs does every step and finds the prefetched ones in place.

**The virtual machine** (`vm/`) is the same install inside a Linux VM, for a computer it does not fit natively. Its
kernel is Stevin's own, so the confinement is as on any Linux, and the VM is a computer the mathematician controls
(invariants 4 and 6). One recipe (`vm/recipe.sh`: Ubuntu 24.04, the user `stevin`, `./stevinctl setup --prefetch`)
makes the image, which holds Lean, Mathlib's prebuilt files, the environments and the index files, and nothing of the
person's: no key, model choice, consent or password. For Windows it is a WSL distribution in one file (`stevin.wsl`,
`wsl --install --from-file`), built on Linux without root (`vm/build-wsl.sh`), and installed in one command
(`irm <release>/install-stevin.ps1 | iex`): the release carries the image in parts under GitHub's limit per file, and
the script, which has their sha256, installs or updates WSL and gives it the memory Stevin needs on a yes, downloads
and joins the parts, installs nothing when the image's sha256 differs, and replaces a distribution called Stevin only
on a yes (`vm/wsl/install-stevin.ps1`); its first launch asks for a password,
runs the setup above on that computer, which finds everything prefetched in place, and starts Stevin as a user unit that
starts whenever WSL starts the distribution. It runs while a window of the distribution is open, and closing the last
one stops it, since WSL then shuts the distribution down: that is how a person stops it; `instanceIdleTimeout=-1` in
`.wslconfig` keeps it in the background instead. A window opened from Windows (the Start menu's entry, with Stevin's
icon) starts it if WSL has not, shows its start as it goes and opens the page, which is at `http://localhost:<port>/`
in the Windows browser.

A basic install needs a steady internet connection, to install and to run: setup downloads several GB (Lean,
Mathlib's built files, about 6 GB, the Python packages, the index files) and says so before its first step, and every
agent's turn is a request to the model service.

The install is a clone of the branch `release`, which every published release moves to (a candidate only while no
release is out yet); a release downloaded from its page as a zip or tar.gz is made a git checkout of that release by
setup, so that it can be updated the same way.

**Updating** (`./stevinctl update`, `server/update.py`) moves an installation to the newest release after the one it
is at: the release is fetched from the repository it was cloned from, the change of Lean and Mathlib it brings is
said, and on a yes Stevin is stopped, the release checked out, setup run over it and Stevin started again. The pages,
the key, the settings and the consent stay; setup brings the rest up to the release (a new Lean replaces the Mathlib
setup made for the old one), and the server carries the pages to the release's format at its start (R-244). It goes
forward only, to a release whose history holds the installation's commit, and leaves a checkout with changes of its
own or commits no release has as it is. A clone of `main` with nothing of its own (the install from a clone) goes to
the next release that holds its commit, and until that is out is told so. A release candidate is offered to an
installation on one, and a release to every installation.

**The page says when a release is out** (R-268): once a day, under the consent "Check for updates", the workspace server
asks GitHub, through the egress gateway, for Stevin's releases (`server/releases.py`), and a release after the
installation's own, by the rule above, is shown in a notice beside the page: its name, its notes and the command that
updates, to type in a terminal. The page does not update Stevin itself: an update stops the server the page talks to and
runs setup, which may ask at a terminal. A consent written before a release added a component is asked about that
component when setup next runs, as an update runs it. After an update to a release, the page's notice "Stevin has been
updated" names the release and links its notes.

The default daily limit (R-50) is `config/budgets.toml`'s, shown on the page from the first load. `./stevinctl
--version` names the release and the commit. `scripts/fresh-install.sh` does all of it from a clean clone under a HOME
of its own and checks a certificate against the kernel it set up.

## Requirements

### R-96 · Tier 2 installable with one command

The workspace MUST be installable in Tier 2 with one command (`./stevinctl setup`) on the mathematician's own computer (a workstation, a laptop or a headless server) with no server of its own: the Python environments, the Lean toolchain and the prebuilt files of the pinned Mathlib, the certificate check's tools, the sandbox with its own environment and the confinement tools, and a configuration that names one outside model endpoint and the mathematician's key. On a fresh clone, everything the setup installs MUST be kept in the clone's folder, except an elan the mathematician already has, whose toolchains are shared; the setup MUST NOT write into a Lean project it did not make. Before it downloads anything, the setup MUST find out whether the computer can confine Lean (Landlock, user namespaces, the systemd user manager) and, where it cannot, say so and stop. Every outside destination MUST be shown with what is sent to it before anything is sent: that showing is the consent panel of R-107 with the tier's defaults, and the setup MUST NOT write a consent the mathematician did not choose. Before that panel, the setup MAY fetch the model service's list of models, to choose the configuration's models from, only after showing its address and what goes with it (nothing for a public list, else the key the service asks for) and getting a yes; nothing else MAY leave before the panel. A yes at a terminal MAY be Enter at a question whose default is yes, after what it turns on was shown: a person who takes every default MUST end with a usable installation (the models as configured, the basic consent) having typed nothing but the password and the key. A no MUST say what stays (the models in use, or that nothing leaves and so no agent runs) and where to change it later; without a terminal nobody chose, and nothing is written. The release MUST ship a default daily limit (R-50 in `6-runtime/money-and-storage.md`), shown on the page. A tier MUST NOT change how a mark is computed (R-28, R-92).

### R-268 · The page says when a later release is out, and how to update

Where the mathematician updates the installation, the workspace MUST be able to say on the page that a release after the installation's own is out, by the rule of `./stevinctl update` (a release candidate only to an installation on one): the release's name, a link to its notes, and the command that updates it, with where to type it. It MUST ask only under a consent component of its own, "Check for updates", sending the request alone, at most once a day, through the egress gateway; Tier 2 turns it on, Tiers 1 and 3 leave it off, and a hosted account and a restricted zone never ask. The notice MUST block nothing (invariant 8) and, once dismissed, MUST NOT come again for that release on any device. The page MUST NOT update the installation itself. A consent written before a component existed MUST NOT turn that component on unasked: setup shows it, with what it sends, and asks.

### R-97 · Telemetry off until turned on, ledger numbers only

Telemetry MUST be off until the mathematician turns it on, and turning it off MUST stop it at once; turning it on and off is the telemetry check-mark of R-107, off by default in every tier. It MUST carry numbers from the ledger only (per job: agent, model name, seconds, tokens, cost, how it ended; per page: the count of rows with each mark; the tier and the release) and a random installation identifier derived from nothing about the person or the machine; it MUST NOT carry ink, readings, statements, prompts, replies, page names, paths or keys. Each payload MUST be written to a file the mathematician can read before it is sent, MUST be sent only through the egress gateway as a service of its own, and the settings panel MUST show whether telemetry is on and how many payloads went; the status strip does not (R-4 in `2-page/toolbar-strip-and-gear.md`).

## Not built

- **Web research off in every tier** (R-166 in `7-platform/consent.md`): the setup of Tiers 1 and 2 still turns the component on, under its present name, web search and downloads.
- **The basic install's door** (`7-platform/machines-and-processes.md`): a tablet reaches the computer only as before.
- **macOS and native Windows.** Setup refuses them in one sentence, before it writes or downloads anything (a Python
  included): the kernel and the sandbox are confined by Linux's own means. Windows has the WSL distribution (*The virtual machine*, above); macOS's VM (Lima) is not built.
- **A telemetry collector.** Until the project runs one, the payload is only written to its file, for the mathematician to send by hand if they choose.
- **A public Tier 1**: sign-in by e-mail, a budget the project pays per hour or per day, and with them accounts, an allowance per person, storage of pages and their deletion, abuse handling, a privacy policy and terms of use. Neither invariant 5 (`8-invariants/invariant-5.md`) nor invariant 6 (`8-invariants/invariant-6.md`) stands in its way: a mark means the same wherever the kernel ran, every certificate names the environment that graded it so that a mathematician can export a page and re-check it on a machine of their own, and under consent Tier 1 is a set of defaults.
