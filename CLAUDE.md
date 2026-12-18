# CLAUDE.md — research-paper-library

## What this repo is
A research paper library: `papers.jsonl` (source of truth, 1,578 records), `papers.sqlite` (same records + FTS5 index,
rebuilt from the JSONL), and `paperdb.py` (CLI, standard library only). See README.md.

## Current branch: `jiashan/desktop-app-i18n`
Goal (from the owner, Jiashan):
1. A Mac app she can double-click from her Desktop (Apple Silicon, macOS).
2. Multi-language support, with a setting that makes the app fully Chinese (简体中文).
3. Improvements to the project, listed below.
4. Once it works, push this branch to GitHub (`newguy1234/research-paper-library`).

## Conventions
- Code, variable names, printed output and UI keys in English; comments may be in Chinese.
- Standard library only for the core and the app (no pip installs needed to run).
- Must run on Python 3.9+ (macOS `/usr/bin/python3` is 3.9). Avoid `match`, `X | Y` type hints, `tomllib`.
- Organise code into files by function; say which file each piece belongs in.

## Done so far
- `i18n.py`: settings (stored in `~/Library/Application Support/Paper Library/settings.json` on macOS,
  override with `PAPERLIB_SETTINGS`), language resolution (`PAPERLIB_LANG` env → saved setting → system locale),
  `Translator` with `t(key, **kw)`, `t.tag(tag)` for translated tag labels, and `ui_strings()` for the web UI.
  Loads `locales/<code>.json`; missing keys fall back to English.

## Still to do (planned layout)
| File | Purpose |
|---|---|
| `locales/en.json`, `locales/zh-CN.json` | Flat key→text maps. `_language_name` = native name. Keys: `ui.*` (web app), `cli.*` (CLI messages), `tag.*` (labels for common tags, e.g. `tag.watermark` → `水印`). Every UI string must be a key — the Chinese setting must leave no English UI text (paper titles/summaries stay in their original language). |
| `app.py` | Local web app: `http.server` on `127.0.0.1`, free port, opens the browser. JSON API: `GET /api/search?q=&tag=&year=&sort=&page=`, `GET /api/paper?id=`, `GET /api/stats`, `GET /api/tags`, `GET/POST /api/settings`, `GET /api/i18n?lang=`, `POST /api/add`, `GET /api/bibtex?id=`. Single instance (write port to settings dir; if already running, just open the browser). Exit after ~2 min with no heartbeat from the page. |
| `web/index.html` (+ `web/app.js`, `web/style.css`) | Search box, tag/year filters, results list, paper detail panel (links, findings, copy BibTeX), Add-paper form, Settings dialog: language (Auto / English / 简体中文), theme (system/light/dark), results per page, translate tag labels. Switching language re-renders without reload. |
| `macos/build_app.sh` | Builds `Paper Library.app` (Contents/Info.plist, Contents/MacOS/launcher, Contents/Resources/AppIcon.icns) pointing at this repo, copies it to `~/Applications` and puts it on the Desktop. The launcher must find a Python itself (GUI apps get no shell PATH): try `~/miniforge3/bin/python3`, `~/miniconda3/bin/python3`, `~/anaconda3/bin/python3`, `/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `/usr/bin/python3`; accept the first that is ≥3.9 and has SQLite FTS5; otherwise show an `osascript` dialog. Log to `~/Library/Logs/Paper Library.log`. |
| `macos/AppIcon.icns` | App icon (Pillow can write ICNS). |
| `paperdb.py` changes | Use `i18n.Translator` for CLI messages and add a global `--lang`; rebuild `papers.sqlite` automatically if missing; open the DB read-only for `sql` (`file:...?mode=ro`); compile the redact regex once in `sync`, not per record; document `block_words` in the filters format. |
| `tests/test_paperdb.py`, `tests/test_i18n.py` | `unittest`, using temp copies of the data. Check: key/merge/clean, search, every key in `en.json` exists in `zh-CN.json`, language fallback. |
| README.md | Section on the desktop app, languages and how to add one. |

## Improvement ideas found in review (not yet done)
- Data quality: 191 records have no year, 205 no authors, 208 no venue, 199 no URLs, 155 no summary; 73 summaries are raw
  "Abstract (from paper_reader digest)" text dumps (some several thousand characters) rather than notes; 1,443 have no findings.
  A `paperdb.py lint` command could report these, and `enrich` could fill year/authors from arXiv/Crossref.
- Some records are off-topic for an LLM-research library (e.g. 66 tagged `ifmif-dones`, particle-accelerator physics) —
  consider a collection/project field or filtering by default.
- `papers.sqlite` (4.7 MB binary) is committed but fully derived from the JSONL; every add rewrites it, which bloats git
  history. Consider git-ignoring it and building on first run (the app/CLI should rebuild when missing either way).
- Every `add` rebuilds the whole database; fine at 1.5k records, but an incremental upsert would scale better.
- `year` is a string, so sorting/filtering by range needs care; one record has year 2027.
- One duplicate title exists under two different ids.
- No tests or CI; a GitHub Action running the unittest suite would be cheap.
- Paper summaries are English only; a Chinese UI could offer optional machine translation of summaries later (needs
  network/API, so keep it opt-in).

## Verify before pushing
`python3 -m unittest discover tests`, run `python3 app.py`, check both languages in the browser, then
`git push -u origin jiashan/desktop-app-i18n`.
