"""Every proof file the glue has ever been given, read where it lies.

The records hold every input of every assembly (the accepted parts, the statements, the trees) and every verdict, so the
glue can be done again on them without any model. Read in place from this account's pages and from the nightly copies of
every account (`~/stevin-backup/<user>/<board>/<page>.jsonl`; the colleagues agreed to their records being used for
measurements), never copied into the repository: what goes there is counts and short excerpts.

Two kinds of case:
- a **part**: a proof accepted on record (a search closed or conditional, a node closed, a kept lemma, an accepted
  certificate), with the statement it was checked against;
- an **assembly**: a file code put together on record (a row's assembled certificate, a node's file from its lemmas),
  rebuilt from the page's events as they stood then, with the parts it was made of.

`structure` is the check by code, no Lean; Lean's checks are the replay suite's. Pure but for reading files."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from agents import assemble, leanfile, page_lean
from agents.forecast_rates import BACKUP, ROOT, account, events_of, page_files
from kernel import leanid


def pages(backup: Path = BACKUP, *, me: str | None = None) -> dict[str, str]:
    """{<user>/<board>/<page>: path}: this account's pages read live, every other account's nightly copy, and this
    account's copy only for a page no longer live here (deleted since). A page from before the page's namespace
    (`old_page`) is no record of today's Lean handling: it is left out (a nightly copy not yet in the record's format 3, which drops their formalisations and proofs)."""
    me = account() if me is None else me
    out = {f"{me}/{k}": v for k, v in page_files(str(ROOT / "server" / "pages" / "*" / "*.jsonl")).items()}
    if backup.is_dir():
        for user in sorted(d.name for d in backup.iterdir() if d.is_dir()):
            for k, v in page_files(str(backup / user / "*" / "*.jsonl")).items():
                out.setdefault(f"{user}/{k}", v)
    return {k: v for k, v in out.items() if not old_page(v)}


_NAMESPACE_PAGE = re.compile(r"^namespace\s+Page\s*$", re.M)


def old_page(path: str | Path) -> bool:
    """Whether a page's log has a signed statement outside `namespace Page`: written before every statement went inside
    the page's namespace, which nothing reads any more. Code's own format (R-235)."""
    try:
        for line in Path(path).read_text().splitlines():
            if '"statement"' not in line:
                continue
            e = json.loads(line)
            if e.get("type") == "statement" and e.get("lean") and not _NAMESPACE_PAGE.search(e["lean"]):
                return True
    except (OSError, ValueError):
        return False
    return False


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


@dataclass
class Case:
    kind: str                       # "part" | "assembly"
    page: str                       # <user>/<board>/<page>
    seq: int                        # the event that holds it
    what: str                       # "search closed", "node closed", "certificate", "assembled certificate", "node file"
    text: str                       # the file
    theorem: str = ""               # the theorem it proves
    statement: str = ""             # the Lean it was checked against
    parts: list[str] = field(default_factory=list)       # an assembly's parts, in order (toolkits first)
    last: str = ""                  # an assembly's own file (the conditional proof, the node's `main`)
    accepted: bool | None = None    # an assembled certificate's verdict then
    failure: dict | None = None
    node: str | None = None
    claim: str = ""
    name: str = ""                  # the statement's challenge name (a row's), for certifying again
    preludes: list[str] = field(default_factory=list)    # the claim's toolkit files then: their macros parse its files
    # an assembled certificate's steps: {theorem: the type hash each was accepted with}, as the driver compares them
    # (`driver.assembled_certificate`); a step stated again whose record kept its old statement's hash is left out
    expected: dict[str, str] = field(default_factory=dict)
    stale_hashes: int = 0           # those left out: a restated step whose record kept its old statement's hash
    # the definitions the assumed steps' statements declare (`ownDefs`): a step's statement names them, so a module
    # assembly keeps them public
    own_defs: list[str] = field(default_factory=list)
    # an assembled certificate's steps as the files they are made of, toolkits first (`tree.leaves`): the namespaced
    # writer's parts; empty when one is missing
    leaves: list[str] = field(default_factory=list)

    @property
    def sha(self) -> str:
        return sha(self.text)


def _statements(evs: list[dict]) -> dict[str, dict]:
    out = {e["id"]: e for e in evs if e.get("type") == "statement" and e.get("lean")}
    for e in evs:                               # a node's statement: `st-<node>` (driver.node_statement)
        if e.get("type") == "subgoal" and e.get("lean") and e.get("theorem"):
            out[f"st-{e['node']}"] = {"lean": e["lean"], "theorem": e["theorem"]}
    return out


def step_hashes(events: list[dict], claim_id: str, assumed: list[str]) -> tuple[dict[str, str], int]:
    """({theorem: typeHash} of the assumed nodes, how many were left out). A node stated again whose newest record has the
    hash it had before it was stated again kept its old statement's hash (recorded before a restatement took its own,
    R-178): its hash says nothing of the step, and comparing it would refuse every such record for good."""
    first: dict[str, str] = {}
    last: dict[str, dict] = {}
    for e in events:
        if e.get("type") == "subgoal" and e.get("claimId") == claim_id and e.get("node") in assumed:
            if e.get("typeHash") and not e.get("restated"):
                first.setdefault(e["node"], e["typeHash"])
            last[e["node"]] = e
    out, stale = {}, 0
    for a in assumed:
        n = last.get(a) or {}
        h = n.get("typeHash")
        if not (h and n.get("theorem")):
            continue
        if n.get("restated") and first.get(a) == h:
            stale += 1
            continue
        out[n["theorem"]] = h
    return out, stale


def cases(page: str, evs: list[dict], *, assemblies: bool = True) -> list[Case]:
    """Every part and assembly of one page, in the order of its events."""
    from agents import driver, tree
    stmts = _statements(evs)
    out: list[Case] = []

    def stmt(e: dict) -> dict:
        return stmts.get(e.get("statementId") or "") or {}

    toolkits: dict[str, list[str]] = {}

    def pre(claim: str) -> list[str]:
        return list(toolkits.get(claim, []))

    for i, e in enumerate(evs):
        t, seq = e.get("type"), int(e.get("seq") or i)
        if t == "toolkit" and e.get("file") and e.get("claimId"):
            toolkits.setdefault(e["claimId"], []).append(e["file"])
        if t == "search" and e.get("status") in ("closed", "conditional") and e.get("solution"):
            s = stmt(e)
            out.append(Case("part", page, seq, f"search {e['status']}", e["solution"], s.get("theorem") or "", s.get("lean") or "",
                            node=e.get("node"), claim=e.get("claimId") or "", name=s.get("name") or "", preludes=pre(e.get("claimId") or "")))
        elif t == "subgoal" and e.get("state") == "closed" and e.get("solution"):
            out.append(Case("part", page, seq, "node closed" + (" (kept)" if e.get("kept") else ""), e["solution"],
                            e.get("theorem") or "", e.get("lean") or "", node=e.get("node"), claim=e.get("claimId") or "",
                            preludes=pre(e.get("claimId") or "")))
        elif t == "certificate" and e.get("accepted") and e.get("solution") and not e.get("assembled"):
            s = stmt(e)
            out.append(Case("part", page, seq, "certificate", e["solution"], s.get("theorem") or "", s.get("lean") or "",
                            claim=e.get("claimId") or "", name=s.get("name") or "", preludes=pre(e.get("claimId") or "")))
        if not assemblies:
            continue
        if t == "certificate" and e.get("assembled") and e.get("solution"):
            before = evs[:i]
            s = stmt(e)
            last = next((x for x in reversed(before) if x.get("type") == "search" and x.get("claimId") == e.get("claimId")
                         and not x.get("node") and x.get("status") == "conditional" and x.get("statementId") == e.get("statementId")
                         and (not e.get("conditionalId") or x.get("id") == e["conditionalId"])), None)
            if not last:
                continue
            nodes = tree.latest(before, e["claimId"])
            certs, cert_events = {}, {}
            for x in before:                    # every row's newest accepted certificate: a part a node or a row rests on
                if x.get("type") == "certificate" and x.get("accepted") and x.get("solution"):
                    certs[x["claimId"]] = x["solution"]
                    cert_events[x["claimId"]] = x
            # the same steps as the files they are made of (`tree.leaves`): what the namespaced writer takes, and,
            # a hidden step as its files (a planned step's lemmas and plan, a residue leaf's residue and projection), what
            # the join in one namespace takes once the replay has had Lean read each (a node's join needs its Parts)
            files_of = {k: driver.proof_files(v) for k, v in cert_events.items()}
            parts = []
            for a in e.get("assumes") or last.get("assumes") or []:
                if a in certs:
                    parts.append(certs[a])
                elif a in nodes and (got := tree.leaves(a, nodes, {k: [v] for k, v in certs.items()})):
                    parts += got
                else:
                    parts = None
                    break
            if parts is None:
                continue
            leaves: list[str] | None = []
            for a in e.get("assumes") or last.get("assumes") or []:
                got = files_of.get(a) or (tree.leaves(a, nodes, files_of) if a in nodes else None)
                if got is None:
                    leaves = None
                    break
                leaves += got
            kits = driver.toolkit_files(before, e["claimId"], e.get("statementId") or "",
                                        driver.conditional_plans({"assumes": e.get("assumes") or last.get("assumes") or []}, nodes))
            files = kits + parts
            expected, stale = step_hashes(before, e["claimId"], [a for a in e.get("assumes") or last.get("assumes") or [] if a in nodes])
            out.append(Case("assembly", page, seq, "assembled certificate", e["solution"], s.get("theorem") or "",
                            s.get("lean") or "", parts=files, last=last.get("solution") or "",
                            accepted=bool(e.get("accepted")), failure=failure_of(e), claim=e["claimId"],
                            name=s.get("name") or "", preludes=kits, expected=expected, stale_hashes=stale,
                            leaves=(kits + leaves) if leaves is not None else [],
                            own_defs=sorted({d for a in (e.get("assumes") or last.get("assumes") or []) if a in nodes
                                             for d in nodes[a].get("ownDefs") or []})))
        elif t == "subgoal" and e.get("state") == "closed" and e.get("main") and e.get("solution"):
            nodes = tree.latest(evs[:i + 1], e["claimId"])
            kids = [k for k in nodes.values() if k.get("parentNode") == e["node"] and k.get("state") == "closed" and k.get("solution")]
            if kids and not e.get("uses"):
                out.append(Case("assembly", page, seq, "node file", e["solution"], e.get("theorem") or "", e.get("lean") or "",
                                parts=[k["solution"] for k in kids], last=e["main"], node=e["node"], claim=e.get("claimId") or "",
                                preludes=pre(e.get("claimId") or ""),
                                expected={k["theorem"]: k["typeHash"] for k in kids if k.get("theorem") and k.get("typeHash")},
                                own_defs=sorted({d for k in [*kids, e] for d in k.get("ownDefs") or []})))
    return out


def failure_of(e: dict) -> dict | None:
    """A certificate's failure kind; read from its stored transcript for an older certificate that does not carry it."""
    if e.get("failure") or e.get("accepted"):
        return e.get("failure")
    from kernel.certificate import classify_failure
    return classify_failure(e.get("log") or "", 1)


def acceptances(page: str, evs: list[dict]) -> list[dict]:
    """Every closed step search of one page, with what its acceptance (`well_formed.accept`) was given live: the prover's
    file (the `output` the closed record names), the step's statement, the newest toolkit of its plan (any of the row's
    for a lemma below level 1), and the rows proved by then as the candidate facts, of which Lean says which the file
    uses (the glue replay's oracle A). A search whose file or node is not on the record is left out."""
    from agents import toolkit
    by_id = {e.get("id"): e for e in evs}
    stmts = {e["id"]: e for e in evs if e.get("type") == "statement"}
    out = []
    for se in evs:
        if not (se.get("type") == "search" and se.get("status") == "closed" and se.get("node") and se.get("file")):
            continue
        seq = int(se.get("seq") or 0)
        cand = (by_id.get(se["file"]) or {}).get("text")
        nodes = [x for x in evs if x.get("type") == "subgoal" and x.get("node") == se["node"] and int(x.get("seq") or 0) < seq and x.get("lean")]
        if not cand or not nodes:
            continue
        node = nodes[-1]
        tks = [x for x in evs if x.get("type") == "toolkit" and x.get("claimId") == se.get("claimId") and int(x.get("seq") or 0) < seq
               and x.get("file") and x.get("entries") and (not node.get("replyId") or x.get("replyId") in (node.get("replyId"), None))]
        proved: dict[str, dict] = {}
        for x in evs:
            if int(x.get("seq") or 0) >= seq:
                break
            th = (stmts.get(x.get("statementId") or "") or {}).get("theorem")
            if x.get("type") == "certificate" and x.get("accepted") and x.get("solution") and th and x.get("claimId") != se.get("claimId"):
                proved[x["claimId"]] = {"claimId": x["claimId"], "ref": x["claimId"], "theorem": th, "lean": x["solution"]}
        # and the tree's closed nodes, as the driver's `facts_now` gives them: not the node itself nor what stands above it
        latest: dict[str, dict] = {}
        for x in evs:
            if int(x.get("seq") or 0) >= seq:
                break
            if x.get("type") == "subgoal" and x.get("claimId") == se.get("claimId"):
                latest[x["node"]] = {**x, "solution": x.get("solution") or (latest.get(x["node"]) or {}).get("solution")}
        up, n_ = set(), node
        while n_ is not None:
            up.add(n_["node"])
            n_ = latest.get(n_.get("parentNode") or "")
        by_name: dict[str, dict] = {}           # one per theorem, the newest: the tree as it stood, not every plan before it
        for k, v in latest.items():
            if v.get("state") == "closed" and v.get("solution") and v.get("theorem") and k not in up and v["theorem"] != node["theorem"]:
                by_name[v["theorem"]] = {"claimId": k, "ref": v.get("title") or v["theorem"], "theorem": v["theorem"], "lean": v["solution"]}
        for r in proved.values():
            by_name.setdefault(r["theorem"], r)
        out.append({"page": page, "seq": seq, "file": cand, "theorem": node["theorem"], "statement": node["lean"],
                    "toolkit": [toolkit.stub(tks[-1])] if tks else [], "facts": list(by_name.values())})
    return out


def corpus(paths: dict[str, str] | None = None, *, assemblies: bool = True) -> list[Case]:
    paths = pages() if paths is None else paths
    out: list[Case] = []
    for name, f in paths.items():
        out += cases(name, events_of(f), assemblies=assemblies)
    return out


def learn(paths: dict[str, str] | None = None) -> int:
    """The Parts the records carry, every page's (`leanfile.learn`): what a join without Lean can take. A text with no
    recorded Part is joined only once Lean has read it (the glue suite, scripts/glue-replay.py)."""
    paths = pages() if paths is None else paths
    return sum(leanfile.learn(events_of(f)) for f in paths.values())


# ---- the check by code -------------------------------------------------------------------------------------------------

_DECLARES = re.compile(rf"^(?:@\[[^\]]*\]\s*)?(?:(?:private|protected|noncomputable)\s+)*(?:theorem|lemma)\s+({leanid.IDENT})", re.M)


def declared_theorems(text: str) -> list[str]:
    """A rule on text (R-237) for describing a recorded file's structure to the Critic and the glue's corpus, never for
    a decision Lean has not made."""
    return _DECLARES.findall(text)


def structure(text: str, theorem: str = "", *, statement: str = "", parts: list[str] = ()) -> list[str]:
    """What is wrong with a file by its structure, read by code (an empty list: nothing found). For a file in the page's
    namespace: one `namespace Page` and one `end Page` that ends it; the theorem declared once, by its plain name; no
    declaration named `Page.…`; the statement's definition sections word for word; and, for an assembly, every theorem of
    every part still declared. A file outside the namespace (an older one) is checked for its theorem only."""
    bad: list[str] = []
    lines = [l.strip() for l in text.splitlines()]
    filled = [l for l in lines if l]
    thm = theorem[5:] if theorem.startswith("Page.") else theorem
    names = declared_theorems(text)
    if leanid.namespaced(text):
        if lines.count("namespace Page") != 1:
            bad.append(f"{lines.count('namespace Page')} `namespace Page` lines")
        if lines.count("end Page") == 0 and lines.count("namespace Page") == 1:
            pass                                    # Lean closes the namespace at the end of the file: harmless
        elif lines.count("end Page") != 1 or (filled and filled[-1] != "end Page"):
            bad.append("`end Page` not once at the end")
        if any(n.startswith("Page.") for n in names):
            bad.append("a theorem named Page.…")
        if statement and leanid.namespaced(statement):
            for s in page_lean.parse(statement)["sections"]:
                if page_lean.section(s["names"], s["decl"]) not in text:
                    bad.append(f"the definition of {', '.join(s['names']) or '(notation)'} not as signed")
    if thm and names.count(thm) != 1:
        bad.append(f"{thm} declared {names.count(thm)} times")
    for p in parts:
        for n in declared_theorems(p):
            n = n[5:] if n.startswith("Page.") else n
            if n not in names and f"Page.{n}" not in names:
                bad.append(f"a part's {n} lost")
                break
    return bad
