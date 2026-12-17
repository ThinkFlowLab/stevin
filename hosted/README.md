# hosted/

Stevin as a hosted service on a server of your own (`doc/spec/7-platform/hosted-and-operations.md`). Every person
gets an installation of their own on that server, and reaches it from a browser with a link. The model calls go to
a model service you choose: OpenRouter with a key per person, or a model server of your own. Everything else runs on
the server itself: the Lean kernel and its checks, the sandbox for the agents' programs, and the search services with
their indexes (Mathlib, Loogle, the zbMATH mirror, LeanSearch). So the people's pages, proofs and records stay on a
machine you control.

It takes two machines:

- **The worker** is the server that does the work: a machine with many cores and much memory, which needs no public
  address. It runs every person's installation, each in a Linux account of its own, and what they share: Mathlib
  (read-only, owned by `lean`), Loogle, the zbMATH mirror and LeanSearch (on a GPU if it has one,
  `leansearch-worker.sh`, else on the CPU). It dials the front over WireGuard, so a NAT in front of it may let nothing
  in.
- **The front** is a small machine with a public address and a host name (below, `<front host>` and `<front ip>`); a
  site's own values are kept with the site, not here. It holds the door and nothing else: Caddy, WireGuard, the list
  of users and their tokens. The Caddyfile caps a request body at 50 MB (a page's paper); `stevin-front apply` on the
  front puts it in force. If it is a cloud instance, its provider's tools may stop and start it by hand only, never on
  a timer, since a stop takes the service offline for everyone.

In a restricted network zone, the worker and the front are one machine (*A restricted zone*, below).

A user opens `https://<front>/k/<token>` once; Caddy sets a cookie (`HttpOnly; Secure; SameSite=Lax`) and redirects to
the installation's own address, `https://<front>/<name>/`, which from then on goes through the tunnel to that user's
workspace server on the worker, the prefix taken off. The cookie's Path is `/<name>/`, so one browser
holds a cookie per installation: tabs of a user's installation, a worktree slot's and a link tested for another user stay
each on its own, in any order. Every link is matched before any cookie route (a cookie route ahead of another
user's link would send that link, token and all, to the cookie's server); a cookie of the first front
(Path=/) stays: a page at the root goes on to `/<name>/…`, so old bookmarks keep working, and other requests at the root
(a page loaded before its installation's update asks `/api/…` there) reach that user's installation as before. A user's
name may not be a path of the page's own (`k`, `api`, `ws`, `probe`, `tablet`, `vendor`); the page asks only relative
addresses (`tests/test_client_paths.py`), and `tests/test_front_switch.py` (browser) drives the switching in Chrome
against a real Caddy (`scripts/caddy-local.sh` fetches the pinned one). Caddy's admin API is a Unix socket only
Caddy's account may open (`/run/caddy/admin.sock`), not `127.0.0.1:2019`, where any local user could read
the tokens and change the routes. The page is the welcome
page (`client/welcome.html`): the boards, the operator's notice where one is set (step 1), the credits.

## Files

| File | Runs on | What it does |
|---|---|---|
| `front.py` | the front, as `stevin-front` | the users and their tokens (`/etc/stevin/users.toml`, 0600) and the Caddyfile: `add`, `rotate`, `revoke`, `links [<name>]`, `apply`; `--qr` draws the link as a QR code too |
| `provision-front.sh` | the front, once | Caddy 2.10.2 from its GitHub release (sha512 pinned), WireGuard, nftables (22, 80, 443, 51820/udp), ssh by key only, unattended upgrades, `qrencode`, `stevin-front` |
| `instance.py` | the worker, as `stevin-instance` | the registry `/etc/stevin/worker.toml` and what it writes: an account's `endpoints.local.toml` and `budgets.local.toml`, the firewall rules, the server ports |
| `provision-worker.sh` | the worker, once | packages, uv, Go, the walls' prerequisites, the shared Mathlib, the bare repository, the admin's checker tools, Loogle and the zbMATH mirror, the registry, the firewall, the nightly copy of every account's pages |
| `leansearch-worker.sh` | the worker, once, overnight | LeanSearch on the worker's GPU for every account: the embedding model in a venv and a confined unit, a float16 check, the index, the service; then the switch in the registry |
| `add-user.sh` | the worker | one account: checkout, toolchain, venvs, the admin's built tools and indexes, configuration, key, consent (Tier 1), the `stevin.service` user unit |
| `remove-user.sh` | the worker | one account taken off: its units stopped, its tables out of the registry, the firewall again, the account deleted with its home; the nightly copies kept unless `--drop-backups`; `--dry-run`, and the name typed unless `--yes` |
| `update.sh` | the worker | every account to the newest pushed code, the indexes the admin's account has newer (named theorems, Mathlib index, constants dump), configuration and the unit again, `scripts/restart.sh`; with `--when-idle`, each account only once its user is away (no action for 10 min, no job at work) |
| `stevin.service` | the worker | each account's user unit (`stevinctl start`, tried again every 15 s until every service is up), written by `add-user.sh` and `update.sh` |
| `developer-setup.sh` | the worker, in a developer's account | once, by the developer: `gh`, origin on GitHub, a pre-push hook and Claude settings that refuse a push to `main` |
| `developer_settings.py` | the worker, in a developer's account | the deny rules for a push to main added to the developer's Claude Code settings, by `developer-setup.sh` |
| `health.sh` | the worker | every account's health, one verdict line each: the user unit, `./stevinctl status` read for what is wrong, the checkout and how far behind and ahead of `main` (`sudo bash hosted/health.sh [-v] [account…]`; read-only, exit 1 when any account is unhealthy) |
| `as.sh` | the worker | a command in an account's checkout with its user manager reachable (`hosted/as.sh alice ./stevinctl status`) |
| `sage-image.sh` | the worker | the Sage image saved once by the admin's account (`save`) and loaded by each account under its own rootless Docker (`enable <account…>`) |
| `wg.sh` | both | the tunnel: `key`, `front <worker key>`, `worker <front key> <front ip>`, `status` |
| `firewall.sh` | the worker | the firewall from the registry, checked before it is applied |
| `mathlib-lakefile.toml` | the worker | the shared Mathlib project's lakefile (`provision-mathlib.sh` sets its revision to the kernel's toolchain) |
| `lake-prefetch.sh`, `mathlib-manifest-v4.35.0.json` | the worker, a zone's server | Mathlib's packages fetched shallow at their commits before Lake looks, from the manifest kept for the kernel's toolchain (a zone's proxy may refuse Lake's own fetch); `provision-mathlib.sh` runs it |
| `caddy-install.sh` | the front, a zone's server | Caddy from its GitHub release, sha512 checked, and its unit (shared by `provision-front.sh` and `provision-zone.sh`) |
| `provision-zone.sh` | a zone's server, once | Stevin on one server in a restricted network zone: the registry's `[zone]`, the lock, git that cannot push, `provision-worker.sh`, the bare repository fetching from GitHub, Caddy, LeanSearch on the CPU, `zone-check.sh` (below) |
| `zone.example.toml` | a zone's server | what `provision-zone.sh` needs to know about the zone, to fill in |
| `zone-check.sh` | a zone's server | everything a zone's server promises, checked as the machine stands, one verdict line (after every update) |
| `zone.py`, `zone_check.py` | a zone's server | what `provision-zone.sh` and the `zone-test-*.sh` scripts read of the zone's file and of the model server's answer (`zone.py`), and three of `zone-check.sh`'s checks: the running proxy's model service, the egress gateway's log, and an account's configuration and consent (`zone_check.py`, the last run as the account from its standard input) |
| `leansearch-bundle.sh` | the worker | LeanSearch's served index as one archive with its Mathlib revision, for a machine that cannot build it |
| `zone-probe.py`, `zone-search-probe.sh` | a zone's server | what Stevin needs to know about the zone's model endpoint, and which search services its web proxy reaches |
| `zone-test-curl.sh`, `zone-test-git.sh`, `zone-test-speed.sh` | a zone's server | whether the zone's web proxy carries a large download and git's fetch of Mathlib, over HTTP/2 and over HTTP/1.1, and who refused when it does not; how fast it passes each host provisioning downloads from |
| `page-numbers.py` | a zone's server | a page's work in numbers only (events by type, how searches ended, per purpose of model call the calls, seconds and tokens), nothing of its text, for a page whose records may not leave the zone |

## Setting it up

1. **The worker**, as root, from a clone of this repository in the admin's home (the script gives the admin sudo without
   a password while it runs, for step 5, and takes it away at its end):
   `sudo bash hosted/provision-worker.sh <your account> https://<front host>`. The tunnel's /24 is `WG_NET` (three
   octets, default `10.87.0`; `bash hosted/wg.sh addresses` prints the two addresses), the Librarian's contact for
   the services that ask for one is `librarian_contact = "<address>"` in `[worker]` of `/etc/stevin/worker.toml`, and
   a notice of yours on every welcome page, framed above the boards, is `notice = "<file>"` there: an HTML fragment
   in a file every account can read, shown as written and read again at each visit. Each account's server reads
   it itself, so the file and every folder above it must be readable by all: `/etc/stevin-notice.html`, mode 644,
   not a file in `/etc/stevin`, which provisioning keeps to root. Say in it what you see of the users' data and what
   you do with it. Without it, the page shows no notice.
   The worker's WireGuard key is `sudo bash hosted/wg.sh key`, there.
2. **The provider's firewall**: let 80/tcp, 443/tcp and 51820/udp in to the front, in a security group of its own if
   its other groups are shared with other instances.
3. **The front**, as root, with `hosted/` copied there:
   `sudo bash provision-front.sh <front host> <worker key> [e-mail for ACME]`, with the same `WG_NET` as the worker.
   It ends with the front's public key.
4. **The tunnel**, on the worker: `sudo bash hosted/wg.sh worker <front key> <front ip>`, then `hosted/wg.sh status` on
   both. If the worker's network blocks outbound UDP, an `autossh -R` tunnel over TCP is the fallback (not scripted).
5. **The users**, on the worker, the admin first (offset 0): `sudo bash hosted/add-user.sh <your account> 0 <key file> "<your name>"`,
   then `<name> 1000 …`, and so on. Each ends with the line to run on the front: `sudo stevin-front add <name> <port>`, which
   prints the link to send. Keys are the ones made at OpenRouter for each user, each with its own limit.
6. **Updating**: every account's checkout is a clone of the bare repository `/srv/stevin/repo.git`, not of GitHub, so
   a change reaches the users only through it. From the admin's checkout on the worker, once
   `git remote add worker /srv/stevin/repo.git`, then after each commit `git push worker main` (and `git push origin
   main`: the admin's own account pulls from `origin`). From your own computer the remote is
   `<your account>@<worker's tunnel address>:/srv/stevin/repo.git`, reached with `ssh -J <front> …`. Then, on the worker,
   `sudo bash hosted/update.sh` (or `… update.sh alice` for one account): per account a fast-forward pull, the venvs and the
   Lean toolchain again when a lock file changed, every index the admin's account has newer than this one
   (`kernel/mathlib.sqlite`, `corpus/names/names.sqlite`, `search/data/*.gz`: gitignored, so build them once in the
   admin's account and update; an account whose code is current but whose indexes are not counts as behind for
   `--when-idle`), the configuration from the registry, the user unit from
   `hosted/stevin.service`, and `scripts/restart.sh`. It restarts every installation, which stops the agents at work: do
   it at a quiet hour, or let it wait: `sudo systemd-run --unit=stevin-update bash hosted/update.sh --when-idle` updates
   each account once its user has not acted for 10 minutes (`--idle-min`) and no job is at work on any of its pages
   (`GET /api/idle`), and exits when all are done (`journalctl -u stevin-update -f` to watch). The open page reloads by
   itself and says "Stevin has been updated" with what changed since the user last pressed OK. An account whose server
   is older than `/api/idle` is left alone: update it once by hand. Not done by it: rebuilding the
   kernel's checker tools or the shared Mathlib when they change.

   **A new history.** When the code's history starts again from one commit, made from the tree of an older repository
   at one of its commits, that commit's subject is `Stevin, from <repository>@<full sha>`. `update.sh` moves an account
   onto such a `main` once, with `git reset --keep`: only when the account's checkout is at exactly that sha and no
   tracked file is changed (the lock files aside). What only the old history tracked leaves the checkout; every file
   git ignores stays (pages and records, `*.local.toml`, keys, logs, `.run`, the indexes and the venvs), and so does an
   untracked file. Any other checkout is left alone with the reason ("NOT UPDATED: …"); bring it to that sha with an
   ordinary update first. Worktree slots stay on the old history: their branches move across as patches. In a zone,
   the bare repository's fetch from GitHub is forced, so it takes the new `main` once its `origin` names the new
   repository; on the worker the admin pushes the new `main` to it with `--force`.

## Sage for the Experimenter

Without it an account's Experimenter runs Python only. With it, Sage, GAP, PARI/GP, Maxima and Singular run in a
container without network (`sandbox/README.md`), under each account's own rootless Docker daemon. The image is
downloaded once, by the admin's account, and saved to a file the other accounts load, about a minute each, instead of
each downloading 5 GB; each account still keeps its own copy (about 4.7 GB) and a daemon of its own.
1. `sudo bash hosted/sage-image.sh save`: builds the image in the admin's account and saves it to
   `/srv/stevin/images/<image>.tar.gz` (about 1.4 GB, mode 644).
2. `sage_image = "/srv/stevin/images/<image>.tar.gz"` in `[worker]` of `/etc/stevin/worker.toml`, then
   `sudo bash hosted/update.sh`: every account's configuration names the file (`[sandbox] docker_image_file`).
3. `sudo bash hosted/sage-image.sh enable <account…>`: the account's rootless Docker daemon when it has none (Ubuntu's
   `docker.io`, `rootlesskit` and `uidmap`, and a range in `/etc/subuid`), then `./stevinctl setup sage`, which loads the file.
   The account's sandbox finds the image at its next restart.

After a change of `sandbox/Dockerfile` (and with it the image's tag), save again and enable again.

## A user's OpenRouter key

Each account's key is `~<account>/.apikeys/openrouter_ai` (0600, the user's). A key with a weekly limit
at OpenRouter is spread over the working week by the account's proxy (R-210);
the users on one shared key are budgeted as one. On a shared key, `part_share = 0.25` (more than 0, at most 1) under an
account's `[users.<name>]` lets that account's own calls spend at most that share of each half-day's allowance; at it the
account is held until the half-day ends, with no continue. The shares may add up to more than 1. It reaches the account's
`[proxy] part_share` with `add-user.sh` or `update.sh`, and the proxy reads it at its start. To replace a key:

1. Write the new key into the account's file (as root: `install -o <account> -g <account> -m 0600 <key file>
   ~<account>/.apikeys/openrouter_ai`).
2. Restart that account's proxy, which reads the key only at its start, after `scripts/restart.sh --status` as that user
   shows nothing running: `sudo -u <account> -H bash -lc 'cd ~/stevin && ./stevinctl proxy stop && ./stevinctl proxy start'`.
3. Check with `sudo -u <account> -H bash -lc 'cd ~/stevin && ./stevinctl spending'`: it shows the key's week as read from
   OpenRouter, or says the key could not be read.

Re-running `add-user.sh` with the new key file does both in one, but restarts the whole installation.

## Removing a user

On the worker, `sudo bash hosted/remove-user.sh <account> --dry-run` says what would go; without `--dry-run` it asks for
the account's name and then stops the account's units (`stevin.service`, every slot's `stevin-wt@<k>`) and its
processes, ends its linger, takes `[users.<account>]` out of the registry (the file before is kept as
`/etc/stevin/worker.toml.before-remove-<account>`), writes the firewall again, and deletes the account with its home:
the checkout, the pages, the logs, the copy of the key. The nightly copies in the admin's home (`~/stevin-backup/<account>/`,
`~/stevin-reasoning/<account>/`, `~/stevin-backup-wt/<account>/`) stay, since the glue suite reads `~/stevin-backup`;
`--drop-backups` deletes them too. The admin's own account is refused. It ends by printing what is left elsewhere:
`sudo stevin-front revoke <name>` on the front for the account and each of its slots (in a zone, here), a developer's
jump-host account on the front, and the key at OpenRouter, which deleting the copy on the worker does not revoke.

## What a leaked link allows

The holder is that user: they can read, change, export and delete that user's boards (deletions go to `.trash`), change
the user's consent and daily limit, spend the user's key up to its OpenRouter limit, read the user's part of the central
log, and run confined programs and Lean. They cannot reach another user, read the key, get a shell, or give a program the
network. `sudo stevin-front revoke <name>` (or `rotate`) ends it at once; rotate every token when the service ends or its users change.

## What a compromise of the front allows

The front is the trust boundary: the cookie is only Caddy's routing key and the workspace server has no authentication
of its own. Whoever holds the front, or its WireGuard key, reaches every user's server through the tunnel. Hence the
front runs nothing else, takes ssh by key only, upgrades itself, does not log the `/k/` requests, and Caddy redacts
cookies in its log; on the worker, the tunnel admits only the users' server ports, and the agents' socket and the
kernel's and sandbox's tokens never cross it.

## A developer's account

An account someone develops in is marked `developer = true` under its `[users.<name>]` in the registry.
`update.sh` then leaves it out of every run unless named; named (`sudo bash hosted/update.sh <name>`), it gets the
indexes, the configuration and the unit, never a pull and never a restart: the checkout is on the developer's branches
and the developer runs `scripts/restart.sh`. With `--developers` it is updated like any other (pull, venvs,
restart), but only a checkout on `main` with nothing uncommitted that fast-forwards; one on a branch or with changes is
configured only and says so. A rerun of `add-user.sh` keeps the flag. The developer logs in through the
front, where their account is a jump host to the worker's ssh and nothing else (`Match User <name>` in
`/etc/ssh/sshd_config.d/60-stevin.conf`: `PermitOpen <worker's tunnel address>:22`, `PermitTTY no`, `ForceCommand /usr/sbin/nologin`,
shell `nologin`), and runs `hosted/developer-setup.sh` once. The rules of such an account are AGENTS.md's, *Every change: an issue
and a pull request*.

## Shells on the worker

When someone develops on the worker, an account there is no longer only a service: someone logs in to it. Every account
can reach every port on the loopback, and a workspace server answers anyone who reaches it. So `instance.py nft` adds an
output chain: an account's own ports (`OWN` moved by its offset: proxy, admin, gateway, kernel, sandbox, the MCP server, server) are
reached only by that account's processes and root; any other account's connection is reset. The front's requests come
in on `wg0` and are not affected. A rule change reaches the worker with
`sudo install -m 0755 hosted/instance.py /usr/local/sbin/stevin-instance && sudo bash hosted/firewall.sh`.

## Worktree slots

An account may have up to nine more installations of its own, one per branch, each a git worktree `~/stevin-wt/wt<k>`
of the account's checkout with its own server, driver, kernel, sandbox, proxy and gateway (`./stevinctl wt`,
`scripts/wt.sh`; the main installation `~/stevin` stays on `main`). The registry gives an account its slots with
`worktrees = N` under `[users.<name>]`; slot k's ports are the account's + 100·k (no two of an installation's ports
differ by a multiple of 100, so slots 1 to 9 stay inside the account's block of 1000), the firewall protects them like
the account's own and lets the front reach the slots' servers on `wg0`, and `instance.py local` writes
`[instance] worktree_slots = N` into the account's `endpoints.local.toml`, from which `./stevinctl wt` derives a slot's (the
account cannot read the registry). A slot's own systemd slices (`stevin-wt<k>-kernel.slice`, `stevin-wt<k>-sandbox.slice`)
keep its caps apart from the main installation's; its user unit is `stevin-wt@<k>` (`stevin-wt@.service`); its pages
are backed up nightly to `~/stevin-backup-wt/<user>/wt<k>/`, apart from `~/stevin-backup`; `update.sh` leaves slots
alone and says so (`./stevinctl wt refresh <k>` takes the new config). Giving the admin five slots, once:

    sudoedit /etc/stevin/worker.toml        # [users.<admin>] worktrees = 5
    sudo bash hosted/update.sh              # stevin-instance, the firewall, the backup script, endpoints.local.toml

and from a branch before it is merged: `sudo install -m 0755 hosted/instance.py /usr/local/sbin/stevin-instance &&
sudo bash hosted/firewall.sh`, then `stevin-instance local <admin>` into `~/stevin/config/endpoints.local.toml`.

A slot's front address is `https://<front>/<user>-wt<k>/`. Once per slot, on the front:
`sudo stevin-front add <user>-wt<k> <port>` (the port and the line are what `./stevinctl wt link <k>` prints); its link, opened
once in a browser, gives that browser the slot's cookie, and the address then works beside the main installation's.

## The pool of Lean runs

Every account's kernel takes a token of one pool before each Lean run (kernel/pool.py): `lean_pool` lock files (64) in
`lean_pool_dir`, which `provision-worker.sh` makes with mode 1777. An account's slots are `kernel_slots` (32 by default). On a worker provisioned without them, add to `/etc/stevin/worker.toml` by hand
`kernel_slots = 32`, `lean_pool_dir = "/srv/stevin/lean-pool"`, `lean_pool = 64`, run
`sudo install -d -m 1777 /srv/stevin/lean-pool`, and update each account as usual.

Each account's kernel also keeps `repls` Leans ready while one of the account's pages is open (kernel/repl.py), about
5 GB each: 2 by default, for all accounts in the file's `[worker]` table or for one in its own.

## A restricted zone

Stevin on one server in a network zone that nothing may leave but simple search queries and downloads, with the zone's
own model (vLLM, text only) for every agent: the worker and its front on one machine, no tunnel. Nothing is developed there, and no coding assistant runs there: the code comes from
GitHub by fetch.

1. **Probe** from the server: `ZONE_URL=http://<vllm>:<port>/v1 ZONE_KEY=<key> python3 hosted/zone-probe.py` (the model:
   context, key, reasoning, streaming, tools) and `bash hosted/zone-search-probe.sh` (the Librarian's services through
   the web proxy).
2. **The code**: as the admin, `git clone https://github.com/<owner>/stevin ~/stevin` through the web proxy, with a
   fine-grained token that can only read the repository's contents.
3. **The zone's file**: `hosted/zone.example.toml` copied to `/root/zone.toml` and filled in (the users' host name and
   TLS, the model's URL, id and key file, the web proxy, what the firewall lets out directly, the token file, LeanSearch's
   index). LeanSearch's index for Mathlib v4.35.0 is the release asset the example names (built on the worker by
   `bash hosted/leansearch-bundle.sh ~/stevin-search/leansearch/index-v4.35.0 <Mathlib revision> <archive>`, attached to the
   release `leansearch-index-v4.35.0`); its sha256 may stay empty, since the download is checked against the digest
   GitHub reports for the asset. After a Mathlib bump: a new archive, a new release, its asset's URL in the file.
4. **Provision**, as root, detached (hours): `sudo systemd-run --unit=stevin-zone -p Nice=10 bash
   ~<admin>/stevin/hosted/provision-zone.sh <admin> /root/zone.toml`, then `journalctl -u stevin-zone -f`. It ends with
   `zone-check.sh`'s verdict.
5. **The users**, the admin first: `sudo bash hosted/add-user.sh <account> <offset> <the model's key file> "<name>"`, then
   `sudo stevin-front add <account> <port>` on the same machine, which prints the link. With `tls = "internal"` the
   users' browsers are given Caddy's root certificate (`/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt`).
6. **Check** at any time: `sudo bash hosted/zone-check.sh [-v]`. The server's firewall refuses nothing going out but
   another account's ports; what leaves the intranet is the company's firewall's to stop, and the internet is reached
   through the web proxy.
7. **Update**: `sudo bash hosted/update.sh [--when-idle]` fetches `main` from GitHub into the bare repository through the
   web proxy, updates every account and runs `zone-check.sh`.

