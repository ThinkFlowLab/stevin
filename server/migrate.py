"""The format of a page's log, and the migration of older logs to this release's format (R-240 to R-244).

Every log names its format in its first line, `{"type": "format", "id": "format", "version": n}`; a log without that
line is format 0. While the workspace runs, a log only grows (R-34); a migration rewrites it offline, when no server
holds it (`./stevinctl start` migrates before it starts the server, `./stevinctl records migrate` by hand).

A step takes the events of one format to the next. It makes explicit what a reader of the older format had to infer,
so that the fold of this release reads one shape. A migrated log is accepted only when every event is valid, the events
are the original's but those a step's rule drops (`DROPS`: a step that retires records no code reads, R-243), and they
differ from the original only in the fields the steps declare (`CHANGES`), and, for a format the fold still reads
(`FOLD_READS`), the page folds to the same state on every branch; otherwise the log is left as it was and the page is
named. A step is tested by recorded pages in its older format and the state each folds to after it.
The original is kept under `<pages>/.formats/<run>/`, and `restore` puts the last run's originals back.

A release keeps the steps of the last two releases (`WINDOW`); a log older than the oldest step is refused, naming the
release that still migrates it, so that a person migrates through the releases in turn.

    python -m server.migrate status|migrate|restore [--root DIR] [--dry-run] [--port N]
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "server" / "pages"
CURRENT = 3
FORMATS_DIR = ".formats"
NOT_PAGES = {"lessons.jsonl"}           # the installation's own logs beside the pages, not pages


def header(version: int = CURRENT) -> dict:
    return {"type": "format", "id": "format", "version": version}


def is_header(ev: object) -> bool:
    return isinstance(ev, dict) and ev.get("type") == "format" and ev.get("id") == "format"


class FormatError(Exception):
    """A log in a format this release does not open."""


def version_of_text(first_line: str) -> int:
    """The format a log's first line names; 0 when it names none."""
    try:
        ev = json.loads(first_line)
    except (json.JSONDecodeError, ValueError):
        return 0
    return int(ev["version"]) if is_header(ev) and isinstance(ev.get("version"), int) else 0


def version_of(path: Path) -> int | None:
    """The format of a log on disk; None for an empty or missing one."""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.strip():
                    return version_of_text(line.strip())
    except FileNotFoundError:
        return None
    return None


def read_log(path: Path) -> tuple[int, list[dict], list[int]]:
    """(format, events without the format line, the numbers of lines that are not JSON)."""
    version, events, bad = 0, [], []
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                bad.append(n)
                continue
            if is_header(ev) and not events:
                version = int(ev.get("version") or 0)
                continue
            events.append(ev)
    return version, events, bad


# --- the steps ----------------------------------------------------------------------------------------------------

def _step_0_to_1(events: list[dict]) -> list[dict]:
    """Format 0 to 1: what an older event left implicit is written into it.

    - a `cancel` that names no job lists the events its job wrote (`withdraws`): those of its lane's types on its row,
      written between the job's start (`since`) and the cancel, not by the server; the fold still keeps a signed
      statement, as it does for a job's own work;
    - a recognition that names no lasso names the latest earlier lasso over the same strokes;
    - a reply's step without a kind is a claim, and the label `recalled` is `remembered`;
    - a lasso's timing names `lassoToRecognitionMs`, not `lassoToCardMs`.
    """
    from server.marks import reply_lane
    from server.store import CANCELS
    out = [copy.deepcopy(e) for e in events]
    lassos: list[tuple[int, str, frozenset]] = []
    for ev in out:
        t = ev.get("type")
        if t == "lasso":
            lassos.append((int(ev.get("seq") or 0), ev.get("id"), frozenset(ev.get("strokeIds") or [])))
        elif t == "recognition" and not ev.get("lassoId"):
            ids = frozenset(ev.get("strokeIds") or [])
            same = [lid for seq, lid, s in lassos if s == ids and seq <= int(ev.get("seq") or 0)]
            if same:
                ev["lassoId"] = same[-1]
        elif t == "reply":
            for s in ev.get("steps") or []:
                if isinstance(s, dict):
                    if not s.get("kind"):
                        s["kind"] = "claim"
                    if s.get("label") == "recalled":
                        s["label"] = "remembered"
        elif t == "timing" and "lassoToCardMs" in ev and "lassoToRecognitionMs" not in ev:
            ev["lassoToRecognitionMs"] = ev.pop("lassoToCardMs")
    for ev in out:
        if ev.get("type") != "cancel" or ev.get("job") or "withdraws" in ev:
            continue
        kinds, since = CANCELS.get(ev.get("lane"), ()), ev.get("since")
        took = []
        if kinds and isinstance(since, int):
            for e in out:
                if e.get("type") not in kinds or not e.get("id") or e.get("author") == "server":
                    continue
                if e.get("type") == "reply" and reply_lane(e) != ev.get("lane"):
                    continue
                if e.get("claimId") == ev.get("claimId") and since <= int(e.get("t0") or 0) <= int(ev.get("t0") or 0):
                    took.append(e["id"])
        ev["withdraws"] = took
    return out


def _step_1_to_2(events: list[dict]) -> list[dict]:
    """Format 1 to 2: what the fold and the client mended in records written before a field existed is written into them.

    - a recognition that names no lasso names the latest earlier lasso over the same strokes (the server now names it
      when it writes one);
    - an open node's failure carries its class, and a failure told only in the node's `why` ("the model did not answer…")
      is its `fault`, of class `service`;
    - the citation of a row the server wrote from a Literature tap (`fromCitationId`) carries the Critic's reading of the
      passage it was found from when it has none of its own;
    - a row offers no retired verb (`right`, `wrong reading`, `more`).
    """
    from server.store import ROW_SENSE_READ
    out = [copy.deepcopy(e) for e in events]
    lassos: list[tuple[int, str, frozenset]] = []
    citations = {e.get("id"): e for e in out if e.get("type") == "citation"}
    for ev in out:
        t = ev.get("type")
        if t == "lasso":
            lassos.append((int(ev.get("seq") or 0), ev.get("id"), frozenset(ev.get("strokeIds") or [])))
        elif t == "recognition" and not ev.get("lassoId"):
            ids = frozenset(ev.get("strokeIds") or [])
            same = [lid for seq, lid, s in lassos if s == ids and seq <= int(ev.get("seq") or 0)]
            if same:
                ev["lassoId"] = same[-1]
        elif t == "subgoal" and ev.get("state") == "open":
            f, why = ev.get("fault"), str(ev.get("why") or "")
            if isinstance(f, dict) and f.get("text") and not f.get("cls"):
                ev["fault"] = {"cls": "service" if why.startswith(OLD_SERVICE) else "workspace", **f}
            elif not (isinstance(f, dict) and f.get("text")) and why.startswith(OLD_SERVICE):
                ev["fault"] = {"cls": "service", "text": why}
        elif t == "citation":
            s = ev.get("sense") or {}
            if ev.get("fromCitationId") and not (s.get("second") or s.get("why")):
                o = (citations.get(ev["fromCitationId"]) or {}).get("sense") or {}
                if o.get("second") or o.get("why"):
                    ev["sense"] = {**o, "read": ROW_SENSE_READ}
        elif t == "claim":
            if any(v in RETIRED_VERBS for v in ev.get("buttons") or []):
                ev["buttons"] = [v for v in ev["buttons"] if v not in RETIRED_VERBS]
    return out


def _outside(lean: object) -> bool:
    """Whether a statement's Lean was signed outside `namespace Page` (code's own format, R-235)."""
    return isinstance(lean, str) and bool(lean.strip()) and not any(l.strip() == "namespace Page" for l in lean.splitlines())


# the event types of a row's formalisation and proof (the Formaliser's and the exercise's lanes, `store.CANCELS`, and
# what rests on a statement)
FORMAL_TYPES = ("statement", "signature", "certificate", "negation", "breakdown", "search", "subgoal", "lemmas", "toolkit",
                "check", "gap", "agreement", "forecast")
FORMAL_LANES = ("formal", "exercise")
OUTPUT_LEAN = ("prover turn", "lean.", "source")                # an agent's kept file that holds Lean


def _formal_verbs() -> set[str]:
    from server.marks import FORMAL_VERBS, PLAN_VERBS
    return set(FORMAL_VERBS) | set(PLAN_VERBS) | {"attack", "verify", "check", "stuck"}


class MixedPage(FormatError):
    """A page with statements signed both outside and inside `namespace Page`: no rule drops part of its work."""


def dropped_2(events: list[dict]) -> set[str]:
    """The ids of the events format 3 drops from a page whose statements were all signed outside `namespace Page`:
    its formalisations and proofs (every event of the formal and exercise lanes, what rests on a statement, the jobs
    that wrote them and the rows a formal plan wrote), the ink and everything else kept. Nothing on any other page."""
    from server.marks import reply_lane
    sts = [e for e in events if e.get("type") == "statement" and e.get("lean")]
    old = [e for e in sts if _outside(e["lean"])]
    if not old:
        return set()
    if len(old) != len(sts):
        raise MixedPage(f"{len(old)} statements signed outside `namespace Page` and {len(sts) - len(old)} inside it")
    verbs = _formal_verbs()
    drop: set[str] = set()
    for e in events:
        t = e.get("type")
        if (t in FORMAL_TYPES
                or (t == "reply" and reply_lane(e) in FORMAL_LANES)
                or (t in ("request", "told") and e.get("verb") in verbs)
                or (t in ("progress", "cancel") and e.get("lane") in FORMAL_LANES)
                or (t == "output" and str(e.get("tool") or "").startswith(OUTPUT_LEAN))):
            if e.get("id"):
                drop.add(e["id"])
    # the rows a dropped formal plan wrote (helper rows; no ink of their own)
    for e in events:
        if e.get("type") == "claim" and e.get("replyId") in drop and not e.get("strokeIds") and e.get("id"):
            drop.add(e["id"])
    return drop


def _step_2_to_3(events: list[dict]) -> list[dict]:
    """Format 2 to 3: a page whose statements were all signed outside `namespace Page` loses its formalisations and
    proofs, which no code reads any more (`dropped_2`); its ink, rows, readings, answers and the rest stay, and its rows
    may be formalised again, inside the namespace. A page with both kinds is refused (`MixedPage`). Every other page is
    unchanged."""
    drop = dropped_2(events)
    return [copy.deepcopy(e) for e in events if e.get("id") not in drop] if drop else [copy.deepcopy(e) for e in events]


OLD_SERVICE = "the model did not answer"            # how a node told a failure of a service before its fault had a class
RETIRED_VERBS = ("right", "wrong reading", "more")


# The steps a release keeps, by the format they start from; the window is the last two releases' (WINDOW). A step that
# leaves the window is removed here and named in DROPPED with the last release that has it.
STEPS = {0: _step_0_to_1, 1: _step_1_to_2, 2: _step_2_to_3}
DROPPED: dict[int, str] = {}
WINDOW = 2
# What each step may change: by event type, the fields it writes. A migrated log differs from the original there alone.
CHANGES = {0: {"cancel": {"withdraws"}, "recognition": {"lassoId"}, "reply": {"steps"},
               "timing": {"lassoToCardMs", "lassoToRecognitionMs"}},
           1: {"recognition": {"lassoId"}, "subgoal": {"fault"}, "citation": {"sense"}, "claim": {"buttons"}}, 2: {}}
# What each step may drop: the ids of the events it leaves out of a log (by the events of the format it starts from).
DROPS = {2: dropped_2}
# The older formats this release's fold still reads: a page of one is also folded before and after its migration. The
# fold reads formats 0 and 1 no longer, so their pages are checked by their events, and the steps by their recorded
# fixtures (tests/fixtures/formats/expected.json), whose states were recorded while the fold read both formats.
FOLD_READS: set[int] = set()


def upgrade(events: list[dict], version: int, to: int = CURRENT) -> list[dict]:
    """The events of a log of `version`, in this release's format (or in format `to`: a step's own fixture)."""
    if version > CURRENT:
        raise FormatError(f"format {version} is newer than this release's ({CURRENT}): run a newer release")
    if version < min(STEPS, default=CURRENT):
        last = DROPPED.get(version, "an older release")
        raise FormatError(f"format {version} is older than this release migrates: migrate it with {last} first")
    for v in range(version, to):
        events = STEPS[v](events)
    return events


# --- the check ----------------------------------------------------------------------------------------------------

def states(events: list[dict]) -> str:
    """The page as the fold shows it, on every branch, as one canonical string."""
    from server import history
    from server.store import fold
    branches = sorted({e["branch"] for e in events if isinstance(e.get("branch"), str)} | {history.MAIN})
    return json.dumps({b: fold(history.visible(events, b), branch=b) for b in branches}, sort_keys=True, default=str)


def check(old: list[dict], new: list[dict], version: int = 0, to: int = CURRENT) -> str | None:
    """Why the migrated events may not replace the old ones of `version`, or None: every event valid, the same events in
    the same order, changed only where the steps say, and, for a format the fold still reads, the same state."""
    from server.store import validate
    for e in new:
        why = validate({k: v for k, v in e.items() if k not in ("seq", "ts")})
        if why:
            return f"event {e.get('id')} ({e.get('type')}): {why}"
    gone: set[str] = set()
    events = old
    for v in range(version, to):                       # what the steps may leave out, each on the events it starts from
        if v in DROPS:
            gone |= DROPS[v](events)
        events = STEPS[v](events)
    old = [e for e in old if e.get("id") not in gone]
    if [(e.get("id"), e.get("type")) for e in old] != [(e.get("id"), e.get("type")) for e in new]:
        return "the migration would add, drop or reorder events beyond what its steps drop"
    may: dict[str, set] = {}
    for v in range(version, to):
        for t, fields in CHANGES.get(v, {}).items():
            may.setdefault(t, set()).update(fields)
    for a, b in zip(old, new):
        changed = {k for k in set(a) | set(b) if a.get(k) != b.get(k) or (k in a) != (k in b)}
        if changed - may.get(a.get("type"), set()):
            return f"event {a.get('id')} ({a.get('type')}): {', '.join(sorted(changed - may.get(a.get('type'), set())))} changed"
    if version in FOLD_READS and states(old) != states(new):
        return "the page would fold to another state"
    return None


# --- the logs -----------------------------------------------------------------------------------------------------

def page_logs(root: Path) -> list[Path]:
    """Every page's log under the pages directory, deleted and archived pages included, the kept originals not, nor
    the files of a page's sources: a fetched repository's `.jsonl` is its own, never a page (R-289)."""
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("*.jsonl")
                  if FORMATS_DIR not in (parts := p.relative_to(root).parts) and p.name not in NOT_PAGES and len(parts) >= 2
                  and not any(x.endswith(".sources") for x in parts[:-1]))


def outdated(root: Path) -> list[Path]:
    return [p for p in page_logs(root) if version_of(p) not in (None, CURRENT)]


def write_log(path: Path, events: list[dict], version: int = CURRENT) -> None:
    tmp = path.with_name(path.name + ".migrating")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(json.dumps(header(version), ensure_ascii=False) + "\n")
        for e in events:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def migrate(root: Path, *, dry: bool = False, say=print) -> int:
    """Migrate every outdated log under `root`; the number of pages refused."""
    todo = outdated(root)
    if not todo:
        say(f"records: every page is in format {CURRENT}")
        return 0
    run = root / FORMATS_DIR / time.strftime("%Y%m%d-%H%M%S")
    refused = 0
    for path in todo:
        rel = path.relative_to(root)
        version, events, bad = read_log(path)
        try:
            new = upgrade(events, version)
        except FormatError as e:
            say(f"  {rel}: refused: {e}")
            refused += 1
            continue
        why = check(events, new, version)
        if why:
            say(f"  {rel}: refused, left as it was: {why}")
            refused += 1
            continue
        note = f"; {len(bad)} unreadable line(s) left out (line {', '.join(map(str, bad[:5]))})" if bad else ""
        if dry:
            say(f"  {rel}: format {version} -> {CURRENT}, {len(events)} events, would migrate{note}")
            continue
        keep = run / rel
        keep.parent.mkdir(parents=True, exist_ok=True)
        os.link(path, keep) if hasattr(os, "link") else keep.write_bytes(path.read_bytes())
        write_log(path, new)
        say(f"  {rel}: format {version} -> {CURRENT}, {len(events)} events{note}")
    done = len(todo) - refused
    last = root / FORMATS_DIR / "LAST"
    if not dry:                             # the run restore takes back: this one, or none when nothing was rewritten
        if done:
            last.write_text(run.name + "\n")
        else:
            last.unlink(missing_ok=True)
    kept = sum(f.stat().st_size for f in run.rglob("*.jsonl")) if done and not dry else 0
    say(f"records: {done} of {len(todo)} pages {'would be ' if dry else ''}migrated to format {CURRENT}"
        + (f"; the originals ({kept / 2**20:.0f} MB) in {run.relative_to(root.parent)}" if done and not dry else "")
        + (f"; {refused} refused" if refused else ""))
    return refused


def restore(root: Path, *, say=print) -> int:
    """Put the originals of the last migration back, once; an earlier release's run is never taken back by this."""
    last = root / FORMATS_DIR / "LAST"
    run = root / FORMATS_DIR / last.read_text().strip() if last.is_file() else None
    if run is None or not run.is_dir():
        say("records: no migration to take back")
        return 1
    n = 0
    for keep in sorted(run.rglob("*.jsonl")):
        dest = root / keep.relative_to(run)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(keep, dest)
        n += 1
    for d in sorted((p for p in run.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)) + [run]:
        try:
            d.rmdir()
        except OSError:
            pass
    last.unlink()
    say(f"records: {n} page(s) back as they were before {run.name}")
    return 0


def server_listening(port: int | None) -> bool:
    if not port:
        return False
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("what", choices=["status", "migrate", "restore"])
    ap.add_argument("--root", type=Path, default=PAGES)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--port", type=int, help="the server's port: nothing is rewritten while it answers")
    a = ap.parse_args(argv)
    if a.what == "status":
        logs = page_logs(a.root)
        by: dict = {}
        for p in logs:
            by.setdefault(version_of(p), []).append(p)
        for v, ps in sorted(by.items(), key=lambda kv: (kv[0] is None, kv[0] or 0)):
            print(f"format {v if v is not None else '(empty)'}: {len(ps)} page(s)")
        old = outdated(a.root)
        print(f"records: {len(old)} page(s) to migrate (this release's format is {CURRENT})" if old else
              f"records: every page is in format {CURRENT}")
        return 1 if old else 0
    if a.what in ("migrate", "restore") and not a.dry_run and server_listening(a.port):
        print(f"records: the server answers on {a.port}; stop it first (./stevinctl stop)")
        return 1
    if a.what == "restore":
        return restore(a.root)
    return 1 if migrate(a.root, dry=a.dry_run) else 0


if __name__ == "__main__":
    sys.exit(main())
