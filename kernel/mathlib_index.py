"""The Lemma retriever's index of the pinned Mathlib: every declaration with its statement and docstring, on this machine.

Built without running Lean and without the network, from what the pinned checkout already holds: the `.ilean` file the
compiler wrote beside each module's olean lists the module's declarations with their source ranges
(`{"decls": {"Nat.add_choose": [startLine, startCol, endLine, endCol, nameStartLine, …]}}`), so every row is a name that
exists at this revision by construction (it returns only lemmas that exist). The statement is sliced out of
the `.lean` source from the declaration's keyword to its `:=`, the docstring is the `/-- … -/` above it. Mathlib's own
maps from a theorem's everyday name to its declaration (`docs/1000.yaml`, `100.yaml`, `undergrad.yaml`, `overview.yaml`)
are joined in. SQLite FTS5 on disk: WSL has 7 GiB and Lean maps 6 of them. Stamped with the Mathlib revision; `stale()`
says when the checkout moved on. `./stevinctl retriever build|status|search`.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import time
import tomllib
from pathlib import Path

from corpus.names import mathlib_names, normalise_title

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "kernel" / "mathlib.sqlite"
DECL_NAME = re.compile(r"^[A-Za-z_\u00a0-\uffff][\w.'!?\u00a0-\uffff]*\Z")         # what may enter Lean source as a declaration's name
KEYWORDS = ("theorem", "lemma", "def", "abbrev", "structure", "class", "instance", "inductive", "opaque", "axiom", "alias")
_KEYWORD = re.compile(r"\b(" + "|".join(KEYWORDS) + r")\b")
_DOC = re.compile(r"/--(.*?)-/", re.S)


def kernel_table(cfg_path: Path | None) -> dict:
    """[kernel] of the given file, or of this installation's merged configuration (endpoints.local.toml included)."""
    if cfg_path:
        return tomllib.loads(cfg_path.read_text()).get("kernel", {})
    from server.config import load_config
    return load_config(ROOT).get("kernel", {})


def project_of(cfg_path: Path | None = None) -> Path:
    kernel = kernel_table(cfg_path)
    return Path(kernel.get("mathlib_project", "")).expanduser()


def mathlib_rev(project: Path) -> str | None:
    try:
        manifest = json.loads((project / "lake-manifest.json").read_text())
    except (OSError, ValueError):
        return None
    return next((p.get("rev") for p in manifest.get("packages", []) if p.get("name") == "mathlib"), None)


def _humps(word: str) -> list[str]:
    """The humps of a word in one pass: a run of digits; a run of lowercase letters with the capital before it; a run
    of capitals, less its last one when a lowercase letter follows (`HTTPServer`: HTTP, Server). Other characters
    separate. ASCII letters, any decimal digit."""
    upper, lower = (lambda c: "A" <= c <= "Z"), (lambda c: "a" <= c <= "z")
    out, i, n = [], 0, len(word)
    while i < n:
        j = i
        if word[i].isdecimal():
            while j < n and word[j].isdecimal():
                j += 1
        elif upper(word[i]):
            while j < n and upper(word[j]):
                j += 1
            if j < n and lower(word[j]):       # the last capital starts a hump of its own
                if j - 1 > i:
                    out.append(word[i:j - 1])
                i = j - 1
                j += 1
                while j < n and lower(word[j]):
                    j += 1
        elif lower(word[i]):
            while j < n and lower(word[j]):
                j += 1
        else:
            i += 1
            continue
        out.append(word[i:j])
        i = j
    return out


def name_words(name: str) -> str:
    """`exists_deriv_eq_slope` and `MeasureTheory.integral_add` as words a search can meet: split at dots, underscores and humps."""
    parts = re.split(r"[._]+", name)
    humps = [w for p in parts for w in _humps(p)]
    return " ".join(dict.fromkeys(w.lower() for w in parts + humps if w))


def slice_decl(lines: list[str], rng: list[int], name: str) -> tuple[str, str, str] | None:
    """(kind, statement, docstring) of one declaration from its source range, or None for what the compiler generated
    (a structure's projections, `match_1`, …: their range is their parent's and their own name is not written there).
    A rule on lines (R-237) over Mathlib's own sources for the index the retriever searches; it decides nothing."""
    sl, _, el, _, nl, nc, nel, nec = rng[:8]
    if nl >= len(lines) or el >= len(lines) + 1:
        return None
    last = name.split(".")[-1]
    written = lines[nl][nc:nec] if nl == nel else lines[nl][nc:]
    if last not in written:             # `theorem Foo.bar` is written "Foo.bar"; `Bar.rec` stands at "Bar", which is its parent's name
        return None
    head = " ".join(lines[nl][:nc].split())
    found = _KEYWORD.findall(head)
    if not found:
        return None
    body = "\n".join([lines[nl][lines[nl].rfind(found[-1], 0, nc):]] + lines[nl + 1:el + 1])
    cut = re.search(r":=|\bwhere\b|^\s*\|", body, re.M)
    statement = " ".join((body[:cut.start()] if cut else body).split())[:700]
    before = "\n".join(lines[sl:nl + 1])
    doc = _DOC.findall(before)
    return found[-1], statement, " ".join(doc[-1].split())[:500] if doc else ""


def toolchain_prefix(cfg_path: Path | None = None) -> Path | None:
    """Where the pinned toolchain lives (its `lib/lean` holds Init's and Std's .ilean files, its `src/lean` their sources)."""
    kernel = kernel_table(cfg_path)
    name = str(kernel.get("toolchain", "")).replace("/", "--").replace(":", "---")
    p = Path(os.environ.get("ELAN_HOME") or Path.home() / ".elan") / "toolchains" / name     # as kernel.confine.elan_home
    return p if p.exists() else None


def sources(project: Path, toolchain: Path | None) -> list[tuple[Path, Path, tuple[str, ...]]]:
    """(the .ilean files' root, the sources' root, the top-level modules taken): Mathlib, Batteries, and of the toolchain
    Init and Std, where `Nat.succ_le_iff` and its like live. Lean's own compiler modules are left out."""
    pk = project / ".lake" / "packages"
    out = [(pk / "mathlib" / ".lake" / "build" / "lib" / "lean", pk / "mathlib", ("Mathlib",)),
           (pk / "batteries" / ".lake" / "build" / "lib" / "lean", pk / "batteries", ("Batteries",))]
    if toolchain:
        out.append((toolchain / "lib" / "lean", toolchain / "src" / "lean", ("Init", "Std")))
    return out


DUMP = ROOT / "search" / "data" / "constants.jsonl.gz"        # Lean's own list of what exists, written where search/vm is deployed (search/vm/DumpConstants.lean)
DUMP_KINDS = ("theorem", "def", "inductive", "opaque", "axiom")


def read_dump(path: Path):
    import gzip
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def build(project: Path, db: Path | None = None, log=print, toolchain: Path | None = None, dump: Path | None = None) -> dict:
    """From the sources (what a person wrote, with its line and docstring), and, where the dump is there, from
    Lean's own list: the names the sources do not show because Lean generated them (`@[to_additive]`: `add_comm`,
    `Finset.sum_comm`; `@[simps]`), and for every declaration its full signature in place of the slice, which lacks the
    hypotheses that stand in a `variable` line. Without the dump the index is sound but incomplete: `exists` may say no to
    a name that exists (`add_comm`, for one)."""
    db = db or DB
    root = project / ".lake" / "packages" / "mathlib"
    ileans = [(f, src) for lib, src, tops in sources(project, toolchain) for top in tops for f in sorted((lib / top).rglob("*.ilean"))]
    if not any(src == root for _, src in ileans):
        raise SystemExit(f"no .ilean files under {root}: build Mathlib first (lake exe cache get)")
    t0 = time.time()
    rows: dict[str, list] = {}                      # name -> [kind, module, line, statement, doc]
    skipped = 0
    for f, src_root in ileans:
        try:
            d = json.loads(f.read_text())
            src = src_root / (d["module"].replace(".", "/") + ".lean")
            lines = src.read_text(encoding="utf-8").splitlines()
        except (OSError, ValueError, KeyError):
            continue
        for name, rng in (d.get("decls") or {}).items():
            got = slice_decl(lines, rng, name) if DECL_NAME.match(name) and len(rng) >= 8 else None
            if got is None:
                skipped += 1
                continue
            rows.setdefault(name, [got[0], d["module"], rng[4] + 1, got[1], got[2]])
    written, generated = len(rows), 0
    if dump is not None and dump.exists():
        for c in read_dump(dump):
            name = c.get("name") or ""
            if c.get("kind") not in DUMP_KINDS or not DECL_NAME.match(name):
                continue
            sig = " ".join(str(c.get("sig") or "").split())[:700]
            if name in rows:
                if sig:
                    rows[name][3] = f"{rows[name][0]} {sig}"            # Lean's signature: every hypothesis, no `variable` left out
            else:
                kind = "theorem" if c["kind"] == "theorem" else "def" if c["kind"] == "def" else c["kind"]
                rows[name] = [kind, c.get("module") or "", 0, f"{kind} {sig}" if sig else "", " ".join(str(c.get("doc") or "").split())[:500]]
                generated += 1
    tmp = db.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript("""
        create table decls(name text primary key, kind text, module text, line integer, statement text, doc text);
        create virtual table fts using fts5(words, doc, statement, content='', tokenize="unicode61 remove_diacritics 2");
        create table named(norm_title text, title text, decl text);
        create index named_norm on named(norm_title);
        create table meta(key text primary key, value text);""")
    for name, (kind, module, line, statement, doc) in rows.items():
        cur = con.execute("insert into decls values (?,?,?,?,?,?)", (name, kind, module, line, statement, doc))
        con.execute("insert into fts(rowid, words, doc, statement) values (?,?,?,?)", (cur.lastrowid, name_words(name), doc, statement))
    n = len(rows)
    titles = 0
    for norm, e in mathlib_names(root / "docs").items():
        for decl in e["decls"]:
            if decl in rows:                        # a list may lag behind a rename: only names that exist
                con.execute("insert into named values (?,?,?)", (norm, e["title"], decl))
                titles += 1
    meta = {"rev": mathlib_rev(project) or "", "built": time.strftime("%Y-%m-%d %H:%M"), "declarations": str(n), "named": str(titles),
            "written": str(written), "generated": str(generated), "complete": "yes" if generated else "no: built without Lean's own list (search/vm/DEPLOY.md, stage 09-constants)",
            "project": str(project), "seconds": f"{time.time() - t0:.0f}"}
    con.executemany("insert into meta values (?,?)", meta.items())
    con.commit()
    con.close()
    tmp.replace(db)
    log(f"mathlib index: {n} declarations ({written} written in {len(ileans)} modules, {generated} that Lean generated, from its own list; {skipped} skipped), "
        f"{titles} named results, rev {meta['rev'][:8]}, {meta['seconds']} s" + ("" if generated else " · INCOMPLETE: no dump of Lean's own list"))
    return {"declarations": n, "named": titles, "rev": meta["rev"], "generated": generated}


def available(db: Path | None = None) -> bool:
    return (db or DB).exists()


def _con(db: Path | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(db or DB)
    con.row_factory = sqlite3.Row
    return con


def status(db: Path | None = None) -> dict:
    if not available(db):
        return {"built": None}
    with _con(db) as con:
        return {k: v for k, v in con.execute("select key, value from meta")}


def stale(project: Path | None = None, db: Path | None = None) -> bool:
    """The checkout is at another revision than the index: its names may no longer exist."""
    return status(db).get("rev") != (mathlib_rev(project or project_of()) or "")


def get(name: str, db: Path | None = None) -> dict | None:
    if not available(db) or not DECL_NAME.match(name or ""):
        return None
    with _con(db) as con:
        r = con.execute("select * from decls where name = ?", (name,)).fetchone()
    return dict(r) if r else None


def exists(name: str, db: Path | None = None) -> bool:
    return get(name, db) is not None


def by_title(title: str, db: Path | None = None) -> list[dict]:
    """The declarations Mathlib's own lists give for a theorem's everyday name ("Mean value theorem")."""
    if not available(db):
        return []
    with _con(db) as con:
        rows = con.execute("select d.* from named n join decls d on d.name = n.decl where n.norm_title = ?", (normalise_title(title),)).fetchall()
    return [dict(r) for r in rows]


def search(q: str, k: int = 8, kinds: tuple[str, ...] | None = ("theorem", "lemma"), db: Path | None = None) -> list[dict]:
    """Declarations by English words or by pieces of a name: the name's words weigh most, then the docstring, then the statement."""
    if not available(db):
        return []
    words = list(dict.fromkeys(w.lower() for w in re.findall(r"[^\W\d_]{3,}", q, re.UNICODE)))[:24]
    if not words:
        return []
    match = " OR ".join(f'"{w}"' for w in words)
    sql = "select d.* from fts join decls d on d.rowid = fts.rowid where fts match ?" + \
          (f" and d.kind in ({','.join('?' * len(kinds))})" if kinds else "") + " order by bm25(fts, 6.0, 4.0, 1.0) limit ?"
    with _con(db) as con:
        return [dict(r) for r in con.execute(sql, (match, *(kinds or ()), k))]


def _plain(name: str) -> str:
    return name.lower().replace("_", "")


def near(name: str, typ: str | None = None, k: int = 3, db: Path | None = None) -> list[dict]:
    """Declarations that exist at the pinned revision and are near a name that does not (the prover's name repair,
    agents/lean_tools.repair_names): the same name up to case and underscores (`smul_right` for `smulRight`); the same last
    part in another namespace (`intervalIntegral.integral_pow` for `integral_pow`); a longer name in the same namespace, or
    in the type the field was asked of (`HasDerivAt.prod` for `HasDerivAt.prodMk`); then the index's words. A prover can
    guess a wrong name for many turns where one of these lookups gives the right one."""
    if not available(db) or not DECL_NAME.match(name or ""):
        return []
    ns, _, last = name.rpartition(".")
    esc = lambda s: s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    out: dict[str, dict] = {}

    def take(rows) -> None:
        for r in rows:
            d = dict(r)
            if d["name"] != name and "._private" not in d["name"] and not d["name"].startswith("_private") \
                    and not re.search(r"\.eq_\d+$|\.match_\d+$|\._", d["name"]):
                out.setdefault(d["name"], d)

    with _con(db) as con:
        take(con.execute("select * from decls where replace(lower(name), '_', '') = ? limit 5", (_plain(name),)))
        spaces = list(dict.fromkeys(s for s in (ns, typ) if s))
        for space in spaces:                     # a longer name in the same namespace: `prod` -> `prodMk`
            take(con.execute("select * from decls where name like ? escape '\\' order by length(name) limit 5",
                             (esc(space) + "." + esc(last) + "%",)))
        if ns and last:                          # the same name at the top level: `intervalIntegral.integral_pow` -> `integral_pow`
            take(con.execute("select * from decls where name = ?", (last,)))
        want = set(name_words(last).split())
        for space in spaces:                     # the namespace's own names that share the most words with it
            if len(out) >= k:
                break
            rows = con.execute("select * from decls where name like ? escape '\\' limit 4000", (esc(space) + ".%",)).fetchall()
            scored = []
            for r in rows:
                tail = r["name"][len(space) + 1:]
                if "." in tail:
                    continue
                got = set(name_words(tail).split())
                shared = len(want & got)
                if shared:
                    scored.append((-shared, len(got - want), len(r["name"]), r))
            take(r for *_, r in sorted(scored, key=lambda x: x[:3])[:5])
        if last and (not ns or len(out) < k):  # the same last part in another namespace
            take(con.execute("select * from decls where name = ? or name like ? escape '\\' order by length(name) limit 5",
                             (last, "%." + esc(last))))
        if len(out) < k:
            take(search(name_words(name), k=12, kinds=None, db=db))
    return list(out.values())[:k]


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "status"
    if cmd == "build":
        build(project_of(), toolchain=toolchain_prefix(), dump=DUMP)
        return 0
    if cmd == "search":
        q = " ".join(argv[1:])
        for d in {d["name"]: d for d in by_title(q) + search(q, k=8)}.values():
            print(f"{d['name']}   ({d['kind']}, {d['module']}:{d['line']})\n    {d['statement'][:220]}" + (f"\n    -- {d['doc'][:160]}" if d["doc"] else ""))
        return 0
    st = status()
    print(json.dumps({**st, "stale": stale() if st.get("built") else None}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
