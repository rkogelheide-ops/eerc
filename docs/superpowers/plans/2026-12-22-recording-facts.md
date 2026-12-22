# Recording facts (performers, works) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Carry linked performers and work links from one confirmed public entry of a recording to the other entries of the same recording, marked as derived, shown on the website and scored by the gate.

**Architecture:** Migration 029 adds `mention_derived_person` and `mention_derived_work`. Build step B8 (`rebuild/stage_b_facts.py`) fills them after B7, writing only changed rows. `catalogue/recording_facts.py` holds the SQL: the fill statements, the shared read fragments that re-check "same recording, both confirmed and public" at read time, and the owner sample. The web queries and the gate read own and derived links through these fragments; no merge, duplicate, kind or figures step reads them.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL 17, Flask/Jinja, pytest (Docker `test` service).

**Spec:** `docs/superpowers/specs/2026-12-22-recording-facts-design.md`

## Global Constraints

- Givers and receivers: `m.link_status = 'confirmed'`, `m.recording_id is not null`, `s.publishable and r.withdrawn_at is null` (`PUBLIC_SQL`). Candidate links neither give nor receive.
- Performing roles: `catalogue.roles.PERFORMING`. Placeholder persons (`person.kind = 'placeholder'`) are never given.
- Performer receiver: no own credit with `person_id` not null, a performing role category and a non-placeholder person.
- Work receiver: no own `mention_work` row with `status <> 'rejected'`. Givers' links: `status <> 'rejected' and not side_uncertain`. `title_kind` and `method` come from the origin's link; weak methods (`WEAK_METHODS`) stay weak.
- Origin: first giving entry in `ANCHOR_ORDER` (`catalogue.web.queries.recordings`).
- Derived rows are never read by B1-B7, `catalogue.figures` (`person_figures`, `work_figures`), duplicate or kind steps, or search text matching.
- Mark texts: "Performer from another entry for this recording (%(source)s)", "Work from another entry for this recording (%(source)s)", same markup as `derived_year`.
- Migration is schema only. Tests run as `docker compose -p eerc-facts run --rm test ...`. No full build without the owner's OK. Commits end with `Refs #129` and the Co-Authored-By line.

## Review Focus

- An entry whose recording is split (receiver and origin now on different recordings) still shows the derived person: the read fragment must hide it. Test in Task 2.
- A receiver whose origin record is withdrawn or whose origin link became `candidate`: hidden at read time. Test in Task 2.
- A person linked on the receiver itself in a writer role (composer) and given as a performer from the origin: the derived performer row is written (receiver has no own performing link) and the disc page shows both entries without merging them into one derived entry. Test in Task 3.
- Person page for a person with only derived discs: listed, counted, page exists (not 404). Test in Task 4.
- Rerun of B8 on unchanged data writes 0 rows; a removed giver deletes its derived rows. Test in Task 1.

---

### Task 1: Tables and build step B8

**Files:**
- Create: `catalogue/db/migrations/029_mention_derived.sql`
- Create: `catalogue/recording_facts.py`
- Create: `rebuild/stage_b_facts.py`
- Modify: `rebuild/build.py` (STEPS, steps dict)
- Modify: `docs/pipeline.md` (B8 row)
- Test: `tests/integration/catalogue/test_recording_facts.py`, `tests/integration/catalogue/test_migrations.py`, `tests/rebuild/test_build.py` (only if it lists steps literally)

**Interfaces:**
- Produces: tables `mention_derived_person(mention_id, person_id, role_category, origin_mention_id)` PK (mention_id, person_id, role_category), index on `person_id`; `mention_derived_work(mention_id, work_id, origin_mention_id, title_kind, method)` PK (mention_id, work_id), index on `work_id`. All FKs `on delete cascade`.
- Produces: `rebuild.stage_b_facts.run_recording_facts(conn) -> dict[str, int]` with keys `derived_performers`, `derived_works`, `performer_receivers`, `work_receivers`, `rows_written`.
- Produces: `catalogue.recording_facts.DERIVED_PERSON_SQL`, `DERIVED_WORK_SQL` (select statements of the wanted rows), used by B8 and the sample.

- [ ] **Step 1: Write the failing tests** in `test_recording_facts.py`, data via `tests.catalogue_web_data.add_statement`/`add_person`/`add_work`/`link_work`:
  - `test_performer_goes_to_entry_without_linked_performer`: discogs entry credits person P as `vocal`; dnb entry of the same recording credits "Caruso" unlinked as `vocal`. After `run_recording_facts`: one row (dnb mention, P, 'vocal', origin = discogs mention); result `derived_performers == 1`, `performer_receivers == 1`.
  - `test_entry_with_own_linked_performer_receives_nothing`.
  - `test_placeholder_is_not_given` (`update person set kind = 'placeholder'`).
  - `test_candidate_and_withdrawn_neither_give_nor_receive`.
  - `test_work_goes_to_entry_without_work_link_keeping_method`: origin link `method='title_only'`, `title_kind='translation'` → derived row carries both.
  - `test_side_uncertain_link_is_not_given`.
  - `test_rerun_writes_nothing_and_removed_giver_deletes_rows`: second run `rows_written == 0`; delete the giver's credit, rerun → row gone.
  - `test_migration_029_mention_derived` in `test_migrations.py`: insert a row, delete the receiving mention, row gone (cascade).
- [ ] **Step 2: Run them, expect FAIL** (`ModuleNotFoundError: rebuild.stage_b_facts` / relation does not exist).
  Run: `MSYS_NO_PATHCONV=1 docker compose -p eerc-facts run --rm test pytest tests/integration/catalogue/test_recording_facts.py tests/integration/catalogue/test_migrations.py -q`
- [ ] **Step 3: Implement** migration 029 (header comment like 026), the two select statements in `catalogue/recording_facts.py`, and `run_recording_facts`: build the wanted rows into a temp table per kind, `delete` rows not wanted, `insert ... on conflict do update` only where origin/title_kind/method differ, count; log one line like B7. Wire `"B8": in_schema(run_recording_facts)` after B7 in `STEPS` and the dict. Add the B8 row to `docs/pipeline.md` (runtime filled in Task 6).
- [ ] **Step 4: Run the tests, expect PASS** (same command plus `tests/rebuild/test_build.py`).
- [ ] **Step 5: Commit** `Carry performers and works across a recording's entries in build step B8`.

### Task 2: Read fragments that re-check the recording

**Files:**
- Modify: `catalogue/recording_facts.py`
- Test: `tests/integration/catalogue/test_recording_facts.py`

**Interfaces:**
- Produces: `person_links_sql(derived: bool = True) -> str`: a parenthesised relation with columns `mention_id, person_id, role_category, role, name_as_credited, position, derived_from` (origin source name, null for own credits), the union of `mention_person` and valid derived rows. `work_links_sql(derived: bool = True) -> str`: columns `mention_id, work_id, status, method, title_kind, side_uncertain, derived_from`, union of `mention_work` and valid derived rows (`status 'candidate'`, `side_uncertain false`). Valid = receiver and origin both `link_status = 'confirmed'`, same `recording_id`, origin record public and not withdrawn. With `derived=False` each returns only the own table's rows.

- [ ] **Step 1: Failing tests:** `test_split_recording_hides_derived_row` (after B8, set the receiver's `recording_id` to a new recording → `select ... from {person_links_sql()} where mention_id = receiver` returns no derived row); `test_withdrawn_or_candidate_origin_hides_derived_row`; `test_no_derived_returns_own_only`.
- [ ] **Step 2: Run, expect FAIL** (ImportError).
- [ ] **Step 3: Implement** both functions.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `Read derived performers and works only while both entries share the recording`.

### Task 3: Disc page shows derived performers

**Files:**
- Modify: `catalogue/web/model.py` (`Credit.derived_from: str | None = None`)
- Modify: `catalogue/web/queries/common.py` (`credits_by_mention(conn, mention_ids, derived: bool = False)`)
- Modify: `catalogue/web/queries/recordings.py` (`load_statements(..., derived: bool = False)`), `catalogue/web/queries/discs.py` (`get_disc` passes `derived=True`)
- Modify: `catalogue/web/credits.py` (`credit_entries`: entry key `"derived_from"`, the origin source name when every credit of the entry is derived, else None)
- Modify: `catalogue/web/templates/macros.html` (macro `derived_mark(text)`; `derived_year` uses it; `person_name` or `people_list`/`credits_inline` append the mark when `e.derived_from`)
- Modify: translations if the project keeps a catalogue for `_()` strings (check `catalogue/web/translations/`)
- Test: `tests/integration/catalogue/web/test_web_disc_page.py` (or the existing disc page test file)

**Interfaces:**
- Consumes: `person_links_sql()` (Task 2).
- Produces: `credits_by_mention(conn, ids, derived=True)` appends derived credits after the own ones: `name_as_credited` = person name, `role` None, `role_category` from the derived row, `derived_from` = origin source name.

- [ ] **Step 1: Failing tests:** `test_disc_page_marks_derived_performer` (dnb disc page HTML contains the person's name and "Performer from another entry for this recording (Discogs)"); `test_recording_page_shows_no_derived_credit` (recording page HTML has no such text); `test_own_writer_and_derived_performer_stay_two_entries` (Review Focus 3).
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** The recording page keeps `derived=False` (it gathers all entries already).
- [ ] **Step 4: Run, expect PASS**, plus the existing disc and recording page tests.
- [ ] **Step 5: Commit** `Show derived performers on the disc page, marked`.

### Task 4: Person page and disc lists

**Files:**
- Modify: `catalogue/web/queries/persons.py` (`PERSON_MENTIONS_SQL`, `credited`, `get_person`)
- Modify: `catalogue/web/queries/search.py` (`disc_rows`)
- Modify: `catalogue/web/model.py` (`DiscRow.derived_performers: tuple[str, ...] = ()`, `DiscRow.link_source: str | None = None`, `DiscRow.derived_performer_source: str | None = None`)
- Modify: `catalogue/web/templates/macros.html` (the disc row: derived performers after own ones, marked; `link_source` marked next to the title)
- Test: `tests/integration/catalogue/web/test_web_person_page.py`, `tests/integration/catalogue/web/test_web_search.py` (existing search page test file)

**Interfaces:**
- Consumes: `person_links_sql()`, `credits_by_mention(..., derived=True)`.
- Produces: `disc_rows` rows may carry `link_source` (key in the row dict, set by the person and work page queries) → `DiscRow.link_source`.

- [ ] **Step 1: Failing tests:** `test_person_page_lists_derived_disc_marked` (person P linked only on the discogs disc of recording X; the dnb disc of X is listed, count 2, row marked with the performer text); `test_person_with_only_derived_discs_has_page` (Review Focus 4: the person's own credit is only on a confirmed entry of a closed source (`tests.catalogue_web_data.closed_source`), so nothing own is public; the page exists and lists the dnb disc); `test_credited_as_lists_only_source_names`; `test_disc_row_shows_derived_performer` (search result row for the dnb disc shows P marked).
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** `PERSON_MENTIONS_SQL` selects mentions from `person_links_sql()`; per disc `link_source` = origin source when no own credit of the person is among the disc's mentions; `credited` reads only `mention_person` (own names); categories in the header and per row include derived role categories. `disc_rows` fills `derived_performers` from the anchor's derived credits when the anchor has no linked own performer.
- [ ] **Step 4: Run, expect PASS**, plus `tests/integration/catalogue/web/` person and search files.
- [ ] **Step 5: Commit** `List and mark derived discs on person pages and disc lists`.

### Task 5: Work page and person works

**Files:**
- Modify: `catalogue/web/queries/works.py` (`_LINKS_SQL`, `person_works`, the per-work disc counts on the work page; `recording_works` unchanged)
- Test: `tests/integration/catalogue/web/test_web_work_page.py`

**Interfaces:**
- Consumes: `work_links_sql()`.

- [ ] **Step 1: Failing tests:** `test_work_page_lists_derived_disc_marked` (work W linked on the discogs entry; the dnb disc is listed in the origin's `title_kind` group, marked "Work from another entry for this recording (Discogs)"); `test_derived_weak_link_stays_weak`; `test_person_works_counts_derived_disc`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** by reading `work_links_sql()` instead of `mention_work` in these queries; `link_source` per disc when every link of the disc is derived. Ruling already made in the plan: `person_works` counts derived discs too, so the count matches the work page (`work_figures` stays own-only per spec).
- [ ] **Step 4: Run, expect PASS**, plus the existing work page tests.
- [ ] **Step 5: Commit** `List and mark derived discs on work pages`.

### Task 6: Gate, sample, runtime and docs

**Files:**
- Modify: `catalogue/gate/rows.py` (`look_up(..., derived: bool = True)`, `look_up_table(..., derived=True)`), `catalogue/gate/checks.py` (`_SIDE_YEARS`, `composers_recorded_by`, `e_case_sides`, `f7_check` and their callers take `derived`), `catalogue/gate/__main__.py` (`--no-derived`)
- Modify: `catalogue/recording_facts.py` (`main`: `python -m catalogue.recording_facts sample OUT [--seed 129] [--performers 50] [--works 30]`)
- Modify: `docs/pipeline.md` (B8 runtime), `README.md` (sample command, gate flag)
- Test: `tests/integration/catalogue/test_gate.py`, `tests/integration/catalogue/test_recording_facts.py`

**Interfaces:**
- Consumes: `person_links_sql(derived)`, `work_links_sql(derived)`.
- Produces: `write_sample(conn, out: Path, seed: int = 129, performers: int = 50, works: int = 30) -> dict[str, int]`; files `performers.csv` (columns `source, matrix, own_credits, derived_persons, origin_source`) and `works.csv` (`source, matrix, own_works, derived_works, origin_source`).

- [ ] **Step 1: Failing tests:** `test_gate_counts_derived_performer` (a table row found on the dnb entry: `performer_linked` true with derived, false with `derived=False`); `test_gate_b_counts_derived_work_side`; `test_sample_files` (row counts, columns, seed stable).
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect PASS**, then the full suite: `MSYS_NO_PATHCONV=1 docker compose -p eerc-facts run --rm test > <workspace>/suite.txt 2>&1`, tail it. Expected: all passed.
- [ ] **Step 5: Runtime check on local data** (check `pg_stat_activity` first; no other long query): in one transaction on `catalogue` with `statement_timeout = '600s'`, run migration 029's DDL and `run_recording_facts`, print the counts and the time, `rollback`. Expected: counts near the design's (25,867 performer receivers, 5,305 work receivers), time well under 5 minutes. Put the numbers in the B8 row of `docs/pipeline.md`.
- [ ] **Step 6: Commit** `Score the gate with derived facts and sample them for the owner`.

After the plan: final review, then ask the owner for the local build from the branch, the gate with and without `--no-derived`, and the sample (spec, "Order of work"); the PR comes after.
