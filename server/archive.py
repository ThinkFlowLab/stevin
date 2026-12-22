"""The export archive of a page (R-20): one zip with the strokes and every record, the
recognised text, the claim records with their marks, the signed Lean statements and the accepted proofs
as files, and a manifest, so that another machine can re-check the proofs without the runtime
(kernel/recheck.py). Pure: no aiohttp; the caller hands over the events and the kernel's /info.

Byte-exactness matters: the Lean files are written as the events carry them, so sha256(file)[:16]
still equals the certificate's solutionSha; the kernel normalises trailing whitespace itself.
"""

from __future__ import annotations

import hashlib
import io
import json
import time
import zipfile
from pathlib import Path

from kernel import env as grading, leanid
from kernel.certificate import comparator_config
from stevin_ink.group import group
from stevin_ink.render import render
from server import typeset
from server.assumptions import is_assumption
from server.marks import axioms_said, certificate_accepted, read_in_place
from server.store import fold, reading

ROOT = Path(__file__).resolve().parent.parent
LEAN = ROOT / "kernel" / "lean"


def sha16(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def checker_of(info: dict) -> dict:
    """The certificate check the kernel runs, from its /info: its name, `--paranoid`, and a tag only for
    `leanprover/comparator`, which `lake comparator` (part of the toolchain) has none of."""
    name = info.get("checker") or "leanprover/comparator"
    old = name == "leanprover/comparator"
    return {"checker": name, "paranoid": bool(info.get("paranoid")) if not old else False,
            "comparator_tag": (info.get("comparator") or {}).get("tag") if old else None}


def checker_line(v: dict) -> str:
    """The certificate check in words, as an archive's README and a report's re-check say it."""
    if v.get("checker") == "lake comparator":
        return f"lake comparator{' --paranoid' if v.get('paranoid') else ''} (part of Lean {v.get('toolchain') or '?'})"
    return f"comparator {v.get('comparator_tag') or '?'} · leanchecker"


def versions_from(info: dict | None, fallback: dict) -> dict:
    """The kernel's /info at export, else what the repository files say (and which of the two)."""
    if info:
        return {"source": "kernel /info at export", "kernel": info.get("kernel", "Lean 4"), "toolchain": info.get("toolchain"),
                "mathlib_rev": info.get("mathlib_rev"), **checker_of(info),
                "nanoda": bool((info.get("nanoda") or {}).get("enabled")), "landrun": bool((info.get("landrun") or {}).get("real")),
                "permitted_axioms": info.get("permitted_axioms"), "machine": info.get("machine"), "where": info.get("where")}
    return {"source": "repository files (kernel not reachable at export)", "kernel": "Lean 4",
            "toolchain": fallback.get("toolchain"), "mathlib_rev": None, "comparator_tag": None, "nanoda": None, "landrun": None,
            "permitted_axioms": fallback.get("permitted_axioms"), "machine": fallback.get("machine"), "where": None}


def _ink_top(claim: dict, strokes: dict[str, dict]) -> float:
    ys = [p[1] for sid in claim.get("strokeIds", []) for p in (strokes.get(sid) or {}).get("points", [])]
    return min(ys) if ys else float("inf")


def _md_claim(n: int, c: dict, recognitions: dict[str, dict], files: dict[str, str]) -> str:
    r = c.get("record") or {}
    out = [f"## {c['ref'] + ' ·' if c.get('ref') else f'{n}.'} {c['prose']}", "",
           f"**{' + '.join(c['marks'])}** · {c['smallPrint']}" + (" ⚠" if c.get("suspect") else "") + (f" · kind: {c['kind']}" if c.get("kind") else "") + f" · claim `{c['id']}`", ""]
    rec = recognitions.get(c.get("recognitionId") or "")
    if rec:
        out += [f"Recogniser ({rec.get('model')}, {rec.get('kind')}, {rec.get('seconds')} s), the record:", "",
                "    " + "\n    ".join(reading(rec).splitlines()), ""]
    if c.get("reading"):
        out += [f"Conjecturer's reading: {c['reading']}", ""]
    st = r.get("statement")
    if st:
        how = (f" (formalisation {st.get('version')}, temperature {st.get('temperature')})"
               if st.get("temperature") is not None else "")
        out += [f"### Statement `{st.get('name')}` (theorem `{st.get('theorem')}`)", "",
                f"What the Lean says, read back{how}: {st.get('readback') or ''}", ""]
        if st.get("audit"):
            out += ["| notion | meaning |", "|---|---|"] + [f"| `{a.get('notion')}` | {a.get('meaning')} |" for a in st["audit"]] + [""]
        if (st.get("second") or {}).get("readback") or st.get("agree") is not None:   # older statements have a second formalisation
            agree = st.get("agree")
            if (st.get("second") or {}).get("readback"):
                out += [f"Second formalisation, independent, read back: {st['second']['readback']}", ""]
            out += ["Two independent formalisations elaborate to the same term: " + ("yes" if agree else "no" if agree is False else "not checked")
                    + (f" ({st.get('agreeHow')})" if st.get("agreeHow") else ""), ""]
        out += [f"Preamble: {st.get('preambleDecls', 0)} declarations beyond Mathlib" + (f": {'; '.join(st.get('preambleList') or [])}" if st.get("preambleDecls") else ""), "",
                "```lean", (st.get("lean") or "").rstrip(), "```", ""]
        if files.get(st.get("id")):
            out += [f"Challenge file: `{files[st['id']]}`", ""]
    sg = r.get("signature")
    if sg:
        out += [f"Signed by {sg.get('signer')} (statement `{sg.get('statementId')}`).", ""]
    elif (r.get("proposed") or {}).get("label") == "derived":      # a tutor's derived result (R-153): read, not signed
        read = [c for c in r.get("checks") or [] if c.get("stage") == "statement" and c.get("agree") is True]
        if read:
            out += [f"Not signed: the Critic read statement `{read[-1].get('statementId')}` in place of a signature (a tutor's derived result).", ""]
    se = r.get("search")
    if se:
        out += [f"Search: {se.get('status')}" + (f", turn {se.get('turn')} of {se.get('maxTurns')}" if se.get("turn") else "")
                + (f" · {se.get('note')}" if se.get("note") else "") + (f" · {se.get('tokens')} tokens, ${se.get('cost')}" if se.get("tokens") else ""), ""]
    ce = r.get("certificate")
    if ce:
        steps = ", ".join(f"{s.get('name')}: {'ok' if s.get('ok') else 'FAILED' if s.get('ok') is False else 'not reached'}" for s in ce.get("steps") or [])
        secs = " · ".join(f"{k} {v} s" for k, v in (ce.get("seconds") or {}).items())
        out += [f"### Certificate `{ce.get('id')}`", "", f"Steps: {steps}", "", f"Kernel: {secs} · axioms: {axioms_said(ce)}"
                + (f" · {ce.get('turns')} search turns" if ce.get("turns") else "") + (" · oracle proof" if ce.get("oracle") else ""), ""]
        if files.get(ce.get("id")):
            out += [f"Solution file: `{files[ce['id']]}`", ""]
    bd = r.get("breakdown")
    if bd:
        out += ["### Breakdown, by the Critic", "", bd.get("text") or "", ""]
    for ci in r.get("citations") or []:
        loc = ci.get("locator") or {}
        if ci.get("requestId"):      # found for this row on a Literature tap: the passage's own row carries the mark, this one points
            out += [f"### Found in the literature · {ci.get('label')} · a row of its own carries the mark", "",
                    "> " + "\n> ".join((ci.get("passage") or "").splitlines()), ""]
            continue
        if ci.get("typeset"):
            out += ["The statement above is the Librarian's typeset restatement of the passage below; the Critic, on another model family, "
                    "read it against the passage and accepted it as faithful.", ""]
        out += [f"### Known · {ci.get('label')}" + (" · states that the claim is false" if ci.get("polarity") == "negates" else ""), "",
                (f"{ci.get('url') or ci.get('paperId')} · {ci.get('licence')}" if ci.get("sourceKind") in ("reference", "public-domain") else
                 f"page paper {ci.get('paperRef') or '?'} ({(ci.get('identified') or {}).get('status', 'unidentified')}; its file is not in this archive, papers.json names its hash)"
                 if str(ci.get("paperId") or "").startswith("page:") else f"arXiv:{ci.get('paperId')}")
                + (f" · {ci.get('title')}" if ci.get("title") else "")
                + (f" · p. {loc.get('page')}" if loc.get("page") is not None else "") + (f" ¶ {loc.get('paragraph')}" if loc.get("paragraph") is not None else "")
                + (" · verbatim from the page as read by a model" if ci.get("matched") == "reading" else " · verbatim from the local copy (R-6)"), "",
                "> " + "\n> ".join((ci.get("passage") or "").splitlines()), ""]
    if r.get("proposed"):
        out += [f"Proposed by the Genius: {r['proposed'].get('item')} of reply `{r['proposed'].get('replyId')}`, adopted by the mathematician.", ""]
    for mode, rp in (r.get("replies") or {}).items():
        out += [f"### The Genius's {'answer' if mode == 'answer' else 'ideas'} · open, whatever the Critic said of it (RFC v2 R-55)", "",
                f"Question as read: {rp.get('restated')}", "", f"**{rp.get('short')}**", ""]
        for s in rp.get("steps") or []:
            hyp = f" Hypotheses: {'; '.join(s['hypotheses'])}." if s.get("hypotheses") else ""
            src = f" Source as remembered: {s['source']}." if s.get("source") else ""
            ci = s.get("citation")
            rf = s.get("reference") or {}
            found = f" Verbatim, {ci.get('label')}: “{ci.get('passage')}”" if ci else (
                f" The reference exists ({rf.get('label')}" + (f", under the record's title “{rf['otherTitle']}”, read by two models as the same work"
                                                                if rf.get("otherTitle") else "") + "); verbatim passage not checked." if rf.get("exists") else
                f" {s['notFound'][:1].upper()}{s['notFound'][1:]}." if s.get("notFound") else
                " Not found." if rf else " Not found in the local index." if s.get("label") == "remembered" else "")
            if rf.get("differs"):
                found += " Differs from the record in " + "; ".join(f"{d['part']} (remembered {d['given']}, the record {d['record']})" for d in rf["differs"]) + "."
            ad = f" Adopted as {s.get('kind') or 'claim'} `{s['adopted']['claimId']}` ({' + '.join(s['adopted']['marks'])})." if s.get("adopted") else ""
            kind = f"{s['kind']}, " if s.get("kind", "claim") != "claim" else ""
            out += [f"{s['item'][1:]}. *{kind}{s.get('label') or 'lemma'}* · {s.get('text')}{hyp}{src}{found}{ad}"]
        out += [""]
        for o in rp.get("objections") or []:
            out += [f"- Critic, open objection{(' to step ' + str(o['step'])) if o.get('step') else ''}: {o.get('text')}"]
        for f in rp.get("further") or []:
            out += [f"- Further ({f.get('kind')}): {f.get('text')}" + (f" Adopted as `{f['adopted']['claimId']}`." if f.get("adopted") else "")]
        out += ["", f"Provenance: {rp.get('provenance')}", ""]
    for e in r.get("evidence") or []:
        sb = e.get("sandbox") or {}
        out += [f"Evidence ({e.get('purpose')}, {e.get('status')}): {e.get('text')} · sandbox {sb.get('backend')}, {sb.get('wallS')} s, "
                f"{sb.get('memPeakMb')} MB · the program and its output are event `{e.get('id')}` in events.jsonl", ""]
    for l in r.get("lookups") or []:
        out += [f"Lookup ({l.get('service')}): “{l.get('query')}” · {l.get('hits')} hits" + (f" · fetched {', '.join(l['fetched'])}" if l.get("fetched") else ""), ""]
    if r.get("requests"):
        out += ["Requests: " + ", ".join(f"{q.get('verb')} ({q.get('author')})" for q in r["requests"]), ""]
    for t in r.get("told") or []:
        out += [f"Told ({t.get('lane')} · {t.get('verb')}): {', '.join(t.get('definitions') or []) or 'no definitions'} · index of {t.get('index')}"
                + (f" · notes {', '.join(t['notes'])}" if t.get("notes") else "") + (f" · pulled {'; '.join(t['pulled'])}" if t.get("pulled") else "")
                + f" · {t.get('calls')} calls · {t.get('seconds')} s · ${t.get('cost')} · {t.get('status')} · the prompt is event `{t.get('id')}` in events.jsonl", ""]
    return "\n".join(out)


def _readme(board: str, page: str, versions: dict, created: str, counts: dict, n_ch: int, n_sol: int) -> str:
    v = versions
    return f"""# Stevin page archive: `{board}/{page}`

Exported {created} on {v.get('machine') or '?'}: a page as one archive of strokes, text, claim records and Lean files
that another machine can re-check without the runtime.

## What is here

- `events.jsonl`: the page's whole record, one event per line, exactly as the workspace server logged it ({counts['events']} events:
  strokes, erasures, lassos, recognitions, claims, questions and answers, statements, signatures, searches, certificates,
  breakdowns, citations, requests, progress notes, timings). Every event has the server's clock `ts` and the sender's `t0`.
- `page.json`: the folded state ({counts['strokes']} surviving strokes, {counts['recognitions']} recognitions, {counts['claims']} claims with their
  records and marks). The marks were computed on the exporting laptop by `server/marks.py` from the records; nothing else may set one.
- `claims.md`: the same claims, readable: marks, the recogniser's text, the statement and its read-back, the certificate, the
  Critic's breakdown, the cited passages with their locators.
- `ink.png`: every surviving stroke, rendered as the recognisers saw the ink.
- `lean/`: a Lake project pinned to the toolchain below; `Challenges/` holds the {n_ch} signed statement(s) as the kernel froze them,
  `Solutions/` the {n_sol} accepted proof(s) exactly as the certificate events carry them, `certify/` the comparator configuration per
  pair, `Definitions/` and `Assumptions/` the signed definition and assumption rows (each compiled once and put into the
  statements that use it, so no challenge of its own). `lakefile.toml` names the Mathlib build of the exporting laptop by absolute path; edit those paths on another machine.
  `environments/` holds, for every environment that graded an accepted proof, a Lake project that rebuilds it elsewhere: the
  toolchain, Mathlib at its revision, every package's revision and the certificate check's tools at their commits. A proof is
  `proved` under the environment its certificate names; a later Mathlib may break it without withdrawing the mark.
- `certificates.json`: every certificate event (without the checker transcript) with the file names of its pair.
- `manifest.json`: sha256 and size of every file, the versions, the events' format, and for each certificate whether its solution file still hashes
  to the `solutionSha` the prover recorded.

## Versions ({v.get('source')})

| what | value |
|---|---|
| kernel | {v.get('kernel')} {v.get('toolchain')} |
| Mathlib revision | {v.get('mathlib_rev') or 'unknown'} |
| certificate check | {checker_line(v)} · nanoda {'on' if v.get('nanoda') else 'off' if v.get('nanoda') is False else '?'} · landrun {'on' if v.get('landrun') else 'off' if v.get('landrun') is False else '?'} |
| permitted axioms | {', '.join(v.get('permitted_axioms') or []) or '?'} |

## Re-check

1. Install the toolchain `{v.get('toolchain')}` (elan) and a Mathlib build at the revision above; clone the Stevin repository
   and run `./stevinctl setup` (comparator at the toolchain's tag, lean4export, landrun, nanoda; builds the challenges), after editing the
   Mathlib paths in `kernel/lean/lakefile.toml`.
2. `./stevinctl recheck <this archive>` (or `uv run python -m kernel.recheck <this archive>`). For every accepted certificate it writes the
   archived statement as a fresh challenge, builds it, runs comparator on the archived solution (statement match as elaborated terms,
   sorry and axiom check, replay in the kernel and in nanoda), then leanchecker, and prints the six steps next to the archived verdict.
   It also verifies this manifest and each solution's hash. A non-zero exit means something did not pass; the transcript says what.

## Caveats

- `Solutions/` are the prover's output: untrusted until re-checked. `proved` in `page.json` rests on nothing but these files.
- The language model, the corpus papers behind `known` and the handwriting recognisers are not in the archive; their outputs are.
- The papers attached to the page are not in the archive either: `papers.json` names each one, what identified it, its outline and
  the SHA-256 of the file it was read from, so the same file can be found and checked again.
- Statements written before 2026-09-16 carry a second, independent formalisation; its agreement check ran on the exporting laptop, its verdict is in the statement record, its files are not here.
"""


def claims_markdown(board: str, page: str, state: dict, created: str, files: dict[str, str] | None = None) -> str:
    """The page's claims, readable, top to bottom of the ink: the archive's `claims.md`, and the same text on its own for
    a reader without the archive (`files` then names no Lean file)."""
    strokes = {s["id"]: s for s in state["strokes"]}
    recognitions = {r["id"]: r for r in state["recognitions"]}
    ordered = sorted(state["claims"], key=lambda c: _ink_top(c, strokes))
    md = [f"# Claims on `{board}/{page}`", "", f"Exported {created}. Marks computed by the workspace's fold (server/marks.py); see README.md.", ""]
    md += [_md_claim(i + 1, c, recognitions, files or {}) for i, c in enumerate(ordered)]
    return "\n".join(md)


def build_archive(board: str, page: str, events: list[dict], info: dict | None, fallback: dict, *, lean_dir: Path = LEAN) -> bytes:
    return zip_files(f"{board}-{page}", archive_files(board, page, events, info, fallback, lean_dir=lean_dir))


def zip_files(root: str, files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p, b in sorted(files.items()):
            z.writestr(f"{root}/{p}", b)
    return buf.getvalue()


def manifest_of(files: dict[str, bytes], **head) -> bytes:
    return json.dumps({**head, "files": {p: {"sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b)} for p, b in sorted(files.items())}},
                      indent=1, ensure_ascii=False).encode("utf-8")


def archive_files(board: str, page: str, events: list[dict], info: dict | None, fallback: dict, *, lean_dir: Path = LEAN) -> dict[str, bytes]:
    """Every member of the R-20 archive, manifest.json included, by path under the archive's root."""
    created = time.strftime("%Y-%m-%d %H:%M:%S")
    state = fold(events)
    versions = versions_from(info, fallback)
    strokes = {s["id"]: s for s in state["strokes"]}
    recognitions = {r["id"]: r for r in state["recognitions"]}
    statements = {e["id"]: e for e in events if e.get("type") == "statement"}
    signed = {e.get("statementId") for e in events if e.get("type") == "signature"}
    # a tutor's derived result: the statement the Critic read in place of a signature (R-153)
    by_type: dict[str, list[dict]] = {}
    for e in events:
        by_type.setdefault(e.get("type"), []).append(e)
    signed |= {s for c in state["claims"] if (s := read_in_place(c, by_type))}
    certs = [e for e in events if e.get("type") == "certificate"]
    files: dict[str, bytes] = {}
    names: dict[str, str] = {}          # statement or certificate id -> archive path of its file

    def put(path: str, data: bytes | str) -> None:
        files[path] = data.encode("utf-8") if isinstance(data, str) else data

    # Lean: the signed or certified statements as challenges, the accepted proofs as solutions, byte-exact
    wanted = signed | {c.get("statementId") for c in certs}
    permitted = versions.get("permitted_axioms") or fallback.get("permitted_axioms") or None
    accepted_by_statement: dict[str, dict] = {}
    for c in certs:
        if certificate_accepted(c) and c.get("statementId") in statements:
            accepted_by_statement[c["statementId"]] = c            # the latest accepted one wins
    for sid in wanted:
        st = statements.get(sid)
        if not st or not st.get("name"):
            continue
        if st.get("definition") is True:         # a definition row's signed Lean (R-155): no challenge, no certificate of its own
            put(f"lean/Definitions/{st['name']}.lean", st.get("lean") or "")
            names[sid] = f"lean/Definitions/{st['name']}.lean"
            continue
        if is_assumption(st):                    # an assumption row's signed binders: no theorem, no challenge
            put(f"lean/Assumptions/{st['name']}.lean", st.get("lean") or "")    # (an empty `theorem` would be certified as `Page.`)
            names[sid] = f"lean/Assumptions/{st['name']}.lean"
            continue
        put(f"lean/Challenges/{st['name']}.lean", st.get("lean") or "")
        names[sid] = f"lean/Challenges/{st['name']}.lean"
        put(f"lean/certify/{st['name']}.json", json.dumps(comparator_config(st["name"], leanid.qualified(st.get("lean") or "", [st["theorem"]])[0], permitted_axioms=permitted,
                                                                             enable_nanoda=bool(versions.get("nanoda"))), indent=1))
        c = accepted_by_statement.get(sid)
        if c and c.get("solution"):
            put(f"lean/Solutions/{st['name']}.lean", c["solution"])
            names[c["id"]] = f"lean/Solutions/{st['name']}.lean"
        if c and isinstance(c.get("modules"), dict) and c.get("solutionModule"):
            # certified as modules: what was graded, for the re-check
            mods = {}
            for m, text in sorted(c["modules"].items()):
                rel = "lean/" + "/".join(m.split(".")) + ".lean"
                put(rel, text)
                mods[m] = rel
            put(f"lean/Solutions/{st['name']}.module.lean", c["solutionModule"])
            names[c["id"] + ":modules"] = mods
            names[c["id"] + ":solutionModule"] = f"lean/Solutions/{st['name']}.module.lean"
    # The environment that graded each accepted proof (invariant 5), as a Lake project another machine can
    # rebuild: one directory per environment, since a page's proofs may span a Mathlib bump.
    envs = {grading.key(c["env"]): c["env"] for c in accepted_by_statement.values() if isinstance(c.get("env"), dict)}
    for k, e in sorted(envs.items()):
        for fname, text in grading.lake_project(e).items():
            put(f"lean/environments/{k}/{fname}", text)
    for fname in ("lean-toolchain", "lakefile.toml", "lake-manifest.json"):
        p = lean_dir / fname
        if p.exists():
            put(f"lean/{fname}", p.read_bytes())

    cert_rows = []
    for c in certs:
        st = statements.get(c.get("statementId")) or {}
        sha = c.get("solutionSha")
        cert_rows.append({"id": c["id"], "claimId": c.get("claimId"), "statementId": c.get("statementId"), "name": st.get("name"),
                          "theorem": st.get("theorem"), "accepted": certificate_accepted(c), "acceptedAsLogged": c.get("accepted"),
                          "solutionSha": sha, "solutionShaMatches": (sha16(c.get("solution") or "") == sha) if sha else None,
                          "challengeFile": names.get(c.get("statementId")), "solutionFile": names.get(c["id"]),
                          **({"moduleFiles": names[c["id"] + ":modules"], "solutionModuleFile": names[c["id"] + ":solutionModule"]}
                             if c["id"] + ":modules" in names else {}),
                          "seconds": c.get("seconds"), "axioms": c.get("axioms"), "turns": c.get("turns"), "oracle": bool(c.get("oracle")),
                          "steps": c.get("steps"), "ts": c.get("ts"), "t0": c.get("t0"), "env": c.get("env"),
                          "environment": grading.key(c["env"]) if isinstance(c.get("env"), dict) else None})
    put("certificates.json", json.dumps({"certificates": cert_rows}, indent=1, ensure_ascii=False))

    # the record, the fold, the readable claims, the ink
    put("events.jsonl", "".join(json.dumps(e, separators=(",", ":"), ensure_ascii=False) + "\n" for e in events))
    put("page.json", json.dumps({"board": board, "page": page, **state}, indent=1, ensure_ascii=False))
    # the page's papers by what they are, never their files: third parties' texts and drafts do not travel
    put("papers.json", json.dumps([{k: p.get(k) for k in ("ref", "name", "title", "authors", "format", "bytes", "sha256", "source", "identified",
                                                          "outline", "forgotten")} for p in state.get("papers") or []], indent=1, ensure_ascii=False))
    put("claims.md", claims_markdown(board, page, state, created, names))
    if strokes:
        g = group(list(strokes.values()), list(strokes))
        png, _ = render(typeset.render_strokes([strokes[i] for i in g.ids if i in strokes]), g.row_height)
        put("ink.png", png)

    counts = {"events": len(events), "strokes": len(strokes), "recognitions": len(recognitions), "claims": len(state["claims"])}
    n_ch = sum(1 for p in files if p.startswith("lean/Challenges/"))
    n_sol = sum(1 for p in files if p.startswith("lean/Solutions/"))
    put("README.md", _readme(board, page, versions, created, counts, n_ch, n_sol))
    from server.migrate import CURRENT as log_format     # the events' format (R-240): what a later release migrates from
    manifest = {"created": created, "board": board, "page": page, "seq": state["seq"], "events": len(events), "format": log_format,
                "versions": versions,
                "files": {p: {"sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b)} for p, b in sorted(files.items())},
                "certificates": [{k: r[k] for k in ("id", "claimId", "statementId", "name", "theorem", "accepted", "solutionSha",
                                                     "solutionShaMatches", "challengeFile", "solutionFile", "env", "environment",
                                                     "moduleFiles", "solutionModuleFile") if k in r} for r in cert_rows]}
    files["manifest.json"] = json.dumps(manifest, indent=1, ensure_ascii=False).encode("utf-8")
    return files
