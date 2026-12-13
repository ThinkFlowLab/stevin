"""The Windows install's release files (vm/wsl_release.py, vm/wsl/install-stevin.ps1): the WSL image in parts under
GitHub's limit per file, joined back byte for byte, and the install script with the release's values written in; the
script itself, run by PowerShell where there is one (`pwsh`), against the parts served over HTTP with ranges, with
wsl.exe, the computer's memory and the answers stood in for."""

import hashlib
import http.server
import importlib.util
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("wsl_release", ROOT / "vm" / "wsl_release.py")
wr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wr)
TEMPLATE = (ROOT / "vm" / "wsl" / "install-stevin.ps1").read_text(encoding="utf-8")
TAG, REPO = "2026.12-rc2", "ThinkFlowLab/stevin"


def image(tmp_path, size=10_000) -> Path:
    f = tmp_path / "stevin-2026.12rc2-0123456789ab.wsl"
    f.write_bytes(os.urandom(size))
    return f


def test_the_image_is_split_into_parts_that_join_back_byte_for_byte(tmp_path):
    img = image(tmp_path)
    whole, parts = wr.split(img, tmp_path / "out", part_bytes=4096)
    assert [p["name"] for p in parts] == [f"{img.name}.part{i}" for i in (1, 2, 3)]
    assert [p["size"] for p in parts] == [4096, 4096, 10_000 - 8192]
    joined = b"".join((tmp_path / "out" / p["name"]).read_bytes() for p in parts)
    assert joined == img.read_bytes()
    assert whole == {"name": img.name, "size": 10_000, "sha256": hashlib.sha256(joined).hexdigest()}
    assert all(p["sha256"] == hashlib.sha256((tmp_path / "out" / p["name"]).read_bytes()).hexdigest() for p in parts)
    # an image that fits in one part is one part
    assert len(wr.split(img, tmp_path / "one", part_bytes=wr.PART_BYTES)[1]) == 1
    assert wr.PART_BYTES < 2 * 1024 ** 3                         # GitHub's limit per release file


def test_the_script_gets_the_release_s_values_and_refuses_what_would_not_be_a_file_of_it(tmp_path):
    img = image(tmp_path)
    whole, parts = wr.split(img, tmp_path / "out", part_bytes=4096)
    script = wr.render(TEMPLATE, tag=TAG, repo=REPO, image=whole, parts=parts)
    assert wr.MARK not in script
    assert f"$Release = 'https://github.com/{REPO}/releases/download/{TAG}'" in script
    assert f"Sha256 = '{whole['sha256']}'" in script and script.count(".part") >= 3
    for bad in ({**whole, "name": "x'; Remove-Item C:\\ -Recurse; '"}, {**whole, "sha256": "0" * 63}, {**whole, "size": 0}):
        with pytest.raises(ValueError):
            wr.render(TEMPLATE, tag=TAG, repo=REPO, image=bad, parts=parts)
    with pytest.raises(ValueError):
        wr.render(TEMPLATE, tag="latest", repo=REPO, image=whole, parts=parts)


def test_main_writes_the_parts_the_script_and_their_sums_beside_the_image(tmp_path, capsys):
    img = image(tmp_path)
    assert wr.main([str(img), "--tag", TAG, "--repo", REPO, "--part-bytes", "4096"]) == 0
    out = tmp_path / f"release-{img.name.removesuffix('.wsl')}"
    assert sorted(f.name for f in out.iterdir()) == sorted(["SHA256SUMS", "install-stevin.ps1", *(f"{img.name}.part{i}" for i in (1, 2, 3))])
    sums = subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS", "--ignore-missing"], cwd=out, capture_output=True, text=True)
    assert sums.returncode == 0, sums.stdout + sums.stderr
    assert img.exists()                                          # the image itself is left as it is


def test_the_script_never_exits_since_under_irm_iex_it_runs_in_the_caller_s_window():
    code = [re.sub(r'"[^"]*"|\'[^\']*\'', "", ln.split("#", 1)[0]) for ln in TEMPLATE.splitlines()]   # statements, not words in a message
    assert not [ln for ln in code if re.search(r"\bexit\b", ln, re.I)]
    assert TEMPLATE.count(wr.MARK) == 1


# ---- the script run by PowerShell, where there is one ----

PWSH = shutil.which("pwsh") or os.environ.get("STEVIN_PWSH")
needs_pwsh = pytest.mark.skipif(not (PWSH and Path(PWSH).exists()), reason="no PowerShell (pwsh) on this machine: the install script is not run")


class Ranged(http.server.SimpleHTTPRequestHandler):
    """A static server that answers `Range: bytes=N-` as GitHub's does, and counts the requests; `bad` names a file
    served with one byte changed."""
    log: list = []
    bad: set = set()

    def log_message(self, *a):
        pass

    def do_GET(self):
        path = Path(self.translate_path(self.path))
        if not path.is_file():
            self.send_error(404)
            return
        data = path.read_bytes()
        if path.name in self.bad:
            data = bytes([data[0] ^ 1]) + data[1:]
        start = 0
        m = re.fullmatch(r"bytes=(\d+)-", self.headers.get("Range") or "")
        if m:
            start = int(m.group(1))
        type(self).log.append((path.name, start))
        if start >= len(data) and m:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{len(data)}")
            self.end_headers()
            return
        self.send_response(206 if m else 200)
        if m:
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        self.send_header("Content-Length", str(len(data) - start))
        self.end_headers()
        self.wfile.write(data[start:])


@pytest.fixture
def release(tmp_path):
    """The release's files served over HTTP: (its address, its folder, the image's sha256, the script)."""
    img = image(tmp_path, 300_000)
    out = tmp_path / "release"
    assert wr.main([str(img), "--tag", TAG, "--repo", REPO, "--out", str(out), "--part-bytes", "100000"]) == 0
    Ranged.log, Ranged.bad = [], set()
    handler = lambda *a, **k: Ranged(*a, directory=str(out), **k)   # noqa: E731
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", out, hashlib.sha256(img.read_bytes()).hexdigest()
    srv.shutdown()


PRELUDE = r"""
$global:Answers = [System.Collections.Generic.Queue[string]]::new()
foreach ($a in $env:T_ANSWERS.Split(',')) { if ($a) { $global:Answers.Enqueue($a) } }
function global:Read-Host([string]$Prompt) { Add-Content $env:T_LOG "ask: $Prompt"; if ($global:Answers.Count) { $global:Answers.Dequeue() } else { 'n' } }
function global:Get-CimInstance { [pscustomobject]@{ TotalPhysicalMemory = [double]$env:T_RAM } }
function global:Get-PSDrive { [pscustomobject]@{ Free = [double]$env:T_FREE } }   # the disk's free space, whatever the machine's
function global:wsl.exe {
  Add-Content $env:T_LOG ("wsl " + ($args -join ' '))
  $global:LASTEXITCODE = 0
  switch ($args[0]) {
    '--version' { "WSL version: $env:T_WSL"; "Kernel version: 6.6.87.2-1" }
    '--list' { $env:T_DISTROS.Split(',') }
    default { }
  }
}
function global:curl.exe { & curl --silent --show-error @args }
"""


def run_script(tmp_path, url, script: Path, *, answers="", ram=16, free=100, wsl="2.4.4.0", distros="", iex=False):
    log = tmp_path / "calls.log"
    log.write_text("")
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (tmp_path / "prelude.ps1").write_text(PRELUDE)
    dl = tmp_path / "dl"
    run = (f"Get-Content -Raw '{script}' | Invoke-Expression; Write-Output 'the window is still open'" if iex
           else f"& '{script}' -From '{url}' -Dir '{dl}'")
    env = {**os.environ, "T_LOG": str(log), "T_ANSWERS": answers, "T_RAM": str(ram * 1024 ** 3), "T_FREE": str(free * 1024 ** 3), "T_WSL": wsl,
           "T_DISTROS": distros, "USERPROFILE": str(home), "LOCALAPPDATA": str(tmp_path / "local")}
    p = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", f". '{tmp_path / 'prelude.ps1'}'; {run}"],
                       capture_output=True, text=True, env=env, timeout=120)
    return p.stdout + p.stderr, log.read_text().splitlines(), dl


@needs_pwsh
def test_the_script_downloads_checks_joins_and_installs_and_leaves_nothing_behind(tmp_path, release):
    url, out, sha = release
    said, calls, dl = run_script(tmp_path, url, out / "install-stevin.ps1")
    assert "stevin: WSL 2.4.4" in said and "3 parts" in said and "The image is checked" in said, said
    install = [c for c in calls if c.startswith("wsl --install")]
    assert len(install) == 1 and install[0].endswith("--no-launch") and "--from-file" in install[0], calls
    assert calls[-1] == "wsl --distribution Stevin"
    assert not dl.exists()                                          # its own folder, the parts and the image are gone
    assert {n for n, _ in Ranged.log} == {f"{n}.part{i}" for n in ["stevin-2026.12rc2-0123456789ab.wsl"] for i in (1, 2, 3)}
    dl.mkdir()                                                      # a folder of the user's, given as -Dir, stays
    said, calls, dl = run_script(tmp_path, url, out / "install-stevin.ps1")
    assert "The image is checked" in said and dl.is_dir() and not any(dl.iterdir()), said


@needs_pwsh
def test_a_broken_download_goes_on_where_it_stopped(tmp_path, release):
    url, out, _sha = release
    dl = tmp_path / "dl"
    dl.mkdir()
    first = sorted(out.glob("*.part1"))[0]
    (dl / first.name).write_bytes(first.read_bytes()[:40_000])        # what a broken download left
    said, calls, _ = run_script(tmp_path, url, out / "install-stevin.ps1")
    assert (first.name, 40_000) in Ranged.log, Ranged.log             # asked for the rest only
    assert any(c.startswith("wsl --install") for c in calls), said


@needs_pwsh
def test_a_part_that_differs_is_deleted_and_nothing_is_installed(tmp_path, release):
    url, out, _sha = release
    Ranged.bad = {sorted(out.glob("*.part2"))[0].name}
    said, calls, dl = run_script(tmp_path, url, out / "install-stevin.ps1")
    assert "is not the release's file" in said and "nothing was installed" in said, said
    assert not [c for c in calls if c.startswith(("wsl --install", "wsl --unregister"))]
    assert not (dl / sorted(out.glob("*.part2"))[0].name).exists()


@needs_pwsh
def test_an_installed_stevin_is_replaced_only_on_a_yes(tmp_path, release):
    url, out, _sha = release
    said, calls, dl = run_script(tmp_path, url, out / "install-stevin.ps1", distros="Ubuntu,Stevin", answers="n")
    assert "deletes everything in it" in said and not [c for c in calls if c.startswith(("wsl --install", "wsl --unregister"))]
    assert any(f.suffix == ".wsl" for f in dl.iterdir())             # the image stays, checked, for the next run
    said, calls, dl = run_script(tmp_path, url, out / "install-stevin.ps1", distros="Ubuntu,Stevin", answers="y")
    assert "already here and checked" in said, said                  # not downloaded again
    i = [k for k, c in enumerate(calls) if c.startswith(("wsl --unregister", "wsl --install"))]
    assert [calls[k].split()[1] for k in i] == ["--unregister", "--install"]


@needs_pwsh
def test_too_little_memory_for_wsl_is_offered_a_wslconfig_line_and_an_old_wsl_an_update(tmp_path, release):
    url, out, _sha = release
    cfg = tmp_path / "home" / ".wslconfig"
    (tmp_path / "home").mkdir()
    cfg.write_text("[wsl2]\nprocessors=4\n\n[experimental]\nautoMemoryReclaim=gradual\n")
    said, calls, _ = run_script(tmp_path, url, out / "install-stevin.ps1", ram=12, answers="y,n")
    assert "6 GB of 12 GB" in said, said
    assert cfg.read_text().splitlines() == ["[wsl2]", "processors=4", "", "memory=8GB", "[experimental]", "autoMemoryReclaim=gradual"]
    assert any(c.startswith("wsl --install") for c in calls)
    # a no: nothing written and nothing downloaded
    cfg.write_text("[wsl2]\nmemory=4GB\n")
    said, calls, _ = run_script(tmp_path, url, out / "install-stevin.ps1", ram=12, answers="n")
    assert cfg.read_text() == "[wsl2]\nmemory=4GB\n" and "refuses to go on" in said and not Ranged.log[3:]
    # a computer too small for it at all
    said, calls, _ = run_script(tmp_path, url, out / "install-stevin.ps1", ram=8)
    assert "does not fit" in said
    # WSL older than 2.4.4: an update offered, a no changes nothing
    said, calls, _ = run_script(tmp_path, url, out / "install-stevin.ps1", wsl="2.3.26.0", answers="n")
    assert "older than 2.4.4" in said and calls == ["wsl --version", "ask: stevin: Update WSL now (wsl --update)? [y/N]"]


@needs_pwsh
def test_a_disk_with_too_little_free_space_changes_nothing(tmp_path, release):
    url, out, _sha = release
    said, calls, dl = run_script(tmp_path, url, out / "install-stevin.ps1", free=12)
    assert "has 12 GB free" in said and "Nothing was changed" in said, said
    assert not Ranged.log and not [c for c in calls if c.startswith(("wsl --install", "wsl --unregister"))]


@needs_pwsh
def test_run_as_irm_iex_it_takes_the_release_s_address_and_its_window_stays(tmp_path, release):
    url, out, _sha = release
    script = (out / "install-stevin.ps1").read_text().replace(f"https://github.com/{REPO}/releases/download/{TAG}", url)
    (tmp_path / "served.ps1").write_text(script)
    said, calls, _ = run_script(tmp_path, url, tmp_path / "served.ps1", iex=True)
    assert any(c.startswith("wsl --install") for c in calls), said
    assert said.rstrip().endswith("the window is still open")        # no `exit` closed the caller's session
    assert str(tmp_path / "local") in said                           # downloaded under %LOCALAPPDATA%\Stevin\install
