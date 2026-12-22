# GND profiles and gender (#116) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fetch GND profiles and Wikidata genders into the authority store, and let every build write one `person_profile` row per person with the chosen gender, life dates, places, occupations and variants, plus a read-only conflict report.

**Architecture:** Two new steps in `fetch-authorities` fill the store kinds `gnd-profiles` and `wikidata-genders`; a draft of them is already in the working tree. Pure rule functions in a new module `catalogue/person_profiles.py` turn a person row, its kind and its store values into a profile row and its conflicts. Stage B2 calls them in a new last step "profiles", and the report CLI calls the same functions on live.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL 17, pytest in Docker.

**Spec:** `docs/superpowers/specs/2026-12-22-gnd-profiles-design.md`

## Global Constraints

- Every commit message ends with a line `Refs #116` (and the Co-Authored-By line).
- Tests run only under your own project name: `docker compose -p eerc-gnd116 run --rm test pytest <paths>`. Before you start, check that no local build or data run is going (`docker ps`). If one is, do not start tests: ask.
- No network calls, no `fetch` against the real store, no build, no Azure workflow.
- No gender derived from names. Ensembles and placeholders never get a gender. Ensembles get no life dates and no places either.
- The build asks no service: `person_profiles` reads only the `AuthorityStore`.
- Migrations change the schema only.
- Date values are `YYYY`, `YYYY-MM` or `YYYY-MM-DD`. Source values are `wikidata` or `gnd`.
- Code, comments and docs are in English.

## Review Focus

1. A store without `gnd-profiles` / `wikidata-genders` (the local store today): B2 must not stop, it counts `profile_not_in_store`. Test in Task 3.
2. A `gnd-profiles` value of `null` (lobid does not know the ID): no crash, treated like no profile. Test in Task 2.
3. A person whose GND record is a corporate body or a work, but whose kind is `person`: no GND gender, and the report flags it in `types.csv`. Tests in Tasks 2 and 4.
4. A Wikidata date `YYYY-01-01` against a GND full date in the same year: the GND day wins, no conflict. Test in Task 2.
5. The report on live before any build, where every `person.kind` is still `person`: the kind comes from `decide_kind`, so an orchestra gets no gender. Test in Task 4.

---

### Task 1: Fetch steps `profiles` and `genders` (finish the draft)

The working tree already holds the draft: `catalogue/authorities/clients.py` (`gnd_profile`, `parse_lobid_profiles`, `build_gender_query`, `parse_gender_bindings`), `fetch.py` (steps `profiles` and `genders`, the shared `_fetch_lobid`), `store.py` (two new kinds), the workflow, README and `docs/operations.md`, and tests in `tests/unit/catalogue/test_authority_clients.py`, `tests/unit/catalogue/test_authority_store.py` and `tests/integration/catalogue/test_authority_fetch.py`.

**Files:**
- Modify (review): the files above
- Modify: `docs/pipeline.md`, the "Inputs" table row "Authority store": add "GND profiles, Wikidata genders"

**Interfaces:**
- Produces: store kinds `gnd-profiles` (GND ID -> `{"name", "types", "gender", "birth", "death", "birth_place", "death_place", "occupations", "variants"}` or `None`) and `wikidata-genders` (QID -> sorted `list[str]`, `"male"`/`"female"`/other QID, `[]` for none), exactly as in the spec section "Store values".

- [ ] **Step 1: Check the draft against the spec section "Fetch steps"**

Check each point: `profiles` asks for `_gnd_ids(run, pairs)`, *without* removing the DNB names. `genders` asks for persons' QIDs plus stored item QIDs, only valid QIDs. Both steps come after `names` and `labels` in `STEPS`. `gender` is set only when `"Person" in types`. Dates use `GND_DATE`. Fix any difference.

- [ ] **Step 2: Run the fetch and store tests**

Run: `docker compose -p eerc-gnd116 run --rm test pytest tests/unit/catalogue/test_authority_clients.py tests/unit/catalogue/test_authority_store.py tests/integration/catalogue/test_authority_fetch.py -q`
Expected: all pass. A failure is a bug in the draft: fix the code, not the test, unless the test contradicts the spec.

- [ ] **Step 3: Add `profiles` and `genders` to `docs/pipeline.md` (Inputs table)**

- [ ] **Step 4: Commit**

```bash
git add .github/workflows/catalogue-job.yml README.md docs/operations.md docs/pipeline.md catalogue/authorities tests/unit/catalogue/test_authority_clients.py tests/unit/catalogue/test_authority_store.py tests/integration/catalogue/test_authority_fetch.py
git commit -m "Fetch GND profiles and Wikidata genders into the authority store" -m "Refs #116"
```

---

### Task 2: Rule functions `catalogue/person_profiles.py`

**Files:**
- Create: `catalogue/person_profiles.py`
- Test: `tests/unit/catalogue/test_person_profiles.py`

**Interfaces:**
- Consumes: store values from Task 1; `AuthorityStore.get(kind, ident) -> (value, present)` and `.entries(kind)`; `catalogue.wikidata.rows_from_items`; `catalogue.authorities.fetch.ITEM_KINDS` (or the tuple in `catalogue.wikidata.ITEM_KINDS`).
- Produces (used by Tasks 3 and 4):
  - `PROFILE_COLUMNS: tuple[str, ...]`, the insert columns of `person_profile` in this order: `person_id, gnd_types, gender, gender_source, birth, birth_source, death, death_source, birth_place, birth_place_gnd, death_place, death_place_gnd, occupations, variants`.
  - `wikidata_date(value: str | None) -> str | None`
  - `choose_date(gnd: str | None, wikidata: str | None) -> tuple[str | None, str | None, bool]` returns (value, source, conflict).
  - `choose_gender(gnd: str | None, wikidata: list[str] | None) -> tuple[str | None, str | None, bool]`
  - `wikidata_dates(store) -> dict[str, tuple[str | None, str | None]]`: QID -> (birth, death), from all `wikidata-by-*` items via `rows_from_items` (earliest value, as today).
  - `type_problem(kind: str, gnd_types: list[str]) -> str | None`
  - `@dataclass Collected: rows: list[dict]; conflicts: list[dict]; type_problems: list[dict]; counts: dict[str, int]`
  - `collect(persons: Iterable[dict], store) -> Collected`. Each person dict has `id, name, gnd, wikidata, kind`. `rows` are dicts keyed by `PROFILE_COLUMNS` (`occupations` as a Python list, the caller wraps it in `Jsonb`).

The rules (spec "Rules", plus one refinement of the life-date rule that the spec's cases imply):

- `wikidata_date`: `"1891-01-01"` -> `"1891"`; anything else unchanged.
- `choose_date`, with W = `wikidata_date(wikidata)`:
  - Only one value present: use it, with its source, no conflict.
  - Different years: `(W, "wikidata", True)`.
  - One value is a prefix of the other: the longer one, with its source, no conflict. Equal values give `"wikidata"`.
  - Otherwise (same year, neither a prefix of the other): `(W, "wikidata", True)`.
- `choose_gender`, with g = the GND gender if it is `"male"` or `"female"`, else `None`, and w = the Wikidata list or `[]`:
  - `len(w) == 1`: `(w[0], "wikidata", g is not None and g != w[0])`.
  - `len(w) > 1`: `(g, "gnd", False)` if `g in w`, else `(None, None, True)`.
  - `w == []`: `(g, "gnd", False)` if g, else `(None, None, False)`.
- `collect`, per person:
  - `kind == "placeholder"`: skipped, no row, no count.
  - G = the `gnd-profiles` value of `person["gnd"]`. A missing entry adds 1 to `profile_not_in_store`, and G is treated as `None`. A `null` value is just `None`.
  - Kind `ensemble`: only `gnd_types`, `occupations` and `variants` from G.
  - Kind `person`: gender, birth and death by the rules above. Places, occupations, variants and types come from G. The Wikidata genders come from `wikidata-genders[person["wikidata"]]` and the dates from `wikidata_dates`.
  - A row is kept only if any value is non-empty.
  - Each conflict is appended as `{"person_id", "name", "gnd", "wikidata", "field", "gnd_value", "wikidata_value", "chosen"}`. Gender lists are joined with `","`.
  - `type_problem` hits are appended as `{"person_id", "name", "gnd", "kind", "gnd_types", "problem"}`.
  - Counts: `profile_rows`, `profile_gender_<src>`, `profile_birth_<src>`, `profile_death_<src>` (`src` in `wikidata`, `gnd`), `profile_conflict_gender`, `profile_conflict_birth`, `profile_conflict_death`, `profile_not_in_store`. All keys are always present.
- `type_problem`: `None` for empty types. Otherwise it returns:
  - `"corporate body GND"` if kind is `person` and `"CorporateBody" in types`;
  - `"person GND"` if kind is `ensemble` and `"Person" in types`;
  - `"other GND type"` if neither `Person` nor `CorporateBody` is in types;
  - else `None`.

- [ ] **Step 1: Write the failing tests**

```python
from catalogue.person_profiles import choose_date, choose_gender, collect, type_problem, wikidata_date

def test_wikidata_january_first_counts_as_year():
    assert wikidata_date("1891-01-01") == "1891" and wikidata_date("1891-03-24") == "1891-03-24"

def test_wikidata_wins_a_different_year():          # John Brownlee
    assert choose_date("1959-01-12", "1969-01-10") == ("1969-01-10", "wikidata", True)

def test_gnd_day_fills_a_wikidata_year():
    assert choose_date("1911-11-05", "1911-01-01") == ("1911-11-05", "gnd", False)

def test_same_year_other_day_is_a_conflict():
    assert choose_date("1867-03-24", "1867-04-02") == ("1867-04-02", "wikidata", True)

def test_one_source_only():
    assert choose_date("1877", None) == ("1877", "gnd", False)
    assert choose_date(None, "1891-01-01") == ("1891", "wikidata", False)
    assert choose_date(None, None) == (None, None, False)

def test_gender_wikidata_wins_and_conflict_is_flagged():    # Roy Rogers
    assert choose_gender("female", ["male"]) == ("male", "wikidata", True)

def test_gnd_not_known_is_none():
    assert choose_gender("notKnown", ["female"]) == ("female", "wikidata", False)
    assert choose_gender("notKnown", []) == (None, None, False)

def test_several_wikidata_genders():
    assert choose_gender("female", ["female", "male"]) == ("female", "gnd", False)
    assert choose_gender(None, ["female", "male"]) == (None, None, True)

def test_type_problem():
    assert type_problem("person", ["CorporateBody", "MusicalCorporateBody"]) == "corporate body GND"
    assert type_problem("ensemble", ["DifferentiatedPerson", "Person"]) == "person GND"
    assert type_problem("person", ["MusicalWork", "Work"]) == "other GND type"
    assert type_problem("person", ["DifferentiatedPerson", "Person"]) is None
```

Add `collect` tests with an `AuthorityStore` in `tmp_path`:
- `test_collect_person_row`: a person with full G and W gives one row with all columns. `occupations` is a list of dicts, and the counts are as expected.
- `test_collect_ensemble_has_no_gender_dates_or_places`: G of an ensemble with gender data present still gives `gender`, `birth` and `birth_place` as `None`.
- `test_collect_skips_placeholders`: no row, and counts are all 0.
- `test_collect_null_profile_and_missing_profile`: a `None` value gives no crash and no `not_in_store`. A missing entry gives `profile_not_in_store == 1`, and a row from Wikidata dates alone.
- `test_collect_person_with_corporate_body_gnd`: no GND gender, and one `type_problems` entry.

- [ ] **Step 2: Run them to see them fail**

Run: `docker compose -p eerc-gnd116 run --rm test pytest tests/unit/catalogue/test_person_profiles.py -q`
Expected: FAIL, `ModuleNotFoundError: catalogue.person_profiles`

- [ ] **Step 3: Implement the module** with the interfaces and rules above. The module docstring states the rules and the usage line of the report (Task 4).

- [ ] **Step 4: Run the tests**

Same command. Expected: PASS.

- [ ] **Step 5: Commit** with message `Choose profile facts from GND and Wikidata per person` and `Refs #116`.

---

### Task 3: Table `person_profile` and B2 step "profiles"

**Files:**
- Create: `catalogue/db/migrations/028_person_profile.sql`
- Modify: `rebuild/stage_b_persons.py`: new `write_profiles`, called last in `run_persons`
- Modify: `docs/pipeline.md`: B2 row "persons, Wikidata, names, name links" plus ", kinds, profiles"
- Test: `tests/rebuild/test_stage_b_persons.py`

**Interfaces:**
- Consumes: `collect`, `PROFILE_COLUMNS` from Task 2.
- Produces: `write_profiles(conn, store) -> dict[str, int]` (the `collect` counts), and the table `person_profile` as in the spec section "Table". The foreign key is `on delete cascade`, and `gender_source`, `birth_source` and `death_source` each get `check (x in ('wikidata', 'gnd'))`.

- [ ] **Step 1: Write the failing tests** (using the helpers `_person` and `_store` already in the file)

```python
def test_write_profiles_fills_the_table(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        roy = _person(conn, "Rogers, Roy", gnd="119320150", wikidata="Q1")
        store = _store(tmp_path)
        store.put("gnd-profiles", "119320150", {"name": "Rogers, Roy", "types": ["Person"], "gender": "female",
                  "birth": "1911-11-05", "death": None, "birth_place": {"gnd": "4016802-5", "label": "Cincinnati"},
                  "death_place": None, "occupations": [{"gnd": "4033010-2", "label": "Sänger"}],
                  "variants": ["Slye, Leonard"]}, date(2026, 12, 22))
        store.put("wikidata-genders", "Q1", ["male"], date(2026, 12, 22))
        store.put("wikidata-by-gnd", "119320150", [{"wikidata": "Q1", "gnd": ["119320150"], "birth": ["1911-01-01"],
                  "death": ["1998-07-06"]}], date(2026, 12, 22))
        counts = write_profiles(conn, store)
        row = conn.execute("select * from person_profile").fetchone()
    assert row["person_id"] == roy and row["gender"] == "male" and row["gender_source"] == "wikidata"
    assert (row["birth"], row["birth_source"]) == ("1911-11-05", "gnd")
    assert (row["death"], row["death_source"]) == ("1998-07-06", "wikidata")
    assert row["birth_place"] == "Cincinnati" and row["occupations"] == [{"gnd": "4033010-2", "label": "Sänger"}]
    assert counts["profile_rows"] == 1 and counts["profile_conflict_gender"] == 1
```

Also add:
- `test_write_profiles_twice_keeps_one_row`: idempotent for `--resume`.
- `test_write_profiles_without_profile_kinds_counts_not_in_store`: store without `gnd-profiles` gives no error, and `profile_not_in_store == 1`.
- `test_run_persons_reports_profile_counts`: like `test_run_persons_reports_kind_counts`, asserts `"profile_rows" in counts`.

`date` must be imported in the test file where it is used.

- [ ] **Step 2: Run them to see them fail**

Run: `docker compose -p eerc-gnd116 run --rm test pytest tests/rebuild/test_stage_b_persons.py -q -k profile`
Expected: FAIL (`ImportError: write_profiles`)

- [ ] **Step 3: Write the migration** with a header comment in the style of `027_person_kind.sql`: issue, spec path, "schema only, filled by build stage B2 (step "profiles"), empty until the next build".

- [ ] **Step 4: Implement `write_profiles(conn, store)`**

It reads `select id, name, gnd, wikidata, kind from person`, then `collect`, then `delete from person_profile`, then `executemany` insert (wrap `occupations` in `psycopg.types.json.Jsonb`), then `commit`, logs `"B2 profiles: %s"` and returns the counts. In `run_persons` add, after "kinds": `counts |= _timed("profiles", lambda: write_profiles(conn, store))`. The store opened there already holds every kind (`AuthorityStore` loads all `KINDS`).

- [ ] **Step 5: Run the B2 tests and the migration test**

Run: `docker compose -p eerc-gnd116 run --rm test pytest tests/rebuild/test_stage_b_persons.py tests/integration/catalogue/test_person_kinds_report.py -q`
Expected: PASS. (The second file checks that the test schema with all migrations still sets up.)

- [ ] **Step 6: Commit** with message `Write person profiles in build stage B2` and `Refs #116`.

---

### Task 4: Report `python -m catalogue.person_profiles report`

**Files:**
- Modify: `catalogue/person_profiles.py`: `write_report`, `main`, `if __name__ == "__main__"`
- Modify: `README.md`: list of read-only checks, add `python -m catalogue.person_profiles report DIR` (conflicts between GND and Wikidata and GND type problems, #116)
- Test: `tests/integration/catalogue/test_person_profiles_report.py`

**Interfaces:**
- Consumes: `collect` (Task 2); `decide_kind`, `load_placeholders`, `ROLE_COUNTS_SQL`, `KIND_COLUMNS` from `catalogue.person_kinds`; `open_store`-like loading via `AuthorityStore(store_dir)`.
- Produces: `write_report(conn, store, out: Path) -> dict[str, int]`. It writes `conflicts.csv` (columns `person_id, name, gnd, wikidata, field, gnd_value, wikidata_value, chosen`) and `types.csv` (columns `person_id, name, gnd, kind, gnd_types, problem`; `gnd_types` joined with `","`). It returns the rows per file plus the `collect` counts. CLI: `report OUT_DIR [--store DIR]`, with `DIR` defaulting to `.cache/authorities` (as in `person_names`) and `statement_timeout = '300s'`. It prints the counts.

The kind of each person comes from `decide_kind(person, n, e, placeholders)`, never from `person.kind` (spec "Calls made"). The report is read-only.

- [ ] **Step 1: Write the failing test**

Use `add_person` and `add_statement` from `tests.catalogue_web_data`, as in `test_person_kinds_report.py`, and an `AuthorityStore` in `tmp_path`. The fixtures:
- `roy`: GND female, Wikidata `["male"]`;
- `orchestra`: `add_person(conn, "Odeon-Orchester", gnd="2")`, with a GND profile of types `["Person"]` and gender `"male"`;
- `body`: kind person, with a GND profile of types `["CorporateBody"]`.

Asserts:
- `person` is unchanged (compare `select *` before and after);
- `conflicts.csv` holds exactly one row `(roy, "gender", "female", "male", "male")`;
- `types.csv` holds `orchestra` with `"person GND"` and `body` with `"corporate body GND"`;
- no conflict row and no gender for the orchestra.

- [ ] **Step 2: Run it to see it fail**

Run: `docker compose -p eerc-gnd116 run --rm test pytest tests/integration/catalogue/test_person_profiles_report.py -q`
Expected: FAIL (`ImportError: write_report`)

- [ ] **Step 3: Implement `write_report` and `main`**

- [ ] **Step 4: Run the test, then all tests of this branch**

Run: `docker compose -p eerc-gnd116 run --rm test pytest tests/unit/catalogue/test_person_profiles.py tests/integration/catalogue/test_person_profiles_report.py tests/rebuild/test_stage_b_persons.py tests/unit/catalogue/test_authority_clients.py tests/unit/catalogue/test_authority_store.py tests/integration/catalogue/test_authority_fetch.py -q`
Expected: PASS.

- [ ] **Step 5: Commit** with message `Report GND and Wikidata conflicts of person profiles` and `Refs #116`.

---

## After the tasks (not for the implementer)

- Whole-branch review. Then the full suite under `-p eerc-gnd116`, if no local build is running.
- Push and open a PR with `Refs #116` (the issue closes after the staging fetch and the build). The owner merges.
- Comment in #116 with the measured numbers and decisions. Create follow-up issues: GND type as input to the kind rule (#64); the website decision on gender.
- Rollout as in the spec: the staging fetch and the build each need the owner's OK.
