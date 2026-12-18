"""Tests for i18n.py and the locale files."""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import i18n

REPO = Path(__file__).resolve().parent.parent
WEB = REPO / "web"


def keys(code):
    return set(json.loads((i18n.LOCALES / f"{code}.json").read_text(encoding="utf-8")))


class LocaleFileTests(unittest.TestCase):
    def test_every_english_key_is_translated(self):
        en = keys("en")
        for code in i18n.available_languages():
            missing = sorted(en - keys(code))
            self.assertEqual(missing, [], f"{code}.json is missing keys")

    def test_no_stray_keys(self):
        en = keys("en")
        for code in i18n.available_languages():
            stray = sorted(k for k in keys(code) - en if not k.startswith("tag."))
            self.assertEqual(stray, [], f"{code}.json has keys that en.json lacks")

    def test_placeholders_match(self):
        en = json.loads((i18n.LOCALES / "en.json").read_text(encoding="utf-8"))
        for code in i18n.available_languages():
            other = i18n.catalog(code)
            for k, v in en.items():
                if k in other:
                    self.assertEqual(set(re.findall(r"\{(\w+)", v)), set(re.findall(r"\{(\w+)", other[k])), f"{code}: {k}")

    def test_chinese_ui_has_no_english_left(self):
        zh = i18n.catalog("zh-CN")
        allowed = {"ui.link_arxiv", "ui.link_doi", "ui.link_pdf", "ui.unknown", "ui.count", "ui.field_doi"}
        for k, v in zh.items():
            if k.startswith("ui.") and k not in allowed:
                self.assertRegex(v, r"[\u4e00-\u9fff]", f"{k} looks untranslated: {v!r}")

    def test_web_uses_only_known_keys(self):
        en = keys("en")
        html = (WEB / "index.html").read_text(encoding="utf-8")
        js = (WEB / "app.js").read_text(encoding="utf-8")
        used = set(re.findall(r'data-i18n(?:-\w+)?="([\w.]+)"', html)) | set(re.findall(r'\bt\("([\w.]+)"\s*[,)]', js))
        self.assertTrue(used)
        self.assertEqual(sorted(used - en), [])

    def test_issue_names_cover_lint_checks(self):
        import paperdb
        en = keys("en")
        self.assertEqual([i for i in paperdb.LINT_SQL if "issue." + i not in en], [])


class TranslatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"PAPERLIB_SETTINGS": os.path.join(self.tmp.name, "s.json")})
        self.env.start()
        os.environ.pop("PAPERLIB_LANG", None)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_translate_and_format(self):
        t = i18n.Translator("zh-CN")
        self.assertEqual(t("cli.papers", n=3), "论文：3 篇")
        self.assertEqual(t.tag("watermark"), "水印")
        self.assertEqual(t.tag("some-unknown-tag"), "some-unknown-tag")
        self.assertNotIn("cli.papers", t.ui_strings())

    def test_missing_key_falls_back_to_english_then_key(self):
        with mock.patch.dict(i18n._cache, {"zh-CN": {"_language_name": "简体中文"}}):
            t = i18n.Translator("zh-CN")
            self.assertEqual(t("ui.save"), "Save")
        self.assertEqual(i18n.Translator("en")("no.such.key"), "no.such.key")

    def test_bad_format_args_do_not_crash(self):
        self.assertEqual(i18n.Translator("en")("cli.papers"), "papers: {n}")

    def test_language_resolution_order(self):
        self.assertEqual(i18n.resolve_language("zh-CN"), "zh-CN")
        self.assertEqual(i18n.resolve_language("xx-YY"), "en")
        i18n.save_settings({"language": "zh-CN"})
        self.assertEqual(i18n.resolve_language(), "zh-CN")
        with mock.patch.dict(os.environ, {"PAPERLIB_LANG": "en"}):
            self.assertEqual(i18n.resolve_language(), "en")

    def test_system_language_maps_chinese_variants(self):
        with mock.patch.object(i18n, "mac_languages", return_value=["zh-Hans-CN"]):
            self.assertEqual(i18n.system_language(), "zh-CN")
        with mock.patch.object(i18n, "mac_languages", return_value=[]), \
                mock.patch.dict(os.environ, {"LC_ALL": "", "LC_MESSAGES": "", "LANG": "zh_TW.UTF-8"}):
            self.assertEqual(i18n.system_language(), "zh-CN")
        with mock.patch.object(i18n, "mac_languages", return_value=["fr-FR"]), \
                mock.patch.dict(os.environ, {"LC_ALL": "", "LC_MESSAGES": "", "LANG": "C"}), \
                mock.patch("locale.getlocale", return_value=(None, None)):
            self.assertEqual(i18n.system_language(), "en")

    def test_save_settings_validates(self):
        s = i18n.save_settings({"page_size": "9999", "theme": "neon", "language": "xx", "hidden_tags": " A, b ,,",
                                "unknown": 1})
        self.assertEqual(s["page_size"], 200)
        self.assertEqual(s["theme"], "system")
        self.assertEqual(s["language"], "auto")
        self.assertEqual(s["hidden_tags"], ["a", "b"])
        self.assertNotIn("unknown", s)
        self.assertEqual(i18n.save_settings({"page_size": "abc"})["page_size"], 25)


if __name__ == "__main__":
    unittest.main()
