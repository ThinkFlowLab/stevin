"""Consent to leave the mathematician's machines (invariant 6, doc/spec/7-platform/consent.md): one check-mark
per component for the whole installation, and the one rule that says where a component's call may go.

    COMPONENTS                    the ten check-marks, with what each sends in plain words
    load / save                   config/consent.toml (ignored by git; setup and the gear's panel write it), every change
                                  appended to logs/consent.jsonl with its time
    programs / available          the boards a program that is a client may reach (`mcp`, R-263): the component, the ticked
                                  boards, "All boards" and "New boards"; read at every request of a program's route
    candidates(cfg, component)    the endpoints a component may use, in the mathematician's order, each saying whether it is
                                  on a machine the mathematician controls (`controlled`, stated in the configuration, never
                                  inferred: the proxy listens on localhost and forwards to OpenRouter)
    resolve(...)                  the first candidate that is allowed and up, or Off with the reason in plain words

Pure apart from the two files. The server, the driver, the proxy and the gateway all decide with `resolve` or
`allowed`; nothing else decides where a call goes. A missing or unreadable consent file consents to nothing (fail
closed): what runs on the mathematician's own machines still runs.
"""

from __future__ import annotations

import json
import re
import time
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from server.filelock import held

ROOT = Path(__file__).resolve().parent.parent
CONSENT = ROOT / "config" / "consent.toml"
HOST = re.compile(r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")     # a paper domain: a host name, lowercase
LOG = ROOT / "logs" / "consent.jsonl"


def consent_path() -> Path:
    """config/consent.toml, or $CONSENT_FILE (the proxy reads the same variable; the tests point both at a file of
    their own)."""
    import os
    return Path(os.environ["CONSENT_FILE"]) if os.environ.get("CONSENT_FILE") else CONSENT

# The check-marks, in the panel's order: what leaves the machine when one is on (plain words, shown in the gear);
# `none`, what is said when nothing of it runs on a machine the mathematician controls and it is not allowed outside
# (`Off` with no reason); `plural`, a label said with "are".
COMPONENTS: dict[str, dict] = {
    "models": {"label": "AI models", "plural": True,
               "sends": "the page's text and the images of what you lasso, to the agents' models",
               "none": "No locally hosted AI models are available and no consent for external AI models was given."},
    "speech": {"label": "Speech", "sends": "your recordings, to be written out",
               "none": "No locally hosted speech recognition is available and no consent for external speech recognition "
                       "was given."},
    "mathlib_search": {"label": "Mathlib search", "sends": "the agents' search patterns, to Loogle and LeanSearch",
                       "none": "No locally hosted Mathlib search is available and no consent for an external Mathlib "
                               "search was given."},
    "literature": {"label": "Literature search",
                   "sends": "keywords and identifiers, to arXiv, zbMATH and Crossref; papers are fetched",
                   "none": "No locally hosted literature search is available and no consent for an external literature "
                           "search was given."},
    "web_research": {"label": "Web research",
                     "sends": "search words and questions, to OpenRouter's web search and to TheoremSearch, which keeps them; requests for "
                              "works out of copyright and for pages, to archive.org and the sites a search finds. It may carry your question",
                     "warning": "A bug in any agent can send your whole question to a search engine and to the sites it lists. "
                                "What has been sent cannot be taken back.",
                     "none": "No locally hosted web research is available and no consent for web research outside this computer was given."},
    "experiments": {"label": "Experiments", "plural": True, "sends": "the agents' programs and their inputs, to be run",
                    "none": "No locally hosted sandbox for experiments is available and no consent for running "
                            "experiments outside this computer was given."},
    "kernel": {"label": "Kernel checks", "plural": True, "sends": "signed statements and proofs, to be checked by Lean",
               "none": "No locally hosted Lean kernel is available and no consent for an external Lean kernel was given."},
    "updates": {"label": "Check for updates", "sends": "a request for the list of Stevin's releases, to GitHub, once a day; "
                                                   "nothing of yours"},
    "telemetry": {"label": "Telemetry", "sends": "numbers from the ledger only: seconds, tokens, cost, marks counted"},
    "mcp": {"label": "MCP", "sends": "the rows and records of the boards chosen below, to a program on this computer that holds the token "
                                     "(an MCP client, another system's agent), which may pass them on to a model service of its own"},
}


# A component's name in a file written before it had its present one. A zone's lock on the old name holds for the new one;
# a consent to it does not, since the component sends more than what was consented to (R-166).
RENAMED = {"web": "web_research"}


# A zone's lock: an installation in a network zone that nothing may leave has a file its accounts cannot write,
# /etc/stevin-zone.toml (root's, readable by all; $STEVIN_ZONE in the tests), naming the components that stay off
# whatever consent.toml, the gear or ./stevinctl say. Off means what it always meant: the component runs on the machines the
# mathematician controls (an endpoint with `controlled = true`), or not at all. Not inside /etc/stevin, which is root's alone:
# there the accounts could not see it, and the lock would not be in force.
ZONE_FILE = Path("/etc/stevin-zone.toml")


def zone_path() -> Path:
    import os
    return Path(os.environ["STEVIN_ZONE"]) if os.environ.get("STEVIN_ZONE") else ZONE_FILE


def zone(path: Path | None = None) -> dict:
    """The zone's lock: the machine's (/etc/stevin-zone.toml) whatever the environment says, and $STEVIN_ZONE's beside it
    (so that STEVIN_ZONE=/nonexistent cannot lift the lock). The tests point it at a file of their own, which only
    adds."""
    path = path or zone_path()
    own = _zone(path)
    if path == ZONE_FILE:
        return own
    sysz = _zone(ZONE_FILE)
    if not sysz:
        return own
    if not own:
        return sysz
    return {"name": sysz["name"], "locked": {**own["locked"], **sysz["locked"]}}


def _zone(path: Path) -> dict:
    """{"name": the zone's name, "locked": {component: the reason}}; {} only when the zone file is known not to be there.
    A zone file that cannot be read or parsed, or whose existence cannot be told (a directory this account may not
    search), locks every component (fail closed). Path.exists would say False for all three, and leave the lock
    unenforced."""
    import tomllib
    path = path or zone_path()
    try:
        path.stat()
    except FileNotFoundError:
        return {}
    except OSError:
        return {"name": "this network zone", "locked": {c: f"{path} could not be read, so nothing may leave" for c in COMPONENTS}}
    every = {"name": "this network zone", "locked": {c: f"{path} could not be read, so nothing may leave" for c in COMPONENTS}}
    try:
        with path.open("rb") as f:
            z = tomllib.load(f).get("zone")
        # anything but a [zone] with a non-empty list of known components locks them all (a string, a missing table or
        # an empty list must not lock nothing)
        if not isinstance(z, dict) or not isinstance(z.get("locked_off"), list) or not z["locked_off"] \
                or any(not isinstance(c, str) or RENAMED.get(c, c) not in COMPONENTS for c in z["locked_off"]):
            return every
        name = str(z.get("name") or "this network zone")
    except (OSError, ValueError, TypeError, AttributeError):
        return every
    return {"name": name, "locked": {RENAMED.get(c, c): f"nothing may leave {name}" for c in z["locked_off"]}}


def load(path: Path | None = None) -> dict[str, bool]:
    """The consent in force: True only where the file says `true`; a component it does not name is off, and a missing or
    unreadable file consents to nothing."""
    import tomllib
    path = path or consent_path()
    try:
        with path.open("rb") as f:
            raw = tomllib.load(f).get("consent") or {}
    except (OSError, ValueError):
        return {c: False for c in COMPONENTS}
    locked = zone().get("locked") or {}
    return {c: raw.get(c) is True and c not in locked for c in COMPONENTS}


def unnamed(path: Path | None = None) -> list[str]:
    """The components a consent file written before them does not name (MCP aside, which no tier names): none for a
    file that is missing or unreadable, which setup writes afresh."""
    import tomllib
    path = path or consent_path()
    try:
        with path.open("rb") as f:
            raw = tomllib.load(f).get("consent") or {}
    except (OSError, ValueError):
        return []
    return [c for c in COMPONENTS if c != "mcp" and c not in raw]


def ask_new(tier: int = 2, ask: Callable[[str], str] = input, interactive: bool | None = None) -> list[str]:
    """Setup over an installation whose consent predates a component (an update to a release that added one): each
    such component the tier turns on is shown with what it sends and asked, Enter being the yes (R-96); one the tier
    leaves off is written off, so that it is not asked again. Without a terminal nothing is written: nobody chose. The
    lines said."""
    import sys
    new = [c for c in unnamed() if c not in zone().get("locked", {})]
    if not new:
        return []
    if interactive is None:
        interactive = sys.stdin.isatty()
    if not interactive:
        return [f"consent: new in this version, not chosen yet (./stevinctl consent, or the gear): "
                f"{', '.join(COMPONENTS[c]['label'] for c in new)}"]
    said, choice = [], {}
    if "web_research" in new and not TIERS[tier].get("web_research"):
        said.append("consent: Web research is off until you tick it (the gear, Services, Outside this computer). It takes the "
                    "place of web search and downloads and may carry your question, so an earlier yes does not count for it")
    for c in new:
        meta = COMPONENTS[c]
        if not TIERS[tier].get(c):
            choice[c] = False
            continue
        print(f"New in this version: {meta['label']}. What it sends: {meta['sends']}.")
        yes = (ask(f"Turn {meta['label']} on (change it any time in the gear)? [Y/n] ").strip().lower() or "y") in ("y", "yes")
        choice[c] = yes
        said.append(f"consent: {meta['label']} {'on' if yes else 'off'}")
    save(choice, who="./stevinctl setup (new in this version)")
    return said


def paper_domains(path: Path | None = None) -> list[str]:
    """The hosts a paper may be fetched from by URL (R-123): each allowed once by the mathematician, on top of the
    literature consent; `[papers] domains` in the same file."""
    import tomllib
    path = path or consent_path()
    try:
        with path.open("rb") as f:
            raw = (tomllib.load(f).get("papers") or {}).get("domains") or []
    except (OSError, ValueError):
        raw = []
    return sorted({d for d in raw if isinstance(d, str) and HOST.match(d)})


# The boards a program that is a client may reach (R-263): none, unless the mathematician ticks them, ticks "All boards",
# or lets a program make a board ("New boards"), which is then ticked from its creation. A board's name as a program names
# it (server/external.NAME).
BOARD = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MCP_OFF = ("MCP is off in Stevin's settings: the mathematician turns it on in the gear's Services tab (the MCP check-mark), "
           "or with ./stevinctl mcp start")


def programs(path: Path | None = None) -> dict:
    """`[mcp]` of the consent file: the ticked boards, "All boards", "New boards"; nothing where the file says nothing,
    or cannot be read (fail closed). The component itself is `load()["mcp"]`."""
    import tomllib
    path = path or consent_path()
    try:
        with path.open("rb") as f:
            raw = tomllib.load(f).get("mcp") or {}
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    boards = raw.get("boards") if isinstance(raw.get("boards"), list) else []
    return {"boards": sorted({b for b in boards if isinstance(b, str) and BOARD.match(b)}),
            "allBoards": raw.get("all_boards") is True, "newBoards": raw.get("new_boards") is True}


def access(path: Path | None = None) -> dict:
    """What a program may reach now: {"on": the component, and the board selection}. Read again at every request, so that
    a change holds from the next one without a restart."""
    return {"on": load(path).get("mcp") is True, **programs(path)}


def available(acc: dict, board: str) -> bool:
    """Whether a program may reach this board: the component on, and the board ticked or "All boards"."""
    return bool(acc.get("on")) and (bool(acc.get("allBoards")) or board in (acc.get("boards") or ()))


def save(consent: dict[str, bool], *, path: Path | None = None, log: Path | None = None, who: str = "?",
         domains: list[str] | None = None, mcp: dict | None = None) -> dict[str, bool]:
    """Write the consent (atomically) and append the change to the log; returns what is now in force. The paper domains
    are kept as they are unless `domains` is given, the board selection unless `mcp` is: {"boards": [...]} replaces the
    ticked boards, {"tick": board} or {"untick": board} changes one, "allBoards" and "newBoards" set theirs."""
    path = path or consent_path()
    log = log or (LOG if path == CONSENT else path.with_suffix(".jsonl"))
    path.parent.mkdir(parents=True, exist_ok=True)
    # read, change, write as one step across processes: the gear and `./stevinctl consent` at once must not lose a withdrawal
    with held(path.with_suffix(".lock")):
        return _save(consent, path, log, who, domains, mcp)


def _programs_after(had: dict, change: dict | None) -> dict:
    if not change:
        return had
    boards = set(had["boards"])
    if isinstance(change.get("boards"), list):
        boards = set(change["boards"])
    if change.get("tick"):
        boards.add(change["tick"])
    if change.get("untick"):
        boards.discard(change["untick"])
    return {"boards": sorted(b for b in boards if isinstance(b, str) and BOARD.match(b)),
            "allBoards": change.get("allBoards", had["allBoards"]) is True, "newBoards": change.get("newBoards", had["newBoards"]) is True}


def _save(consent: dict[str, bool], path: Path, log: Path, who: str, domains: list[str] | None, mcp: dict | None = None) -> dict[str, bool]:
    before = load(path)
    had = paper_domains(path)
    keep = had if domains is None else sorted({d.lower() for d in domains if isinstance(d, str) and HOST.match(d.lower())})
    progs_had = programs(path)
    progs = _programs_after(progs_had, mcp)
    locked = zone().get("locked") or {}
    now = {c: consent.get(c, before[c]) is True and c not in locked for c in COMPONENTS}     # a zone's lock is never lifted here
    body = ["# Consent to leave the machines you control (invariant 6), written by the workspace (server/consent.py).",
            "# true: the component may use a service outside; false: it runs on your own machines, or it is off.",
            "[consent]"] + [f"{c} = {'true' if now[c] else 'false'}" for c in COMPONENTS] + [
            "", "# Hosts a paper may be fetched from by its URL, each allowed once by you (with literature search on).",
            "[papers]", "domains = [" + ", ".join(json.dumps(d) for d in keep) + "]",
            "", "# The boards a program (MCP) may reach while `mcp` above is true: those named, every board with all_boards,",
            "# and a board a program makes with new_boards, named here from its creation.",
            "[mcp]", "boards = [" + ", ".join(json.dumps(b) for b in progs["boards"]) + "]",
            f"all_boards = {'true' if progs['allBoards'] else 'false'}", f"new_boards = {'true' if progs['newBoards'] else 'false'}"]
    text = "\n".join(body) + "\n"
    if not (path.exists() and path.read_text() == text):    # unchanged, it is not written: its time stays the consent's stamp
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text)
        tmp.replace(path)
    changed: dict = {c: now[c] for c in COMPONENTS if now[c] != before[c]}
    if keep != had:
        changed["paperDomains"] = {"added": [d for d in keep if d not in had], "removed": [d for d in had if d not in keep]}
    if progs != progs_had:
        changed["mcpBoards"] = {**{k: progs[k] for k in ("allBoards", "newBoards") if progs[k] != progs_had[k]},
                                **({"added": a} if (a := [b for b in progs["boards"] if b not in progs_had["boards"]]) else {}),
                                **({"removed": r} if (r := [b for b in progs_had["boards"] if b not in progs["boards"]]) else {})}
    if changed:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "who": who, "changed": changed, "consent": now}) + "\n")
    return now


def stamp(path: Path | None = None) -> str:
    """What identifies the consent in force, for a `told` record: the file's time of change, or "none"."""
    path = path or consent_path()
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(path.stat().st_mtime))
    except OSError:
        return "none"


class Watched:
    """The consent, read again whenever the file changes: for a long-running process (the proxy, the gateway, the
    driver), so that a withdrawal holds from the next request without a restart."""

    def __init__(self, path: Path | None = None):
        self.path = path or consent_path()
        self._mtime, self._consent = None, {}

    def get(self) -> dict[str, bool]:
        try:
            m = self.path.stat().st_mtime_ns
        except OSError:
            m = None
        if m != self._mtime:
            self._mtime, self._consent = m, load(self.path)
        return self._consent

    def allows(self, component: str) -> bool:
        return self.get().get(component) is True


@dataclass(frozen=True)
class Off:
    """A component that is off. With no reason: nothing of it runs on a machine the mathematician controls and it is not
    allowed outside, the one case the mathematician can change, so the words say where (its `none` sentence)."""
    component: str
    reason: str | None = None

    def __str__(self) -> str:
        c = COMPONENTS[self.component]
        if self.reason is None:
            return (f"{c.get('none') or 'No consent for this was given.'} Change this in the Settings menu: "
                    f"Settings (the gear) → Services → Outside this computer → {c['label']}.")
        return f"{c['label']} {'are' if c.get('plural') else 'is'} off: {self.reason}"


def off(component: str) -> Off:
    """Why a component without consent is off now: the zone's lock, which no check-mark lifts, else the check-mark."""
    locked = (zone().get("locked") or {}).get(component)
    return Off(component, f"{locked}, and no check-mark here turns it on.") if locked else Off(component)


def refusal(component: str) -> dict:
    """A request refused for want of consent, typed (R-107): what the gateway answers, and what the agent that asked is
    told. `reason` is "consent", or "zone" where a zone's lock forbids the component."""
    why = off(component)
    return {"refused": True, "reason": "zone" if why.reason else "consent", "component": component,
            "error": f"{why} Nothing was sent, and asking again changes nothing until it is allowed."}


# What is called when a request is refused for want of consent: the page's driver puts a function here that writes the
# notice into the Chair's conversation (agents/notices.py). Unset, as in the server and the tests, nothing is written.
REFUSED: ContextVar[Callable[[str, str], None] | None] = ContextVar("stevin_consent_refused", default=None)


def refused(component: str, what: str = "") -> None:
    """Said wherever a request is refused for want of consent; `what` is one sentence on what was not done."""
    if (hook := REFUSED.get()) is not None and component in COMPONENTS:
        hook(component, what)


def notice(component: str, what: str = "") -> dict:
    """The notice of a refusal as the Chair's conversation holds it (R-107): written by code from the component alone."""
    c, locked = COMPONENTS[component], component in (zone().get("locked") or {})
    is_, name = "are" if c.get("plural") else "is", (zone().get("name") if locked else "")
    text = (f"{what} " if what else "") + (
        f"{c['label']} {is_} off in {name}, and no check-mark here turns {'them' if c.get('plural') else 'it'} on." if locked else
        f"{c['label']} {is_} off. You can allow {'them' if c.get('plural') else 'it'} in the settings. What it sends: {c['sends']}.")
    return {"type": "chair", "author": "chair", "role": "notice", "component": component, "text": text, **({"locked": True} if locked else {})}


def allowed(endpoint: dict, component: str, consent: dict[str, bool]) -> bool:
    """May a call of `component` go to `endpoint`? On a machine the mathematician controls, always; elsewhere, with consent.
    An endpoint that does not say `controlled = true` is treated as outside."""
    return endpoint.get("controlled") is True or consent.get(component) is True


def resolve(component: str, consent: dict[str, bool], candidates: list[dict],
            up: Callable[[dict], bool] | None = None) -> dict | Off:
    """The first candidate that is allowed and answering (`up`, when given), or Off with the reason."""
    if component not in COMPONENTS:
        raise ValueError(f"unknown component {component!r}")
    if not candidates:
        return Off(component, "nothing is configured for it")
    ok = [e for e in candidates if allowed(e, component, consent)]
    if not ok:
        return Off(component)
    for e in ok:
        if up is None or up(e):
            return e
    return Off(component, "the machines it may use are not answering")


# ---- the configuration's endpoints, per component ----

def _with(table: dict, name: str, **extra) -> dict:
    return {**table, "name": name, **extra}


def candidates(cfg: dict, component: str, *, role: str | None = None, egress: dict | None = None,
               service: str | None = None) -> list[dict]:
    """The endpoints of `component` in config/endpoints.toml (and config/egress.toml for the gateway's services), in the
    mathematician's order. A table's `local` sub-table is a second endpoint for the same work (a model or Whisper on the
    mathematician's server), tried after the table itself; the mathematician orders them by which one is the table."""
    out: list[dict] = []

    def add(table: dict | None, name: str) -> None:
        if not isinstance(table, dict):
            return
        if table.get("url"):
            out.append(_with({k: v for k, v in table.items() if k != "local"}, name))
        if isinstance(table.get("local"), dict) and table["local"].get("url"):
            out.append(_with(table["local"], f"{name}.local"))

    if component == "models":
        agents = cfg.get("agents") or {}
        from server.config import FALLBACK
        r = role or "genius"
        # the table a role's calls are made with; one without a `url` (a `model` alone) goes to its fallback's endpoint
        while not (isinstance(agents.get(r), dict) and agents[r].get("url")) and r in FALLBACK:
            r = FALLBACK[r]
        add(agents.get(r), f"agents.{r}")
    elif component == "speech":
        add(cfg.get("speech"), "speech")
    elif component == "mathlib_search":
        for s in ([service] if service else ["loogle", "leansearch"]):
            add((cfg.get("search") or {}).get(s), f"search.{s}")
    elif component == "literature":
        if service in (None, "zbmath"):
            add((cfg.get("search") or {}).get("zbmath"), "search.zbmath")
        for name, svc in ((egress or {}).get("services") or {}).items():
            if (service is None or name == service) and svc.get("component", "literature") == "literature":
                out.append(_with(svc, f"egress.{name}", url=f"egress:{name}", machine=svc.get("machine") or name))
    elif component == "web_research":
        # OpenRouter's web search, asked through the metering proxy (agents/llm.py `plugins`; proxy/broker.py refuses it
        # without this consent), and the gateway's services for it: archive.org, an old work at a page the search found, and
        # the research fetch route (proxy/research.py)
        out.append({"name": "proxy.web", "url": "proxy:web", "controlled": False, "machine": "OpenRouter web search"})
        for name, svc in ((egress or {}).get("services") or {}).items():
            if (service is None or name == service) and svc.get("component") == "web_research":
                out.append(_with(svc, f"egress.{name}", url=f"egress:{name}", machine=svc.get("machine") or name))
    elif component == "experiments":
        add(cfg.get("sandbox"), "sandbox")
    elif component == "kernel":
        k = cfg.get("kernel") or {}
        if k.get("url"):
            out.append(_with({"url": k["url"], "controlled": k.get("controlled"), "machine": k.get("machine")}, "kernel"))
        if k.get("fallback_url") and k.get("fallback_url") != k.get("url"):
            out.append(_with({"url": k["fallback_url"], "controlled": k.get("fallback_controlled"), "machine": k.get("fallback_machine")},
                             "kernel.fallback"))
    elif component == "mcp":
        # not an endpoint a call goes to: the program that holds the token, and wherever it sends what it reads
        out.append({"name": "mcp", "url": "mcp:", "controlled": False, "machine": "a program that holds the MCP token, and its own model service"})
    elif component in ("telemetry", "updates"):          # the gateway's services of that component, and nothing else
        for name, svc in ((egress or {}).get("services") or {}).items():
            if svc.get("component") == component:
                out.append(_with(svc, f"egress.{name}", url=f"egress:{name}", machine=svc.get("machine") or name))
    else:
        raise ValueError(f"unknown component {component!r}")
    return out


def unstated(cfg: dict, egress: dict | None = None) -> list[str]:
    """Every endpoint that does not say whether it is on a machine the mathematician controls: a process refuses to start with
    any (fail closed)."""
    names: list[str] = []
    for comp in COMPONENTS:
        roles = [r for r, t in (cfg.get("agents") or {}).items() if isinstance(t, dict)] if comp == "models" else [None]
        for r in roles:
            for e in candidates(cfg, comp, role=r, egress=egress):
                if comp == "kernel" and e["name"] == "kernel.fallback":
                    if not isinstance((cfg.get("kernel") or {}).get("fallback_controlled"), bool):
                        names.append("kernel.fallback_controlled")
                elif not isinstance(e.get("controlled"), bool):
                    names.append(e["name"])
    return sorted(set(names))


def upstream_endpoints(cfg: dict) -> list[dict]:
    """The upstreams other than the default that a page's model may be reached through (`local:…`, proxy/upstreams.py),
    as endpoints, so that the panel shows every place a model call may go. One that does not say `controlled = true` is
    outside."""
    from server.config import upstream, upstream_machine
    try:
        default = upstream(cfg)["name"]
    except ValueError:
        default = None
    return [{"name": f"upstream.{n}", "url": str(t["url"]), "controlled": t.get("controlled") is True,
             "machine": upstream_machine(n, t)}
            for n, t in (cfg.get("upstream") or {}).items() if n != default and isinstance(t, dict) and t.get("url")]


def outside(cfg: dict, consent: dict[str, bool], egress: dict | None = None) -> list[dict]:
    """For the panel and the strip: per component, whether it is consented, where it would go outside, and where it runs
    without consent ("off" when nowhere)."""
    rows = []
    locked = zone().get("locked") or {}
    for comp, meta in COMPONENTS.items():
        cands = candidates(cfg, comp, egress=egress)
        if comp == "models":
            cands = cands + upstream_endpoints(cfg)
        rows.append({"component": comp, **meta, "consented": consent.get(comp) is True, "locked": locked.get(comp),
                     "outside": list(dict.fromkeys(e.get("machine") or e["name"] for e in cands if e.get("controlled") is not True)),
                     "own": list(dict.fromkeys(e.get("machine") or e["name"] for e in cands if e.get("controlled") is True))})
    return rows


def require_stated(cfg: dict, egress: dict | None = None, *, who: str = "the workspace") -> None:
    """Refuse to start while any endpoint leaves unsaid whether the mathematician controls its machine (fail closed)."""
    missing = unstated(cfg, egress)
    if missing:
        raise SystemExit(f"{who}: these endpoints do not say `controlled = true|false` (invariant 6, server/consent.py): "
                         + ", ".join(missing))


def egress_config() -> dict:
    """config/egress.toml, for the services the gateway may reach; empty when absent."""
    import tomllib
    try:
        with (ROOT / "config" / "egress.toml").open("rb") as f:
            return tomllib.load(f)
    except OSError:
        return {}


class NotAllowed(RuntimeError):
    """A job asked for a component that is off: the reason in plain words, for the row's warning sign and the log."""

    def __init__(self, off: Off):
        super().__init__(str(off))
        self.off = off


def allowed_urls(cfg: dict, component: str, consent: dict[str, bool] | None = None) -> list[str]:
    """The URLs of a component's candidates that may be used now, in order (the kernel's choice tries them in turn)."""
    c = load() if consent is None else consent
    return [str(e["url"]).rstrip("/") for e in candidates(cfg, component) if allowed(e, component, c)]


def model_table(role_cfg: dict, consent: dict[str, bool] | None = None) -> dict:
    """The table a model call of this role goes to: the role's own (with the page's settings applied), else its `local`
    one; NotAllowed when neither may be used."""
    c = load() if consent is None else consent
    own = {k: v for k, v in role_cfg.items() if k != "local"}
    cands = [own] + ([role_cfg["local"]] if isinstance(role_cfg.get("local"), dict) and role_cfg["local"].get("url") else [])
    r = resolve("models", c, cands)
    if isinstance(r, Off):
        raise NotAllowed(r)
    return r


def speech_table(speech_cfg: dict, consent: dict[str, bool] | None = None) -> dict | Off:
    """[speech], or [speech.local] when the first may not be used and one is configured: Whisper on a server of the
    mathematician's. [speech] is not a candidate when setup found that the model service does not transcribe
    (`unavailable`, server/install.py `speech_step`); with no other, speech is off for that reason."""
    c = load() if consent is None else consent
    own = {k: v for k, v in speech_cfg.items() if k != "local"}
    local = speech_cfg.get("local")
    gone = str(own.get("unavailable") or "")
    cands = ([own] if own.get("url") and not gone else []) + ([local] if isinstance(local, dict) and local.get("url") else [])
    if not cands and gone:
        return Off("speech", gone)
    return resolve("speech", c, cands)


# The verbs each component's absence turns off, for the margin's buttons (the page says why at the button that would use
# it). Every verb needs a model; a figure and the Experimenter's verbs run programs; a proof search needs the kernel.
VERBS_OFF = {
    "models": ("formalise", "prove", "reformalise", "ideas", "try harder", "test examples", "check my example", "more examples",
               "literature", "research", "redraw", "attack"),
    # not "web_research": a Research tap without it is answered by the Chair's notice (R-107), which says how to allow it
    "experiments": ("test examples", "check my example", "more examples", "redraw"),
    "kernel": ("prove",),
}


def off_values(cfg: dict, consent: dict[str, bool] | None = None) -> dict[str, Off]:
    """The components that are off now: what the strip, the talk button and the margin's buttons show (`off_states`) and
    the gear's rows. Literature and Mathlib search are never off as a whole (the local index answers); telemetry is not a
    service of the page."""
    c = load() if consent is None else consent
    out: dict[str, Off] = {}
    # only what consent turns off: a component that is not configured at all is not this rule's to report
    if candidates(cfg, "models"):
        try:
            from server.config import role_config
            model_table(role_config(cfg.get("agents") or {}, "genius"), c)
        except NotAllowed as e:
            out["models"] = e.off
    if cfg.get("speech"):
        sp = speech_table(cfg["speech"], c)
        if isinstance(sp, Off):
            out["speech"] = sp
    for comp in ("experiments", "kernel"):
        cands = candidates(cfg, comp)
        r = resolve(comp, c, cands)
        if cands and isinstance(r, Off):
            out[comp] = r
    return out


def off_states(cfg: dict, consent: dict[str, bool] | None = None) -> dict[str, str]:
    """`off_values` in plain words."""
    return {k: str(v) for k, v in off_values(cfg, consent).items()}


def verbs_off(off: dict[str, str]) -> dict[str, str]:
    """verb -> the reason it is off, from `off_states`."""
    out: dict[str, str] = {}
    for comp in ("models", "experiments", "kernel"):
        for v in VERBS_OFF[comp] if comp in off else ():
            out.setdefault(v, off[comp])
    return out


def panel(cfg: dict, consent: dict[str, bool] | None = None, egress: dict | None = None, boards: list[str] | None = None) -> dict:
    """What the gear's panel shows: a row per check-mark (what it sends, where it would go, where it runs without consent),
    the components that are off now, and the MCP section: every board there is now (`boards`), ticked or not, "All
    boards" and "New boards". A ticked board that no longer exists is not shown."""
    c = load() if consent is None else consent
    eg = egress_config() if egress is None else egress
    rows = outside(cfg, c, eg)
    progs = programs()
    off = off_values(cfg, c)
    # in the panel's own row, the way to allow it is the row's check-mark: said shortly there
    here = {k: "off now: nothing runs on a machine you control, and it is not allowed outside" if v.reason is None
            else str(v) for k, v in off.items()}
    return {"rows": rows, "off": {k: str(v) for k, v in off.items()}, "rowOff": here, "since": stamp(), "paperDomains": paper_domains(),
            "mcp": {"boards": [{"board": b, "ticked": b in progs["boards"]} for b in boards or []],
                    "allBoards": progs["allBoards"], "newBoards": progs["newBoards"]}}


# The tiers (doc/spec/7-platform/tiers-and-install.md) as defaults of the check-marks: Tier 3 keeps everything on the
# mathematician's machines, Tier 2 sends the models, speech and the searches outside, checks for updates, and keeps the
# kernel and the sandbox on the mathematician's computer, Tier 1 (hosted) has all of them on but the check for updates,
# since a hosted account's person does not update the installation (hosted/update.sh is its operator's). Telemetry is
# never on by default (R-97), and no tier turns web research on, since it may carry the mathematician's question (R-166). No tier names MCP: it is turned on by starting stevin-mcp or by its check-mark, and a tier
# leaves it as it is.
TIERS = {
    1: {c: c not in ("telemetry", "updates", "web_research") for c in COMPONENTS if c != "mcp"},
    2: {c: c in ("models", "speech", "mathlib_search", "literature", "updates") for c in COMPONENTS if c != "mcp"},
    3: {c: False for c in COMPONENTS if c != "mcp"},
}


def mcp_started(who: str) -> str:
    """Starting stevin-mcp is the mathematician's act of consent to MCP (R-264): the component is turned on, and where
    nothing is opened yet (no board ticked, neither "All boards" nor "New boards") both are turned on, so that a program
    works at once; a selection made in the gear is kept. The lines `./stevinctl mcp start` prints."""
    had = programs()
    nothing = not (had["boards"] or had["allBoards"] or had["newBoards"])
    now = save({"mcp": True}, who=who, mcp={"allBoards": True, "newBoards": True} if nothing else None)
    if not now["mcp"]:
        return f"MCP stays off: {(zone().get('locked') or {}).get('mcp', 'locked')}; no program reaches a board"
    p = programs()
    if p["allBoards"] and p["newBoards"]:
        return ("MCP is on: All boards and New boards are ticked, so a program that holds the token reads and writes every "
                "board and may make new ones.\nTo share less, untick them in the gear's Services tab (the MCP section), "
                "or untick MCP there to close the door while this server runs.")
    reach = ("every board" if p["allBoards"] else f"{len(p['boards'])} ticked board(s)" if p["boards"] else "no board yet") + \
        (", and it may make new boards" if p["newBoards"] else ", and it may not make new boards")
    return (f"MCP is on, with the selection made in the gear's Services tab (the MCP section): a program reaches {reach}.\n"
            "Change the boards there, or untick MCP to close the door while this server runs.")


def main(argv: list[str] | None = None) -> int:
    """./stevinctl consent [show] · tier 1|2|3 · preview 1|2|3 · <component> on|off; `mcp-started <who>` for
    ./stevinctl mcp start"""
    import sys
    a = list(sys.argv[1:] if argv is None else argv) or ["show"]
    if a[0] == "preview" and len(a) == 2 and a[1].isdigit() and int(a[1]) in TIERS:
        # what a tier would turn on, what each component sends and every place outside it would go, written nowhere:
        # what ./stevinctl setup shows before it asks (R-96)
        from server.config import load_config
        print(f"tier {a[1]} would turn on:")
        for row in (r for r in outside(load_config(), TIERS[int(a[1])], egress_config()) if r["component"] in TIERS[int(a[1])]):
            where = ", ".join(row["outside"]) or "nowhere outside"
            print(f"  {'on ' if row['consented'] else 'off'}  {row['label']}: {row['sends']}\n       outside: {where}")
        return 0
    if a == ["ask-new"]:
        for line in ask_new():
            print(line)
        return 0
    if a[0] == "mcp-started" and len(a) == 2:
        print(mcp_started(a[1]))
        return 0
    if a[0] == "tier" and len(a) == 2 and a[1].isdigit() and int(a[1]) in TIERS:
        save(TIERS[int(a[1])], who=f"./stevinctl consent tier {a[1]}")
    elif len(a) == 2 and a[0] in COMPONENTS and a[1] in ("on", "off"):
        save({a[0]: a[1] == "on"}, who=f"./stevinctl consent {a[0]} {a[1]}")
    elif a != ["show"]:
        print(f"usage: ./stevinctl consent [show] | tier 1|2|3 | preview 1|2|3 | <{'|'.join(COMPONENTS)}> on|off")
        return 2
    c = load()
    print(f"consent ({consent_path()}, changed {stamp()}):")
    locked = zone().get("locked") or {}
    for comp, meta in COMPONENTS.items():
        print(f"  {'on ' if c[comp] else 'off'}  {meta['label']}: {meta['sends']}" + (f"  (locked: {locked[comp]})" if comp in locked else ""))
    p = programs()
    print(f"  MCP boards: {'all boards' if p['allBoards'] else ', '.join(p['boards']) or 'none ticked'}; new boards "
          f"{'allowed' if p['newBoards'] else 'not allowed'} (the gear, Services, MCP)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
