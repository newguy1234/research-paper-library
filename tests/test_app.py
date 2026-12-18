"""Starts app.py's server on a free port with temporary data and settings, and calls the JSON API."""
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import app
import paperdb
from tests.test_paperdb import SAMPLE


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.env = mock.patch.dict(os.environ, {"PAPERLIB_SETTINGS": str(cls.tmp / "settings.json"), "PAPERLIB_LANG": ""})
        cls.env.start()
        cls.saved = (paperdb.JSONL, paperdb.DB)
        paperdb.JSONL, paperdb.DB = cls.tmp / "papers.jsonl", cls.tmp / "papers.sqlite"
        paperdb.add(SAMPLE)
        app.Handler.log_message = lambda *a: None
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        paperdb.JSONL, paperdb.DB = cls.saved
        cls.env.stop()
        shutil.rmtree(cls.tmp)

    def call(self, path, body=None, headers=None):
        h = {"Content-Type": "application/json"} if body is not None else {}
        h.update(headers or {})
        req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(), headers=h)
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read().decode())

    def test_static_and_ping(self):
        with urllib.request.urlopen(self.base + "/", timeout=5) as r:
            self.assertIn(b'data-i18n="ui.app_title"', r.read())
        self.assertEqual(self.call("/api/ping"), {"app": "paper-library"})

    def test_search_hides_tags_by_default(self):
        res = self.call("/api/search?q=")
        self.assertEqual(res["hidden"], 1)
        self.assertEqual(self.call("/api/search?show_hidden=1")["total"], res["total"] + 1)
        self.assertEqual(self.call("/api/search?tag=ifmif-dones")["total"], 1)
        self.assertEqual(self.call("/api/search?q=watermark")["results"][0]["title"], "A Watermark for Large Language Models")

    def test_paper_and_bibtex(self):
        r = self.call("/api/paper?id=arxiv%3A2307.03172")
        self.assertTrue(r["bibtex"].startswith("@misc{liu2023"))
        self.assertEqual(self.call("/api/bibtex?tag=watermark")["count"], 1)

    def test_settings_and_i18n(self):
        p = self.call("/api/settings", {"language": "zh-CN"})
        self.assertEqual(p["language"], "zh-CN")
        self.assertEqual(self.call("/api/i18n?lang=zh-CN")["strings"]["ui.app_title"], "论文库")
        self.call("/api/settings", {"language": "auto"})

    def test_add_and_update(self):
        res = self.call("/api/add", {"title": "Tiny Test Paper", "authors": "X Y", "tags": "rag"})
        self.assertEqual(res["new"], 1)
        r = self.call("/api/update", {"id": res["record"]["id"], "fields": {"year": "2020"}})["record"]
        self.assertEqual(r["year"], "2020")

    def test_rejects_cross_site_and_bad_requests(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/settings", {"language": "en"}, {"Origin": "http://evil.example"})
        self.assertEqual(e.exception.code, 403)
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/add", {"summary": "no id"})
        self.assertEqual(e.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(self.base + "/../app.py", timeout=5)
        self.assertEqual(e.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
