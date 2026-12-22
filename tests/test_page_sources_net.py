"""Each repository host's entry asked for real through the running gateway's /repo route (R-289): the commit a branch is
at, a file at that commit, and the archive at that commit unpacked as the sandbox would. `./stevinctl test net`; needs
./stevinctl start, the network and the consent to web research."""

import json

import pytest

from corpus.egress import Egress
from corpus.parsers import unpack
from proxy.egress import load_config
from server import page_sources

pytestmark = pytest.mark.net
eg = Egress()
if eg.stats().get("error"):
    pytest.skip("egress gateway not running; ./stevinctl start", allow_module_level=True)
if not eg.token_file.with_name(".egress-research-token").exists():
    pytest.skip("no server token: the gateway was started by an earlier version", allow_module_level=True)

CFG = load_config()
# small public repositories, one per host, each with a file whose first bytes are known
HOSTS = [("github", "octocat", "Hello-World", "README", b"Hello World"),
         ("gitlab", "gitlab-examples", "minimal-ruby-app", "server.rb", b"require"),
         ("codeberg", "Codeberg", "org", "README.md", b"#"),
         ("gitee", "oschina", "git-osc", "README.md", b"")]


def asked(r, what):
    if r.get("reason") in ("consent", "zone", "paused", "capped"):
        pytest.skip(f"not asked: {r.get('error')}")
    if r.get("status") in (429, 502, 503, 504) or (r.get("status") is None and "timed out" in str(r.get("error"))):
        pytest.skip(f"{what} does not answer: {r.get('error')}")
    assert r.get("status") == 200, (what, r.get("status"), r.get("error"))
    return r["body"]


@pytest.mark.parametrize("service, owner, repo, path, starts", HOSTS)
def test_a_hosts_head_file_and_archive_come_through_the_route(service, owner, repo, path, starts):
    svc = CFG["services"][service]
    commit = page_sources.head_commit(asked(eg.repo(service, "head", owner, repo, ref="HEAD"), f"{service} head"), svc["head_sha"])
    assert commit and page_sources.COMMIT.match(commit)
    body = asked(eg.repo(service, "file", owner, repo, commit=commit, path=path), f"{service} file")
    assert body.startswith(starts) and len(body) > 0
    if "archive" not in svc:                     # Gitee: files only (config/egress.toml)
        assert eg.repo(service, "archive", owner, repo, commit=commit)["status"] == 400
        return
    archive = asked(eg.repo(service, "archive", owner, repo, commit=commit), f"{service} archive")
    packed, made = unpack.run(archive, {"max_members": 20_000, "max_bytes": 200 * 2**20})
    assert path in {f["path"] for f in made["files"]}, sorted(f["path"] for f in made["files"])[:20]


def test_the_route_takes_no_url_and_no_path_out_of_the_repository():
    r = eg.repo("github", "file", "octocat", "Hello-World", commit="0" * 40, path="../../etc/passwd")
    assert r["status"] == 400
    r = eg.repo("papers", "file", "o", "r", commit="0" * 40, path="a")
    assert r["status"] == 400
    r = Egress(token="wrong").repo("github", "head", "octocat", "Hello-World", ref="HEAD")
    assert r["status"] in (401, 403), json.dumps(r)[:200]
