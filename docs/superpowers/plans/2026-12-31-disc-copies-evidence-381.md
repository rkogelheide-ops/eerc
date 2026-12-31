# Copies of a Disc as Evidence for Persons and Works (#381) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entries on the same side of a joined disc share their work, and a credit that is still open links to the person a copy credits there.

**Architecture:** After the disc merge (B5) a new step B5b writes which entries share a side into the table `mention_disc_side`. B5c links open credits through it. B5d is today's B4b, moved behind the discs and run on groups connected by a recording or a side. The rule lab measures both with the build's own code before any build.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL, DuckDB (rule lab), pytest.

**Spec:** `docs/superpowers/specs/2026-12-31-build-order-discs-381.md`

## Global Constraints

- English in code, comments, commits and docs. Every commit has the line `Refs #381`. Branch: `feature/disc-copies-381`.
- Step order: `B3c, B4, B5, B5b, B5c, B5d, B6`. `B4b` no longer exists.
- Method names, exactly: `disc_side` for person links; `recording`, `recording_weak`, `disc_side`, `disc_side_weak` for moved work links.
- A link by any other method is never touched by B5c. New links are evidence for nothing: no disc, no recording, no other link.
- The letter alone never puts two entries of different records on one side.
- `disc_merge`, `disc_copies` and `recording_rule.decide` stay unchanged.
- Migrations change the schema only.
- No full build, no full dry run on the local `catalogue` database and no write to it without the owner's OK. `lab-export` and dry runs on a sample only read.
- Unit tests: `.venv/Scripts/pytest <file>`. Database tests: `docker compose run --rm test pytest <file>`, after `docker ps` shows no `db-test` of another session. Never the full suite locally.
- One lab run at a time: a run needs up to 2 GB of memory.

## Review Focus

- An entry whose two sides have the same title ("Waltz" twice) must not end up on one side: `test_two_sides_of_one_record_never_share_a_side` (Task 1).
- A credit must not be confirmed by another entry of its own record: `test_own_record_is_no_evidence` (Task 2).
- An entry whose recording is only a candidate joins through its side, but must not pull that recording into the group: `test_unconfirmed_recording_connects_nothing` (Task 3).
- A BnF title that covers both sides ("A / B") must not move to the work of one of them: `test_title_of_both_sides_stays` (Task 3).
- A rerun after a side is gone must take back its person and work links: `test_link_is_cleared_when_the_side_is_gone` (Task 2), `test_moves_are_undone_when_the_side_is_gone` (Task 3).

---

### Task 1: Which entries share a side, and the table (B5b)

**Files:**
- Modify: `catalogue/disc_sides.py`
- Create: `catalogue/disc_side_links.py`
- Create: `catalogue/db/migrations/040_mention_disc_side.sql`, `catalogue/db/migrations/041_validate_disc_side_link_method.sql`
- Test: `tests/unit/catalogue/test_disc_sides.py`, `tests/integration/catalogue/test_disc_side_links.py` (new), `tests/integration/catalogue/test_migrations.py`

**Interfaces:**
- Consumes: `titles_match`, `Identity` (`catalogue.disc_sides`); `side_identities(recording_id, matrix_key)` (`catalogue.disc_merge`).
- Produces, in `catalogue/disc_sides.py`:
  - `class Listed(NamedTuple)`: `mention_id: int, record_id: int, letter: str | None, title: str | None, identities: frozenset[Identity]`
  - `class OnSide(NamedTuple)`: `mention_id: int, side_id: int, how: str` (`"matrix"` or `"title"`)
  - `shared_sides(mentions: Sequence[Listed]) -> list[OnSide]`: the entries of one disc, sorted by `mention_id`
- Produces, in `catalogue/disc_side_links.py`:
  - `METHOD = "disc_side"`
  - `sides_of_discs(rows: Iterable[dict]) -> Iterator[OnSide]`: rows sorted by `disc_id, mention_id` with the keys `disc_id, mention_id, record_id, recording_id, matrix_key, title, side`; skips discs with one record. The lab uses it, too.
  - `write_sides(conn) -> dict[str, int]`: replaces the content of `mention_disc_side`; returns `{"sides", "mentions", "matrix", "title"}`. Does not commit.

- [ ] **Step 1: Create the branch and commit spec and plan**

```bash
git switch -c feature/disc-copies-381
git add docs/superpowers/specs/2026-12-31-build-order-discs-381.md docs/superpowers/plans/2026-12-31-disc-copies-evidence-381.md
git commit   # "Design and plan: copies of a disc as evidence", Refs #381
```

- [ ] **Step 2: Write the failing unit tests**

`M(id, record, title, *ids, letter=None)` builds a `Listed`; `K = ("k", "1234")`. `sides(*mentions)` returns `{frozenset(ids of one side)}`.

| Test | Mentions | Expected |
|---|---|---|
| `test_same_matrix_shares_a_side` | `M(1,10,"x",K)`, `M(2,20,"y",K)` | `{1,2}`, both `how == "matrix"`, `side_id == 1` |
| `test_two_matrices_of_one_letter_are_one_side` | `M(1,10,"x",K,letter="A")`, `M(2,10,"x",K2,letter="A")`, `M(3,20,"x",K2)` | `{1,2,3}` |
| `test_title_joins_the_one_matching_side` | `M(1,10,"Mon ange",K)`, `M(2,10,"Carioca",K2)`, `M(3,20,"Mon ange : slow")` | `{1,3}`; 3 has `how == "title"`, 1 has `"matrix"` |
| `test_two_matching_titles_join_nothing` | `M(1,10,"Waltz",K)`, `M(2,10,"Waltz",K2)`, `M(3,20,"Waltz")` | nothing |
| `test_letter_alone_never_joins` | `M(1,10,"Mon ange",K,letter="A")`, `M(2,20,"Carioca",letter="A")` | nothing |
| `test_swapped_letters_follow_the_title` | `M(1,10,"Mon ange",K,letter="A")`, `M(2,10,"Carioca",K2,letter="B")`, `M(3,20,"Carioca",letter="A")` | `{2,3}` |
| `test_two_sides_of_one_record_never_share_a_side` | `M(1,10,"Waltz",letter="A")`, `M(2,10,"Waltz",letter="B")` | nothing; also nothing when 1 has `K` |
| `test_entries_without_any_matrix_join_by_title` | `M(1,10,"Mon ange")`, `M(2,20,"Mon ange")` | `{1,2}`, both `"title"` |
| `test_missing_title_joins_nothing` | `M(1,10,"Mon ange",K)`, `M(2,20,None)` | nothing |

- [ ] **Step 3: Run them.** `.venv/Scripts/pytest tests/unit/catalogue/test_disc_sides.py`. Expected: FAIL, `shared_sides` cannot be imported.

- [ ] **Step 4: Implement `shared_sides`**

1. Mentions of one record with the same letter are one unit; a mention without a letter is a unit of its own.
2. Units with identities join when they share one, transitively.
3. Then every unit without identities, in order of its lowest `mention_id`: it joins the side whose titles `titles_match` one of its own, if exactly one side matches. A side that already holds a unit of the same record does not count as a match. Otherwise the unit starts a side of its own, which later units can match.
4. Only sides with two or more mentions are returned. `side_id` is the lowest `mention_id`; `how` is `matrix` for units with identities, else `title`.

This differs from the measuring script `sides.py` in one point: there, a side found by matrix did not remember its records. Task 5 measures the effect.

- [ ] **Step 5: Run the unit tests.** Expected: PASS.

- [ ] **Step 6: Write the migrations**

040, schema only, with a header comment in the style of 038:

```sql
create table mention_disc_side (
  mention_id bigint primary key references mention(id) on delete cascade,
  side_id    bigint not null,          -- the lowest mention id of the side
  how        text not null check (how in ('matrix', 'title'))
);
create index mention_disc_side_side on mention_disc_side (side_id);
```

It also replaces `mention_person_link_method_check` by the list of 038 plus `'disc_side'`, `not valid`. 041 validates it, as 039 does. `mention_work.method` has no check, so nothing changes there.

- [ ] **Step 7: Write the failing database tests**

In `test_migrations.py`: `test_disc_side_is_an_allowed_link_method`, modelled on `test_title_person_is_an_allowed_link_method`. In `test_disc_side_links.py`, with `World` and a helper that sets `source_record.disc_id` of several mentions to one disc:

- `test_sides_are_written_and_a_second_run_gives_the_same`: two records on one disc, same recording; the table holds both mentions with one `side_id`; a second `write_sides` leaves the same rows.
- `test_a_disc_with_one_record_has_no_rows`.
- `test_stale_rows_go`: after the second record moves to another disc, `write_sides` leaves the table empty.

- [ ] **Step 8: Implement `sides_of_discs` and `write_sides`**

Read through a server-side cursor (`itersize` 20,000): mentions of discs with two or more records, left join `recording`, ordered by `disc_id, mention_id`. Use `mention.recording_id`, after the merges of B4. Collect the rows, then `truncate` the table and `copy` them in. Log with `Progress("B5b disc sides: entries read", ...)`.

- [ ] **Step 9: Run** `docker compose run --rm test pytest tests/integration/catalogue/test_disc_side_links.py tests/integration/catalogue/test_migrations.py`. Expected: PASS.

- [ ] **Step 10: Commit** "Store which entries share a disc side".

---

### Task 2: Link open credits through the side (B5c)

**Files:**
- Modify: `catalogue/disc_side_links.py`, `catalogue/name_linking.py:402-406` (`_AUTHORED`), `catalogue/works/sides.py` (`NOT_FED`, `_BEFORE_LINK`), `catalogue/disc_candidates.py:148-156`, `tests/unit/test_imports.py`
- Test: `tests/unit/catalogue/test_disc_side_rule.py` (new), `tests/integration/catalogue/test_disc_side_links.py`, `tests/integration/catalogue/works/test_work_inputs.py`, `tests/integration/catalogue/test_disc_candidates_job.py`

**Interfaces:**
- Consumes: `METHOD`, table `mention_disc_side` (Task 1); `_context`, `_author_category`, `_AUTHORED`, `_load_index`, `linkable`, `name_key` (`catalogue.name_linking`).
- Produces, in `catalogue/disc_side_links.py`:
  - `decide(name: str, category: str | None, copies: Mapping[int, set[str]], index: _Index) -> tuple[int, str | None] | None`: person and category. `copies` are the persons linked by authority on the same side in other records, with their role categories.
  - `link_by_side(conn, commit: bool = True, write: bool = True) -> dict[str, int | float]`: keys `"disc_side"` (links held), `"changed"`, `"cleared"`, `"credits"`, `"index_s"`, `"decide_s"`, as `title_person_links.link_by_title`.
  - `python -m catalogue.disc_side_links --dry-run [--sample N] [--seed S]`: N discs with two or more records; rolls back.

`disc_side_links` must not import `catalogue.works.sides` or `catalogue.works.recording_works`: both import it.

- [ ] **Step 1: Write the failing unit tests** for `decide`, with an index from `build_person_index(IndexRows(...))` as in `tests/unit/test_lab_rules.py`:

- `test_the_one_fitting_person`: "Gilbert", category `author`, copies `{1: {"composer"}}` with 1 = "Gilbert, Jean", index with 1 known as composer: `(1, "composer")`.
- `test_two_fitting_persons_are_no_link`: copies hold "Gilbert, Jean" and "Gilbert, Robert": `None`.
- `test_ensembles_are_left_out`: category `ensemble`: `None`.
- `test_an_author_needs_an_authoring_copy`: category `author`, copies `{1: {"vocal"}}`: `None`.
- `test_other_given_name_is_no_link`: "Robert Gilbert" against Jean: `None`.
- `test_unlinkable_name`: a name for which `linkable` is false: `None`.

- [ ] **Step 2: Run them.** Expected: FAIL, `decide` cannot be imported.

- [ ] **Step 3: Implement `decide`** with `_context`, unchanged. Category `author` becomes `_author_category(person, index)`, any other stays.

- [ ] **Step 4: Run the unit tests.** Expected: PASS.

- [ ] **Step 5: Write the failing database tests** in `test_disc_side_links.py`. The tests insert into `mention_disc_side` directly.

- `test_open_credit_is_linked`: link is `(person, "disc_side", "composer")`.
- `test_second_run_writes_nothing`: `changed == 0 and cleared == 0`.
- `test_link_is_cleared_when_the_side_is_gone`: rows deleted, the credit is `(None, None, "author")` again.
- `test_own_record_is_no_evidence`: the authority credit is on another mention of the same `source_record`.
- `test_placeholder_is_no_evidence`: `person.kind = 'placeholder'`.
- `test_inferred_links_are_no_evidence`: the copy's link has the method `unique_name`, then `disc_side`.
- `test_other_links_and_hints_are_untouched`: credits linked by `unique_name`, `title_person`, `dominant_name` and `authority`, and an open one with an authority hint.
- `test_dry_run_writes_nothing`: `main(["--dry-run"])` returns 0, `main([])` returns 2.

- [ ] **Step 6: Implement `link_by_side`** on the pattern of `link_by_title` (temp tables, chunks of 20,000, `copy`, only changed rows written).

- Scope: mentions in `mention_disc_side`, no authority hints, category not `ensemble`, `person_id` null or `link_method = 'disc_side'`.
- Evidence: `link_method = 'authority'`, `person.kind` distinct from `placeholder`, same `side_id`, other `source_record_id`; a missing category counts as `other`.
- The dry run fills a temp table `mention_disc_side` for its sample, because the live schema may lack the table; a temp table hides one of the same name.

- [ ] **Step 7: Make the other rules know the method**, tests first:

- `_AUTHORED` lists `'disc_side'`.
- `NOT_FED` and `_BEFORE_LINK` include it. In `test_work_inputs.py`, extend the existing test for `dominant_name` so that `side_credits` and `side_persons` do not see a `disc_side` person either.
- `_PERSON_SQL` in `disc_candidates.py` excludes it, with the reason in the comment: it was made from the disc merge itself. Extend the matching test in `test_disc_candidates_job.py`.
- Add `catalogue.disc_side_links` to `test_imports.py`.

- [ ] **Step 8: Run** the unit test file, `tests/unit/test_imports.py`, and in Docker `test_disc_side_links.py`, `test_name_linking.py`, `test_disc_candidates_job.py`, `works/test_work_inputs.py`. Expected: PASS.

- [ ] **Step 9: Commit** "Link open credits to the person a copy of the disc credits".

---

### Task 3: One work per recording and side

**Files:**
- Modify: `catalogue/works/recording_works.py`, `catalogue/web/queries/works.py:21-23`, `catalogue/quality_sample/rows.py:28-29`
- Test: `tests/integration/catalogue/works/test_recording_works.py`, `tests/integration/catalogue/works/test_work_evaluate.py`

**Interfaces:**
- Consumes: table `mention_disc_side`; `_components(ids, edges)` (`catalogue.disc_merge`).
- Produces, in `catalogue/works/recording_works.py`:
  - `SIDE_METHOD = "disc_side"`, `WEAK_SIDE_METHOD = "disc_side_weak"`, `MOVED_METHODS = (METHOD, WEAK_METHOD, SIDE_METHOD, WEAK_SIDE_METHOD)`; `_MOVED` is built from it.
  - `group_ids(pairs: Iterable[tuple[int, int]]) -> dict[int, int]`: connected (recording, side) pairs to a group number. Recordings go in as negative numbers, sides as positive ones, in the argument of `_components` and in the keys of the result.
  - `class Decided(NamedTuple)`: `moves: list[tuple[Move, str]]` (with the method), `held: list[Held], split_before: bool, split_after: bool`
  - `decide_group(rows: Sequence[dict], composers: Mapping[int, Collection[str]], rejected: Mapping[int, set[int]], works: Mapping[int, Work]) -> Decided`; rows have the keys `mention_id, recording_id, title, segment, work_id, method, confidence, eligible`; `recording_id` is null unless the entry is confirmed there.
  - `class WorkCatalogue` (today's `_Works`): `__init__(self, parents: Iterable[dict], fetch: Callable[[list[int]], Iterable[dict]])` and `of(ids) -> dict[int, Work]`. `parents` rows have `child, parent`; `fetch` rows have `id, title, composer_key, origin, catalogue_no, work_type, links`.
  - `unite_works` keeps its signature. `recording_ids` now limits a dry run to the groups that hold one of these recordings. The count `"recordings"` is renamed `"groups"`, and there is a new count `"by_side"`: moves with one of the two side methods.

- [ ] **Step 1: Refactor without a change of behaviour.** Extract `decide_group` and `WorkCatalogue` from `_decide` and `_Works`. Run `docker compose run --rm test pytest tests/integration/catalogue/works/test_recording_works.py`. Expected: PASS with no test changed. Commit "Separate the decision from the database in recording_works".

- [ ] **Step 2: Write the failing tests.** `side(conn, *mentions, how="title")` inserts into `mention_disc_side`; `bare(conn, ...)` makes an entry without a recording.

- `test_an_entry_without_a_recording_moves_to_the_work_of_its_copy`: old link `rejected`, new link `(target, "disc_side", "candidate")`.
- `test_evidence_on_the_recording_keeps_the_method_recording`: entries on one recording and one side: `"recording"`.
- `test_weak_target_over_a_side`: the target's only entry is `title_only` on a local work: `"disc_side_weak"`.
- `test_recording_and_side_connect_a_group`: a and b share a recording, b and c a side, only a has the work with a composer; b and c both move there.
- `test_contradicting_composers_stay_over_a_side`: no move, `held_composer == 1`.
- `test_unconfirmed_recording_connects_nothing`: x is a `candidate` on recording r and shares a side with y. A confirmed entry z on r with the same title and another work stays where it is.
- `test_title_of_both_sides_stays`: title "Carioca / Orchids", no move.
- `test_a_second_run_with_sides_changes_nothing`: `changed == 0`.
- `test_moves_are_undone_when_the_side_is_gone`: rows deleted, the original link is `candidate` again and the redirect is gone.
- In `test_work_evaluate.py`: extend the test that a moved link is no difference to the method `disc_side`.

- [ ] **Step 3: Implement**

- `_load`: an entry is in when it is confirmed on a recording **or** has a row in `mention_disc_side`. `_rw_link` gets `side_id` and `group_id`; `_rw_recording` becomes `_rw_group`. The group numbers come from `group_ids` over the distinct pairs, copied into a temp table; a recording or side without a partner is a group of its own.
- The method of a move: `recording` when the entry and its `evidence_mention` have the same confirmed recording, else `disc_side`; with `_weak` when `Move.weak` is set.
- `_rw_move` gets a column `method`, which replaces `_MOVE_METHOD` and `weak` in `_NEW`, `_GONE` and `_write`.
- `CHUNK` counts groups. Log text: `B5d works per recording and side`.

- [ ] **Step 4: The readers of the method**

- `WEAK_METHODS` in `catalogue/web/queries/works.py` gets `"disc_side_weak"`.
- `catalogue/quality_sample/rows.py`: `"disc_side": "Taken from a copy of the same disc: same side, same title."` and `"disc_side_weak": "Taken from a copy of the same disc, itself matched without the composer."`

- [ ] **Step 5: Run** in Docker `works/test_recording_works.py`, `works/test_work_evaluate.py` and the tests of the work page in `web/`. Expected: PASS; in the old tests only the renamed count changes.

- [ ] **Step 6: Commit** "Unite the works of a disc side as of a recording".

---

### Task 4: The build order

**Files:**
- Create: `rebuild/stage_b_disc_sides.py` (B5b and B5c)
- Rename: `rebuild/stage_b_recording_works.py` to `rebuild/stage_b_side_works.py`, `run_recording_works` to `run_side_works` (B5d); the test file likewise
- Modify: `rebuild/build.py`, `tests/rebuild_helpers.py`, `.github/workflows/catalogue-job.yml:156`, `docs/pipeline.md`, `docs/data-model.md`, `docs/operations.md:51`
- Test: `tests/rebuild/test_build.py`, `tests/rebuild/test_stage_b_disc_sides.py` (new), `tests/rebuild/test_stage_b_side_works.py`, `tests/unit/test_deploy_workflows.py`

**Interfaces:**
- Consumes: `write_sides`, `link_by_side`, `unite_works`.
- Produces: `run_disc_sides(conn) -> dict[str, int]`; `run_side_persons(conn) -> dict[str, int]` with the keys `links, changed, cleared`; `run_side_works(conn) -> dict[str, int]` with the keys `links, changed, emptied`; `build_through` stages `"b5b"`, `"b5c"`, `"b5d"` instead of `"b4b"`.

- [ ] **Step 1: Write the failing tests**

- `test_build.py`: replace `test_the_works_of_a_recording_are_united_after_the_merges` by `test_copies_are_read_after_the_discs`: `STEPS[STEPS.index("B4"):STEPS.index("B6") + 1] == ("B4", "B5", "B5b", "B5c", "B5d", "B6")`.
- `test_stage_b_disc_sides.py`: build through `b5`, plant two records on one disc side, one with an authority composer and a work, the other with the bare surname and no recording. After `run_disc_sides`, `run_side_persons` and `run_side_works` the second has the person and the work. A second run of all three changes nothing.
- `test_stage_b_side_works.py`: the existing test, built through `b5`.

- [ ] **Step 2: Implement** the steps, `STEPS` and the workflow's step pattern (`B5b|B5c|B5d` instead of `B4b`).

- [ ] **Step 3: Run** `.venv/Scripts/pytest tests/unit/test_deploy_workflows.py`, and in Docker `tests/rebuild/test_build.py`, both stage tests and `tests/integration/catalogue/test_pipeline.py`. Expected: PASS.

- [ ] **Step 4: Update the docs**

- `docs/pipeline.md`: the rows `B5b`, `B5c`, `B5d` instead of `B4b`, and a short section "Why this order" with the table "Who reads what" of the spec.
- `docs/data-model.md`: the table, both new work methods and the person method.
- `docs/operations.md`: the parts of a staging build. A build started before this change cannot be resumed.

- [ ] **Step 5: Commit** "Read the copies of a disc after the disc merge".

---

### Task 5: The rule lab

**Files:**
- Create: `rebuild/lab/sides.py`, `rebuild/lab/works.py`
- Modify: `rebuild/lab/export.py` (`TABLES`), `rebuild/lab/rules.py`, `rebuild/lab/persons.py`, `rebuild/cli.py` (`MODULES`), `docs/pipeline.md` ("Rule lab"), `AGENTS.md:34` (name `lab-works`)
- Test: `tests/unit/test_lab_rules.py`, `tests/rebuild/test_lab_export.py`, `tests/rebuild/test_lab_persons.py`, `tests/rebuild/test_lab_works.py` (new)

**Interfaces:**
- Consumes: `sides_of_discs`, `disc_side_links.decide`, `decide_group`, `group_ids`, `WorkCatalogue`, `MOVED_METHODS`.
- Produces:
  - Export columns: `mention.confirmed` (`link_status = 'confirmed'`, false when null); `mention_work.confidence, side_uncertain, title_kind`; `work.title, composer_key, catalogue_no, work_type`; table `work_relation(child, parent)` for `part_of`, ordered on reading as in `WorkCatalogue`. `FORMAT` stays 1, because `require` refuses older exports by their columns.
  - `rebuild/lab/sides.py`: `load_sides(export: Export, discs: Path) -> dict[str, int]` creates the DuckDB table `lab_side(mention_id, side_id, how)` from a `lab-discs` run on the same export, with `merged_recording_id`.
  - `lab-persons ... --discs RUN`: `Side` gets `copies: dict[int, set[str]] = {}`; `Rule("disc_side", "B5c", ("disc_side",), _by_copy, lambda credit, side: None if side.copies else ())` is the last rule. Without `--discs` it finds nothing.
  - `lab-works EXPORT --out DIR [--discs RUN] [--old DIR] [--seed N]`: writes `moves.parquet` (`mention_id, from_work, to_work, how, evidence_mention, method, side_how`), `run.json` with `"command": "lab-works"`, `report.md` and `review.csv`.

- [ ] **Step 1: Write the failing tests**

- `test_lab_rules.py`: the steps are now `["B2", "B2b", "B3b", "B3c", "B5c"]`; a rule test for `disc_side` with and without copies.
- `test_lab_persons.py` and `test_lab_works.py`, on the pattern of `test_lab_equals_build`: build the fixtures through `b5d` with the planted entries of Task 4, export, run `lab-discs`, then the lab. The `disc_side` person links and all moved work links equal the build's.
- `test_lab_works.py::test_without_discs_only_recordings_count`: no move has a side method.
- `test_lab_export.py`: the new columns and `work_relation` hold the values of the database.

- [ ] **Step 2: Implement.** The work links start from the state before any move: reuse the `undone` logic of `_WORKS` in `rebuild/lab/persons.py` as one shared SQL with `MOVED_METHODS`. Composer keys: `composer_key` over the credited name and the person's name, the latter not for links in `NOT_FED`, as in `side_credits`.

The report of `lab-works` holds: groups split before and after; moves by method, evidence and side (`matrix`, `title`); moves from local to authority and from no composer to one; held entries by reason; gained, changed and lost moves against `--old`. `review.csv` draws 100 of the moves that `--old` does not have, 50 of them with `side_how = 'title'`, with the columns `REVIEW_COLUMNS` of `recording_works` plus `side_how`.

- [ ] **Step 3: Run** the four test files. Expected: PASS. **Commit** "Measure the copies of a disc in the rule lab".

- [ ] **Step 4: Export build 22 again** (reads for about 6 minutes; first check `pg_stat_activity` for long queries and `df -h /c /d`): `lab-export D:/catalogue-data/lab/works`. Below, `X` is `D:/catalogue-data/lab/works/build-22` and `RUNS` is `D:/catalogue-data/lab/works/runs`.

- [ ] **Step 5: Measure**, one run after the other:

```
python -m rebuild lab-discs   X --out RUNS/discs
python -m rebuild lab-persons X --out RUNS/persons-old
python -m rebuild lab-persons X --out RUNS/persons-new --discs RUNS/discs --old RUNS/persons-old
python -m rebuild lab-works   X --out RUNS/works-old
python -m rebuild lab-works   X --out RUNS/works-new --discs RUNS/discs --old RUNS/works-old
```

Check, and explain every clear difference before going on:

| Check | Expected |
|---|---|
| discs | 688,835, as `lab/discs/runs/sides-254-reviewed` |
| `works-old` against the build | exactly the moved links of build 22 |
| persons gained / changed / lost | about 7,500 / 0 / 0 |
| works, new moves | about 25,000 |
| groups with alike titles on different works | from about 23,700 to about 2,100 |

- [ ] **Step 6: Repeat both controls** with the final side function: adapt `persons_control.py` and `works_control.py` in `D:\catalogue-data\agent-scratch-2026-12-31-issue-381\` to read the new `lab_side`. Expected: at most 1.0 % wrong persons, and works of an uncredited composer at about 0.8 % (matrix) and at most 3 % (title). Above 3 %, stop and report to the owner.

- [ ] **Step 7: Runtime in PostgreSQL**, dry runs that roll back: `python -m catalogue.disc_side_links --dry-run --sample 10000` and `python -m catalogue.works.recording_works --dry-run --sample 10000`. Extrapolate loading and deciding separately to 94,554 discs and to the groups of `works-new`. Expected together: below 10 minutes more than B4b today. Put the numbers into the table of `docs/pipeline.md`.

---

### Task 6: Check, review, merge

- [ ] **Step 1: Agent check.** One fresh agent for persons and one for works, neither of which worked on the rule. Each gets the 100 rows of its `review.csv` and the raw records (`source_record.payload` of both entries, read-only, `statement_timeout = '60s'`), not the rule's reasons. Verdict per row: right, wrong, cannot tell, with the quote that decides it. Limit: at most 3 wrong in each. Above it, find the common cause and go back to the task that owns it; if the cause is the title match, propose to the owner to leave title sides out of B5d.

- [ ] **Step 2: Write the results** into the spec (section "Result of the rule lab") and as a comment on #381: gained, changed, lost, controls, verdicts, expected runtime, and what the next build should show.

- [ ] **Step 3: Review.** `superpowers:requesting-code-review` with a fresh reviewer over the whole branch. Fixes get only the tests they touch.

- [ ] **Step 4: Pull request** with `Refs #381`, not `Closes`: the build is still missing. Green CI is the full suite.

- [ ] **Step 5: After the merge**, ask the owner for the next full build (about 2.5 hours; `df -h /c` must show at least 12 GB free). It covers #380, #254 and #381 together. Then: the checklist in `docs/pipeline.md`, the same discs as `RUNS/discs`, at most 154 minutes without B2b, and the table of the issue repeated on that build in a comment on #381.
