"""A public research paper library: papers.jsonl (one JSON record per line, the source of truth, easy to diff)
and papers.sqlite (the same records, with full-text search). Standard library only.

    python paperdb.py add --title "..." --authors "A; B" --year 2024 --arxiv 2401.01234 --summary "..." --finding "..." --tags rag,llm
    python paperdb.py add --json paper.json          # one record or a list
    python paperdb.py search "retrieval augmented"   # full-text search (title, authors, summary, findings, tags)
    python paperdb.py show 2307.03172                # by arXiv id, DOI or title fragment
    python paperdb.py stats
    python paperdb.py rebuild                        # rebuild papers.sqlite from papers.jsonl
    python paperdb.py sql "select year, count(*) from papers group by year"
    python paperdb.py sync <private papers.jsonl> [--filters private_filters.json]   # import, dropping private records

Identity: DOI, then arXiv id, then normalized title. Adding a paper that exists merges it: empty fields are filled,
tags and findings are added, nothing is lost. Records hold only public bibliographic data and your own reading notes
(summary, findings); never PDFs.
"""
import argparse
import json
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
JSONL = HERE / "papers.jsonl"
DB = HERE / "papers.sqlite"
FIELDS = ["id", "title", "authors", "year", "venue", "arxiv", "doi", "urls", "summary", "findings", "tags", "added"]
LISTS = {"authors", "urls", "findings", "tags"}


def norm_title(t):
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def key(r):
    if r.get("doi"):
        return "doi:" + r["doi"].lower().removeprefix("https://doi.org/")
    if r.get("arxiv"):
        return "arxiv:" + re.sub(r"v\d+$", "", r["arxiv"].lower().removeprefix("arxiv:"))
    return "title:" + norm_title(r.get("title"))


def clean(r):
    out = {f: r.get(f) for f in FIELDS}
    for f in LISTS:
        v = out[f] or []
        out[f] = [x.strip() for x in (v.split(";") if isinstance(v, str) else v) if str(x).strip()]
    out["urls"] = [u for u in out["urls"] if u.startswith(("http://", "https://"))]
    out["tags"] = sorted({t.lower() for t in out["tags"]})
    for f in set(FIELDS) - LISTS:
        out[f] = str(out[f]).strip() if out[f] not in (None, "") else ""
    out["id"] = key(out)
    out["added"] = out["added"] or date.today().isoformat()
    return out


def load():
    if not JSONL.exists():
        return {}
    recs = {}
    for line in JSONL.open(encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            recs[r["id"]] = r
    return recs


def merge(old, new):
    for f in FIELDS:
        if f in LISTS:
            old[f] = old.get(f) or []
            old[f] += [x for x in new[f] if x not in old[f]]
        elif not old.get(f) and new.get(f):
            old[f] = new[f]
    old["tags"] = sorted(set(old["tags"]))
    return old


def save(recs):
    rows = sorted(recs.values(), key=lambda r: (r.get("year") or "", r["id"]))
    with JSONL.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    build_db(rows)


def build_db(rows):
    if DB.exists():
        DB.unlink()
    con = sqlite3.connect(DB)
    con.executescript("""
        create table papers (id text primary key, title text, authors text, year text, venue text, arxiv text, doi text,
                             urls text, summary text, findings text, tags text, added text);
        create virtual table papers_fts using fts5(title, authors, summary, findings, tags, content='papers', content_rowid='rowid');
        create table paper_tags (paper_id text, tag text);
        create index paper_tags_tag on paper_tags(tag);""")
    for r in rows:
        con.execute("insert into papers values (?,?,?,?,?,?,?,?,?,?,?,?)",
                    [r["id"], r["title"], "; ".join(r["authors"]), r["year"], r["venue"], r["arxiv"], r["doi"],
                     json.dumps(r["urls"]), r["summary"], json.dumps(r["findings"], ensure_ascii=False), ", ".join(r["tags"]), r["added"]])
        con.executemany("insert into paper_tags values (?,?)", [(r["id"], t) for t in r["tags"]])
    con.execute("insert into papers_fts(papers_fts) values ('rebuild')")
    con.commit()
    con.close()


def add(items):
    recs = load()
    n_new = 0
    for it in items:
        r = clean(it)
        if not (r["title"] or r["doi"] or r["arxiv"]):
            print("skipped a record with no title, DOI or arXiv id", file=sys.stderr)
            continue
        if r["id"] in recs:
            merge(recs[r["id"]], r)
        else:
            recs[r["id"]] = r
            n_new += 1
    save(recs)
    print(f"{n_new} new, {len(items) - n_new} merged; {len(recs)} papers")


def private_record(r, filt):
    words = [w.lower() for w in filt.get("private_projects", []) + filt.get("block_words", [])]
    tags = {t.lower() for t in filt.get("private_tags", [])}
    if any(any(w in (p or "").lower() for w in words) for p in r.get("projects") or []):
        return True
    return bool(tags & {(t or "").lower() for t in r.get("tags") or []})


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--json")
    for f in ("title", "authors", "year", "venue", "arxiv", "doi", "url", "summary", "tags"):
        a.add_argument("--" + f)
    a.add_argument("--finding", action="append", default=[])
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("-n", type=int, default=15)
    sh = sub.add_parser("show")
    sh.add_argument("ref")
    sub.add_parser("stats")
    sub.add_parser("rebuild")
    q = sub.add_parser("sql")
    q.add_argument("query")
    sy = sub.add_parser("sync")
    sy.add_argument("source")
    sy.add_argument("--filters")
    x = ap.parse_args()

    if x.cmd == "add":
        if x.json:
            data = json.loads(Path(x.json[1:] if x.json.startswith("@") else x.json).read_text(encoding="utf-8"))
            add(data if isinstance(data, list) else [data])
        else:
            add([{"title": x.title, "authors": x.authors, "year": x.year, "venue": x.venue, "arxiv": x.arxiv, "doi": x.doi,
                  "urls": [x.url] if x.url else [], "summary": x.summary, "findings": x.finding, "tags": (x.tags or "").split(",")}])
    elif x.cmd == "rebuild":
        build_db(list(load().values()))
        print("rebuilt", DB.name)
    elif x.cmd == "search":
        con = sqlite3.connect(DB)
        terms = " ".join('"' + t.replace('"', "") + '"' for t in x.query.split())
        for title, year, ident in con.execute("select p.title, p.year, p.id from papers_fts f join papers p on p.rowid = f.rowid "
                                              "where papers_fts match ? order by rank limit ?", (terms, x.n)):
            print(f"{year or '----'}  {title}  [{ident}]")
    elif x.cmd == "show":
        ref = x.ref.lower()
        hits = [r for r in load().values() if ref in (r["id"], r["arxiv"].lower(), r["doi"].lower()) or ref in norm_title(r["title"])]
        print(json.dumps(hits[:3], indent=1, ensure_ascii=False) if hits else "not found")
    elif x.cmd == "stats":
        con = sqlite3.connect(DB)
        print("papers", con.execute("select count(*) from papers").fetchone()[0])
        print("top tags", con.execute("select tag, count(*) c from paper_tags group by tag order by c desc limit 15").fetchall())
    elif x.cmd == "sql":
        con = sqlite3.connect(DB)
        for row in con.execute(x.query):
            print(row)
    elif x.cmd == "sync":
        filt = json.loads(Path(x.filters).read_text(encoding="utf-8")) if x.filters else {}
        items, dropped = [], 0
        for line in Path(x.source).open(encoding="utf-8"):
            if not line.strip():
                continue
            r = json.loads(line)
            if private_record(r, filt):
                dropped += 1
                continue
            it = {f: r.get(f) for f in ("title", "authors", "year", "venue", "arxiv", "doi", "urls", "summary", "findings", "tags")}
            red = re.compile("|".join(map(re.escape, filt.get("redact_words", []))), re.I) if filt.get("redact_words") else None
            if red:  # personal words (your name, paths, private projects) never leave your machine
                it["summary"] = "" if red.search(str(it.get("summary") or "")) else it.get("summary")
                it["findings"] = [f for f in it.get("findings") or [] if not red.search(str(f))]
                it["tags"] = [g for g in it.get("tags") or [] if not red.search(str(g))]
            items.append(it)
        print(f"{dropped} private records left out")
        add(items)


if __name__ == "__main__":
    main()
