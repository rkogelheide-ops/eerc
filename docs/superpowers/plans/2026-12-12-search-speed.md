# Search in milliseconds (#98) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every search in `perfcheck` answers in under 100 ms (median, warm cache, local full catalogue), common words included.

**Architecture:** Fix the planner trap in the name branch of the hit query; store public credits per person and public discs per work in two snapshot tables that `refresh_figures` keeps current (writing only changed rows); the persons and works blocks of the search read the snapshot and count live only while it is empty.

**Tech Stack:** Python 3, psycopg 3 (dict rows), PostgreSQL 16 with pg_trgm, Flask, pytest in Docker.

**Spec:** `docs/superpowers/specs/2026-12-12-search-speed-design.md`

## Global Constraints

- Project language English: code, comments, commit messages, docs.
- Migrations change the schema only: migration 018 creates two tables, no backfill.
- Public rule everywhere: `catalogue.web.queries.common.PUBLIC_SQL` (`s.publishable and r.withdrawn_at is null`).
- Person count = `count(distinct mp.mention_id)` over public mentions; work count = `count(distinct r.disc_id)` over public mentions with `r.disc_id is not null` and `mw.status <> 'rejected'` (the rules `_persons` and `search_works` use today).
- Only rows with a value > 0 are stored. A person or work missing from a non-empty snapshot counts as 0 and is left out of the blocks.
- The refresh writes only rows that changed.
- Every commit message names the issue: a line `Refs #98`, then `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Tests run in the worktree under an own project: `docker compose -p eerc-search-perf run --rm test pytest <path>`. Before a Docker test run check `docker ps` for `eerc-catalogue-run-*`; if one runs, do not start tests.
- Never touch the volume `eerc_db-data`. Writes to the local `catalogue` database (Task 5) only with the owner's OK.

## Review Focus

1. A person deleted or merged away after a refresh: the snapshot row must not break the search (FK `on delete cascade`). Test in Task 2.
2. A withdrawn record or a non-publishable source: its credits and discs never count. Test in Task 2.
3. A rejected work link or a mention without a disc: never counts for the work. Test in Task 2.
4. A repeat refresh without data changes writes no row. Test in Task 2.
5. A person created after the last refresh, with a non-empty snapshot: left out of the persons block until the next refresh (accepted by the design; pinned so nobody "fixes" it into a live count). Test in Task 3.

---

### Task 1: Name branch uses the trigram index

**Files:**
- Modify: `catalogue/web/queries/search.py` (`_hit_branches`, name branch; the work branch condition comes from `catalogue/web/queries/works.py:work_hit_condition`)
- Test: `tests/integration/catalogue/web/test_web_search.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `_hit_branches(q)` keeps its signature and return shape `list[tuple[str, tuple]]`.

- [ ] **Step 1: Measure the plan before.** On the local `catalogue` database (read-only, `set statement_timeout = '60s'`), `explain (analyze, buffers)` the name branch and the work branch for `liebe`. Expected: name branch about 14 s with `Index Scan using mention_person_pkey` and `Rows Removed by Filter` in the millions. Note the work branch time (about 330 ms warm).

- [ ] **Step 2: Write the test** `test_name_branch_finds_credits_of_a_common_word`: three statements credited `"Liebermann, Max"`, `"Lieber, Hans"` and `"Müller"`; `_disc_ids(_search(conn, "lieb"))` contains the two "Lieb…" discs and not the third. (Pins behaviour across the rewrite; the speed proof is Step 5.)

- [ ] **Step 3: Run it.** `docker compose -p eerc-search-perf run --rm test pytest tests/integration/catalogue/web/test_web_search.py -k common_word -v`. Expected: PASS already (behaviour exists); it guards the rewrite.

- [ ] **Step 4: Rewrite the name branch** so the planner cannot flatten the `mention_person` subquery into a merge join over the primary key: `m.id = any(array(select mention_id from mention_person where name_as_credited ilike %s))` (an init plan, evaluated once through `mention_person_credited_trgm`) or a materialized CTE inside the branch. Keep `limit %s` and the params. If Step 1 showed the work branch with the same pattern (scan over a primary key with a huge filter count), rewrite `work_hit_condition` the same way.

- [ ] **Step 5: Measure after.** Same `explain` as Step 1. Expected: name branch under 100 ms using `mention_person_credited_trgm`. Run all search tests: `... pytest tests/integration/catalogue/web/test_web_search.py -v`, all PASS.

- [ ] **Step 6: Commit** `Use the trigram index for name matches in the search` (`Refs #98`).

### Task 2: Count snapshot tables and their refresh

**Files:**
- Create: `catalogue/db/migrations/018_search_figures.sql`
- Modify: `catalogue/figures.py`
- Test: `tests/integration/catalogue/test_pipeline.py`, `tests/integration/catalogue/test_migrations.py` (if it lists tables/columns per migration, add the new tables there)

**Interfaces:**
- Consumes: `PUBLIC_SQL` rule (copy the literal condition as `figures.py` does; do not import the web package into the pipeline).
- Produces:
  - tables `person_figures (person_id bigint primary key references person(id) on delete cascade, public_credits bigint not null)` and `work_figures (work_id bigint primary key references work(id) on delete cascade, public_discs bigint not null)`. Match the id types of `person.id` and `work.id`.
  - `refresh_search_figures(conn) -> dict[str, int]` in `catalogue/figures.py`: returns `{"person_figures": rows_written, "work_figures": rows_written}` (inserted + updated + deleted), does not commit itself.
  - `refresh_figures(conn)` calls `refresh_search_figures` before its commit; its return value is unchanged.
  - `PERSON_FIGURES_SQL`, `WORK_FIGURES_SQL` constants in `catalogue/figures.py` (the count queries, one row per id with value > 0).

- [ ] **Step 1: Write the tests** in `test_pipeline.py` (data from `tests.catalogue_web_data`: `add_person`, `add_statement`, `closed_source`; works via `tests/works_helpers.py`):
  - `test_search_figures_count_public_credits_and_discs`: after `refresh_figures`, `person_figures` holds a person's distinct public mentions; a credit on a withdrawn record and one on a closed source do not count; `work_figures` counts distinct public discs, a `rejected` link does not count.
  - `test_search_figures_leave_out_zero`: a person whose only credit is withdrawn has no row.
  - `test_search_figures_write_only_changes`: second `refresh_search_figures` without changes returns `{"person_figures": 0, "work_figures": 0}`; after withdrawing one record it returns the changed/removed rows only and the table equals `PERSON_FIGURES_SQL` output.
  - `test_search_figures_follow_deleted_person`: delete a person with a snapshot row; no error, row gone.

- [ ] **Step 2: Run them.** `... pytest tests/integration/catalogue/test_pipeline.py -k search_figures -v`. Expected: FAIL (table/function missing).

- [ ] **Step 3: Write migration 018** with a header comment in the style of `005_public_figures.sql` (why a snapshot, who writes it, that the website only reads it). The web role reads new tables through the default privileges in `catalogue/db/web_role.py`; no grant needed.

- [ ] **Step 4: Implement `refresh_search_figures`.** Per table: compute the counts into a temp table, `insert ... on conflict do update ... where <old> is distinct from excluded`, delete rows missing from the temp table; sum the row counts. Log one line per table with rows written and seconds (`logging.getLogger("catalogue.figures")`).

- [ ] **Step 5: Run the tests.** Same command plus `tests/integration/catalogue/test_migrations.py`. Expected: PASS. The existing figures tests (`-k figures`) still PASS.

- [ ] **Step 6: Commit** `Store public credits per person and discs per work as a snapshot` (`Refs #98`).

### Task 3: Search blocks read the snapshot

**Files:**
- Modify: `catalogue/web/queries/search.py` (`_persons`), `catalogue/web/queries/works.py` (`search_works`)
- Test: `tests/integration/catalogue/web/test_web_search.py`

**Interfaces:**
- Consumes: tables from Task 2; `refresh_figures` (tests only).
- Produces: `search_figures_stored(conn) -> bool` in `catalogue/web/queries/common.py`: true if `person_figures` or `work_figures` holds a row (one `exists` query each). `_persons` and `search_works` keep their signatures and results.

- [ ] **Step 1: Write the tests:**
  - `test_persons_and_works_same_from_snapshot`: `load_fixtures`, plus the data of `test_identified_persons_first_then_by_credits` and `test_works_block_whole_word_first`; collect `_search(...).persons` and `.works` for three queries live, then `refresh_figures(conn)`, then again: equal (same items, same order, same `n_credits`/`discs`).
  - `test_new_person_waits_for_the_next_refresh` (Review Focus 5): after `refresh_figures`, add a person with one public credit; the persons block does not show them; after another `refresh_figures` it does.
  - `test_snapshot_rows_of_withdrawn_credits_vanish_after_refresh`: withdraw the only record of a person, `refresh_figures`, person gone from the block.

- [ ] **Step 2: Run them.** Expected: the first PASSES (live path), the second FAILS (block still counts live).

- [ ] **Step 3: Implement.** In `_persons`, with a stored snapshot replace the lateral count by `join person_figures f on f.person_id = c.id` (`f.public_credits n_credits`); in `search_works` replace the `counts` CTE by `work_figures` (`public_discs discs`). Without a stored snapshot keep today's SQL unchanged. Ordering expressions stay the same.

- [ ] **Step 4: Run all search and works tests.** `... pytest tests/integration/catalogue/web -v`. Expected: PASS.

- [ ] **Step 5: Commit** `Read person and work counts in the search from the snapshot` (`Refs #98`).

### Task 4: Jobs refresh the snapshot

**Files:**
- Modify: `catalogue/persons.py` (`main`), `catalogue/person_names.py` (`main`), `catalogue/works/build.py` (`main`, not on `--dry-run`), `catalogue/jobs.py` (new command `figures`, docstring list), `catalogue/figures.py` (`main` holds `pipeline_lock`), `docs/pipeline.md`
- Test: `tests/integration/catalogue/test_jobs.py`

**Interfaces:**
- Consumes: `refresh_figures(conn)`.
- Produces: `python -m catalogue.jobs figures` (refresh under the pipeline lock, prints the totals and the rows written per snapshot table).

- [ ] **Step 1: Write the tests** in `test_jobs.py` in the style of the existing job tests: `test_figures_job_refreshes_the_snapshot` (`main(["figures"])` fills `person_figures`); `test_persons_job_refreshes_figures`; `test_build_works_refreshes_figures_unless_dry_run` (`build.main(["--dry-run"])` leaves `work_figures` empty, `build.main([])` fills it). For `person_names.main`, monkeypatch `refresh_person_names` and `link_by_name` and assert `refresh_figures` was called.

- [ ] **Step 2: Run them.** `... pytest tests/integration/catalogue/test_jobs.py -k figures -v`. Expected: FAIL.

- [ ] **Step 3: Implement** the calls (inside the existing `pipeline_lock` block, at the end) and the `figures` command.

- [ ] **Step 4: Update `docs/pipeline.md`:** row `figures` in the jobs table ("refreshes the stored figures: start page, sources page, person and work counts of the search; also run at the end of every writing job"; runtime about 1 min locally, measured in Task 5), and a sentence under the dependencies that `persons`, `person-names` and `build-works` now end with the refresh too.

- [ ] **Step 5: Run** `test_jobs.py` and `test_pipeline.py` fully. Expected: PASS. Commit `Refresh the search figures at the end of the person and work jobs` (`Refs #98`).

### Task 5: Perfcheck targets and the measurement

**Files:**
- Modify: `catalogue/web/perfcheck.py`

**Interfaces:**
- Consumes: everything above.
- Produces: nothing for code.

- [ ] **Step 1: Change the targets.** All entries of `SEARCHES` and `WORK_SEARCHES` to 100 ms; add `("liebe", 100)` to `SEARCHES` with a comment "common word: many title and name matches"; update the comment above `SEARCHES` (targets of #98).

- [ ] **Step 2: Ask the owner** before writing to the local `catalogue` database: migration 018 (creates two empty tables, seconds) and `python -m catalogue.jobs figures` (about 65 s of counting, writes about 550,000 rows). Check `pg_stat_activity` for long-running queries first.

- [ ] **Step 3: With the OK,** run from the worktree under the project `eerc` (so `db` is the existing database): `docker compose run --rm catalogue python -m catalogue.jobs migrate`, then `... python -m catalogue.jobs figures`. Note the runtime per table from the log.

- [ ] **Step 4: Run** `docker compose run --rm catalogue python -m catalogue.web.perfcheck search`. Expected: every line `ok`, all under 100 ms. If one misses: profile that case per block (as in the design's table), fix a plan problem, otherwise stop and report the numbers.

- [ ] **Step 5: Check results are unchanged.** For the perfcheck queries, compare persons, works and the first page of discs from `main` (before) and this branch (after, snapshot fresh); write the comparison script in the scratchpad, not the repo. Expected: identical.

- [ ] **Step 6: Commit** `Tighten the search targets of perfcheck to 100 ms` (`Refs #98`), and post the before/after table plus the refresh runtime as a comment on #98.
