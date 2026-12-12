# A tablet on a network that keeps devices apart: a hotspot of the computer's own

The usual way a tablet reaches Stevin is the network it and the computer are already on: `./stevinctl door on`,
`./stevinctl restart`, `./stevinctl door pair`, and the tablet opens the link (`doc/spec/7-platform/door.md`). This page is
for when that link does not open. Under WSL2 on Windows it never opens until two things are set up once, on any network:
see *Windows with WSL2* below.

## When you need it

Many office, university and café networks keep the devices on them apart ("client isolation", "AP isolation"): each
device reaches the internet, but not the others. The tablet then cannot open the pairing link, however the door is set
up. Two signs: the link times out instead of showing the pairing page, and the computer's door is serving
(`./stevinctl door` says `on`).

The way around it is a network the computer hosts itself, a **hotspot**, which the tablet joins. Nothing else is on it,
and no router you do not control is in the path. Setting it up changes the computer's network settings, and on Windows
it needs an administrator, which is why `./stevinctl setup` never does it. You do it, with the steps below or with the
scripts beside them, which print every command before they run it and take `--dry-run`.

## Linux

With NetworkManager (Ubuntu, Fedora and most desktops), and a Wi-Fi adapter that can be an access point. No root.

1. `scripts/tablet/hotspot-linux.sh up` (or by hand: `nmcli device wifi hotspot ifname <adapter> con-name stevin-hotspot
   ssid stevin-<name>`). It prints the network's name and password, and the computer's address on it.
2. Join that network on the tablet.
3. On the computer: `./stevinctl door on`, `./stevinctl restart`, `./stevinctl door pair --via <the computer's address on
   the hotspot>`. Open the link on the tablet. (Without `--via`, the link goes through the address of the network the
   computer is otherwise on.)

While the hotspot is on, that Wi-Fi adapter is the hotspot: a computer with no second adapter and no cable is offline
meanwhile.

**Undo:** `scripts/tablet/hotspot-linux.sh down` (or `nmcli connection down stevin-hotspot && nmcli connection delete
stevin-hotspot`), then `./stevinctl door off` and `./stevinctl restart` if you want the door closed too.

## Windows with WSL2

Stevin runs inside WSL, and the tablet reaches Windows. Whatever network the tablet is on, two things are needed once
before the door's link opens: WSL's mirrored networking, and a rule in Windows' firewall for WSL. Without the rule the
link times out on the tablet. The hotspot (further below) is needed only on a network that keeps devices apart.

**WSL's mirrored networking** (Windows 11 22H2 and later). WSL then shares Windows' addresses, so the door is reached at
the computer's address on the network. Put this in `%UserProfile%\.wslconfig` and run `wsl --shutdown` from Windows:

```
[wsl2]
networkingMode=mirrored
```

**Windows' firewall for WSL** (Hyper-V) drops every connection from the network into WSL until a rule admits it. Admit
the door's port once, in an administrator's PowerShell (8766 is the door's port, the server's plus one;
`./stevinctl door pair` prints this line with the port it uses):

```
New-NetFirewallHyperVRule -Name stevin-door -DisplayName 'Stevin door' -Direction Inbound -VMCreatorId '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' -Protocol TCP -LocalPorts 8766
```

**Undo:** `Remove-NetFirewallHyperVRule -Name stevin-door`; remove the two lines from `.wslconfig` and `wsl --shutdown`.

Then `./stevinctl door on`, `./stevinctl restart`, `./stevinctl door pair`, and the tablet opens its link.

### On a network that keeps devices apart: the hotspot

**The hotspot.** Settings › Network & internet › Mobile hotspot › on. No administrator. Note the network's name and
password (Properties › Edit).

**From the hotspot into WSL**, one of:

- **With mirrored networking and the firewall rule above**, the door is reached at the hotspot's address directly:
  `./stevinctl door pair --via <the hotspot's address>` (usually 192.168.137.1).

- **A port forward** (any Windows 10 or 11, WSL's default NAT networking): `scripts/tablet.sh up`
  (`./stevinctl tablet up`) does all of it. It switches the hotspot on (`scripts/tablet/hotspot.ps1`, no
  administrator), adds the hotspot's address to the door's names and turns the door on. Then it asks once, through a UAC
  prompt, to forward the door's port from the hotspot's address to WSL, to admit that port in the firewall from the
  hotspot's network only, and to keep the hotspot on while the tablet sleeps (`scripts/tablet/forward.ps1`, each line
  commented). Finally it restarts Stevin and draws two QR codes: one to join the hotspot, one to pair. WSL's address
  changes at every WSL boot, so it is run again each day; it changes nothing that already matches.
  **Undo:** `./stevinctl tablet down` (the forward, the firewall rule and the hotspot), then `./stevinctl door off` and
  `./stevinctl restart`. The registry value that keeps the hotspot on while idle stays; remove `PeerlessTimeoutEnabled`
  under `HKLM\SYSTEM\CurrentControlSet\Services\icssvc\Settings` to undo it too.

## The link `door pair` shows

`./stevinctl door pair` shows one link and its QR code, through the address of the network the computer is on (the
address of its default route); under WSL's NAT networking, through the hotspot's address that `tablet up` added. It
leaves out the addresses no tablet reaches: loopback, and the bridges of Docker and of virtual machines. When the
computer has other addresses the door answers at, it names them, and `./stevinctl door pair --via <address>` makes the
link through one of them.

The device's cookie belongs to the address it was paired through, so the tablet opens Stevin at that address from then
on: `door pair` prints it (`https://<address>:8766/`). Keep it as a bookmark or on the home screen.

## The root certificate on the tablet

The first time, the pairing page offers the computer's root certificate. The tablet installs it once as a CA
certificate, which lets it trust the door; it vouches for nothing but this computer's door. When the computer's address
on the hotspot changes, the door makes a new root, and the tablet installs that one and removes the old.

- **Android:** Settings › Security › More security settings › Encryption & credentials › Install a certificate › CA
  certificate. To remove it: User credentials, or Trusted credentials › User.
- **iPad:** open the downloaded profile in Settings, install it, then turn it on in General › About › Certificate Trust
  Settings. To remove it: General › VPN & Device Management.
- **Huawei with HarmonyOS 2 to 4** (a MatePad, for instance): Settings › Security › More settings › Encryption and
  credentials › Install from storage › CA certificate. To remove it: Settings › Security › More settings › Encryption and
  credentials › Trusted credentials › User, tap the root, then Remove. Clear credentials there removes every
  certificate you added, not only this one.

Firefox keeps a list of its own and does not use the one in the settings; the system's browser and Chrome do. Once the
root is removed, the door's address warns that the connection is not secure, which shows it is gone; the device stays
paired, so installing the root again is enough to use it again.
