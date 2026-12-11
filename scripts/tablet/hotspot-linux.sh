#!/usr/bin/env bash
# hotspot-linux.sh up|down|status [--dry-run] — a Wi-Fi network this Linux computer hosts itself, for a tablet on a
# network that keeps devices apart (doc/how-to/tablet-hotspot.md). Written to be read before it is run: every command
# it would run is printed first, and --dry-run runs none of them. Never run by ./stevinctl setup.
#
# What it needs: NetworkManager (the `nmcli` command, standard on Ubuntu, Fedora and most desktops) and a Wi-Fi
# adapter that can be an access point. It needs no root: NetworkManager lets the person logged in at the desktop make
# a hotspot. While the hotspot is on, that adapter is the hotspot and no longer the computer's connection to the
# office's Wi-Fi; a computer with a second adapter, or a cable, stays online.
#
# What it changes, and `down` undoes:
#   up     makes a NetworkManager connection named "stevin-hotspot" (a WPA2 network with a password nmcli chooses),
#          brings it up, and prints its name, password and the computer's address on it;
#   down   brings it down and deletes that connection, so nothing of it is left;
#   status says whether it is up, and its address.
# The door (server/door.py) then answers on that address like on any other: ./stevinctl door on, ./stevinctl restart,
# ./stevinctl door pair --via <the hotspot's address>.
set -euo pipefail
NAME="stevin-hotspot"          # the NetworkManager connection this script makes and removes; nothing else is touched
ACTION="${1:-}"; DRY=0; [ "${2:-}" = "--dry-run" ] && DRY=1

# show-then-run: every command is printed before it runs, so the person sees exactly what changes
run() { printf '+ %s\n' "$*"; [ "$DRY" = 1 ] || "$@"; }

command -v nmcli >/dev/null || { echo "no nmcli: this script needs NetworkManager; doc/how-to/tablet-hotspot.md has the other ways"; exit 1; }
# the first Wi-Fi adapter NetworkManager knows, e.g. wlp2s0
IFACE="$(nmcli -t -f DEVICE,TYPE device status | awk -F: '$2 == "wifi" {print $1; exit}')"
[ -n "$IFACE" ] || { echo "no Wi-Fi adapter: a hotspot needs one"; exit 1; }

case "$ACTION" in
  up)
    # nmcli makes the access point and a connection called $NAME; it picks the password and prints it below
    run nmcli device wifi hotspot ifname "$IFACE" con-name "$NAME" ssid "stevin-$(hostname -s)"
    [ "$DRY" = 1 ] && exit 0
    # the network's name and password, for the tablet to join (the same nmcli shows them as a QR code too)
    nmcli -s -g 802-11-wireless.ssid,802-11-wireless-security.psk connection show "$NAME" | paste -sd' ' | sed 's/^/network and password: /'
    # this computer's address on the hotspot: the one the tablet opens, and the door's certificate names
    hs_ip="$(ip -4 -o addr show "$IFACE" | awk '{split($4, a, "/"); print a[1]; exit}')"
    echo "this computer on it: ${hs_ip:-?}"
    # the door's link through the hotspot's address, not the address of the network the computer is otherwise on
    echo "next: ./stevinctl door on, ./stevinctl restart, ./stevinctl door pair --via ${hs_ip:-<that address>} (open its link on the tablet)"
    ;;
  down)
    # take the hotspot down and delete its connection; the adapter goes back to the networks it knew
    run nmcli connection down "$NAME" || true
    run nmcli connection delete "$NAME" || true
    ;;
  status)
    nmcli -t -f NAME,DEVICE,STATE connection show --active | grep "^$NAME:" || echo "$NAME: down"
    ip -4 -o addr show "$IFACE" | awk '{print "address: " $4}'
    ;;
  *) sed -n 2,18p "$0"; exit 2 ;;
esac
