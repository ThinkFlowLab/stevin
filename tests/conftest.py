"""Shared by every test: nothing may depend on what happens to be indexed on this machine."""

import os

import pytest

from tests import watchdog


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item, nextitem):
    """A test of a suite without a marker that does not end is interrupted and named (tests/watchdog.py)."""
    if any(item.get_closest_marker(m) for m in watchdog.UNTIMED) or not hasattr(watchdog.signal, "SIGALRM"):
        return (yield)
    capture = item.config.pluginmanager.getplugin("capturemanager")
    watchdog.arm(item.nodeid, say=lambda text: capture and capture.suspend_global_capture(in_=True))
    try:
        return (yield)
    finally:
        watchdog.disarm()


def pytest_addoption(parser):
    parser.addoption("--repeat", type=int, default=1, metavar="N",
                     help="run each selected test N times, so that a test that passes or fails by chance shows it "
                          "(tests/README.md, Tests that pass on any machine)")


def pytest_generate_tests(metafunc):
    """`--repeat N`: each test N times, as `[r0]` to `[rN-1]`, which pytest-xdist spreads over its workers like any
    other tests."""
    n = metafunc.config.getoption("repeat")
    if n > 1:
        metafunc.fixturenames.append("repeat_run")
        metafunc.parametrize("repeat_run", range(n), indirect=True, ids=lambda i: f"r{i}")


@pytest.fixture
def repeat_run(request):
    return request.param


def pytest_collection_modifyitems(config, items):
    """`STEVIN_PART=k/n` (scripts/check.sh --part) keeps the k-th of every n tests in collection order, so that n jobs
    run a suite between them, each test in exactly one. The tests are dealt out one by one, not file by file, so a file
    with many slow tests is shared too; but a browser check's cases stay together, since its first case runs the whole
    check page in Chrome for all of them (tests/browser_check.py) and every part that held one would run it again."""
    part = os.environ.get("STEVIN_PART")
    if not part:
        return
    k, n = (int(x) for x in part.split("/"))

    def unit(t):
        return t.nodeid.split("[")[0] if t.get_closest_marker("browser") else t.nodeid
    order: dict[str, int] = {}
    for t in items:
        order.setdefault(unit(t), len(order))
    config.hook.pytest_deselected(items=[t for t in items if order[unit(t)] % n != k - 1])
    items[:] = [t for t in items if order[unit(t)] % n == k - 1]


@pytest.fixture(autouse=True)
def no_names_index_of_this_machine(tmp_path, monkeypatch):
    """The named-theorem index (corpus/names.sqlite) is built by hand and differs per laptop; a test that wants one builds its
    own from a fixture and points `corpus.names.DB` at it."""
    from corpus import names
    from kernel import mathlib_index
    monkeypatch.setattr(names, "DB", tmp_path / "no-names.sqlite")
    monkeypatch.setattr(mathlib_index, "DB", tmp_path / "no-mathlib.sqlite")        # likewise the Lemma retriever's index of the pinned Mathlib
    from search import client
    monkeypatch.setattr(client, "config", lambda name: {})                          # and no test reaches a real search service


@pytest.fixture(autouse=True)
def no_shelf_of_this_machine(tmp_path_factory, monkeypatch):
    """No test reads this installation's corpus/index (the Librarian's shelf) or its PDFs: a test that wants papers writes
    its own index files and points `corpus.index.INDEX` at them, as before."""
    from corpus import fetch, index
    empty = tmp_path_factory.mktemp("shelf")
    monkeypatch.setattr(index, "INDEX", empty / "index")
    monkeypatch.setattr(fetch, "INDEX", empty / "index")
    monkeypatch.setattr(fetch, "PAPERS", empty / "papers")
    monkeypatch.setattr(index, "_LOADED", {})
    monkeypatch.setattr(index, "_CORPUS", {})


@pytest.fixture(autouse=True)
def no_refresh_of_this_machines_rates(monkeypatch):
    """No test starts the forecast's refresh of this installation's rates (agents/forecast_refresh.py): a detached process
    that reads the installation's records and writes into the checkout, started by any forecast whose rates file is
    older than an hour, as a fresh checkout's is. A test of the start itself names its own files and reaches it."""
    from agents import forecast_refresh
    real = forecast_refresh.start_if_stale

    async def own_files_only(log=print, **paths):
        return await real(log, **paths) if paths else False
    monkeypatch.setattr(forecast_refresh, "start_if_stale", own_files_only)


@pytest.fixture(autouse=True)
def central_log_of_the_test(tmp_path, monkeypatch):
    """No test writes into logs/stevin.jsonl, the central log the page's warning sign opens (server/stevinlog.py)."""
    monkeypatch.setenv("STEVIN_LOG", str(tmp_path / "stevin.jsonl"))


@pytest.fixture(autouse=True)
def consent_of_the_test(tmp_path_factory, monkeypatch):
    """No test reads this installation's config/consent.toml (invariant 6, server/consent.py): every test runs with every
    component consented and every board open to a program (MCP), unless it writes a consent of its own."""
    p = tmp_path_factory.mktemp("consent") / "consent.toml"         # not in tmp_path: some tests list it
    p.write_text("[consent]\n" + "".join(f"{c} = true\n" for c in ("models", "speech", "mathlib_search", "literature", "web_research",
                                                                 "experiments", "kernel", "updates", "telemetry", "mcp"))
                 + "[mcp]\nall_boards = true\nnew_boards = true\n")
    monkeypatch.setenv("CONSENT_FILE", str(p))
    # nor the machine's zone lock (/etc/stevin-zone.toml): a test that wants one writes its own
    monkeypatch.setenv("STEVIN_ZONE", str(tmp_path_factory.mktemp("zone") / "none.toml"))


@pytest.fixture(autouse=True)
def spending_of_the_test(tmp_path_factory, monkeypatch):
    """No test reads or writes this installation's config/spending.toml."""
    monkeypatch.setenv("SPENDING_FILE", str(tmp_path_factory.mktemp("spending") / "spending.toml"))


@pytest.fixture(autouse=True)
def storage_of_the_test(tmp_path_factory, monkeypatch):
    """No test reads or writes this installation's config/storage.toml."""
    monkeypatch.setenv("STORAGE_FILE", str(tmp_path_factory.mktemp("storage") / "storage.toml"))


@pytest.fixture(autouse=True)
def formaliser_pipeline_of_the_test(tmp_path_factory, monkeypatch):
    """No test reads this installation's config/formaliser.toml (server/pipeline.py): every test runs the Formaliser, the
    pipeline whose replies the tests script, unless it writes a choice of its own: with Sage as the default, a test
    would run Sage against the Formaliser's canned replies and fail."""
    f = tmp_path_factory.mktemp("pipeline") / "formaliser.toml"
    f.write_text('pipeline = "standard"\n')
    monkeypatch.setenv("FORMALISER_FILE", str(f))


# The conversations whose prefix must stay stable for a provider's prompt cache.
CACHED_CONVERSATIONS = ("planner", "planner.toolkit", "planner.sheet", "formaliser.tree", "chair", "genius", "prover", "critic.attack")


def prefix_breaks(sent: list[dict]) -> list[str]:
    """Every call of a watched conversation, grouped by its session (the model's first two messages, as agents/llm.py
    derives it), extends what was sent before it: a continuation extends the call before it, a fork its parent. Siblings
    of a fork share their parent's messages and differ from each other only in the last message one of them sent, which a
    provider's cache still reads up to. A call that goes on past an earlier one but differs from it *before* that one's last
    message has rewritten what was already sent: a break of the cache, said with its tag and where it differs. A context
    trimmed shorter is not caught here."""
    from agents.llm import session_key

    def common(a, b):
        return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    seen: dict[str, list[list]] = {}
    breaks = []
    for c in sent:
        tag = c["tag"] or ""
        if not any(tag == w or tag.startswith(w + ".") for w in CACHED_CONVERSATIONS):
            continue
        msgs = c["messages"]
        earlier = seen.setdefault(session_key("fake", msgs), [])
        if earlier:
            e = max(earlier, key=lambda e: (common(e, msgs), len(e)))
            k = common(e, msgs)
            # a rewrite is a conversation that goes on past the earlier call with a message of it changed; a call shorter
            # than it is a fresh start with the same opening (the prover's restart in a fresh context; a new
            # plan's stating call), which reads what it shares and is not a break
            if k < len(e) - 1 and len(msgs) > len(e):
                breaks.append(f"{tag}: message {k} differs from an earlier call of its conversation ({len(e)} messages then, {len(msgs)} now)")
        earlier.append(msgs)
    return breaks


@pytest.fixture(autouse=True)
def conversations_keep_their_prefix():
    """No fake conversation of a watched tag rewrites what it sent before, or a provider's prompt cache misses."""
    from agents.llm import FakeLLM
    FakeLLM.made.clear()
    yield
    breaks = [b for f in FakeLLM.made for b in prefix_breaks(f.sent)]
    FakeLLM.made.clear()
    assert not breaks, "a conversation's prefix changed (a provider's cache is lost there):\n" + "\n".join(dict.fromkeys(breaks))




def running(proc, word: bytes = b"agents.driver"):
    """A process just started, once it runs its own program: until then a forked child has its parent's command line,
    which the server's test of a driver's pid reads (server/app.py). On a slow machine that takes a while."""
    for _ in range(500):
        try:
            if word in open(f"/proc/{proc.pid}/cmdline", "rb").read():
                return proc
        except OSError:
            break
        __import__("time").sleep(0.02)
    return proc


def as_driver(client) -> dict:
    """The headers of this test app's page driver: the drivers' token the app holds (server/origin.py)."""
    return {"Authorization": f"Bearer {client.app['agent_token']}"}


def as_program(client, name: str = "tester") -> dict:
    """The headers of a program that is a client of this test app (server/external.py): its token and its name."""
    return {"Authorization": f"Bearer {client.app['external_token']}", "X-Stevin-Client": name}


@pytest.fixture(autouse=True)
def drivers_token_of_the_test(tmp_path_factory, monkeypatch):
    """The page drivers' token (server/bearer.py) in a file of the test's own, shared by its app and its drivers."""
    from server import bearer
    monkeypatch.setattr(bearer, "AGENTS_TOKEN", tmp_path_factory.mktemp("run") / "agents.token")
    # and the token of a program that is a client (server/external.py), likewise
    monkeypatch.setattr(bearer, "EXTERNAL_TOKEN", tmp_path_factory.mktemp("run") / "external.token")


_RECORDED = None
OUTLINES = __import__("pathlib").Path(__file__).parent / "fixtures" / "outlines"


@pytest.fixture(autouse=True)
def parts_of_the_test(tmp_path, monkeypatch):
    """Every test starts with no Part read and none set aside (agents/leanfile.py, agents/well_formed.py), and keeps what
    it reads in a store of its own: never the checkout's logs/leanfile-cache.jsonl, nor what an earlier test read."""
    from agents import leanfile, well_formed
    monkeypatch.setattr(leanfile, "CACHE", {})
    monkeypatch.setattr(well_formed, "UNREAD", {})
    monkeypatch.setattr(well_formed, "_STORE", tmp_path / "leanfile-cache.jsonl")
    monkeypatch.setattr(well_formed, "_loaded", True)


@pytest.fixture(autouse=True)
def outlines_recorded_by_lean(request, tmp_path, monkeypatch):
    """What Lean's parser reads in a test's Lean text (agents/lean_read.py), without Lean: Lean's own answers, recorded
    once in tests/fixtures/outlines/recorded.jsonl. A text not recorded yet fails the test, and is written to
    missing.jsonl; `uv run python tests/record_outlines.py` asks this installation's kernel and records it. A slow test
    asks the real Lean; tests/test_lean_read.py tests the reading itself."""
    from agents import formaliser
    monkeypatch.setattr(formaliser, "_HASHES", {})          # what Lean said of a text, per test: each has its own kernel
    if request.module.__name__.endswith("test_lean_read"):
        monkeypatch.setattr("agents.lean_read._STORE", tmp_path / "outline-cache.jsonl")
        return
    recorded_outlines(monkeypatch, tmp_path, ask=bool(request.node.get_closest_marker("slow")))


def recorded_outlines(monkeypatch, tmp_path, ask: bool = False):
    """Lean's recorded outlines in place of Lean (the fixture above; a test that undoes its monkeypatches calls it
    again). `ask`: a slow test's text not recorded is read by the kernel the test gave, a real one or none."""
    global _RECORDED
    import json
    from agents import lean_read
    if _RECORDED is None:
        _RECORDED = {}
        for line in (OUTLINES / "recorded.jsonl").read_text().splitlines():
            d = json.loads(line)
            if d.get("version") == lean_read.VERSION:
                _RECORDED[d["sha"]] = d["outline"]
    monkeypatch.setattr(lean_read, "_STORE", tmp_path / "outline-cache.jsonl")
    monkeypatch.setattr(lean_read, "CACHE", dict(_RECORDED))
    monkeypatch.setattr(lean_read, "_loaded", True)

    real_batch = lean_read._batch

    async def batch(kernel, chunk):
        if ask:
            try:
                return await real_batch(kernel, chunk)
            except lean_read.Unread:
                pass
        with (OUTLINES / "missing.jsonl").open("a") as f:
            for text, pre in chunk:
                f.write(json.dumps({"text": text, "preludes": pre}, ensure_ascii=False) + "\n")
        raise lean_read.Unread(f"{len(chunk)} text(s) Lean has not read for the tests: "
                               "run `uv run python tests/record_outlines.py`")
    monkeypatch.setattr(lean_read, "_batch", batch)
    real_cached = lean_read.cached

    def cached(text, preludes=()):
        try:
            return real_cached(text, preludes)
        except lean_read.Unread:
            with (OUTLINES / "missing.jsonl").open("a") as f:
                f.write(json.dumps({"text": text, "preludes": list(preludes)}, ensure_ascii=False) + "\n")
            raise
    monkeypatch.setattr(lean_read, "cached", cached)


@pytest.fixture(autouse=True)
def providers_list_of_its_own(tmp_path_factory, monkeypatch):
    """Every test reads and writes a providers' list of its own (server/providers.py): a model client under test learns
    from its fake providers, and must neither read the checkout's list nor write into its config."""
    from server import providers
    monkeypatch.setattr(providers, "ROOT", tmp_path_factory.mktemp("providers"))
