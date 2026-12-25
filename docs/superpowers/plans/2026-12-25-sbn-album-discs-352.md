# SBN album discs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep the discs of SBN album sets (level-2 `njm2` records) in the harvest and import them as ordinary discs.

**Architecture:** `keep()` writes level-2 records of bibliographic level `m` and drops level `a` side records. A new fetch-only mode fetches the IDs listed in an old harvest's `sbn_state.json` and writes a new self-contained harvest folder. The importer reads level-2 discs and, optionally, takes the album title from the 461 link.

**Tech Stack:** Python, pytest, yaz-client (Z39.50) in the `harvest-sbn` container.

**Spec:** `docs/superpowers/specs/2026-12-25-sbn-album-discs-352.md`. Code basis: main after #253 (branch `feature/sides-253`) is merged; Task 4 depends on it.

## Global Constraints

- Issue #352; every commit has the line `Refs #352`. Commit messages in English.
- Tests: each task runs only its own DB-free file with `.venv/Scripts/pytest <file>` from the repo root. DB tests once at the end (Task 6). Never the full suite locally.
- The harvest itself (Task 7) is not run without the owner's OK. No requests to opac.sbn.it in any test (use `FakeRunner` in `tests/unit/catalogue/test_sbn_harvest.py`).
- Side records (`nja2`) stay dropped. Level `2` and `leader[7] == "m"` is a disc.
- Open questions 1 and 2 of the spec decide Tasks 4 and 5; skip a task the owner declines.
- No migration, no data-rule change outside SBN.

## Review Focus

- A level-2 side record (leader `nja2`) must still not reach the records file (Task 2 test).
- A disc fetched twice (once by label query, once by ID) is written once (Task 3 test).
- A level-2 disc whose album is not harvested (59 cases) imports normally; the 461 link is not required (Task 4 test).
- A disc with its own 464 units (DDS0466581) keeps the unit rule of #253 (Task 4 test).
- A level-2 disc without 071 ind1 1 or without 461 still derives one mention (Task 4/5 tests).
- A run interrupted in the fetch-only mode resumes without refetching (Task 3 test).

---

### Task 1: Recognise level-2 discs

**Files:**
- Modify: `catalogue/harvest/sbn_marc.py` (after `level()`)
- Test: `tests/unit/catalogue/test_sbn_marc.py`

**Interfaces:**
- Produces: `is_disc_level2(record: dict) -> bool`, true when `level(record) == "2"` and `leader[7] == "m"`.

- [ ] **Step 1: Write failing tests** `test_level2_disc_is_njm2_not_nja2`: leaders `"01238njm2 22002653i 4500"` and `"01598nim2 2200349 i 4500"` give True; `"01704nja2 22002411i 4500"` False; level 0 and 1 `njm` records False; empty leader False.
- [ ] **Step 2: Run** `.venv/Scripts/pytest tests/unit/catalogue/test_sbn_marc.py -k level2`. Expected: FAIL (name not defined).
- [ ] **Step 3: Implement** `is_disc_level2` in `sbn_marc.py`.
- [ ] **Step 4: Run the same file.** Expected: all PASS.
- [ ] **Step 5: Commit** `Recognise SBN level-2 discs` with `Refs #352`.

### Task 2: Keep album discs in the harvester

**Files:**
- Modify: `catalogue/harvest/sbn.py` (`keep()`, module docstring "Side records are not kept")
- Test: `tests/unit/catalogue/test_sbn_harvest.py`

**Interfaces:**
- Consumes: `is_disc_level2` (Task 1).
- Produces: `keep()` writes a level-2 disc to `sbn_records.jsonl` and still records `state["sides"][bid] = parent`; a level-2 non-disc is only recorded in `sides`.

- [ ] **Step 1: Write failing tests** with the file's own record helpers: `test_album_disc_is_kept_and_listed_as_child` (an in-scope `njm2` with a 461 to album `X`: appears in the records file, `sides[bid] == "X"`); `test_side_record_is_still_dropped` (`nja2` with a 463: not in the file, in `sides`); `test_album_disc_out_of_scope_is_dropped`.
- [ ] **Step 2: Run** `.venv/Scripts/pytest tests/unit/catalogue/test_sbn_harvest.py -k "album_disc or side_record"`. Expected: the first FAIL.
- [ ] **Step 3: Implement.** In `keep()`: for level 2, record in `sides` as today; then `if not is_disc_level2(record): return`; fall through to the existing de-duplication and write. Update the docstring text.
- [ ] **Step 4: Run the whole `test_sbn_harvest.py`.** Expected: all PASS (existing side tests unchanged).
- [ ] **Step 5: Commit** `Keep the discs of SBN album sets in the harvest`, `Refs #352`.

### Task 3: Fetch-only mode for the listed IDs

**Files:**
- Modify: `catalogue/harvest/sbn.py` (new function `fetch_listed(...)`, `--fetch-album-discs` in `main`, README line in `catalogue/harvest/README.md` SBN section and the harvest table)
- Test: `tests/unit/catalogue/test_sbn_harvest.py`

**Interfaces:**
- Consumes: `_Harvest.keep`, `id_query`, `Runner.fetch`.
- Produces: `fetch_listed(runner: Runner, old: Path, out: Path, pause: float = 1.0, sleep=time.sleep) -> int` returning the number of records added. It copies `old/sbn_records.jsonl` to `out`, then for every BID in `old/sbn_state.json["sides"]` not in the file and not in `out`'s state `done` fetches `id_query(bid)` (1 record), calls `keep`, flushes, appends to `done`, saves, sleeps. At the end writes `sbn_done.json` (`records`, `date`, `supplement_of` = the old done marker's `date`, `labels`/`years`/`report` copied from it). Progress through `catalogue.progress.Progress`. The old folder is not changed.

- [ ] **Step 1: Write failing tests** with `FakeRunner` serving by-ID answers: `test_fetch_listed_adds_only_the_discs` (three listed IDs: one `njm2`, one `nja2`, one already in the old file; result: old records plus the one disc; return value 1); `test_fetch_listed_leaves_old_folder_untouched`; `test_fetch_listed_resumes_without_refetching` (stop after the first request by raising in the fake, run again, assert the first ID is requested once in total); `test_fetch_listed_writes_done_marker_with_supplement_date`.
- [ ] **Step 2: Run** with `-k fetch_listed`. Expected: FAIL.
- [ ] **Step 3: Implement** `fetch_listed` and the CLI option (`--fetch-album-discs <old_dir>`, mutually exclusive with `--labels`/`--years` work: it returns before the label loop).
- [ ] **Step 4: Run the whole `test_sbn_harvest.py`.** Expected: PASS.
- [ ] **Step 5: Commit** `Fetch the discs of SBN album sets by ID`, `Refs #352`.

### Task 4: Importer reads level-2 discs

**Files:**
- Modify: `catalogue/importers/sbn.py` (`read()`)
- Test: `tests/unit/catalogue/test_sbn_importer.py`; fixtures in `tests/fixtures/catalogue/sbn_records.jsonl` (add the live records PUV1436823 and DDS0466581 as raw records, from the Z39.50 form) and `catalogue/harvest/extract_fixtures.py` if it filters by level.

**Interfaces:**
- Consumes: `is_disc_level2` (Task 1); #253's `derive()` unchanged.
- Produces: `read()` yields level `0`, `1` and level-2 discs.

- [ ] **Step 1: Write failing tests** `test_read_yields_level2_discs_not_side_records` (fixture dir with `njm2` and `nja2`: only the disc comes out); `test_album_disc_without_units_gives_one_mention_per_matrix` (PUV1436823: catalog_no `DB3823`, matrices `2A032809`, `2A03808`, label "La Voce del Padrone"); `test_album_disc_with_units_uses_the_unit_rule` (DDS0466581: four 464 units follow the #253 rules, catalog_no `AW253`); `test_album_disc_with_unharvested_album_derives` (461 to an ID that is in no file).
- [ ] **Step 2: Run** `.venv/Scripts/pytest tests/unit/catalogue/test_sbn_importer.py -k "level2 or album_disc"`. Expected: FAIL on the read test.
- [ ] **Step 3: Implement** the `read()` condition.
- [ ] **Step 4: Run the whole importer test file.** Expected: PASS.
- [ ] **Step 5: Commit** `Import the discs of SBN album sets`, `Refs #352`.

### Task 5: Sides and title for album discs (only if the owner agrees to open questions 1 and 2)

**Files:**
- Modify: `catalogue/importers/sbn.py` (`derive()`)
- Test: `tests/unit/catalogue/test_sbn_importer.py`

**Interfaces:**
- Produces: for a level-2 disc without 464 units and exactly two matrices: two mentions, sides `A`, `B` in matrix order, `side_uncertain=True`, `side_raw="071$a"`. Helper `_album_title(payload: dict) -> str | None` returning the first 461 `$a`. When the own 200 $a has no word of three or more letters, the mention title is `"<own> (<album title>)"` (own text kept first); otherwise unchanged.

- [ ] **Step 1: Write failing tests** `test_two_matrix_album_disc_gets_sides_a_and_b_uncertain` (REA0337627: 60728 -> A, 60729 -> B); `test_album_disc_with_one_matrix_has_no_side`; `test_fragment_title_gets_album_title` (own title `"2"`, 461 `$a` `Sinfonia no. 5 in "Do minore"` -> `2 (Sinfonia no. 5 in "Do minore")`); `test_real_own_title_is_kept` (UM10312692 keeps its Sonata title); `test_level0_and_level1_discs_unchanged` (the existing expectations).
- [ ] **Step 2: Run with `-k album`.** Expected: FAIL.
- [ ] **Step 3: Implement** in `derive()`, applying the side rule only when `_level(payload) == "2"`.
- [ ] **Step 4: Run the whole importer test file.** Expected: PASS.
- [ ] **Step 5: Commit** `Give SBN album discs sides and a readable title`, `Refs #352`.

### Task 6: DB test and key check, once

- [ ] **Step 1:** `docker ps` for another session's `db-test`; use `-p eerc-352` in the worktree.
- [ ] **Step 2:** `docker compose -p eerc-352 run --rm test pytest tests/integration/catalogue/test_pipeline.py -k sbn`. Expected: PASS (the fixture now has level-2 discs).
- [ ] **Step 3:** Push and wait for green CI (the full suite).

### Task 7: Harvest and build (owner's OK first)

- [ ] **Step 1:** Measure: run `--fetch-album-discs` with `--limit`-style test on 20 IDs into a throwaway folder; extrapolate to 1,562 and post the number on #352.
- [ ] **Step 2:** After the owner's OK: check `df -h /d` (need about 150 MB) and run `docker compose --profile harvest run --rm harvest-sbn /data/<new-date> --fetch-album-discs /data/2026-12-13`.
- [ ] **Step 3:** After the harvest, count added discs and matrices from the new file and post them on #352 ("Done when"). The local build with the new harvest follows the build rules in the memory notes (disk check on C:, owner's OK).
