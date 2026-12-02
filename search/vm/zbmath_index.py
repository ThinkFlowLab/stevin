#!/usr/bin/env python3
"""The zbMATH Open mirror's index, built from the zbMATH Open Knowledge Graph dump (Zenodo, doi
10.5281/zenodo.21497975: Turtle files, 168 M triples, CC BY 4.0; zbMATH's own content CC BY-SA 4.0). Standard library only.

    python3 zbmath_index.py build <dir of .ttl files> <out.sqlite> [workers]

The dump is written regularly: one subject per block, a block ends at a line ending in " .", string literals stay on one
line. So it is read as text, block by block, in parallel per file, and no RDF library or triple store is needed. Kept per
publication: zbMATH's document number, the Zbl number, title, authors (from their zbMATH author ids: `alon.noga`), year,
source, MSC codes, DOI, arXiv id; per review: its text, whether it is a review or an author's summary, the reviewer. A
review that publishers did not license reads "contents unavailable due to conflicting licenses" in the dump and is dropped.
SQLite FTS5 over title, authors and review text.
"""

import multiprocessing
import re
import sqlite3
import sys
import time
from pathlib import Path

PLACEHOLDER = "contents unavailable due to conflicting licenses"
_STR = r'"((?:[^"\\]|\\.)*)"'
_ESC = re.compile(r'\\(u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8}|.)')
_UN = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "'": "'", "b": "\b", "f": "\f"}


def unescape(s: str) -> str:
    return _ESC.sub(lambda m: chr(int(m.group(1)[1:], 16)) if m.group(1)[0] in "uU" and len(m.group(1)) > 1 else _UN.get(m.group(1), m.group(1)), s)


def blocks(path: Path):
    """Each subject's block of lines as one string."""
    cur: list[str] = []
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if not cur and (not line.strip() or line.startswith("@")):
                continue
            cur.append(line)
            if line.rstrip().endswith(" .") or line.strip() == ".":
                yield "".join(cur)
                cur = []


def author_name(aid: str) -> str:
    """`kleitman.daniel-j` -> "Kleitman, Daniel J": zbMATH's author ids are the names, lowercased and joined."""
    last, _, first = aid.partition(".")
    nice = lambda w: " ".join(p.capitalize() for p in re.split(r"[-_]+", w) if p)
    return f"{nice(last)}, {nice(first)}" if first else nice(last)


def article(block: str) -> tuple | None:
    m = re.match(r"zbmath:(\d+) a schema:ScholarlyArticle", block)
    if not m:
        return None
    first = lambda pat: (lambda g: unescape(g.group(1)) if g else None)(re.search(pat, block))
    authors = list(dict.fromkeys(re.findall(r"<https://zbmath\.org/authors/([^>]+)>", block)))
    arxiv = re.search(r"arxiv\.org/abs/([^>\s]+)>", block)
    doi = re.search(r"<https?://(?:dx\.)?doi\.org/([^>]+)>", block)
    year = re.search(r'dcterms:issued "(\d{4})', block)
    journal = re.search(r"dcterms:isPartOf <https://zbmath\.org/journal/([^>]+)>", block)
    return (int(m.group(1)), first(r"dcterms:identifier " + _STR), first(r"dcterms:title " + _STR) or first(r"rdfs:label " + _STR) or "",
            "; ".join(author_name(a) for a in authors), int(year.group(1)) if year else None,
            journal.group(1).replace("_", " ") if journal else None, " ".join(dict.fromkeys(re.findall(r"msc:(\w+)", block))),
            doi.group(1) if doi else None, arxiv.group(1) if arxiv else None)


def review(block: str) -> tuple | None:
    if " a schema:Review" not in block[:200]:
        return None
    item = re.search(r"schema:itemReviewed zbmath:(\d+)", block)
    body = re.search(r"schema:reviewBody " + _STR, block)
    if not item or not body or PLACEHOLDER in body.group(1) or len(body.group(1).strip()) < 20:      # an empty review is no review
        return None
    aspect = re.search(r'schema:reviewAspect "(\w+)"', block)
    reviewer = re.search(r"schema:reviewer <https://zbmath\.org/authors/([^>]+)>", block)
    return (int(item.group(1)), aspect.group(1) if aspect else "review", author_name(reviewer.group(1)) if reviewer else None, unescape(body.group(1)))


def parse_file(args: tuple[str, str]) -> tuple[str, int, int]:
    src, out = Path(args[0]), Path(args[1])
    out.unlink(missing_ok=True)
    con = sqlite3.connect(out)
    con.executescript("create table docs(de integer, zbl text, title text, authors text, year integer, source text, msc text, doi text, arxiv text);"
                      "create table reviews(de integer, aspect text, reviewer text, body text);")
    docs, revs = [], []
    nd = nr = 0
    for b in blocks(src):
        a = article(b) if b.startswith("zbmath:") else None
        if a:
            docs.append(a); nd += 1
        elif b.startswith("<https://zbmath.org/review/"):
            r = review(b)
            if r:
                revs.append(r); nr += 1
        if len(docs) >= 20000:
            con.executemany("insert into docs values (?,?,?,?,?,?,?,?,?)", docs); docs = []
        if len(revs) >= 20000:
            con.executemany("insert into reviews values (?,?,?,?)", revs); revs = []
    con.executemany("insert into docs values (?,?,?,?,?,?,?,?,?)", docs)
    con.executemany("insert into reviews values (?,?,?,?)", revs)
    con.commit(); con.close()
    return src.name, nd, nr


def build(ttl_dir: Path, out: Path, workers: int = 8, log=print) -> dict:
    t0 = time.time()
    files = sorted(ttl_dir.glob("*.ttl"))
    parts = [(str(f), str(out.parent / f"part-{f.stem}.sqlite")) for f in files]
    if workers <= 1:
        done = map(parse_file, parts)
    else:
        pool = multiprocessing.Pool(min(workers, len(parts)) or 1)
        done = pool.imap_unordered(parse_file, parts)
    for name, nd, nr in done:
        log(f"{name}: {nd} publications, {nr} reviews with text ({time.time() - t0:.0f} s)")
    tmp = out.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript("""pragma journal_mode=off; pragma synchronous=off;
        create table docs(de integer primary key, zbl text, title text, authors text, year integer, source text, msc text, doi text, arxiv text);
        create table reviews(de integer primary key, aspect text, reviewer text, body text);
        create table meta(key text primary key, value text);""")
    for _, part in parts:
        con.execute("attach database ? as p", (part,))
        con.execute("insert or ignore into docs select * from p.docs")
        # one text per publication: a reviewer's review before the author's summary, the longer of two alike
        con.execute("insert or replace into reviews select de, aspect, reviewer, body from p.reviews order by (aspect = 'review'), length(body)")
        con.commit()
        con.execute("detach database p")
        Path(part).unlink()
    con.execute("create index docs_zbl on docs(zbl)")
    con.execute("create index docs_year on docs(year)")
    con.execute("create virtual table fts using fts5(title, authors, review, content='', tokenize=\"unicode61 remove_diacritics 2\")")
    con.execute("insert into fts(rowid, title, authors, review) select d.de, d.title, d.authors, coalesce(r.body, '') from docs d left join reviews r on r.de = d.de")
    n = {"publications": con.execute("select count(*) from docs").fetchone()[0], "reviews": con.execute("select count(*) from reviews").fetchone()[0]}
    meta = {"built": time.strftime("%Y-%m-%d %H:%M"), "dump": ttl_dir.name, "seconds": f"{time.time() - t0:.0f}", **{k: str(v) for k, v in n.items()},
            "licence": "zbMATH Open, CC BY-SA 4.0 (zbmath.org); from the zbMATH Open Knowledge Graph dump, CC BY 4.0, doi:10.5281/zenodo.21497975"}
    con.executemany("insert into meta values (?,?)", meta.items())
    con.commit(); con.close()
    tmp.replace(out)
    log(f"zbmath index: {n['publications']} publications, {n['reviews']} with a review or summary, {time.time() - t0:.0f} s")
    return n


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "build":
        build(Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 else 8)
    else:
        print(__doc__)
