# Surname-only credits linked through the linked work (#299) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In the rebuild, link a surname-only library credit in an authoring role to the composer of the work linked to the same side (rule W), marked `link_method = 'work_composer'`.

**Architecture:** A new module `catalogue/work_composer_links.py` holds a pure decision
(`decide`) and one set-based pass (`link_by_work`). The pass reuses the person index and the
name keys of `catalogue/name_linking.py` and writes only rows whose link changes. A new
rebuild step `B3b` runs the pass after B3. An add-only migration widens the `link_method`
check constraint. The incremental works build ignores these links, so a work link never
feeds on a person link it produced itself.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL, pytest (in Docker).

**Spec:** `docs/superpowers/specs/2026-12-25-surname-linking-299.md` (approved by the owner 2026-12-25).

## Global Constraints

- Language: code, comments, commit messages and docs in English. Every commit has a line `Refs #299`; the PR description says `Closes #299` only when every "Done when" point is met (see Task 8).
- Allowed work-link methods: `composer_exact`, `parent_part`, `composer_variant`, `composer_person`, `composer_fuzzy`. Never `title_only`, `parent_only`, `local`, `recording_composer`, `recording_majority` or `composer_prefix`. Only `status <> 'rejected'` links count.
- Decision 2: for a **shared surname**, a work link found only by `composer_fuzzy` does not count. A shared surname is one where at least two persons have that surname in the person index, have a GND or Wikidata ID and have an authoring category (`index.has_id` and `index.categories[p] & AUTHORING`).
- Surname-only means `linkable(name)` and `name_key(name).given == ()` (from `catalogue/name_linking.py`).
- Scope: credits on mentions of a `holding` source, with `cardinality(authority_hints) = 0`, with `person_id is null or link_method = 'work_composer'`, and with a derived category (`_AUTHORED`) in `AUTHORING` (`author`, `composer`, `lyricist`, `arranger`). Credits linked by `authority`, `recording_context` or `unique_name` are never touched.
- One candidate only: exactly one composer person fits across the mention's counting work links, otherwise no link.
- Role: an `author` credit gets `role_category = 'composer'`; `composer`, `lyricist` and `arranger` credits keep their category.
- Migrations change the schema only: no `update` or backfill, and they stay backward compatible (AGENTS.md).
- Write only rows that change; a second run over unchanged data writes nothing.
- The pass logs progress with `catalogue.progress.Progress`.
- Tests run only as `docker compose -p eerc run --rm test pytest <path> -v`. No own Compose project, no image builds, no `docker compose up/down`. During development run targeted tests only; run the full suite once before the PR (normal change, AGENTS.md).
- No full run (full rebuild, or writes on the local `catalogue` database) without the owner's OK. Before a full run, check that C: has at least 12 GB free (`df -h /c`); below that, stop and ask.
- Before any query on the local `catalogue` database that runs longer than about 30 s, check `pg_stat_activity` for other long-running queries and ask if there are any. Exploratory sessions use `set statement_timeout = '60s'`.

## Review Focus

- A credit with a particle or a title ("von Wagner") or the spelling "Strauß" must link like "Wagner" or "Strauss". The test is `test_particle_and_sharp_s_credits_link` in Task 2.
- A work link that points to a merged-away work (`work_redirect`) must use the surviving work's composer. The test is `test_redirected_work_uses_the_surviving_composer` in Task 3.
- A work without `composer_person_id` (composer known only as text) must give no link and no error. The test is `test_work_without_composer_person_gives_no_link` in Task 3.
- When a run no longer finds the work link that made a link, the next run must remove it and turn `role_category` back to `author`. The test is `test_link_is_cleared_when_the_work_link_is_gone` in Task 3.
- A credit on a Discogs mention must not be touched, even when its name is a bare surname. The test is `test_discography_credits_are_not_linked` in Task 3.

---

### Task 1: Migration widens the `link_method` check constraint

**Files:**
- Create: `catalogue/db/migrations/031_work_composer_link_method.sql`
- Test: `tests/integration/catalogue/test_migrations.py`

**Interfaces:**
- Produces: `mention_person.link_method` accepts `'work_composer'` in addition to `'authority'`, `'recording_context'` and `'unique_name'`.

- [ ] **Step 1: Write the failing test** in `tests/integration/catalogue/test_migrations.py`

```python
def test_work_composer_is_an_allowed_link_method(catalogue_db):
    rec = catalogue_db.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                               " select id, 'm031', '{}', '' from source where code = 'dnb' returning id").fetchone()["id"]
    mid = catalogue_db.execute("insert into mention (source_record_id, normalizer_version) values (%s, 'test')"
                               " returning id", (rec,)).fetchone()["id"]
    pid = catalogue_db.execute("insert into person (name) values ('Wagner, Richard') returning id").fetchone()["id"]
    catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, person_id, link_method)"
                         " values (%s, 1, 'Wagner', %s, 'work_composer')", (mid, pid))
    with pytest.raises(psycopg.errors.CheckViolation):
        catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, link_method)"
                             " values (%s, 2, 'X', 'bogus')", (mid,))
```

- [ ] **Step 2: Run it and verify it fails**

Run: `docker compose -p eerc run --rm test pytest tests/integration/catalogue/test_migrations.py::test_work_composer_is_an_allowed_link_method -v`
Expected: FAIL with `CheckViolation` on the first insert.

- [ ] **Step 3: Write `031_work_composer_link_method.sql`**

Follow the header style of `030_work_redirect_new.sql` ("Schema only.", issue #299). The
migration drops `mention_person_link_method_check` (`if exists`) and adds it again as
`check (link_method in ('authority', 'recording_context', 'unique_name', 'work_composer'))
not valid`, then runs `alter table mention_person validate constraint
mention_person_link_method_check`. With `not valid` and a separate validate, no write lock is
held while the existing rows are checked.

- [ ] **Step 4: Run the migration tests and verify they pass**

Run: `docker compose -p eerc run --rm test pytest tests/integration/catalogue/test_migrations.py -v`
Expected: all PASS, including `test_second_apply_does_nothing`.

- [ ] **Step 5: Commit**

```bash
git add catalogue/db/migrations/031_work_composer_link_method.sql tests/integration/catalogue/test_migrations.py
git commit -m "Allow work_composer as a credit link method" -m "Refs #299"
```

### Task 2: The decision of rule W (pure)

**Files:**
- Create: `catalogue/work_composer_links.py`
- Test: `tests/unit/test_work_composer_links.py`

**Interfaces:**
- Consumes: from `catalogue/name_linking.py`: `linkable`, `name_key`, `_Index`, `_Group`; from `catalogue/roles.py`: `AUTHORING`.
- Produces:
  - `METHOD = "work_composer"`
  - `ALLOWED_METHODS = ("composer_exact", "parent_part", "composer_variant", "composer_person", "composer_fuzzy")`
  - `class WorkLink(NamedTuple): composer_id: int; method: str`
  - `def shared_surname(surname: str, index: _Index) -> bool`
  - `def decide(name: str, category: str | None, links: list[WorkLink], index: _Index) -> tuple[int, str] | None`, which returns `(person_id, role_category)` or None.

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_work_composer_links.py`

Build the index by hand with a helper `_index(persons: dict[int, tuple[str, set[str], bool]])`
(id → (name, authoring categories, has_id)). It fills `by_surname` with
`name_key(name).surname → {id: _Group(firsts={given[0]} if given else set())}`,
`categories`, `has_id` and `composer_lyricist={}`.

```python
WAGNER, SIEGFRIED, JOHANN, JOSEF, RAVEL = 15, 16, 85, 1129, 900
IDX = _index({WAGNER: ("Wagner, Richard", {"composer"}, True), SIEGFRIED: ("Wagner, Siegfried", {"composer"}, True),
              JOHANN: ("Strauss, Johann", {"composer"}, True), JOSEF: ("Strauss, Josef", {"composer"}, True),
              RAVEL: ("Ravel, Maurice", {"composer"}, True)})

def test_surname_author_credit_links_to_the_work_composer():
    assert decide("Wagner", "author", [WorkLink(WAGNER, "composer_exact")], IDX) == (WAGNER, "composer")

def test_lyricist_and_arranger_credits_keep_their_category():
    assert decide("Wagner", "lyricist", [WorkLink(WAGNER, "parent_part")], IDX) == (WAGNER, "lyricist")

def test_particle_and_sharp_s_credits_link():
    assert decide("von Wagner", "author", [WorkLink(WAGNER, "composer_exact")], IDX) == (WAGNER, "composer")
    assert decide("Strauß", "author", [WorkLink(JOHANN, "composer_exact")], IDX) == (JOHANN, "composer")

def test_names_with_a_given_name_or_initial_are_not_decided():
    assert decide("Richard Wagner", "author", [WorkLink(WAGNER, "composer_exact")], IDX) is None
    assert decide("R. Wagner", "author", [WorkLink(WAGNER, "composer_exact")], IDX) is None

def test_performing_credits_are_not_linked():
    assert decide("Ravel", "conductor", [WorkLink(RAVEL, "composer_exact")], IDX) is None

def test_excluded_methods_do_not_count():
    for method in ("title_only", "parent_only", "local", "recording_composer", "composer_prefix"):
        assert decide("Wagner", "author", [WorkLink(WAGNER, method)], IDX) is None

def test_composer_with_another_surname_does_not_count():
    assert decide("Wagner", "author", [WorkLink(RAVEL, "composer_exact")], IDX) is None

def test_two_fitting_composers_leave_the_credit_unlinked():
    links = [WorkLink(JOHANN, "composer_exact"), WorkLink(JOSEF, "composer_exact")]
    assert decide("Strauss", "author", links, IDX) is None

def test_fuzzy_only_does_not_count_for_a_shared_surname():
    assert shared_surname("strauss", IDX) and not shared_surname("ravel", IDX)
    assert decide("Strauss", "author", [WorkLink(JOSEF, "composer_fuzzy")], IDX) is None

def test_fuzzy_counts_with_another_method_for_a_shared_surname():
    links = [WorkLink(JOSEF, "composer_fuzzy"), WorkLink(JOSEF, "parent_part")]
    assert decide("Strauss", "author", links, IDX) == (JOSEF, "composer")

def test_fuzzy_counts_for_a_single_author_surname():
    assert decide("Ravel", "author", [WorkLink(RAVEL, "composer_fuzzy")], IDX) == (RAVEL, "composer")

def test_unreadable_segments_are_not_decided():
    assert decide("Orchestra with Crosby", "author", [WorkLink(WAGNER, "composer_exact")], IDX) is None
```

- [ ] **Step 2: Run them and verify they fail**

Run: `docker compose -p eerc run --rm test pytest tests/unit/test_work_composer_links.py -v`
Expected: FAIL with `ModuleNotFoundError: catalogue.work_composer_links`.

- [ ] **Step 3: Implement `METHOD`, `ALLOWED_METHODS`, `WorkLink`, `shared_surname` and `decide` in `catalogue/work_composer_links.py`**

Module docstring: rule W in plain words (spec "Rule W"), decision 2, and the owner decision
of 2026-12-25 as an exception to V2. `decide` works in this order:

1. Return None unless `linkable(name)`, the key has no given name, and the category is in `AUTHORING` (None counts as `author`).
2. Per composer, collect the allowed methods of the links whose composer is in `index.by_surname[key.surname]` and whose `_Group.fits(key)` is not None.
3. Drop a composer whose only method is `composer_fuzzy` when `shared_surname(key.surname, index)`.
4. Link only if exactly one composer remains; the category becomes `composer` for `author`/None, otherwise it is kept.

- [ ] **Step 4: Run the tests and verify they pass**

Run: `docker compose -p eerc run --rm test pytest tests/unit/test_work_composer_links.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add catalogue/work_composer_links.py tests/unit/test_work_composer_links.py
git commit -m "Decide surname-only credits by the composer of the linked work" -m "Refs #299"
```

### Task 3: The pass over the database (`link_by_work`)

**Files:**
- Modify: `catalogue/work_composer_links.py`
- Modify: `catalogue/name_linking.py` (`_AUTHORED`, lines 349-351)
- Test: `tests/integration/catalogue/test_work_composer_links.py`

**Interfaces:**
- Consumes: `decide`, `WorkLink`, `ALLOWED_METHODS`, `METHOD` (Task 2); `_load_index`, `_AUTHORED` from `catalogue/name_linking.py`; `Progress`.
- Produces: `def link_by_work(conn, mention_ids: set[int] | None = None, commit: bool = True) -> dict[str, int]`. It returns `{"work_composer": links held after the run, "changed": rows written with a new or different link, "cleared": work_composer links removed}`. `mention_ids=None` means every credit in scope. With `commit=False` the caller decides about commit or rollback; the dry run in Task 6 uses that.

- [ ] **Step 1: Write the failing tests** in `tests/integration/catalogue/test_work_composer_links.py`

Reuse the `World` helper from `tests/integration/catalogue/test_name_linking.py`: move it to
`tests/catalogue_helpers.py` if it is not importable as is, and keep the old test file
working. Add two helpers there:

- `work(composer_id: int | None, title="W", redirect_to: int | None = None) -> int`: inserts `work (title, composer_person_id, origin, status)` with `'gnd', 'authority'`, plus `work_redirect (old_id, new_id)` when `redirect_to` is given;
- `work_link(mention_id, work_id, method="composer_exact", status="candidate")`: inserts `mention_work` with `build_version 'test'`.

Tests, all with `link_by_work(world.conn)` unless stated:

```python
def test_surname_credit_is_linked_to_the_work_composer(world):
    wagner = world.person("Wagner, Richard", gnd="118594117")
    m = world.mention(world.recording())
    c = world.credit(m, "Wagner", "author")
    world.work_link(m, world.work(wagner))
    assert link_by_work(world.conn)["changed"] == 1
    assert world.link(c) == (wagner, "work_composer", "composer")

def test_second_run_writes_nothing(world): ...            # run twice: second result {"changed": 0, "cleared": 0}
def test_authority_and_name_links_are_untouched(world): ...  # a credit linked 'unique_name' to another Wagner stays as it was
def test_rejected_work_link_does_not_count(world): ...    # status 'rejected' -> (None, None, "author")
def test_redirected_work_uses_the_surviving_composer(world): ...  # link to old work redirected to a work of Wagner -> Wagner
def test_work_without_composer_person_gives_no_link(world): ...   # work(None) -> unlinked, no error
def test_discography_credits_are_not_linked(world): ...   # world.mention(..., source="discogs") -> unlinked
def test_link_is_cleared_when_the_work_link_is_gone(world):
    # link, then delete the mention_work row, run again:
    # result["cleared"] == 1 and world.link(c) == (None, None, "author")
def test_scope_limits_the_pass(world): ...                # two mentions, mention_ids={first}: only the first is linked
```

- [ ] **Step 2: Run them and verify they fail**

Run: `docker compose -p eerc run --rm test pytest tests/integration/catalogue/test_work_composer_links.py -v`
Expected: FAIL with `ImportError: cannot import name 'link_by_work'`.

- [ ] **Step 3: Extend `_AUTHORED` in `catalogue/name_linking.py`**

Extend the method list in its `case when` to
`('recording_context', 'unique_name', 'work_composer')`, so that a credit whose
`work_composer` link is cleared shows as `author` again. `link_by_name` only selects
unlinked credits and its own `NAME_METHODS`, so its behaviour does not change.

- [ ] **Step 4: Implement `link_by_work` in `catalogue/work_composer_links.py`**

Follow the shape of `link_by_name`:

1. Create the temp table `_wc_credit` (on commit drop), ordered by `mention_id, position`. It holds the credits in scope (Global Constraints) with `{_AUTHORED} category`, joined to `source` with `kind = 'holding'`. With `mention_ids` given, the scope is a temp table `_wc_scope`.
2. Load the person index once with `_load_index(conn)`.
3. Process the credits in chunks of 20,000. Per chunk, load the work links of the chunk's mentions: `mention_work` with `status <> 'rejected'` and `method = any(ALLOWED_METHODS)`, joined to `work` through `coalesce((select new_id from work_redirect where old_id = mw.work_id), mw.work_id)`, with `composer_person_id is not null`. Call `decide` per credit, COPY the decisions into the temp table `_wc_link`, and advance a `Progress("B3b work composer links: credits decided", total)`.
4. Update only the rows where `(person_id, link_method, role_category)` is distinct from the decision.
5. Clear the `work_composer` rows in scope that have no decision: `person_id = null`, `link_method = null`, `role_category = {_AUTHORED}`.
6. Commit when `commit` is true; return the counts.

- [ ] **Step 5: Run the new tests and the name-linking tests and verify they pass**

Run: `docker compose -p eerc run --rm test pytest tests/integration/catalogue/test_work_composer_links.py tests/integration/catalogue/test_name_linking.py tests/unit/test_work_composer_links.py -v`
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add catalogue/work_composer_links.py catalogue/name_linking.py tests/
git commit -m "Link surname-only credits through the linked work's composer" -m "Refs #299"
```

### Task 4: The incremental works build ignores `work_composer` links

**Files:**
- Modify: `catalogue/works/build.py` (`_persons`, lines 106-116; `_credits`, lines 124-140)
- Test: `tests/integration/catalogue/works/test_work_build.py`

**Interfaces:**
- Consumes: `METHOD` from `catalogue.work_composer_links` (Task 2).
- Produces: `_credits` and `_persons` treat a credit linked by `work_composer` as unlinked. `_credits` still uses its `name_as_credited`, but not the person's name. `_persons` leaves the person out.

- [ ] **Step 1: Write the failing test** `test_work_composer_links_do_not_feed_the_works_build`

Use the existing helpers of `test_work_build.py`. A mention has the credit "Wagner" linked
to person P with `link_method = 'work_composer'`. P's name is "Wagner, Richard" and P is
the composer of a work. Assert:

- `_persons(conn, [mid])` does not contain P;
- the keys of `_credits(conn, [mid])` are exactly `{"wagner"}` (from `name_as_credited`, not from the person).

Add a control row with `link_method = 'authority'` and assert that P is included there.

- [ ] **Step 2: Run it and verify it fails**

Run: `docker compose -p eerc run --rm test pytest tests/integration/catalogue/works/test_work_build.py::test_work_composer_links_do_not_feed_the_works_build -v`
Expected: FAIL (P is in `_persons`).

- [ ] **Step 3: Change the two queries**

- `_persons`: add `and link_method is distinct from %s` with `METHOD`.
- `_credits`: change to `left join person p on p.id = mp.person_id and mp.link_method is distinct from %s`.

Add a one-line comment that names the #299 comment on `recording_composer` (no self-feeding).

- [ ] **Step 4: Run the works build tests and verify they pass**

Run: `docker compose -p eerc run --rm test pytest tests/integration/catalogue/works/test_work_build.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add catalogue/works/build.py tests/integration/catalogue/works/test_work_build.py
git commit -m "Keep work_composer links out of the works build's composer keys" -m "Refs #299"
```

### Task 5: Rebuild step `B3b`

**Files:**
- Create: `rebuild/stage_b_work_persons.py`
- Modify: `rebuild/build.py` (`STEPS`, line 46; `steps` dict, lines 161-176; imports)
- Modify: `tests/rebuild_helpers.py` (`build_through` stage list)
- Modify: `tests/rebuild/known_deviations.py` (only if Step 4 shows deviations)
- Modify: `docs/operations.md` line 51, and `README.md` wherever the rebuild steps are listed (`grep -n "B3\|B4" README.md docs/*.md`)
- Test: `tests/rebuild/test_stage_b_work_persons.py`, `tests/rebuild/test_build.py`

**Interfaces:**
- Consumes: `link_by_work` (Task 3).
- Produces:
  - `def run_work_persons(conn) -> dict[str, int]`: runs `link_by_work(conn)`, logs `"B3b: %s"` with the counts and its wall time, and returns `{"links": counts["work_composer"], "changed": ..., "cleared": ...}`;
  - `STEPS = ("read", "A", "B1", "B2", "B3", "B3b", "B4", ...)`.

- [ ] **Step 1: Write the failing tests**

In `tests/rebuild/test_stage_b_work_persons.py`:

```python
def test_b3b_links_and_a_second_run_changes_nothing(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b3b", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        again = run_work_persons(conn)
        rows = conn.execute("select count(*) n from mention_person where link_method = 'work_composer'").fetchone()["n"]
    assert again["changed"] == 0 and again["cleared"] == 0 and again["links"] == rows
```

In `tests/rebuild/test_build.py`, add:

```python
def test_b3b_runs_between_b3_and_b4():
    assert STEPS.index("B3b") == STEPS.index("B3") + 1 == STEPS.index("B4") - 1
```

- [ ] **Step 2: Run them and verify they fail**

Run: `docker compose -p eerc run --rm test pytest tests/rebuild/test_stage_b_work_persons.py tests/rebuild/test_build.py::test_b3b_runs_between_b3_and_b4 -v`
Expected: FAIL (no module `rebuild.stage_b_work_persons`, no step `B3b`).

- [ ] **Step 3: Implement the step**

- Add `run_work_persons` in `rebuild/stage_b_work_persons.py`, with a module docstring that names rule W and the spec.
- Insert `"B3b"` into `STEPS` after `"B3"` and add `"B3b": in_schema(run_work_persons)` to the `steps` dict.
- Add `("b3b", run_work_persons)` after `"b3"` in `build_through`.
- In `docs/operations.md`, note that the step comes after B3 (part 3 of a split build starts with B3b). In `README.md`, list the step where the rebuild steps are named.

- [ ] **Step 4: Run the rebuild tests**

Run: `docker compose -p eerc run --rm test pytest tests/rebuild -v`
Expected: all PASS. If `test_full_build_on_fixtures_has_no_unexplained_deviation` reports
person deviations, check that each one is a `work_composer` link on a surname-only credit
the frozen "today" reference does not have. Add each as
`("person", <member>): ("improvement", "#299 rule W: surname-only credit linked through the linked work's composer")`
to `KNOWN_DEVIATIONS`. Any other deviation is a bug: fix it, do not list it.

- [ ] **Step 5: Commit**

```bash
git add rebuild/ tests/ docs/operations.md README.md
git commit -m "Add rebuild step B3b for work composer links" -m "Refs #299"
```

### Task 6: Dry run for the runtime estimate and the hand-checked credit sample

**Files:**
- Modify: `catalogue/work_composer_links.py` (a `main()` and `if __name__ == "__main__"`)
- Test: `tests/integration/catalogue/test_work_composer_links.py`

**Interfaces:**
- Consumes: `link_by_work(..., commit=False)`; `check_sample(conn, lines)` from `catalogue/check_credit_sample.py`; `connect` from `catalogue.db`.
- Produces: `python -m catalogue.work_composer_links --dry-run [--sample N] [--seed S] [--check-sample FILE]`.
  - It runs the pass in one transaction and always rolls back with `--dry-run`. Without `--dry-run` the command refuses to run and points to the rebuild step.
  - `--sample N` limits the scope to N mentions picked at random (seeded with `--seed`, default 299) among holding mentions that have an unlinked, hint-less authoring credit.
  - `--check-sample FILE` limits the scope to the DNB mentions of the hand-labelled sample and prints `check_sample`'s wrong/missed/not-found counts before the rollback.
  - It prints the counts, the number of credits decided, and the wall time split into the index load and the per-credit part.

- [ ] **Step 1: Write the failing test** `test_dry_run_leaves_the_database_unchanged`

Use the `World` from Task 3 with one linkable credit and call `main(["--dry-run"])`. Assert
that the printed counts show `changed 1` and that `world.link(c)` is still
`(None, None, "author")`.

- [ ] **Step 2: Run it and verify it fails**

Run: `docker compose -p eerc run --rm test pytest tests/integration/catalogue/test_work_composer_links.py::test_dry_run_leaves_the_database_unchanged -v`
Expected: FAIL (no `main`).

- [ ] **Step 3: Implement `main(argv: list[str] | None = None) -> int`**

Time the index load and the per-credit part separately (`time.monotonic()` around
`_load_index` and around the chunk loop). Either have `link_by_work` return the timings in
its dict as `index_s` and `decide_s`, or measure them in `main`.

- [ ] **Step 4: Run the test file and verify it passes**

Run: `docker compose -p eerc run --rm test pytest tests/integration/catalogue/test_work_composer_links.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add catalogue/work_composer_links.py tests/integration/catalogue/test_work_composer_links.py
git commit -m "Add a dry run of the work composer links for timing and the credit sample" -m "Refs #299"
```

### Task 7: Runtime estimate and pre-run checks on the local data (no full run)

No code. Results go into a #299 comment, posted by the coordinator or the owner.

- [ ] **Step 1: Check the database is free**

Run: `docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d catalogue -c "select pid, now()-query_start, left(query,60) from pg_stat_activity where datname = '"'"'catalogue'"'"' and state <> '"'"'idle'"'"' and pid <> pg_backend_pid()"'`
Expected: no rows. Otherwise wait and ask.

- [ ] **Step 2: Runtime on a 10,000-row sample**

Run: `docker compose exec -T catalogue python -m catalogue.work_composer_links --dry-run --sample 10000`
Expected: about 10,000 mentions decided. Note the index-load seconds (fixed) and the per-credit seconds.

- [ ] **Step 3: Extrapolate**

The full run takes the fixed part plus the per-credit part × (203,677 / the sample's credit
count). Build 19 has 203,677 surname-only library credits. Expected: well under 10 minutes,
far below half of the 6-hour limit. If the estimate exceeds 30 minutes, stop and report
before going on.

- [ ] **Step 4: Hand-labelled credit sample**

Run: `docker compose exec -T catalogue python -m catalogue.work_composer_links --dry-run --check-sample tests/fixtures/catalogue/dnb_credit_sample.jsonl`
Expected: `wrong 0`. "Missed" may fall compared with today's
`python -m catalogue.check_credit_sample tests/fixtures/catalogue/dnb_credit_sample.jsonl`.
Note both numbers. Any wrong link blocks the PR: find its cause first.

- [ ] **Step 5: Expected count on all data**

Run: `docker compose exec -T catalogue python -m catalogue.work_composer_links --dry-run`
This runs about the time estimated in Step 3; say so before starting. Expected: about
34,510 links (the spec's count on build 19; small differences come from data changed since
then). A difference of more than 5 % is explained before the PR.

### Task 8: Full suite, review, PR; full run and gate only with the owner's OK

- [ ] **Step 1: Full test suite once**

Run: `docker compose -p eerc run --rm test`
Expected: all PASS. Do not run it while a local build or data run is going.

- [ ] **Step 2: Fresh reviewer** with `superpowers:requesting-code-review` against the spec and this plan (normal change). Fix the findings that hold.

- [ ] **Step 3: PR**

Open the PR with `Refs #299` (not `Closes`: the "Done when" points need the rebuild). The
description gives the numbers of Task 7. Ends with the attribution line.

- [ ] **Step 4: Full rebuild, only after the owner's OK**

First check `df -h /c`: at least 12 GB free, otherwise stop and ask. Then run the local build
command from the project notes (with `--gnd-persons` and the blob works file). Afterwards
`grep` the log for "skipped" and note the B3b line (links, changed, cleared, seconds).

- [ ] **Step 5: Checks on the new build**

- `python -m catalogue.check_credit_sample tests/fixtures/catalogue/dnb_credit_sample.jsonl`: expected `wrong 0`.
- The gate of #100: `python -m catalogue.gate TABLES_DIR OUT_DIR --held FILE` (README "gate"). No check question may get worse than on build 19.
- The #261 cases that rule W can fix: DNB 1037078969 and 382284623 (rank 1), 380832313 (rank 23), 382543629 (rank 80), 382111907 and 382139828 (rank 88). Each surname credit must be `work_composer` to persons 15, 21, 12 and 40955 respectively. Then rescore #261 with `python -m catalogue.quality_sample score` on the agent verdict file.
- Record the numbers in #299. When all "Done when" points of the spec are met, close #299.
