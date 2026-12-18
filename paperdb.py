"""A public research paper library: papers.jsonl (one JSON record per line, the source of truth, easy to diff)
and papers.sqlite (the same records, with full-text search; derived, rebuilt automatically). Standard library only.

    python paperdb.py add --title "..." --authors "A; B" --year 2024 --arxiv 2401.01234 --summary "..." --finding "..." --tags rag,llm
    python paperdb.py add --json paper.json          # one record or a list
    python paperdb.py search "retrieval augmented"   # full-text search (title, authors, summary, findings, tags)
    python paperdb.py search rag --tag watermark --year 2025 --sort newest
    python paperdb.py show 2307.03172                # by arXiv id, DOI or title fragment
    python paperdb.py bibtex 2307.03172              # BibTeX for one paper; --all / --tag / --query for many
    python paperdb.py stats
    python paperdb.py lint [--issue no_findings]     # data-quality report
    python paperdb.py enrich [--limit 20] [--dry-run]  # fill empty year/authors/title/venue from arXiv and Crossref
    python paperdb.py rebuild                        # rebuild papers.sqlite from papers.jsonl
    python paperdb.py sql "select year, count(*) from papers group by year"   # read-only
    python paperdb.py sync <private papers.jsonl> [--filters private_filters.json]   # import, dropping private records
    python paperdb.py --lang zh-CN stats             # messages in another language

Identity: DOI, then arXiv id, then normalized title. Adding a paper that exists merges it: empty fields are filled,
tags and findings are added, nothing is lost. Records hold only public bibliographic data and your own reading notes
(summary, findings); never PDFs.
"""
import argparse
import json
import os
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

import i18n

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("PAPERLIB_DATA_DIR") or HERE)  # 测试或试用时可指向一份数据副本
JSONL = DATA / "papers.jsonl"
DB = DATA / "papers.sqlite"
FIELDS = ["id", "title", "authors", "year", "venue", "arxiv", "doi", "urls", "summary", "findings", "tags", "added"]
LISTS = {"authors", "urls", "findings", "tags"}
RAW_ABSTRACT = "Abstract (from"
SORTS = ("relevance", "newest", "oldest", "title", "added")

# 数据质量检查：issue 名 → SQL 条件（作用在 papers 表别名 p 上）
LINT_SQL = {
    "missing_title": "p.title = ''",
    "missing_year": "p.year = ''",
    "future_year": "p.year <> '' and cast(p.year as integer) > {this_year}",
    "missing_authors": "p.authors = ''",
    "missing_venue": "p.venue = ''",
    "no_links": "p.urls = '[]' and p.arxiv = '' and p.doi = ''",
    "missing_summary": "p.summary = ''",
    "raw_abstract": "p.summary like 'Abstract (from%'",
    "no_findings": "p.findings = '[]'",
    "duplicate_title": "p.title <> '' and lower(p.title) in "
                       "(select lower(title) from papers where title <> '' group by lower(title) having count(*) > 1)",
}


def lint_condition(issue):
    return LINT_SQL[issue].format(this_year=date.today().year)


# ---------- records ----------

def norm_title(t):
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def key(r):
    if r.get("doi"):
        return "doi:" + r["doi"].lower().removeprefix("https://doi.org/").removeprefix("doi:")
    if r.get("arxiv"):
        return "arxiv:" + re.sub(r"v\d+$", "", r["arxiv"].lower().removeprefix("arxiv:"))
    return "title:" + norm_title(r.get("title"))


def clean(r):
    out = {f: r.get(f) for f in FIELDS}
    for f in LISTS:
        v = out[f] or []
        if isinstance(v, str):
            v = v.split(",") if f == "tags" else v.splitlines() if f in ("urls", "findings") else v.split(";")
        out[f] = [str(x).strip() for x in v if str(x).strip()]
    out["urls"] = [u for u in out["urls"] if u.startswith(("http://", "https://"))]
    out["tags"] = sorted({t.lower().replace(" ", "-") for t in out["tags"]})
    for f in set(FIELDS) - LISTS:
        out[f] = str(out[f]).strip() if out[f] not in (None, "") else ""
    out["id"] = key(out)
    out["added"] = out["added"] or date.today().isoformat()
    return out


def load():
    if not JSONL.exists():
        return {}
    recs = {}
    with JSONL.open(encoding="utf-8") as f:
        for line in f:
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


def write_jsonl(recs):
    rows = sorted(recs.values(), key=lambda r: (r.get("year") or "", r["id"]))
    tmp = JSONL.with_suffix(".jsonl.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, JSONL)
    return rows


def save(recs, changed_ids=None, removed_ids=()):
    """Write the JSONL, then bring the database up to date: an upsert of the changed records when the database is
    current, otherwise a full rebuild."""
    db_current = DB.exists() and JSONL.exists() and DB.stat().st_mtime >= JSONL.stat().st_mtime
    rows = write_jsonl(recs)
    if changed_ids is not None and db_current:
        upsert(recs, changed_ids, removed_ids)
    else:
        build_db(rows)


# ---------- database ----------

SCHEMA = """
    create table papers (id text primary key, title text, authors text, year text, venue text, arxiv text, doi text,
                         urls text, summary text, findings text, tags text, added text);
    create virtual table papers_fts using fts5(title, authors, summary, findings, tags, content='papers', content_rowid='rowid');
    create table paper_tags (paper_id text, tag text);
    create index paper_tags_tag on paper_tags(tag);
    create index paper_tags_paper on paper_tags(paper_id);"""


def _row(r):
    return [r["id"], r["title"], "; ".join(r["authors"]), r["year"], r["venue"], r["arxiv"], r["doi"],
            json.dumps(r["urls"]), r["summary"], json.dumps(r["findings"], ensure_ascii=False), ", ".join(r["tags"]),
            r["added"]]


def build_db(rows=None):
    """Build papers.sqlite into a temp file and swap it in, so a reader never sees a half-built database."""
    if rows is None:
        rows = list(load().values())
    tmp = DB.with_suffix(".sqlite.tmp")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    for r in rows:
        con.execute("insert into papers values (?,?,?,?,?,?,?,?,?,?,?,?)", _row(r))
        con.executemany("insert into paper_tags values (?,?)", [(r["id"], t) for t in r["tags"]])
    con.execute("insert into papers_fts(papers_fts) values ('rebuild')")
    con.commit()
    con.close()
    os.replace(tmp, DB)


def _delete_db_row(con, pid):
    old = con.execute("select rowid, title, authors, summary, findings, tags from papers where id = ?", (pid,)).fetchone()
    if old:
        con.execute("insert into papers_fts(papers_fts, rowid, title, authors, summary, findings, tags) "
                    "values ('delete', ?, ?, ?, ?, ?, ?)", old)
        con.execute("delete from papers where id = ?", (pid,))
        con.execute("delete from paper_tags where paper_id = ?", (pid,))


def upsert(recs, ids, removed_ids=()):
    con = sqlite3.connect(DB)
    with con:
        for pid in set(ids) | set(removed_ids):
            _delete_db_row(con, pid)
        for pid in ids:
            r = recs[pid]
            cur = con.execute("insert into papers values (?,?,?,?,?,?,?,?,?,?,?,?)", _row(r))
            con.execute("insert into papers_fts(rowid, title, authors, summary, findings, tags) values (?,?,?,?,?,?)",
                        [cur.lastrowid, r["title"], "; ".join(r["authors"]), r["summary"],
                         json.dumps(r["findings"], ensure_ascii=False), ", ".join(r["tags"])])
            con.executemany("insert into paper_tags values (?,?)", [(pid, t) for t in r["tags"]])
    con.close()
    os.utime(DB)  # 让数据库的修改时间晚于 JSONL，ensure_db 就不会再重建


def ensure_db():
    """Rebuild papers.sqlite when it is missing or older than papers.jsonl (e.g. after a git pull). Returns True if built."""
    if not DB.exists() or (JSONL.exists() and JSONL.stat().st_mtime > DB.stat().st_mtime):
        build_db()
        return True
    return False


def connect(readonly=False):
    ensure_db()
    if readonly:
        con = sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)
    else:
        con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


def row_to_record(row):
    d = dict(row)
    d["authors"] = [a for a in (d.get("authors") or "").split("; ") if a]
    d["tags"] = [t for t in (d.get("tags") or "").split(", ") if t]
    d["urls"] = json.loads(d.get("urls") or "[]")
    d["findings"] = json.loads(d.get("findings") or "[]")
    return d


def fts_query(text):
    """Quote every word for FTS5 (so punctuation is safe) and let the last word match as a prefix."""
    words = [w.replace('"', "") for w in text.split()]
    words = [w for w in words if w]
    if not words:
        return ""
    parts = ['"%s"' % w for w in words]
    parts[-1] += "*"
    return " ".join(parts)


def search(con, q="", tag="", year="", sort="relevance", page=1, page_size=25, hidden_tags=(), issue=""):
    """Returns {"total", "hidden", "page", "pages", "results": [record + "snippet"]}."""
    where, args = [], []
    match = fts_query(q)
    if match:
        where.append("p.rowid in (select rowid from papers_fts where papers_fts match ?)")
        args.append(match)
    if tag:
        where.append("p.id in (select paper_id from paper_tags where tag = ?)")
        args.append(tag)
    if year == "none":
        where.append("p.year = ''")
    elif year:
        where.append("p.year = ?")
        args.append(str(year))
    if issue in LINT_SQL:
        where.append(lint_condition(issue))
    hide = [h for h in hidden_tags if h and h != tag]
    base_where = list(where)
    if hide:
        where.append("p.id not in (select paper_id from paper_tags where tag in (%s))" % ",".join("?" * len(hide)))
    cond = (" where " + " and ".join(where)) if where else ""
    total = con.execute("select count(*) from papers p" + cond, args + hide).fetchone()[0]
    hidden = 0
    if hide:
        bc = (" where " + " and ".join(base_where)) if base_where else ""
        hidden = con.execute("select count(*) from papers p" + bc, args).fetchone()[0] - total

    order = {
        "newest": "p.year = '', p.year desc, p.added desc, p.title",
        "oldest": "p.year = '', p.year asc, p.title",
        "title": "p.title = '', lower(p.title)",
        "added": "p.added desc, p.year desc, p.title",
    }.get(sort)
    page_size = max(1, min(500, int(page_size)))
    pages = max(1, -(-total // page_size))
    page = max(1, min(int(page), pages))
    if match:
        # 有关键词时用 FTS 的 rank，并取摘要片段做高亮（\x02 \x03 由前端转成 <mark>）
        sql = ("select p.*, snippet(papers_fts, 2, char(2), char(3), '…', 28) as snippet, f.rank as rnk "
               "from papers_fts f join papers p on p.rowid = f.rowid " + cond.replace("p.rowid in (select rowid from papers_fts where papers_fts match ?)", "papers_fts match ?")
               + " order by " + (order or "rnk") + " limit ? offset ?")
    else:
        sql = "select p.*, '' as snippet from papers p" + cond + " order by " + (order or "p.year = '', p.year desc, p.added desc, p.title") + " limit ? offset ?"
    rows = con.execute(sql, args + hide + [page_size, (page - 1) * page_size]).fetchall()
    results = []
    for row in rows:
        d = row_to_record(row)
        d.pop("rnk", None)
        results.append(d)
    return {"total": total, "hidden": hidden, "page": page, "pages": pages, "page_size": page_size, "results": results}


def get(con, pid):
    row = con.execute("select * from papers where id = ?", (pid,)).fetchone()
    return row_to_record(row) if row else None


def find(ref):
    ref = ref.lower().strip()
    return [r for r in load().values()
            if ref in (r["id"], r["arxiv"].lower(), r["doi"].lower()) or (ref and ref in norm_title(r["title"]))]


def tag_counts(con, hidden_tags=()):
    return [(t, n) for t, n in con.execute("select tag, count(*) c from paper_tags group by tag order by c desc, tag")]


def year_counts(con):
    return [(y, n) for y, n in con.execute("select year, count(*) from papers group by year order by year = '', year desc")]


def lint(con):
    """{issue: count} for every data-quality check."""
    return {name: con.execute("select count(*) from papers p where " + lint_condition(name)).fetchone()[0]
            for name in LINT_SQL}


def lint_ids(con, issue, limit=10):
    return [r[0] for r in con.execute("select id from papers p where " + lint_condition(issue) + " order by id limit ?", (limit,))]


def stats(con):
    return {
        "total": con.execute("select count(*) from papers").fetchone()[0],
        "years": year_counts(con),
        "tags": tag_counts(con)[:40],
        "lint": lint(con),
    }


# ---------- writing ----------

def add(items, on_skip=None):
    """Add or merge records. Returns {"new": n, "merged": n, "total": n, "ids": [...]}."""
    recs = load()
    n_new, ids = 0, []
    for it in items:
        r = clean(it)
        if not (r["title"] or r["doi"] or r["arxiv"]):
            if on_skip:
                on_skip(it)
            continue
        if r["id"] in recs:
            merge(recs[r["id"]], r)
        else:
            recs[r["id"]] = r
            n_new += 1
        ids.append(r["id"])
    if ids:
        save(recs, changed_ids=set(ids))
    return {"new": n_new, "merged": len(ids) - n_new, "total": len(recs), "ids": ids}


def update(pid, fields):
    """Replace the given fields of one record (an edit, unlike add, which only fills gaps). If the identity changes
    (e.g. a DOI was added) the record moves to its new id, merging with any record already there."""
    recs = load()
    if pid not in recs:
        raise KeyError(pid)
    r = dict(recs[pid])
    for f in FIELDS:
        if f in fields and f not in ("id", "added"):
            r[f] = fields[f]
    r = clean(r)
    removed = ()
    if r["id"] != pid:
        del recs[pid]
        removed = (pid,)
        if r["id"] in recs:
            r = merge(recs[r["id"]], r)
    if not (r["title"] or r["doi"] or r["arxiv"]):
        raise ValueError("record needs a title, DOI or arXiv id")
    recs[r["id"]] = r
    save(recs, changed_ids={r["id"]}, removed_ids=removed)
    return r


# ---------- BibTeX ----------

def _bib_escape(s):
    return re.sub(r"([&%$#_{}])", r"\\\1", s or "")


def bibtex(r):
    first = (r["authors"][0] if r["authors"] else "anon").replace(",", " ").split()
    last = re.sub(r"[^A-Za-z]", "", first[-1] if first else "anon") or "anon"
    word = next((w for w in re.findall(r"[A-Za-z]+", r["title"] or "") if len(w) > 3), "paper")
    bkey = f"{last.lower()}{r['year'] or ''}{word.lower()}"
    kind = "article" if r.get("doi") or r.get("venue") else "misc"
    fields = [("title", "{" + _bib_escape(r["title"]) + "}"), ("author", _bib_escape(" and ".join(r["authors"]))),
              ("year", r["year"])]
    if r.get("venue"):
        fields.append(("journal" if kind == "article" else "howpublished", _bib_escape(r["venue"])))
    if r.get("doi"):
        fields.append(("doi", r["doi"]))
    if r.get("arxiv"):
        fields += [("eprint", r["arxiv"]), ("archivePrefix", "arXiv")]
    url = (r.get("urls") or [""])[0] or (f"https://arxiv.org/abs/{r['arxiv']}" if r.get("arxiv") else "")
    if url:
        fields.append(("url", url))
    body = ",\n".join(f"  {k} = {{{v}}}" for k, v in fields if v)
    return f"@{kind}{{{bkey},\n{body}\n}}"


# ---------- enrich (network, opt-in) ----------

USER_AGENT = "paper-library/1.0 (local research notes tool)"
ATOM = "{http://www.w3.org/2005/Atom}"


def parse_arxiv_atom(xml_text):
    """{arxiv id (no version): {"title", "authors", "year"}} from an arXiv API Atom response."""
    out = {}
    for e in ET.fromstring(xml_text).iter(ATOM + "entry"):
        aid = (e.findtext(ATOM + "id") or "").rsplit("/abs/", 1)[-1]
        aid = re.sub(r"v\d+$", "", aid)
        if not aid:
            continue
        out[aid.lower()] = {
            "title": " ".join((e.findtext(ATOM + "title") or "").split()),
            "authors": [" ".join((a.findtext(ATOM + "name") or "").split()) for a in e.findall(ATOM + "author")],
            "year": (e.findtext(ATOM + "published") or "")[:4],
        }
    return out


def parse_crossref(data):
    m = data.get("message", {})
    parts = (m.get("issued") or m.get("published") or {}).get("date-parts") or [[None]]
    year = str(parts[0][0]) if parts and parts[0] and parts[0][0] else ""
    return {
        "title": " ".join((m.get("title") or [""])[0].split()),
        "authors": [" ".join(x for x in (a.get("given"), a.get("family")) if x) for a in m.get("author") or []],
        "year": year,
        "venue": (m.get("container-title") or [""])[0],
    }


def _fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8")


def enrich(limit=50, dry_run=False, log=print, t=None):
    """Fill empty title/authors/year/venue from arXiv (by arXiv id) and Crossref (by DOI). Never overwrites."""
    t = t or i18n.Translator()
    recs = load()
    need = [r for r in recs.values() if (r["arxiv"] or r["doi"]) and not (r["year"] and r["authors"] and r["title"])]
    need = need[:limit]
    log(t("cli.enrich_checking", n=len(need)))
    found = {}
    arx = [r for r in need if r["arxiv"]]
    for i in range(0, len(arx), 50):
        batch = [re.sub(r"v\d+$", "", r["arxiv"]) for r in arx[i:i + 50]]
        try:
            meta = parse_arxiv_atom(_fetch("https://export.arxiv.org/api/query?max_results=50&id_list=" + ",".join(batch)))
        except Exception as e:  # noqa: BLE001 - report and keep going
            log(t("cli.enrich_failed", id="arXiv", err=e))
            continue
        for r in arx[i:i + 50]:
            m = meta.get(re.sub(r"v\d+$", "", r["arxiv"].lower()))
            if m:
                found[r["id"]] = m
        time.sleep(3)  # arXiv 要求请求间隔约 3 秒
    for r in need:
        if r["id"] in found or not r["doi"]:
            continue
        try:
            found[r["id"]] = parse_crossref(json.loads(_fetch("https://api.crossref.org/works/" + urllib.parse.quote(r["doi"]))))
        except Exception as e:  # noqa: BLE001
            log(t("cli.enrich_failed", id=r["id"], err=e))
        time.sleep(1)
    changed = set()
    for pid, m in found.items():
        r = recs[pid]
        filled = [f for f in ("title", "authors", "year", "venue") if not r.get(f) and m.get(f)]
        for f in filled:
            r[f] = m[f]
        if filled:
            changed.add(pid)
            log(f"  {pid}: " + ", ".join(filled))
    if dry_run:
        log(t("cli.enrich_dry"))
    elif changed:
        save(recs, changed_ids=changed)
    log(t("cli.enrich_done", n=len(changed)))
    return changed


# ---------- sync from a private library ----------

def private_record(r, filt):
    """A record is private if one of its projects contains a private project name or a block word, or if it has a
    private tag."""
    words = [w.lower() for w in filt.get("private_projects", []) + filt.get("block_words", [])]
    tags = {t.lower() for t in filt.get("private_tags", [])}
    if any(any(w in (p or "").lower() for w in words) for p in r.get("projects") or []):
        return True
    return bool(tags & {(t or "").lower() for t in r.get("tags") or []})


def sync_items(lines, filt):
    """Public items from a private JSONL. Returns (items, dropped)."""
    red = re.compile("|".join(map(re.escape, filt["redact_words"])), re.I) if filt.get("redact_words") else None
    items, dropped = [], 0
    for line in lines:
        if not line.strip():
            continue
        r = json.loads(line)
        if private_record(r, filt):
            dropped += 1
            continue
        it = {f: r.get(f) for f in ("title", "authors", "year", "venue", "arxiv", "doi", "urls", "summary", "findings", "tags")}
        if red:  # personal words (your name, paths, private projects) never leave your machine
            it["summary"] = "" if red.search(str(it.get("summary") or "")) else it.get("summary")
            it["findings"] = [f for f in it.get("findings") or [] if not red.search(str(f))]
            it["tags"] = [g for g in it.get("tags") or [] if not red.search(str(g))]
        items.append(it)
    return items, dropped


# ---------- CLI ----------

def _lang_from_argv(argv):
    for i, a in enumerate(argv):
        if a == "--lang" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--lang="):
            return a.split("=", 1)[1]
    return None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    t = i18n.Translator(_lang_from_argv(argv))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", help=t("cli.help.lang", langs=", ".join(i18n.available_languages())))
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help=t("cli.help.add"))
    a.add_argument("--json")
    for f in ("title", "authors", "year", "venue", "arxiv", "doi", "url", "summary", "tags"):
        a.add_argument("--" + f)
    a.add_argument("--finding", action="append", default=[])
    s = sub.add_parser("search", help=t("cli.help.search"))
    s.add_argument("query", nargs="?", default="")
    s.add_argument("-n", type=int, default=15)
    s.add_argument("--tag", default="")
    s.add_argument("--year", default="")
    s.add_argument("--sort", choices=SORTS, default="relevance")
    sh = sub.add_parser("show", help=t("cli.help.show"))
    sh.add_argument("ref")
    b = sub.add_parser("bibtex", help=t("cli.help.bibtex"))
    b.add_argument("ref", nargs="?")
    b.add_argument("--all", action="store_true")
    b.add_argument("--tag", default="")
    b.add_argument("--query", default="")
    b.add_argument("-o", "--output")
    sub.add_parser("stats", help=t("cli.help.stats"))
    li = sub.add_parser("lint", help=t("cli.help.lint"))
    li.add_argument("--issue", choices=sorted(LINT_SQL))
    en = sub.add_parser("enrich", help=t("cli.help.enrich"))
    en.add_argument("--limit", type=int, default=50)
    en.add_argument("--dry-run", action="store_true")
    sub.add_parser("rebuild", help=t("cli.help.rebuild"))
    q = sub.add_parser("sql", help=t("cli.help.sql"))
    q.add_argument("query")
    sy = sub.add_parser("sync", help=t("cli.help.sync"))
    sy.add_argument("source")
    sy.add_argument("--filters")
    x = ap.parse_args(argv)

    if x.cmd == "add":
        if x.json:
            data = json.loads(Path(x.json[1:] if x.json.startswith("@") else x.json).read_text(encoding="utf-8"))
            items = data if isinstance(data, list) else [data]
        else:
            items = [{"title": x.title, "authors": x.authors, "year": x.year, "venue": x.venue, "arxiv": x.arxiv,
                      "doi": x.doi, "urls": [x.url] if x.url else [], "summary": x.summary, "findings": x.finding,
                      "tags": x.tags or ""}]
        res = add(items, on_skip=lambda it: print(t("cli.skipped_no_id"), file=sys.stderr))
        print(t("cli.added", new=res["new"], merged=res["merged"], total=res["total"]))
    elif x.cmd == "rebuild":
        build_db()
        print(t("cli.rebuilt", name=DB.name))
    elif x.cmd == "search":
        con = connect(readonly=True)
        res = search(con, x.query, tag=x.tag, year=x.year, sort=x.sort, page_size=x.n)
        for r in res["results"]:
            print(f"{r['year'] or '----'}  {r['title']}  [{r['id']}]")
        if not res["results"]:
            print(t("cli.no_results"))
        elif res["total"] > len(res["results"]):
            print(t("cli.more_results", shown=len(res["results"]), total=res["total"]))
    elif x.cmd == "show":
        hits = find(x.ref)
        print(json.dumps(hits[:3], indent=1, ensure_ascii=False) if hits else t("cli.not_found"))
    elif x.cmd == "bibtex":
        if x.ref:
            recs = find(x.ref)[:1]
        else:
            con = connect(readonly=True)
            recs = search(con, x.query, tag=x.tag, page_size=500 if not x.all else 100000)["results"] if (x.all or x.tag or x.query) else []
        if not recs:
            print(t("cli.not_found"))
            return 1
        text = "\n\n".join(bibtex(r) for r in recs) + "\n"
        if x.output:
            Path(x.output).write_text(text, encoding="utf-8")
            print(t("cli.export_done", n=len(recs), path=x.output))
        else:
            print(text, end="")
    elif x.cmd == "stats":
        con = connect(readonly=True)
        st = stats(con)
        print(t("cli.papers", n=st["total"]))
        print(t("cli.top_tags"))
        for tag, n in st["tags"][:15]:
            label = t.tag(tag)
            print(f"  {n:>5}  {tag}" + (f"  ({label})" if label != tag else ""))
    elif x.cmd == "lint":
        con = connect(readonly=True)
        if x.issue:
            for pid in lint_ids(con, x.issue, limit=100000):
                print(pid)
            return 0
        counts = lint(con)
        print(t("cli.lint_header", n=con.execute("select count(*) from papers").fetchone()[0]))
        for name, n in counts.items():
            print(f"  {n:>5}  {t('issue.' + name)}")
            if n:
                print("         " + t("cli.lint_examples", ids=", ".join(lint_ids(con, name, 3))))
        print(t("cli.lint_more"))
    elif x.cmd == "enrich":
        enrich(limit=x.limit, dry_run=x.dry_run, t=t)
    elif x.cmd == "sql":
        con = connect(readonly=True)
        con.row_factory = None
        try:
            for row in con.execute(x.query):
                print(row)
        except sqlite3.OperationalError as e:
            print(f"{e}\n{t('cli.sql_readonly')}" if "readonly" in str(e) else e, file=sys.stderr)
            return 1
    elif x.cmd == "sync":
        filt = json.loads(Path(x.filters).read_text(encoding="utf-8")) if x.filters else {}
        with Path(x.source).open(encoding="utf-8") as f:
            items, dropped = sync_items(f, filt)
        print(t("cli.private_dropped", n=dropped))
        res = add(items, on_skip=lambda it: print(t("cli.skipped_no_id"), file=sys.stderr))
        print(t("cli.added", new=res["new"], merged=res["merged"], total=res["total"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
