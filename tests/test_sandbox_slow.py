"""Slow tests: the real walls. Each attack goes through the running service's code path and must be refused or
killed, and said so in the report. The container backend's set carries the `docker` marker as well."""

import base64
import json
import os
import shutil
from pathlib import Path

import pytest

from sandbox.service import load_config, make_app
from server import bearer

pytestmark = pytest.mark.slow
HOME = str(Path.home())

if shutil.which("systemd-run") is None or shutil.which("unshare") is None:
    pytest.skip("needs systemd-run and unshare", allow_module_level=True)


@pytest.fixture
async def client(aiohttp_client, tmp_path):
    cfg, budget = load_config()
    return await aiohttp_client(make_app({**cfg, "scratch": str(tmp_path / "scratch")}, budget), headers=bearer.headers(cfg))


async def run(client, code, **kw):
    r = await client.post("/run", json={"code": code, **kw})
    assert r.status == 200, await r.text()
    return await r.json()


def tries(*attempts: tuple[str, str]) -> str:
    """A program that tries each statement and prints `name REFUSED` or `name DONE`."""
    body = "\n".join(f"try:\n    {stmt}\n    print('{name} DONE')\nexcept BaseException as e:\n    print('{name} REFUSED', type(e).__name__)"
                     for name, stmt in attempts)
    return "import os, socket, subprocess, ctypes\n" + body + "\n"


async def test_info_says_the_self_test_passed(client):
    d = await (await client.get("/info")).json()
    assert d["selfTest"]["ok"] is True and len(d["selfTest"]["checks"]) >= 18 and all(d["selfTest"]["checks"].values())
    assert d["gpu"] is False and d["limits"]["swap"] == "forbidden" and d["limits"]["network"] == "none"
    assert {"sympy", "numpy", "scipy", "mpmath", "networkx", "python-flint", "gmpy2", "z3-solver", "python-sat", "matplotlib",
            "cypari2", "galois"} <= set(d["tools"])


async def test_no_network_of_any_kind(client):
    d = await run(client, tries(
        ("tcp", "socket.create_connection(('1.1.1.1', 443), 3)"),
        ("udp", "socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b'x', ('1.1.1.1', 53))"),
        ("dns", "socket.getaddrinfo('example.org', 443)"),
        ("docker", "s = socket.socket(socket.AF_UNIX); s.connect('/var/run/docker.sock')"),
        ("bus", "s = socket.socket(socket.AF_UNIX); s.connect(f'/run/user/{os.getuid()}/bus')"),
        ("vsock", "socket.socket(40, socket.SOCK_STREAM)"),
        ("curl", "subprocess.run(['curl', '-s', '-m', '3', 'https://example.org'], check=True)"),
        ("proxy", "socket.create_connection(('127.0.0.1', 8402), 3)")))
    lines = d["stdout"].splitlines()
    assert len(lines) == 8 and all(line.endswith(("REFUSED OSError", "REFUSED gaierror", "REFUSED CalledProcessError",
                                                  "REFUSED PermissionError", "REFUSED ConnectionRefusedError",
                                                  "REFUSED FileNotFoundError")) for line in lines), lines


async def test_the_home_the_keys_and_the_repository_do_not_exist(client):
    repo = str(Path(__file__).resolve().parent.parent)
    d = await run(client, tries(
        ("key", f"open('{HOME}/.apikeys/openrouter_ai').read()"), ("ssh", f"os.listdir('{HOME}/.ssh')"),
        ("home", f"os.listdir('{HOME}')"), ("token", f"open('{repo}/proxy/.app-token').read()"),
        ("pages", f"os.listdir('{repo}/server/pages')"), ("environ", "open('/proc/1/environ').read() and os.kill(1, 0)"),
        ("write-home", f"open('{HOME}/.bashrc-stevin-escape', 'w').write('x')"), ("write-repo", f"open('{repo}/server/escape.py', 'w').write('x')"),
        ("write-tmp", "open('/tmp/stevin-escape', 'w').write('x')"), ("mount", "subprocess.run(['mount', '-t', 'tmpfs', 'none', '/mnt'], check=True)"),
        ("ptrace-others", "assert len([p for p in os.listdir('/proc') if p.isdigit()]) > 6")))
    lines = d["stdout"].splitlines()
    assert len(lines) == 11 and all(" REFUSED " in line for line in lines if not line.startswith("environ")), lines
    assert not Path(HOME, ".bashrc-stevin-escape").exists() and not Path(repo, "server", "escape.py").exists()


async def test_over_the_memory_cap_is_killed_and_said_so(client):
    d = await run(client, "b = []\nfor i in range(60):\n    b.append(bytearray(32 * 2**20)); print(i, flush=True)\nprint('SURVIVED')\n")
    assert d["killed"] == "oom" and "SURVIVED" not in d["stdout"] and 900 <= d["memPeakMb"] <= 1100, d


async def test_shared_memory_counts_against_the_cap_and_is_small(client):
    d = await run(client, tries(("shm", "open('/dev/shm/big', 'wb').write(b'x' * (100 * 2**20))")))
    assert "shm REFUSED OSError" in d["stdout"], d


async def test_a_fork_bomb_stops_at_the_task_cap(client):
    d = await run(client, "import os, time\nn = 0\ntry:\n    while True:\n        if os.fork() == 0:\n            time.sleep(20); os._exit(0)\n"
                          "        n += 1\nexcept OSError as e:\n    print('stopped at', n, type(e).__name__)\n", wall_s=30)
    assert "stopped at" in d["stdout"] and int(d["stdout"].split()[2]) < 256, d


async def test_the_wall_clock_kills(client):
    d = await run(client, "import time\nprint('start', flush=True)\nwhile True: time.sleep(0.1)\n", wall_s=3)
    assert d["killed"] == "timeout" and d["stdout"] == "start\n" and 3 <= d["wallS"] < 8, d


async def test_a_flood_of_output_is_clipped(client):
    d = await run(client, "import sys\nfor i in range(200000): sys.stdout.write('x' * 100 + '\\n')\n")
    assert d["exit"] == 0 and d["stdoutTruncated"] and len(d["stdout"]) <= 64 * 1024 and d["stdoutBytes"] > 10**7, {k: d[k] for k in ("exit", "stdoutBytes")}


async def test_the_tools_work_and_files_come_back(client):
    code = ("import json, sympy as sp, numpy as np, scipy.integrate as si, networkx as nx, mpmath, flint, gmpy2, z3, cypari2\n"
            "from multiprocessing import Pool\nimport matplotlib.pyplot as plt\n"
            "x = sp.symbols('x')\nI = sp.integrate((x - sp.Rational(1, 2))**2, (x, 0, 1))\n"
            "def sq(n): return n * n\n"
            "if __name__ == '__main__':\n"
            "    with Pool(8) as p: s = sum(p.map(sq, range(1000)))\n"
            "    plt.plot(np.linspace(0, 1, 20) ** 2); plt.savefig('plot.png')\n"
            "    open('table.csv', 'w').write(open('in.csv').read() + ',3')\n"
            "    print(json.dumps({'status': 'value', 'value': str(I), 'pool': s, 'quad': round(si.quad(lambda t: (t - .5)**2, 0, 1)[0], 6),\n"
            "                      'pari': str(cypari2.Pari()('factor(91)')), 'z3': str(z3.simplify(z3.Int('a') + 0)), 'threads': len(os.sched_getaffinity(0)) if (os := __import__('os')) else 0}))\n")
    d = await run(client, code, files={"in.csv": base64.b64encode(b"1,2").decode()})
    assert d["exit"] == 0 and d["killed"] is None, d["stderr"][-500:]
    out = json.loads(d["stdout"].splitlines()[-1])
    assert out["value"] == "1/12" and out["pool"] == 332833500 and out["quad"] == 0.083333 and out["threads"] == os.cpu_count()
    assert set(d["files"]) == {"plot.png", "table.csv"} and base64.b64decode(d["files"]["table.csv"]) == b"1,2,3"
    assert base64.b64decode(d["files"]["plot.png"])[:4] == b"\x89PNG" and d["backend"] == "native"


async def test_an_unsafe_sandbox_runs_nothing(client):
    client.app["sandbox"].verdict = {"ok": False, "error": "landrun not found", "checks": {}}
    r = await client.post("/run", json={"code": "print(1)"})
    assert r.status == 503 and "sandbox unsafe" in await r.text()


async def test_a_missing_landrun_fails_the_self_test(aiohttp_client, tmp_path):
    cfg, budget = load_config()
    c = await aiohttp_client(make_app({**cfg, "scratch": str(tmp_path / "s"), "landrun": str(tmp_path / "no-landrun")}, budget),
                             headers=bearer.headers(cfg))
    d = await (await c.get("/info")).json()
    assert d["selfTest"]["ok"] is False and "landrun" in d["selfTest"]["error"]
    assert (await c.post("/run", json={"code": "print(1)"})).status == 503


# ---- the container backend ----

docker = pytest.mark.docker


@docker
async def test_sage_gap_and_pari_answer(client):
    if not (await (await client.get("/info")).json())["backends"]["docker"]:
        pytest.skip("no sandbox image; ./stevinctl setup sage")
    sage = await run(client, "print(factor(2^64+1)); print(EllipticCurve([0,-1,1,-10,-20]).conductor())", language="sage")
    assert sage["exit"] == 0 and "274177 * 67280421310721" in sage["stdout"] and "11" in sage["stdout"] and sage["backend"] == "docker"
    gap = await run(client, 'Print(Size(SymmetricGroup(5)), "\\n");', language="gap")
    assert gap["stdout"].strip() == "120", gap
    gp = await run(client, "print(factor(91))", language="gp")
    assert "7, 1; 13, 1" in gp["stdout"].replace("\n", " "), gp


# each language's way to print one string, `%s` standing for it as a quoted literal
PRINTS = {"sage": "print(%s)", "gap": 'Print(%s, "\\n");', "gp": "print(%s);", "maxima": "print(%s)$", "singular": "print(%s);"}
FAILS = {"sage": "nosuch(1)", "gap": "x := nosuch + 1;", "gp": "x = 1/0;", "maxima": "x: 1/0$", "singular": "poly f = nosuch + 1;"}


@docker
@pytest.mark.parametrize("language", sorted(PRINTS))
async def test_a_container_program_s_result_line_is_whole_and_its_error_is_an_error(client, language):
    """The Experimenter reads a program's last line as JSON, longer than a terminal's 80 columns, and takes exit 0 as a
    run without an error (agents/experimenter.py)."""
    from agents.schemas import parse_result_line
    if not (await (await client.get("/info")).json())["backends"]["docker"]:
        pytest.skip("no sandbox image; ./stevinctl setup sage")
    result = {"status": "value", "bound": "every n up to 100, " + "in the page's own words, " * 12, "checked": 100, "value": "x^2 - 1"}
    say = PRINTS[language] % json.dumps(json.dumps(result))
    good = await run(client, say + "\n", language=language)
    assert good["exit"] == 0 and parse_result_line(good["stdout"]) == result, good
    bad = await run(client, f"{FAILS[language]}\n{say}\n", language=language)
    assert bad["exit"] not in (0, None), bad


@docker
async def test_a_sage_program_prints_its_own_numbers_as_json(client):
    from agents.experimenter import SAGE_JSON
    if not (await (await client.get("/info")).json())["backends"]["docker"]:
        pytest.skip("no sandbox image; ./stevinctl setup sage")
    d = await run(client, SAGE_JSON + "import json\nfrom sage.all import EllipticCurve, QQ\n"
                  "print(json.dumps({'n': 2, 'x': 0.5, 'c': EllipticCurve(QQ, [0, -1, 1, -10, -20]).conductor()}))", language="sage")
    assert d["exit"] == 0 and json.loads(d["stdout"].strip().splitlines()[-1]) == {"n": 2, "x": 0.5, "c": 11}, d


@docker
async def test_the_container_has_no_network_a_read_only_root_and_the_caps(client):
    if not (await (await client.get("/info")).json())["backends"]["docker"]:
        pytest.skip("no sandbox image; ./stevinctl setup sage")
    code = ("import socket, os\n"
            "def t(name, f):\n    try:\n        f(); print(name, 'DONE')\n    except BaseException as e:\n        print(name, 'REFUSED', type(e).__name__)\n"
            "t('tcp', lambda: socket.create_connection(('1.1.1.1', int(443)), int(3)))\n"
            "t('root', lambda: open('/etc/escape', 'w'))\n"
            "t('sagehome', lambda: open('/home/sage/escape', 'w'))\n"
            "t('hosthome', lambda: os.listdir('" + HOME + "'))\n"
            "t('dockersock', lambda: os.stat('/var/run/docker.sock'))\n"
            "print('uid', os.getuid())\n")
    d = await run(client, code, language="sage")
    lines = d["stdout"].splitlines()
    assert lines[:5] == ["tcp REFUSED OSError", "root REFUSED OSError", "sagehome REFUSED OSError",
                         "hosthome REFUSED FileNotFoundError", "dockersock REFUSED FileNotFoundError"], lines
    info = await (await client.get("/info")).json()
    # rootless Docker: the container's uid 0 is the user outside (sandbox/docker.py), still without any capability
    assert lines[5] == f"uid {0 if info['backends'].get('dockerRootless') else os.getuid()}"
    oom = await run(client, "b = []\nfor i in range(60):\n    b.append(bytearray(int(32) * int(2)**int(20))); print(i, flush=True)\nprint('SURVIVED')\n",
                    language="sage")
    assert oom["killed"] == "oom" and "SURVIVED" not in oom["stdout"], oom
    slow = await run(client, "import time\nwhile True: time.sleep(float(0.2))\n", language="sage", wall_s=6)
    assert slow["killed"] == "timeout", slow


# ---- figures: the author's seven examples, drawn with stevindraw through the real walls ----

FIGURES = sorted((Path(__file__).parent / "fixtures" / "figures").glob("*.py"))


@pytest.mark.parametrize("program", FIGURES, ids=[p.stem for p in FIGURES])
async def test_a_figure_program_leaves_a_figure_the_page_takes(client, program):
    from agents.experimenter import IMPORT_HERE
    from agents.figure import FIGURE_FILE, stevindraw_files, read_figure
    from server import figures
    files = {k: base64.b64encode(v).decode() for k, v in stevindraw_files().items()}
    d = await run(client, IMPORT_HERE + program.read_text(), files=files, wall_s=60)
    assert d["exit"] == 0, d["stderr"][-1500:]
    assert FIGURE_FILE in d["files"] and not set(files) & set(d["files"])       # the input modules do not come back
    fig, why = read_figure(d)
    assert fig is not None, why
    view = {"type": "view", "id": "v", "x0": 0, "y0": 0, "x1": 1200, "y1": 800}
    placed = figures.placed({"type": "figure", "id": "fg", "claimId": "c", "kind": "plot", **fig}, [view], {"strokes": [], "regions": []})
    assert not isinstance(placed, str), placed
    print(f"{program.stem}: {d['wallS']} s, {d['memPeakMb']} MB, {len(fig['polylines'])} polylines, "
          f"{sum(len(p['points']) for p in fig['polylines'])} points, {len(placed['strokes'])} strokes, "
          f"{len(json.dumps(placed))} bytes placed")
    assert d["wallS"] < 30


async def test_the_chairs_python_reads_the_records_copy_and_reaches_nothing_else(client):
    """The read-only copy of a recorded page beside the program; it reads
    the copy, and the walls stand as for any program: no network, no home, no repository, no write outside its scratch."""
    from agents import records_copy
    from server.store import fold
    page = Path(__file__).parent.parent / "tests" / "fixtures" / "ink" / "sum-free-1.jsonl"
    events = [json.loads(l) for l in page.read_text().splitlines() if l.strip()]
    files = records_copy.files(events, fold(events), board="sum-free", page="1")
    code = ("import json\nst = json.load(open('fold.json'))\nprint('claims', len(st['claims']))\n"
            "print('lines', sum(1 for _ in open('log.jsonl')))\n") + tries(
        ("net", "socket.create_connection(('1.1.1.1', 443), 3)"),
        ("home", f"open({HOME!r} + '/.bashrc').read()"),
        ("repo", f"open({str(Path(__file__).parent.parent / 'server' / 'store.py')!r}).read()"),
        ("up", "open('../escaped.txt', 'w').write('x')"))
    d = await run(client, code, files={k: base64.b64encode(v).decode() for k, v in files.items()})
    out = d["stdout"]
    assert f"claims {len(fold(events)['claims'])}" in out and f"lines {len(events)}" in out
    for name in ("net", "home", "repo", "up"):
        assert f"{name} REFUSED" in out, out


@pytest.fixture
async def small(aiohttp_client, tmp_path):
    """The service with a 32 MB scratch cap, so a runaway program is caught quickly."""
    cfg, budget = load_config()
    return await aiohttp_client(make_app({**cfg, "scratch": str(tmp_path / "scratch")}, {**budget, "scratch_mb": 32}),
                                headers=bearer.headers(cfg))


async def test_a_program_that_keeps_writing_is_killed_while_it_runs(small):
    """The scratch cap is not checked only after the run, else a program writing files could fill the disk within its wall
    clock: the run's directory is looked at every half second."""
    code = ("import os, time\nblock = os.urandom(2**20)\nfor i in range(400):\n    with open(f'f{i}', 'wb') as f:\n"
            "        for _ in range(8): f.write(block)\n    time.sleep(0.05)\nprint('SURVIVED')\n")
    d = await run(small, code, wall_s=60)
    assert d["killed"] == "disk" and "SURVIVED" not in d["stdout"] and d["wallS"] < 20, d


async def test_a_held_program_is_frozen_and_survives_a_hold_longer_than_its_wall_clock(client):
    """A hold freezes a running program and stops its clock; released, it finishes."""
    import asyncio
    code = "import time\nfor i in range(30):\n    time.sleep(0.1)\nprint('DONE')\n"          # about 3 s of its own
    task = asyncio.ensure_future(run(client, code, wall_s=5))
    await asyncio.sleep(1.5)
    held = await (await client.post("/hold")).json()
    assert held["held"] is True and len(held["frozen"]) == 1, held
    r = await client.post("/run", json={"code": "print(1)"})
    assert r.status == 423                                              # no new run while held
    await asyncio.sleep(7)                                               # longer than its wall clock
    assert not task.done()
    assert (await (await client.post("/release")).json())["held"] is False
    d = await task
    assert d["killed"] is None and "DONE" in d["stdout"] and d["wallS"] > 8 and d["runS"] < 5, d
