# Heavy Person and Work Pages Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The heaviest person and work pages load under 5 s cold without the page cache (or six fix rounds are spent), with unchanged output, and #161 holds the before/after table for the #284 option A decision.

**Architecture:** A small read-only tool `catalogue/web/pagecheck.py` picks the cases, stores each case's page output, compares it, profiles every statement a page runs with `EXPLAIN (ANALYZE, BUFFERS)`, and times pages through the website's app without the page cache. With it the baseline is taken, then up to six rounds each fix the largest cost in the query layer (`catalogue/web/queries/`, `catalogue/recording_facts.py`) and are checked against the stored output. `perfcheck` gets the new cases at the end.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL 17, Flask, pytest, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-24-heavy-pages-design.md`

## Global Constraints

- Worktree `C:\Users\Ralph\Projekte\mein-projekt-161`, branch `feature/heavy-pages-161`; every commit carries `Refs #161`.
- Page output must stay exactly the same: rows, order, counts, credited-as names, role categories, derived marks (#129), works list and its counts. A fix that changes output stops and goes to the owner. A tie order that is already nondeterministic today (e.g. several derived performers on one entry share `DERIVED_POSITION`) is reported to the owner, not fixed silently: a new tie-break is an output change.
- **Running against the local `catalogue` database:** from the worktree, `docker compose run --rm --no-deps catalogue python -m catalogue.web.pagecheck ...` under the default project `eerc` (it mounts the worktree's code and reaches `db`). Never `-p eerc-161` for this (no `db` there), never the main checkout's running web container (other code).
- Before any profiling or timing run: `docker exec eerc-db-1 psql -U eerc -d catalogue -Atc "select pid, now()-query_start, left(query,60) from pg_stat_activity where state='active' and pid<>pg_backend_pid()"` shows no other long query; otherwise ask the owner. One run at a time; cancel runs no longer needed. Every pagecheck connection is read-only (`conn.read_only = True`) with `statement_timeout = '60s'`.
- Wall times only in a quiet moment the owner agreed to in the session (no other session's tests or builds; `docker compose restart db` cuts other sessions' connections, say so when asking). Profiling (buffers) needs no quiet moment.
- **Nothing is written to the local `catalogue` database:** no migration applied to it, no build or sample build into it (a build swaps itself live). An index is evaluated inside a transaction that is rolled back (see Task 3).
- Migrations change the schema only (indexes; no backfill). A new index is allowed when it adds at most about 5 min to a full build; more goes to the owner first.
- No change to the build, the figures refresh (`catalogue/figures.py`) or `work_figures` / `person_figures` without the owner's OK.
- Stop rule: every case under 5 s cold locally, or six change-and-profile rounds, whichever first.
- Tests under an own Compose project: `docker compose -p eerc-161 run --rm test pytest <paths>`; targeted tests per task, no full suite unless the owner asks; check `docker ps` for a running local build first (owner: catalogue run has priority).
- `perfcheck`'s existing "most links" case and its 1000 ms target stay as they are.

## Review Focus

- A person whose page has only derived credits (#129): still listed with the derived mark after every fix (Task 1 test `test_snapshot_covers_derived_only_person`; cases include the 3 persons with most derived links).
- A derived credit whose origin record is withdrawn or whose origin source is not publishable: stays hidden after a fix to `_VALID` (existing `test_withdrawn_or_candidate_origin_hides_derived_row` in `tests/integration/catalogue/test_recording_facts.py`; the round touching `_VALID` adds `test_unpublished_origin_hides_derived_row`).
- The last page and a page number past the end (clamped): unchanged (cases include the last page; existing `test_person_page_pagination_counts_discs`).
- A work with parts several levels deep or a part_of cycle: `_parts` / `_part_of` unchanged (existing work page tests; compare includes parts and part_of).
- A composer whose works have only derived links: works list keeps them with the same counts (existing `test_person_works_counts_derived_disc` in `tests/integration/catalogue/web/test_web_work_page.py`).

---

### Task 1: The page check tool

**Files:**
- Create: `catalogue/web/pagecheck.py`
- Test: `tests/integration/catalogue/web/test_pagecheck.py`

**Interfaces:**
- Produces:
  - `Case = NamedTuple("Case", kind: str, id: int, page: int, label: str)` (`kind` is `"person"` or `"work"`).
  - `pick_cases(conn) -> list[Case]`: the spec's case list. Ranking by own **and** derived public links via `person_links_sql()` / `work_links_sql()`, placeholders excluded: ranks 1-5, 50, 200, 1000; the 3 persons / works with most derived links; Čajkovskij looked up by the `gnd` of person 48 as recorded at the first run (label `"Čajkovskij"`); work 591520 if it exists (label `"#161 work"`); `perfcheck`'s "most links" work. Each with page 1 and its last page. The ranking may take longer than 60 s: `pick_cases` takes `timeout_s: int = 600` and logs its runtime.
  - `page_output(conn, case) -> dict`: `dataclasses.asdict` of `get_person` / `get_work`, passed through a JSON round-trip (tuples become lists) so stored and fresh outputs compare equal.
  - `profile(conn, case) -> list[dict]`: every statement the page runs, captured with a cursor factory (as `TimedCursor` in `catalogue/web/__init__.py`) while `page_output` runs, then each run once more under `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` with its parameters. Per statement `{"sql": first 80 chars, "buffers": root shared hit + read, "ms": execution time (warm), "top_node": {"type", "relation", "exclusive_buffers", "rows": actual rows × loops}}`, where `top_node` is the plan node with the most **exclusive** buffers (its own minus those of its child plans, InitPlans and SubPlans included).
  - `time_page(app, case) -> dict`: `{"status", "ms"}` from the Flask test client of `create_app({"PAGE_CACHE_READ": False})` (the website's own 10 s statement timeout applies), for "200 under 10 s".
  - Each case runs in its own transaction, rolled back after it. A `QueryCanceled` is recorded as `{"timeout_at": sql}` for that case, and the next case goes on.
  - CLI: `python -m catalogue.web.pagecheck cases OUT.json`, `snapshot CASES.json OUT.json`, `compare CASES.json BEFORE.json` (exit 1, prints the differing cases and fields), `profile CASES.json OUT.json`, `time CASES.json OUT.json [--cold]`. It configures `logging` so `catalogue.progress.Progress` lines show, and logs elapsed and estimated time left.

- [ ] **Step 1: Write the failing tests** (on the fixtures, `catalogue_db`):

```python
def test_pick_cases_has_page_one_and_last_page(catalogue_db): ...   # every picked id with page 1 and its last page
def test_snapshot_then_compare_is_equal(catalogue_db, tmp_path): ... # compare exits 0 on an unchanged database
def test_compare_reports_a_changed_page(catalogue_db, tmp_path): ...  # change one mention's year -> exit 1, case named
def test_snapshot_covers_derived_only_person(catalogue_db): ...      # person with only a derived credit: disc listed, derived mark set
def test_profile_lists_every_statement_of_a_person_page(catalogue_db): ...  # PERSON_PAGE_SQL and person_works among them; top_node is not the root for a join
def test_a_timeout_is_recorded_and_the_next_case_runs(catalogue_db): ...    # statement_timeout 1 ms on case 1 -> timeout_at set, case 2 has output
def test_time_page_reads_no_page_cache(catalogue_db): ...           # a stored page_cache row is not served; status 200
```

Set up the derived-only person as `tests/integration/catalogue/test_recording_facts.py` sets up derived performers.

- [ ] **Step 2: Run them, see them fail** — `docker compose -p eerc-161 run --rm test pytest tests/integration/catalogue/web/test_pagecheck.py -q` → FAIL (module missing).
- [ ] **Step 3: Implement `catalogue/web/pagecheck.py`** as in Interfaces.
- [ ] **Step 4: Run the tests** — same command → PASS.
- [ ] **Step 5: Commit** — `git add catalogue/web/pagecheck.py tests/integration/catalogue/web/test_pagecheck.py`; message `Add a page check tool for heavy person and work pages` + `Refs #161`.

### Task 2: Baseline

**Files:** scratch only (git-ignored): `.superpowers/sdd/2026-12-24-heavy-pages/{cases,before,before-2,profile-0,time-0}.json`

**Interfaces:**
- Consumes: Task 1's CLI.
- Produces: `cases.json` and `before.json`, which every round compares against; `profile-0.json`; `time-0.json`.

- [ ] **Step 1: Check the database is free** (Global Constraints) → no rows.
- [ ] **Step 2: Estimate the runtime** — `cases` alone, then `snapshot` and `profile` on the first 5 cases; extrapolate to all cases and write the estimate into the ledger. If over 30 min, tell the owner before going on.
- [ ] **Step 3: Snapshot twice and profile** — `snapshot ... before.json`, `snapshot ... before-2.json`, `compare` of the two → exit 0. A difference means a tie order is nondeterministic today: list the fields and tell the owner (Global Constraints) before any fix. Then `profile ... profile-0.json`.
- [ ] **Step 4: Ask the owner for a quiet moment**, then `time ... time-0.json --cold` (after `docker compose restart db`) and `time ... time-0.json` (warm, median of five).
- [ ] **Step 5: Comment in #161**: the case list (kind, id, label, page), per case buffers, top node, status, cold/warm ms, and the three largest costs found.

### Task 3: Fix rounds (at most six)

Each round is one commit and one ledger line:

- [ ] **Step 1: Pick the largest cost** from the latest profile (exclusive buffers of top nodes, summed over all cases). Name it in the ledger.
- [ ] **Step 2: Pin the behaviour the fix touches.** Use the existing tests named in Review Focus; add the missing one where the round touches it (`test_unpublished_origin_hides_derived_row` for `_VALID`). A new guard test passes before the fix (it guards behaviour, not speed): say so in the ledger.
- [ ] **Step 3: Change the query** (candidates and rules: spec, section 3). For an index:
  - write the migration `catalogue/db/migrations/NNN_<name>.sql` (next free number);
  - evaluate it on `catalogue` only inside one transaction: `begin; create index ...; ` then profile and compare on that connection, then `rollback` (the tool's `profile` and `compare` take `--with-sql FILE` to run the file first in the same transaction; add it in this round with a test);
  - estimate its build cost: time of the `create index` above, its size (`pg_relation_size`), and the rows the B steps update in that table (from `docs/pipeline.md` and the B-step code); write the estimate into the ledger. Over about 5 min: ask the owner.
- [ ] **Step 4: Run the targeted tests** — `docker compose -p eerc-161 run --rm test pytest tests/integration/catalogue/web tests/integration/catalogue/test_recording_facts.py -q` (plus `tests/integration/catalogue/test_migrations.py` for a migration) → PASS.
- [ ] **Step 5: Compare and profile on `catalogue`** (check the database first) — `compare` exits 0; `profile` → `profile-<round>.json`. A difference: revert, ledger it, take the next cost.
- [ ] **Step 6: Commit** — message names the cost fixed + `Refs #161`; ledger line with buffers before/after for the affected cases.
- [ ] **Step 7: Stop check** — profile ms are warm and only an indication: when every case's warm total is under 2 s, or six rounds are done, go to Task 4 (the cold check under 5 s is Task 5; if it fails there, rounds left are used).

### Task 4: perfcheck cases

**Files:**
- Modify: `catalogue/web/perfcheck.py` (`_cases`)

**Interfaces:**
- Consumes: from `cases.json`, the person with most credits, Čajkovskij's `gnd` and the work with most links (own and derived). perfcheck looks them up cheaply, **not** with `pick_cases`: persons by `person.gnd` (as Caruso, `CARUSO_GND`), the work by `work.gnd` or its stable ID (#199); constants next to `CARUSO_GND`.

- [ ] **Step 1: Add cases** `get_person <id> (most credits) page 1 / last page`, `get_person <id> (Čajkovskij) page 1 / last page`, `get_work <id> (most links, own and derived) page 1 / last page`; targets from the Task 5 warm times with about 3× headroom, as the existing cases. The existing "most links" case stays.
- [ ] **Step 2: Run** (check the database first) `docker compose run --rm --no-deps catalogue python -m catalogue.web.perfcheck "most credits" "Čajkovskij" "own and derived"` → the new cases print `ok`.
- [ ] **Step 3: Commit** — `Add perfcheck cases for the heaviest person and work pages` + `Refs #161`.

### Task 5: End measurement and result

- [ ] **Step 1: Ask the owner for a quiet moment**, then `time ... --cold` and warm as in Task 2 Step 4. Every case: status 200 and cold under 5 s, else back to Task 3 while rounds are left.
- [ ] **Step 2: `compare` against `before.json`** → exit 0.
- [ ] **Step 3: Comment in #161**: before/after table (buffers, cold/warm ms, status per case; per round which cases it helped; each new index with its build-cost estimate), which cases are still slow and why, any nondeterministic tie order found, and the recommendation on #284 option A (spec, "Results").
- [ ] **Step 4: Check "Done when"** of the spec point by point; if all hold, close #161 with the comment (owner preference: close finished issues). Migrations reach the local `catalogue` only with the next build or `python -m catalogue.db.migrate`, run with the owner's OK.
