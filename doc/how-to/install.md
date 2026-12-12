# Installing Stevin: what setup does, where it runs, the optional extras

The short version is the README's quick start: on Linux three commands, and setup asks the rest. This page says what each step
of setup does and changes, which Linux distributions it was tried on, and what can be added afterwards.

## What you need

- **Linux** with a kernel of 5.13 or later that has Landlock turned on, and systemd. Lean's toolchain and the
  confinement of every Lean run need them. WSL2 on Windows 11 counts; macOS and native Windows do not, and there setup
  stops in one sentence and changes nothing. On Windows 11 the simpler way is Stevin as a WSL distribution of its
  own, with Lean and Mathlib already built inside: one command in PowerShell, which the
  [README's quick start](../../README.md#quick-start) gives and [`vm/README.md`](../../vm/README.md) describes.
- **25 GB of free disk and 8 GB of RAM.**
- **git, curl and [uv](https://docs.astral.sh/uv/).** uv gets a Python 3.11 or later when the computer's is older.
- **A key for one model service:** [OpenRouter](https://openrouter.ai/), [OpenAI](https://platform.openai.com/) or
  [Anthropic](https://console.anthropic.com/).

## The three commands, on Linux

```sh
git clone --branch release https://github.com/wjsuijlenh/stevin.git
cd stevin
./stevinctl setup
```

Stevin keeps everything in the folder you cloned it to, alongside its sources: your pages and settings, and what setup
installs, in `local/` there. Deleting the folder removes Stevin.

## What setup does

1. **Prerequisite check**: for each missing dependency, it prints the command that installs it on your distribution
   (apt, dnf, pacman or zypper). It never runs `sudo` itself.
2. **Model picker**: given the model service (OpenRouter, OpenAI or Anthropic) and an API key, you pick the models to
   run Stevin's agents with. The key is kept in `local/keys`, readable by you alone.
3. **Consent**: you are asked explicitly for each service that Stevin may contact outside your own machine.
4. **Installation**: it installs Lean and Mathlib and downloads the release's index files, which takes about ten
   minutes and about 12 GB. Where the index files cannot be downloaded, setup builds them, and it takes about half an
   hour. If you already use
   Lean through elan, setup uses your elan (its Lean versions are shared). If you already have Mathlib built at the
   version Stevin needs, `./stevinctl setup --mathlib DIR` uses it instead of a copy of its own; setup never writes
   into a Lean project it did not make.
5. **Done**: it prints a URL (http://localhost:XXXX) at the end. Open that address in your browser, create a new page,
   and you're ready to go.

Pressing Enter at a question takes the basic install's choice, so a password and the key are all you have to type.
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
  [GAP](https://www.gap-system.org/) and [PARI/GP](https://pari.math.u-bordeaux.fr/) for the Experimenter (needs
  Docker; several GB). Without it, experiments run in Python.
- **An Android/iOS tablet**: `./stevinctl door on`, `./stevinctl restart`, `./stevinctl door pair`, and open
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
