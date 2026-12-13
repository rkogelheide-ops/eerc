# Cache heavy pages (#111): design

Issue #111. Builds on #98 (PR #159: count snapshot `person_figures`/`work_figures`, job `figures`). Related: #161 (pages over the 10 s statement timeout), #162 (placeholder persons), #84 (slow phase after a staging start, next).

## Why

The website is read-only; its data changes only through pipeline jobs. Heavy person and work pages still query the database on every request. Under I/O load from a data job, or on a cold cache after a start, they take seconds or hit the 10 s statement timeout: `/en/person/12` (Puccini) took 12-15 s on staging during a job. Postgres cannot prioritise the website over a job on the same server (B1ms, 256 MB `shared_buffers` for 7.5 GB of data), so repeat requests for heavy pages should not need the database at all.

## What we measured (local full catalogue, 2026-12-13)

Full page render through the Flask app, page 1, `/en/<kind>/<id>`; "first" is the first call (cache cold for that page), "warm" the best of two more calls:

| Page (rank by count) | first | warm |
|---|---|---|
| person rank 1 (18518, "unbekannter Urheber", 35,557 credits) | 500, timeout | 500, timeout |
| person rank 10 (48, Čajkovskij) | 10.3 s (timeout in `person_works`) | 10.4 s |
| person rank 50 | 10.2 s | 1.2 s |
| person rank 200 | 8.4 s | 0.38 s |
| person rank 500 | 3.5 s | 0.16 s |
| person rank 1,500 | 1.0 s | 0.11 s |
| work rank 1 (591520) | 10.7 s | 0.60 s |
| work rank 10 | 13.3 s | 0.27 s |
| work rank 50 | 1.4 s | 0.07 s |
| work rank 500 | 2.5 s | 0.23 s |

Disc and recording pages take 7-20 ms. Size distribution: persons with at least 300 public credits: 1,439 (at least 1,000: 215); works with at least 100 public discs: 504 (at least 300: 56).

## Goals

- Page 1 of the heaviest person and work pages is served without rendering it (one small lookup), including the first request after a start of the app or the database, and during a whole job sequence.
- Browsers (and Cloudflare in front of eerc.eu once prod is live) can cache pages and revalidate them cheaply.
- A cached page lags the data by at most one job sequence: from the job that changes the data until `prerender` has run (owner decision, 2026-12-13, see "Staleness" below).
- A cached page never differs from the live render in code or configuration: a deploy or a settings change makes old rows unusable at once.
- The approach is documented in `docs/operations.md`.

## Non-goals

- Making the slow queries themselves fast: #161.
- Placeholder persons: #162.
- Search pages: not cached on the server (unbounded keys, rate-limited already).
- Cold database after a staging start (`pg_prewarm`, CPU credits): #84.
- Setting up Cloudflare caching for prod (prod is not live): only documented.

## Anti-goals

- The website must stay read-only (read-only connection, web role with `SELECT` only; prod hardening). Nothing in this design gives the website write access.
- A cached page must never differ from the page the website would render live for the same data with the same code (no different imprint, platform name, languages, links or templates).
- A cached page must never stand in for a person or work that no longer exists or was merged away (the live answer is 404 or a redirect).

## Approaches (owner picked: headers plus a server-side cache, filled by the pipeline)

Where the cache works: (a) only HTTP headers for browsers and Cloudflare (prod only); (b) only a server-side cache; (c) both. **Owner picked (c).**

How the server-side cache is filled:

- A. The website fills it on the first request (write access to one table for the web role). Covers every page, but breaks "website read-only", can be filled up by crawlers, and the first request after each job still hits the database.
- **B. The pipeline pre-renders the heaviest pages (owner picked).** The website only reads. The problem pages are fast for the very first visitor after a job or a restart. Rarely visited light pages do not profit, and they are not slow.
- C. Memory cache per gunicorn worker. Lost whenever the app scales to zero (after 30 min idle, so typically at night when jobs run), duplicated per worker.

## Design

**1. Two versions.**

- *Data version:* `max(public_figures.computed_at)`, written at the end of every job that changes credits, links, discs or withdrawals (`refresh_figures`, #159). `load-works` changes what work pages show (titles, GND link, "Also known as", "Part of") and does not refresh yet: it gets `refresh_figures` at its end. `catalog-keys`: the builder checks whether person or work pages read `record_issue`; if so, it gets the refresh too. Hand fixes in SQL and changes to `source.publishable`: run `figures`, then `prerender` (documented).
- *Render version:* a hash computed once at app start over the files of the `catalogue/web` package (code, templates, translations, static files) and the settings that shape the HTML (`PLATFORM_NAME`, `IMPRINT_*`, `CATALOGUE_LANGUAGES`, `APP_ENV`). Website and job run the same image, so they compute the same value for the same code and settings. A deploy or a settings change gives a new render version without any step in `deploy.sh` or Terraform.

**2. Page cache table.** Migration 020 (schema only; renumbered from 019, which #165 SBN took) creates `page_cache`:

- `path text primary key` (the request path incl. language, e.g. `/en/person/12`; page 1 only, no query string),
- `data_version timestamptz not null` (the data version the page was rendered for),
- `render_version text not null`,
- `body text not null` (the HTML),
- `rendered_at timestamptz not null default now()`, `render_ms integer not null`.

The web role reads it through its default privileges.

**Staleness (owner decision, 2026-12-13).** The data version changes after almost every job, but `prerender` runs at the end of a sequence (after `build-works`: 65 min locally). Requiring the current data version would leave the heavy pages uncached, and timing out, for most of a sequence, which is the case #111 is about. So the website serves the stored page as long as its render version matches, whatever its data version; `prerender` replaces it with the new data. Owner: a page that shows the state from before the running sequence for a few hours is better than a timeout. Options not taken: `prerender` at the end of every job that changes the version (every job 5-15 min longer warm, more cold on staging), or accepting the gap.

**3. Job `prerender`.** A new pipeline command, run after `figures` (and documented in `docs/pipeline.md` after every standard sequence):

- Reads the current data version.
- Candidates: persons with `public_credits >= 300` and works with `public_discs >= 100` (from #159's snapshot), ordered by count descending; thresholds are constants in the module, tuned with the measurement below.
- For each candidate and each language in `CATALOGUE_LANGUAGES`, renders `/<lang>/person/<id>` or `/<lang>/work/<id>` through the website's own Flask app (`create_app` + test client), so templates and configuration are those of the website. Only 200 responses are stored; redirects (merged persons) and errors are logged and skipped. Person and work pages contain no absolute URLs (only disc and recording pages do, and they are not pre-rendered); a test checks that a pre-rendered page holds no `http://localhost` link, so a later template change cannot slip one in.
- A row is up to date when its data version and render version equal the current ones; only other rows are rendered (a repeat run without changes renders nothing).
- Its connection for rendering has a longer statement timeout than the website (60 s), so pages over 10 s (#161) are still rendered; each page over 10 s is logged with its time.
- Deletes rows of pages that are no longer candidates. Commits in batches, logs progress with `catalogue.progress.Progress`.
- Takes the pipeline lock like every writing job.

**4. Configuration of the job.** The job gets the website's settings that shape the HTML: `PLATFORM_NAME`, `IMPRINT_NAME`, `IMPRINT_ADDRESS`, `IMPRINT_EMAIL`, `CATALOGUE_LANGUAGES`, `APP_ENV`. In Terraform these come from one shared local used by both `web.tf` and `jobs.tf`, so they cannot drift (and if they did, the render versions would differ and the website would not use the rows). No base-URL setting: pre-rendered pages hold no absolute URLs.

**5. Website.** For `GET /<lang>/person/<id>` and `/<lang>/work/<id>` without query string (page 1):

- One query: the `page_cache` row for the path with the app's render version, and whether the person or work still exists and is not redirected (the anti-goal on merged entities).
- With such a row: answer with its body, status 200, the usual security headers, and the cache headers below. No other query.
- Otherwise render live as today.
- A failing lookup (e.g. table missing before the migration ran) falls back to live rendering.

**6. HTTP headers.**

- Person and work pages: `Cache-Control: public, max-age=600` and a weak `ETag` from data version, render version and path. For a cached page the data version is the row's; for a live render the current one. A request with a matching `If-None-Match` gets `304` without rendering.
- Other HTML pages except search, `/health*` and error pages: `Cache-Control: public, max-age=600`, no ETag. Disc and recording pages print today's date in the citation ("accessed …"), which must not be frozen by a `304`; at most 10 minutes late is fine.
- Search: `Cache-Control: no-store`. Error pages: no caching headers.

**7. Docs.** `docs/operations.md`: how the cache works, how stale it can be, how to check it (`select path, data_version, render_ms from page_cache order by render_ms desc`), how to empty it (`truncate page_cache`, always safe: pages then render live), what to run after hand fixes (`figures`, then `prerender`), and the Cloudflare cache rule for prod (cache HTML on eerc.eu, respect origin `Cache-Control`, bypass for `/*/search` and `/health*`). `docs/pipeline.md`: job `prerender` at the end of every standard sequence, and `refresh_figures` at the end of `load-works`.

## Runtime before the full run

Before the first full run, `prerender --limit 100` (persons and works by descending count) on the local full catalogue measures the time per page; the plan extrapolates to all candidates and states the number. If a full run would take longer than 30 minutes warm, lower the thresholds or split by kind. Rough estimate from the table above: about 2,000 pages, warm 0.1-1.2 s each, so 5-15 minutes; cold much longer.

## Done when

- Page 1 of a pre-rendered person page is served from `page_cache` with exactly the HTML the live render produces for the same data and code (test: render live, render via `prerender`, compare).
- A row with another render version is not served (test); a row with an older data version is served until `prerender` replaces it (test).
- A cached person that was merged away or deleted is not served from the cache (test).
- The website never writes to the database (test: the request path that serves the cache runs on the read-only connection).
- Headers: `ETag`/`304` on person and work pages, `Cache-Control` as above, search `no-store` (tests).
- `prerender` measured locally (sample and full run), numbers in a comment on #111.
- `docs/operations.md` and `docs/pipeline.md` updated; Terraform shares the settings between web and job.

## Calls made in the design (not owner decisions)

- Render version as a hash over the web package and the HTML-shaping settings, instead of an image tag set by `deploy.sh` or a cache wipe on every deploy.
- `load-works` ends with `refresh_figures`; `catalog-keys` only if person or work pages read `record_issue`.
- ETag and `304` only on person and work pages; other pages get `max-age` only (the citation date of disc and recording pages).
- No `PUBLIC_BASE_URL`: pre-rendered pages hold no absolute URLs; a test guards that.
- Candidate thresholds (persons with at least 300 credits, works with at least 100 discs) and the 60 s render timeout, to be checked against the sample measurement.

## Left to the builder

- How the job builds its rendering app without double-registering the limiter or other app-wide state.
- Batch size, log format, exact constant names.
- Whether the ETag lookup and the cache lookup share one query.
