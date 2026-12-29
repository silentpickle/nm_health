# ABQ Food Inspection History

The City of Albuquerque publishes restaurant inspections as **one PDF that it overwrites every week**
(`chpd_main_inspection_report.pdf`). Once a week rolls off, its closures, roach citations and red tags are gone.
This project keeps every copy and turns them into a history per restaurant:

> **Little Bear Coffee**, 330 Tijeras St NW: *Last pest citation Sep 24, 2026 · inspected 1 time since, most recently Sep 25, 2026.*

It only claims what the archive shows. A place with no pest citations reads "No pest citations in N archived
inspections (first – last)", never "pest-free": inspections happen a few times a year, and weeks nobody saved
are missing.

The plan for more cities, step by step: [docs/plan.md](docs/plan.md).

Design rationale: [docs/DESIGN.md](docs/DESIGN.md). Maintenance candidates:
[docs/DEAD_CODE.md](docs/DEAD_CODE.md). Local-model experiment:
[report and skill](docs/local-model-scan-report.md).

## How it works

```
cabq.gov PDF ──daily──▶ data/archive/<week>_<sha>.pdf ──▶ parse (3 layouts) ──▶ tag ──▶ site/  (GitHub Pages)
                         + manifest.jsonl (committed)                                └──▶ data/nm_health.db (CLI)
```

1. **Archive** (`collect.yml`, daily 15:00 UTC): download the PDF, refuse anything that isn't a PDF, and save it
   if those bytes are new. Archiving never parses, so a PDF the parser can't read yet is still kept. Amended
   re-issues are kept beside the original.
2. **Rebuild**: parse every archived PDF, oldest week first. The later report wins when two state the same
   inspection (keyed by inspection ID + date: routine inspections reuse the permit number as their ID).
3. **Tag** each violation from the inspector's observation, not the rule boilerplate: roaches, rodents, flies,
   other pests, each marked live / dead / droppings / not stated (the inspector's Pest Type and Pest Condition
   fields first). Door gaps and pest paperwork are "pest_control". The status feed adds coordinates, counts and
   every inspection whose weekly report wasn't saved (status only).
4. **Publish** (`site.yml`): plain HTML pages that read without JavaScript (This week, Last month, All time and Most
   failing results under the Inspections tab, Places, Map, About, one page per place), a slim `places.json` that `places.js` (search, filters) and `map.js` (packages/citymap) read.
   The site states only what a person can easily check in a published source meant for people, and links every
   statement to it: the weekly report's page (a byte-for-byte copy under `reports/`), or, for a week whose report
   wasn't saved, the Albuquerque Journal's summary of it (the article, our saved record, an archived copy). The status
   feed only places map dots. See `docs/assumptions.md`.

Three report layouts are parsed: the current one (late 2025 on), the early-2025 transitional one, and the
2021–2024 "Activity Date" one. The last two have no inspection or permit numbers, so their IDs are synthetic.

## Use it

Needs `uv` and `node` (site JS checks only). PDFs are read with pdfplumber, installed by `uv sync`.

```bash
uv sync && npm ci && uv run pre-commit install
```

```bash
uv run nm-health archive              # save this week's PDF if it's new
uv run nm-health backfill-wayback     # recover older weeks from the Internet Archive
uv run nm-health ingest               # rebuild data/nm_health.db from the archive
uv run nm-health site                 # render site/ (open site/index.html)
uv run nm-health audit                # check our assumptions against the PDFs and feed (docs/assumptions.md)
uv run nm-health spotcheck | pbcopy   # a packet to paste into any LLM: site statements + city records
uv run nm-health judge                # local, needs agy: second opinion on long closures (data/judgements.json)
uv run nm-health news add ~/Downloads/nm-health-news-*.json   # record news articles saved from your browser
uv run nm-health news list            # news links, and which entries no county PDF covers
uv run nm-health news archived        # look up Internet Archive copies of the articles (never makes one)
uv run nm-health search "pho"         # CLI lookups against the database
uv run nm-health lookup "Little Bear Coffee"
uv run nm-health agencies fetch austin   # other agencies, local only (docs/agencies.md); then load, then serve
```

`uv run nm-health serve` still starts the prototype's local dashboard on the database.

## Layout

| Path | What |
|---|---|
| `config.toml` | Every setting (source URL, paths, Wayback endpoints). No secrets; none are needed. |
| `data/archive/` | The archive: every distinct PDF + `manifest.jsonl`. |
| `data/news/links.jsonl` | News links: write-ups of weekly reports for weeks with no PDF on file. Never override the archive ([docs/news-links.md](docs/news-links.md)). |
| `nm_health/archive.py`, `wayback.py` | Download / backfill and dedupe. |
| `nm_health/ingest/parser.py` | Current layout (the prototype's parser, pinned by `tests/golden/`). |
| `nm_health/legacy_parser.py` | 2021–2024 and early-2025 layouts. |
| `nm_health/tags.py` | One small rule per tag. |
| `nm_health/rebuild.py`, `database.py`, `site.py` | Archive → inspections → SQLite / static site. |
| `nm_health/news.py`, `news_capture.py`, `tools/news-capture/` | News links: the record, reading a browser capture, and the Chrome extension that saves one. |
| `nm_health/news_fold.py`, `site_news.py` | News summaries on the site: entries as inspections for weeks with no PDF, and each article's saved-record page. |
| `nm_health/audit.py`, `spotcheck.py` | Check the site's assumptions against the city's records, and build an LLM spot-check packet ([docs/assumptions.md](docs/assumptions.md)). |
| `nm_health/agencies/` | Other agencies' data in one local database, with pages ([docs/agencies.md](docs/agencies.md)). Not part of the live site. |
| `scripts/checks.sh` | The gate: ruff (all rules), mypy, complexity, shellcheck, ESLint/tsc/Prettier, pytest. Pre-commit and CI run it. |
| `scripts/compare_pages.sh` | Lists the site pages this code changes, compared with `origin/main` or the commit you name. |

Five open questions from the first full code review, with examples and how to recheck them:
[docs/review-rechecks-2026-11-21.md](docs/review-rechecks-2026-11-21.md).

Not affiliated with the City of Albuquerque.
