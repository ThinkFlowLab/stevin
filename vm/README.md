# vm/

Stevin as a Linux virtual machine, for a computer the basic install does not fit: Windows (a WSL distribution), and
later macOS (Lima) and other Linux distributions (QEMU). The VM's kernel is Stevin's own, so Landlock, user namespaces
and the systemd user manager are as the confinement needs them; nothing is loosened to fit a host. Not a container:
the confinement of every Lean run (bubblewrap's user namespace, a `systemd-run --user` unit with its seccomp filter)
does not run inside one without weakening it.

Every VM is the native basic install run inside it, from one recipe; an image holds what is large and the same for
everyone (Lean, Mathlib's prebuilt files, the environments, the index files) and nothing that is the person's: no key,
no model choice, no consent, no password. Its first launch asks for those, as `./stevinctl setup` does anywhere.

| file | what |
|---|---|
| `recipe.sh` | The one recipe, as root inside an Ubuntu 24.04 root filesystem: git, curl, Go, bubblewrap; the user `stevin` (uid 1000, lingering, password locked); uv; Stevin from a git bundle at a ref; `./stevinctl setup --prefetch` as that user; `hosted/stevin.service` installed in its user units, not enabled; the build's caches removed. |
| `pins.env` | Canonical's Ubuntu 24.04 WSL image (its URL and the sha256 `releases.ubuntu.com` publishes) and the uv version. |
| `build-wsl.sh` | `stevin.wsl`, built on Linux without root: the base image checked, unpacked in a user namespace with this account's subordinate ids, `recipe.sh` in a chroot, the WSL files, packed with numeric owners and the base image's device nodes, gzipped, its sha256 beside it. `--dry-run` prints the steps. |
| `wsl_release.py` | The Windows install's release files, step 6 of the build, or from an image built before: the image in parts under GitHub's 2 GiB per file (`<image>.part1`, …), `install-stevin.ps1` with the release's address and every part's size and sha256 written in, and `SHA256SUMS`, in `release-<image's name>/` beside the image. `scripts/release.sh --publish` attaches them to the release of that commit. |
| `wsl/install-stevin.ps1` | The install script's template (`# @build@` is where the release's values go): WSL installed, updated to 2.4.4 or later, and given 8 GB in `.wslconfig` where it gives less, each on a yes; the parts downloaded with `curl.exe` (a broken download goes on when run again) and checked, joined with each part deleted, the image checked against its sha256 (on a mismatch nothing is installed); a `Stevin` already there replaced only on a yes; `wsl --install --from-file --no-launch`, the image deleted, and the first launch. Never `exit`: under `irm … \| iex` it runs in the caller's window. Windows PowerShell 5.1 and PowerShell 7. |
| `wsl/wsl.conf` | `/etc/wsl.conf`: systemd on, the user `stevin`; no Windows drive mounted and Windows' PATH not added. |
| `wsl/stevin-windows.service` | `C:\Windows` alone, read-only, at `/mnt/c/Windows`: `explorer.exe`, which opens the page in the Windows browser. |
| `wsl/wsl-distribution.conf` | `/etc/wsl-distribution.conf`: the name `Stevin`, uid 1000, the first launch, the Start menu's entry and Windows Terminal's profile with the icon. |
| `wsl/launch` | `/usr/lib/stevin/launch`, as `stevin`: the unit started if WSL has not started it yet, its lines and a bar of the seconds against the last start's while it starts, the page's address; with `--open`, the page opened in the Windows browser when this window saw Stevin start. |
| `wsl/profile.sh` | `/etc/profile.d/stevin.sh`: every window of the distribution opened from Windows runs `launch --open` once. |
| `wsl/stevin.ico`, `wsl/icon.py` | The icon: an integral, the limit of a sum and the green check of `proved`, on the page's paper; `icon.py` draws it (TeX Live's Latin Modern fonts) when it changes. |
| `wsl/first-launch` | WSL's out-of-box command, run as root in the terminal until it exits 0: a password for `stevin`, `./stevinctl setup --no-start` as that user (the check on this computer, the model service and its key, the models, the consent; everything prefetched is in place), `stevin.service` enabled, then `launch --open`. A launch that stops says to open Stevin again (the Start menu, or `wsl -d Stevin`), not to install the `.wsl` file again. |
| `test-distros.sh`, `distros.env` | The README's install tried on other Linux distributions, each in a QEMU/KVM VM on this machine, all at once: each distribution's official cloud image pinned by its publisher's checksum, a user with sudo made by cloud-init, then `distro/guest.sh` over ssh; one table of what each did. |
| `distro/guest.sh` | Inside such a VM, as the person the README speaks to: git, curl and uv, the clone, `./stevinctl setup` with Enter's answers, the commands setup's check names run as the person would and setup again, the kernel's self-test, c1 through the certificate check, and one claim live through the agents with the model service. |

## Build and install

```sh
vm/build-wsl.sh                 # ~/stevin-vm-build/stevin-<version>-<commit>.wsl and its .sha256, and
                                # ~/stevin-vm-build/release-stevin-<version>-<commit>/: the parts and install-stevin.ps1
python3 -I vm/wsl_release.py <image.wsl> --tag <tag> --repo <owner/name>   # the release files of an image built before
```

Needs `uidmap` (`newuidmap`) and a range of subordinate ids for the account in `/etc/subuid` and `/etc/subgid`; about
40 GB free under the work directory while it builds; downloads about 7 GB.

On Windows 11, in PowerShell, from a release that carries the Windows install:

```powershell
irm https://github.com/<owner>/<repo>/releases/download/<tag>/install-stevin.ps1 | iex
```

It installs or updates WSL and gives it the memory Stevin needs, each on a yes, downloads and checks the image, and
installs it. Before a release can be downloaded without a login, the same script tries the parts from anywhere else:
copied to a folder, `powershell -ExecutionPolicy Bypass -File install-stevin.ps1 -From <folder>`, or served, `-From
http://<host>:<port>`. By hand, with the whole image and WSL 2.4.4 or later: `wsl --install --from-file
stevin-<version>-<commit>.wsl`.

The distribution `Stevin` opens with its first launch. Stevin then runs while a window of the distribution is open:
opening `Stevin` (the Start menu, Windows Terminal, or `wsl -d Stevin`) starts it, shows its start and opens the page, and closing its last window stops
it, since WSL shuts a distribution down once nothing started from Windows runs in it (`instanceIdleTimeout`, 15 s by
default), services included. To keep it running in the background, `instanceIdleTimeout=-1` under `[general]` in
`%UserProfile%\.wslconfig`, which holds for every distribution of the Windows user. The distribution mounts no Windows
drive: everything Stevin needs is in it, and the person's Windows files stay out of reach of its processes; only
`C:\Windows` is there, read-only, to open the browser. Windows reaches the distribution's files at `\\wsl$\Stevin`. So
`./stevinctl tablet`, which works through Windows' temporary directory, does not run here yet. The page is at
`http://localhost:<port>/` in the Windows browser (WSL forwards localhost). WSL gives all distributions of
a Windows user at most half the computer's memory by default; Stevin needs 8 GB (`memory=` in `%UserProfile%\.wslconfig`
raises it, and setup's check says when it is too little).

## Updating

Inside the distribution: `cd ~/stevin && ./stevinctl update`. It says which release comes next and whether Lean and
Mathlib change with it, asks, stops Stevin, checks the release out, runs setup over it and starts Stevin again; the
pages, the key, the settings and the consent stay (`server/update.py`). A new image is built for each release, for new
installs; installing it over an existing `Stevin` replaces the distribution and everything in it.

## Other distributions

```sh
vm/test-distros.sh [--only fedora,debian] [--ref REF] [--keep]     # needs qemu-system-x86, qemu-utils and /dev/kvm
```

Each run downloads what setup downloads in every VM (about 7 GB each) and spends a few cents of model calls per
distribution on the live claim, under each VM's own daily limit. The logs, each VM's console and its findings
(`result.env`) are kept under `~/stevin-distro-tests/runs/`; with `--keep` the VMs stay up for a look inside.

