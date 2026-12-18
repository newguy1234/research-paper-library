# Research paper library

Papers read while working on hackathons and ML research: about LLM safety, prompt guards, AI-text detection and
attribution, retrieval-augmented generation, agents, and evaluation. Each record holds the paper's bibliographic data
plus my own reading notes: a one-paragraph summary and short findings, written only from what the paper says.

- `papers.jsonl` is the source of truth: one JSON record per line, easy to diff and review.
- `papers.sqlite` holds the same records, with an FTS5 full-text index and a `paper_tags` table.
- `paperdb.py` reads and writes both (standard library only, Python 3.11+).

```
python paperdb.py search "retrieval augmented generation"
python paperdb.py show 2307.03172
python paperdb.py add --title "..." --authors "A; B" --year 2025 --arxiv 2501.01234 --summary "..." --finding "..." --tags rag,eval
python paperdb.py add --json papers_to_add.json
python paperdb.py sql "select year, count(*) from papers group by year order by year"
python paperdb.py stats
```

Record fields: `id` (doi:…, arxiv:… or title:…), `title`, `authors`, `year`, `venue`, `arxiv`, `doi`, `urls`,
`summary`, `findings`, `tags`, `added`. Adding a paper that is already present merges it. Empty fields are filled and
tags and findings are added, so nothing is overwritten.

**Syncing from a private library:** `python paperdb.py sync <private papers.jsonl> --filters private_filters.json`
imports another library. Records of private projects are left out, and so are notes that contain personal words.
The filters file is git-ignored; its format is
`{"private_projects": [...], "private_tags": [...], "redact_words": [...]}`.

Tags such as `backfill`, `search-hit`, `abstract-only` and `metadata-online` record where a record came from and how
much of the paper was read. Notes marked `abstract-only` are based on the abstract alone. No PDFs are stored here:
follow `urls`, arXiv or the DOI to read a paper.
