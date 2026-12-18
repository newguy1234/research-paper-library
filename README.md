# Research paper library

Papers read while working on hackathons and ML research: about LLM safety, prompt guards, AI-text detection and
attribution, retrieval-augmented generation, agents, and evaluation. Each record holds the paper's bibliographic data
plus my own reading notes: a one-paragraph summary and short findings, written only from what the paper says.

- `papers.jsonl` is the source of truth: one JSON record per line, easy to diff and review.
- `papers.sqlite` holds the same records, with an FTS5 full-text index and a `paper_tags` table. It is derived, not
  committed: the app and the CLI build it on first use and rebuild it whenever `papers.jsonl` is newer (e.g. after a
  `git pull`). Adding or editing a paper updates it in place instead of rebuilding it.
- `paperdb.py` is the CLI and the shared library; `app.py` + `web/` is the desktop app. Standard library only,
  Python 3.9+ (the Python that ships with macOS works).

## Desktop app (macOS)

```bash
macos/build_app.sh
```

This builds **Paper Library.app**, installs it in `~/Applications` and puts a copy on your Desktop: double-click it.
It opens the library in your browser:

- search as you type (title, authors, summary, findings, tags), with matches highlighted; filter by tag and year;
  sort by relevance, year, title or date added; `/` focuses the search box, `j`/`k` or the arrow keys move through results
- paper details with arXiv/PDF/DOI links, findings, clickable tags, **Copy BibTeX**, and **Edit**
- **Add paper** (merges into an existing record if the paper is already there, never overwriting)
- **Export BibTeX** copies BibTeX for every result of the current search
- **Overview**: papers per year, most used tags, and a data-quality report; click an issue (no year, no authors,
  raw abstract instead of notes, …) to list the affected papers and fix them with Edit
- **Settings** ⚙︎: language, appearance (system/light/dark), results per page, translated tag labels, and hidden tags
  (papers tagged `ifmif-dones`, off-topic accelerator physics, are hidden by default; filtering by that tag shows them)

The app is a small launcher. It runs `app.py` from this folder with the first suitable Python it finds (conda/miniforge,
Homebrew, python.org or `/usr/bin/python3`; set `PAPERLIB_PYTHON` to choose one). Only one copy runs at a time.
Double-clicking again just reopens the page, and the server stops about two minutes after you close the page.
Run `macos/build_app.sh` again only if you move this folder. Log: `~/Library/Logs/Paper Library.log`.
Without the app: `python3 app.py`.

Settings are stored in `~/Library/Application Support/Paper Library/settings.json`.

## Languages

The app and the CLI are available in English and 简体中文. Choose the language in the app's Settings, or set
`PAPERLIB_LANG=zh-CN`, or pass `--lang zh-CN` to the CLI. "Automatic" follows the macOS interface language. With
Chinese selected the whole interface is in Chinese, including common tag labels (e.g. `watermark` → 水印). Paper titles
and notes stay in the language they were written in. The Finder shows the app as 论文库 on a Chinese system.

**Adding a language:** copy `locales/en.json` to `locales/<code>.json` (e.g. `ja.json`), set `"_language_name"` to the
language's own name, and translate the values. Keep `{placeholders}` as they are. `tag.*` keys are optional labels for tags.
Missing keys fall back to English. `python3 -m unittest tests.test_i18n` checks that no key or placeholder is missing.

## Command line

```bash
python3 paperdb.py search "retrieval augmented generation"
python3 paperdb.py search rag --tag watermark --year 2025 --sort newest
python3 paperdb.py show 2307.03172
python3 paperdb.py bibtex 2307.03172          # or --tag watermark, --query "...", --all; -o refs.bib
python3 paperdb.py add --title "..." --authors "A; B" --year 2025 --arxiv 2501.01234 --summary "..." --finding "..." --tags rag,eval
python3 paperdb.py add --json papers_to_add.json
python3 paperdb.py lint                       # data-quality report; lint --issue missing_year lists the ids
python3 paperdb.py enrich --limit 20 --dry-run   # fill empty title/authors/year/venue from arXiv and Crossref
python3 paperdb.py sql "select year, count(*) from papers group by year order by year"   # read-only
python3 paperdb.py stats
python3 paperdb.py --lang zh-CN stats
```

Record fields: `id` (doi:…, arxiv:… or title:…), `title`, `authors`, `year`, `venue`, `arxiv`, `doi`, `urls`,
`summary`, `findings`, `tags`, `added`. Adding a paper that is already present merges it. Empty fields are filled and
tags and findings are added, so nothing is overwritten. Editing (in the app) replaces the fields you change; if you add
a DOI or arXiv id, the record moves to its new id.

`enrich` is the only command that uses the network. It sends only arXiv ids and DOIs to the public arXiv and Crossref
APIs and fills only empty fields.

**Syncing from a private library:** `python3 paperdb.py sync <private papers.jsonl> --filters private_filters.json`
imports another library. Records of private projects are left out, and so are notes that contain personal words.
The filters file is git-ignored; its format is

```json
{"private_projects": ["..."], "private_tags": ["..."], "block_words": ["..."], "redact_words": ["..."]}
```

A record is left out if one of its `projects` contains a `private_projects` or `block_words` entry (case-insensitive
substring), or if it has a `private_tags` tag. In the records that remain, a summary containing a `redact_words` entry is
emptied, and findings and tags containing one are dropped.

Tags such as `backfill`, `search-hit`, `abstract-only` and `metadata-online` record where a record came from and how
much of the paper was read. Notes marked `abstract-only` are based on the abstract alone. No PDFs are stored here:
follow `urls`, arXiv or the DOI to read a paper.

## Development

```bash
python3 -m unittest discover tests
```

Tests use temporary copies of the data. `PAPERLIB_DATA_DIR` points the CLI and app at another data folder, and
`PAPERLIB_SETTINGS` points them at another settings file. A GitHub Action runs the tests on macOS and Linux with Python
3.9 and 3.12. `python3 macos/make_icon.py` redraws `macos/AppIcon.icns` (needs Pillow; the icon is committed, so building
the app does not).
