"""vm/distro/console-setup.py SOCKET USER PASSWORD PUBKEY: for a cloud image without cloud-init (openEuler's), what
cloud-init does for the others (vm/test-distros.sh), typed on the VM's serial console: logged in with the image's
documented root password, a user `stranger` with sudo and the run's ssh key, lingering. Exits 0 once the console
prints the marker of the last command; 1 after five minutes without it."""
import socket
import sys
import time

sock_path, user, password, pubkey = sys.argv[1:5]
MARK = "STEVIN-CONSOLE-DONE"
s = socket.socket(socket.AF_UNIX)
s.connect(sock_path)
s.settimeout(1)
seen = ""


def wait(*words: str, seconds: float = 300) -> str | None:
    """The first of `words` the console prints, reading until then; None when none came in time."""
    global seen
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            got = s.recv(4096).decode(errors="replace")
        except TimeoutError:
            got = ""
        seen += got
        for w in words:
            if w in seen:
                seen = seen[seen.index(w) + len(w):]
                return w
        if not got:
            s.sendall(b"\r")
    return None


def say(line: str) -> None:
    s.sendall(line.encode() + b"\r")


if not wait("login:"):
    sys.exit("no login prompt on the console")
say(user)
wait("Password:", seconds=30)
say(password)
if wait("# ", "Login incorrect", seconds=60) != "# ":
    sys.exit("the root login was refused")
for cmd in ["useradd -m -s /bin/bash stranger",
            "install -d -m 700 -o stranger -g stranger /home/stranger/.ssh",
            f"echo '{pubkey}' > /home/stranger/.ssh/authorized_keys",
            "chown stranger:stranger /home/stranger/.ssh/authorized_keys && chmod 600 /home/stranger/.ssh/authorized_keys",
            "echo 'stranger ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/stranger && chmod 440 /etc/sudoers.d/stranger",
            "loginctl enable-linger stranger",
            "systemctl enable --now sshd",
            f"echo {MARK[:8]}''{MARK[8:]}"]:          # the marker split, so the typed command itself does not match
    say(cmd)
sys.exit(0 if wait(MARK, seconds=120) else "the console did not finish")
