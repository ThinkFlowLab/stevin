#!/usr/bin/env bash
# Stevin on one server in a restricted network zone: the worker and its own front on
# one machine, every model call to the zone's own model, nothing leaving but the Librarian's search queries and downloads
# through the zone's web proxy. Run as root ON that server, from a checkout of this repository in the admin's home
# (cloned from GitHub through the web proxy), with the zone's file filled in from hosted/zone.example.toml:
#
#   sudo bash hosted/provision-zone.sh <admin account> /root/zone.toml
#
# It lasts hours (Mathlib, Loogle, the zbMATH mirror, the embedding model), so run it detached:
#   sudo systemd-run --unit=stevin-zone -p Nice=10 bash /home/<admin>/stevin/hosted/provision-zone.sh <admin> /root/zone.toml
#   journalctl -u stevin-zone -f
# Idempotent: a rerun goes through every step again, each checking first. In order:
#   1. the zone's file read and checked, the model asked for its list of models (without the proxy)
#   2. the registry /etc/stevin/worker.toml with its [zone], and the zone's lock /etc/stevin-zone.toml
#   3. git: a system-wide pre-push hook that refuses every remote but a local path; the admin's checkout cannot push
#   4. hosted/provision-worker.sh: packages, Mathlib, the bare repository, the checker tools, Loogle, the zbMATH mirror,
#      the firewall (in: ssh and Caddy's 443; out: each account's ports its own, the rest left to the company's firewall)
#   5. the bare repository fetches main from GitHub, read-only, with the zone's token (hosted/update.sh fetches it again)
#   6. Caddy on this machine as the users' door (hosted/caddy-install.sh, hosted/front.py with the zone's TLS)
#   7. LeanSearch on the CPU from the downloaded index (hosted/leansearch-worker.sh --cpu), when the zone's file names one
#   8. hosted/zone-check.sh
# Then the users: sudo bash hosted/add-user.sh <account> <offset> <the model's key file> "<name>", the admin first (offset 0).
set -euo pipefail
ADMIN="${1:?the admin account}"; CONF="${2:?the zone file: hosted/zone.example.toml filled in}"
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
id "$ADMIN" >/dev/null || { echo "no account $ADMIN"; exit 1; }
ADMIN_HOME="$(getent passwd "$ADMIN" | cut -d: -f6)"
step() { echo; echo "=== $* ==="; }

step "1. the zone's file"
ZVARS="$(mktemp)"
python3 -I - "$CONF" > "$ZVARS" <<'PY'
import shlex, sys, tomllib
z = tomllib.load(open(sys.argv[1], "rb")).get("zone") or {}
need = ("name", "host", "model_url", "model", "model_key_file", "web_proxy", "github_token_file")
missing = [k for k in need if not z.get(k)]
if missing:
    sys.exit(f"{sys.argv[1]}: [zone] lacks {', '.join(missing)}")
if z.get("tls", "internal") not in ("internal", "files"):
    sys.exit('[zone] tls must be "internal" or "files"')
for k in ("name", "host", "tls", "tls_cert", "tls_key", "model_url", "model", "model_key_file", "web_proxy", "github_token_file",
          "leansearch_index_url", "leansearch_index_sha256"):
    print(f"Z_{k.upper()}={shlex.quote(str(z.get(k, 'internal' if k == 'tls' else '')))}")
PY
# shellcheck disable=SC1090
. "$ZVARS"; rm -f "$ZVARS"
for f in "$Z_MODEL_KEY_FILE" "$Z_GITHUB_TOKEN_FILE"; do [ -s "$f" ] || { echo "no file $f"; exit 1; }; done
# the checkout's origin, checked now rather than after step 4's hours
case "$(runuser -u "$ADMIN" -- git -C "$REPO" remote get-url origin)" in
  https://github.com/*) ;;
  *) echo "the admin's checkout should come from https://github.com/…: git -C $REPO remote set-url origin https://github.com/<owner>/<repo>"; exit 1 ;;
esac
MODEL_HOST="$(python3 -I -c "import sys, urllib.parse; print(urllib.parse.urlsplit(sys.argv[1]).hostname)" "$Z_MODEL_URL")"
# this script's own downloads go through the zone's web proxy; the model is reached without it
export http_proxy="$Z_WEB_PROXY" https_proxy="$Z_WEB_PROXY" HTTP_PROXY="$Z_WEB_PROXY" HTTPS_PROXY="$Z_WEB_PROXY"
# the machine's own no_proxy kept: replacing it would send a local PyPI mirror to the web proxy, which cannot reach it
NP="${no_proxy:-${NO_PROXY:-}}"; NP="${NP:+$NP,}localhost,127.0.0.1,$MODEL_HOST"
export no_proxy="$NP" NO_PROXY="$NP"
# the zone's web proxy inspects HTTPS and signs with the company's own root, which the system's certificate store holds
# (uv, with its own built-in roots, refuses it, "invalid peer certificate: UnknownIssuer"; Python's
# requests and httpx carry their own bundle too): every download is told to trust the system's store
export UV_SYSTEM_CERTS=1 UV_NATIVE_TLS=1 SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
# no one's name in the downloads' User-Agent (search/vm/deploy.sh)
export STEVIN_SEARCH_UA="stevin"
# the key as a header file, not on curl's command line, where every account could read it in ps
models="$(curl -fsS --noproxy '*' --max-time 30 -H @<(printf 'Authorization: Bearer %s\n' "$(tr -d '[:space:]' < "$Z_MODEL_KEY_FILE")") "${Z_MODEL_URL%/}/models")" \
  || { echo "the model at $Z_MODEL_URL did not answer GET /models (hosted/zone-probe.py says more)"; exit 1; }
python3 -I -c "import json, sys; ids = [m['id'] for m in json.loads(sys.argv[1])['data']]; print('models:', ', '.join(ids)); sys.exit(0 if sys.argv[2] in ids else f'{sys.argv[2]} is not among them')" "$models" "$Z_MODEL"

step "2. the registry and the zone's lock"
install -d -m 0700 /etc/stevin
install -m 0755 "$HERE/instance.py" /usr/local/sbin/stevin-instance
TOOLCHAIN="$(cat "$REPO/kernel/lean/lean-toolchain")"
python3 -I - "$CONF" "$TOOLCHAIN" <<'PY'
import sys, tomllib
from pathlib import Path
sys.path.insert(0, "/usr/local/sbin")
import importlib.machinery, importlib.util
spec = importlib.util.spec_from_loader("inst", importlib.machinery.SourceFileLoader("inst", "/usr/local/sbin/stevin-instance"))
inst = importlib.util.module_from_spec(spec); spec.loader.exec_module(inst)
z = tomllib.load(open(sys.argv[1], "rb"))["zone"]
version = sys.argv[2].rsplit(":", 1)[-1]
p = Path("/etc/stevin/worker.toml")
reg = tomllib.loads(p.read_text()) if p.exists() else {}
worker = {"wg_address": "127.0.0.1", "public_origin": f"https://{z['host']}", "mathlib_project": f"/srv/stevin/mathlib-{version}",
          "machine": f"the server in {z['name']}", "kernel_slots": 12, "lean_pool_dir": "/srv/stevin/lean-pool", "lean_pool": 24,
          "cpu_quota_percent": 800, **{k: v for k, v in (reg.get("worker") or {}).items() if not isinstance(v, dict)}}
search = (reg.get("worker") or {}).get("search") or {}
zone = {k: z[k] for k in ("name", "model_url", "model", "web_proxy", "locked_off", "reasoning_off") if k in z}
tables = [("worker", worker)] + ([("worker.search", search)] if search else []) + [("zone", zone)]
text = inst.toml(tables, "# The registry (hosted/instance.py), written by hosted/provision-zone.sh; add-user.sh adds the users.")
for name, u in (reg.get("users") or {}).items():
    text += f"\n[users.{name}]\n" + "".join(f"{k} = {inst._q(v)}\n" for k, v in u.items())
bad = inst.check(tomllib.loads(text))
if bad:
    sys.exit("; ".join(bad))
p.write_text(text)
print(f"{p}: [zone] {zone['name']}, {len(reg.get('users') or {})} users kept")
PY
chmod 0600 /etc/stevin/worker.toml
# beside /etc/stevin, not in it: that directory is root's alone (provision-worker.sh makes it 0700), and the accounts
# must read the lock, or it is not in force
/usr/local/sbin/stevin-instance zone-policy > /etc/stevin-zone.toml.new
chmod 0644 /etc/stevin-zone.toml.new && chown root:root /etc/stevin-zone.toml.new && mv /etc/stevin-zone.toml.new /etc/stevin-zone.toml
rm -f /etc/stevin/zone.toml
cat /etc/stevin-zone.toml

step "3. git cannot push out of the zone"
# beside /etc/stevin, not in it: git skips a hook it cannot reach with no more than a hint, and that directory is root's
# alone, so inside it no account but root would be stopped. A hook stops an accident, not a push made on
# purpose with --no-verify or a ~/.gitconfig of one's own.
rm -rf /etc/stevin/git-hooks
install -d -m 0755 /etc/stevin-git-hooks
cat > /etc/stevin-git-hooks/pre-push <<'HOOK'
#!/bin/sh
# Written by hosted/provision-zone.sh: nothing leaves the zone, so no push but to a repository on this machine.
case "$2" in
  /*|file://*) exit 0 ;;
esac
echo "pre-push: refused, nothing leaves the zone ($1 is $2; hosted/provision-zone.sh)" >&2
exit 1
HOOK
chmod 0755 /etc/stevin-git-hooks/pre-push
git config --system core.hooksPath /etc/stevin-git-hooks
runuser -u "$ADMIN" -- git -C "$REPO" remote set-url --push origin DISABLED
echo "core.hooksPath $(git config --system core.hooksPath); $REPO pushes to $(runuser -u "$ADMIN" -- git -C "$REPO" remote get-url --push origin)"

step "4. the worker: packages, Mathlib, the bare repository, the checker tools, Loogle, the zbMATH mirror, the firewall"
bash "$HERE/provision-worker.sh" "$ADMIN" "https://$Z_HOST"

step "5. the bare repository fetches from GitHub, read-only"
ORIGIN_URL="$(runuser -u "$ADMIN" -- git -C "$REPO" remote get-url origin)"
case "$ORIGIN_URL" in https://github.com/*) ;; *) echo "the admin's checkout should come from https://github.com/…, not $ORIGIN_URL"; exit 1 ;; esac
ORIGIN_URL="https://github.com/${ORIGIN_URL#*github.com/}"          # never a token written into the URL
runuser -u "$ADMIN" -- git -C /srv/stevin/repo.git remote set-url origin "$ORIGIN_URL" 2>/dev/null \
  || runuser -u "$ADMIN" -- git -C /srv/stevin/repo.git remote add origin "$ORIGIN_URL"
runuser -u "$ADMIN" -- git -C /srv/stevin/repo.git remote set-url --push origin DISABLED
runuser -u "$ADMIN" -- git -C "$REPO" remote set-url origin "$ORIGIN_URL"
runuser -u "$ADMIN" -- git -C "$REPO" remote set-url --push origin DISABLED
runuser -u "$ADMIN" -- env HOME="$ADMIN_HOME" git config --global credential.https://github.com.helper store
( umask 077; printf 'https://x-access-token:%s@github.com\n' "$(tr -d '[:space:]' < "$Z_GITHUB_TOKEN_FILE")" > "$ADMIN_HOME/.git-credentials" )
chown "$ADMIN": "$ADMIN_HOME/.git-credentials"
runuser -u "$ADMIN" -- env HOME="$ADMIN_HOME" GIT_TERMINAL_PROMPT=0 https_proxy="$Z_WEB_PROXY" \
  git -C /srv/stevin/repo.git fetch -q origin +refs/heads/main:refs/heads/main
echo "/srv/stevin/repo.git main: $(runuser -u "$ADMIN" -- git -C /srv/stevin/repo.git rev-parse --short main) from $ORIGIN_URL"

step "6. Caddy, the users' door on this machine"
bash "$HERE/caddy-install.sh"
install -m 0755 "$HERE/front.py" /usr/local/sbin/stevin-front
python3 -I - "$Z_HOST" "$Z_TLS" "$Z_TLS_CERT" "$Z_TLS_KEY" <<'PY'
import sys, tomllib
from pathlib import Path
host, tls, cert, key = sys.argv[1:5]
p = Path("/etc/stevin/users.toml")
cfg = tomllib.loads(p.read_text()) if p.exists() else {}
front = {"host": host, "worker": "127.0.0.1", "tls": tls, **({"tls_cert": cert, "tls_key": key} if tls == "files" else {})}
cfg["front"] = front
q = lambda v: str(v) if isinstance(v, int) else '"' + str(v) + '"'
out = ["# The users of the zone's server (hosted/front.py). Tokens are secrets: this file is root's, mode 0600.", "", "[front]"]
out += [f"{k} = {q(v)}" for k, v in sorted(front.items())]
for name, u in sorted((cfg.get("users") or {}).items()):
    out += ["", f"[users.{name}]"] + [f"{k} = {q(v)}" for k, v in sorted(u.items())]
p.touch(mode=0o600); p.chmod(0o600); p.write_text("\n".join(out) + "\n")
PY
install -d -o caddy -g caddy /var/log/caddy
chown -R caddy:caddy /var/log/caddy
if [ "$Z_TLS" = files ]; then chgrp caddy "$Z_TLS_CERT" "$Z_TLS_KEY" && chmod 0640 "$Z_TLS_CERT" "$Z_TLS_KEY"; fi
stevin-front apply
systemctl enable --quiet --now caddy

step "7. LeanSearch on the CPU"
if [ -n "$Z_LEANSEARCH_INDEX_URL" ]; then
  bash "$HERE/leansearch-worker.sh" "$ADMIN" --cpu --index-from "$Z_LEANSEARCH_INDEX_URL" --sha256 "$Z_LEANSEARCH_INDEX_SHA256" \
    --token-file "$Z_GITHUB_TOKEN_FILE"
  grep -q '^\[worker.search\]' /etc/stevin/worker.toml || printf '\n[worker.search]\nleansearch = "http://127.0.0.1:8090"\n' >> /etc/stevin/worker.toml
else
  echo "no leansearch_index_url in $CONF: LeanSearch stays off (the agents say so); rerun with one to add it"
fi
bash "$HERE/firewall.sh" >/dev/null

step "8. the check"
bash "$HERE/zone-check.sh" || true
echo
echo "zone server ready. The users, the admin first:"
echo "  sudo bash $HERE/add-user.sh $ADMIN 0 $Z_MODEL_KEY_FILE \"<your name>\""
echo "  sudo stevin-front add $ADMIN 8765        (it prints the link: https://$Z_HOST/k/…)"
[ "$Z_TLS" = internal ] && echo "  the users' browsers trust Caddy's root certificate: /var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt"
exit 0
