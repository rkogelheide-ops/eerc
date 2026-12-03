# Disc level v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every source record belongs to a disc with a stable public page; search and person pages list discs; "single entry" pages and lists disappear.

**Architecture:** New table `disc`; `source_record.disc_id` (filled by a database trigger on insert, backfilled by the migration) and `source_record.title`. A disc page reads the public statements of its records with the existing statement loader. Search keeps computing hits per mention and maps them to discs; the person page groups by disc. `/entry/...` redirects to the disc.

**Tech Stack:** Python 3.12, Flask + Jinja2, psycopg 3, PostgreSQL, Flask-Babel (`messages.po`), pytest + Playwright, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-02-disc-level-design.md`

## Global Constraints

- English code, comments, commit messages and docs; every new UI string in English and German (`catalogue/web/translations/de/LC_MESSAGES/messages.po`, compiled `.mo` committed; command in README "Translations": `pybabel extract … && pybabel update … && pybabel compile …`).
- Terms: English "disc", German "Platte"; "recording" / "Aufnahme" unchanged.
- Never run `docker compose down -v`, `docker volume prune` or anything that removes `eerc_db-data`. The migration must work in place on the full import; no re-import.
- Public visibility: `PUBLIC_SQL` (`s.publishable and r.withdrawn_at is null`). A disc is public if at least one of its records is.
- No cross-record merging in v1: one disc per source record. `disc_redirect` exists but nothing writes to it yet.
- No URL may break: `/recording/<id>`, `/person/<id>`, `/entry/<source>/<id>` (now 301 to the disc).
- Run tests under the worktree's own Compose project (AGENTS.md, "Tests in parallel sessions"): all with `docker compose -p eerc-discs run --rm test`; single files with `docker compose -p eerc-discs run --rm test pytest <path> -v`. In the steps below, `docker compose run --rm test` stands for this.
- Migrations change the schema only (AGENTS.md, revised 2026-12-03): the disc backfill is the job `backfill-discs` (Task 2b), not part of `009`. Web queries must not fail on `source_record.disc_id is null` (records not yet backfilled): they are left out of disc lists, and their entry URL answers 404.
- Do not run anything against the local full database (`catalogue`) without the owner's OK; it is shared with other sessions. Tests use the separate test database.
- No Azure action without the owner's OK.

## Review Focus

1. **Disc whose only records are withdrawn or from a closed source:** withdrawn from a publishable source → 410 with the "withdrawn" note and no data; only closed-source records → 404 (no leak that it exists). Pinned in Task 3.
2. **Discogs record title:** disc head, search and person rows show the release title, not the first track. Pinned in Tasks 2, 3 and 5.
3. **Record with two matrices and record-level copies (DNB/BnF/SLUB):** the disc page lists the copy once, not once per side. Pinned in Task 3.
4. **Number-like search input that is both a catalogue number and a matrix:** catalogue rule wins; several discs → list, not a redirect. Pinned in Task 5.
5. **Payload change on re-import:** mentions are re-derived but the record keeps its disc id (URLs stay stable); title updates. Pinned in Task 2.

---

### Task 1: Check "one record ≈ one disc" per source (no code)

Needs the local full database: ask the owner whether it is free before running anything.

- [ ] **Step 1: Sample per source** records that share label and catalogue number with another record of the same source, and among those how many have disjoint matrices (= likely one record per side):

```sql
set statement_timeout = '60s';
with x as (
  select r.source_id, r.id, lower(regexp_replace(m.label, '[^[:alnum:]]', '', 'g')) lab,
         lower(regexp_replace(m.catalog_no, '[^[:alnum:]]', '', 'g')) cat
  from source_record r join mention m on m.source_record_id = r.id
  where r.id in (select id from source_record tablesample system (1)) and m.catalog_no <> '')
select s.code, count(distinct x.id) sampled,
       count(distinct x.id) filter (where exists (select 1 from mention m2 join source_record r2 on r2.id = m2.source_record_id
         where r2.source_id = x.source_id and r2.id <> x.id
           and lower(regexp_replace(m2.catalog_no, '[^[:alnum:]]', '', 'g')) = x.cat)) shared_catno
from x join source s on s.id = x.source_id group by s.code;
```

- [ ] **Step 2: Report** the numbers to the owner and add them under "Risks and checks" in the spec. This does not block Tasks 2–8 unless the owner decides otherwise.

---

### Task 2: Schema and import (`009_discs.sql`, record title)

**Files:**
- Create: `catalogue/db/migrations/009_discs.sql`
- Modify: `catalogue/importers/model.py` (contract docstring), `catalogue/importers/flow.py` (`_import_batch`), `catalogue/importers/discogs.py`, `dnb.py`, `bnf.py`, `slub.py`
- Test: `tests/integration/catalogue/test_migrations.py`, `tests/integration/catalogue/test_import_flow.py`, `tests/unit/catalogue/test_discogs_importer.py` (+ dnb, bnf, slub)

**Interfaces:**
- Produces: tables `disc (id bigserial pk, created_at)`, `disc_redirect (old_id pk, new_id → disc, merged_at)`; columns `source_record.disc_id bigint references disc(id)` (nullable until the backfill ran everywhere; index `source_record_disc`), `source_record.title text`, `public_figures.discs bigint not null default 0`. Trigger `source_record_disc_insert` (BEFORE INSERT): when `new.disc_id is null`, insert a disc and set it. Every importer module: `record_title(payload: dict) -> str | None`.

- [ ] **Step 1: Write the failing migration test** `test_migration_009_discs(catalogue_db)`:
  - inserting a `source_record` without `disc_id` gives it a disc (`disc_id` not null, row in `disc`); two inserts give two different discs;
  - `disc_redirect`, `source_record.title`, `public_figures.discs` exist.

- [ ] **Step 2: Run it, expect FAIL** — `docker compose run --rm test pytest tests/integration/catalogue/test_migrations.py -v -k 009`

- [ ] **Step 3: Write `009_discs.sql`** — schema only, no `update` of existing rows:

```sql
create table disc (id bigserial primary key, created_at timestamptz not null default now());
create table disc_redirect (old_id bigint primary key, new_id bigint not null references disc(id),
                            merged_at timestamptz not null default now());
alter table source_record add column disc_id bigint references disc(id), add column title text;
alter table public_figures add column discs bigint not null default 0;
create index source_record_disc on source_record (disc_id);
-- trigger function + trigger source_record_disc_insert (before insert, for each row)
```

- [ ] **Step 4: Run the migration test, expect PASS.**

- [ ] **Step 5: Write failing importer tests** `test_record_title` per importer on an existing fixture (`pick(importer, id)`): Discogs returns `payload["title"]` (the release title, different from the first track's title in that fixture); DNB, BnF and SLUB return the same title their `derive` puts on mentions.

- [ ] **Step 6: Implement `record_title(payload)`** in the four importers (DNB: `_title(payload)`; BnF: the joined `200 $a` title used in `derive`, factored into a helper; SLUB: `payload["label"][0]` or None; Discogs: `payload.get("title")`). Add the function to the contract in `model.py`.

- [ ] **Step 7: Write failing flow tests** in `test_import_flow.py`:
  - `test_new_record_gets_disc_and_title`: after `run_import` of a Discogs fixture record, its `source_record` has a `disc_id` and `title == payload["title"]`.
  - `test_changed_payload_keeps_disc`: import a record, change its payload (title differs), import again: same `disc_id`, new `title`, mentions re-derived.

- [ ] **Step 8: Store the title in `_import_batch`**: `insert into source_record (…, title)` for new records and `title = %s` in the update for changed ones, from `importer.record_title(rec.payload)`. `disc_id` comes from the trigger.

- [ ] **Step 9: Run** `docker compose run --rm test pytest tests/integration/catalogue tests/unit/catalogue -v`, expect PASS (fixtures inserting `source_record` by hand keep working because of the trigger).

- [ ] **Step 10: Commit** `Add disc table and record title (009)`.

---

### Task 2b: Backfill job `backfill-discs`

**Files:**
- Create: `catalogue/discs.py` (`backfill(conn, batch_size=10_000, limit=None) -> int`, `main()`), `tests/integration/catalogue/test_disc_backfill.py`
- Modify: `catalogue/jobs.py` (command `backfill-discs`), `.github/workflows/catalogue-job.yml` (option), `tests/integration/catalogue/test_jobs.py`, `docs/operations.md`

**Interfaces:**
- Consumes: Task 2 schema and `record_title` (titles are computed in SQL from the payload / first mention, so the job does not load importers).
- Produces: `backfill(conn, batch_size, limit)` fills `disc_id` (new disc per record) and `title` for rows with `disc_id is null`, in batches ordered by `source_record.id`, one commit per batch; returns the number of records filled; logs with `Progress("discs", total)`. Rows that already have a disc are never touched, so a repeat run is cheap and an interrupted run resumes.

- [ ] **Step 1: Write failing tests:** records inserted with the trigger disabled (`alter table source_record disable trigger source_record_disc_insert` in the test) have no disc; `backfill` gives each a distinct disc, Discogs title from `payload->>'title'`, others from their first mention's title; a second run returns 0 and changes nothing; `batch_size=1` gives the same result; `limit` stops after n records.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** per batch: `with b as (select id from source_record where disc_id is null order by id limit %s for update skip locked), d as (insert into disc (id) select nextval('disc_id_seq') from b returning id) …` (or two statements: assign `nextval` to the batch, then `insert into disc … on conflict do nothing`), then the title update for the same ids. Wire `jobs.py` (under the pipeline lock, like `renormalize`) and the workflow option.
- [ ] **Step 4: Run** backfill and job tests, expect PASS.
- [ ] **Step 5: Runtime estimate, only with the owner's OK** (local `catalogue` DB; check `pg_stat_activity` first): migrate locally, run `python -m catalogue.discs --limit 10000`, extrapolate to all records, write the numbers into the spec ("Risks and checks"). Then the full local run only with the owner's OK.
- [ ] **Step 6: Commit** `Add backfill-discs job`.

---

### Task 3: Disc query and disc page

**Files:**
- Create: `catalogue/web/queries/discs.py`, `catalogue/web/templates/disc.html`, `tests/integration/catalogue/web/test_web_disc_page.py`
- Modify: `catalogue/web/model.py`, `catalogue/web/queries/common.py` (`REDIRECT_TABLES` + `"disc_redirect"`), `catalogue/web/queries/recordings.py` (`load_statements` selects `r.disc_id, r.title record_title`), `catalogue/web/views.py`, `catalogue/web/citation.py` only if needed, `messages.po`
- Test: `tests/integration/catalogue/web/test_web_disc_page.py`, `tests/catalogue_web_data.py`

**Interfaces:**
- Consumes: Task 2 schema.
- Produces:
  - `Statement` gains `disc_id: int` and `record_title: str | None`.
  - `@dataclass(frozen=True) class DiscPage: id: int; statements: tuple[Statement, ...] (public, anchor first); withdrawn: bool` with properties `anchor`, `title` (anchor's `record_title or title`), `year_from`, `sides -> tuple[Statement, ...]` (one per mention, anchor order), `copies -> tuple[CopyInfo, ...]` (de-duplicated by `(institution, shelfmark, listen_url)`, first occurrence wins), `records -> tuple[Statement, ...]` (first statement per `(source_code, external_id)`).
  - `get_disc(conn, disc_id: int) -> DiscPage | None` in `queries/discs.py`: None if the disc does not exist or none of its records is from a publishable source; `withdrawn=True, statements=()` if it has publishable records but none public.
  - `disc_of_record(conn, source_code: str, external_id: str) -> int | None`: disc of a record of a publishable source (withdrawn included), else None.
  - Routes `views.disc` = `/<lang>/disc/<int:id>`, `views.disc_neutral` = `/disc/<int:id>` (302 to the visitor's language, like `recording_neutral`).
  - `tests/catalogue_web_data.add_statement` returns `(recording_id, mention_id)` as before; add helper `disc_of(conn, source: str, external_id: str) -> int`.

- [ ] **Step 1: Write failing tests** in `test_web_disc_page.py`:
  - `test_disc_without_matrix` — `add_statement(external_id="d1", recording_key=None, matrix_raw="", title="Canción / Polo", label="Pathé", catalog_no="X 3460", copy={institution: "BnF", listen_url: "https://x", digitised: True})`; `/en/disc/<id>`: 200, contains "Canción / Polo", "Pathé", "X 3460", "Matrix not given", listen link; `/de/…` contains "Matrize nicht angegeben".
  - `test_disc_sides_link_recordings` — record "d2" with two mentions (`Be 7123` → recording, `Be 7124` → another recording): both matrix chips link to `/en/recording/<id>`.
  - `test_record_level_copy_listed_once` — the two mentions of "d2" each carry the same copy (same institution, shelfmark, listen URL): the institution appears once under "Preserved in".
  - `test_discogs_disc_shows_release_title` — `load_fixtures`, disc of a Discogs fixture record whose first track title differs from the release title: page `<h1>` is the release title.
  - `test_disc_sources_and_citation` — sources table lists source name, record id and catalogue link; citation contains label, catalogue number and `/disc/<id>`; no "Mx. no." when no matrix.
  - `test_withdrawn_disc_is_410` (data not shown, note in en/de), `test_closed_source_disc_is_404`, `test_unknown_disc_is_404`, `test_neutral_disc_url_redirects_to_language`, `test_disc_redirect_is_followed` (insert a `disc_redirect` row by hand → 301 to the new id).

- [ ] **Step 2: Run, expect FAIL.**

- [ ] **Step 3: Implement** model, `get_disc`, `disc_of_record`, the `Statement` fields, views and `disc.html` following the spec sketch (head card: label + catalogue no. chip, title, facts; sections Sides, Performers, Composer / text, Dates, Preserved in, Sources, Cite this disc). Reuse `_performers` / `_credit_entries` (they take any object with `.statements`), `person_authorities`, `listen_link`, `matrix_chip`, `catalogue_link`. Side line: matrix chip linking to the recording when `recording_id` is set; raw matrix without link when unparsed; "Matrix not given (no source names it)" when `matrix_raw == ""`. Citation via `format_citation(..., matrix=None, catalog_no=anchor.catalog_no, url=<neutral disc URL>)`. JSON-LD `MusicRelease` with name, catalogNumber, recordLabel, url.

- [ ] **Step 4: Add translations** (extract, update, fill German, compile) and run the disc tests plus `tests/unit/catalogue/web/test_web_translations.py`, expect PASS.

- [ ] **Step 5: Commit** `Add disc page`.

---

### Task 4: Entry URLs redirect, recording page links discs

**Files:**
- Modify: `catalogue/web/views.py` (`entry`, `entry_neutral`, `recording`), `catalogue/web/queries/recordings.py` (`get_recording`), `catalogue/web/model.py`, `catalogue/web/templates/recording.html`, `catalogue/web/templates/macros.html` (drop `statement_block`), `catalogue/web/perfcheck.py`, `messages.po`
- Delete: `catalogue/web/queries/entries.py`, `catalogue/web/templates/entry.html`, `EntryPage`, `tests/integration/catalogue/web/test_web_entry_page.py`
- Create: `tests/integration/catalogue/web/test_web_entry_redirect.py`
- Modify tests: `test_web_recording_page.py`, `test_web_recording_query.py`, `tests/unit/catalogue/web/test_web_macros.py`

**Interfaces:**
- Consumes: `disc_of_record`, `views.disc` (Task 3).
- Produces: `@dataclass(frozen=True) class DiscRef: id: int; label: str | None; catalog_no: str | None; source_name: str; other_sides: tuple[RecordingRef, ...]`. `RecordingPage.couplings` is replaced by `discs: tuple[DiscRef, ...]` (one per disc of the recording's public statements, anchor order; `other_sides` = other recordings on that disc's public records).

- [ ] **Step 1: Write failing tests:**
  - `test_entry_redirects_to_disc` — `/en/entry/dnb/<id>` → 301 to `/en/disc/<disc>`; `/entry/dnb/<id>` (neutral) ends at the disc; slashes in BnF ARK ids work (`/en/entry/bnf/ark:/12148/cb…`).
  - `test_entry_of_withdrawn_record_redirects` (target answers 410), `test_entry_unknown_or_closed_is_404`.
  - Recording page: `test_sources_link_to_disc` (source name links to `/en/disc/<id>`), `test_issued_on_lists_discs` (section "Issued on" / "Erschienen auf" with label + catalogue number linking to the disc and the other side's matrix chip linking to its recording); remove assertions on "Other side".

- [ ] **Step 2: Run, expect FAIL.**

- [ ] **Step 3: Implement**; delete entry query, template, model and macro; switch perfcheck's `get_entry` case to `get_disc` (target 50 ms) on the disc of the first public DNB record.

- [ ] **Step 4: Run** `docker compose run --rm test pytest tests/integration/catalogue/web tests/unit/catalogue/web -v`, expect PASS.

- [ ] **Step 5: Commit** `Redirect entry URLs to discs and link discs from recordings`.

---

### Task 5: Search lists discs

**Files:**
- Modify: `catalogue/web/queries/search.py`, `catalogue/web/model.py`, `catalogue/web/views.py` (`search`), `catalogue/web/templates/search.html`, `catalogue/web/templates/macros.html` (`row_list`), `messages.po`
- Test: `tests/integration/catalogue/web/test_web_search.py`, `tests/unit/catalogue/web/test_web_macros.py`

**Interfaces:**
- Consumes: `source_record.disc_id`, `source_record.title` (Task 2), `views.disc` (Task 3).
- Produces:
  - `ListRow` is replaced by `@dataclass(frozen=True) class DiscRow: disc_id: int; year_from: int | None; date_text: str | None; title: str | None; performers: tuple[str, ...]; matrices: tuple[tuple[str, bool], ...]  # (matrix_raw, uncertain) of the disc's public sides, non-empty only; catalog_no: str | None; label: str | None; listen_url: str | None; access_note: str | None; categories: tuple[str, ...]`. Title = anchor record title (fallback mention title).
  - `SearchResults`: fields `query, redirect, persons, discs: Page, truncated`; `redirect: tuple[str, int] | None` with `("disc", id)` or `("recording", id)`.
  - `row_list(rows, show)` renders `DiscRow`; every link goes to `views.disc`; matrices shown as chips without own link.

- [ ] **Step 1: Write failing tests** (replace the recording/entry list tests):
  - `test_hits_are_discs` — a title matching one linked and one unlinked statement gives two disc rows, heading "Discs" / "Platten", no "Single entries".
  - `test_one_disc_per_record_even_with_two_matching_sides` — both mentions of one record match: one row.
  - `test_exact_catalogue_one_disc_redirects_to_disc`, `test_exact_catalogue_several_discs_lists` (same catalogue number in dnb and bnf → list of 2, no redirect).
  - `test_catalogue_rule_wins_over_matrix` — input that is an exact catalogue number of one disc and an exact matrix of a recording on another disc → redirect to the disc.
  - `test_exact_matrix_one_recording_redirects_to_recording` (no catalogue hit).
  - `test_filters_apply_per_disc` — label family from the anchor's label, year range over the disc's mentions, "listenable" if any copy is.
  - `test_discogs_row_shows_release_title`.
  - Pagination: total counts discs.

- [ ] **Step 2: Run, expect FAIL.**

- [ ] **Step 3: Implement.** `_hits` returns `(disc_ranks: dict[int, int], catalog_exact_discs: set[int], matrix_exact_recordings: set[int], truncated: bool)`; each branch selects `r.disc_id` and a `kind` column (`'matrix' | 'catalog' | 'fuzzy'`). Redirect rule (no filter set): `catalog_exact_discs` non-empty → `("disc", id)` if exactly one, else no redirect; otherwise exactly one `matrix_exact_recordings` → `("recording", id)`. `_disc_rows` aggregates public mentions per `r.disc_id` (min/max year, anchor by `ANCHOR_ORDER`, listenable, `array_agg` of distinct non-empty `matrix_raw` with `matrix_uncertain`); family filter via `matrix_family(anchor label)`. Sorting as today: rank, year, then anchor matrix or record id. The view redirects with `url_for("views.disc" | "views.recording", id=…)`. Update the source note text (no "Single entries").

- [ ] **Step 4: Translations, run** search and macro tests, expect PASS.

- [ ] **Step 5: Commit** `List discs in search results`.

---

### Task 6: Person page lists discs

**Files:**
- Modify: `catalogue/web/queries/persons.py`, `catalogue/web/model.py` (`PersonPage.counts`), `catalogue/web/templates/person.html`, `messages.po`
- Test: `tests/integration/catalogue/web/test_web_person_page.py`

**Interfaces:**
- Consumes: `DiscRow`, `row_list` (Task 5).
- Produces: `PersonPage.counts == {"discs": n}`; `rows: Page` of `DiscRow` (one per disc with a public statement crediting the person; `categories` = the person's role categories on that disc).

- [ ] **Step 1: Write failing tests:** `test_person_rows_are_discs` (a person credited on a linked and an unlinked statement of two records → 2 rows linking to discs, heading "Discs"), `test_person_credited_on_both_sides_counts_one_disc`, `test_person_page_pagination_counts_discs`; adapt existing assertions on "Recordings"/"entries".

- [ ] **Step 2: Run, expect FAIL.**

- [ ] **Step 3: Rewrite `PERSON_PAGE_SQL`** to partition and group by `r.disc_id` instead of `recording_id` / unlinked mention (anchor per disc by `ANCHOR_ORDER`, sort by year, then anchor matrix, then record id), title from `r.title`; keep the single-statement structure (one read of the person's mentions).

- [ ] **Step 4: Run** person tests, expect PASS.

- [ ] **Step 5: Commit** `List discs on person pages`.

---

### Task 7: Figures, start and sources pages

**Files:**
- Modify: `catalogue/figures.py` (`FIGURES_SQL`, `COLUMNS` + `"discs"` = `count(distinct r.disc_id)`), `catalogue/web/queries/sources.py` (`catalogue_counts` + `discs`), `catalogue/web/templates/start.html`, `catalogue/web/templates/sources.html` if it names entries, `messages.po`
- Test: `tests/integration/catalogue/web/test_web_sources_pages.py`, `tests/integration/catalogue/test_pipeline.py` (figures snapshot)

- [ ] **Step 1: Write failing tests:** snapshot and live figures contain `discs` (fixtures: number of public source records); start page shows "<n> discs" / "<n> Platten" next to recordings.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement**; update start-page wording that refers to single entries or "cross-referenced by matrix number" only if it becomes wrong (copy edits stay minimal; owner reviews wording at the end).
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `Count discs in public figures`.

---

### Task 8: Browser tests, docs, full run, local rehearsal

**Files:**
- Modify: `tests/e2e/catalogue/test_web_browser.py` (journey: search → disc → recording; language switch keeps the disc), `README.md` (URLs: `/disc/<id>`, entry redirect), `docs/catalogue-frontend-perf.md` (disc case), spec status line.

- [ ] **Step 1: Update e2e tests**; add `test_search_disc_recording_journey` (search a title → disc row → side chip → recording page → "Issued on" back to the disc).
- [ ] **Step 2: Full run** `docker compose run --rm test`, expect all PASS; report the summary line.
- [ ] **Step 3: Local rehearsal, only with the owner's OK** (DB shared with other sessions): `docker compose run --rm catalogue python -m catalogue.db.migrate` on the full import, then `python -m catalogue.discs` (backfill); record both runtimes; run `python -m catalogue.figures`; run `python -m catalogue.web.perfcheck`; all cases ok. Look at the two pages from the owner's screenshots (BnF cb45419521k → disc; recording 311304 → "Issued on").
- [ ] **Step 4: Commit** `Document the disc level`; staging rollout is a separate step with the owner's OK.
