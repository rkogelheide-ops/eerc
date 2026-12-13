# Cache heavy pages (#111) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Page 1 of the heaviest person and work pages is pre-rendered by a pipeline job and served from a table by the read-only website; pages carry cache headers for browsers and Cloudflare.

**Architecture:** A render version (hash of the `catalogue` package and the HTML-shaping settings) and the data version (`max(public_figures.computed_at)`) describe a rendered page. The job `prerender` renders candidates through the website's own Flask app into `page_cache`; the person and work views answer from it when the render version matches and the entity still exists. An `after_request` hook and the two views set `Cache-Control`, `ETag` and `304`.

**Tech Stack:** Python 3, Flask (test client for rendering), psycopg 3, PostgreSQL, Terraform (azurerm), pytest in Docker.

**Spec:** `docs/superpowers/specs/2026-12-13-page-cache-design.md`

## Global Constraints

- The website stays read-only: no code path of `catalogue/web` writes to the database.
- Migration 020 is schema only (renumbered from 019, taken by #165 SBN; 018 is #159's `search_figures`, 017 is `main`'s `drop_person_name_trgm`).
- Only page 1 without query string is cached: `/<lang>/person/<id>`, `/<lang>/work/<id>`.
- Candidates: persons with `person_figures.public_credits >= 300`, works with `work_figures.public_discs >= 100`, count descending, ties by id.
- Render timeout in the job: statement timeout 60,000 ms; pages slower than 10 s are logged.
- Headers: person/work pages `Cache-Control: public, max-age=600` + weak ETag + `304`; other HTML 200 pages `Cache-Control: public, max-age=600`; search `Cache-Control: no-store`; `/health*`, `/robots.txt`, redirects and error responses get no `Cache-Control` from this change.
- English only in code, comments, docs, commit messages; every commit has `Refs #111` and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Tests: `docker compose -p eerc-search-perf run --rm test pytest <path> -q -p no:cacheprovider`; never two test runs at once on that project. Check `docker ps` for `eerc-catalogue-run-*` first.
- Writes to the local `catalogue` database (Task 6) only with the owner's OK.

## Review Focus

1. A person merged away after pre-rendering (person deleted, `person_redirect` row): the URL answers with the 301 redirect, never with the cached page. Test in Task 2.
2. A deploy that changes a template: rows of the old render version are ignored at once. Test in Task 1 (version changes) and Task 2 (row with another version not served).
3. A cached page and a live render of the same data and code are byte-identical. Test in Task 4.
4. A `prerender --limit` sample run does not delete the rows of pages outside the sample. Test in Task 4.
5. A request with a query string (`?page=2`, `?page=1`) always renders live. Test in Task 2.

---

### Task 1: Migration 020 and the render version

**Files:**
- Create: `catalogue/db/migrations/019_page_cache.sql`, `catalogue/web/page_cache.py`
- Modify: `catalogue/web/__init__.py` (`create_app`: `RENDER_VERSION`, `PAGE_CACHE_READ`)
- Test: `tests/unit/catalogue/web/test_page_cache_version.py`, `tests/integration/catalogue/test_migrations.py`

**Interfaces:**
- Produces:
  - table `page_cache (path text primary key, data_version timestamptz, render_version text not null, body text not null, rendered_at timestamptz not null default now(), render_ms integer not null)`; `data_version` nullable (no figures snapshot yet).
  - `HTML_SETTINGS = ("APP_ENV", "PLATFORM_NAME", "IMPRINT_NAME", "IMPRINT_ADDRESS", "IMPRINT_EMAIL", "LANGUAGES")` in `catalogue/web/page_cache.py`.
  - `render_version(config: Mapping, root: Path = <catalogue package dir>) -> str`: sha256 hex (first 16 chars) over every file below `root` (relative path + bytes, sorted by path, skipping `__pycache__` directories and `*.pyc`) and the values of `HTML_SETTINGS` from `config`.
  - `app.config["RENDER_VERSION"]` set in `create_app` after the config is final; `app.config["PAGE_CACHE_READ"]` default `True`.

- [ ] **Step 1: Write the tests:** `test_same_files_and_settings_same_version` (two calls on a `tmp_path` tree → equal); `test_changed_file_changes_version`; `test_changed_setting_changes_version` (`PLATFORM_NAME`); `test_pycache_is_ignored` (adding `__pycache__/x.pyc` keeps the version); `test_migration_019_page_cache` (columns present, in `test_migrations.py`); `test_app_has_render_version` (`create_app({...})` → 16 hex chars).
- [ ] **Step 2: Run** `... pytest tests/unit/catalogue/web/test_page_cache_version.py tests/integration/catalogue/test_migrations.py -k "version or 019"`. Expected: FAIL (module/table missing).
- [ ] **Step 3: Implement** the migration (header comment: what is cached, who writes it, that the website only reads it, that truncating is always safe), `render_version`, and the two config values.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `Add the page cache table and the render version`.

### Task 2: The website serves cached pages

**Files:**
- Modify: `catalogue/web/page_cache.py`, `catalogue/web/views.py` (`person`, `work`)
- Test: `tests/integration/catalogue/web/test_web_page_cache.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `CachedPage` dataclass `(body: str, data_version: datetime | None)`.
  - `cached_page(conn, kind: str, entity_id: int, path: str, render_version: str) -> CachedPage | None`: one query; `kind` is `"person"` or `"work"` (table and redirect table chosen from a fixed dict, never from input); returns the row only if its `render_version` matches, the entity row exists and no `<kind>_redirect` row has `old_id = entity_id`. Any `psycopg.Error` → roll back and return None.
  - In `person`/`work` views: when `PAGE_CACHE_READ` and `not request.args`, try `cached_page(get_db(), ..., request.path, current_app.config["RENDER_VERSION"])` before anything else; on a hit return `Response(body, 200, mimetype="text/html")`.

- [ ] **Step 1: Write the tests** (insert `page_cache` rows directly with a marker body such as `<p>cached-marker</p>`; data from `tests.catalogue_web_data`):
  - `test_cached_person_page_is_served` (row with the app's render version → body equals the marker).
  - `test_other_render_version_renders_live` (Review Focus 2).
  - `test_older_data_version_is_still_served` (row with `data_version` before the current `public_figures.computed_at` → marker served; owner decision).
  - `test_merged_person_redirects_not_cached` (Review Focus 1: row for person A, then `merge_persons(conn, B, A)` → 301 to B).
  - `test_query_string_renders_live` (Review Focus 5: `?page=1` → live, no marker).
  - `test_cached_work_page_is_served` and `test_redirected_work_not_cached` (`work_redirect` row → 301).
  - `test_missing_table_falls_back_to_live` (monkeypatch `cached_page`'s query to raise `psycopg.errors.UndefinedTable` → 200 live page).
  - `test_cache_read_off_renders_live` (`create_app({"PAGE_CACHE_READ": False, ...})` → live).
- [ ] **Step 2: Run** `... pytest tests/integration/catalogue/web/test_web_page_cache.py`. Expected: FAIL.
- [ ] **Step 3: Implement** `cached_page` and the view hook. The connection stays `read_only`.
- [ ] **Step 4: Run** the file plus `tests/integration/catalogue/web/test_web_person_page.py tests/integration/catalogue/web/test_web_work_page.py`. Expected: PASS.
- [ ] **Step 5: Commit** `Serve pre-rendered person and work pages from the page cache`.

### Task 3: Cache headers

**Files:**
- Modify: `catalogue/web/page_cache.py`, `catalogue/web/views.py`, `catalogue/web/__init__.py` (the `after_request` hook)
- Test: `tests/integration/catalogue/web/test_web_cache_headers.py`

**Interfaces:**
- Consumes: Task 2.
- Produces:
  - `current_data_version(conn) -> datetime | None` (`select max(computed_at) from public_figures`).
  - `page_etag(data_version: datetime | None, render_version: str, path: str) -> str` (sha256 hex of the three, first 20 chars).
  - Person/work responses (cached or live, 200 only): `response.set_etag(page_etag(...), weak=True)`, then `response.make_conditional(request)`; the cached response uses the row's `data_version`, a live render `current_data_version`.
  - `after_request`: endpoint `views.search` → `Cache-Control: no-store`; other endpoints with status 200 and `text/html`, except `views.health*` and `views.robots_txt` → `Cache-Control: public, max-age=600` unless already set.

- [ ] **Step 1: Write the tests:** `test_person_page_has_etag_and_max_age`; `test_matching_if_none_match_gives_304` (second request with the ETag → 304, empty body); `test_cached_and_live_etag_differ_by_data_version` (row with an older data version → its ETag; after deleting the row, live → another ETag); `test_disc_page_has_max_age_but_no_etag`; `test_search_is_no_store`; `test_redirect_and_404_have_no_cache_control`; `test_health_has_no_cache_control`.
- [ ] **Step 2: Run** `... pytest tests/integration/catalogue/web/test_web_cache_headers.py`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `... pytest tests/integration/catalogue/web tests/unit/catalogue/web`. Expected: PASS.
- [ ] **Step 5: Commit** `Send cache headers, ETag and 304 for catalogue pages`.

### Task 4: The prerender job

**Files:**
- Create: `catalogue/prerender.py`
- Modify: `catalogue/jobs.py` (command `prerender [--limit N]`, docstring), `catalogue/jobs.py` `_load_works` (ends with `refresh_figures(conn)` inside the lock)
- Test: `tests/integration/catalogue/test_prerender.py`, `tests/integration/catalogue/test_jobs.py`

**Interfaces:**
- Consumes: Tasks 1-3; `person_figures`, `work_figures`, `refresh_figures` (#159).
- Produces:
  - `MIN_CREDITS = 300`, `MIN_DISCS = 100`, `RENDER_TIMEOUT_MS = 60000`, `SLOW_MS = 10000`, `BATCH = 50`.
  - `candidate_paths(conn, languages: Sequence[str], limit: int | None = None) -> list[tuple[str, str, int]]` → `(path, kind, id)`: persons by count descending, then works by count descending (ties by id); `limit` cuts this entity list before the languages are applied.
  - `rendering_app() -> Flask`: `create_app({"PAGE_CACHE_READ": False, "STATEMENT_TIMEOUT_MS": str(RENDER_TIMEOUT_MS), "RATELIMIT_ENABLED": False})`.
  - `prerender(conn, app: Flask, limit: int | None = None) -> dict[str, int]` with keys `rendered`, `up_to_date`, `skipped` (non-200), `deleted`; writes only rows whose `data_version` or `render_version` differ from the current ones; deletes rows not among the candidates only when `limit is None`; commits every `BATCH` pages; logs each page over `SLOW_MS` and progress via `catalogue.progress.Progress`.
  - `main(limit: int | None = None)`: connects, takes `pipeline_lock`, runs `prerender`, prints the stats.

- [ ] **Step 1: Write the tests** (lower the thresholds with `monkeypatch.setattr(prerender, "MIN_CREDITS", 1)` etc.; data via `tests.catalogue_web_data` and `refresh_figures`):
  - `test_prerender_stores_candidates` (one person, one work → two rows, `render_version` = app's).
  - `test_cached_page_equals_live_render` (Review Focus 3: body of the row == `web.get(path).data` of a normal app with `PAGE_CACHE_READ` False).
  - `test_repeat_run_renders_nothing` (second run: `rendered == 0`, `up_to_date == 2`).
  - `test_new_data_version_rerenders` (`refresh_figures` after a data change → `rendered == 2`).
  - `test_non_candidate_rows_deleted_on_full_run_only` (Review Focus 4: row for a non-candidate path survives `limit=1`, is deleted by a full run).
  - `test_redirected_person_skipped` (candidate merged away between figures and render → `skipped == 1`, no row).
  - `test_prerendered_page_has_no_localhost_link` (`"http://localhost" not in body`).
  - `test_prerender_job_runs_under_lock` and `test_load_works_refreshes_figures` in `test_jobs.py`.
- [ ] **Step 2: Run** `... pytest tests/integration/catalogue/test_prerender.py tests/integration/catalogue/test_jobs.py -k "prerender or load_works"`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same plus `tests/integration/catalogue/test_pipeline.py`. Expected: PASS.
- [ ] **Step 5: Commit** `Pre-render the heaviest person and work pages in a pipeline job`.

### Task 5: Terraform settings shared with the job, and docs

**Files:**
- Modify: `infra/environment/web.tf` (local `html_settings`), `infra/environment/jobs.tf`, `docs/operations.md`, `docs/pipeline.md`
- Test: `tests/unit/test_deploy_workflows.py` (or a new `tests/unit/test_infra_settings.py` in its style)

**Interfaces:**
- Produces: `local.html_settings` = `PLATFORM_NAME`, `CATALOGUE_LANGUAGES`, plus the imprint values on prod (today's rule in `web.tf`); both the web container and the `eerc-job-*` container use it through one `dynamic "env"` block each. `APP_ENV` stays as is in both.

- [ ] **Step 1: Write the test** `test_job_gets_the_html_settings_of_the_website`: parse `jobs.tf` and `web.tf` as text; both contain `for_each = local.html_settings`; `web.tf` no longer sets `PLATFORM_NAME`/`CATALOGUE_LANGUAGES` in separate `env` blocks.
- [ ] **Step 2: Run** `... pytest tests/unit/test_infra_settings.py`. Expected: FAIL.
- [ ] **Step 3: Change** the Terraform files. If `terraform` is installed locally, run `terraform fmt -check infra/environment`; no plan or apply (that runs in "Start staging" with the owner's OK).
- [ ] **Step 4: Docs.** `docs/operations.md`: new section "Page cache" with the points of the design's section 7. `docs/pipeline.md`: row `prerender` (needs `figures`; runtime from Task 6), `prerender` as the last step of every standard sequence, `load-works` now ends with the figures refresh.
- [ ] **Step 5: Run** the test. Expected: PASS. **Commit** `Share the HTML settings with the job and document the page cache`.

### Task 6: Measurement on the local catalogue

**Files:** none in the repo (scripts in the scratchpad).

- [ ] **Step 1: Ask the owner** before writing to the local `catalogue` database: `migrate` (019, plus `main`'s 017 if still missing: drops `person_name_trgm`), then `prerender --limit 100`. Check `pg_stat_activity` first.
- [ ] **Step 2: Sample.** With the OK: `docker compose run --rm catalogue python -m catalogue.jobs migrate`, then `... prerender --limit 100`. Note seconds per page, pages over 10 s, failures. Extrapolate to all candidates (persons ≥ 300 credits: 1,439; works ≥ 100 discs: 504; languages as locally configured).
- [ ] **Step 3: Decide the full run.** If the extrapolation stays under 30 minutes: full run `... prerender`. Otherwise report the numbers to the owner with a proposal for higher thresholds before running.
- [ ] **Step 4: Check the effect.** For Puccini (person 12), the person at rank 200 and the work with the most links: time `GET /en/person/<id>` against the running website (`http://localhost:5001`) cold after `docker compose restart db` (owner OK; the restart drops the database cache) and warm, cached versus with `?page=1` (live). Expected: cached answers in tens of milliseconds also cold.
- [ ] **Step 5: Comment on #111** with the sample, the full run and the effect table; record the runtime in the `prerender` row of `docs/pipeline.md`, commit `Record the prerender runtime` (`Refs #111`).
