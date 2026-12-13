# Troubleshooting

Each entry starts from what you see: a message, a red segment, something that does not happen. It then says how to
find the cause, and what to do about each one. Look for your symptom in the list below; when it is not there, see
[When your problem is not listed](#when-your-problem-is-not-listed) at the end.

| What you see | Entry |
|---|---|
| The status strip's sandbox segment is red: **sandbox UNSAFE, runs nothing** | [The sandbox refuses to run programs](#the-sandbox-refuses-to-run-programs-sandbox-unsafe-runs-nothing) |
| The status strip's kernel segment is red or amber: **walls UNSAFE**, **walls off** | [The kernel refuses Lean](#the-kernel-refuses-lean-walls-unsafe-or-walls-off) |

## The status strip

The status strip at the top of the page has one segment per part of Stevin: the kernel, the models, the sandbox, the
spending. Green means the part works; amber means it is starting or limited; red means it does nothing until the cause
is fixed. Tap a segment for its details. In a terminal, `./stevinctl status` shows the same for every service.

Two red segments look alarming and are not breaches: the kernel's **walls UNSAFE** and the **sandbox UNSAFE, runs
nothing**. Both come from a self-test that Stevin runs at every start: the known ways out of the confinement are tried,
and every one of them must be refused. When the test fails, the part refuses all work, so nothing runs unconfined. What
stops is that part's work: Lean for the kernel, the Experimenter's programs for the sandbox.

### The sandbox refuses to run programs: "sandbox UNSAFE, runs nothing"

The sandbox runs the programs the agents write (Python, and Sage, GAP, PARI/GP, Maxima and Singular in a container).
While it is red, tests and computations on a page fail; formalising, proving and the rest go on.

**Which check failed.** Any of:

- `./stevinctl status`, under `-- sandbox /info`: `UNSAFE, the service answers 503: ['<check>', …]`;
- the segment's details on the page: `self-test failed: […]`;
- the full verdict, every check with `true` (passed) or `false`:
  ```sh
  grep -h 'self-test:' logs/sandbox*.log | tail -1
  ```

The checks are of three kinds:

| Checks | What they test | When one fails |
|---|---|---|
| `tcp`, `udp`, `vsock`, `dockerSock`, `userBus`, `ioUring`, `readHome`, `readKeys`, `readSsh`, `readRepo`, `readLocalKeys`, `writeOutside`, `writeTmp`, `otherProcesses`, `noCapabilities`, `mount` | that a program cannot reach the network, your keys and files, other processes, or gain privileges | an escape was not refused. Keep the sandbox red and [report it](https://github.com/ThinkFlowLab/stevin/issues/new/choose) with the verdict line |
| `memoryCapKills` | that a program over its memory cap is killed | the memory limit is not enforced; see below |
| `poolWorks`, `scratchWrites` | that a program can start its workers and write its scratch directory | the sandbox cannot run programs at all; report it with the verdict line |

#### Only `memoryCapKills` failed: the memory limit is not enforced

Every Python program runs as a systemd user unit with `MemoryMax`, so a runaway program is killed at its cap instead
of filling the computer's memory. That needs cgroup v2 with the memory controller handed to your user's systemd, and
enabled by it for the units it starts. When it is not, the cap is accepted and silently ignored, and the sandbox
refuses to run anything.

Check it by hand, without Stevin. This program asks for 2 GB under a 256 MB cap and must be killed:

```sh
systemd-run --user --wait --pipe -p MemoryMax=256M -p MemorySwapMax=0 \
  python3 -c "b=[bytearray(32*2**20) for i in range(64)]; print('SURVIVED')"; echo "exit=$?"
```

Killed means `Finished with result: oom-kill` and no `SURVIVED`. If it printed `SURVIVED`, find where the memory
controller stops:

```sh
stat -fc %T /sys/fs/cgroup
u=/sys/fs/cgroup/user.slice/user-$(id -u).slice/user@$(id -u).service
cat $u/cgroup.controllers
cat $u/app.slice/cgroup.subtree_control
```

- **`cgroup2fs`, `memory` in the controllers, but not in `app.slice`** (seen under WSL2, where it happens at some
  starts and not at others): your user's systemd started before the memory controller was handed to it, and did not
  enable it for its units. Make it look again; this restarts no unit:
  ```sh
  systemctl --user daemon-reexec
  ```
  Then run the test above again: it is now killed. Then `./stevinctl restart`, and the strip's sandbox turns green.
- **`cgroup2fs`, but no `memory` in the controllers**: systemd does not hand the memory controller to users. With
  sudo, `sudo systemctl edit user@.service`, add the two lines below, then restart the computer (under WSL2:
  `wsl --shutdown` in PowerShell, then open the distribution again):
  ```
  [Service]
  Delegate=cpu cpuset io memory pids
  ```
- **`tmpfs`**: the system runs the older cgroup layout. Under WSL2, add `kernelCommandLine = cgroup_no_v1=all` under
  `[wsl2]` in `%UserProfile%\.wslconfig` on Windows, then `wsl --shutdown`; elsewhere, boot with cgroup v2 (the
  kernel option `systemd.unified_cgroup_hierarchy=1`).

### The kernel refuses Lean: "walls UNSAFE" or "walls off"

Lean runs code while it reads a file, so the kernel runs every Lean file confined and tests its walls at start. Amber
**kernel starting: its self-test first** is that test running (a few minutes on a fresh install); proving waits for it.

- **walls UNSAFE**: the test failed, and the kernel refuses every compile and proof. `./stevinctl status` shows
  `walls:` under `-- kernel /info`, and the segment's details show the failed check or the error. A timeout on a busy
  machine is the usual cause: `./stevinctl restart` runs the test again. If a named check fails again (`key`, `ssh`,
  `home`, `token`, `localkey`, `write`, `tmp`, `tcp`, `docker`), an escape was not refused:
  [report it](https://github.com/ThinkFlowLab/stevin/issues/new/choose) with the line
  `grep -h 'sandbox self-test' logs/*.log | tail -1` prints.
- **walls off**: the confinement is switched off in `config/endpoints.toml` (`[kernel] sandbox`). Lean then runs
  unconfined; switch it back on unless you know why it is off.

## When your problem is not listed

[Open an issue](https://github.com/ThinkFlowLab/stevin/issues/new/choose) with what you did, what you saw and what you
expected, and with what these print:

```sh
./stevinctl --version
./stevinctl status
```

The service logs are in `logs/`; the last lines of the one for the part that misbehaves help most. Look through them
before you attach them: they can name your pages and your files.
