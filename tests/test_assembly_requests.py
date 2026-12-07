"""An assembly's requests to the kernel stay within what the kernel takes, a request it refuses is said and is no verdict
on the texts, and the check before the certificate has the clock its file asks for (kernel/outline.py `program` and
`batches`, agents/driver.py `toolkit_preludes`, agents/well_formed.py `read_parts` and `certify_put_together`,
kernel/service.py `Kernel.clock`). Without Lean: fake kernels answer."""
import asyncio
import json
import re

from agents import driver, kernel_client, lean_read, well_formed
from agents.lean_read import _batch as REAL_BATCH         # the real batch, before the outline fixture replaces it
from kernel import outline, service

KIT = 'macro "claim_tk" : tactic => `(tactic| trivial)\n' + "-- ℝ ℕ\n" * 20000         # a toolkit of about 160 KB


def test_texts_that_share_their_preludes_carry_them_once():
    texts = [f"theorem claim_{i} : True := by claim_tk\n" for i in range(4)]
    p = outline.program(texts, {0: [KIT], 1: [KIT], 2: [KIT]})
    assert p.count(outline._lit(KIT)) == 1                       # texts 0 to 2 share one command; text 3 has none
    assert p.count("#eval show CommandElabM Unit") == 2
    assert [int(i) for i in re.findall(r"let j(\d+) ← ", p)] == [0, 1, 2, 3]
    assert [int(i) for i in re.findall(rf"{outline.MARK} (\d+) ", p)] == [0, 1, 2, 3]
    # preludes that differ are never shared, even between neighbours
    q = outline.program(texts[:2], {0: [KIT], 1: ["-- other\n"]})
    assert q.count(outline._lit(KIT)) == 1 and q.count("#eval show CommandElabM Unit") == 2


def test_a_batch_stays_under_what_the_kernel_takes():
    """An assembly of a plan of a hundred steps: 166 texts, each with the plan's toolkit before it, read in batches of 60 were requests of
    177 MiB, refused 413 by a kernel that reads 4 MiB."""
    assert outline.BATCH_BYTES < service.REQUEST_MAX_BYTES
    texts = [f"theorem claim_{i} : True := by claim_tk\n" + "-- ℝ\n" * 3000 for i in range(166)]
    pre = {i: [KIT] for i in range(166)}
    runs = outline.batches(texts, pre)
    assert [i for r in runs for i in r] == list(range(166))
    for r in runs:
        body = json.dumps({"source": outline.program([texts[i] for i in r], {k: pre[i] for k, i in enumerate(r)}), "names": []})
        assert len(body) <= outline.BATCH_BYTES and len(r) <= 60
    # small texts: the count bounds a batch, as before
    assert [len(r) for r in outline.batches(["x"] * 130)] == [60, 60, 10]
    # a text over the limit by itself is a batch of its own
    big = "-- ℝ\n" * 700000
    assert outline.batches(["a", big, "b"]) == [[0], [1], [2]]


def test_the_texts_are_read_after_the_toolkit_s_newest_whole_file_not_every_copy():
    def tk(file, names, reply="r1", lean=None):
        return {"type": "toolkit", "claimId": "c", "statementId": "s", "file": file, "replyId": reply,
                "entries": [{"name": n, "lean": (lean or {}).get(n, f"def {n} := 1")} for n in names]}
    grown = [tk("v1", ["a"]), tk("v2", ["a", "b"]), tk("v3", ["a", "b", "c"])]
    assert driver.toolkit_files(grown, "c", "s") == ["v1", "v2", "v3"]       # the assembly still takes every file
    assert driver.toolkit_preludes(grown, "c", "s") == ["v3"]
    # an entry a later file dropped, or wrote otherwise, keeps the file that has it
    assert driver.toolkit_preludes([tk("v1", ["a", "x"]), tk("v2", ["a", "b"])], "c", "s") == ["v1", "v2"]
    assert driver.toolkit_preludes([tk("v1", ["a"]), tk("v2", ["a"], lean={"a": "def a := 2"})], "c", "s") == ["v1", "v2"]
    # an event that records no entries is kept; another plan's toolkit is not taken
    bare = {"type": "toolkit", "claimId": "c", "statementId": "s", "file": "old", "replyId": "r1"}
    assert driver.toolkit_preludes([bare, *grown], "c", "s") == ["old", "v3"]
    assert driver.toolkit_preludes([*grown, tk("w1", ["z"], reply="r2")], "c", "s", "r1") == ["v3"]


class Refusing:
    """A kernel that refuses every request as too large, as the client reports it."""
    def __init__(self):
        self.sizes = []

    async def compile(self, source, names=(), **kw):
        self.sizes.append(len(json.dumps(source)))
        return {"ok": False, "messages": [{"severity": "error", "line": 0, "col": 0, "text": "kernel service: too large"}],
                "axioms": {}, "seconds": 0, "infra": "service", "status": 413}


def test_a_refused_request_is_said_and_no_text_is_marked_unreadable(monkeypatch):
    monkeypatch.setattr(well_formed, "UNREAD", {})
    monkeypatch.setattr(well_formed, "_loaded", True)
    monkeypatch.setattr(lean_read, "CACHE", {})                  # nothing recorded: the kernel is asked
    monkeypatch.setattr(lean_read, "_batch", REAL_BATCH)
    items = [well_formed.item(f"namespace Page\ntheorem claim_{i} : True := trivial\nend Page\n", f"claim_{i}", preludes=[KIT])
             for i in range(70)]
    said, k = [], Refusing()
    assert asyncio.run(well_formed.read_parts(k, items, log=said.append)) == 0
    assert well_formed.UNREAD == {}                              # read again at the next assembly
    assert k.sizes and all(s <= outline.BATCH_BYTES for s in k.sizes)
    assert sum("the kernel did not read" in s and "413" in s and "read again next time" in s for s in said) == 1


def test_the_client_marks_a_compile_the_kernel_refused_as_the_service_s(monkeypatch):
    c = kernel_client.KernelClient("http://kernel.invalid", headers={})

    async def post(path, body):
        return 413, {"error": "Maximum request body size 4194304 exceeded."}
    monkeypatch.setattr(c, "_post", post)
    monkeypatch.setattr(kernel_client, "fault", lambda *a, **kw: None)
    got = asyncio.run(c.compile("x", []))
    assert got["infra"] == "service" and got["status"] == 413 and not got["ok"]


def test_a_compile_may_ask_for_more_than_the_default_up_to_the_ceiling():
    k = service.Kernel.__new__(service.Kernel)
    k.timeout, k.max_timeout = 300.0, 7200.0
    assert k.clock(None) is None
    assert k.clock(1) == 5.0 and k.clock(120) == 120.0
    assert k.clock(6418.64) == 6418.64                           # a 640 000-character assembled proof, cut at 300 s before
    assert k.clock(10 ** 6) == 7200.0


def test_a_precheck_the_kernel_s_ceiling_cut_says_so():
    class K:
        async def compile(self, source, names=(), timeout_s=None, **kw):
            self.asked = timeout_s
            return {"messages": [{"severity": "error", "line": 0, "col": 0, "text": "timeout after 300 s"}],
                    "inspect": None, "axioms": {}, "seconds": 301.0, "wall_s": 300.0}
    k = K()
    whole = "x" * 641864
    got = asyncio.run(well_formed.certify_put_together(k, {"theorem": "c", "name": "C", "lean": ""}, whole))
    assert k.asked > 6000
    msg = got["failure"]["message"]
    assert got["failure"]["kind"] == "runtime" and "at most 300 s" in msg and "max_timeout_s" in msg


def test_the_driver_reads_an_event_larger_than_aiohttp_s_default(monkeypatch):
    """The accepted certificate of a plan of a hundred steps was 4.9 MB with its parts; the driver's socket read
    4 MiB at most, closed, and the driver ended before the Critic's breakdown."""
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from agents.bus import PageBus

    big = {"type": "certificate", "id": "ce-1", "seq": 2, "parts": ["ℝ" * 1000] * 5000}

    async def ws(request):
        sock = web.WebSocketResponse()
        await sock.prepare(request)
        await sock.send_json({"type": "hello", "seq": 1})
        await sock.send_json(big)
        await sock.receive()
        return sock

    async def run():
        app = web.Application()
        app.router.add_get("/ws", ws)
        async with TestServer(app) as srv:
            monkeypatch.setattr("server.bearer.agents_headers", lambda: {})
            async with PageBus(str(srv.make_url("/")), "b", "p") as bus:
                got = await bus.wait_for(lambda m: m.get("id") == "ce-1", 10)
                return got, bus.closed
    got, closed = asyncio.run(run())
    assert len(json.dumps(big)) > 4 * 2**20 and got["id"] == "ce-1" and closed is None
