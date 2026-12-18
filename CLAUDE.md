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

## Done
| File | What it does |
|---|---|
| `i18n.py` | Settings (`~/Library/Application Support/Paper Library/settings.json`, override `PAPERLIB_SETTINGS`; keys `language`, `theme`, `page_size`, `translate_tags`, `hidden_tags` – validated on save), language resolution (`PAPERLIB_LANG` → saved setting → macOS `AppleLanguages` → `LANG`), `Translator`. |
| `locales/en.json`, `locales/zh-CN.json` | `ui.*`, `cli.*`, `issue.*` (data-quality check names), `tag.*` (zh only; ~140 tag labels). |
| `paperdb.py` | Library + CLI. `connect()`/`ensure_db()` rebuild the DB when missing or older than the JSONL (atomic temp-file swap); `add`/`update` write the JSONL then upsert the DB incrementally; `search()` (FTS prefix match, snippets, tag/year/issue filters, hidden tags, sorts, paging); `lint` (`LINT_SQL`), `bibtex`, `enrich` (arXiv/Crossref, opt-in network), `sync_items`. Global `--lang`; `sql` is read-only. `PAPERLIB_DATA_DIR` points at another data folder. |
| `app.py` | `http.server` on 127.0.0.1; single instance via `app.json` next to the settings file; idle exit 2 min after the last heartbeat; rejects cross-origin/foreign-Host requests and non-JSON POSTs. Endpoints: ping, heartbeat, settings, i18n, search, paper, tags, stats, bibtex, add, update. |
| `web/` | `index.html`, `app.js`, `style.css`, `icon.svg`. All text via `data-i18n*` attributes or `t()`; language/theme switch live. URL hash keeps the view. |
| `macos/build_app.sh` | Builds the .app (launcher reads the repo path from `Resources/repo_path`, finds a Python ≥3.9 with FTS5, runs `app.py` in the background, logs to `~/Library/Logs/Paper Library.log`); localized name 论文库; installs to `~/Applications` and the Desktop. `macos/make_icon.py` → `AppIcon.icns`. |
| `tests/` | `test_paperdb.py`, `test_i18n.py` (key/placeholder parity, no English left in zh UI, web uses only known keys), `test_app.py` (live server on temp data). CI: `.github/workflows/tests.yml`. |
| `papers.sqlite` | No longer committed (git-ignored, rebuilt on first use). |

## Open ideas
- Data cleanup itself (the app's Overview → Data quality lists the records): 3 records have broken DOIs and no title
  (e.g. `doi:10.48550/arxiv`), 73 summaries are raw abstract dumps, 1 record has year 2027, "Lost in the Middle" exists
  as both a sparse `title:` record and a full one. Run `paperdb.py enrich` to fill years/authors from arXiv/Crossref.
- Exact-title duplicates are checked; near-duplicates (same normalized title prefix) are not.
- Optional machine translation of summaries for the Chinese UI (needs network/API; keep opt-in).
- Delete a record from the app (currently only by editing papers.jsonl).

## Verify before pushing
`python3 -m unittest discover tests`, run `python3 app.py`, check both languages in the browser, then
`git push -u origin jiashan/desktop-app-i18n`.
