# Rule Lab: Disc Report (#366) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `lab-discs` runs the build's own disc merge on an export and reports old against new.

**Architecture:** `catalogue/disc_merge.py` keeps one copy of the merge and takes its rows from an object, either the database or the files. `rebuild/lab/discs.py` runs it and stores the result, `rebuild/lab/disc_report.py` compares two results.

**Tech Stack:** Python 3.15, psycopg 3, DuckDB 2.0.1 (development only), Parquet, pytest.

**Spec:** `docs/superpowers/specs/2026-12-31-rule-lab-discs-366.md`

## Global Constraints

- Everything in English. Commits carry `Refs #366`; this part does not close the issue. Branch `feature/rule-lab-discs-366`, from `docs/design-366-discs`.
- No result of the build changes. No migration, no write to the `catalogue` database, no build. No title rule in the lab (#254).
- DuckDB is imported inside functions only; sessions come from `rebuild.lab.files.duckdb_session`.
- One comparison: under 2 minutes, at most 2 GB peak memory. Export: under 5 minutes, 60 s timeout per query.
- Unit tests: `.venv/Scripts/pytest <file>`. DB tests: `docker compose -p eerc-366 run --rm test pytest <file>`, after `docker ps` shows no other `db-test` and `df -h /c` shows more than 12 GB free. Never the full suite locally.
- `CATALOGUE_DATABASE_URL` with host `127.0.0.1` on Windows.

## Review Focus

- An export from before this change: `lab-discs` refuses it with a clear message, `lab-persons` still accepts it (Task 2, Task 3).
- `--old` names a `lab-persons` run, or a run on another export: refused before the two-minute run (Task 3).
- No hand decisions, so an empty table: the export and the run work (Task 2).
- A branch changes stage 1, so units differ between old and new run: pairs that exist in one run only are counted as `-`, not dropped (Task 4).
- A key with more than 200 units (`key_too_large`): no pairs are listed for it, and the report says how many units that concerns (Task 4).

---

### Task 1: The disc merge takes its rows from an object

**Files:**
- Modify: `catalogue/disc_merge.py` (`SIDES_SQL` to `load_units`, `plan`), `catalogue/disc_copies.py`
- Test: `tests/unit/catalogue/test_disc_merge.py`, `tests/unit/catalogue/test_disc_copies.py`

**Interfaces, produces:**
- In `disc_merge`: `class MergeRows(Protocol)` with methods that yield dicts:
  - `sides()`: `id, source, own_disc, disc, external_id, labels, order_no`, ordered by `id`
  - `dnb_links()`: `id, target_id` (None when the target is no DNB record)
  - `shelfmarks()`: `id, shelfmark`
  - `keys()`: `id, disc_key`
  - `mentions(ids: list[int])`: `id, recording_id, matrix_key, title, side`, ordered by mention id
  - `decisions()`: `a, b, status, same_source`
- `class DatabaseRows(conn, limit: int | None = None)` implements it.
- `plan_from(rows: MergeRows) -> Plan`; `plan(conn, limit=None)` becomes `plan_from(DatabaseRows(conn, limit))`.
- `load_sides(conn, limit)`, `load_links(conn, sides)`, `load_decisions(conn)`, `load_cross_decisions(conn)` keep their signatures and results; tests call them.
- SQL text shared with the export, without parameters and without `%` (use `starts_with` and `right`): `ORDER_NO_SQL`, `DNB_LINKS_FROM`, `DNB_LINKS_WHERE`, `SLUB_SHELFMARKS_FROM`, `SLUB_SHELFMARKS_WHERE`, all with the alias `t` for `source_record`.
- In `disc_copies`: `CopyGrouping.joined: dict[tuple[int, int], str]`, default empty: every rule edge with the result of `_compare_classes` (`"join"`), every confirmed pair with `"confirmed"`, also those whose group was blocked afterwards.
- In `disc_copies`: `without_matrices(unit: Unit) -> Unit`: same records and keys, every side an empty frozenset.

- [ ] **Step 1: Write the failing unit tests**

```python
def test_joined_pairs_are_named():
    units = [u([1], ["k"], A, B), u([2], ["k"], A, B), u([3], ["k"], A, {("r", 9)}), u([4], ["x"], A)]
    found = group_copies(units, rejected=set(), confirmed={frozenset({3, 4})})
    assert found.joined == {(0, 1): "join", (2, 3): "confirmed"}

def test_without_matrices_decides_nothing():
    unit = u([1], ["k"], A, B)
    bare = without_matrices(unit)
    assert (bare.records, bare.keys, bare.sides) == (unit.records, unit.keys, (frozenset(), frozenset()))
    assert compare(bare, bare) == "not_comparable"
```

  In `test_disc_merge.py`, `test_plan_from_rows`: a `FakeRows` class with two DNB records linked by `dnb_links` and one Discogs record, all with `disc_key` `"f#1|"` and recordings 1 and 2. Assert `plan_from(FakeRows()).groups == [(1, 2, 3)]` and `desired == {1: 1, 2: 1, 3: 1}`.

- [ ] **Step 2: Run them:** `.venv/Scripts/pytest tests/unit/catalogue/test_disc_copies.py tests/unit/catalogue/test_disc_merge.py`. Expected: the three new tests fail with ImportError or AttributeError.
- [ ] **Step 3: Implement.** `MENTIONS_SQL` gains `m.title, m.side` and `order by m.id`; `load_units` takes rows instead of `conn`.
- [ ] **Step 4: Run the unit tests again,** then the DB tests `tests/integration/catalogue/test_disc_merge_links.py`, `test_disc_merge_job.py`, `test_disc_merge_copies.py` and `tests/rebuild/test_stage_b_discs.py`, unchanged. Expected: all pass.
- [ ] **Step 5: Commit** `Read the disc merge's rows through one interface`.

### Task 2: The export carries the disc data

**Files:**
- Modify: `rebuild/lab/export.py`, `rebuild/lab/files.py`
- Test: `tests/rebuild/test_lab_export.py`, `tests/unit/test_lab_files.py`

**Interfaces:**
- Consumes: the SQL texts of Task 1.
- Produces: `Table` gets a field `where: str = "true"`, joined to the block range with `and`.
- Table columns added:
  - `record`: `disc_id`, `own_disc_id`, `order_no`
  - `mention`: `merged_recording_id` (`t.recording_id`), `matrix_raw`
- New tables:
  - `issue`: `record_id, kind, family, label_id, catalog_body, uncertain, label_raw, catalog_raw`
  - `recording`: `recording_id, matrix_key`
  - `dnb_link`: `record_id, target_external_id`
  - `slub_shelfmark`: `record_id, shelfmark`
  - `disc_decision`: `source_a, external_a, source_b, external_b, status`, sources as codes
- `files.require(export: Export, columns: dict[str, set[str]]) -> None`: LabFilesError "... has no disc data (record.disc_id, ...): make a new export with lab-export".
- `FORMAT` stays 1: old exports stay valid for `lab-persons`.

- [ ] **Step 1: Write the failing tests**
  - `test_export_counts_match`: for the tables with a `where`, compare with `select count(*) from {table.source} where {table.where}`.
  - `test_disc_tables` on a `b5` build: `record.disc_id` equals `source_record.disc_id` for every record; `dnb_link` and `slub_shelfmark` have at least one row each and equal the rows of the build's own queries; `disc_decision` is empty and readable.
  - `test_require_names_what_is_missing` (unit): a manifest without `issue` raises LabFilesError matching `lab-export`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** both files and `tests/rebuild/test_lab_persons.py`. Expected: all pass.
- [ ] **Step 5: Commit** `Export the data of the disc merge`.

### Task 3: `lab-discs` runs the merge on an export

**Files:**
- Create: `rebuild/lab/discs.py`, `tests/rebuild/test_lab_discs.py`
- Modify: `rebuild/cli.py` (`MODULES`), `rebuild/lab/report.py` (`open_run`)

**Interfaces:**
- Consumes: `MergeRows`, `plan_from`, `CopyGrouping.joined`, `files.require`.
- Produces:
  - `class ExportRows(export: Export)`, a `MergeRows`; `mentions` reads `merged_recording_id`
  - `run_discs(export: Export, out: Path) -> Plan`
  - `discs.parquet`: `record_id, disc_id`
  - `pairs.parquet`: `a, b` (lowest record id of each unit, `a < b`), `verdict`, `sides_a, sides_b` (number of side classes). It holds every pair of `joined` and of the pair reasons in `unmerged`; `several_numbers`, `key_too_large` and blocked groups are counted in `run.json` under `groups`.
  - `run.json`: as for persons, plus `"command": "lab-discs"`, written last
  - `open_run(run, export, command="lab-persons")`; a `run.json` without `command` is a `lab-persons` run
- Command: `lab-discs EXPORT --out DIR [--old DIR] [--seed N]`, seed 366. `--old` is checked before the run; `--old` equal to `--out` is refused, as in `lab-persons`.

- [ ] **Step 1: Write the failing DB test** `test_lab_equals_build`: `build_through(..., "b4")`, plant with the helpers' pattern of `tests/integration/catalogue/test_disc_merge_copies.py`: two DNB records linked by 777 plus a Discogs copy; two SLUB records with one shelfmark; one pair of the same number with one common side; one rejected and one confirmed decision across sources. Then `run_discs` of `rebuild.stage_b_discs`, export, lab. Assert that the groups of records are equal in both and that at least one group mixes sources. Assert the verdicts of the planted pairs: `join`, `one_side`, `confirmed`.
- [ ] **Step 2: Write** `test_wrong_old_run_is_refused` (unit, `tests/unit/test_lab_report.py`): a run without `command` opened with `command="lab-discs"` raises LabFilesError.
- [ ] **Step 3: Run them.** Expected: FAIL.
- [ ] **Step 4: Implement.** Compare groups of records, never disc numbers, where equality is checked. `gc.disable()` during the run, as in `lab-persons`.
- [ ] **Step 5: Run** both files and `tests/rebuild/test_lab_persons.py`. Expected: all pass.
- [ ] **Step 6: Commit** `Run the disc merge on an export`.

### Task 4: The disc report

**Files:**
- Create: `rebuild/lab/disc_report.py`, `tests/unit/test_lab_disc_report.py`
- Modify: `rebuild/lab/discs.py` (calls the report)

**Interfaces:**
- Consumes: the files of Task 3, `Plan.units`, `without_matrices`, `compare`, `_table` and `_share` of `rebuild.lab.report`.
- Produces:
  - `changes(old: dict[int, int], new: dict[int, int], old_pairs, new_pairs) -> Changes` with `joined`, `separated` (lists of `(a, b)`). A pair is joined when its verdict is a join in the new run and its records were on two discs before; separated the other way round.
  - `neighbours(units: Sequence[Unit], sources: Sequence[frozenset[str]]) -> Iterator[tuple[int, int]]`: units of different sources, no common key, same key apart from the number, number N against N+3, N at least 100, at most 5 units per key.
  - `write_report(export, run: Path, old: Path | None, seed: int, plan: Plan, footer) -> Path`
- "From different sources" everywhere: the two units' sets of sources differ.
- Controls, each `compare(without_matrices(a), without_matrices(b))` on pairs from different sources:
  1. "Matrices agree": pairs with verdict `join` whose `compare` with matrices is `join`
  2. "Neighbouring numbers": `neighbours`
  3. "Matrices differ": pairs with verdict `different`, with the sentence "no error rate: many of these matrices are misread (#131, #384)"
- Contradictions: pairs with verdict `different` or `one_side` whose records are on one disc.
- `review.csv`: 100 joined pairs by MD5 of `a/b/seed`; per side `source, external_id, number, titles, matrices` with the prefixes `a_` and `b_`, plus `old_verdict, new_verdict`. Values of several records or mentions are joined with ` ; `.

- [ ] **Step 1: Write the failing unit tests**

```python
def test_changes():
    old, new = {1: 1, 2: 2, 3: 3, 4: 3}, {1: 1, 2: 1, 3: 3, 4: 4}
    found = changes(old, new, {(3, 4): "join"}, {(1, 2): "join", (3, 4): "one_side"})
    assert found.joined == [(1, 2)] and found.separated == [(3, 4)]

def test_neighbours_are_three_apart():
    units = [Unit((i,), frozenset({k}), ()) for i, k in enumerate(["f#DA|1488|", "f#DA|1491|", "f#DB|1491|", "f#DA|1489|"])]
    sources = [frozenset({"dnb"}), frozenset({"bnf"}), frozenset({"bnf"}), frozenset({"bnf"})]
    assert list(neighbours(units, sources)) == [(0, 1)]
```

  Plus `test_pair_in_one_run_only`: a pair missing in the old run appears in the verdict table as `- -> join`. Plus `test_too_large_keys_are_reported`: with `groups.key_too_large == 1` in `run.json` the report contains `key_too_large`.
- [ ] **Step 2: Run:** `.venv/Scripts/pytest tests/unit/test_lab_disc_report.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** Counts and joins in DuckDB. Titles are read only for the 100 reviewed and 20 listed pairs.
- [ ] **Step 4: Extend** `tests/rebuild/test_lab_discs.py`: a run compared with itself reports 0 joined and 0 separated; without `--old` the report says that all discs equal the build. Run both files. Expected: all pass.
- [ ] **Step 5: Commit** `Report what a disc rule changes`.

### Task 5: Measure on build 22, documentation, PR

**Files:** Modify `docs/pipeline.md` ("Rule lab"), `AGENTS.md` ("Changing data rules", step 2), `rebuild/lab/__init__.py`.

- [ ] **Step 1: Export** (read-only, after a look at `pg_stat_activity`) to `D:/catalogue-data/lab/discs`. Expected: under 5 minutes, all counts equal. The existing `D:/catalogue-data/lab/build-22` stays.
- [ ] **Step 2: Run** `lab-discs` twice with the code of the branch: without `--old` into `runs/main-b22`, then with `--old` on it. Expected: 731,862 of 731,862 discs equal; second run 0 changes; under 2 minutes and 2 GB each. If the memory is above, release the `Side` objects and rows before the report and measure again.
- [ ] **Step 3: Prove that the report reacts:** in a throwaway copy of `compare` that treats `side_count` as a join, the report must show joined pairs and filled controls or contradictions. Do not commit it.
- [ ] **Step 4: Write the docs:** `lab-discs` with the three steps of a comparison, what the report cannot show (persons and works are not decided again; the neighbours do not cover the same number with new recordings), measured times.
- [ ] **Step 5: Run once** the test files of tasks 1 to 4. Commit `Describe the disc report of the rule lab`.
- [ ] **Step 6: Fresh reviewer agent** (`superpowers:requesting-code-review`), fix, targeted tests, push, PR with `Refs #366`, green CI. The merge is the owner's decision.
- [ ] **Step 7: Comments** on #366 (times, equality), #254 (2 against 4 sides, after checking 30 random pairs instead of 4) and #381 (order of the steps).
