# Disc page: one sources table with copies — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Merge "Preserved in" and "Catalogue entries" on the record (disc) page into one table: one row per source record, with a "Copy" column listing that record's copies.

**Architecture:** Every copy belongs to a mention of one source record, so `DiscPage` groups copies per record. The template renders one table; the "Preserved in" section goes away.

**Tech Stack:** Flask/Jinja, Babel (`.po`), pytest (integration tests in Docker).

**Spec:** this plan (decided in chat 2026-12-05).

## Global Constraints

- Section keeps `id="h-sources"`, heading "Catalogue entries" (unchanged text).
- Columns, in order: Source · Entry ID · Copy · Catalogue.
- Copy cell per copy: institution, RISM siglum (`mx`), shelfmark (`fact__source`), `listen_link` — same markup as today's list items.
- Empty Copy cell: `source_kind == "discography"` → "None known (discography, not a collection)" (de: "Keins bekannt (Diskographie, keine Sammlung)"); otherwise → "None named" (de: "Keins angegeben"). No extra note: v1 has one record per disc, so the cell says it.
- Old string "known, no copy in a public collection found" is dropped; strings updated with the README's pybabel command (`.mo` is committed).
- Copies deduplicated per record by (institution, shelfmark, listen_url) — the same copy may now appear in two rows if two records name it.
- Recording page unchanged.

## Review Focus

- Record with two mentions carrying the same copy (DNB/BnF/SLUB): copy shown once in that row.
- Record with several copies: all in one cell, one per line, readable on mobile (table already scrolls in `.rows`).
- Holding-source record without copies: "None named", not the discography text.
- German page: new strings translated.

---

### Task 1: Group copies per record, render one table

**Files:**
- Modify: `catalogue/web/model.py:164-186` (`DiscPage.copies`, `DiscPage.records`)
- Modify: `catalogue/web/templates/disc.html:68-106`
- Modify: `catalogue/web/translations/de/LC_MESSAGES/messages.po` (+ compile as the project does)
- Test: `tests/integration/catalogue/web/test_web_disc_page.py`, `tests/integration/catalogue/web/test_web_recording_page.py:124-128`

**Interfaces:**
- Produces: `DiscPage.sources -> tuple[tuple[Statement, tuple[CopyInfo, ...]], ...]` (first statement of each record, its deduplicated copies; record order as `records`). `DiscPage.copies` and `DiscPage.records` are removed (only `disc.html` used them).

- [ ] **Step 1: Tests**
  - `test_record_level_copy_listed_once`: split on `id="h-sources"`; `"SD 1"` count == 1.
  - `test_copy_in_row_of_its_record`: BnF record with `BNF_COPY` → its `<tr>` in `h-sources` contains "SD 1"; `'id="h-preserved"' not in html`.
  - `test_holding_record_without_copy_says_none_named`: DNB record, no copy → "None named" in `h-sources`.
  - `test_no_copy_note_for_discogs_only_is_on_the_record`: expect "None known (discography, not a collection)" in `h-sources`.
- [ ] **Step 2: Run, expect FAIL:** `docker compose run --rm test pytest tests/integration/catalogue/web/test_web_disc_page.py tests/integration/catalogue/web/test_web_recording_page.py -q`
- [ ] **Step 3: Implement** `DiscPage.sources`, the template change and the German strings.
- [ ] **Step 4: Run same command, expect PASS.**
- [ ] **Step 5: Commit** `Merge copies into the disc page's sources table`
