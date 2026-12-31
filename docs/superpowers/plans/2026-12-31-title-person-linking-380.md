# Title Person Linking (#380) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new build step B2b links an open library author credit to the person whom the other sources credit for the same title and surname, marked `link_method = 'title_person'`.

**Architecture:** `catalogue/title_person_links.py` holds the rule as functions without database access and one set-based pass, built like `catalogue/dominant_name_links.py`. The step runs after B2 and before B3, so works read the new links. The same functions run in the rule lab, where the rule is measured before any build.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL, DuckDB (rule lab), pytest.

**Spec:** `docs/superpowers/specs/2026-12-31-title-person-linking-380.md`

## Global Constraints

- English in code, comments, commits and docs. Every commit has the line `Refs #380`. Work on the branch `feature/title-persons-380`.
- Values: share at least 0.90, at least 1 credit. "Identified" means a GND or Wikidata ID.
- Evidence is only `link_method = 'authority'` in an authoring role (`AUTHORING`), from sources other than the credit's own. Discogs counts as evidence.
- In scope are credits of sources with `kind = 'holding'`, `cardinality(authority_hints) = 0`, a derived category (`_AUTHORED`) in `AUTHORING`, and `person_id is null or link_method = 'title_person'`. No other link is ever changed.
- Migrations change the schema only. A second run over unchanged data writes nothing.
- Unit tests: `.venv/Scripts/pytest <file>`. DB tests: `docker compose run --rm test pytest <file>`, after `docker ps` shows no `db-test` of another session. Never run the full suite locally.
- No full build and no write to the local `catalogue` database without the owner's OK. Before a build, `df -h /c` must show clearly more than 12 GB free.

## Review Focus

- Strauss father and son have the same name. A title credited to both must stay open, although the spec treats equal names as one person: different birth years make them two. `test_same_name_with_other_birth_year_is_a_rival` (Task 1).
- A mention without a title (BnF has them) must stay open and not crash: `test_no_title_gives_no_keys` (Task 1).
- "Strauß" in the credit must find evidence written "Strauss": `test_spellings_share_evidence` (Task 1).
- A link whose evidence is gone must be removed, and its category must become `author` again: `test_link_is_cleared_when_the_evidence_is_gone` (Task 2).
- An entry whose title matches through both title and translation must not break the share: `test_translation_counts` (Task 1).

---

### Task 1: The rule

**Files:**
- Create: `catalogue/title_person_links.py`
- Test: `tests/unit/catalogue/test_title_person_rule.py`

**Interfaces:**
- Consumes: `name_key`, `_kind`, `_Index`, `build_person_index`, `IndexRows` from `catalogue.name_linking`; `Candidate`, `name_string` from `catalogue.dominant_name_links`; `parse_title` from `catalogue.works.titles`; `normalize` from `catalogue.works.text`; `GENERIC_TITLES` from `catalogue.works.clustering`; `TEMPO_WORDS` from `catalogue.works.matching`.
- Produces:
  - `METHOD = "title_person"`, `MIN_CREDITS = 1`, `SHARE = 0.90`
  - `title_keys(title: str | None, source: str) -> tuple[str, ...]`: the distinct `normalize`d main titles and translations of all segments, without generic ones. Cached with `lru_cache`.
  - `one_side(title: str | None, source: str) -> bool`: `parse_title` gives exactly one segment
  - `class TitleEvidence`: `__init__(people: Iterable[dict], credits: Iterable[dict], wanted: Collection[tuple[str, str]])`. `people` has `id, name, birth_text, has_id, kind`; `credits` has `source, title, name_as_credited, person_id, n`; `wanted` holds the `(title key, surname)` pairs of the credits in scope, and everything else is dropped while reading.
  - `TitleEvidence.of(name: str, title: str | None, source: str) -> Counter[int]`: credits per person over all keys of the title, without those of `source`
  - `TitleEvidence.people: dict[int, Candidate]`
  - `decide(name: str, title: str | None, source: str, evidence: TitleEvidence, index: _Index) -> int | None`

- [ ] **Step 1: Write the failing tests**

Build the index with `build_person_index(IndexRows(...))` as `tests/unit/catalogue/test_person_index_rows.py` does. `decided(name, title, *credits)` is a local helper that builds the evidence from `(source, title, credited name, person, n)` rows and calls `decide(..., source="dnb")`.

```python
# persons: id -> name, birth, identified, kind
SON, FATHER, JOSEF = 1, 2, 3        # "Strauss, Johann" 1825-10-15; "Strauss, Johann" 1804-03-14; "Strauss, Josef" 1827; all identified
WALTER, WILLI = 4, 5                # "Kollo, Walter" 1878, "Kollo, Willi" 1904, identified
BARE, SCHISA = 6, 7                 # "Kollo" and "M. Schisa", no birth, not identified
HUBER = 8                           # "Huber, Werner", not identified
SON_AGAIN = 9                       # "Johann Strauss", birth "1825", identified (duplicate of SON)
WRIGHT = 10                         # "Wright, Lawrence" 1888, identified, credited as "Horatio Nicholls"
BAND = 11                           # "Kollo", kind "ensemble", identified

def test_no_title_gives_no_keys():
    assert title_keys(None, "bnf") == title_keys("  ", "dnb") == ()

def test_generic_titles_are_no_keys():
    for title in ("Ave Maria", "Allegro moderato", "1"):
        assert title_keys(title, "dnb") == ()

def test_title_decides_a_surname():
    assert decided("Kollo", "Das Veilchen : Foxtrot", ("discogs", "Das Veilchen", "Walter Kollo", WALTER, 1)) == WALTER

def test_spellings_share_evidence():
    assert decided("Strauß", "Das Veilchen", ("discogs", "Das Veilchen", "Johann Strauss", SON, 1)) == SON

def test_translation_counts():
    rows = [("discogs", "Das Veilchen (The Violet)", "Walter Kollo", WALTER, 2)]
    assert decided("Kollo", "The Violet", *rows) == WALTER
    assert decided("Kollo", "Das Veilchen (The Violet)", *rows) == WALTER

def test_share():
    assert decided("Kollo", "Das Veilchen", ("discogs", "Das Veilchen", "Walter Kollo", WALTER, 9),
                   ("sbn", "Das Veilchen", "M. Kollo", SCHISA, 1)) == WALTER
    assert decided("Kollo", "Das Veilchen", ("discogs", "Das Veilchen", "Walter Kollo", WALTER, 8),
                   ("sbn", "Das Veilchen", "M. Kollo", SCHISA, 1)) is None

def test_second_identified_namesake_blocks():
    assert decided("Kollo", "Das Veilchen", ("discogs", "Das Veilchen", "Walter Kollo", WALTER, 99),
                   ("discogs", "Das Veilchen", "Willi Kollo", WILLI, 1)) is None

def test_same_name_with_other_birth_year_is_a_rival():
    son = ("discogs", "Das Veilchen", "Johann Strauss", SON, 99)
    assert decided("Strauss", "Das Veilchen", son, ("bnf", "Das Veilchen", "Johann Strauss", FATHER, 1)) is None
    assert decided("Strauss", "Das Veilchen", son, ("bnf", "Das Veilchen", "Johann Strauss", SON_AGAIN, 1)) == SON

def test_bare_entries_and_ensembles_are_no_evidence():
    assert decided("Kollo", "Das Veilchen", ("discogs", "Das Veilchen", "Kollo", BARE, 50),
                   ("discogs", "Das Veilchen", "Kollo", BAND, 50), ("discogs", "Das Veilchen", "Walter Kollo", WALTER, 1)) == WALTER

def test_own_source_is_no_evidence():
    assert decided("Kollo", "Das Veilchen", ("dnb", "Das Veilchen", "Walter Kollo", WALTER, 5)) is None

def test_given_name_must_fit():
    rows = [("discogs", "Das Veilchen", "Walter Kollo", WALTER, 1)]
    assert decided("W. Kollo", "Das Veilchen", *rows) == WALTER
    assert decided("Willi Kollo", "Das Veilchen", *rows) is None

def test_given_name_must_fit_the_main_name():
    # Josef is once credited as "Johann Strauss", so the index alone lets him in
    assert decided("Johann Strauss", "Das Veilchen", ("discogs", "Das Veilchen", "Johann Strauss", JOSEF, 2)) is None
    # a pseudonym has another surname than the main name: only the index counts
    assert decided("Horatio Nicholls", "Das Veilchen", ("discogs", "Das Veilchen", "Horatio Nicholls", WRIGHT, 2)) == WRIGHT

def test_only_a_full_name_links_to_a_person_without_id():
    rows = [("discogs", "Das Veilchen", "Werner Huber", HUBER, 5)]
    assert decided("Werner Huber", "Das Veilchen", *rows) == HUBER
    for name in ("Huber", "W. Huber", "Wern. Huber"):
        assert decided(name, "Das Veilchen", *rows) is None

def test_credit_on_a_title_of_several_sides_stays_open():
    # DNB never splits; SBN does
    evidence = [("discogs", "Das Veilchen", "Walter Kollo", WALTER, 1)]
    assert decided("Kollo", "Das Veilchen / Der Tanz", *evidence, source="sbn") is None
```

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/pytest tests/unit/catalogue/test_title_person_rule.py`
Expected: FAIL, `No module named 'catalogue.title_person_links'`

- [ ] **Step 3: Implement the interface above**

`decide` works in this order: `one_side`; evidence without persons who are not of kind `person` and without unidentified persons whose own name has no given name; `MIN_CREDITS` and `SHARE`; the rival test; the given name (`index.by_surname[surname][person].fits(key) == "fit"`, then `compatible(key, name_key(person.name))` when the surnames are equal); the ID. A rival is another identified person, unless `name_string` is equal **and** the birth years are equal or one is missing. A title is generic when it is in `GENERIC_TITLES`, consists only of `TEMPO_WORDS`, or only of digits and spaces. The module docstring states the rule and names the spec.

- [ ] **Step 4: Run the tests**

Run: `.venv/Scripts/pytest tests/unit/catalogue/test_title_person_rule.py`
Expected: PASS

- [ ] **Step 5: Commit** the spec, this plan, the module and its test: `Decide open author credits by title and surname`

---

### Task 2: The database pass and who reads its links

**Files:**
- Modify: `catalogue/title_person_links.py`
- Create: `catalogue/db/migrations/038_title_person_link_method.sql`, `catalogue/db/migrations/039_validate_title_person_link_method.sql`
- Modify: `catalogue/name_linking.py` (`_AUTHORED` and its comment), `catalogue/disc_candidates.py:148-156`
- Test: `tests/integration/catalogue/test_title_person_links.py` (new), `test_migrations.py`, `test_disc_candidates_job.py:141`, `test_recording_evidence_db.py:145`, `works/test_work_inputs.py`, `tests/unit/test_imports.py:14`

**Interfaces:**
- Consumes: everything Task 1 produces; `_AUTHORED`, `_load_index`, `_author_category` from `catalogue.name_linking`.
- Produces: `link_by_title(conn, mention_ids: set[int] | None = None, commit: bool = True, write: bool = True) -> dict[str, int | float]` with the keys `title_person` (links held), `changed`, `cleared`, `credits`, `index_s`, `decide_s`. With `write=False` the decisions stay in the temp table `_tp_link`.

- [ ] **Step 1: Write the failing tests**

Use `World` from `tests/catalogue_helpers.py`. If `World.mention` and `World.elsewhere` cannot set a title, add an optional `title` parameter that keeps today's default.

- `test_open_credit_is_linked`: an open DNB `author` credit "Kollo" on "Das Veilchen" and a Discogs authority `composer` credit for Walter Kollo on "Das Veilchen" give `(walter, "title_person", "composer")` and counts `title_person 1, changed 1, cleared 0, credits 1`.
- `test_second_run_writes_nothing`: `changed` and `cleared` are 0.
- `test_link_is_cleared_when_the_evidence_is_gone`: delete the Discogs credit and run again; the credit is `(None, None, "author")` and `cleared` is 1.
- `test_other_links_hints_and_roles_are_untouched`: credits linked by `unique_name`, `recording_context` and `authority`, a credit with hints, a `vocal` credit and an open Discogs `composer` credit stay as they were.
- `test_name_links_are_no_evidence`: a Discogs credit linked by `unique_name` instead of `authority` decides nothing.
- `test_dry_run_changes_nothing`: with `write=False` the credit is still open and `changed` is 1.
- `test_scope_limits_the_run`: with `mention_ids={a}` only mention `a` is linked.
- `test_migrations.py`: a row with `title_person` can be inserted, as the test at line 337 does for `dominant_name`.
- Add `"title_person"` to the `parametrize` lists in `test_disc_candidates_job.py` and `test_recording_evidence_db.py`.
- `works/test_work_inputs.py::test_title_person_link_feeds_the_works`: a side with the open credits "Ghislanzoni" and "Verdi", where Verdi has a `title_person` link as `composer`, has the primary key `verdi`, and `side_persons` contains him.

- [ ] **Step 2: Run them to see them fail**

Run: `docker compose run --rm test pytest tests/integration/catalogue/test_title_person_links.py tests/integration/catalogue/test_migrations.py tests/integration/catalogue/test_disc_candidates_job.py tests/integration/catalogue/test_recording_evidence_db.py tests/integration/catalogue/works/test_work_inputs.py`
Expected: FAIL (`link_by_title` missing, check constraint violated)

- [ ] **Step 3: Write migrations 038 and 039**

Copies of 036 and 037 with `'title_person'` added to the list and #380 in the comments.

- [ ] **Step 4: Implement `link_by_title`**

Same shape as `link_by_dominance`: temp tables `_tp_credit` (with the mention's title and `s.code`) and `_tp_link`, chunks of 20,000, `Progress("B2b title persons: credits decided", ...)`, the same `changed` and `cleared` statements. First collect `wanted` from `_tp_credit`, then read the evidence grouped by source, title, `name_as_credited` and person with `count(distinct mention_id)`, through a server-side cursor. An `author` credit gets `_author_category(person_id, index)`. Works and present persons are not read.

- [ ] **Step 5: Adjust the readers**

Add `'title_person'` to `_AUTHORED` and to the excluded methods in `disc_candidates.py`, each with its reason in the comment. `NOT_FED` and `_BEFORE_LINK` in `catalogue/works/sides.py` stay unchanged; the comment there says that `title_person` feeds the works on purpose (#380). Add the module to the list in `tests/unit/test_imports.py`.

- [ ] **Step 6: Run the tests**

Run: the command of step 2, plus `tests/integration/catalogue/test_name_linking.py`, plus `.venv/Scripts/pytest tests/unit/test_imports.py tests/unit/catalogue/test_disc_candidates.py`
Expected: PASS

- [ ] **Step 7: Commit:** `Write title person links and keep them out of the disc evidence`

---

### Task 3: Build step B2b

**Files:**
- Create: `rebuild/stage_b_title_persons.py`
- Modify: `rebuild/build.py:50` (`STEPS`) and the step table at line 172, `tests/rebuild_helpers.py:60-70`, `docs/pipeline.md` (step table), `catalogue/title_person_links.py` (dry run)
- Test: `tests/rebuild/test_stage_b_title_persons.py` (new), `tests/rebuild/test_build.py:212`

**Interfaces:**
- Consumes: `link_by_title` from Task 2.
- Produces: `run_title_persons(conn) -> dict[str, int]` with `links`, `changed`, `cleared`; the stage name `"b2b"` in `build_through`; the command `python -m catalogue.title_person_links --dry-run [--sample N] [--seed S]`.

- [ ] **Step 1: Write the failing tests**

```python
# test_build.py
assert STEPS[STEPS.index("B2"):STEPS.index("B4") + 1] == ("B2", "B2b", "B3", "B3b", "B3c", "B4")
```

`test_b2b_links_and_a_second_run_changes_nothing`: as `test_stage_b_dominant_names.py`, with a new helper `plant_titled_credit(conn)` in `tests/rebuild_helpers.py` that adds an identified person, a Discogs authority credit for them on an existing Discogs mention titled "Testlied", and an open DNB `author` credit with the bare surname on a DNB mention with the same title; it returns `(person, mention, position)`.

- [ ] **Step 2: Run them to see them fail**

Run: `docker compose run --rm test pytest tests/rebuild/test_stage_b_title_persons.py tests/rebuild/test_build.py`
Expected: FAIL

- [ ] **Step 3: Implement** the stage after the model of `rebuild/stage_b_dominant_names.py`, and the step between B2 and B3. Its docstring says why it stands there: after "GND by name", before the works.

- [ ] **Step 4: Add the dry run** to `catalogue/title_person_links.py`: it refuses to run without `--dry-run`, prints the counts, the links per role and the wall time, and rolls back.

- [ ] **Step 5: Add the row `B2b`** to the step table in `docs/pipeline.md`: what it links, `link_method = 'title_person'`, that works read it and disc candidates do not, "not measured yet".

- [ ] **Step 6: Run the tests** of step 2 again, plus `tests/integration/catalogue/test_pipeline.py`. Expected: PASS

- [ ] **Step 7: Commit:** `Add build step B2b for title person links`

---

### Task 4: The rule in the lab

**Files:**
- Modify: `rebuild/lab/rules.py`, `rebuild/lab/persons.py`
- Test: `tests/unit/test_lab_rules.py`, `tests/rebuild/test_lab_persons.py`

**Interfaces:**
- Consumes: `TitleEvidence`, `decide`, `title_keys`, `METHOD` from Task 1; `link_by_title` from Task 2; `plant_titled_credit` from Task 3.
- Produces: `Knowledge` with the third field `titles: TitleEvidence`; the rule `Rule("title_person", "B2b", ("title_person",), ...)` directly after `name`.

- [ ] **Step 1: Write the failing tests**

- `test_lab_rules.py:29`: the steps are `["B2", "B2b", "B3b", "B3c"]`.
- `test_title_rule_needs_a_library_author_credit`: with evidence for the title, the chain decides a DNB `author` credit, and leaves the same credit open with `holding=False` or category `vocal`.
- `test_lab_persons.py`: `_plant` calls `plant_titled_credit`, the fixture runs `link_by_name, link_by_title, link_by_work, link_by_dominance`, and the expected methods include `title_person`. `test_lab_equals_build` then proves that lab and build agree.

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/pytest tests/unit/test_lab_rules.py` and `docker compose run --rm test pytest tests/rebuild/test_lab_persons.py`
Expected: FAIL

- [ ] **Step 3: Implement.** The rule's key is `(name, category, source, title)`. `_build_knowledge` creates `lab_scope` first and takes `wanted` from its library credits in authoring roles. `INDEX_MODULES` gains `title_person_links`, `works.titles`, `works.text`, `works.clustering` and `works.matching`, so that a change there rebuilds the cached index.

- [ ] **Step 4: Run the tests** of step 2, plus `.venv/Scripts/pytest tests/unit/test_lab_report.py`. Expected: PASS

- [ ] **Step 5: Commit:** `Measure title person links in the rule lab`

---

### Task 5: Measure, review, pull request

No code unless a check fails.

- [ ] **Step 1: Lab run**

```
.venv/Scripts/python -m rebuild lab-persons D:/catalogue-data/lab/build-22 --out D:/catalogue-data/lab/runs/title-380 --old D:/catalogue-data/lab/runs/main-b22 --verdicts D:/catalogue-data/reference/sample/verdicts-agents-final-build22.json --sample-group surname --sample-group initial --seed 380
```

Run it in the background; the first run builds the index and takes some minutes. Expected: about 31,400 credits gained for the DNB, open DNB author credits about 99,500, no right person lost in the #261 sample. A gain more than 10 % off is explained before going on.

- [ ] **Step 2: Agent review.** `review.csv` also holds changed links. A fresh agent that did not work on the rule judges its 100 rows against the raw records as right, wrong or unclear. At most 3 wrong. With more: set `MIN_CREDITS = 2`, adapt the tests of Task 1, repeat step 1 with `--seed 381` and review again. If that fails too, stop and ask the owner.

- [ ] **Step 3: Runtime.** Check `pg_stat_activity` first. The live schema of build 22 has its B3b and B3c links, so the dry run sees fewer credits than a build. Run `python -m catalogue.title_person_links --dry-run --sample 10000` and extrapolate the deciding part to the scope of a build (credits of `lab_scope` that are open after rule `name`); loading the index and the evidence does not grow with the sample. Expected: at most 6 minutes in total. Put the number into `docs/pipeline.md`.

- [ ] **Step 4: Comment in #380** with gain, controls, review result including the wrong and unclear cases, and runtime.

- [ ] **Step 5: Code review** of the branch by a fresh agent (`superpowers:requesting-code-review`), fixes with the targeted tests.

- [ ] **Step 6: Push and open the pull request** with `Refs #380`. Green CI on the last commit is the full suite.

---

### Task 6: Local build (only with the owner's OK)

- [ ] **Step 1: Ask the owner.** Say that it takes about 3 hours and which other merged rules it includes. Follow "Before the build" in `docs/pipeline.md`.
- [ ] **Step 2: Build** with the command in `docs/pipeline.md`, build number 23.
- [ ] **Step 3: Evaluate** with "After the build" in `docs/pipeline.md`: open DNB author credits before and after, the #261 sample including wrong works, works recall (#67), time of B2b.
- [ ] **Step 4: Decide by the spec.** If works recall is worse than on build 22, move B2b behind B3c, add `title_person` to `NOT_FED` and `_BEFORE_LINK`, and tell the owner.
- [ ] **Step 5: Comment in #380** with all figures, and close it when every "Done when" point is met.
