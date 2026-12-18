"""Translations and user settings, shared by the CLI (paperdb.py) and the desktop app (app.py). Standard library only.

Strings live in locales/<code>.json, one flat {"key": "text"} map per language. To add a language, copy
locales/en.json to locales/<code>.json, translate the values and set "_language_name". Missing keys fall back to English.

Language is chosen in this order: the PAPERLIB_LANG environment variable, the saved setting ("language" in
settings.json), then the system locale ("auto").
"""
import json
import locale
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCALES = HERE / "locales"
DEFAULT_LANG = "en"
DEFAULT_SETTINGS = {"language": "auto", "theme": "system", "page_size": 25, "translate_tags": True}


def settings_dir():
    # macOS 用 Application Support，其他系统用 ~/.config
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Paper Library"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "paper-library"


def settings_path():
    override = os.environ.get("PAPERLIB_SETTINGS")
    return Path(override) if override else settings_dir() / "settings.json"


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    try:
        s.update(json.loads(settings_path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return s


def save_settings(changes):
    s = load_settings()
    for k, v in changes.items():
        if k in DEFAULT_SETTINGS:
            s[k] = v
    s["page_size"] = max(5, min(200, int(s.get("page_size") or 25)))
    if s["language"] != "auto" and s["language"] not in available_languages():
        s["language"] = "auto"
    p = settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding="utf-8")
    return s


_cache = {}


def catalog(code):
    if code not in _cache:
        try:
            _cache[code] = json.loads((LOCALES / f"{code}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _cache[code] = {}
    return _cache[code]


def available_languages():
    """{code: native name}, English first."""
    out = {}
    for p in sorted(LOCALES.glob("*.json"), key=lambda p: (p.stem != DEFAULT_LANG, p.stem)):
        out[p.stem] = catalog(p.stem).get("_language_name", p.stem)
    return out


def system_language():
    langs = available_languages()
    candidates = [os.environ.get(v, "") for v in ("LC_ALL", "LC_MESSAGES", "LANG")]
    try:
        candidates.append(locale.getlocale()[0] or "")
    except ValueError:
        pass
    for c in candidates:
        c = c.split(".")[0].replace("_", "-")
        if not c or c in ("C", "POSIX"):
            continue
        if c in langs:
            return c
        base = c.split("-")[0].lower()
        if base == "zh":
            # 繁体地区暂时也用简体，等有 zh-TW 文件后自动匹配上面的精确代码
            return "zh-CN" if "zh-CN" in langs else DEFAULT_LANG
        for code in langs:
            if code.split("-")[0].lower() == base:
                return code
    return DEFAULT_LANG


def resolve_language(choice=None):
    choice = choice or os.environ.get("PAPERLIB_LANG") or load_settings().get("language", "auto")
    if choice == "auto":
        return system_language()
    return choice if choice in available_languages() else DEFAULT_LANG


class Translator:
    def __init__(self, lang=None):
        self.lang = resolve_language(lang)
        self.strings = dict(catalog(DEFAULT_LANG))
        self.strings.update(catalog(self.lang))

    def __call__(self, key, **kw):
        text = self.strings.get(key, key)
        try:
            return text.format(**kw) if kw else text
        except (KeyError, IndexError, ValueError):
            return text

    def tag(self, tag):
        """Tag label in this language (tags stay English in the data; only the label changes)."""
        return self.strings.get("tag." + tag, tag)

    def ui_strings(self):
        return {k: v for k, v in self.strings.items() if not k.startswith("cli.")}
