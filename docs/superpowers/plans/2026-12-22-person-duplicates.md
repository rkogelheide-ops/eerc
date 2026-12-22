# Person duplicates by name rule Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Merge persons without an authority name into the one GND/Wikidata-named person with the same name key, in build stage B2, with a read-only report for the owner's sample (#62).

**Architecture:** A pure decision function in `catalogue/person_duplicates.py` decides, per candidate, "merge" or a block reason. B2 (`rebuild/stage_b_persons.py`) applies the merges in memory with the existing `_Persons.merge` and writes them back with the existing `_write`; the stable ID registry turns them into redirects. The same module has a report CLI that runs the decision function read-only against live.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL, pytest in Docker (`docker compose run --rm test pytest ...`).

**Spec:** `docs/superpowers/specs/2026-12-22-person-duplicates-design.md`

## Global Constraints

- Every commit message ends with a line `Refs #62` (and the Co-Authored-By trailer).
- No live lookups; the rule reads only the database and `catalogue/data/person_merge_exceptions.csv`.
- No full build and no B2 run on the local `catalogue` database without the owner's OK. The report (Task 4) is read-only and may run locally after checking `pg_stat_activity`.
- Tests run in Docker: `docker compose run --rm test pytest <path>`. In a worktree: `docker compose -p eerc-<worktree> run --rm test pytest <path>`.
- Block ID kinds: `("discogs", "bnf", "sbn", "viaf", "musicbrainz")`. Minimum age at first credit: 10 years.
- Sample: 50 rows, at least 10 per candidate kind (fewer only if the kind has fewer), fixed seed 62.

## Review Focus

- A candidate whose GND gave no name merging into an anchor **without** a GND: the dead GND must not move to the anchor (Task 2 test `test_a_nameless_gnd_does_not_move_to_the_anchor`).
- Birth texts that are not ISO dates ("um 1880", "1873", "-0500", empty): only a leading year counts, anything else means "no birth year", never a crash (Task 1 test `test_birth_year_parsing`).
- Several candidates for one anchor where only one carries a Discogs ID: all merge (Task 1 test `test_several_candidates_without_clash_all_merge`).
- An exception line whose IDs match no person: ignored, no error (Task 1 test `test_unknown_exception_ids_are_ignored`).
- Names that carry a Discogs number with spaces ("Billy Mitchell (6) "): still treated as numbered (Task 1 test `test_numbered_discogs_names_are_skipped`).

---

### Task 1: Decision function and exceptions file

**Files:**
- Create: `catalogue/person_duplicates.py`
- Create: `catalogue/data/person_merge_exceptions.csv` (header `drop,keep,reason` only)
- Test: `tests/unit/catalogue/test_person_duplicates.py`

**Interfaces:**
- Produces:
  - `BLOCK_KINDS: tuple[str, ...] = ("discogs", "bnf", "sbn", "viaf", "musicbrainz")`, `MIN_AGE = 10`
  - `EXCEPTIONS_CSV = Path(__file__).parent / "data" / "person_merge_exceptions.csv"`
  - `@dataclass(frozen=True) class Decision: drop: int; keep: int; outcome: str` with outcome one of `"merge"`, `"anchor_conflict"`, `"candidate_conflict"`, `"several_anchors"`, `"life_dates"`, `"exception"`. For `"several_anchors"`, `keep` is the lowest anchor id.
  - `load_exceptions(path: Path = EXCEPTIONS_CSV) -> set[tuple[str, str]]`: pairs `("discogs:3981143", "gnd:118573527")`.
  - `birth_year(text: str | None) -> int | None`
  - `find_duplicates(persons: list[dict], first_years: Callable[[list[int]], dict[int, int]], exceptions: set[tuple[str, str]]) -> list[Decision]`, sorted by `(keep, drop)`. A person dict has keys `id, name, name_source, gnd, wikidata, discogs, bnf, sbn, viaf, musicbrainz, birth_text`. `first_years` gets the ids of candidates still in play before the life-date check and returns the earliest credit year per id (ids without a year absent).
  - `PERSON_COLUMNS: tuple[str, ...]` — the columns above, for the SQL in Tasks 2 and 4.

- [ ] **Step 1: Write the failing tests**

Helper `p(id, name, **kw)` builds a person dict with all keys `None` except those given. Anchors have `name_source="gnd"`. Tests (each asserts the full list of decisions):

```python
def test_a_discogs_person_merges_into_the_gnd_person():
    out = find_duplicates([p(1, "Rose, Fred", name_source="gnd", gnd="1"), p(2, "Fred Rose", discogs="9")], no_years, set())
    assert out == [Decision(2, 1, "merge")]

def test_inverted_names_take_part():   # SBN "Rossi, Mario" vs GND "Mario Rossi"
    ... == [Decision(2, 1, "merge")]

def test_a_nameless_gnd_counts_as_absent():   # Liszt: candidate gnd="1587889374", name_source None
    ... == [Decision(2, 1, "merge")]

def test_wikidata_or_named_candidates_are_not_candidates():   # candidate with wikidata="Q5", or name_source="wikidata"
    ... == []

def test_numbered_discogs_names_are_skipped():   # "Billy Mitchell (6)" and "Billy Mitchell (6) "
    ... == []

def test_pseudo_and_unreadable_names_are_skipped():   # "Unknown Artist", "Orchestra conducted by X", "Gigli, tenor, Caniglia"
    ... == []

def test_anchor_without_given_name_is_no_anchor():   # anchor "Caruso" (surname only)
    ... == []

def test_several_anchors_block():   # two gnd persons "Rose, Fred"
    ... == [Decision(3, 1, "several_anchors")]

def test_a_different_id_of_the_same_kind_blocks():   # anchor discogs="1", candidate discogs="2"
    ... == [Decision(2, 1, "anchor_conflict")]

def test_candidates_with_different_ids_block_the_whole_key():   # two candidates discogs "2" and "3"
    ... == [Decision(2, 1, "candidate_conflict"), Decision(3, 1, "candidate_conflict")]

def test_several_candidates_without_clash_all_merge():   # one discogs="2", one sbn="X"
    ... == [Decision(2, 1, "merge"), Decision(3, 1, "merge")]

def test_life_dates_block_a_credit_before_age_ten():   # anchor birth "1900-01-01", first year 1909 -> block; 1910 -> merge
    ...

def test_birth_year_parsing():
    assert [birth_year(t) for t in ("1899-09-26", "1873", "-0500", "um 1880", "", None)] == [1899, 1873, -500, None, None, None]

def test_exception_blocks_the_pair():   # {("discogs:9", "gnd:1")}
    ... == [Decision(2, 1, "exception")]

def test_unknown_exception_ids_are_ignored():   # {("discogs:404", "gnd:404")}
    ... == [Decision(2, 1, "merge")]

def test_load_exceptions_reads_the_file(tmp_path):   # header + one line -> {("discogs:9", "gnd:1")}
    ...

def test_the_shipped_exceptions_file_loads():
    assert load_exceptions() == set()
```

`no_years = lambda ids: {}`.

- [ ] **Step 2: Run them to see them fail**

Run: `docker compose run --rm test pytest tests/unit/catalogue/test_person_duplicates.py -q`
Expected: FAIL, `ModuleNotFoundError: catalogue.person_duplicates`.

- [ ] **Step 3: Implement `catalogue/person_duplicates.py` and the exceptions file**

- Name key: `catalogue.name_linking.name_key`; readable: `name_linking._readable(name, inverted=True)` and `not is_pseudo(name)`; numbered: `re.search(r"\(\d+\)\s*$", name)`. Anchor and candidate keys need `key.surname and key.given`.
- Candidate: `name_source is None and wikidata is None` (a set `gnd` is allowed: with `name_source` null it is a GND that gave no name).
- Order per key: several anchors -> `several_anchors` for every candidate; else each candidate with an anchor conflict -> `anchor_conflict`; the remaining candidates of the key, if any `BLOCK_KINDS` value differs among them -> all `candidate_conflict`; then call `first_years` once with all remaining candidate ids; `life_dates` if anchor birth year and first year exist and `first_year < birth + MIN_AGE`; then `exception` if `(f"{k}:{D[k]}", f"{j}:{K[j]}")` is in the set for any ID kinds k, j of `("gnd",) + BLOCK_KINDS + ("wikidata",)`; else `merge`.
- Module docstring: what the rule is, pointing to the spec, and the usage line of Task 4.

- [ ] **Step 4: Run the tests**

Run: `docker compose run --rm test pytest tests/unit/catalogue/test_person_duplicates.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add catalogue/person_duplicates.py catalogue/data/person_merge_exceptions.csv tests/unit/catalogue/test_person_duplicates.py
git commit -m "Decide person duplicates by name key and authority IDs" -m "Refs #62"
```

### Task 2: Merge step in build stage B2

**Files:**
- Modify: `rebuild/stage_b_persons.py` (new `merge_duplicates`, call in `run_persons` after "names", before "analyze")
- Modify: `tests/rebuild/known_deviations.py` only if Step 5 shows fixture deviations
- Test: `tests/rebuild/test_stage_b_persons.py`

**Interfaces:**
- Consumes: `find_duplicates`, `load_exceptions`, `PERSON_COLUMNS`, `Decision` (Task 1); `_Persons`, `_write` (this file).
- Produces: `merge_duplicates(conn, exceptions: set[tuple[str, str]] | None = None) -> dict[str, int]` with keys `duplicates_merged` and `duplicates_<outcome>` for each block outcome (0 when none); `None` means `load_exceptions()`. `run_persons` merges these into its counts.

- [ ] **Step 1: Write the failing tests** (in a fresh build schema, as `test_an_equal_wikidata_id_merges_persons_and_fills_ids` does; credits via a minimal `mention_person` row only where the test needs years or remapping, reuse what `tests/rebuild_helpers.py` offers)

```python
def test_a_duplicate_merges_and_its_credits_move(rebuild_url):
    # gnd person 'Rose, Fred' (name_source 'gnd', birth '1897-08-24'); discogs person 'Fred Rose' with one credit 1949
    counts = merge_duplicates(conn, set())
    assert counts["duplicates_merged"] == 1
    # one person left, gnd and discogs on it, the credit points to it

def test_a_nameless_gnd_does_not_move_to_the_anchor(rebuild_url):
    # anchor: name_source 'wikidata', wikidata 'Q1', no gnd; candidate: gnd '1587889374', name_source null
    # after merge: the kept person's gnd is null

def test_blocked_duplicates_stay_apart_and_are_counted(rebuild_url):
    # anchor discogs '1', candidate discogs '2' -> two persons remain, counts["duplicates_anchor_conflict"] == 1

def test_run_persons_reports_duplicate_counts(rebuild_url, fixture_store):
    # build_through(rebuild_url, "b1"), then run_persons -> "duplicates_merged" in the counts
```

- [ ] **Step 2: Run them to see them fail**

Run: `docker compose run --rm test pytest tests/rebuild/test_stage_b_persons.py -q`
Expected: the four new tests FAIL (`ImportError: merge_duplicates`).

- [ ] **Step 3: Implement `merge_duplicates`**

Load `select {PERSON_COLUMNS + ('isni',) + DATES} from person`; `first_years` queries `select mp.person_id, min(m.year_from) y from mention_person mp join mention m on m.id = mp.mention_id where mp.person_id = any(%s) and m.year_from is not null group by 1`. Build `_Persons` from the same rows; for each `merge` decision set `drop["gnd"] = None` when the drop has a GND and `name_source` null (before `persons.merge`), then `persons.merge(keep, drop)`. Write with `_write(conn, persons, [])`. Log the counts. In `run_persons`: `counts |= _timed("duplicates", lambda: merge_duplicates(conn))` after "names".

- [ ] **Step 4: Run the B2 tests**

Run: `docker compose run --rm test pytest tests/rebuild/test_stage_b_persons.py -q`
Expected: all pass, except possibly `test_persons_group_credits_as_today` (see Step 5).

- [ ] **Step 5: Handle the comparison with today**

If `test_persons_group_credits_as_today` fails because the fixtures contain a duplicate pair, add each deviating `(kind, member)` from the failure to `KNOWN_DEVIATIONS` as `("improvement", "person duplicate merged by name rule (#62)")` and relax nothing else. If the fixtures contain no pair, change nothing.
Run: `docker compose run --rm test pytest tests/rebuild -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add rebuild/stage_b_persons.py tests/rebuild/test_stage_b_persons.py tests/rebuild/known_deviations.py
git commit -m "Merge person duplicates by name in build stage B2" -m "Refs #62"
```

### Task 3: Old person IDs keep resolving after a merge

**Files:**
- Test: `tests/rebuild/test_ids.py`
- Modify (only if the fixtures lack a pair): the smallest fixture under `tests/fixtures/catalogue/` that can carry one Discogs credit named like a GND-named fixture person

**Interfaces:**
- Consumes: `merge_duplicates` (Task 2), `_build`, `_one`, `ID_KINDS` helpers of `tests/rebuild/test_ids.py`.

- [ ] **Step 1: Write the test** `test_a_person_duplicate_merge_redirects_both_old_ids`

Build 1 with `monkeypatch.setattr(rebuild.stage_b_persons, "merge_duplicates", lambda conn, exceptions=None: {})`; note the live ids of the anchor and the candidate (by their authority IDs). Undo the patch, build 2. Assert: one live person carries both authority IDs; its id is one of the two old ids; the other old id has a `live.person_redirect` row (or registry redirect) to it; neither old id is in `live.id_gone`.

- [ ] **Step 2: Run it**

Run: `docker compose run --rm test pytest tests/rebuild/test_ids.py::test_a_person_duplicate_merge_redirects_both_old_ids -q`
Expected: PASS without code changes (the registry already redirects merges). If it fails because the fixtures have no duplicate pair, add the fixture credit and rerun; if it fails for another reason, stop and report — `ids_match` stays unchanged per the spec.

- [ ] **Step 3: Commit**

```bash
git add tests/rebuild/test_ids.py tests/fixtures
git commit -m "Test that merged person duplicates keep both old IDs resolving" -m "Refs #62"
```

### Task 4: Report for the owner's sample

**Files:**
- Modify: `catalogue/person_duplicates.py` (`write_report`, `main`)
- Modify: `README.md` line with the read-only checks (add `python -m catalogue.person_duplicates report DIR`)
- Test: `tests/integration/catalogue/test_person_duplicates_report.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: `write_report(conn, out: Path, sample: int = 50, per_kind: int = 10, seed: int = 62) -> dict[str, int]` (counts per outcome); CLI `python -m catalogue.person_duplicates report OUT_DIR`.

Files written (UTF-8, header row):
- `merges.csv`: `kind, drop_id, drop_name, drop_ids, drop_credits, drop_years, drop_roles, drop_titles, keep_id, keep_name, keep_ids, keep_life, keep_credits` — `kind` is the candidate kind (`gnd without name`, `bnf`, `discogs`, `sbn`, `other`, in that precedence), `*_ids` as `discogs:9 gnd:1`, `drop_years` as `1929–1949`, `drop_roles` the distinct `role_category` values, `drop_titles` two record titles joined by ` | `.
- `blocked.csv`: same columns plus `outcome`.
- `sample.csv`: rows of `merges.csv`; per kind `min(per_kind, size of kind)`, the rest of `sample` drawn from all remaining merges, `random.Random(seed)`.

- [ ] **Step 1: Write the failing test** `test_report_files(catalogue_db, tmp_path)`: insert a GND anchor, one mergeable Discogs candidate with a credit on an imported record, one anchor-conflict candidate. Assert `merges.csv` has 1 row with `kind == "discogs"` and the record title in `drop_titles`, `blocked.csv` 1 row with `outcome == "anchor_conflict"`, `sample.csv` 1 row, and the person table is unchanged.

- [ ] **Step 2: Run it to see it fail**

Run: `docker compose run --rm test pytest tests/integration/catalogue/test_person_duplicates_report.py -q`
Expected: FAIL, `ImportError: write_report`.

- [ ] **Step 3: Implement `write_report` and `main`** (argparse with subcommand `report` and positional `out`; `connect()` from `catalogue.db`; `set statement_timeout = '300s'`; details of credits, years, roles and titles queried only for the persons in the decisions, in chunks of 1,000 ids).

- [ ] **Step 4: Run the test**

Run: `docker compose run --rm test pytest tests/integration/catalogue/test_person_duplicates_report.py tests/unit/catalogue/test_person_duplicates.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add catalogue/person_duplicates.py tests/integration/catalogue/test_person_duplicates_report.py README.md
git commit -m "Add a read-only report of person duplicate merges" -m "Refs #62"
```

### Task 5: Report on the local database and hand-over

- [ ] **Step 1: Check the database is free**

Run: `docker compose exec -T db psql -U eerc -d catalogue -c "select pid, now()-query_start, left(query,60) from pg_stat_activity where datname='catalogue' and state<>'idle' and pid<>pg_backend_pid()"`
Expected: 0 rows (otherwise ask the owner).

- [ ] **Step 2: Run the report**

Run: `docker compose exec -T catalogue python -m catalogue.person_duplicates report /tmp/issue-62` then `docker compose cp catalogue:/tmp/issue-62 D:/catalogue-data/reference/issue-62` (next to `issue-104`; nothing lands in the repository)
Expected: counts close to the spec's table (2,515 merged, 618 / 75 / 61 / 54 blocked); explain any difference over 5 %.

- [ ] **Step 3: Full suite and push**

Run: `docker compose run --rm test` — only if no local build or data run is going. Expected: all pass (known failure #216 excepted if still open).
Push the branch, open a PR with `Refs #62` and `Refs #90` (neither closes yet: the sample check and the build numbers are still open).

- [ ] **Step 4: Comment on #62** with the report counts, the path of `sample.csv` for the owner's check, and the reminder that the merges reach the catalogue with the next build (owner's OK).
