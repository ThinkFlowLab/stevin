"""A page's sources (R-289): what was fetched from a URL the mathematician confirmed with a tap, kept beside the page's
papers. A source is one file, a repository or a directory of one at a commit, or what a URL on any other host answered.

    resolve(cfg, url)  the URL read against the repository hosts' entries in config/egress.toml (the code names no host):
                       a file, a directory or a repository, at a ref or a commit; else a page fetched as given
    describe(r)        what the tap will fetch, in the mathematician's words, on the Chair's proposal
    fetch(...)         the fetch after the tap: the commit a ref is at, then the file or the archive at that commit through the
                       gateway's /repo route, or the URL through the research fetch route (R-275); an archive unpacked in the
                       sandbox (corpus/parsers/unpack.py) and its checked files kept under `<page>.sources/<id>/`
    validate_source, validate_state, fold   the events `source` (the tap) and `sourceState` (the server's), and the list

Nothing here runs what was fetched: it is data, read by the agents' tools source.list, source.get and source.grep, and
Lean from it is compiled only on the kernel."""

from __future__ import annotations

import io
import json
import os
import posixpath
import re
import tarfile
import urllib.parse
from pathlib import Path

ID = re.compile(r"^so-[a-z0-9-]{1,60}$")
STATE_ID = re.compile(r"^ss-[a-z0-9-]{1,60}$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
STATES = ("fetching", "unpacking", "ready", "failed")
KINDS = ("file", "tree", "either", "page")
URL_MAX = 2000
FILE_TEXT_MAX = 2_000_000          # a file larger than this is listed, not read whole by source.get or searched by source.grep
GO_IMPORT = re.compile(rb"<meta\s+name=[\"']go-import[\"']", re.I)    # what GitHub, GitLab, Gitea and Forgejo put in a repository's page


def repositories(cfg: dict) -> dict[str, dict]:
    return {name: svc for name, svc in (cfg.get("services") or {}).items() if svc.get("repository")}


def _matcher(template: str) -> re.Pattern:
    """A link's template as a pattern: {owner}, {repo}, {ref} one path segment each, {path} the rest."""
    out, pos = [], 0
    for m in re.finditer(r"\{(owner|repo|ref|path)\}", template):
        out.append(re.escape(template[pos:m.start()]))
        out.append(f"(?P<{m.group(1)}>.+)" if m.group(1) == "path" else f"(?P<{m.group(1)}>[^/?#]+)")
        pos = m.end()
    out.append(re.escape(template[pos:]))
    return re.compile("^" + "".join(out) + "$")


def resolve(cfg: dict, url: object) -> dict | str:
    """{route: repository, service, machine, owner, repo, ref (a branch, a tag or a commit; None for the default branch),
    path, kind: file | tree | either} for a link on a repository host; {route: page, url, kind: page} for any other https or
    http URL; or why the URL cannot be fetched."""
    if not isinstance(url, str) or not url.strip() or len(url) > URL_MAX:
        return f"a URL of at most {URL_MAX} characters"
    url = url.strip()
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
        return "an http or https URL with a host name and no credentials"
    bare = urllib.parse.urlunsplit(("https", u.netloc.lower(), u.path.rstrip("/"), "", ""))
    for name, svc in repositories(cfg).items():
        for kind in ("file", "either", "tree"):
            for template in svc.get(f"web_{kind}") or []:
                m = _matcher(template).match(bare)
                if not m:
                    continue
                d = m.groupdict()
                repo = d["repo"].removesuffix(".git")
                path = urllib.parse.unquote(d.get("path") or "")
                if kind != "file" and not svc.get("archive"):
                    return (f"{svc.get('machine', name)} gives a repository's archive to no program that says who it is, so only "
                            "a file is fetched from it: give the link of each file")
                return {"route": "repository", "service": name, "machine": svc.get("machine", name), "owner": d["owner"],
                        "repo": repo, "ref": d.get("ref"), "path": path, "kind": "tree" if kind == "tree" and not path else kind,
                        "url": url}
    if any(u.hostname == h or u.hostname.endswith("." + h.lstrip(".")) for svc in repositories(cfg).values() for h in svc.get("hosts") or []):
        return (f"{u.hostname} is a repository host, and this link is not to a file, a directory or a repository on it; "
                "give the link to the file or the repository")
    return {"route": "page", "url": url, "kind": "page"}


def short(commit: str | None) -> str:
    return (commit or "")[:10]


def describe(r: dict) -> str:
    """What the tap fetches, said on the Chair's proposal."""
    if r["route"] == "page":
        return f"the page or file at {urllib.parse.urlsplit(r['url']).hostname}, as the site sends it"
    at = (f"at commit {short(r['ref'])}" if r.get("ref") and COMMIT.match(r["ref"]) else
          f"at the commit {r['ref']} points to now" if r.get("ref") else "at the commit its default branch points to now")
    where = f"{r['owner']}/{r['repo']} on {r['machine']}"
    if r["kind"] == "file":
        return f"the file {r['path']} of {where}, {at}"
    if r["kind"] == "either":
        return f"{r['path']} of {where} (a file, or a directory as an archive), {at}"
    if r.get("path"):
        return f"the directory {r['path']} of {where}, as an archive, {at}"
    return f"the repository {where}, as an archive, {at}"


# ---- events ----

def _str(v, n: int) -> bool:
    return isinstance(v, str) and len(v) <= n


def validate_source(ev: dict) -> str | None:
    """The tap's event: what was asked for, as the Chair's proposal said it (the server copies it from there)."""
    if not (isinstance(ev.get("id"), str) and ID.match(ev["id"])):
        return "a source's id is so- and a few lowercase letters, digits or hyphens"
    if not (_str(ev.get("url"), URL_MAX) and ev["url"].strip()):
        return f"a source has its URL, of at most {URL_MAX} characters"
    if ev.get("kind") not in KINDS:
        return f"a source's kind is one of {KINDS}"
    if not (_str(ev.get("what", ""), 400)):
        return "a source's what is at most 400 characters"
    for k in ("service", "owner", "repo", "ref"):
        if ev.get(k) is not None and not _str(ev[k], 200):
            return f"a source's {k} is at most 200 characters"
    if ev.get("path") is not None and not _str(ev["path"], 1000):
        return "a source's path is at most 1000 characters"
    return None


def validate_state(ev: dict) -> str | None:
    if not (isinstance(ev.get("sourceId"), str) and ID.match(ev["sourceId"])):
        return "sourceState needs the sourceId of a source"
    if ev.get("state") not in STATES:
        return f"a source's state is one of {STATES}"
    if ev.get("commit") is not None and not (isinstance(ev["commit"], str) and COMMIT.match(ev["commit"])):
        return "sourceState commit is 40 hexadecimal digits"
    for k in ("bytes", "files", "leftOut"):
        if ev.get(k) is not None and not (isinstance(ev[k], int) and not isinstance(ev[k], bool) and ev[k] >= 0):
            return f"sourceState {k} is a count"
    lic = ev.get("licences")
    if lic is not None and not (isinstance(lic, list) and len(lic) <= 10 and all(
            isinstance(x, dict) and _str(x.get("path"), 300) and _str(x.get("line", ""), 200) for x in lic)):
        return "sourceState licences are at most 10 {path, line}"
    if ev.get("error") is not None and not (_str(ev["error"], 600) and ev["error"].strip()):
        return "sourceState error is a sentence of at most 600 characters"
    if ev.get("reason") is not None and not _str(ev["reason"], 40):
        return "sourceState reason is a word"
    return None


MERGED = ("state", "commit", "bytes", "files", "leftOut", "licences", "error", "reason")


def fold(events: list[dict]) -> list[dict]:
    """The page's sources in the order asked, each with its ref s1, s2 …, who asked and how it went."""
    out: dict[str, dict] = {}
    for e in events:
        if e.get("type") == "source" and e.get("id") not in out:
            out[e["id"]] = {"id": e["id"], "ref": f"s{len(out) + 1}", "url": e.get("url"), "what": e.get("what"), "kind": e.get("kind"),
                            "service": e.get("service"), "owner": e.get("owner"), "repo": e.get("repo"), "path": e.get("path"),
                            "askedBy": e.get("author"), "via": e.get("via"), "chairId": e.get("chairId"), "t0": e.get("t0"),
                            "state": "fetching"}
        elif e.get("type") == "sourceState" and e.get("sourceId") in out:
            out[e["sourceId"]].update({k: e[k] for k in MERGED if k in e})
            out[e["sourceId"]]["updated"] = e.get("t0")
    return list(out.values())


def line(s: dict) -> str:
    """One line per ready source, as every job is told it (agents/context.py)."""
    where = f"{s['owner']}/{s['repo']}" + (f" {s['path']}" if s.get("path") else "") if s.get("owner") else s.get("url", "")
    lic = "; licence " + ", ".join(x["path"] for x in s.get("licences") or []) if s.get("licences") else ""
    at = f" at {short(s.get('commit'))}" if s.get("commit") else ""
    return f"{s['ref']} {where}{at} ({s.get('files') or 0} file{'s' if s.get('files') != 1 else ''}, {size(s.get('bytes') or 0)}{lic})"


def size(n: int) -> str:
    return f"{n / 2**20:.1f} MB" if n >= 2**20 else f"{max(1, round(n / 1024))} KB" if n else "0 KB"


# ---- on disk ----

def sources_dir(pages_root: Path, board: str, page: str) -> Path:
    from server.paths import inside
    return inside(pages_root, board, f"{page}.sources")


def source_dir(pages_root: Path, board: str, page: str, sid: str) -> Path:
    if not ID.match(sid):
        raise ValueError("not a source id")
    return sources_dir(pages_root, board, page) / sid


def manifest(d: Path) -> dict:
    try:
        return json.loads((d / "manifest.json").read_text())
    except (OSError, ValueError):
        return {}


def keep(d: Path, packed: bytes, made: dict, *, max_members: int, max_bytes: int) -> None:
    """The sandbox's repacked files written under d/files, again checked: tarfile's `data` filter refuses what would leave the
    directory, a link and a device, and the members and bytes are counted against the same caps."""
    files = d / "files"
    files.mkdir(parents=True, exist_ok=True)
    total = 0
    with tarfile.open(fileobj=io.BytesIO(packed), mode="r:gz") as t:
        for k, m in enumerate(t):
            total += m.size
            if k >= max_members or total > max_bytes or not m.isfile():
                raise ValueError("the sandbox's archive is not what it said")
            t.extract(m, files, filter="data")
    (d / "manifest.json").write_text(json.dumps(made))


def read(d: Path, path: str) -> bytes | None:
    """A kept file's bytes, or None: the path must be one the manifest lists (the manifest's own string is used, never
    the request's), and it must stay inside the source's files, as written and as the filesystem resolves it."""
    listed = next((f["path"] for f in manifest(d).get("files") or [] if f.get("path") == path), None)
    if not isinstance(listed, str):
        return None
    base = os.path.normpath(os.path.abspath(d / "files"))
    full = os.path.normpath(os.path.join(base, listed))
    if not full.startswith(base + os.sep):
        return None
    real = os.path.realpath(full)
    if not real.startswith(os.path.realpath(base) + os.sep) or os.path.islink(full) or not os.path.isfile(real):
        return None
    with open(real, "rb") as f:
        return f.read()


def text_of(data: bytes) -> str | None:
    if len(data) > FILE_TEXT_MAX or b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def grep(d: Path, needle: str, under: str = "", *, limit: int = 80) -> tuple[list[str], int]:
    """Lines that contain `needle` (plain text, any case), as `path:line: text`, in the kept text files under `under`; and
    how many matched in all. Plain text on purpose: a pattern a model wrote is never run as a regular expression here."""
    want = needle.lower()
    out, n = [], 0
    for f in manifest(d).get("files") or []:
        if under and not (f["path"] == under or f["path"].startswith(under.rstrip("/") + "/")):
            continue
        data = read(d, f["path"])
        txt = text_of(data) if data is not None else None
        if txt is None:
            continue
        for i, ln in enumerate(txt.split("\n"), 1):
            if want in ln.lower():
                n += 1
                if len(out) < limit:
                    out.append(f"{f['path']}:{i}: {ln.strip()[:300]}")
    return out, n


# ---- the fetch after the tap ----

def head_commit(body: bytes, where: str) -> str | None:
    """The commit in a head answer: `where` is a dotted path, a list's index a number ("0.sha")."""
    try:
        v = json.loads(body)
        for part in where.split("."):
            v = v[int(part)] if part.isdigit() else v[part]
    except (ValueError, KeyError, IndexError, TypeError):
        return None
    return v if isinstance(v, str) and COMMIT.match(v) else None


def failure(r: dict, what: str) -> tuple[str, str]:
    """(reason, words) of a gateway answer that is not the file: the refusal's own reason and words when it is typed."""
    if r.get("refused") or r.get("reason"):
        words = r.get("error") or "refused"
        if r.get("use"):
            words += f"; use {r['use']}"
        return str(r.get("reason") or "refused"), words
    if r.get("status") is None:
        return "gateway", r.get("error") or "the egress gateway did not answer"
    if r.get("status") == 404:
        return "not-found", f"{what} was not found (404)"
    if r.get("paused") or r.get("capped"):
        return "paused" if r.get("paused") else "capped", r.get("error") or "the gateway sent nothing"
    return "status", f"{what}: {r.get('error') or 'status ' + str(r.get('status'))}"


def file_name(url: str, ctype: str) -> str:
    base = posixpath.basename(urllib.parse.urlsplit(url).path) or "index"
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base)[:100] or "index"
    if "." not in base and ctype.startswith("text/html"):
        base += ".html"
    return base


def is_archive(data: bytes) -> bool:
    return data[:2] == b"\x1f\x8b" or data[:4] == b"PK\x03\x04" or (len(data) > 262 and data[257:262] == b"ustar")
