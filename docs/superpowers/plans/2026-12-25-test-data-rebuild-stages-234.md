# Test data through the rebuild stages (#234) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tests load source records through stage A (+ B1, + B2 for web data) instead of `run_import`, so no test calls the old incremental import.

**Architecture:** A test helper `load_records` runs `run_stage_a` on the test database's `public` schema and then the requested B stages on the test's connection. Stage A gets two small production changes: an optional importer override and record/mention ids that continue the table's sequence. Incremental-only tests are deleted, derivation rule tests move to `tests/rebuild/test_stage_a.py`.

**Tech Stack:** Python, pytest, psycopg, PostgreSQL (Docker Compose test service).

**Spec:** `docs/superpowers/specs/2026-12-25-test-data-rebuild-stages-234.md`

## Global Constraints

- No migration, no new dependency. Production changes only in `rebuild/stage_a.py` (`importers` parameter, id start).
- A fresh build schema must still start record and mention ids at 1 (production unchanged).
- Run tests under an own Compose project: `docker compose -p eerc-234 run --rm test pytest <paths>`. Before any Docker test run, check that no local build or data run is going (`docker compose ps`, `pg_stat_activity` on `db`); if one is, stop and ask.
- Targeted tests while working; the full suite (`docker compose -p eerc-234 run --rm test`) once before the PR.
- Every commit message ends with `Refs #234`.
- Tests of old-only functions (`build_works`, `merge_recordings`, `merge_recordings_report`, `record_decision`) only get the new loader; their removal is #236.

## Review Focus

- A second `load_records` call in one test must not collide with the first call's ids (test in Task 2).
- `load_records` after hand-made rows (`add_statement`) must not collide with their ids (test in Task 2).
- B1 re-evaluates every recording in `public`, also hand-made ones: rows added with `add_statement` *before* a load get their link fields rewritten. The helper's docstring says so; tests that set link fields by hand add those rows after loading (checked in Task 5).
- A source code outside `ORDER` passed to `load_records` raises `ValueError` from stage A instead of silently loading nothing (test in Task 3).
- Loading the same external id twice in two calls creates two records (no update as in the old import). A test that relied on update-by-reimport is incremental and is removed, not converted (checked in Task 4/5).

---

### Task 1: Baseline timing

**Files:** none (numbers go into the PR description later; keep them in the scratchpad meanwhile).

- [ ] **Step 1:** In a worktree of `main` (`git worktree add ../eerc-234-base main`), run `docker compose -p eerc-234 run --rm test pytest tests/integration tests/e2e tests/rebuild -q` from the worktree and note the wall time pytest prints.
- [ ] **Step 2:** Remove the worktree (`git worktree remove ../eerc-234-base`).

### Task 2: Stage A id start and importer override

**Files:**
- Modify: `rebuild/stage_a.py` (`_derive`, `_Writer.__init__`, `run_stage_a`)
- Test: `tests/rebuild/test_stage_a.py`

**Interfaces:**
- Produces: `run_stage_a(url: str, schema: str, sources: dict[str, Iterable[SourceRecord]], workers: int = 2, total: int = 0, importers: dict | None = None) -> dict[str, int]`. `importers` maps a source code to an importer module/class overriding `IMPORTERS[code]`; only allowed with `workers=1` (raise `ValueError` otherwise).

- [ ] **Step 1: Write the failing tests** in `tests/rebuild/test_stage_a.py`:

```python
def test_a_second_load_continues_the_ids(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    run_stage_a(rebuild_url, schema, {"dnb": fixture_sources()["dnb"][:2]}, workers=1)
    run_stage_a(rebuild_url, schema, {"slub": fixture_sources()["slub"][:2]}, workers=1)
    with connect_build(schema, rebuild_url) as conn:
        n = conn.execute("select count(*) n, count(distinct id) d from source_record").fetchone()
        m = conn.execute("select count(*) n, count(distinct id) d from mention").fetchone()
    assert n["n"] == n["d"] == 4 and m["n"] == m["d"]

def test_a_fresh_schema_starts_records_and_mentions_at_one(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    run_stage_a(rebuild_url, schema, {"dnb": fixture_sources()["dnb"][:1]}, workers=1)
    with connect_build(schema, rebuild_url) as conn:
        assert conn.execute("select min(id) i from source_record").fetchone()["i"] == 1
        assert conn.execute("select min(id) i from mention").fetchone()["i"] == 1

def test_an_importer_override_derives_the_records(rebuild_url):
    from tests.works_helpers import Sides, record
    schema = create_build_schema(rebuild_url, 1)
    run_stage_a(rebuild_url, schema, {"discogs": [record("s1", "Ave Maria")]}, workers=1,
                importers={"discogs": Sides})
    with connect_build(schema, rebuild_url) as conn:
        assert [r["title"] for r in conn.execute("select title from mention")] == ["Ave Maria"]

def test_an_importer_override_needs_one_worker(rebuild_url):
    from tests.works_helpers import Sides
    schema = create_build_schema(rebuild_url, 1)
    with pytest.raises(ValueError):
        run_stage_a(rebuild_url, schema, {"discogs": []}, workers=2, importers={"discogs": Sides})
```

- [ ] **Step 2:** Run `docker compose -p eerc-234 run --rm test pytest tests/rebuild/test_stage_a.py -v`. Expected: the first and the two override tests FAIL (duplicate ids / unexpected keyword `importers`).
- [ ] **Step 3: Implement.** `_Writer.__init__`: start `source_record` and `mention` with `_start(conn, ...)` like disc and recording (a fresh schema's sequence gives 1). `_derive(item, importers=IMPORTERS)`; `run_stage_a` builds `functools.partial(_derive, importers=IMPORTERS | (importers or {}))` for the in-process `map` and keeps the plain `_derive` for the pool.
- [ ] **Step 4:** Run `pytest tests/rebuild/test_stage_a.py tests/rebuild/test_build.py -v`. Expected: PASS (the full fixture build still matches, so ids in production are unchanged).
- [ ] **Step 5: Commit** `Let stage A continue ids and take an importer override`.

### Task 3: Test loader `load_records`

**Files:**
- Modify: `tests/rebuild_helpers.py`
- Test: `tests/integration/catalogue/test_load_records.py` (new)

**Interfaces:**
- Consumes: `run_stage_a(..., importers=...)` from Task 2.
- Produces: `load_records(conn, sources: dict[str, list[SourceRecord]], *, importers: dict | None = None, stages: tuple[str, ...] = ("b1",), store: Path | None = None) -> None`. Commits `conn`, runs stage A into `public` with the URL from `CATALOGUE_DATABASE_URL` (`assert_test_database`), `workers=1`, then each stage of `stages` in build order on `conn` (`"b1"` → `run_recordings(conn)`, `"b2"` → `run_persons(conn, store or <empty temp folder>)`), committing after each. Unknown stage name → `ValueError`. Docstring states: B stages re-evaluate every row in `public`, so hand-made link fields must be added after loading.

- [ ] **Step 1: Write the failing tests** (fixture `catalogue_db`):

```python
def test_load_records_writes_and_links_the_fixtures(catalogue_db):
    load_records(catalogue_db, {"slub": slub.read(FIXTURES), "dnb": dnb.read(FIXTURES)})
    assert catalogue_db.execute("select count(*) n from mention where link_status is not null").fetchone()["n"] > 0

def test_load_records_after_hand_made_rows_keeps_both(catalogue_db):
    add_statement(catalogue_db, external_id="hand-1")
    load_records(catalogue_db, {"dnb": dnb.read(FIXTURES)})
    assert catalogue_db.execute("select count(*) n from source_record where external_id = 'hand-1'").fetchone()["n"] == 1

def test_load_records_with_b2_creates_persons(catalogue_db):
    load_records(catalogue_db, {"dnb": dnb.read(FIXTURES)}, stages=("b1", "b2"))
    assert catalogue_db.execute("select count(*) n from person").fetchone()["n"] > 0

def test_load_records_rejects_an_unknown_source(catalogue_db):
    with pytest.raises(ValueError):
        load_records(catalogue_db, {"closed": []})

def test_load_records_rejects_an_unknown_stage(catalogue_db):
    with pytest.raises(ValueError):
        load_records(catalogue_db, {}, stages=("b9",))
```

- [ ] **Step 2:** Run `pytest tests/integration/catalogue/test_load_records.py -v`. Expected: FAIL (`load_records` missing).
- [ ] **Step 3:** Implement `load_records` as in Interfaces.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5: Commit** `Add a test loader that runs the rebuild stages`.

### Task 4: Move the import rule tests, drop the incremental ones

**Files:**
- Delete: `tests/integration/catalogue/test_import_flow.py`, `tests/integration/catalogue/test_import_runs.py`, `tests/integration/catalogue/test_sbn_import.py`
- Modify: `tests/rebuild/test_stage_a.py`, `tests/rebuild/test_stage_b_recordings.py`

- [ ] **Step 1:** Rewrite as stage A tests (load with `run_stage_a` into a build schema as the existing stage A tests do, same assertions on the written rows): from `test_import_flow.py` `first_run_creates_records_mentions_copies`, `reproduction_record_has_no_mention`, `same_matrix_twice_in_one_record_is_one_mention`, `slub_and_dnb_share_a_recording`, `discogs_mention_creates_no_copy`, `unparsed_matrix_gets_raw_recording`, `same_unparsed_matrix_from_two_sources_shares_recording`, `payload_is_stored_unchanged`, `import_fills_role_columns`, `new_record_gets_disc_and_title`, `importer_without_record_title_leaves_title_empty`, `import_writes_issue_rows`, `placeholder_label_row_has_no_key`, `registry_label_spellings_share_one_recording`, `catalogue_number_value_gets_no_recording`, `discogs_release_without_matrix_imports_two_side_mentions`, `side_uncertain_is_stored`; from `test_import_runs.py` `duplicate_external_id_in_one_run_counts_once`, `same_unparseable_value_twice_in_one_record`; from `test_sbn_import.py` `sbn_import_runs`. Name them `test_stage_a_<what>`. Skip one that an existing stage A test already asserts and say which in the commit message.
- [ ] **Step 2:** Rewrite `withdrawn_mention_is_not_anchor` in `tests/rebuild/test_stage_b_recordings.py`: stage A, then `update source_record set withdrawn_at = now()` for the record, then `run_recordings`, same assertion.
- [ ] **Step 3:** Delete the three old modules (the other tests in them are incremental: second run, decisions, run stats, changed payload, re-import, withdraw on complete run, reappearing record, failed run, batches before failure, repeat SBN import).
- [ ] **Step 4:** Run `pytest tests/rebuild/test_stage_a.py tests/rebuild/test_stage_b_recordings.py -v`. Expected: PASS.
- [ ] **Step 5: Commit** `Check the import rules through stage A, drop incremental tests`.

### Task 5: Swap the loader in the integration tests

**Files:**
- Modify: `tests/works_helpers.py` (`import_sides(conn, *records)` → `load_records(conn, {"discogs": list(records)}, importers={"discogs": Sides})`, drop the `run_import` import)
- Modify: every module that calls `run_import`: `test_catalog_evidence_db.py`, `test_jobs.py`, `test_label_propose.py`, `test_merge_recordings.py`, `test_merge_recordings_report.py`, `test_persons.py`, `test_person_duplicates_report.py`, `test_pipeline.py`, `test_quality_sample_db.py`, `test_recording_evidence_db.py` (all under `tests/integration/catalogue/`)

- [ ] **Step 1:** Replace each `run_import(conn, importer, records, complete=...)` with `load_records(conn, {importer.SOURCE_CODE: list(records)})` (custom importer classes: pass `importers={code: cls}`). Where a test read `RunStats`, query the database instead. Where a test imports the same external id twice to change it, it is incremental: remove it and list it in the commit message. Where hand-made link fields come before a load, move them after it.
- [ ] **Step 2:** Run `pytest tests/integration/catalogue -v -k "not web"` plus `tests/integration/catalogue/works tests/integration/catalogue/cce`. Expected: PASS. A changed expectation is fixed only when the new value is what the build writes; list every such change in the commit message.
- [ ] **Step 3:** `grep -rn "run_import\|importers.flow import run_import" tests` lists only `tests/catalogue_web_data.py`.
- [ ] **Step 4: Commit** `Load integration test data through the rebuild stages`.

### Task 6: Web and e2e test data

**Files:**
- Modify: `tests/catalogue_web_data.py` (`load_fixtures`)
- Modify as needed: `tests/integration/catalogue/web/*.py`, `tests/e2e/catalogue/*.py`

- [ ] **Step 1:** `load_fixtures(conn)` becomes `load_records(conn, {code: m.read(FIXTURES) for code, m in (("slub", slub), ("dnb", dnb), ("bnf", bnf), ("discogs", discogs))}, stages=("b1", "b2"))`; drop the `run_import`, `create_persons_from_hints`, `resolve_credits` imports. `write_issues` stays (used by `_write_issues`).
- [ ] **Step 2:** Run `pytest tests/integration/catalogue/web tests/e2e -v`. Expected: PASS after adjusting expectations to what B2 writes; list each adjusted test and why in the commit message.
- [ ] **Step 3:** `grep -rn "run_import" tests` returns nothing.
- [ ] **Step 4: Commit** `Build the web test data through the rebuild stages`.

### Task 7: Finish

- [ ] **Step 1:** Run the Task 1 command on the branch; compare wall times. If more than 20 % slower, add `light: bool = False` to `run_stage_a` that skips `_drop_load_structures`/restore and the deferred-index table, use it from `load_records`, test it in `test_stage_a.py` (`test_a_light_load_keeps_indexes_and_constraints`), rerun, commit `Let small stage A loads keep the indexes`.
- [ ] **Step 2:** Run the full suite once: `docker compose -p eerc-234 run --rm test`. Expected: all pass.
- [ ] **Step 3:** Fresh reviewer agent (`superpowers:requesting-code-review`), fix findings.
- [ ] **Step 4:** PR with `Closes #234`, the before/after timings, the removed tests and the adjusted expectations.
