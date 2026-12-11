#!/usr/bin/env bash
# tablet.sh — the tablet's route to the workspace server through a hotspot the computer hosts, on Windows with WSL, for a
# network that keeps devices apart (doc/how-to/tablet-hotspot.md says when, and what each step changes). Not part of
# setup: it asks for an administrator's rights.
#
# The tablet joins a network the computer itself hosts (the Windows Mobile hotspot), so no router the author does not
# control is in the path. Then it reaches the door (server/door.py, doc/spec/7-platform/door.md) like any device:
#
#   1. the door is on, its certificate naming the hotspot's address too (`./stevinctl door names add <hotspot ip>`,
#      `./stevinctl door on`): the server answers the network in HTTPS only, and only a paired device;
#   2. the hotspot is on (scripts/tablet/hotspot.ps1, no elevation);
#   3. Windows forwards the hotspot address's door port to WSL's address, its firewall admits that port from the
#      hotspot's subnet only, and the hotspot's idle timeout is off, so it survives a tablet that sleeps
#      (scripts/tablet/forward.ps1, one UAC prompt; the WSL address changes at every WSL boot, so `up` applies it
#      again and rewrites nothing that already matches);
#   4. a pairing link (`./stevinctl door pair`), drawn beside the hotspot's join code.
#
# This one CHANGES STATE (up, down); status and qr only read (qr asks for a new pairing link). Idempotent: a second
# `up` finds everything in place and changes nothing but the pairing link. --dry-run prints every command.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
  cat <<'USAGE'
usage: scripts/tablet.sh up|down|status|qr [--no-restart] [--dry-run]

  up        the door on for the hotspot's address too, hotspot on, the door's port
            forwarded and its firewall rule applied (UAC prompt), the server
            restarted if the door is not serving yet, the route checked from
            Windows, then the SSID, password and a pairing link drawn as two QR
            codes: scan the first to join, the second to pair
  down      hotspot off, port forward and firewall rule removed (UAC prompt); the
            door stays on (./stevinctl door off closes it)
  status    what is in place, without changing anything
  qr        the two QR codes again, with a new pairing link
  --no-restart         do not restart the server even if the door is not serving yet
  --dry-run            print every command, run none
USAGE
}

ACTION=""; RESTART=1
while [ $# -gt 0 ]; do
  take_common "$1" && { shift; continue; }
  case "$1" in
    up|down|status|qr) ACTION="$1"; shift ;;
    --board|--page) shift 2 ;;                       # the old habit: the pairing page opens the boards
    --no-restart) RESTART=0; shift ;;
    *) die "tablet: unknown argument $1 (try --help)" ;;
  esac
done
[ -n "$ACTION" ] || { usage; exit 2; }

PORT="$(port server)"; [ -n "$PORT" ] || die "tablet: the configuration does not load here"
TLS_PORT=$((PORT + 1))                                       # the door's HTTPS port (server/door.py)
PS_DIR="$(dirname "${BASH_SOURCE[0]}")/tablet"
POWERSHELL="/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"   # 5.1: the WinRT projection lives there
[ -x "$POWERSHELL" ] || die "tablet: no Windows PowerShell at $POWERSHELL (this route is WSL on Windows; on Linux, scripts/tablet/hotspot-linux.sh)"

# ps1 SCRIPT ARGS…: run one of the scripts here in Windows PowerShell, key=value lines back.
ps1() { local f="$1"; shift; "$POWERSHELL" -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w "$PS_DIR/$f")" "$@" | tr -d '\r'; }
# elevated SCRIPT ARGS…: the same through one UAC prompt; the elevated shell writes its lines to a file we read back.
elevated() {
  local f="$1"; shift
  # The script is copied to the Windows temp directory first: an elevated shell is not handed the
  # \\wsl.localhost share reliably. Its output comes back through a file beside it.
  local tmp; tmp="$("$POWERSHELL" -NoProfile -Command '$env:TEMP' | tr -d '\r')"
  local win="$tmp\\stevin-tablet-$f" out="$tmp\\stevin-tablet-$f.out"
  cp "$PS_DIR/$f" "$(wslpath -u "$win")"
  local args="-NoProfile -ExecutionPolicy Bypass -Command \"& '$win' $* *> '$out'\""
  args="${args//\'/\'\'}"    # inside PowerShell's single-quoted string a quote is doubled
  "$POWERSHELL" -NoProfile -Command "Remove-Item -ErrorAction SilentlyContinue '$out'; \$p = Start-Process powershell -Verb RunAs -Wait -PassThru -ArgumentList '$args'; exit \$p.ExitCode" \
    || { local said; said="$(tr -d '\r' < "$(wslpath -u "$out")" 2>/dev/null | tail -5)"
         die "tablet: the elevated step failed${said:+: $said}${said:- (no output: UAC declined or timed out?)}"; }
  tr -d '\r' < "$(wslpath -u "$out")"
}
kv() { printf '%s\n' "$1" | sed -n "s/^$2=//p" | head -1; }
# win_tcp HOST PORT: True when Windows itself opens a TCP connection there. The door answers in TLS with this
# computer's own authority, which Windows need not trust, so a connection is the check.
win_tcp() { "$POWERSHELL" -NoProfile -Command "(Test-NetConnection -ComputerName '$1' -Port $2 -WarningAction SilentlyContinue).TcpTestSucceeded" 2>/dev/null | tr -d '\r'; }

# qr_codes SSID PASSPHRASE URL: the join code and the pairing link, side by side (scripts/tablet/qr.py).
qr_codes() { [ -n "$1" ] && [ -n "$2" ] || { warn "  no SSID or passphrase from the hotspot: no QR codes"; return 0; }
  uv run python "$PS_DIR/qr.py" --ssid "$1" --password "$2" --url "$3"; }
# pair_url HOTSPOT_IP: a new pairing link through the hotspot's address, made by the running server (server/door.py)
pair_url() { "$ROOT/stevinctl" door pair --via "$1" 2>/dev/null | grep -oE "https://$1:[0-9]+/pair#[A-Za-z0-9_-]+" | head -1; }

wsl_ip() { ip -4 -o addr show eth0 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -1; }
door_serving() { ss -ltn 2>/dev/null | awk '{print $4}' | grep -q "^0\.0\.0\.0:$TLS_PORT$"; }

section "workspace server"
if ss -ltn 2>/dev/null | grep -q ":$PORT "; then say "  listening: $(ss -ltn | awk -v p=":($PORT|$TLS_PORT)" '$4 ~ p"$" {print $4}' | tr '\n' ' ')"; else say "  not running"; fi

case "$ACTION" in
  status)
    section "door"; "$ROOT/stevinctl" door status | head -1 | sed 's/^/  /'
    section "hotspot"; ps1 hotspot.ps1 status | grep -v '^passphrase=' | sed 's/^/  /'
    section "port forward and firewall"; ps1 forward.ps1 status -Ports "$TLS_PORT" | sed 's/^/  /'
    say "  wsl address now: $(wsl_ip)"
    hs_ip="$(ps1 hotspot.ps1 status | sed -n 's/^ip=//p')"
    if [ -n "$hs_ip" ]; then
      if [ "$(win_tcp "$hs_ip" "$TLS_PORT")" = "True" ]; then say "  $hs_ip:$TLS_PORT answers from Windows"; else say "  $hs_ip:$TLS_PORT: no answer from Windows"; fi
    fi
    ;;
  up)
    section "hotspot"
    hs="$(capture ps1 hotspot.ps1 start)"; err="$(kv "$hs" error)"; [ -z "$err" ] || die "tablet: $err"
    printf '%s\n' "$hs" | grep -v '^passphrase=' | sed 's/^/  /'
    HS_IP="$(kv "$hs" ip)"; HS_PREFIX="$(kv "$hs" prefix)"
    [ "$DRY_RUN" = 1 ] && { HS_IP="${HS_IP:-192.168.137.1}"; HS_PREFIX="${HS_PREFIX:-24}"; }
    [ -n "$HS_IP" ] || die "tablet: the hotspot is $(kv "$hs" state) but has no address yet; run up again in a few seconds"
    SUBNET="$(python3 -c "import ipaddress,sys; print(ipaddress.ip_network('$HS_IP/${HS_PREFIX:-24}', strict=False))")"
    section "the door, for the hotspot's address too (server/door.py)"
    run "$ROOT/stevinctl" door names add "$HS_IP" | sed 's/^/  /'
    run "$ROOT/stevinctl" door on | sed 's/^/  /'
    section "port forward and firewall (one UAC prompt)"
    WSL_IP="$(wsl_ip)"; [ -n "$WSL_IP" ] || die "tablet: no address on eth0 in WSL"
    say "  hotspot ${HS_IP}:$TLS_PORT -> WSL ${WSL_IP}, inbound TCP $TLS_PORT from $SUBNET only (the door; plain HTTP stays on loopback)"
    if [ "$DRY_RUN" = 1 ]; then printf '+ %s\n' "elevated forward.ps1 apply -WslIp $WSL_IP -Ports $TLS_PORT -Subnet $SUBNET"
    else
      fw="$(elevated forward.ps1 apply -WslIp "$WSL_IP" -Ports "$TLS_PORT" -Subnet "$SUBNET")"; printf '%s\n' "$fw" | sed 's/^/  /'
      if printf '%s\n' "$fw" | grep -q 'sharing service restarted'; then
        say "  starting the hotspot again"; hs="$(ps1 hotspot.ps1 start)"; err="$(kv "$hs" error)"; [ -z "$err" ] || die "tablet: $err"
      fi
    fi
    if [ "$RESTART" = 1 ]; then
      section "server"
      # the server reads the door and its certificate at start: a new name, or a door just turned on, needs a restart
      say "  restarting the services, so that the server serves the door with the hotspot's address"
      run "$(dirname "${BASH_SOURCE[0]}")/restart.sh"
    fi
    section "check through the forward"
    # From Windows, not from WSL: a request from WSL comes from WSL's own address, which the firewall
    # rule does not admit, so a check from here says nothing about the tablet's direction.
    if [ "$DRY_RUN" = 1 ]; then printf '+ %s\n' "powershell Test-NetConnection $HS_IP -Port $TLS_PORT"
    elif [ "$(win_tcp "$HS_IP" "$TLS_PORT")" = "True" ]; then say "  $HS_IP:$TLS_PORT answers from Windows"
    else warn "  $HS_IP:$TLS_PORT does not answer from Windows: is the door serving (./stevinctl door)? is iphlpsvc running?"; fi
    section "on the tablet"
    say "  join the WiFi:  $(kv "$hs" ssid)   password: $(kv "$hs" passphrase)"
    say "  then open the pairing link (the second code). The pairing page offers this computer's root certificate, to"
    say "  install once as a CA certificate in Settings > Security > More settings > Encryption and credentials."
    if [ "$DRY_RUN" = 0 ]; then
      url="$(pair_url "$HS_IP")"; door_serving || warn "  the door is not serving: no pairing link"
      say "  pairing link:   ${url:-(none: ./stevinctl door pair)}"; say ""
      qr_codes "$(kv "$hs" ssid)" "$(kv "$hs" passphrase)" "$url"
    fi
    ;;
  qr)
    hs="$(ps1 hotspot.ps1 status)"; HS_IP="$(kv "$hs" ip)"
    [ -n "$HS_IP" ] || die "tablet: the hotspot is $(kv "$hs" state) with no address: ./stevinctl tablet up first"
    url="$(pair_url "$HS_IP")"
    section "on the tablet"
    say "  pairing link: ${url:-(none: is the door on? ./stevinctl door)}"; say ""
    qr_codes "$(kv "$hs" ssid)" "$(kv "$hs" passphrase)" "$url"
    ;;
  down)
    section "port forward and firewall (one UAC prompt)"
    if [ "$DRY_RUN" = 1 ]; then printf '+ %s\n' "elevated forward.ps1 remove -Ports $TLS_PORT"; else elevated forward.ps1 remove -Ports "$TLS_PORT" | sed 's/^/  /'; fi
    section "hotspot"
    capture ps1 hotspot.ps1 stop | grep -v '^passphrase=' | sed 's/^/  /'
    say "  the door stays on: ./stevinctl door off closes it"
    ;;
esac
