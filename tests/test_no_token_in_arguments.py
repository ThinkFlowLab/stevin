"""No shell script puts a token on a command line: another user on the machine reads every process's arguments (ps,
/proc/<pid>/cmdline) where /proc is not mounted with hidepid. curl takes the header from a file descriptor instead,
`-H @<(printf 'Authorization: Bearer %s\\n' ...)`, printf being the shell's own."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# an Authorization header written out as an argument, quoted either way
HEADER_ARG = re.compile(r"""-H\s+["']Authorization:""")


def shell_scripts() -> list[Path]:
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True).stdout.split()
    out = []
    for rel in tracked:
        p = ROOT / rel
        if p.suffix == ".sh" or (p.is_file() and not p.suffix and p.read_bytes()[:64].startswith(b"#!") and b"sh" in p.read_bytes()[:64]):
            out.append(p)
    return out


def test_the_shell_scripts_are_found():
    names = {p.relative_to(ROOT).as_posix() for p in shell_scripts()}
    assert {"stevinctl", "vm/distro/guest.sh", "hosted/provision-zone.sh"} <= names


def test_no_shell_script_passes_an_authorization_header_as_an_argument():
    found = [f"{p.relative_to(ROOT)}:{n}: {line.strip()[:120]}"
             for p in shell_scripts() for n, line in enumerate(p.read_text(errors="replace").splitlines(), 1)
             if HEADER_ARG.search(line) and not line.lstrip().startswith("#")]
    assert not found, "read the header from a file descriptor, -H @<(printf ...):\n" + "\n".join(found)
