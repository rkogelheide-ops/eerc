# Ensemble name linking (#266) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Link ensemble credits without authority hints to the one existing ensemble entry their name identifies, as person credits are linked by name.

**Architecture:** A new pure module `catalogue/ensemble_names.py` holds the ensemble name keys, the entry index and the decision. `catalogue/name_linking.link_by_name` feeds it the ensemble credits and the ensemble entries it already reads, and writes the links with the existing machinery (changed rows only, links cleared when they stop holding). Stage B2 sets the kinds before the name links, and merge evidence ignores ensemble name links.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL, pytest.

**Spec:** `docs/superpowers/specs/2026-12-25-ensemble-linking-266.md` (read sections "Name keys", "Design (approach 2)", "Decided").

## Global Constraints

- Work only in the worktree `C:\Users\Ralph\Projekte\mein-projekt-266`, branch `docs/ensemble-linking-266`. Never touch `C:\Users\Ralph\Projekte\mein-projekt`.
- Every commit names the issue: a line `Refs #266`, and ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Unit tests:** each task runs only the DB-free unit test file it changes. The worktree has no `.venv`: from the worktree root run `C:/Users/Ralph/Projekte/mein-projekt/.venv/Scripts/pytest tests/unit/...` (`pytest.ini` puts the worktree on the import path).
- **DB tests:** only in Task 7, only the five named files, once, serially: `docker compose -p eerc-266 run --rm test pytest <files>`. First check `docker ps` for another session's `db-test` container and wait or ask if one is running.
- **Never run the full suite locally.** CI runs it on the pull request.
- No full run of `link_by_name` or a build on the local `catalogue` database without the owner's OK. C: has about 11 GB free: no local build at all.
- The only DB access outside Docker tests is the read-only report of Task 6, after checking `pg_stat_activity`.
- Link methods: `unique_name`, `recording_context` (existing), `ensemble_members` (new, for "members of" credits). No other new value.
- "Orchester X" never links to the person X. Ensemble credits link only to rows of kind `ensemble`; person credits never link to an ensemble.
- Credited names of an entry count only if they occur on two or more authority-linked credits; the entry's own name always counts.

## Review Focus

- A real name that starts like a leftover: "D'Oyly Carte Opera Company" and "L'Orchestre de la Suisse Romande" must still match their entries (the "d'"/"l'" strip runs on both sides). Test in Task 1.
- A generic name with a place: "Orchester, Berlin" has a k2 of only generic words and must not link, even if an entry "Orchester Berlin" exists. Test in Task 1.
- A credit linked by authority to an ensemble must never be touched: only credits without hints are in scope. Test in Task 7 (`test_ensemble_authority_link_untouched`).
- A second run over an unchanged catalogue writes nothing, also for ensemble links. Test in Task 3.
- A person credit with an ensemble-shaped name in another category ("Paul Weston And His Orchestra" as `performer`) stays out. Test in Task 3.

---

### Task 1: Ensemble name keys

**Files:**
- Create: `catalogue/ensemble_names.py`
- Test: `tests/unit/catalogue/test_ensemble_names.py`

**Interfaces:**
- Produces: `keys(name: str) -> tuple[str, str, str]` (k0, k1, k2; an empty string where a key has no words), `is_generic(name: str) -> bool`, `members_rest(name: str) -> str | None`, constants `ENSEMBLE_WORDS: dict[str, str]` (word to canonical form) and `GENERIC_WORDS: frozenset[str]`.

The rules are those of the spec section "Name keys": casefold, NFKD accents stripped, "ß" to "ss"; a leading "d'" / "l'" / "d’" / "l’" dropped; k1 drops the connector words `the das die der den dem le la les l d il lo gli i a de des du di del della dell of von vom and und et e y his her sein seine seinem seiner son sa ses mit with s` and a possessive "'s", maps the ensemble words (orchestra, orchestre, orchester, orchesters, orkester, orkest, orquesta, orch → `orch`; kapelle; quartett, quartet, quatuor, quartetto → `quartet`; chor, chorus, choir, choeur, coro → `chor`; band; trio; ensemble), splits a compound that ends in one of them when at least 3 letters precede it ("tanzorchester" → `tanz orch`), and sorts the distinct words. k2 is k1 of the name without "<...>" and without a trailing ", <2 to 25 characters>". `is_generic` is true when k1 has no word outside `GENERIC_WORDS` (the ensemble forms plus symphony, symphonie, sinfonie, philharmonic, philharmonisches, grosses, great, grand, kleines, tanz, dance, salon, streich, string, kammer, chamber, blas, brass, militar, military, jazz, opera, oper, studio, rundfunk, radio, concert, konzert, unterhaltungs, harmonie, mixed, gemischter, male, manner, damen, frauen, kinder, instrumental, vocal, original, theater, teatro, begleit; the full list is the `GENERIC` set of the counting script, copy it as is). `members_rest` returns the rest after "Mitglieder des/der", "Mitgl. des/der", "Members of (the)", "Membri del/della/dell'", else None.

- [ ] **Step 1: Write the failing tests**

```python
from catalogue.ensemble_names import is_generic, keys, members_rest

def test_exact_key_ignores_case_accents_and_punctuation():
    assert keys("Orchester Arpád Varosz")[0] == keys("ORCHESTER ARPAD VAROSZ.")[0] == "orchester arpad varosz"

def test_normalised_key_ignores_order_connectors_and_possessive():
    assert keys("Orchester Michailow")[1] == keys("Michailow-Orchester")[1]
    assert keys("Grand Orchestre Philharmonique of Paris")[1] == keys("Grand Orchestre Philharmonique de Paris")[1]
    assert keys("Harry Jackson's Tanz-Orchester")[1] == keys("Harry Jackson Tanzorchester")[1] != ""
    assert keys("Eugen Jahn und sein Orchester")[1] == keys("Eugen Jahn Orchester")[1]

def test_leading_d_and_l_dropped_on_both_sides():
    assert keys("d'orchestre Géza Komor")[1] == keys("Orchestre Géza Komor")[1]
    assert keys("L'Orchestre de la Suisse Romande")[0] == keys("Orchestre de la Suisse Romande")[0]
    assert keys("D'Oyly Carte Opera Company")[0] == keys("d'Oyly Carte Opera Company")[0] != ""

def test_place_key_drops_trailing_place():
    assert keys("Nebe-Quartett, Berlin")[2] == keys("Nebe-Quartett")[2]
    assert keys("Basilica-Chor <Berlin>")[2] == keys("Basilica-Chor")[2]

def test_generic_names():
    assert is_generic("Orchester") and is_generic("Symphony Orchestra") and is_generic("Tanz-Orchester")
    assert not is_generic("Odeon-Orchester") and not is_generic("Kapelle Eugen Jahn")

def test_members_rest():
    assert members_rest("Mitglieder des Orchesters der Staatsoper, Berlin") == "Orchesters der Staatsoper, Berlin"
    assert members_rest("Mitgl. der Kapelle der Staatsoper Berlin") == "Kapelle der Staatsoper Berlin"
    assert members_rest("Members of the London Symphony Orchestra") == "London Symphony Orchestra"
    assert members_rest("Kapelle Eugen Jahn") is None
```

- [ ] **Step 2: Run** `C:/Users/Ralph/Projekte/mein-projekt/.venv/Scripts/pytest tests/unit/catalogue/test_ensemble_names.py` — expected FAIL (module missing).
- [ ] **Step 3: Implement** the functions above in `catalogue/ensemble_names.py` with a module docstring that cites #266 and the spec. No import of `catalogue.name_linking` (it will import this module).
- [ ] **Step 4: Run** the same command — expected PASS.
- [ ] **Step 5: Commit** `Add ensemble name keys` (Refs #266).

### Task 2: Ensemble index and decision

**Files:**
- Modify: `catalogue/ensemble_names.py`
- Test: `tests/unit/catalogue/test_ensemble_names.py`

**Interfaces:**
- Consumes: `keys`, `is_generic`, `members_rest` (Task 1).
- Produces: `class EnsembleIndex` (three dicts key → frozenset of entry IDs, one per key level); `build_index(names: Iterable[tuple[int, str]]) -> EnsembleIndex` (pairs of entry ID and a name or credited name; generic names are skipped); `candidates(name: str, index: EnsembleIndex) -> frozenset[int]` (the entries of the first key level that finds any; empty for a generic name, where generic means `is_generic` on k1 or a k2 of only generic words); `decide(name: str, present: Collection[int], index: EnsembleIndex) -> tuple[int, str] | None`.

`decide`: with `members_rest(name)` not None, decide on the rest and return the method `ensemble_members`; else one candidate → `(id, "unique_name")`; several → the one in `present` → `(id, "recording_context")`, else None.

- [ ] **Step 1: Write the failing tests**

```python
from catalogue.ensemble_names import build_index, candidates, decide

INDEX = build_index([(1, "Kapelle Eugen Jahn"), (2, "Eugen Jahn Mit Seinem Orchester"), (2, "Kapelle Eugen Jahn"),
                     (3, "Michailow-Orchester"), (4, "Orchester Berlin"), (5, "Orchester der Staatsoper Berlin")])

def test_one_entry_links_by_unique_name():
    assert decide("Orchester Michailow", [], INDEX) == (3, "unique_name")

def test_two_entries_stay_unlinked_unless_one_is_on_the_recording():
    assert candidates("Kapelle Eugen Jahn", INDEX) == {1, 2}
    assert decide("Kapelle Eugen Jahn", [], INDEX) is None
    assert decide("Kapelle Eugen Jahn", [2, 9], INDEX) == (2, "recording_context")
    assert decide("Kapelle Eugen Jahn", [1, 2], INDEX) is None

def test_generic_names_never_link():
    assert decide("Orchester, Berlin", [], INDEX) is None
    assert decide("Orchester", [4], INDEX) is None

def test_members_credit_links_to_the_ensemble():
    assert decide("Mitglieder des Orchesters der Staatsoper Berlin", [], INDEX) == (5, "ensemble_members")

def test_exact_key_wins_over_normalised():
    index = build_index([(1, "Orchester Hans Bund"), (2, "Hans Bund Orchester")])
    assert decide("Orchester Hans Bund", [], index) == (1, "unique_name")
```

- [ ] **Step 2: Run** `C:/Users/Ralph/Projekte/mein-projekt/.venv/Scripts/pytest tests/unit/catalogue/test_ensemble_names.py` — expected FAIL on the new tests.
- [ ] **Step 3: Implement** `EnsembleIndex`, `build_index`, `candidates`, `decide`.
- [ ] **Step 4: Run** the same command — expected PASS.
- [ ] **Step 5: Commit** `Decide ensemble credits by name` (Refs #266).

### Task 3: Ensemble path in link_by_name

**Files:**
- Modify: `catalogue/name_linking.py` (`NAME_METHODS`, `_AUTHORED`, `_Index`, `_load_index`, `_decide`, the `_nl_credit` query, module docstring)
- Test: `tests/integration/catalogue/test_name_linking.py` (DB, runs in Task 7 only)

**Interfaces:**
- Consumes: `build_index`, `decide` (Task 2); the migration of Task 4 (its DB tests run only in Task 7, after Task 4 is in).
- Produces: `NAME_METHODS = ("recording_context", "unique_name", "ensemble_members")`; `_Index.ensembles: EnsembleIndex`.

Changes:
- `_load_index` also selects `kind` from `person`; rows of kind `ensemble` go into a list of `(id, name)`, and their authority credited names with `n >= 2` are added from the credited-names query it already runs (that query today keeps only non-pseudo persons: keep the rows of ensemble entries too). Build `index.ensembles` with `build_index`. No new query.
- The `_nl_credit` query no longer leaves out the category `ensemble` (drop `and {_AUTHORED} is distinct from 'ensemble'`).
- `_decide`: when `row["category"] == "ensemble"`, return `decide(row["name"], present if row["own_ok"] else (), index.ensembles)` as `(person_id, method, "ensemble")`; other categories as today (they still need `linkable`, so ensemble-shaped names in other categories stay out).
- `_AUTHORED` lists `ensemble_members` with the other name methods.
- `_present` already returns every authority-linked person on the recording; pass its keys as `present`.

- [ ] **Step 1: Write the failing DB tests** (not run until Task 7):
  - `test_ensemble_credit_links_to_the_one_entry`: an entry "Kapelle Eugen Jahn" (Discogs ID, kind set to `ensemble` with `update person set kind = 'ensemble'`), a DNB credit "Kapelle Eugen Jahn" in category `ensemble` → `world.link(credit) == (entry, "unique_name", "ensemble")`.
  - `test_ensemble_credit_with_two_entries_stays_unlinked` and, with one of them linked by authority on a Discogs mention of the same recording, `..._linked_by_the_recording` → method `recording_context`.
  - `test_ensemble_link_cleared_when_a_second_entry_appears`: run, add a second entry of the same name, run again → unlinked.
  - `test_members_credit_links_with_its_own_method` → `ensemble_members`.
  - `test_ensemble_credit_never_links_to_a_person`: only a person "Michailow" (kind `person`), credit "Orchester Michailow" → unlinked.
  - `test_person_credit_with_ensemble_name_stays_out`: entry "Paul Weston And His Orchestra" of kind `ensemble`, credit of that name in category `performer` → unlinked.
  - `test_ensemble_authority_link_untouched`: a Discogs credit linked by authority to the entry keeps link method `authority`.
  - `test_second_run_writes_nothing_with_ensembles`: second `link_by_name` returns `changed == 0` and `cleared == 0`.
- [ ] **Step 2: Implement** the changes listed above and update the module docstring (rule 3: ensemble credits, spec link).
- [ ] **Step 3: Run** `C:/Users/Ralph/Projekte/mein-projekt/.venv/Scripts/pytest tests/unit/catalogue/test_name_keys.py` (DB-free, guards the person keys) — expected PASS.
- [ ] **Step 4: Commit** `Link ensemble credits by name` (Refs #266).

### Task 4: Migration for the method value

**Files:**
- Create: `catalogue/db/migrations/033_ensemble_members_link_method.sql`, `catalogue/db/migrations/034_validate_ensemble_members_link_method.sql`
- Test: `tests/integration/catalogue/test_migrations.py` (DB, Task 7)

033 drops and re-adds `mention_person_link_method_check` with `('authority', 'recording_context', 'unique_name', 'work_composer', 'ensemble_members') not valid`; 034 validates it. Header comments as in 031/032 (schema only, #266). No update of rows.

- [ ] **Step 1: Write the failing DB test** `test_migration_033_allows_ensemble_members`: inserting a `mention_person` row with `link_method = 'ensemble_members'` succeeds, `'other'` raises `CheckViolation`.
- [ ] **Step 2: Write** the two migration files.
- [ ] **Step 3: Commit** `Allow the credit link method ensemble_members` (Refs #266).

### Task 5: Ensemble name links are no merge evidence

**Files:**
- Modify: `catalogue/recording_evidence.py` (the `kp` part of the evidence query, near line 137), `catalogue/disc_candidates.py` (the person query, near line 163)
- Test: `tests/integration/catalogue/test_recording_evidence_db.py`, `tests/integration/catalogue/test_disc_candidates_job.py` (DB, Task 7)

Drop this task if the owner decides that ensemble name links count as evidence (spec, "Open decision").

Both queries add `and not (mp.role_category = 'ensemble' and mp.link_method is distinct from 'authority')`, with a comment citing #266.

- [ ] **Step 1: Write the failing DB tests**: two recordings sharing only an ensemble linked by `unique_name` get no shared-person evidence (`test_ensemble_name_link_is_no_evidence`); the same with `authority` still is evidence. The same pair of tests for disc candidates.
- [ ] **Step 2: Implement** the two conditions.
- [ ] **Step 3: Run** `C:/Users/Ralph/Projekte/mein-projekt/.venv/Scripts/pytest tests/unit/catalogue/test_disc_candidates.py` — expected PASS.
- [ ] **Step 4: Commit** `Keep ensemble name links out of merge evidence` (Refs #266).

### Task 6: Kinds before name links, read-only report and runtime measure

**Files:**
- Modify: `rebuild/stage_b_persons.py` (`run_persons`), `catalogue/ensemble_names.py` (report and `main`), `docs/pipeline.md` (B2 line: kinds before and after the name links)
- Test: `tests/rebuild/test_stage_b_persons.py` (DB, Task 7), `tests/unit/catalogue/test_ensemble_names.py`

**Interfaces:**
- Consumes: `_load_index` from Task 3, `candidates`, `decide`.
- Produces: `summarise(rows: Iterable[dict], index: EnsembleIndex, present: Mapping[int, Collection[int]]) -> Counter` (keys `(source, outcome)` with outcome `unique_name`, `recording_context`, `ensemble_members`, `ambiguous`, `none`); `ambiguous_links(rows: Iterable[dict], index: EnsembleIndex) -> list[dict]` (linked ensemble credits with method `unique_name` or `ensemble_members` whose `candidates` has more than one entry); CLI `python -m catalogue.ensemble_names report OUT_DIR [--percent 10]`.

- `run_persons` runs `_timed("kinds", lambda: set_kinds(conn, store=store))` once before `_timed("name links", ...)` as well as after it, and keeps the counts of the second run.
- The report is read-only: `set statement_timeout = '300s'`; ensemble credits from `mention_person tablesample system (percent) repeatable (266)`, the index from `_load_index`, the context from `_present`; writes `counts.csv` and `ambiguous_links.csv`, prints the seconds for the index, for the decisions, and the extrapolation to all ensemble credits.

- [ ] **Step 1: Write the failing unit tests** `test_summarise_counts_by_source_and_outcome` (rows with source and name against the index of Task 2, e.g. a DNB "Kapelle Eugen Jahn" without context counts as `("dnb", "ambiguous")`) and `test_ambiguous_links_finds_a_unique_name_link_with_two_entries`.
- [ ] **Step 2: Run** `C:/Users/Ralph/Projekte/mein-projekt/.venv/Scripts/pytest tests/unit/catalogue/test_ensemble_names.py` — expected FAIL.
- [ ] **Step 3: Implement** `summarise`, `ambiguous_links`, the report and `main`; change `run_persons`; write the DB test `test_fresh_build_links_an_ensemble_credit` (a fresh B2 on a world with a Discogs ensemble entry and a DNB credit of its name links it: proves the kinds run first).
- [ ] **Step 4: Run** the unit test command again — expected PASS.
- [ ] **Step 5: Runtime measure on a sample (read-only).** Check `docker exec eerc-db-1 psql ... -c "select pid, now()-query_start, left(query,60) from pg_stat_activity where state <> 'idle'"`; stop and ask the owner if a long query runs. Then, from the worktree root with `CATALOGUE_DATABASE_URL` set to the local `catalogue` database (README) and the queries reading schema `live` as the website does: `C:/Users/Ralph/Projekte/mein-projekt/.venv/Scripts/python -m catalogue.ensemble_names report C:/Users/Ralph/AppData/Local/Temp/ens266 --percent 4` (about 10,000 ensemble credits). Expected from the spec: about 50 % of the unlinked credits linked, about 21 % ambiguous, `ambiguous_links.csv` empty for name links (they do not exist yet locally), decisions well under a minute. Post the numbers and the extrapolated runtime on #266.
- [ ] **Step 6: Commit** `Set kinds before the name links and add the ensemble report` (Refs #266).

### Task 7: DB tests once, review, pull request

- [ ] **Step 1:** `docker ps` — if another session's `db-test` runs, wait or ask.
- [ ] **Step 2:** Run once, serially:
  `docker compose -p eerc-266 run --rm test pytest tests/integration/catalogue/test_name_linking.py tests/integration/catalogue/test_migrations.py tests/rebuild/test_stage_b_persons.py tests/integration/catalogue/test_recording_evidence_db.py tests/integration/catalogue/test_disc_candidates_job.py`
  Expected: all pass. Fix failures by re-running only the failing file.
- [ ] **Step 3:** Fresh reviewer agent (`superpowers:requesting-code-review`) on the branch; review fixes run only the test files they touch.
- [ ] **Step 4:** With the owner's OK: push, open the PR (`Refs #266`, not `Closes`: the staging measures are still open), wait for green CI (the full suite).
- [ ] **Step 5:** After merge and with the owner's OK for the staging build: post on #266 the ensemble credits gaining a link by source and method, the `ambiguous_links` count (must be 0), the eight cases, the "B2 name links" and "B2 kinds" times, and the new person-missed rate of #261. Close #266 when all "Done when" points are met.
