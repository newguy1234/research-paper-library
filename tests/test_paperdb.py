"""Tests for paperdb.py. Each test works on a temporary copy of the data, never on the repository's own files."""
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

import paperdb

REPO = Path(__file__).resolve().parent.parent
SAMPLE = [
    {"title": "Lost in the Middle: How Language Models Use Long Contexts", "authors": "Nelson F. Liu; Kevin Lin",
     "year": "2023", "arxiv": "2307.03172v2", "summary": "Models use information at the start and end of long contexts best.",
     "findings": ["Accuracy drops for facts in the middle."], "tags": ["rag", "long-context-position"]},
    {"title": "A Watermark for Large Language Models", "authors": ["John Kirchenbauer"], "year": "2023",
     "doi": "https://doi.org/10.48550/ARXIV.2301.10226", "summary": "Green-list token watermark.", "tags": "watermark"},
    {"title": "Beam Dynamics in Accelerators", "year": "2014", "tags": ["ifmif-dones"]},
]


class TempData(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.saved = (paperdb.JSONL, paperdb.DB)
        paperdb.JSONL = self.tmp / "papers.jsonl"
        paperdb.DB = self.tmp / "papers.sqlite"

    def tearDown(self):
        paperdb.JSONL, paperdb.DB = self.saved
        shutil.rmtree(self.tmp)


class RecordTests(unittest.TestCase):
    def test_key_prefers_doi_then_arxiv_then_title(self):
        self.assertEqual(paperdb.key({"doi": "https://doi.org/10.1/ABC", "arxiv": "1"}), "doi:10.1/abc")
        self.assertEqual(paperdb.key({"arxiv": "arXiv:2307.03172v3"}), "arxiv:2307.03172")
        self.assertEqual(paperdb.key({"title": "Hello, World!"}), "title:hello world")

    def test_clean_normalises_lists_and_fields(self):
        r = paperdb.clean({"title": " T ", "authors": "A; B ;", "tags": "RAG, Eval", "urls": ["ftp://x", "https://y"],
                           "year": 2024})
        self.assertEqual(r["authors"], ["A", "B"])
        self.assertEqual(r["tags"], ["eval", "rag"])
        self.assertEqual(r["urls"], ["https://y"])
        self.assertEqual(r["year"], "2024")
        self.assertEqual(r["title"], "T")
        self.assertTrue(r["added"])
        self.assertEqual(set(r), set(paperdb.FIELDS))

    def test_merge_fills_gaps_and_never_overwrites(self):
        old = paperdb.clean({"title": "T", "year": "2020", "tags": ["a"], "findings": ["f1"]})
        new = paperdb.clean({"title": "T", "year": "2021", "venue": "V", "tags": ["b"], "findings": ["f1", "f2"]})
        m = paperdb.merge(old, new)
        self.assertEqual(m["year"], "2020")
        self.assertEqual(m["venue"], "V")
        self.assertEqual(m["tags"], ["a", "b"])
        self.assertEqual(m["findings"], ["f1", "f2"])

    def test_bibtex(self):
        b = paperdb.bibtex(paperdb.clean(SAMPLE[0]))
        self.assertTrue(b.startswith("@misc{liu2023lost,"))
        self.assertIn("eprint = {2307.03172v2}", b)
        self.assertIn("author = {Nelson F. Liu and Kevin Lin}", b)
        self.assertIn("@article", paperdb.bibtex(paperdb.clean(SAMPLE[1])))

    def test_fts_query_is_safe(self):
        self.assertEqual(paperdb.fts_query('lost "in" mid'), '"lost" "in" "mid"*')
        self.assertEqual(paperdb.fts_query("   "), "")


class DatabaseTests(TempData):
    def test_add_builds_db_and_searches(self):
        res = paperdb.add(SAMPLE)
        self.assertEqual((res["new"], res["merged"], res["total"]), (3, 0, 3))
        con = paperdb.connect(readonly=True)
        hits = paperdb.search(con, "middle")
        self.assertEqual(hits["total"], 1)
        self.assertEqual(hits["results"][0]["id"], "arxiv:2307.03172")
        self.assertIn("\x02", hits["results"][0]["snippet"] + "\x02")  # snippet column exists
        self.assertEqual(paperdb.search(con, "mid")["total"], 1)  # prefix match on the last word
        self.assertEqual(paperdb.search(con, "", tag="watermark")["total"], 1)
        self.assertEqual(paperdb.search(con, "", year="2014")["total"], 1)

    def test_hidden_tags_and_counts(self):
        paperdb.add(SAMPLE)
        con = paperdb.connect(readonly=True)
        res = paperdb.search(con, "", hidden_tags=["ifmif-dones"])
        self.assertEqual((res["total"], res["hidden"]), (2, 1))
        # filtering by the hidden tag itself shows those papers
        self.assertEqual(paperdb.search(con, "", tag="ifmif-dones", hidden_tags=["ifmif-dones"])["total"], 1)

    def test_sort_and_paging(self):
        paperdb.add(SAMPLE)
        con = paperdb.connect(readonly=True)
        res = paperdb.search(con, "", sort="oldest", page_size=2, page=2)
        self.assertEqual((res["pages"], res["page"], len(res["results"])), (2, 2, 1))
        self.assertEqual(paperdb.search(con, "", sort="oldest")["results"][0]["year"], "2014")

    def test_merge_on_add_upserts_db(self):
        paperdb.add(SAMPLE)
        res = paperdb.add([{"arxiv": "2307.03172", "tags": ["key-paper"], "findings": ["New finding about zebras."]}])
        self.assertEqual((res["new"], res["merged"]), (0, 1))
        con = paperdb.connect(readonly=True)
        self.assertEqual(paperdb.search(con, "zebras")["total"], 1)
        self.assertEqual(paperdb.search(con, "", tag="key-paper")["total"], 1)
        self.assertEqual(con.execute("select count(*) from papers").fetchone()[0], 3)

    def test_update_replaces_and_rekeys(self):
        paperdb.add(SAMPLE)
        r = paperdb.update("title:beam dynamics in accelerators", {"arxiv": "1410.7991", "summary": "Space charge."})
        self.assertEqual(r["id"], "arxiv:1410.7991")
        recs = paperdb.load()
        self.assertNotIn("title:beam dynamics in accelerators", recs)
        con = paperdb.connect(readonly=True)
        self.assertEqual(paperdb.search(con, "space charge")["results"][0]["id"], "arxiv:1410.7991")
        self.assertEqual(con.execute("select count(*) from papers").fetchone()[0], 3)
        with self.assertRaises(KeyError):
            paperdb.update("nope", {})

    def test_db_rebuilt_when_missing_or_stale(self):
        paperdb.add(SAMPLE)
        paperdb.DB.unlink()
        self.assertTrue(paperdb.ensure_db())
        self.assertFalse(paperdb.ensure_db())
        self.assertEqual(paperdb.connect().execute("select count(*) from papers").fetchone()[0], 3)

    def test_readonly_connection(self):
        paperdb.add(SAMPLE)
        con = paperdb.connect(readonly=True)
        with self.assertRaises(sqlite3.OperationalError):
            con.execute("delete from papers")

    def test_lint(self):
        paperdb.add(SAMPLE + [{"title": "Future", "year": "2999"}])
        counts = paperdb.lint(paperdb.connect(readonly=True))
        self.assertEqual(counts["future_year"], 1)
        self.assertEqual(counts["missing_authors"], 2)
        self.assertEqual(counts["no_links"], 2)
        self.assertEqual(set(counts), set(paperdb.LINT_SQL))

    def test_sync_filters_private_records(self):
        lines = [json.dumps(r) for r in (
            {"title": "Public", "summary": "fine", "findings": ["ok", "mentions Jiashan"], "projects": ["open"]},
            {"title": "Secret", "projects": ["SecretProj"]},
            {"title": "Tagged", "tags": ["private"]},
            {"title": "Blocked", "projects": ["has-blockword"]},
            {"title": "Redacted", "summary": "by jiashan", "tags": ["x"]})]
        filt = {"private_projects": ["secretproj"], "private_tags": ["private"], "block_words": ["blockword"],
                "redact_words": ["Jiashan"]}
        items, dropped = paperdb.sync_items(lines, filt)
        self.assertEqual(dropped, 3)
        self.assertEqual([i["title"] for i in items], ["Public", "Redacted"])
        self.assertEqual(items[0]["findings"], ["ok"])
        self.assertEqual(items[1]["summary"], "")

    def test_real_data_loads(self):
        shutil.copy(REPO / "papers.jsonl", paperdb.JSONL)
        recs = paperdb.load()
        self.assertGreater(len(recs), 1000)
        for pid, r in recs.items():
            self.assertEqual(pid, r["id"])
        paperdb.build_db()
        con = paperdb.connect(readonly=True)
        self.assertEqual(con.execute("select count(*) from papers").fetchone()[0], len(recs))


class EnrichParsingTests(unittest.TestCase):
    def test_parse_arxiv_atom(self):
        xml = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2307.03172v3</id>
        <published>2023-07-06T17:54:11Z</published><title>Lost in the
        Middle</title><author><name>Nelson F. Liu</name></author><author><name>Kevin Lin</name></author></entry></feed>"""
        m = paperdb.parse_arxiv_atom(xml)
        self.assertEqual(m["2307.03172"], {"title": "Lost in the Middle", "authors": ["Nelson F. Liu", "Kevin Lin"], "year": "2023"})

    def test_parse_crossref(self):
        m = paperdb.parse_crossref({"message": {"title": ["A  Title"], "author": [{"given": "Ann", "family": "Lee"}],
                                                "issued": {"date-parts": [[2021, 5]]}, "container-title": ["J. Things"]}})
        self.assertEqual(m, {"title": "A Title", "authors": ["Ann Lee"], "year": "2021", "venue": "J. Things"})


if __name__ == "__main__":
    unittest.main()
