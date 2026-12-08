"""The index of named theorems and definitions: undergraduate mathematics and a little beyond, on this machine, quick.

Sources: ProofWiki as packaged by NaturalProofs (Zenodo record 4902044, one JSON file; CC BY-SA, attribution travels with
every entry) and Mathlib's own maps from a theorem's everyday name to its declaration (`docs/1000.yaml`, `100.yaml`,
`undergrad.yaml`, `overview.yaml` of the pinned checkout). Stored as SQLite FTS5 on disk: a laptop's WSL has 7 GiB and
Lean maps 6 of them, and the papers' BM25 (corpus/index.py) keeps every paragraph's term counts in each driver's memory.

An entry is a local copy in the sense of R-6 (a written case): `load_entry` gives it the shape of a
paper with one page and one paragraph, so `corpus.index.verify_passage`, the Librarian's citation and the server's
re-check work on it unchanged. `./stevinctl corpus names build|status|find`.
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAMES = ROOT / "corpus" / "names"
DB = NAMES / "names.sqlite"
DATASET = "naturalproofs_proofwiki.json"
PREFIXES = ("pw:",)                     # the ids corpus.index.load hands over to load_entry
LICENCE = {"pw": "CC BY-SA 3.0, ProofWiki contributors, via the NaturalProofs dataset (Welleck et al. 2021)"}


def normalise_title(s: str) -> str:
    """How a theorem's name is compared: accents and case folded, possessives and dashes gone, "the" and "theorem of"
    ignored, so that "Gál's Theorem", "Gal theorem" and "the Bolzano–Weierstrass theorem" meet their entries."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = re.sub(r"[’']s\b", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    words = [w for w in s.split() if w not in ("the", "a", "an", "of")]
    return " ".join(words)


# ---- Mathlib's own name maps (no YAML library here: the four files have two simple shapes) ----

def _entries_yaml(path: Path) -> list[dict]:
    """`100.yaml` and `1000.yaml`: top-level keys, under each `title`, and `decl` or a `decls` list (keys are padded)."""
    out, cur, in_decls = [], None, False
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" "):
            cur = {"key": line.split(":")[0].strip(), "title": None, "decls": []}
            out.append(cur)
            in_decls = False
            continue
        if cur is None:
            continue
        m = re.match(r"^\s+([A-Za-z_]+)\s*:\s*(.*)$", line)
        if m:
            k, v = m.group(1), m.group(2).split(" #")[0].strip().strip("'\"")
            in_decls = k == "decls"
            if k == "title":
                cur["title"] = v
            elif k == "decl" and v:
                cur["decls"].append(v)
        elif in_decls and line.strip().startswith("- "):
            cur["decls"].append(line.strip()[2:].split(" #")[0].strip().strip("'\""))
    return [e for e in out if e["title"]]


def _leaves_yaml(path: Path) -> list[dict]:
    """`undergrad.yaml` and `overview.yaml`: nested topics whose leaves are `notion: 'Declaration'` (or '' or a URL)."""
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s+(.+?):\s*'([^']*)'\s*$", line)
        if m and m.group(2) and not m.group(2).startswith("http") and re.match(r"^[A-Za-z_][\w.'!?]*$", m.group(2)):
            out.append({"key": None, "title": m.group(1).strip(), "decls": [m.group(2)]})
    return out


def mathlib_names(docs: Path) -> dict[str, dict]:
    """normalised title -> {title, decls, wikidata}: what Mathlib's maintainers say a named result is called in Lean."""
    names: dict[str, dict] = {}
    for file, reader in (("1000.yaml", _entries_yaml), ("100.yaml", _entries_yaml), ("undergrad.yaml", _leaves_yaml), ("overview.yaml", _leaves_yaml)):
        path = docs / file
        if not path.exists():
            continue
        for e in reader(path):
            if not e["decls"]:
                continue
            slot = names.setdefault(normalise_title(e["title"]), {"title": e["title"], "decls": [], "wikidata": None})
            slot["decls"] += [d for d in e["decls"] if d not in slot["decls"]]
            if e["key"] and re.match(r"^Q\d+", e["key"]):
                slot["wikidata"] = re.match(r"^Q\d+", e["key"]).group(0)
    return names


# ---- ProofWiki's text: the dataset keeps wiki links; the stored copy reads as mathematics ----

_LINK = re.compile(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]")


def clean(lines: list[str] | str) -> str:
    """The entry's statement as stored: wiki links reduced to their text, emphasis quotes and list markers gone. This is code,
    the same for every entry, and its output is the local copy a passage is verified against."""
    text = "\n".join(lines) if isinstance(lines, list) else str(lines)
    text = _LINK.sub(r"\1", text)
    text = re.sub(r"'{2,}", "", text)
    text = re.sub(r"^=+\s*(.*?)\s*=+\s*$", r"\1", text, flags=re.M)        # a section heading keeps its words
    text = re.sub(r"^[:*#]+\s*", "", text, flags=re.M)
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{2,}", "\n", text)).strip()


def connect(db: Path | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(db or DB)
    con.row_factory = sqlite3.Row
    return con


def build(dataset: Path, mathlib_docs: Path | None, db: Path | None = None, log=print) -> dict:
    """(Re)build the index from the dataset file and Mathlib's maps. Entries are streamed into SQLite; nothing large stays."""
    db = db or DB
    db.parent.mkdir(parents=True, exist_ok=True)
    tmp = db.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    names = mathlib_names(mathlib_docs) if mathlib_docs else {}
    data = json.loads(dataset.read_text(encoding="utf-8"))["dataset"]
    con = sqlite3.connect(tmp)
    con.executescript("""
        create table entries(id text primary key, source text, kind text, title text, norm_title text, text text, url text, licence text, mathlib text);
        create index entries_norm on entries(norm_title);
        create virtual table fts using fts5(title, text, content='', tokenize="unicode61 remove_diacritics 2");
        create table meta(key text primary key, value text);""")
    n = {"theorem": 0, "definition": 0, "other": 0, "mathlib": 0}
    for kind, items in (("theorem", data.get("theorems") or []), ("definition", data.get("definitions") or []), ("other", data.get("others") or [])):
        for it in items:
            text = clean(it.get("contents") or [])
            title = re.sub(r"^(Definition|Axiom):", "", str(it.get("title") or it.get("label") or "").strip())
            if len(text) < 20 or not title:               # too short to be quoted (verify_passage wants 20 characters)
                continue
            norm = normalise_title(title)
            decls = (names.get(norm) or {}).get("decls") or []
            n["mathlib"] += bool(decls)
            eid = f"pw:{it['id']}"
            cur = con.execute("insert into entries values (?,?,?,?,?,?,?,?,?)", (eid, "proofwiki", kind, title, norm, text,
                              "https://proofwiki.org/wiki/" + str(it.get("title") or title).replace(" ", "_"), LICENCE["pw"], json.dumps(decls)))
            con.execute("insert into fts(rowid, title, text) values (?,?,?)", (cur.lastrowid, title, text))
            n[kind] += 1
    # a named result Mathlib has and ProofWiki files under another title still answers by its name: title only, no statement
    have = {r[0] for r in con.execute("select norm_title from entries")}
    for norm, e in names.items():
        if norm not in have:
            con.execute("insert into entries values (?,?,?,?,?,?,?,?,?)", (f"ml:{norm.replace(' ', '-')}", "mathlib", "name", e["title"], norm, "",
                        f"https://www.wikidata.org/wiki/{e['wikidata']}" if e["wikidata"] else None, "Mathlib docs, Apache-2.0", json.dumps(e["decls"])))
    meta = {"built": time.strftime("%Y-%m-%d %H:%M"), "dataset": dataset.name, "counts": json.dumps(n), "mathlibNames": str(len(names))}
    con.executemany("insert into meta values (?,?)", meta.items())
    con.commit()
    con.close()
    tmp.replace(db)
    log(f"names: {n['theorem']} theorems, {n['definition']} definitions, {n['other']} other; {n['mathlib']} with a Mathlib declaration; {len(names)} Mathlib names")
    return {**n, "mathlibNames": len(names)}


def available(db: Path | None = None) -> bool:
    return (db or DB).exists()


def _row(r: sqlite3.Row) -> dict:
    return {"id": r["id"], "source": r["source"], "kind": r["kind"], "title": r["title"], "text": r["text"], "url": r["url"],
            "licence": r["licence"], "mathlib": json.loads(r["mathlib"] or "[]")}


def find(title: str, db: Path | None = None) -> list[dict]:
    """Entries whose title is this name, exactly, after normalising: theorems before definitions, those with a statement first."""
    if not available(db):
        return []
    with connect(db) as con:
        rows = con.execute("select * from entries where norm_title = ? order by (text = ''), case kind when 'theorem' then 0 when 'definition' then 1 else 2 end",
                           (normalise_title(title),)).fetchall()
    return [_row(r) for r in rows]


def search(q: str, k: int = 8, db: Path | None = None) -> list[dict]:
    """Ranked entries for free text: an exact title first, then FTS5's BM25 with the title weighted eight to one."""
    if not available(db):
        return []
    out = find(q, db)
    words = [w for w in re.findall(r"[^\W\d_][\w]+", unicodedata.normalize("NFKC", q), re.UNICODE) if len(w) > 2][:24]
    if words:
        match = " OR ".join('"' + w.replace('"', "") + '"' for w in words)
        with connect(db) as con:
            rows = con.execute("select e.* from fts join entries e on e.rowid = fts.rowid where fts match ? order by bm25(fts, 8.0, 1.0) limit ?",
                               (match, k)).fetchall()
        out += [_row(r) for r in rows if r["id"] not in {o["id"] for o in out}]
    return out[:k]


def mathlib(title: str, db: Path | None = None) -> list[str]:
    """The Mathlib declarations a name stands for, as Mathlib's own lists say. The Lemma retriever asks this first."""
    return [d for e in find(title, db) for d in e["mathlib"]]


def load_entry(entry_id: str, db: Path | None = None) -> dict | None:
    """An entry in the shape of a paper (one page, one paragraph), so that a passage from it is verified like any other."""
    if not available(db):
        return None
    with connect(db) as con:
        r = con.execute("select * from entries where id = ?", (entry_id,)).fetchone()
    if r is None or not r["text"]:
        return None
    text = r["text"]
    return {"id": r["id"], "title": r["title"], "authors": "ProofWiki", "year": None, "venue": "proofwiki.org", "kind": "reference",
            "url": r["url"], "licence": r["licence"], "mathlib": json.loads(r["mathlib"] or "[]"), "added": {"by": "reference"},
            "pages": [{"page": 1, "text": text, "paragraphs": [{"i": 0, "start": 0, "end": len(text), "text": text, "label": r["title"]}]}]}


def status(db: Path | None = None) -> dict:
    if not available(db):
        return {"built": None}
    with connect(db) as con:
        return {k: v for k, v in con.execute("select key, value from meta")}


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "status"
    if cmd == "build":
        src = Path(argv[argv.index("--from") + 1]) if "--from" in argv else NAMES / DATASET
        if not src.exists():                # a manual index refresh (invariant 6): one file of a fixed record, through the gateway
            from corpus.egress import Egress
            print(f"fetching {DATASET} from Zenodo through the egress gateway (117 MB) …")
            r = Egress().file("zenodo", DATASET)
            if r.get("status") != 200:
                print(f"not fetched: {r.get('error') or r.get('status')}; download it by hand and pass --from <file>")
                return 1
            NAMES.mkdir(parents=True, exist_ok=True)
            src.write_bytes(r["body"])
        from server.config import load_config
        kernel = load_config(ROOT).get("kernel", {})
        docs = Path(kernel.get("mathlib_project", "")).expanduser() / ".lake" / "packages" / "mathlib" / "docs"
        build(src, docs if docs.exists() else None)
        return 0
    if cmd == "find":
        for e in search(" ".join(argv[1:]), k=6):
            print(f"{e['id']:12s} {e['kind']:10s} {e['title']}" + (f"   → Mathlib: {', '.join(e['mathlib'])}" if e["mathlib"] else ""))
            print("   " + " ".join(e["text"].split())[:200])
        return 0
    print(json.dumps(status(), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
