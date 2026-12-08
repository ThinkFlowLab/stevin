#!/usr/bin/env bash
# One user's installation on the worker (a hosted installation): an account of its own with its own checkout, key,
# proxy, egress gateway, server, kernel and sandbox, its ports moved by the offset. Run as root ON the worker:
#
#   sudo bash hosted/add-user.sh <account> <offset> <OpenRouter key file> [author's name] [daily limit in dollars]
#
# In a restricted zone (hosted/provision-zone.sh) the key file is the zone's model's, it goes to
# ~/.apikeys/zone, and the consent is Tier 3 with literature and web search and downloads on (the rest is locked off).
#
# e.g. sudo bash hosted/add-user.sh alice 1000 /root/keys/alice.key "Alice Example" 20
#
# Offsets are 0, 1000, 2000, …; the admin's own installation (provision-worker.sh's admin) takes 0. The key is the one
# the author made for this user at OpenRouter with its own limit; it is copied into the account (0600) and the file given
# may then be deleted. The account has no password and no ssh key: nobody logs in as it, hosted/as.sh runs commands in it.
# Idempotent: a second run refreshes the configuration, the key and the unit and restarts the installation.
set -euo pipefail
U="${1:?account}"; OFF="${2:?offset: 0, 1000, 2000, …}"; KEY="${3:?a file holding the OpenRouter key}"
AUTHOR="${4:-$U}"; DAILY="${5:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
[[ "$U" =~ ^[a-z][a-z0-9_-]{0,31}$ ]] || { echo "account: lower-case letters, digits, - and _"; exit 1; }
[[ "$OFF" =~ ^[0-9]+000$|^0$ ]] || { echo "offset: 0, 1000, 2000, …"; exit 1; }
[ -s "$KEY" ] || { echo "no key in $KEY"; exit 1; }
[[ "$AUTHOR" != *'"'* && "$AUTHOR" != *\\* ]] || { echo "the name may not hold quotes or backslashes"; exit 1; }
ADMIN="$(stat -c %U /srv/stevin/repo.git)"; ADMIN_HOME="$(getent passwd "$ADMIN" | cut -d: -f6)"
AS="$HERE/as.sh"
ZONE=""
if ZONE="$(/usr/local/sbin/stevin-instance zone 2>/dev/null)"; then         # the zone's downloads go through its web proxy
  WP="$(/usr/local/sbin/stevin-instance web-proxy)"
  # the machine's own no_proxy kept: replacing it would send a local PyPI mirror to the web proxy, which cannot reach it
  NP="${no_proxy:-${NO_PROXY:-}}"; NP="${NP:+$NP,}localhost,127.0.0.1"
  export http_proxy="$WP" https_proxy="$WP" HTTP_PROXY="$WP" HTTPS_PROXY="$WP" no_proxy="$NP" NO_PROXY="$NP"
  # the zone's web proxy inspects HTTPS and signs with the company's own root, which the system's certificate store holds
  # (uv, with its own built-in roots, refuses it, "invalid peer certificate: UnknownIssuer"; Python's
  # requests and httpx carry their own bundle too): every download is told to trust the system's store
  export UV_SYSTEM_CERTS=1 UV_NATIVE_TLS=1 SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
fi
# put <owner> <mode> <dest>: stdin into a file. Not `install /dev/stdin`: uutils' install (Ubuntu 26.04's coreutils, 0.12.0)
# fails with "No such file or directory" when the destination exists, so every rerun stopped there.
put() { local t; t="$(mktemp)"; cat > "$t"; install -o "$1" -g "$1" -m "$2" "$t" "$3"; local rc=$?; rm -f "$t"; return $rc; }

echo "== the account"
id "$U" >/dev/null 2>&1 || useradd --create-home --shell /bin/bash "$U"
[ "$U" = "$ADMIN" ] || passwd -l "$U" >/dev/null 2>&1 || true      # never the admin's own: it logs in and uses sudo
H="$(getent passwd "$U" | cut -d: -f6)"
chmod 0700 "$H"
loginctl enable-linger "$U"
for _ in $(seq 1 20); do [ -S "/run/user/$(id -u "$U")/bus" ] && break; sleep 0.5; done

echo "== the registry and the firewall"
python3 - "$U" "$OFF" "$AUTHOR" <<'PY'
import re, sys, tomllib
from pathlib import Path
u, off, author = sys.argv[1], int(sys.argv[2]), sys.argv[3]
p = Path("/etc/stevin/worker.toml")
text = p.read_text()
reg = tomllib.loads(text)
keep = reg.get("users", {}).get(u, {})          # a rerun keeps the account's other keys (developer, kernel_slots, …)
if u in reg.get("users", {}):
    text = re.sub(rf'(?ms)^\[users\.{re.escape(u)}\]\n.*?(?=^\[|\Z)', "", text).rstrip("\n") + "\n"
q = lambda v: ("true" if v else "false") if isinstance(v, bool) else str(v) if isinstance(v, (int, float)) else '"' + str(v) + '"'
text += f'\n[users.{u}]\noffset = {off}\nauthor = "{author}"\n' + "".join(
    f"{k} = {q(v)}\n" for k, v in keep.items() if k not in ("offset", "author") and not isinstance(v, (dict, list)))
reg = tomllib.loads(text)
sys.path.insert(0, "/usr/local/sbin")
import importlib.machinery, importlib.util
spec = importlib.util.spec_from_loader("inst", importlib.machinery.SourceFileLoader("inst", "/usr/local/sbin/stevin-instance"))
inst = importlib.util.module_from_spec(spec); spec.loader.exec_module(inst)
bad = inst.check(reg)
if bad:
    raise SystemExit("; ".join(bad))
p.write_text(text)
PY
bash "$HERE/firewall.sh"

echo "== the checkout, the toolchain, the venvs"
# The bare repository is the admin's; git (2.35.2 on) refuses another user's repository unless it is declared safe.
git config --system --get-all safe.directory 2>/dev/null | grep -qx /srv/stevin/repo.git \
  || git config --system --add safe.directory /srv/stevin/repo.git
[ -d "$H/stevin/.git" ] || runuser -u "$U" -- env HOME="$H" USER="$U" LOGNAME="$U" git clone -q /srv/stevin/repo.git "$H/stevin"
runuser -u "$U" -- env HOME="$H" USER="$U" LOGNAME="$U" bash -lc '[ -x ~/.elan/bin/elan ] || curl -sSf https://elan.lean-lang.org/elan-init.sh | sh -s -- -y --default-toolchain none'
"$AS" "$U" bash -c 'elan toolchain install "$(cat kernel/lean/lean-toolchain)" >/dev/null && uv sync -q && uv sync -q --project sandbox'

echo "== the checker tools and the indexes, from the admin's checkout (built once there)"
if [ "$U" != "$ADMIN" ]; then
  A="$ADMIN_HOME/stevin"
  # the comparator and nanoda built for re-checks of v4.34.1's certificates, where the admin's account has them: from
  # v4.35.0 the check is the toolchain's own `lake comparator` (kernel/tools/setup.sh), so a machine provisioned since,
  # a zone's, has none, and rsync would stop this script there
  for t in comparator nanoda_lib; do
    [ ! -e "$A/kernel/tools/$t" ] || rsync -a --chown="$U:$U" "$A/kernel/tools/$t" "$H/stevin/kernel/tools/"
  done
  install -D -o "$U" -g "$U" -m 0755 "$ADMIN_HOME/go/bin/landrun" "$H/go/bin/landrun"
  [ -f "$A/kernel/mathlib.sqlite" ] && install -o "$U" -g "$U" -m 0644 "$A/kernel/mathlib.sqlite" "$H/stevin/kernel/mathlib.sqlite"
  for d in corpus/names search/data; do [ -d "$A/$d" ] && rsync -a --chown="$U:$U" "$A/$d/" "$H/stevin/$d/"; done
fi

echo "== the configuration, the key, the consent"
/usr/local/sbin/stevin-instance local "$U" | put "$U" 0600 "$H/stevin/config/endpoints.local.toml"
/usr/local/sbin/stevin-instance budgets "$U" | put "$U" 0600 "$H/stevin/config/budgets.local.toml"
install -d -o "$U" -g "$U" -m 0700 "$H/.apikeys"
if [ -n "$ZONE" ]; then
  install -o "$U" -g "$U" -m 0600 "$KEY" "$H/.apikeys/zone"
  rm -f "$H/.apikeys/openrouter_ai"                 # no key for a model outside the zone
  # the consent only for a new account: a rerun keeps what the user set since
  "$AS" "$U" bash -c 'mkdir -p logs .run && chmod 0700 logs .run proxy config && { [ -f config/consent.toml ] ||
    { uv run -q python -m server.consent tier 3 >/dev/null && uv run -q python -m server.consent literature on >/dev/null &&
      uv run -q python -m server.consent web on; }; }'
else
  install -o "$U" -g "$U" -m 0600 "$KEY" "$H/.apikeys/openrouter_ai"
  "$AS" "$U" bash -c 'mkdir -p logs .run && chmod 0700 logs .run proxy config && uv run -q python -m server.consent tier 1'
fi
[ -z "$DAILY" ] || "$AS" "$U" ./stevinctl spending daily "$DAILY"

echo "== the unit"
install -d -o "$U" -g "$U" "$H/.config/systemd/user"
put "$U" 0644 "$H/.config/systemd/user/stevin.service" < "$H/stevin/hosted/stevin.service"
"$AS" "$U" bash -c 'systemctl --user daemon-reload && systemctl --user enable --quiet stevin.service && systemctl --user restart stevin.service'
"$AS" "$U" ./stevinctl status | tail -8

PORT="$(/usr/local/sbin/stevin-instance ports | awk -v u="$U" '$1 == u { print $2 }')"
echo
if [ -n "$ZONE" ]; then echo "$U is served on port $PORT. Here:  sudo stevin-front add $U $PORT   (it prints the link to send)"
else echo "$U is served on port $PORT. On the front:  sudo stevin-front add $U $PORT   (it prints the link to send)"; fi
