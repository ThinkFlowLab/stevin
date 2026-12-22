# Installing Stevin: what setup does, where it runs, the optional extras

The short version is the README's quick start: on Linux three commands, and setup asks the rest. This page says what each step
of setup does and changes, which Linux distributions it was tried on, and what can be added afterwards.

## What you need

- **Linux** with a kernel of 5.19 or later that has Landlock turned on, and systemd. Lean's toolchain and the
  confinement of every Lean run need them. WSL2 on Windows 11 counts; macOS and native Windows do not, and there setup
  stops in one sentence and changes nothing. On Windows 11 the simpler way is Stevin as a WSL distribution of its
  own, with Lean and Mathlib already built inside: one command in PowerShell, which the
  [README's quick start](../../README.md#quick-start) gives and [`vm/README.md`](../../vm/README.md) describes.
- **25 GB of free disk and 8 GB of RAM, 16 GB recommended.**
- **git, curl, [uv](https://docs.astral.sh/uv/), Go 1.21 or later and bubblewrap.** uv gets a Python 3.11 or later when
  the computer's is older; Go builds the tool that confines Lean's builds, and the certificate check runs Lean
  inside bubblewrap.
- **A key for one model service:** [OpenRouter](https://openrouter.ai/), [OpenAI](https://platform.openai.com/) or
  [Anthropic](https://console.anthropic.com/).

## The three commands, on Linux

```sh
git clone --branch release https://github.com/ThinkFlowLab/stevin.git
cd stevin
./stevinctl setup
```

Stevin keeps everything in the folder you cloned it to, alongside its sources: your pages and settings, and what setup
installs, in `local/` there. Deleting the folder removes Stevin.

## What setup does

Setup takes under ten minutes with a decent internet connection, and about half an hour where the release's index
files cannot be downloaded and are built here. Its steps, in the order it takes them:

1. **Prerequisite check**: for each missing dependency, it prints the command that installs it on your distribution
   (apt, dnf, pacman or zypper). It never runs `sudo` itself.
2. **Model picker**: given the model service (OpenRouter, OpenAI or Anthropic) and an API key, you pick the models to
   run Stevin's agents with. The key is kept in `local/keys`, readable by you alone.
3. **Installation**: it installs Lean and Mathlib, the certificate check's tools and the index files. If you already
   use Lean through elan, setup uses your elan (its Lean versions are shared). If you already have Mathlib built at
   the version Stevin needs, `./stevinctl setup --mathlib DIR` uses it instead of a copy of its own; setup never
   writes into a Lean project it did not make.
4. **Consent**: once everything is installed, you are asked explicitly for each service that Stevin may contact
   outside your own machine. Setup waits here for your answer.
5. **Done**: it starts Stevin and prints a URL (http://localhost:XXXX). Open that address in your browser and make a
   new page.

Running setup again over a finished install takes seconds and changes nothing.

## Supported Linux distributions

| Distribution | Remarks |
|---|---|
| Ubuntu 26.04 LTS | supported; setup names the `sysctl` that lets the sandbox make its user namespaces under AppArmor |
| Debian 13 | supported; setup names `dbus-user-session`, which its cloud image lacks |
| Fedora 45 | supported |
| openSUSE Leap 16.1 | supported |
| openEuler 26.09 | **not supported**: its kernel is built without Landlock |

Each was tried from its official cloud image with [`vm/test-distros.sh`](../../vm/test-distros.sh). Other recent
distributions with systemd and Landlock should work the same way.

## Optional extras

- `./stevinctl setup tex` checks for the TeX Live packages a report's PDF needs and names the missing ones.
- `./stevinctl setup sage` builds the container with [Sage](https://www.sagemath.org/),
  [GAP](https://www.gap-system.org/), [PARI/GP](https://pari.math.u-bordeaux.fr/),
  [Maxima](https://maxima.sourceforge.io/) and [Singular](https://www.singular.uni-kl.de/) for the Experimenter
  (needs Docker; a 1.5 GB download, about 5 GB on disk). [Rootless Docker](https://docs.docker.com/engine/security/rootless/) works
  and needs no administrator for its daemon; the command first checks that `docker` reaches a daemon and says how to
  mend it when not. Without it, experiments run in Python.
- `./stevinctl setup research` (experimental) installs the loop of the **research task**, the long search of the
  literature on a row: [Deep Agents](https://github.com/langchain-ai/deepagents) and LangChain in an environment of their
  own, `research/.venv` (a download of about 30 MB, about 150 MB on disk). The loop runs with no network of its own and reaches the services through
  Stevin, so it needs a system that lets a user make a network namespace (`unshare -rn`; the command checks it). It is
  used only with **Web research** ticked in the gear's Services. `./stevinctl update` keeps it up to date where it is
  installed. Not in the WSL image.
- **A tablet** (Android or iOS): `./stevinctl door on`, `./stevinctl restart`, `./stevinctl door pair`, and open
  the link on the tablet. If your network keeps devices apart, [`tablet-hotspot.md`](tablet-hotspot.md) shows how to
  pair it through a hotspot of the computer's own.

## Day to day

| You want to | Command |
|---|---|
| Start, stop or restart Stevin | `./stevinctl start`, `./stevinctl stop`, `./stevinctl restart` |
| See what is running | `./stevinctl status` |
| Open the page in your browser | `./stevinctl open` |
| Change what may leave your computer | `./stevinctl consent` |
| Change the models | `./stevinctl models` |
| Change the daily spending limit | `./stevinctl spending` |
| Move to the newest release, keeping your pages, key and settings | `./stevinctl update` |

When something does not work, for example a segment of the status strip turns red, [Troubleshooting](troubleshooting.md) lists what you may see, its cause and what to do.
