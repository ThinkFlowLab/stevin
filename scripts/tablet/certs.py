"""certs.py — the certificates that give the tablet a secure page, which its browser needs before it lends the microphone
(voice; nothing else on the page needs a secure context). A certificate authority of this computer's own,
made once and kept in config/tls/ (ignored by git), and a server certificate it signs for the hotspot's address and
localhost, made again whenever that address is not in it. The tablet installs the authority's public certificate once
(served at http://<hotspot>:8765/tablet/ca.crt); after that https://<hotspot>:8766/ is trusted. Uses the openssl command.

    uv run python scripts/tablet/certs.py --ip 192.168.137.1 [--dry-run]
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TLS = ROOT / "config" / "tls"
CA_KEY, CA_CRT = TLS / "ca.key", TLS / "ca.crt"
KEY, CRT = TLS / "server.key", TLS / "server.crt"
# an organisation, so that the tablet says whose it is ("from null" without one)
CA_NAME = "/O=Stevin (this computer)/CN=Stevin workspace on this computer (local authority)"


def run(cmd: list[str], dry: bool) -> None:
    print("+ " + " ".join(cmd))
    if not dry:
        subprocess.run(cmd, check=True, capture_output=True)


def ips_in(crt: Path) -> set[str]:
    if not crt.exists():
        return set()
    out = subprocess.run(["openssl", "x509", "-in", str(crt), "-noout", "-ext", "subjectAltName"], capture_output=True, text=True).stdout
    return {p.split(":", 1)[1].strip() for p in out.replace("\n", ",").split(",") if p.strip().startswith("IP Address:")}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--ip", required=True, help="the hotspot's address, as the tablet reaches the computer")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    TLS.mkdir(parents=True, exist_ok=True)
    if not (CA_KEY.exists() and CA_CRT.exists()):
        run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(CA_KEY), "-out", str(CA_CRT), "-days", "3650",
             "-subj", CA_NAME, "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign"], a.dry_run)
        if not a.dry_run:
            CA_KEY.chmod(0o600)
        print(f"authority made: {CA_CRT.relative_to(ROOT)} (the tablet installs this one, once)")
    else:
        print(f"authority: {CA_CRT.relative_to(ROOT)}, unchanged")
    if a.ip in ips_in(CRT) and KEY.exists():
        print(f"server certificate: unchanged, for {a.ip}")
        return 0
    ext = TLS / "server.ext"
    if not a.dry_run:
        ext.write_text(f"basicConstraints=CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n"
                       f"subjectAltName=IP:{a.ip},IP:127.0.0.1,DNS:localhost\n")
    run(["openssl", "req", "-newkey", "rsa:2048", "-nodes", "-keyout", str(KEY), "-out", str(TLS / "server.csr"), "-subj", f"/CN={a.ip}"], a.dry_run)
    run(["openssl", "x509", "-req", "-in", str(TLS / "server.csr"), "-CA", str(CA_CRT), "-CAkey", str(CA_KEY), "-CAcreateserial",
         "-out", str(CRT), "-days", "825", "-extfile", str(ext)], a.dry_run)
    if not a.dry_run:
        KEY.chmod(0o600)
    print(f"server certificate made for {a.ip}, 127.0.0.1 and localhost")
    return 0


if __name__ == "__main__":
    sys.exit(main())
