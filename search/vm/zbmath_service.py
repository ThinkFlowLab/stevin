#!/usr/bin/env python3
"""The zbMATH Open mirror as a small HTTP service on a machine the author controls. Standard library only.

    GET /info                                          {"built", "publications", "reviews", "dump", "licence"}
    GET /search?au=&ti=&any=&py=&msc=&reviewed=1&max=  {"hits": [record…], "licence"}; reviewed=1: only records whose review text is here
    GET /record?zbl=0718.11006                         {record, "licence"}

A record: zbl, de, title, authors, year, source, msc, doi, arxiv, url, review {text, aspect, reviewer}. `au`, `ti` and `any`
are words, all of which must occur (in the authors, the title, anywhere); `py` is a year or a range 1990-1995; `msc` a
prefix ("11B"). The file is opened read-only per request. It listens on 127.0.0.1 only and the systemd unit lets it speak
to localhost and nothing else: the literature queries of a page end here, on a machine the author controls.
"""

import json
import os
import re
import sqlite3
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DB = Path(os.environ.get("STEVIN_ZBMATH_DB", str(Path.home() / "stevin-search" / "zbmath" / "zbmath.sqlite")))
PORT = int(os.environ.get("STEVIN_ZBMATH_PORT", "8089"))
MAX_HITS, REVIEW_CHARS = 20, 6000
_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def words(s: str, limit: int = 12) -> list[str]:
    return [w for w in _WORD.findall(s or "") if len(w) > 1 or w.isdigit()][:limit]


def match_query(au: str, ti: str, any_: str) -> str | None:
    """An FTS5 query: every word must occur, in its column. Words only ever reach the query inside double quotes."""
    terms = [f'authors : "{w}"' for w in words(au)] + [f'title : "{w}"' for w in words(ti)] + [f'"{w}"' for w in words(any_)]
    return " AND ".join(terms) or None


def connect(db: Path | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db or DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def record(con: sqlite3.Connection, row: sqlite3.Row) -> dict:
    r = con.execute("select aspect, reviewer, body from reviews where de = ?", (row["de"],)).fetchone()
    return {"zbl": row["zbl"], "de": row["de"], "title": row["title"], "authors": [a for a in (row["authors"] or "").split("; ") if a], "year": row["year"],
            "source": row["source"], "msc": (row["msc"] or "").split(), "doi": row["doi"], "arxiv": row["arxiv"], "url": f"https://zbmath.org/{row['de']}",
            "review": {"text": r["body"][:REVIEW_CHARS], "aspect": r["aspect"], "reviewer": r["reviewer"]} if r else None}


def search(params: dict, db: Path | None = None) -> dict:
    q = match_query(params.get("au", ""), params.get("ti", ""), params.get("any", ""))
    if q is None:
        return {"error": "give words in au, ti or any"}
    sql, args = "select d.* from fts join docs d on d.de = fts.rowid where fts match ?", [q]
    py = re.fullmatch(r"(\d{4})(?:-(\d{4}))?", params.get("py", "") or "")
    if py:
        sql += " and d.year between ? and ?"
        args += [int(py.group(1)), int(py.group(2) or py.group(1))]
    msc = re.fullmatch(r"\w{2,5}", params.get("msc", "") or "")
    if msc:
        sql += " and (' ' || d.msc) like ?"
        args.append(f"% {msc.group(0)}%")
    if params.get("reviewed") in ("1", "true", "yes"):      # a passage can only be quoted from a review that is here
        sql += " and exists (select 1 from reviews r where r.de = d.de)"
    n = max(1, min(int(params["max"]) if str(params.get("max", "")).isdigit() else 8, MAX_HITS))
    with connect(db) as con:
        rows = con.execute(sql + " order by bm25(fts, 5.0, 5.0, 1.0) limit ?", (*args, n)).fetchall()
        return {"hits": [record(con, r) for r in rows], "query": q, "licence": meta(con).get("licence")}


def meta(con: sqlite3.Connection) -> dict:
    return {k: v for k, v in con.execute("select key, value from meta")}


class Handler(BaseHTTPRequestHandler):
    server_version = "stevin-zbmath"

    def log_message(self, *a):
        pass

    def reply(self, status: int, body: dict) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        u = urllib.parse.urlsplit(self.path)
        p = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            if u.path == "/info":
                with connect() as con:
                    return self.reply(200, meta(con))
            if u.path == "/search":
                out = search(p)
                return self.reply(200 if "hits" in out else 400, out)
            if u.path == "/record":
                with connect() as con:
                    row = con.execute("select * from docs where zbl = ?", (p.get("zbl", ""),)).fetchone()
                    return self.reply(200, {**record(con, row), "licence": meta(con).get("licence")}) if row else self.reply(404, {"error": "no such Zbl number"})
        except sqlite3.Error as e:
            return self.reply(503, {"error": f"the index is not readable: {e}"})
        self.reply(404, {"error": "routes: /info, /search, /record"})


if __name__ == "__main__":
    if len(sys.argv) > 1:
        DB = Path(sys.argv[1])
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
