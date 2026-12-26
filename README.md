<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/greenorb-logo-light.svg">
    <img src="docs/brand/greenorb-logo.svg" alt="GreenOrb" height="56">
  </picture>
</p>

# GreenOrb: ESG report intelligence

GreenOrb reads corporate sustainability reports (BRSR, GRI, annual and integrated reports) and turns
them into **emissions and environmental figures you can check**:

- **Every number is cited.** Each Scope 1/2/3, energy, water and waste value links to the PDF page it
  came from, together with the text exactly as printed ("8,56,434 · Metric tonnes of CO2 equivalent").
- **Every number is proven, or not shown.** The page has to say what the figure is, in which unit, for which
  year, and that it is the whole company's; and the report has to be the company's own. A second reader, a
  language model that is not told what was stored, reads the page again and has to agree.
- **Integrity flags.** GreenOrb checks for missing assurance, Scope 1 printed as nil, totals that don't
  add up, ±50% year-on-year swings, restatements, net-zero targets with no interim milestone, and
  carbon-neutral claims that lean on offsets. A reviewer confirms or dismisses each one.
- **Ask the report.** Questions about a company are answered from its own reports, with page citations.
- **Works without an LLM.** A layout-aware table parser does the core extraction deterministically.
  An LLM (Groq, Gemini, OpenAI or a local Ollama) is optional. It can only add values that GreenOrb
  then finds on the cited page; anything it can't find there is rejected.

> v4 (November 2026) is a rebuild of v3. The earlier code (globe layers, Web3 contracts, the
> duplicate frontends, and the old pipelines) is parked in [`archive/`](archive/README.md), which also
> lists the v3 bugs that caused the rebuild.

---

## Architecture

```mermaid
flowchart LR
  U[Browser<br/>React + Vite] -->|/api| A[API<br/>Node / Express]
  A -->|enqueue job| DB[(Postgres<br/>schema esg<br/>+ pgvector optional)]
  W[Worker<br/>Python + PyMuPDF] -->|claim job<br/>FOR UPDATE SKIP LOCKED| DB
  W -->|PDF from URL<br/>or stored upload| W
  W -.->|optional| L[LLM providers<br/>Groq → Gemini → OpenAI → Ollama]
  A -.->|Ask-the-report| L
```

| Part | Folder | What it does |
| --- | --- | --- |
| Web app | `src/` | Dashboard, directory, company profile, report evidence view, review queue, ingest, globe |
| API | `Backend/` | REST API, migrations, auth for reviewers, ingestion queue, Ask-the-report |
| Worker | `worker/` | Downloads/opens PDFs, extracts and validates metrics, raises flags, indexes text |
| Database | `Backend/migrations/` | Everything lives in the `esg` schema. The v3 `public.*` tables are never modified. |

The API and the worker never call each other directly: the API inserts a row into `esg.jobs`, and the
worker claims it. They can run on different machines and the worker can be restarted at any time.
Jobs retry with backoff (1, 4, 16 min), and stuck jobs are re-queued after 30 minutes.

### How a report is read

1. **Fetch.** Uploads are stored in Postgres. URLs are downloaded with SSRF protection (public IPs
   only, every redirect re-checked, 80 MB cap). If the URL is a landing page, the worker follows its
   most report-like PDF link.
2. **Layout.** Every page is rebuilt into visual rows and cells using word coordinates. Scanned pages
   are OCR'd when Tesseract is installed.
3. **Tables (deterministic).** Row labels are matched to metrics (wrapped labels, narrative columns and
   intensity/ratio rows are handled). Each number is mapped to its column header by x-position
   (`FY2024-25`, `FY23 (Current Financial Year)`, `2019 … 2023`, Standalone/Consolidated groups), and
   units come from the unit cell or a nearby caption.
4. **Numbers and units by rule.** Indian (`8,56,434`), European (`1.234,5`) and footnoted
   (`164,236¹`) numbers are handled. **`MT` = metric tonnes** (as used in BRSR) while `Mt`/`MMT`/
   `million tonnes` = ×10⁶. Energy is converted to MWh and water to m³. When an energy or water unit
   can't be found, the value is dropped rather than guessed.
5. **LLM (optional).** The highest-scoring pages are sent to the model. Each value it returns must
   appear on the cited page; otherwise it is kept for transparency but marked *rejected*. A value
   where the table parser and the LLM agree gets ~0.97 confidence. A disagreement raises a review flag.
6. **Validate.** Assurance level and provider, frameworks, claims, and the flag rules in
   [`worker/greenorb_worker/flags.py`](worker/greenorb_worker/flags.py).
7. **Index.** Passages are stored for full-text search (and embeddings, if configured).
8. **Primary values.** For each company/metric/year, `esg.recompute_primary()` picks one value:
   reviewer-verified > manual > extracted > legacy, then consolidated > standalone, then the latest
   report (restatements), then grounded and confidence.

**Data coverage (0–100)** for the latest year: Scope 1 (20), Scope 2 (20), Scope 3 (15), energy,
water and waste (10 each), and external assurance (limited 10, reasonable 15). It measures how much
GreenOrb can show with proof (the API calls it `disclosure_score`), not how sustainable a company is, and a
gap does not mean that the company leaves the figure out.

---

## Quick start (Docker, everything included)

```bash
cp .env.example .env          # set ADMIN_TOKEN; optionally GROQ_API_KEY / GEMINI_API_KEY
docker compose up --build
```

- Web: http://localhost:8080 (click **Reviewer sign-in** and paste your `ADMIN_TOKEN`)
- API health: http://localhost:5000/api/health

To process a folder of PDFs you already have:

```bash
REPORTS_DIR=/path/to/pdfs docker compose run --rm worker python -m greenorb_worker bulk /reports --limit 50
```

## Local development (no Docker)

You need Node 20+, Python 3.11+ and a Postgres 14+ database. A free [Neon](https://neon.tech)
database works and includes pgvector.

```bash
# 1. API (runs migrations on start)
cd Backend
cp .env.example .env            # set DATABASE_URL and ADMIN_TOKEN
npm install
npm run dev                     # http://localhost:5000

# 2. Worker (second terminal)
cd worker
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # same DATABASE_URL
python -m greenorb_worker run

# 3. Web app (third terminal, from the repo root)
npm install
npm run dev                     # http://localhost:5173, proxies /api to :5000
```

### Useful worker commands

```bash
python -m greenorb_worker analyse report.pdf          # no database needed: prints metrics, flags, stats
python -m greenorb_worker analyse report.pdf --json
python -m greenorb_worker bulk ../Backend/downloaded_reports --retry-empty   # register + process local PDFs, 20 at a time
python -m greenorb_worker bulk ./pdfs --no-process    # only queue them
python -m greenorb_worker harvest --count 20          # queue public reports listed in worker/seeds/*.csv
python -m greenorb_worker drain --harvest 8           # top up from the seed lists, process the queue, exit
python -m greenorb_worker provenance ../Backend/downloaded_reports --urls   # backfill provenance + products for older reports
python -m greenorb_worker retext ../Backend/downloaded_reports       # re-read stored text of pages laid out in columns (no LLM)
python -m greenorb_worker audit                       # check every figure against its page and the company's other figures (dry run; --apply corrects and holds)
python -m greenorb_worker second --pages 20           # have a language model read pages again, blind, and compare (dry run; --apply stores it)
python -m greenorb_worker again --pages 20            # read pages with refused figures once more, with the reason (dry run; --apply stores what the page proves)
python -m greenorb_worker spot --sample 60            # spot check of random public figures; ends with an error when more than 10% are doubted
python -m greenorb_worker backup                      # save a copy of the database in backups\greenorb-<date>.zip on this computer
python -m greenorb_worker restore backups/greenorb-2026-12-25.zip    # put a copy into an empty database
python -m greenorb_worker reflag                      # re-check stored signals about claims against the current rules (dry run; --apply saves)
python -m greenorb_worker reflag ../Backend/downloaded_reports --apply   # also recompute claim signals from each PDF's full text
python -m greenorb_worker storage                     # what takes space, and the compaction plan (dry run; --apply trims and compacts)
python -m greenorb_worker xbrl ./filings               # read BRSR filings' XBRL data files from disk (dry run; --apply stores the figures)
```

**Filed data (XBRL).** A BRSR filed with an Indian exchange comes with an XBRL file that carries each figure as
a tagged value with its unit and period. `xbrl` reads those files from disk (it fetches nothing) and stores the
figures with method `xbrl`, which rank above any reading of a PDF (migration 020). In SEBI's taxonomy "MtCO2e"
means metric tonnes; a Scope 3 of 0 means the field was left empty. See `worker/greenorb_worker/xbrl.py`.

**What counts as a flag.** Three different things are kept apart (`worker/greenorb_worker/flags.py`,
`esg.flag_audience`, `esg.public_flags`):

- *Signals* say something about the company and are the only public flags. Each needs evidence printed in the
  report: a jump over the last year (both years in one table, up or down by half to five-fold), a figure of the
  last four years restated by 25–50% between reports, a zero market-based Scope 2, Scope 1 printed as nil, a
  claim that the company as a whole is carbon neutral with offsets named in the same passage, and the company's own
  net-zero pledge for 2040 or later with no nearer milestone anywhere in a document read in full. A country's, region's
  or scenario's goal is never the company's claim, and neither is what it says of one product, building, plant or
  country. A claim repeated every year is one signal, on the latest report. The signals about numbers are worked out from the figures that are public every time a
  company's figures are checked (`number_signals.py`), so that they always say what the page says.
- *Disclosure facts*, what a report says about itself (that no outside firm checked its data), are shown but never
  counted as flags.
- *Reader notes* are about GreenOrb's own reading (no figures or no Scope 3 read, two readings disagree, a unit to check, a
  change too large to be real). Reviewers see them on `/review?show=notes` and `/pipeline`.

A signal about a claim that was raised under older rules is hidden until `reflag` has checked it (`flags.rules_version`).

**What is shown, and what is held.** A new figure is held from the moment it is stored (the database itself
sees to that, migration 022) until it has passed the checks. They run after every report and at the start of every
queue run, only for companies that have not been through the current version of them:

1. *Is it the company's report?* Reports were collected by searching for a company's name, and about one in ten was
   somebody else's. `owner.py` counts who the pages name; `data/report_owners.csv` holds the ones a person settled.
   Such a report gets the status `misfiled` and nobody but a reviewer sees it.
2. *Does the page prove the figure?* `evidence.py` reads the figure's row, headings and units again and answers four
   questions: is the label the company's total and nothing else, is it the whole company, which unit, which year.
   `columns.py` finds the year by counting columns, and `share.py` tells shares of energy from shares of electricity.
   What the page settles is corrected (a scale, a year, a Scope 2 method that is not printed). What stays open must be
   confirmed by another report, by a sum that adds up, or by the second reader. Otherwise the figure is held.
   `data/figure_reviews.csv` holds the few that no rule could tell: somebody read the page and found one business or office.
3. *Does it fit the rest?* `audit.py` compares it with the company's other years, its parts and totals, the energy its
   emissions need, and with other reports that give another number for the same year. `turnover.py` works out which
   turnover each printed intensity was divided by, and holds what does not go together. A report that covers a year later
   than the one in its file name is dated by the headings of its own tables.
4. *Does a second reader agree?* `second.py` asks a language model to list the figures on the page. It is not told what
   was stored and never supplies a number. Where it objects, another model is asked, and two objections hold a figure.

A held figure keeps its reason (`metrics.held_reason`). It stays on the report page for reviewers and leaves every
public page, series, benchmark, map and answer until something proves it or a reviewer verifies it. Raise
`audit.VERSION` when a check changes: the next scheduled run then checks every company again.

A refused figure is not the end of it. `again.py` sends its page back to the language model with the reason ("one country's
row", "the column of another year") and takes what it finds only when the page proves it; where just the year cannot be counted, the
figure stays held until the blind reader agrees. A new report goes through this
before anything is stored; stored figures follow, about 25 pages a run (repository variable `AGAIN_PER_RUN`).

Three things keep the reader from getting worse. `tests/golden/` holds pages that were misread once; `eval --strict` runs
the reader *and* the checks on them, and the build fails when a wrong figure would be shown or the score in `score.txt`
falls. Every Monday `spot-check.yml` has 60 random public figures read again blind and fails, which GitHub reports by
email, when more than 10% are doubted. And where a company's BRSR data file has been loaded (`xbrl`), the figures read
from its PDF are compared with the ones it filed.

**Products and provenance.** Every report now records:

- *What the company sells*: the BRSR Section A table "Products/Services sold by the entity", one row
  per line with its NIC code, share of turnover and page (`esg.products`). It's shown on company and
  report pages and searchable at `/products`.
- *Life-cycle assessment*: the report's answer to BRSR Principle 2's LCA question (`reports.lca`):
  conducted, planned, not conducted or unclear, with the quote and page.
- *Where the PDF came from* (`reports.provenance`):
  - the web address, any redirect, and the server's `Last-Modified`/`ETag` for linked reports;
  - the file name for uploads and archive files;
  - the PDF's own title, creator/producer software, created and edited dates, pages and encryption;
  - its SHA-256.

  The PDF's author field and local folder paths are never shown publicly.

Reports read before this existed are filled in by `provenance`. It matches archive files by size and
SHA-256, re-downloads linked reports with `--urls`, and is resumable. `load-local-reports.cmd` runs it
after loading, and the scheduled GitHub job fills in 15 linked reports per run.

On Windows, double-click `worker\load-local-reports.cmd` to read everything in `Backend\downloaded_reports`.
It creates `worker\.venv` on first run, uses `worker\.env` for the database and LLM keys, reads with three
workers, also downloads the public reports in `worker/seeds/`, stops before the database passes 470 MB, and
writes `Backend\bulk-log.txt` and `Backend\bulk-skipped.csv` (every file it skipped, with the reason).

Before loading a PDF, `bulk` checks that it is a sustainability document (not a 10-K, press release or
rating profile) and that its first pages name the company in the file name; the old downloader saved
many reports under the wrong company. In a random sample of 61 files from `downloaded_reports`, 24 failed
these checks. `--no-screen` loads everything anyway.

**Database size.** Each report keeps its figures plus about 16 passages of text (always including every
page a figure or flag cites, which is what the evidence view shows): roughly 60–70 KB per report, so the
free 512 MB Neon plan holds a few thousand reports. Embeddings for Ask are off unless
`EMBEDDINGS_PROVIDER` is set, because vectors would add about 3 KB per passage. `/api/health` reports
`database_size_mb`.

`bulk` takes the company name from the file name (`tata_steel_ltd._sustainability_report_2024.pdf`
becomes "Tata Steel Ltd") and matches it to existing companies, ignoring suffixes like Ltd/Limited/Inc and
notes in brackets. File names that carry no company name ("2025_q-1,2_…") are skipped. Files are
de-duplicated by SHA-256 across all companies, so one PDF saved under several names is read once. It
processes each batch before reading more, so figures appear while it runs, and it can be stopped and
restarted. `--retry-empty` re-reads reports whose earlier pass found no figures, `--retry-old` those that an earlier
version of the table reader read (`pipeline.READER_VERSION`). Jobs for local files are
only taken by a worker on the same machine; the GitHub Actions worker leaves them alone. Add `--store-files`
to keep the PDFs in Postgres so "Open PDF" works (this uses database storage; page text is always kept,
so the evidence view works without it).

### Keeping the database growing

Public figures come only from report pages: v3 imports without a source are kept on their report page,
marked unverified, but don't feed the directory, scores, map or overview (migration 004).

The scheduled workflow `Process report queue` runs every 30 minutes. When fewer than eight reports are
waiting it queues the next ones from `worker/seeds/*.csv` (newest first, one per company per run), then
downloads and reads them. Add rows to a seed file (`company,country,sector,year,url`) to widen coverage;
URLs already read are skipped. Set the repository variable `HARVEST_PER_RUN` to change the batch size.
After imports, spelling variants of the same company ("3i Group" / "3i Group plc") are merged by
`esg.merge_duplicate_companies()`, which keeps every report and figure. Other facts about companies (their country,
the names they use, entries that are the same organisation) are kept in `worker/greenorb_worker/data/companies.csv`;
the scheduled run applies the list once after it changes. Old addresses lead to the entry that was kept.

### Migrating from v3

```bash
cd Backend
node scripts/import-legacy.js --from-db --dry-run     # preview (reads public.companies; never writes to it)
node scripts/import-legacy.js --from-db
# or from the JSON dump in the repo:
node scripts/import-legacy.js --from-json ../archive/data/legacy_companies_dump.json
```

This imports company names, sectors and countries. The few v3 Scope 1/2/3 figures that have a year
are stored as **unverified legacy values**: they never outrank re-extracted values and are flagged
`LEGACY_UNVERIFIED`. The v3 pipeline could inflate numbers by 1,000× or 1,000,000×, so re-ingest the
PDFs (`bulk`) to replace them with cited values.

---

## Configuration

| Variable | Where | Default | Notes |
| --- | --- | --- | --- |
| `DATABASE_URL` | API, worker | — | Required. Neon: use the connection string with `sslmode=require`. |
| `ADMIN_TOKEN` | API | — | Reviewer token (long random string). Without it, ingest/review/edit are disabled. |
| `PUBLIC_INGEST` | API | `false` | Allow anyone to submit reports (rate-limited to `INGEST_RATE_LIMIT_PER_HOUR`). |
| `ORIGIN_SECRET` | API, web host | — | The same long random string in both places. With it, the API answers only what comes through the website, and reviewers. See [docs/SECURITY.md](docs/SECURITY.md). |
| `DAILY_DETAIL_LIMIT` | API | `800` | Company and report pages one visitor can open in a day. |
| `ASK_DAILY_LIMIT` / `ASK_DAILY_TOTAL` | API | `40` / `400` | Questions a day, for one visitor and for everybody together: they cost language-model allowance. |
| `DATABASE_SSL`, `DATABASE_CA` | API, worker | `auto` | The database server's certificate is checked. `no-verify` only for a server with a self-made certificate. |
| `SECOND_PER_RUN` | GitHub variable | `80` | Pages read a second time per scheduled run, for 15 minutes at the most. It shares the free allowance of about 500 pages a day with new reports; GitHub really starts the workflow four or five times a day. |
| `ALLOWED_ORIGINS` | API | — | Comma-separated browser origins (e.g. your Vercel URL). localhost is allowed in dev. |
| `LLM_PROVIDERS` | API, worker | `groq,gemini,openai,ollama` | Order of fallback. Only providers with a key/URL are used. |
| `GROQ_API_KEY`, `GROQ_MODEL` | API, worker | `openai/gpt-oss-120b` | If a model is retired, the API and worker move to the next one in their fallback list. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | API, worker | `gemini-3.8-flash` | Uses Gemini's OpenAI-compatible endpoint; falls back to other Flash models when busy. |
| `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_BASE_URL` | API, worker | `gpt-4o-mini` | Any OpenAI-compatible server works. |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | API, worker | `llama3.1:8b` | Fully local option. |
| `EMBEDDINGS_PROVIDER` | API, worker | `auto` | `gemini` / `openai` / `ollama` / `none`. On the worker `auto` means `none` (vectors are opt-in to save space). **Must match** on API and worker (768-dim). |
| `PASSAGE_CHAR_BUDGET` | worker | `25000` | Characters of page text kept per report for Ask and evidence: every cited or flagged page, then the ESG-densest pages. With its search index this is about 75 KB a report. |
| `SNAPSHOT_BYTES` | worker | `40000` | Bytes of page snapshots kept per report for the evidence view (most-cited page first; `SNAPSHOT_PAGES`, default 2, caps the pages). `0` turns snapshots off. |
| `STORAGE_LIMIT_MB` / `STORAGE_RESERVE_MB` | worker | `512` / `64` | Within the reserve of the limit, new reports store only their cited pages' text and no snapshots, and `retext --fill` stops. `python -m greenorb_worker storage` shows what takes space and plans the compaction; `--apply` trims page text and snapshots to the budgets above and compacts the tables without ever needing more room than the server has left (Neon refuses writes past its limit, and a rewrite needs room for the rows it keeps, so the text table's indexes are dropped first and rebuilt after when that is the only way to fit). |
| `PASSAGE_LIMIT` | worker | `0` | Optional flat cap on passages per report, on top of the budget (`0` = no cap). |
| `MAX_UPLOAD_MB` | API | `40` | |
| `STORE_FETCHED_PDFS` | worker | `false` | Keep URL-downloaded PDFs in Postgres. |
| `LLM_MAX_CALLS_PER_REPORT` | worker | `4` | Caps LLM cost and rate-limit pressure per report. |
| `VITE_API_BASE` | web build | — | API origin when the web app is hosted separately (e.g. `https://greenorb-api.onrender.com`). Used for writes (uploads, reviews, Ask). |
| `VITE_API_READS_DIRECT` | web build | — | Set to `1` to send reads straight to `VITE_API_BASE` too. By default the web host proxies `/api` reads (see `vercel.json`) so its CDN can serve them. |

Model names change over time. If a provider retires a model, set the `*_MODEL` variable; nothing
else needs to change.

---

## Deployment

**Option A: one small server** (simplest and most robust). Run `docker compose up -d` on any VPS
with 1 GB+ RAM. The web app, API, worker and Postgres all run there.

**Option B: free-tier cloud.**

1. **Database:** create a Neon project and copy the connection string.
2. **API:** deploy `render.yaml` as a Render Blueprint (or create a Node web service with root
   `Backend`, start `node index.js`, health check `/api/health`). Set `DATABASE_URL`,
   `ALLOWED_ORIGINS` and any LLM keys. `ADMIN_TOKEN` is generated for you.
3. **Web:** import the repo in Vercel (root directory = repo root) and set `VITE_API_BASE` to the
   Render URL. If your API URL differs from `https://greenorb-api.onrender.com`, change the two
   routes in [`vercel.json`](vercel.json) too. Reads go through them, and the API's
   `Cache-Control` headers let Vercel's CDN keep public pages for 2 minutes and serve a stale copy
   for up to a day while it refreshes, so visitors don't wait for the free Render instance to wake.
   Writes go straight to Render (the proxy limits request size).
4. **Worker:** either keep the paid Render background worker from `render.yaml`, or use the free
   GitHub Actions runner: add the repository secret `DATABASE_URL` (plus LLM keys). The workflow
   [`worker-drain.yml`](.github/workflows/worker-drain.yml) then processes the queue every 30
   minutes, and you can also run it by hand from the Actions tab.

---

## API reference (`/api`)

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| GET | `/health` | – | DB status, configured providers, worker liveness |
| GET | `/stats` | – | Dashboard totals, recent flags/reports, sector breakdown |
| GET | `/companies?q&sector&country&has_data&sort&order&page&limit` | – | Directory with latest primary values |
| GET | `/companies/facets`, `/companies/suggest?q=` | – | Filter options, autocomplete |
| GET | `/companies/:slug` | – | Profile: summary, metric series, reports, flags |
| POST / PATCH | `/companies`, `/companies/:slug` | reviewer | Create or edit company details (sector, HQ coordinates…) |
| GET | `/reports?status`, `/reports/:id` | – | Report with every extracted value, evidence and flags |
| PATCH | `/reports/:id/owner` | reviewer | `{theirs: true\|false, whose?}`: whose report it is; a misfiled one is hidden from visitors |
| GET | `/reports/:id/file` | – | Stored PDF (append `#page=N`) or redirect to the source URL |
| GET | `/reports/:id/pages/:page` | – | Text of one page as read, the figures taken from it, and the neighbouring pages (the evidence view) |
| POST | `/reports/:id/reprocess` | reviewer | Re-queue a report |
| DELETE | `/reports/:id` | reviewer | Delete a report and its values |
| PATCH | `/metrics/:id` | reviewer | `{status: verified\|rejected\|extracted, value?, note?}` |
| GET | `/flags?status&severity&code&company` | – | Review queue |
| POST | `/flags/:id/review` | reviewer | `{status: confirmed\|dismissed\|open, note?}` |
| POST | `/ingest` | reviewer* | multipart: `file` **or** `url`, plus `company_name` or `company_slug`, optional `country`, `fiscal_year` |
| GET | `/jobs`, `/jobs/:id` | reviewer | Queue status, progress and logs |
| POST | `/ask` | – | `{company, question, report_id?}` → answer + cited passages (rate-limited) |
| GET | `/globe` | – | Companies with known locations (exact or country-level) |
| GET | `/companies/export.csv?q&sector&country&has_data&sort&order` | reviewer | The directory as a spreadsheet (formula-safe CSV) |
| GET | `/products?q=&nic=` | – | Who sells what: product and service lines from each company's latest BRSR |

\* or anyone, when `PUBLIC_INGEST=true`. Reviewer requests send `Authorization: Bearer <ADMIN_TOKEN>`.
Every reviewer action is recorded in `esg.audit_log`.

## Tests

```bash
cd worker && pip install -r requirements-dev.txt && python -m pytest -q        # with TEST_DATABASE_URL also the database tests
cd worker && python -m greenorb_worker eval --strict                           # the golden corpus: every figure right, none invented
cd Backend && TEST_DATABASE_URL=postgresql://… npm test                        # drops and recreates the schema esg!
npm test && npm run build && npm run size                                      # web app
```

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs all three on every push.

## Known limitations

- Figures that only appear in charts or images can't be read by the table parser. With an LLM
  configured, values written in prose are picked up; otherwise the report gets a `NO_GHG_DATA` flag.
- Scope 3 is stored as a total. Individual categories are skipped.
- Flags are signals for review, not verdicts. The net-zero and offsets checks are keyword heuristics.
- Company headquarters coordinates are only exact when set (via `PATCH /companies/:slug`). Otherwise
  the globe groups companies by country.

## Security

[docs/SECURITY.md](docs/SECURITY.md) says what protects the data and the product, which settings to make once, and what
to do when a key leaks. To report a weakness, use **Security → Report a vulnerability** on GitHub, not an issue.

## Brand

The logo lives in `docs/brand/`: `greenorb-logo.svg` (dark text, for light backgrounds), `greenorb-logo-light.svg`
(light text, for dark backgrounds), `greenorb-orb.svg` (app icon) and the designer's original file. In the web app use
the `<Logo />` and `<Orb />` components from `src/components/Logo.jsx`; don't redraw or recolour the orb.
