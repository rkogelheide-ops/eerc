# Heavy Person and Work Pages Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The heaviest person and work pages load under 5 s cold without the page cache (or six fix rounds are spent), with unchanged output, and #161 holds the before/after table for the #284 option A decision.

**Architecture:** A small read-only tool `catalogue/web/pagecheck.py` picks the cases, stores each case's page output, compares it, and profiles every statement a page runs with `EXPLAIN (ANALYZE, BUFFERS)`. With it the baseline is taken, then up to six rounds each fix the largest cost in the query layer (`catalogue/web/queries/`, `catalogue/recording_facts.py`) and are checked against the stored output. `perfcheck` gets the new cases at the end.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL 16, pytest, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-24-heavy-pages-design.md`

## Global Constraints

- Worktree `C:\Users\Ralph\Projekte\mein-projekt-161`, branch `feature/heavy-pages-161`; every commit carries `Refs #161`.
- Page output must stay exactly the same: rows, order, counts, credited-as names, role categories, derived marks (#129), works list and its counts. A fix that changes output stops and goes to the owner.
- Before any profiling or timing run on the local `catalogue` database: `select ... from pg_stat_activity` shows no other long query; otherwise ask the owner. Every session sets `statement_timeout = '60s'`. One run at a time; cancel runs no longer needed.
- Wall times only in a quiet moment the owner agreed to in the session (no other session's tests or builds). Profiling (buffers) needs no quiet moment.
- Migrations change the schema only (indexes; no backfill). A new index is allowed when it adds at most about 5 min to a full build (extrapolated from a sample); more goes to the owner first.
- No change to the build, the figures refresh (`catalogue/figures.py`) or `work_figures` / `person_figures` without the owner's OK.
- Stop rule: every case under 5 s cold locally, or six change-and-profile rounds, whichever first.
- Tests under an own Compose project: `docker compose -p eerc-161 run --rm test pytest <paths>`; targeted tests per task, no full suite unless the owner asks; check `docker ps` for a running local build first (owner: catalogue run has priority).
- `perfcheck`'s existing "most links" case and its 1000 ms target stay as they are.

## Review Focus

- A person whose page has only derived credits (#129), no own credit: the page still lists those discs with the derived mark after every fix (Task 1 fixture test `test_snapshot_covers_derived_only_person`; each round's compare includes the 3 persons with most derived links).
- A derived credit whose origin source is unpublished or whose origin record is withdrawn: it must stay hidden after a fix to the validity check (owned by the round that touches `_VALID`; test `test_invalid_derived_credit_stays_hidden` in that round).
- The last page of a list and a page number past the end (clamped to the last page): unchanged by fixes to the page query (cases include the last page; existing tests `test_person_page_pagination_counts_discs`).
- A work with parts several levels deep or a part_of cycle: `_parts` / `_part_of` results unchanged (existing work page tests; compare includes the parts list).
- A person with works whose only links are derived: the works list keeps them with the same counts (round touching `person_works`: test `test_person_works_counts_derived_links`).

---

### Task 1: The page check tool

**Files:**
- Create: `catalogue/web/pagecheck.py`
- Test: `tests/integration/catalogue/web/test_pagecheck.py`

**Interfaces:**
- Produces:
  - `Case = NamedTuple("Case", kind: str, id: int, page: int, label: str)` (`kind` is `"person"` or `"work"`).
  - `pick_cases(conn) -> list[Case]`: the spec's case list (ranking by own **and** derived public links via `person_links_sql()` / `work_links_sql()`, placeholders excluded; ranks 1-5, 50, 200, 1000; 3 most derived per kind; person 48; work 591520; perfcheck's "most links" work), each with page 1 and its last page; IDs that do not exist are skipped.
  - `page_output(conn, case: Case) -> dict`: `dataclasses.asdict` of `get_person` / `get_work` for the case's page, JSON-safe (dates as ISO strings, tuples as lists).
  - `profile(conn, case: Case) -> list[dict]`: every statement the page runs, each `{"sql": first 80 chars, "buffers": shared hit + read, "rows": rows of the top node, "top_node": the node with most buffers, "ms": execution time}`. Statements are captured by wrapping `conn.execute` while `page_output` runs, then each runs once more under `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` with its parameters.
  - CLI: `python -m catalogue.web.pagecheck cases OUT.json`, `snapshot CASES.json OUT.json`, `compare CASES.json BEFORE.json` (exit 1 and print the differing cases), `profile CASES.json OUT.json`. Each sets `statement_timeout = '60s'` and logs progress with `catalogue.progress.Progress`.

- [ ] **Step 1: Write the failing tests** (on the test fixtures, `catalogue_db`)

```python
def test_pick_cases_has_page_one_and_last_page(catalogue_db): ...   # every picked id appears with page 1 and its last page
def test_snapshot_then_compare_is_equal(catalogue_db, tmp_path): ... # compare exits 0 on an unchanged database
def test_compare_reports_a_changed_page(catalogue_db, tmp_path): ...  # change one mention's year -> exit 1, case named
def test_snapshot_covers_derived_only_person(catalogue_db): ...      # a person with only a derived credit: page_output lists the disc, derived mark set
def test_profile_lists_every_statement_of_a_person_page(catalogue_db): ...  # PERSON_PAGE_SQL, person_works among them; buffers > 0
```

Set up the derived-only person the way `tests/integration/catalogue/test_recording_facts.py` sets up derived performers.

- [ ] **Step 2: Run them, see them fail** — `docker compose -p eerc-161 run --rm test pytest tests/integration/catalogue/web/test_pagecheck.py -q` → FAIL (module missing).
- [ ] **Step 3: Implement `catalogue/web/pagecheck.py`** as in Interfaces. Read-only: it never writes to the database.
- [ ] **Step 4: Run the tests** — same command → PASS.
- [ ] **Step 5: Commit** — `git add catalogue/web/pagecheck.py tests/integration/catalogue/web/test_pagecheck.py`; message `Add a page check tool for heavy person and work pages` + `Refs #161`.

### Task 2: Baseline

**Files:**
- Create (not committed, git-ignored scratch): `.superpowers/sdd/2026-12-24-heavy-pages/{cases,before,profile-0}.json`

**Interfaces:**
- Consumes: Task 1's CLI.
- Produces: `cases.json` and `before.json` that every round compares against; `profile-0.json`.

- [ ] **Step 1: Check the database is free** — `docker exec eerc-db-1 psql -U eerc -d catalogue -Atc "select pid, now()-query_start, left(query,60) from pg_stat_activity where state='active' and pid<>pg_backend_pid()"` → no rows (else ask the owner).
- [ ] **Step 2: Pick cases, snapshot, profile** — run `cases`, `snapshot`, `profile` with the main checkout's running web container or `docker compose -p eerc-161 run --rm --no-deps catalogue python -m catalogue.web.pagecheck ...` against `catalogue` (the URL from `compose.yaml`). Expected: files written; a case that times out at 60 s is recorded as such, not dropped.
- [ ] **Step 3: Ask the owner for a quiet moment**, then time every case cold (after `docker compose restart db`) and warm (median of five) with `perfcheck`-style timing; keep the numbers.
- [ ] **Step 4: Comment in #161**: the case list (kind, id, label, page), and per case buffers, top node, cold/warm ms. Name the three largest costs found.

### Task 3: Fix rounds (at most six)

Each round is one commit and one ledger line. A round:

- [ ] **Step 1: Pick the largest cost** from the latest profile (buffers by top node, over all cases). Name it in the ledger.
- [ ] **Step 2: Write a test** on the fixtures that pins the behaviour the fix touches (for the validity check: `test_invalid_derived_credit_stays_hidden`; for `person_works`: `test_person_works_counts_derived_links`; for other fixes a test of the same kind in `tests/integration/catalogue/web/test_web_person_page.py` / `test_web_work_page.py`). Run it: it passes before the fix (it guards behaviour, not speed); say so in the ledger.
- [ ] **Step 3: Change the query** (candidates and rules: spec, section 3). An index goes into a new migration `catalogue/db/migrations/NNN_<name>.sql` (next free number), with its build cost measured on a sample (`python -m rebuild build --sample ...` per `docs/pipeline.md`; only with the owner's OK for the run) and written into the ledger.
- [ ] **Step 4: Run the targeted tests** — `docker compose -p eerc-161 run --rm test pytest tests/integration/catalogue/web tests/integration/catalogue/test_recording_facts.py -q` (plus `tests/integration/catalogue/test_migrations.py` for a migration) → PASS.
- [ ] **Step 5: Compare and profile on `catalogue`** (Task 2 Step 1 first) — `compare` exits 0; `profile` → `profile-<round>.json`. A difference in `compare`: revert the change, ledger it, take the next cost.
- [ ] **Step 6: Commit** — message names the cost fixed, e.g. `Count a composer's works without the derived-link validity per row` + `Refs #161`; ledger line with buffers before/after for the affected cases.
- [ ] **Step 7: Stop check** — every case's latest measured ms under 5000 (profile execution times as a proxy; confirmed in Task 5), or six rounds done → Task 4.

### Task 4: perfcheck cases

**Files:**
- Modify: `catalogue/web/perfcheck.py` (`_cases`)

**Interfaces:**
- Consumes: the person with the most public credits and the work with the most links as picked by Task 1's `pick_cases` (labels `"person rank 1"`, `"work rank 1"`), person 48.

- [ ] **Step 1: Add cases** `get_person <id> (most credits) page 1 / last page`, `get_person 48 (Čajkovskij) page 1 / last page`, `get_work <id> (most links, own and derived) page 1 / last page`, each with a target from the Task 5 warm time with headroom (about 3×, as the existing cases); the existing "most links" case stays.
- [ ] **Step 2: Run** `docker compose -p eerc-161 run --rm --no-deps catalogue python -m catalogue.web.perfcheck "most credits" "Čajkovskij" "own and derived"` (only after Task 2 Step 1's check) → the new cases print `ok`.
- [ ] **Step 3: Commit** — `Add perfcheck cases for the heaviest person and work pages` + `Refs #161`.

### Task 5: End measurement and result

- [ ] **Step 1: Ask the owner for a quiet moment**, then time every case cold and warm as in Task 2 Step 3.
- [ ] **Step 2: `compare` against `before.json`** → exit 0.
- [ ] **Step 3: Comment in #161**: the before/after table (buffers, cold/warm ms per case; per round which cases it helped; each new index with its build cost), which cases are still slow and why, and the recommendation on #284 option A (spec, "Results").
- [ ] **Step 4: Check "Done when"** of the spec point by point; if all hold, close #161 with the comment (owner preference: close finished issues).
