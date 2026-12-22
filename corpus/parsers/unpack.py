"""A source's archive unpacked in the sandbox (server/page_sources.py, R-289): a repository host's tar.gz or zip, or one
fetched by its URL. It runs without network on bytes from the network, so it is a parser like the others: sent as one
program after common.py, it reads `archive` and `job.json` and hands back `checked.tar.gz`, the files it kept, and
`manifest.json`.

It refuses the whole archive when a member's path leaves the target (absolute, `..`, a drive letter), when there are more
members than `max_members`, or when the files together are more than `max_bytes` unpacked. A link, a device or a FIFO is
never unpacked: it is left out and named in the manifest. A single top directory (a host's `owner-repo-commit/`) is
dropped; with `under`, only the files below that directory are kept, as a source of a repository's directory."""

import gzip
import hashlib
import io
import json
import posixpath
import re
import tarfile
import zipfile

LICENCE_NAMES = ("license", "licence", "copying", "notice", "unlicense")


class Refused(Exception):
    pass


def safe_path(name):
    """The member's path inside the target, or Refused: never absolute, never `..`, never a drive letter or a backslash."""
    p = name.replace("\\", "/")
    if p.startswith("/") or re.match(r"^[A-Za-z]:", p) or ".." in p.split("/") or "\x00" in p:
        raise Refused(f"a member's path leaves the archive: {name[:80]}")
    p = posixpath.normpath(p)
    return "" if p == "." else p


def members(data, max_members, max_bytes):
    """[(path, bytes)] of the regular files, and [(path, kind)] of what was left out, for a tar (gzipped or not) or a zip."""
    files, left, total = [], [], 0

    def take(k, path, size, read):
        nonlocal total
        if k >= max_members:
            raise Refused(f"the archive has more than {max_members} members")
        total += size
        if total > max_bytes:
            raise Refused(f"the archive is more than {max_bytes // 2**20} MB once unpacked")
        body = read()
        if len(body) != size:
            raise Refused(f"a member is not the size the archive says: {path[:80]}")
        files.append((path, body))

    if data[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for k, info in enumerate(z.infolist()):
                path = safe_path(info.filename)
                mode = (info.external_attr >> 16) & 0o170000
                if info.is_dir() or not path:
                    continue
                if mode not in (0, 0o100000):          # a link (0o120000), a device or a FIFO, as Unix zips mark them
                    left.append((path, "link" if mode == 0o120000 else "special"))
                    continue
                take(k, path, info.file_size, lambda i=info: z.read(i))
        return files, left
    raw = data
    if data[:2] == b"\x1f\x8b":
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as g:
            raw = g.read(max_bytes * 2 + 1)            # the tar's own headers on top of the files
        if len(raw) > max_bytes * 2:
            raise Refused(f"the archive is more than {max_bytes // 2**20} MB once unpacked")
    try:
        tf = tarfile.open(fileobj=io.BytesIO(raw), mode="r:")
    except tarfile.TarError:
        raise Refused("neither a tar nor a zip archive")
    for k, m in enumerate(tf):
        if m.name == "pax_global_header":
            continue
        path = safe_path(m.name)
        if m.isdir() or not path:
            continue
        if not m.isfile():
            left.append((path, "link" if (m.issym() or m.islnk()) else "special"))
            continue
        take(k, path, m.size, lambda m=m: tf.extractfile(m).read())
    return files, left


def strip_top(files, left):
    """Without the one directory every path starts with, when there is one (a host's `owner-repo-commit/`)."""
    tops = {p.split("/", 1)[0] for p, _ in files + left}
    if len(tops) == 1 and all("/" in p for p, _ in files + left):
        cut = len(next(iter(tops))) + 1
        return [(p[cut:], b) for p, b in files], [(p[cut:], why) for p, why in left]
    return files, left


def is_licence(path):
    base = posixpath.basename(path).lower()
    return any(base == n or base.startswith(n + ".") or base.startswith(n + "-") or base.startswith(n + "_") for n in LICENCE_NAMES)


def run(data, job):
    files, left = members(data, int(job["max_members"]), int(job["max_bytes"]))
    files, left = strip_top(files, left)
    under = (job.get("under") or "").strip("/")
    if under:
        pre = under + "/"
        files = [(p[len(pre):], b) for p, b in files if p.startswith(pre)]
        left = [(p[len(pre):], why) for p, why in left if p.startswith(pre)]
        if not files:
            raise Refused(f"the archive has no files under {under}")
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz", format=tarfile.PAX_FORMAT) as t:
        for p, b in files:
            info = tarfile.TarInfo(p)
            info.size, info.mode, info.mtime = len(b), 0o644, 0
            t.addfile(info, io.BytesIO(b))
    manifest = {"files": [{"path": p, "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()} for p, b in files],
                "leftOut": [{"path": p, "why": why} for p, why in left][:50], "leftOutCount": len(left),
                "licences": [{"path": p, "text": b[:4000].decode("utf-8", "replace")} for p, b in files if is_licence(p)][:10]}
    return out.getvalue(), manifest


def main():
    job = json.load(open("job.json"))
    try:
        packed, manifest = run(open("archive", "rb").read(), job)
    except Refused as e:
        json.dump({"refused": str(e)}, open("manifest.json", "w"))
        return
    except (OSError, EOFError, zipfile.BadZipFile, tarfile.TarError) as e:
        json.dump({"refused": f"the archive could not be read: {type(e).__name__}: {e}"[:300]}, open("manifest.json", "w"))
        return
    if len(packed) > int(job.get("max_packed", 7_500_000)):
        json.dump({"refused": f"its files are more than {int(job.get('max_packed', 7_500_000)) // 10**6} MB even compressed"}, open("manifest.json", "w"))
        return
    open("checked.tar.gz", "wb").write(packed)
    json.dump(manifest, open("manifest.json", "w"))
