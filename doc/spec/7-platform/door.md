---
title: "The door: a tablet on the computer's own network"
order: 35
---
# The door: a tablet on the computer's own network

In a basic install the workspace server runs on the mathematician's own computer: a workstation, a laptop or a
headless server. A pen tablet joins it as a peripheral of that computer or as a client of its own, in its browser, over
the network both are on. The **door** is how such a client reaches the workspace server, and who it lets in. It is the
whole of a basic install that faces the network, so it admits nobody by where they are, only by a pairing the
mathematician made on the computer. In a hosted installation the front holds the door (`7-platform/hosted-and-operations.md`);
this module is the basic install's.

## Design

The door is off until the mathematician turns it on (`./stevinctl door on`, or the gear). Off, the server listens on
loopback only. On, it listens in plain HTTP on loopback only, for the computer's own browser and the page drivers, and
in HTTPS on the computer's network addresses.

A tablet is admitted by a link of its own, shown on the computer as a QR code and as text (`./stevinctl door pair`, or
the gear's *Devices*), good for five minutes and once. The link goes through one address: the one of the computer's
default route, or under WSL's NAT networking the hotspot's address added as a name, or another the mathematician names
(`--via`); loopback and the bridges of containers and virtual machines are never offered, since no tablet reaches them.
A device's cookie belongs to the address it was paired through, so the computer also shows that address as the one
the tablet opens Stevin at from then on. The link's secret is in its fragment, which neither the server's
log nor any proxy sees. Opened on the tablet, the pairing page sends it back once, and the server answers with the
device's cookie. The gear lists every paired device, when it was last seen, and takes one off at a time.

The tablet trusts the door's certificate because it installs, once, the root of a certificate authority of the
computer's own. That authority is limited by a name constraint to the door's addresses and names, so it vouches for
nothing else. When an address of the computer changes, a new authority is made, and the tablet installs its root again
(removing the old one, as the README says).

Where the network keeps devices apart (an office's or a café's Wi-Fi often does), the tablet cannot open the link. The
computer can then host a network of its own, a hotspot, which the mathematician sets up by hand
(`doc/how-to/tablet-hotspot.md`). Setup never does it, because it needs an administrator's rights.

## How it works

`server/door.py`: the state (`config/door.toml`), the authority and the certificate (`config/tls/door/`, keys readable
by the account alone), pairing, the devices (`config/door-devices.json`, each by the hash of its cookie), the CSRF
tokens, and the gate every request passes after the `Host` and `Origin` check of R-226. `client/pair.html` is the
pairing page, `client/csrf.js` adds the device's token to every request that changes something, and `client/door.js` is
the gear's *Devices*. A request from loopback is not the door's concern: it passes R-226 as before.

A server whose `[server] host` is not loopback alone (a hosted worker's, which its front reaches over a tunnel) keeps
the door off and says why.

## Requirements

### R-229 · Nothing reachable before pairing

With the door off, the workspace server MUST listen on loopback only. With it on, a request from the network without a
paired device's cookie MUST be answered with the pairing page (or 401) and nothing else: no page, no status, no static
file, no socket. Admitting a network or an address is not admission. A pairing link MUST carry at least 128 random
bits, MUST be good for at most five minutes and once, MUST be asked for on the computer itself, and MUST NOT appear in
any log. It MUST become a cookie that is `Secure`, `HttpOnly` and `SameSite=Strict`, kept by the server only as a hash,
listed in the gear with the device's label and when it was last seen, and revocable per device. Failed claims MUST be
limited per address.

### R-230 · TLS only on the network, from an authority that vouches for the door alone

On the network the server MUST answer in HTTPS only, with HSTS. The certificate MUST come from a certificate authority
of the computer's own whose key is readable by the mathematician's account alone and which carries a name constraint
limited to the door's addresses and names, so that installing its root on a tablet lets it vouch for no other site. The
names the server answers to (R-226) MUST include the names the door's certificate is issued for.

### R-231 · Origin and a CSRF token on every change over the door; consent turned on confirmed on the computer

Over the door, every request that changes something MUST carry `Origin`, which MUST be the door's own (R-226), and a
CSRF token tied to the device, and every socket MUST carry `Origin`. A consent component turned on from a paired device
MUST NOT take effect until the mathematician confirms it on the computer itself (`./stevinctl consent confirm`, or the
gear in the computer's own browser), since a script injected into the device's page could complete any confirmation
on the device. Turning a component off from a device takes effect at once. Every change MUST be logged with the device
that asked for it. A page already open MUST follow without a reload: the computer's page shows the request with Confirm
and Refuse, the gear open or not, and the device's page shows the check-mark once it is confirmed.

### R-232 · Every page with a strict Content-Security-Policy and its headers

Every response of the workspace server MUST carry a Content-Security-Policy that allows no inline script and no
script but its own, connections only to its own origin, no frame anywhere (`frame-ancestors 'none'`); and
`X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`. Inline styles are allowed only for KaTeX's layout.
Papers stay served as sandboxed attachments (R-226).

## Not built

- **A tablet on WSL2's NAT networking.** The Linux side of WSL2 is not reachable from the network unless WSL's mirrored
  networking is on, and then only once Windows' firewall for WSL admits the door's port. `./stevinctl door on` says the
  first, `./stevinctl door pair` the second with the rule to add, and the hotspot how-to describes both.
- **The pairing protocol's model.** The door is TLS, a single-use link and a cookie; a pairing that is anything else
  waits for a model of its protocol.
