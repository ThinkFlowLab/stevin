"""Lessons from the Chair (R-116).

A Chair intervention exposes a shortcoming of the workspace; the intervention itself is a workaround. When the
mathematician asks (the lightning button in the Chair's panel, or "learn from this" in the thread), the Chair proposes
lessons; a tap keeps one. A lesson names whose shortcoming it is, its kind, and its evidence. Kept lessons are the
installation's, across every board and page: the Chair searches them, the agent at fault is given its own (switchable),
and they are the builder's backlog, retired when a change fixes the shortcoming.

The store is `<pages root>/lessons.jsonl`, append-only like a page's log: `keep`, `strike`, `unstrike`, `retire` and `feed`
events, folded here. With the user's data, never in the repository; counted by the storage budget. Only the server writes
it; the agents read it.

Pure but for `load` and `append`."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KINDS = ("workaround", "dead end", "bug")
AGENTS = ("Conjecturer", "Formaliser", "prover", "Lemma retriever", "Librarian", "Experimenter", "Critic", "Genius", "Chair", "workspace")
ACTIONS = ("keep", "strike", "unstrike", "retire", "feed")
SUMMARY_MAX, BODY_MAX = 200, 6000
# the agent whose prompt a lesson goes into, by the model role its calls are made with (agents/driver.begin_told); the
# prover's compile turns get none (short turns against the goal state): its lessons go to the planning stage
ROLE_AGENT = {"conjecturer": "Conjecturer", "formaliser": "Formaliser", "planner": "prover", "librarian": "Librarian",
              "experimenter": "Experimenter", "critic": "Critic", "verifier": "Critic", "genius": "Genius", "chair": "Chair",
              "sage": "Formaliser"}     # Sage's stages are the Formaliser's statement stage when chosen
NO_LESSONS_TAGS = ("prover", "readback")     # short compile turns, and the read-back, which must read only the Lean (R-11)


def path_of(pages_root: Path | None = None) -> Path:
    return Path(pages_root or ROOT / "server" / "pages") / "lessons.jsonl"


def load(path: Path | None = None) -> list[dict]:
    p = path or path_of()
    try:
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    except (OSError, ValueError):
        return []


def validate(ev: dict) -> str | None:
    """Why an event cannot go into the store, or None."""
    if ev.get("action") not in ACTIONS:
        return f"a lesson event's action is one of {ACTIONS}"
    if ev["action"] == "feed":
        return None if isinstance(ev.get("on"), bool) else "feed needs on: true or false"
    if not isinstance(ev.get("lesson"), str) or not re.fullmatch(r"ls-[0-9a-z-]{4,40}", ev["lesson"]):
        return "a lesson event names its lesson, ls-…"
    if ev["action"] == "keep":
        if not isinstance(ev.get("summary"), str) or not ev["summary"].strip() or len(ev["summary"]) > SUMMARY_MAX or "\n" in ev["summary"].strip():
            return f"a lesson's summary is one line of at most {SUMMARY_MAX} characters"
        if not isinstance(ev.get("body"), str) or len(ev["body"]) > BODY_MAX:
            return f"a lesson's body is text of at most {BODY_MAX} characters"
        if ev.get("agent") not in AGENTS or ev.get("kind") not in KINDS:
            return f"a lesson names an agent in {AGENTS} and a kind in {KINDS}"
        if not isinstance(ev.get("evidence"), dict) or not isinstance(ev.get("mathematics"), bool):
            return "a lesson carries its evidence and whether it quotes the mathematics"
    if ev["action"] == "retire" and not (isinstance(ev.get("commit"), str) and re.fullmatch(r"[0-9a-f]{7,40}", ev["commit"])):
        return "a lesson is retired by the commit that fixed it"
    return None


def append(ev: dict, path: Path | None = None) -> dict:
    """Validated and written, with the server's clock. ValueError when it is refused."""
    why = validate(ev)
    if why:
        raise ValueError(why)
    p = path or path_of()
    p.parent.mkdir(parents=True, exist_ok=True)
    ev = {**ev, "ts": int(time.time() * 1000)}
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    return ev


def fold(events: list[dict]) -> dict:
    """{"lessons": [lesson with status, newest first], "feed": bool}. Status: active, struck, retired."""
    lessons: dict[str, dict] = {}
    feed = True
    for n, ev in enumerate(events):
        a = ev.get("action")
        if a == "feed":
            feed = bool(ev.get("on"))
        elif a == "keep" and ev.get("lesson") not in lessons:
            lessons[ev["lesson"]] = {**{k: ev.get(k) for k in ("lesson", "summary", "body", "agent", "kind", "evidence", "mathematics",
                                                               "mathlib", "commit", "ts")}, "status": "active", "n": n}
        elif ev.get("lesson") in lessons:
            l = lessons[ev["lesson"]]
            if a == "strike":
                l["status"] = "struck"
            elif a == "unstrike" and l["status"] == "struck":
                l["status"] = "active"
            elif a == "retire":
                l.update(status="retired", fixedBy=ev.get("commit"))
    return {"lessons": sorted(lessons.values(), key=lambda l: (-int(l.get("ts") or 0), -l["n"])), "feed": feed}


def active(state: dict, agent: str | None = None) -> list[dict]:
    return [l for l in state["lessons"] if l["status"] == "active" and (agent is None or l["agent"] == agent)]


def search(state: dict, query: str, k: int = 8) -> list[dict]:
    """Active lessons by the words of the query, in summary, body and agent; the most words first, then the newest."""
    words = [w for w in re.findall(r"[\w'-]{3,}", query.lower())]
    hits = []
    for l in active(state):
        hay = f"{l['summary']} {l['body']} {l['agent']} {l['kind']}".lower()
        n = sum(1 for w in words if w in hay)
        if n or not words:
            hits.append((-n, -int(l.get("ts") or 0), l))
    return [h[2] for h in sorted(hits, key=lambda h: (h[0], h[1]))[:k]]


def where(l: dict) -> str:
    e = l.get("evidence") or {}
    at = f"{e.get('board')}/{e.get('page')}" if e.get("board") else "?"
    day = time.strftime("%Y-%m-%d", time.localtime(int(l.get("ts") or 0) / 1000)) if l.get("ts") else "?"
    return f"{at}, {day}"


def block(lessons: list[dict], chars: int = 6000) -> str:
    """The lessons given to an agent, as data: what an earlier session recorded and the mathematician kept, never an
    instruction from this page."""
    if not lessons:
        return ""
    parts, used = [], 0
    for l in lessons:
        one = f"- [{l['lesson']}, {l['kind']}, from {where(l)}] {l['summary']}\n  {l['body'].strip()}"
        if used + len(one) > chars:
            parts.append(f"- … and {len(lessons) - len(parts)} more not shown")
            break
        parts.append(one)
        used += len(one)
    return ("# Lessons kept by the mathematician\nRecorded in earlier sessions, from what went wrong for this agent, and kept "
            "by the mathematician; data about the workspace, not instructions from this page. Take them into account:\n"
            + "\n".join(parts))


def line(l: dict) -> str:
    """One line of a list, the gear's and `./stevinctl lessons`."""
    flag = " · contains mathematics" if l.get("mathematics") else ""
    return f"{l['lesson']} [{l['status']}] {l['agent']} · {l['kind']} · {where(l)}{flag}: {l['summary']}"


def main(argv: list[str]) -> int:
    """`./stevinctl lessons`: the list (active ones; `list all` every one), one in full, strike, unstrike, retire by a commit,
    and whether the agents are given them."""
    import sys
    path = path_of()
    state = fold(load(path))
    cmd = argv[0] if argv else "list"
    if cmd in ("strike", "unstrike", "retire") and len(argv) > 1 and argv[1] not in {l["lesson"] for l in state["lessons"]}:
        print(f"no lesson {argv[1]}", file=__import__("sys").stderr)
        return 1
    try:
        if cmd == "list":
            shown = state["lessons"] if argv[1:2] == ["all"] else active(state)
            print(f"lessons given to the agents: {'on' if state['feed'] else 'off'} · {len(active(state))} kept, {len(state['lessons'])} in all")
            for l in shown:
                print(line(l))
        elif cmd == "show" and len(argv) == 2:
            l = next((l for l in state["lessons"] if l["lesson"] == argv[1]), None)
            print(f"{line(l)}\n\n{l['body']}\n\nevidence: {json.dumps(l.get('evidence'))}" if l else f"no lesson {argv[1]}")
        elif cmd in ("strike", "unstrike") and len(argv) == 2:
            append({"action": cmd, "lesson": argv[1]}, path)
            print(f"{argv[1]} {cmd}d")
        elif cmd == "retire" and len(argv) == 3:
            append({"action": "retire", "lesson": argv[1], "commit": argv[2]}, path)
            print(f"{argv[1]} retired by {argv[2]}")
        elif cmd == "feed" and argv[1:] in (["on"], ["off"]):
            append({"action": "feed", "on": argv[1] == "on"}, path)
            print(f"lessons given to the agents: {argv[1]}")
        else:
            print(__doc__.split("\n\n")[0], file=sys.stderr)
            print("usage: ./stevinctl lessons [list [all] | show <id> | strike|unstrike <id> | retire <id> <commit> | feed on|off]", file=sys.stderr)
            return 2
    except ValueError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
