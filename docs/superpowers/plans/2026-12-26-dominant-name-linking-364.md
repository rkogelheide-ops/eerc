# Dominant name linking (#364) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new build step B3c links a credit that is still open to the person who clearly dominates its spelling, marked `link_method = 'dominant_name'`.

**Architecture:** `catalogue/dominant_name_links.py` holds the rule as pure functions and one set-based pass, built like `catalogue/work_composer_links.py`. The step runs directly after B3b. The new links are evidence for no other step.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL, pytest.

**Spec:** `docs/superpowers/specs/2026-12-26-dominant-name-linking-364.md`

## Global Constraints

- English in code, comments, commits and docs. Every commit has the line `Refs #364`. Work on the branch `feature/dominant-names-364`.
- Values: at least 3 credits, share at least 0.95, identified rivals together below 0.01. "Identified" means a GND or Wikidata ID.
- Evidence is only `link_method = 'authority'`.
- In scope are credits with `cardinality(authority_hints) = 0`, a category other than `ensemble`, and `person_id is null or link_method = 'dominant_name'`. No other link is ever changed.
- Migrations change the schema only. A second run over unchanged data writes nothing.
- Unit tests: `.venv/Scripts/pytest <file>`. DB tests: `docker compose run --rm test pytest <file>`, after `docker ps` shows no `db-test` of another session. Never run the full suite locally.
- No full build and no write to the local `catalogue` database without the owner's OK. Before a build, `df -h /c` must show at least 12 GB free.

## Review Focus

- "Strauß" and "Strauss" must share their evidence: `test_spellings_share_one_string` (Task 1).
- A credit without a role category must count as performing and not crash: `test_missing_category_is_performing` (Task 1).
- A name of punctuation only ("?") must stay open: `test_empty_string_is_not_decided` (Task 1).
- A link whose evidence is gone must be removed, and its category must become `author` again: `test_link_is_cleared_when_the_evidence_is_gone` (Task 3).
- A mention without a recording must still be linked: `test_mention_without_recording_is_linked` (Task 3).

---

### Task 1: The rule

**Files:**
- Create: `catalogue/dominant_name_links.py`
- Test: `tests/unit/catalogue/test_dominant_name_rule.py`

**Interfaces:**
- Consumes: `name_key`, `_kind`, `compatible`, `_Index` from `catalogue.name_linking`; `AUTHORING` from `catalogue.roles`.
- Produces:
  - `METHOD = "dominant_name"`, `MIN_CREDITS = 3`, `SHARE = 0.95`, `RIVAL_SHARE = 0.01`
  - `class Candidate(NamedTuple)`: `name: str`, `birth: str | None`, `identified: bool`, `kind: str`
  - `name_string(name: str) -> str`
  - `role_kind(category: str | None) -> str | None`: `"authoring"`, `"performing"`, or `None` for `ensemble`
  - `dominant(name: str, counts: Mapping[int, int], people: Mapping[int, Candidate]) -> int | None`: spec rules 3 to 6. `counts` holds the authority credits per person for this string and role kind.
  - `contradicted(name: str, person_id: int, on_side: Collection[int], index: _Index) -> bool`: spec rule 7 for one kind of evidence

- [ ] **Step 1: Write the failing tests**

```python
P = {
    1: Candidate("Strauss, Johann", "1825-10-15", True, "person"),
    2: Candidate("Strauss, Johann", "1804-03-14", True, "person"),
    3: Candidate("Weber, Marek", "1888-10-25", True, "person"),
    4: Candidate("Orchestra Marek Weber", None, False, "ensemble"),
    5: Candidate("Schubert, Franz", "1797-01-31", True, "person"),
    6: Candidate("Schubert", None, False, "person"),
    7: Candidate("Huber, Werner", None, False, "person"),
    8: Candidate("Unknown", None, False, "placeholder"),
    9: Candidate("Strauss", "1825-10-15", True, "person"),      # duplicate of 1, shorter form
}

def test_spellings_share_one_string():
    assert name_string("Strauß, Johann") == name_string("Johann Strauss") == "johann strauss"
    assert name_string("M. Weber (7)") == "m weber"

def test_missing_category_is_performing():
    assert role_kind(None) == role_kind("other") == role_kind("vocal") == "performing"
    assert role_kind("author") == role_kind("arranger") == "authoring"
    assert role_kind("ensemble") is None

def test_empty_string_is_not_decided():
    assert name_string("?") == "" and dominant("?", {3: 50}, P) is None

def test_share_and_minimum():
    assert dominant("Marek Weber", {3: 95, 4: 5}, P) == 3
    assert dominant("Marek Weber", {3: 94, 4: 6}, P) is None
    assert dominant("Marek Weber", {3: 3}, P) == 3
    assert dominant("Marek Weber", {3: 2}, P) is None

def test_bare_entries_do_not_count_for_a_surname_alone():
    assert dominant("Schubert", {5: 10, 6: 90}, P) == 5
    assert dominant("Schubert", {5: 2, 6: 90}, P) is None      # only 2 credits remain
    assert dominant("Franz Schubert", {5: 10, 6: 90}, P) is None

def test_weak_names_need_an_identified_person():
    assert dominant("Werner Huber", {7: 20}, P) == 7
    for name in ("Huber", "W. Huber", "Wern. Huber"):
        assert dominant(name, {7: 20}, P) is None

def test_only_kind_person_is_linked():
    assert dominant("Orchestra Marek Weber", {4: 20}, P) is None
    assert dominant("Unknown Artist", {8: 20}, P) is None

def test_namesake_guard():
    assert dominant("Johann Strauss", {1: 96, 2: 4}, P) is None
    assert dominant("Johann Strauss", {1: 990, 2: 10}, P) is None     # exactly 1 %
    assert dominant("Johann Strauss", {1: 991, 2: 9}, P) == 1
    assert dominant("Johann Strauss", {1: 97, 9: 3}, P) == 1          # same birth date: no rival
```

For `contradicted`, copy the helper `_index` from `tests/unit/catalogue/test_work_composer_rule.py` and test: Johann against Josef Strauss for "Strauss" is contradicted; it is not when Johann himself is in `on_side`; Ravel in `on_side` does not contradict "Strauss"; an empty `on_side` does not contradict.

- [ ] **Step 2:** Run `.venv/Scripts/pytest tests/unit/catalogue/test_dominant_name_rule.py`. Expected: import error.
- [ ] **Step 3: Implement the functions.**
  - `name_string`: drop a trailing `(\d+)`; with exactly one comma turn "Surname, Given" round; then NFKD, drop combining marks, casefold, every run of `[^\w]` becomes one space, strip. This is `pn` in the rule lab's `common.py`, on which the counts are based.
  - "Surname alone" is `name_key(name).given == ()`; a weak given name is one whose first word is not `"full"` by `_kind`.
  - A bare entry is not identified and has `name_key(person.name).given == ()`.
  - A rival is another identified person in `counts` with a different `birth` (a missing date is different) and either the same `name_string` or a name that is not `compatible` by `name_key`.
  - `contradicted` is true when `person_id` is not in `on_side` and some person there has the credit's surname in `index.by_surname` and `_Group.fits(key)` is not `None`.
  - The module docstring states the rule, names the spec, and says that the links are evidence for nothing.
- [ ] **Step 4:** Run the tests again. Expected: all pass.
- [ ] **Step 5:** Commit `Add the dominant name rule`.

### Task 2: The link method and who ignores it

**Files:**
- Create: `catalogue/db/migrations/036_dominant_name_link_method.sql`, `catalogue/db/migrations/037_validate_dominant_name_link_method.sql`
- Modify: `catalogue/name_linking.py` (`_AUTHORED`, module docstring), `catalogue/disc_candidates.py` (`_PERSON_SQL`), `catalogue/works/sides.py`
- Test: `tests/integration/catalogue/test_migrations.py`, `test_disc_candidates_job.py`, `test_recording_evidence_db.py`, `works/test_work_inputs.py`

**Interfaces:**
- Consumes: `METHOD` from Task 1.
- Produces: `mention_person.link_method` accepts `'dominant_name'`; `_AUTHORED` turns its `composer`/`lyricist` back into `author`.

- [ ] **Step 1: Write the failing tests**, each modelled on the existing `work_composer` test in the same file:
  - `test_dominant_name_is_an_allowed_link_method`: the insert works, `'bogus'` raises `CheckViolation`, and the constraint is validated.
  - `test_dominant_name_links_are_no_shared_person`: `sides[a]["persons"] == set()`.
  - `test_dominant_name_person_is_not_evidence`: `e.performer is False` when one of the two links is `dominant_name`.
  - `test_work_composer_links_do_not_feed_the_work_links`: parametrize over `("work_composer", "dominant_name")`.
- [ ] **Step 2:** Run the four files in Docker. Expected: the new tests fail with `CheckViolation`.
- [ ] **Step 3: Implement.**
  - Migrations as 034 and 035, with `'dominant_name'` added to the list.
  - `sides.py`: replace the single method by `NOT_FED = ("work_composer", "dominant_name")` in both functions and in `_BEFORE_WORK_COMPOSER`. Take care of null: an unlinked credit must stay in the result (`link_method is null or link_method <> all(...)`).
  - `disc_candidates.py`: the same null-safe exclusion.
  - Import `METHOD` where that creates no import cycle; otherwise write the literal, as `disc_candidates.py` does today.
  - Docstring of `name_linking.py`: V1 and V2 hold inside `link_by_name`; B3c adds to them (owner, 2026-12-26, #364). Do not add the method to `NAME_METHODS`: `link_by_name` would clear the links.
- [ ] **Step 4:** Run the four files and `test_name_linking.py`. Expected: all pass.
- [ ] **Step 5:** Commit `Allow the link method dominant_name and keep it out of evidence`.

### Task 3: The pass

**Files:**
- Modify: `catalogue/dominant_name_links.py`
- Test: `tests/integration/catalogue/test_dominant_name_links.py`

**Interfaces:**
- Consumes: Task 1; `_AUTHORED`, `_OWN_RECORDING`, `CONTEXT_STATUSES`, `_present`, `_load_index`, `_author_category` from `catalogue.name_linking`; `_work_links` from `catalogue.work_composer_links`.
- Produces: `link_by_dominance(conn, mention_ids: set[int] | None = None, commit: bool = True, write: bool = True) -> dict[str, int | float]` with the keys `dominant_name`, `changed`, `cleared`, `contradicted`, `credits`, `index_s`, `decide_s`. The decisions stay in the temp table `_dn_link (mention_id, position, person_id, role_category)` until the transaction ends.

- [ ] **Step 1: Write the failing tests** with `World`. A helper `_known(world, name, credit, category, n=3, **ids)` creates a person and `n` authority credits with `world.elsewhere`.
  - `test_dominant_person_is_linked_despite_a_stray_entry`: Irving Berlin with 60 credits "Irving Berlin" and "I. Berlin" with 1 credit "I. Berlin". The DNB credit "Irving Berlin" (author) becomes `(berlin, "dominant_name", "composer")`.
  - `test_discogs_credits_are_linked_too`: the same on a mention with source `discogs`.
  - `test_role_kinds_are_separate`: evidence only as `composer`; a `vocal` credit of the same name stays open.
  - `test_other_links_hints_and_ensembles_are_untouched`: credits with `unique_name`, with `authority`, with hints, and with category `ensemble` stay as they are.
  - `test_name_links_are_no_evidence`: 10 `unique_name` links and no authority link give no link.
  - `test_composer_of_the_work_contradicts`: Johann Strauss has 3 authority credits "Joh. Strauss". Josef Strauss has 1 authority credit "Johann Strauss"; only this full variant makes him fit "Joh.". The side's work is by Josef. The credit "Joh. Strauss" stays open and `contradicted == 1`. Without the work link it is linked to Johann.
  - `test_person_on_the_recording_contradicts`: the same with Josef linked by authority on the same own recording.
  - `test_mention_without_recording_is_linked`
  - `test_link_is_cleared_when_the_evidence_is_gone`: `cleared == 1`, and the credit is `(None, None, "author")`.
  - `test_second_run_writes_nothing`, `test_scope_limits_the_pass`, `test_without_commit_the_caller_can_roll_back`: as in `test_work_composer_links.py`.
- [ ] **Step 2:** Run the file in Docker. Expected: import error.
- [ ] **Step 3: Implement**, following `link_by_work`:
  - Load the evidence once: `select name_as_credited, role_category, person_id, count(*) from mention_person where link_method = 'authority' group by 1, 2, 3`, summed in Python per `(role_kind, name_string)`. Load the people from `person` (`birth_text` is `birth`).
  - Decide each distinct `(name, role kind)` once and cache the result; only rule 7 depends on the side.
  - Order the credits by own recording, chunks of 20,000. Per chunk, fetch `_work_links` and `_present` only for the mentions with a decision. Drop persons whose only category on the recording is `ensemble`.
  - Call `contradicted` separately for the work composers and for the persons on the recording.
  - `author` becomes `_author_category(person_id, index)`; other categories stay.
  - Log with `Progress("B3c dominant names: credits decided", total, logger=log)`.
- [ ] **Step 4:** Run the file and `test_work_composer_links.py`. Expected: all pass.
- [ ] **Step 5:** Commit `Link open credits to the dominant person of their name`.

### Task 4: Build step B3c

**Files:**
- Create: `rebuild/stage_b_dominant_names.py`
- Modify: `rebuild/build.py` (`STEPS`, `steps`), the stage list of `build_through` in `tests/rebuild_helpers.py`, `docs/pipeline.md`, `docs/operations.md` (part 3 now also runs B3c)
- Test: `tests/rebuild/test_stage_b_dominant_names.py`, `tests/rebuild/test_build.py`

**Interfaces:**
- Consumes: `link_by_dominance` from Task 3.
- Produces: `run_dominant_names(conn) -> dict[str, int]` with `links`, `changed`, `cleared`, called with `commit=False`.

- [ ] **Step 1: Write the failing tests.** In `test_build.py`, replace the B3b test by `assert STEPS[STEPS.index("B3"):STEPS.index("B4") + 1] == ("B3", "B3b", "B3c", "B4")`. The stage test follows `test_stage_b_work_persons.py`: build through `b3b`, insert a person with 3 authority credits and one open credit, run twice; the first run links at least 1 credit, the second has `changed == 0` and `cleared == 0`.
- [ ] **Step 2:** Run both files in Docker. Expected: they fail on the missing step.
- [ ] **Step 3: Implement the step and update the two docs.** In `pipeline.md`, add a row for `B3c` after `B3b`; Task 6 fills in the measured runtime.
- [ ] **Step 4:** Run both files and `tests/integration/catalogue/test_pipeline.py`. Expected: all pass. A changed count in a reference is accepted only if a new `dominant_name` link explains it.
- [ ] **Step 5:** Commit `Run the dominant name links as build step B3c`.

### Task 5: Dry run, agreement and review sample

**Files:**
- Modify: `catalogue/dominant_name_links.py`, `tests/unit/test_imports.py` (add the module)
- Test: `tests/integration/catalogue/test_dominant_name_links.py`

**Interfaces:**
- Produces: `python -m catalogue.dominant_name_links --dry-run [--sample N] [--seed 364] [--agreement] [--review FILE] [--check-sample FILE]`. It always rolls back. Without `--dry-run` it returns 2 and points to B3c.
- Groups for both reports: `surname` (`name_key(name).given == ()`), `not linkable` (`not linkable(name)`, checked first), `full` (the rest).

- [ ] **Step 1: Write the failing tests.**
  - The dry run prints the counts and leaves the credit open; without `--dry-run` the result is 2 with "B3c" in stderr.
  - `--agreement`: one `recording_context` link that agrees and one `work_composer` link that does not give the lines `full n 1 agree 100.0 %` and `surname n 1 agree 0.0 %`.
  - `--review FILE` writes a UTF-8 CSV with at most 100 rows and the columns `source, external_id, mention_id, title, name, category, group, person_id, person_name, birth, gnd, wikidata, credits, share`; the same seed gives the same rows.
- [ ] **Step 2:** Run the file. Expected: the new tests fail.
- [ ] **Step 3: Implement.**
  - `--agreement` applies `dominant` without rule 7 to the credits linked by `recording_context` or `work_composer`. The same person or the same `name_string` of the person's name counts as agreement.
  - `--review` picks at random from all of `_dn_link`, ordered by an md5 of mention, position and seed.
  - `--check-sample` works as in `work_composer_links.py`. Give its `_Overlaid` the temp table and the method as parameters and reuse it.
- [ ] **Step 4:** Run the file, `test_work_composer_links.py` and `tests/unit/test_imports.py`. Expected: all pass.
- [ ] **Step 5:** Commit `Add a dry run with agreement and review sample for dominant names`.

### Task 6: Measure on build 21, review, PR

No code, unless a result asks for a fix. The dry run reads the local `catalogue` database and rolls back.

- [ ] **Step 1:** Check `pg_stat_activity` for long-running queries; ask the owner if there are any.
- [ ] **Step 2:** Run `docker compose exec -T catalogue python -m catalogue.dominant_name_links --dry-run --sample 10000`. Extrapolate: `index_s` plus `decide_s` times (all credits / credits in the sample). If the result is above 6 minutes, stop and tell the owner.
- [ ] **Step 3:** Run it on all credits with `--agreement --review dominant-review.csv` and, separately, with `--check-sample tests/fixtures/catalogue/dnb_credit_sample.jsonl`. Move the CSV to the rule lab folder `issue-364`; it is not committed. Expected: about 163,000 links, agreement of at least 97 % for `full` and `surname`, and no new wrong credit in the sample. If the number of links differs by more than 5 %, find the reason first.
- [ ] **Step 4:** Query the decisions for the five names of the spec: Irving Berlin, Adalbert Lutter, Marek Weber and Franz Völker are linked; "Johann Strauss" and "Johann Strauß" have no `dominant_name` link.
- [ ] **Step 5:** A fresh agent reviews the 100 rows against the raw records (`source_record.payload`) and gives right, wrong or unclear with a reason. At most 3 may be wrong; report per group. More than 3: stop and ask the owner.
- [ ] **Step 6:** Put the measured runtime into `docs/pipeline.md`. Post links, agreement, review result and runtime in #364.
- [ ] **Step 7:** Fresh reviewer for the branch (`superpowers:requesting-code-review`), then push and open the PR with `Refs #364`. Merge after green CI and the owner's OK.

### Task 7: After the merge, only with the owner's OK

- [ ] **Step 1:** Local full build, about 3 hours. It can be the same build that #109 waits for. Because both changes then arrive together, compare the persons with the dry run from Task 6.
- [ ] **Step 2:** Post in #364: DNB link rate before and after (51.2 % before, about 66.5 % expected), the #261 rates before and after with "person wrong" at most 5 %, and the runtime of B3c (at most 6 minutes).
- [ ] **Step 3:** Close #364 when every "Done when" point of the spec is met.
