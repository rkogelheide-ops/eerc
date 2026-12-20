# Stable public IDs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Discs, recordings, persons and works keep their public ID from one build of the catalogue to the next. Vanished IDs redirect or answer 410.

**Architecture:** A registry in schema `core` (per scope: `all` or a sample's name) holds every public ID. A new build step `ids` after B5 matches the build's groups with the IDs live today, first by anchor and then by shared members (natural keys, read from schema `live`). It writes the registry IDs into the build's keys, the redirects and `id_gone`, and leaves a registry plan. `swap()` applies the plan when the build goes live. Build sequences start above the high-water mark, so renumbering never collides.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL, Flask (website), pytest, Babel.

**Spec:** `docs/superpowers/specs/2026-12-20-stable-ids-design.md`. Read it first; this plan does not repeat its reasoning. Issue #199.

## Global Constraints

- Project language English (code, comments, commits, docs). Commits end with `Refs #199` and the `Co-Authored-By` line.
- Migrations change the schema only: no data in `022_id_gone.sql`.
- Tests run in Docker: `docker compose run --rm test pytest <path> -q`. In a parallel session or worktree use `docker compose -p eerc-<name> run --rm test ...`. Do not start the full suite while a local catalogue build runs (ask the owner).
- Never touch the volume `eerc_db-data`. No full build on the local `catalogue` database without the owner's OK.
- Kinds and their tables: `disc` (`disc`, `disc_redirect`), `recording` (`recording`, `recording_redirect`), `person` (`person`, `person_redirect`), `work` (`work`, `work_redirect`).
- Natural keys from `rebuild/keys.py` (`RECORD_KEY_SQL`, `MENTION_N_SQL`); credit key `"<mention key>/<position>"`.
- Pair rule (spec, step 3): a pair qualifies if it is an anchor pair, or if shared > old_size / 2 or shared > new_size / 2. Order: anchor first, then shared descending, then old ID ascending, then new ID ascending.
- 410 copy: title "Entry removed", message "This entry was removed from the catalogue. Try the search or go to the start page." German: "Eintrag entfernt", "Dieser Eintrag wurde aus dem Katalog entfernt. Versuchen Sie die Suche oder gehen Sie zur Startseite." Match the German 404 text's form of address if it differs.

## Review Focus

1. **The website during a build.** `live` keeps serving unchanged while step `ids` reads it. Step `ids` only reads `live` and never writes it (Task 4 test: `live` row counts unchanged).
2. **A build resumed after `ids`.** `--resume` must not run the matching twice or rewrite the plan. Covered by the step being recorded in `build_state` (Task 4 test: resume after `ids`).
3. **A merge in the new build.** Two old persons that now share one authority ID: the older number stays, the other redirects (Task 2 unit test, Task 4 integration via the redirect table).
4. **A build that is never swapped.** The registry and `id_state` stay unchanged, and the next build of the scope replaces the plan (Task 5 test).
5. **A full build while a sample is live.** Step `ids` refuses with "swap a full build back first" (Task 4 test).

---

### Task 1: Measure the matching join on full data (read-only)

The owner was promised a runtime measurement first. Measure the most expensive parts of step `ids` on the real full catalogue before anything is built: the credit-key join between `live` and `previous` (local builds 13 and 12) and the update throughput.

**Files:**
- Create: `C:\Users\Ralph\AppData\Local\Temp\claude\s\040648404366\scratchpad\ids_measure.sql` (scratch, not committed)

- [ ] **Step 1: Check that nothing else runs.** `docker compose exec -T db psql -U eerc -d catalogue -c "select pid, now()-query_start, left(query,60) from pg_stat_activity where state='active' and pid<>pg_backend_pid()"`. Expected: no rows. If there are rows, stop and ask the owner.
- [ ] **Step 2: Time the person member join.** Write the query that counts shared credits per (previous person, live person). Credit key = record key || '#' || mention n || '/' || position in both schemas. Group by both person IDs. Run it with `set statement_timeout = '15min'` and `\timing`. Do the same for discs (record keys) and recordings (mention keys).
- [ ] **Step 3: Time the update throughput** without touching `live`/`previous`. In schema `scratch_ids` (`create table scratch_ids.mp as select * from live.mention_person`), time `update scratch_ids.mp set person_id = person_id + 0`, then `drop schema scratch_ids cascade`. Before creating the copy, check free space with `df` in the db container (memory: C: disk nearly full). Skip this step if fewer than 5 GB are free, and say so.
- [ ] **Step 4: Report.** Post the timings as a comment on #199 (`gh issue comment 199 -R rkogelheide-ops/eerc --body-file ...`) with the extrapolated time of step `ids` for a full build: the sum of all kinds' joins plus updates. Staging uses a factor of 2–5. If the estimate is above 30 min for one staging job part, stop and tell the owner before Task 4 (splitting by kind would then become part of Task 4).

### Task 2: The assignment function

**Files:**
- Create: `rebuild/ids_match.py`
- Test: `tests/rebuild/test_ids_match.py` (pure unit tests, no database fixture)

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class Pair:
      old: int        # registry ID, active today
      new: int        # build ID of a public group
      anchor: bool
      shared: int     # members both hold (0 for an anchor pair without shared members)

  @dataclass
  class Assignment:
      carried: dict[int, int]     # new build ID -> old registry ID
      by_anchor: set[int]         # new build IDs carried through an anchor pair
      redirects: dict[int, int]   # old registry ID -> new build ID (unresolved; caller maps via carried)
      gone: set[int]              # old registry IDs without any shared member

      def final_id(self, new: int) -> int: ...   # carried.get(new, new)

  def assign(pairs: Iterable[Pair], old_ids: Iterable[int], old_size: Mapping[int, int],
             new_size: Mapping[int, int]) -> Assignment
  ```

- [ ] **Step 1: Write the failing tests** in `tests/rebuild/test_ids_match.py`:
  - `test_identical_groups_keep_their_ids`: pairs (1→101, shared 3), (2→102, shared 1), sizes equal. Expect `carried == {101: 1, 102: 2}`, no redirects, no gone.
  - `test_a_group_that_lost_one_of_ten_members_keeps_its_id`: old 1 size 10, new 101 size 9, shared 9. Expect `carried == {101: 1}`.
  - `test_split_larger_part_keeps_the_id_smaller_redirects_nothing`: old 1 size 10, new 101 (shared 7, size 7), new 102 (shared 3, size 3). Expect `carried == {101: 1}`, and 102 not in carried. 102 is a new group (shared 3 is all of 102, so the pair qualifies, but old 1 is already taken).
  - `test_merge_older_number_wins_other_redirects`: old 1 (size 4) and old 2 (size 4), new 101 size 8, shared 4 each. Expect `carried == {101: 1}`, `redirects == {2: 101}`.
  - `test_anchor_beats_overlap`: pairs (1→101 anchor, shared 0) and (2→101 shared 5, old 2 size 5). Expect `carried[101] == 1`, `redirects == {2: 101}`, `101 in by_anchor`.
  - `test_overlap_below_half_does_not_carry`: old 1 size 10, new 101 size 10, shared 4. Expect `carried == {}`, `redirects == {1: 101}`.
  - `test_old_id_without_shared_members_is_gone`: `old_ids=[1]`, no pairs. Expect `gone == {1}`.
  - `test_redirect_goes_to_most_shared_then_lowest_id`: old 1 (size 10) unassigned through other pairs, shared 3 with 105 and 3 with 104. Expect `redirects[1] == 104`.
- [ ] **Step 2: Run them, expect FAIL** (`ModuleNotFoundError: rebuild.ids_match`). Run: `docker compose run --rm test pytest tests/rebuild/test_ids_match.py -q`.
- [ ] **Step 3: Implement `assign` in `rebuild/ids_match.py`.** Filter the qualifying pairs (Global Constraints, pair rule), sort them in the given order and assign greedily one to one. Then, for every old ID left over: if it has any pair with shared > 0, redirect it to the new ID with the most shared members (ties: lowest new ID); otherwise it is gone. A module docstring states the rule in two lines and points to the spec.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `Add the ID assignment for stable public IDs` + `Refs #199`.

### Task 3: Registry, build marker, sequences and first registration

**Files:**
- Create: `rebuild/ids.py` (registry part; Task 4 adds the step to the same module)
- Modify: `rebuild/db.py` (`create_build_schema`)
- Modify: `rebuild/build.py` (pass the scope)
- Test: `tests/rebuild/test_ids.py`

**Interfaces:**
- Produces in `rebuild/ids.py`:
  - `KINDS = ("disc", "recording", "person", "work")` and `REDIRECT = {"disc": "disc_redirect", ...}`.
  - `ensure_registry(conn) -> None`: DDL of `core.id_registry`, `core.id_counter`, `core.id_state` and `core.id_plan`, exactly as in the spec ("Where the IDs live"). `create ... if not exists`.
  - `live_build(conn) -> tuple[str, int] | None`: `(scope, build)` from `live.build_info`; `("all", 0)` if `live` exists without `build_info`; `None` without `live`.
  - `public_ids_sql(kind: str, schema: str) -> str`: selects `id` of the kind's table in `schema` where the id is not an `old_id` of the schema's redirect table.
  - `seed_registry(conn, scope: str) -> dict[str, int]`: if the scope has no rows in `core.id_registry` and `live_build(conn)` has the same scope, register every public ID of `live` (`first_build = last_build =` live's build) and set `id_state`. In any case, set `id_counter` for every kind to max(registry max, live's max id of the table if same scope) + 1, at least 1. Returns registered counts per kind. Idempotent.
  - `start_sequences(conn, schema: str, scope: str) -> None`: `setval(pg_get_serial_sequence('<schema>.<table>', 'id'), next_id, false)` for every kind.
- Modifies: `create_build_schema(url: str, n: int, scope: str = "all") -> str` creates `build_info (scope text not null, build int not null)` with one row in the new schema, then calls `ensure_registry`, `seed_registry` and `start_sequences`. `build()` passes `scope = stem` (`"all"` or the sample's stem).

- [ ] **Step 1: Write the failing tests** in `tests/rebuild/test_ids.py` (fixture `rebuild_url`):
  - `test_a_new_build_schema_knows_its_build`: `create_build_schema(url, 3, "s1")`, then `select scope, build from build_3.build_info` gives `("s1", 3)`.
  - `test_first_build_without_live_starts_counters_at_one`: after `create_build_schema(url, 1)`, `core.id_counter` holds `next_id = 1` for all four kinds and `core.id_registry` is empty.
  - `test_first_registration_keeps_the_live_ids`: `build_through(url, "b5", n=1)`, swap it, then `create_build_schema(url, 2)`. Expect: the registry's `disc` IDs equal the public disc IDs of `live` (`public_ids_sql`), `id_state` for `all` is 1, and `nextval` of `build_2.disc`'s sequence is greater than live's max disc id.
  - `test_a_live_schema_without_build_info_counts_as_full_build_0`: drop `live.build_info` after the swap, then `create_build_schema(url, 2)`. The registry rows have `first_build = 0`.
  - `test_a_sample_scope_does_not_register_a_full_live`: live is scope `all`; `create_build_schema(url, 2, "s1")` registers nothing for `s1`.
- [ ] **Step 2: Run, expect FAIL.** Run: `docker compose run --rm test pytest tests/rebuild/test_ids.py -q`.
- [ ] **Step 3: Implement** the interfaces above. `create_build_schema` keeps raising "use a new build number" for an existing schema.
- [ ] **Step 4: Run the new tests and the existing rebuild tests, expect PASS.** Run: `docker compose run --rm test pytest tests/rebuild -q`. `test_full_build_on_fixtures_has_no_unexplained_deviation` compares groups, not IDs, so it stays green.
- [ ] **Step 5: Commit** `Keep an ID registry and start build sequences above it` + `Refs #199`.

### Task 4: Step `ids`: match, renumber, redirect, plan, report

**Files:**
- Modify: `rebuild/ids.py` (the step)
- Create: `catalogue/db/migrations/022_id_gone.sql`
- Modify: `rebuild/build.py` (`STEPS`, `steps`, `_rows`)
- Test: `tests/rebuild/test_ids.py`, `tests/rebuild/test_build.py` (STEPS order)

**Interfaces:**
- Consumes: `assign`, `Pair`, `Assignment` (Task 2); `ensure_registry`, `live_build`, `public_ids_sql`, `KINDS`, `REDIRECT` (Task 3).
- Produces in `rebuild/ids.py`:
  - `member_pairs(conn, kind: str, scope: str) -> tuple[list[Pair], dict[int, int], dict[int, int]]`: pairs with `shared > 0` between the scope's active registry IDs (in `live`) and the build's public groups (current search_path), plus old and new member counts. Members per kind as in the spec (step 1).
  - `anchor_pairs(conn, kind: str, scope: str) -> list[Pair]`: as in the spec (step 2). Persons: equal value in any of gnd, wikidata, bnf, discogs, sbn, viaf, musicbrainz, or a shared element of isni. Discs: none.
  - `renumber(conn, kind: str, mapping: dict[int, int]) -> int`: rows updated. It finds the referencing columns in `pg_constraint` (foreign keys in the build schema pointing at the kind's table) plus this fixed list without foreign keys: `<kind>_redirect.old_id`, `person_conflict.person_ids` (array), `link_decision.recording_id`, `work_link_decision.work_id`, `work_recheck.work_ids` (array). It drops those foreign keys (`pg_get_constraintdef` saved first), updates the primary key and every column through a temporary mapping table, and creates the foreign keys again.
  - `run_ids(conn, scope: str, build: int) -> dict`: the step. It refuses (`RuntimeError`) a schema without `build_info` ("start a new build number") and a full build whose `live` is a sample ("swap a full build back first"). It logs a warning if `live_build` differs from `id_state`. Per kind: pairs → `assign` → `renumber` → redirects (this build's plus the registry's, chains resolved; a chain ending at a gone ID makes the old ID gone) → `id_gone` rows (every gone ID of the scope so far) → `core.id_plan` rows (replace the scope's plan) → `id_counter` to the build's max id + 1. It returns per kind `{groups, by_anchor, by_members, new, redirected, gone, carry_over}`, with `carry_over` = carried / active IDs before (1.0 without any).
- Migration `022_id_gone.sql`: `create table id_gone (kind text not null, id bigint not null, primary key (kind, id));`
- `STEPS = ("read", "A", "B1", "B2", "B3", "B4", "B5", "ids", "indexes", "figures", "prerender")`. The `ids` entry is `in_schema(lambda conn: run_ids(conn, scope, n))`. `_rows` counts the sum of `groups`.

- [ ] **Step 1: Write the failing tests** in `tests/rebuild/test_ids.py`:
  - `test_two_builds_from_the_same_data_give_equal_ids`: `build(url, sample, 1, ...)`, then `build(url, sample, 2, ...)` (same sample, same `scope`). The snapshot groups of `live` after build 2 equal those after build 1, IDs included (compare `snapshot(conn).groups` for kinds `disc`, `recording`, `works`, `person`). `result["steps"]["ids"]` has `carry_over == 1.0`, `new == 0` and `gone == 0` for every kind.
  - `test_a_vanished_record_keeps_the_other_ids_and_redirects_its_disc`: build 1 on the fixture sample, build 2 on the sample without one record that has its own disc and shares its recording with no one. In `live` after build 2, every other disc ID is unchanged. The removed record's disc ID is in `id_gone` (no shared members) or in `disc_redirect`. `carry_over` for disc < 1.0.
  - `test_a_redirect_survives_the_next_build`: after the build-2 case above, build 3 on the same reduced sample keeps the `disc_redirect` / `id_gone` row of that ID.
  - `test_ids_refuses_a_full_build_while_a_sample_is_live`: swap a build of scope `s1`, then `run_ids` for scope `all` raises `RuntimeError` matching "swap a full build back first".
  - `test_ids_does_not_write_live`: the row counts of `live.disc`, `live.mention_person` and `live.disc_redirect` are equal before and after `run_ids` of the next build.
  - `test_resume_after_ids_keeps_the_plan`: build with `until="ids"`, read `core.id_plan`, resume to the end; the plan rows applied by the swap equal the ones read (registry rows with `last_build = n`).
  - In `tests/rebuild/test_build.py`, update any assertion on `STEPS` if one breaks.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** the migration, `member_pairs`, `anchor_pairs`, `renumber`, `run_ids` and the `build.py` wiring. Log progress with `catalogue.progress.Progress` per kind (done kinds of 4, and pairs read for the person kind).
- [ ] **Step 4: Run** `docker compose run --rm test pytest tests/rebuild tests/integration/catalogue/test_migrations.py -q`, expect PASS. (Task 5 makes the plan reach the registry. Until then the swap-dependent assertions of the first test may be marked `xfail` with reason "plan applied in Task 5". Remove the mark in Task 5.)
- [ ] **Step 5: Commit** `Add build step ids: carry public IDs over from the live build` + `Refs #199`.

### Task 5: The swap applies the registry plan

**Files:**
- Modify: `rebuild/ids.py` (`apply_plan`)
- Modify: `rebuild/db.py` (`swap`)
- Test: `tests/rebuild/test_ids.py`

**Interfaces:**
- Produces: `apply_plan(conn, scope: str, build: int) -> int` (registry rows changed): applies `core.id_plan` of (scope, build) to `core.id_registry` as in the spec (step 9), sets `core.id_state`, deletes the applied plan. `swap(url, schema)` reads `build_info` of `schema` and calls `apply_plan` inside its existing transaction, before the renames. A schema without `build_info` swaps as before and does not touch the registry.

- [ ] **Step 1: Write the failing tests:**
  - `test_registry_changes_only_when_the_build_goes_live`: build 2 with `until="prerender"` (not swapped): `core.id_state` for `all` is still 1, and `core.id_registry` has no row with `last_build = 2`. After `swap(url, "build_2")`, `id_state` is 2.
  - `test_an_abandoned_build_leaves_no_plan_behind_its_successor`: build 2 until `ids`, then a full build 3. After the swap of 3, `core.id_plan` has no row of build 2 and `id_state` is 3.
  - Remove the `xfail` marks from Task 4.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** `apply_plan` and the call in `swap`.
- [ ] **Step 4: Run** `docker compose run --rm test pytest tests/rebuild -q`, expect PASS.
- [ ] **Step 5: Commit** `Apply the ID registry plan when a build goes live` + `Refs #199`.

### Task 6: Website answers 410 for gone IDs

**Files:**
- Modify: `catalogue/web/queries/common.py` (`is_gone`)
- Modify: `catalogue/web/views.py` (recording, disc, person, work views; a 410 handler next to `not_found`)
- Modify: `catalogue/web/translations/de/LC_MESSAGES/messages.po` (+ compiled `messages.mo`)
- Test: `tests/integration/catalogue/web/test_web_disc_page.py` (and one each for the person, work and recording pages, in their test files)

**Interfaces:**
- Produces: `is_gone(conn, kind: str, id: int) -> bool` (`select 1 from id_gone where kind = %s and id = %s`).
- In each of the four views: where the page is `None` today (`abort(404)`), call `abort(410)` instead if `is_gone(conn, <kind>, final)`. `@bp.app_errorhandler(410)` renders `error.html` with the 410 copy (Global Constraints) and status 410, using the same language handling as `not_found`.

- [ ] **Step 1: Write the failing tests:** `test_gone_disc_answers_410`: insert `('disc', 999999)` into `id_gone`, `web.get("/en/disc/999999")` gives 410 and the body contains "This entry was removed from the catalogue". `test_unknown_disc_is_still_404`: the existing 404 test stays. Same pair for person, work and recording (410 only).
- [ ] **Step 2: Run, expect FAIL.** Run: `docker compose run --rm test pytest tests/integration/catalogue/web -q -k "gone or 404"`.
- [ ] **Step 3: Implement**, then extract, translate and compile the strings with the three Babel commands from README "Translations" (fill the German entries between `update` and `compile`).
- [ ] **Step 4: Run** `docker compose run --rm test pytest tests/integration/catalogue/web tests/unit/catalogue/web -q`, expect PASS (including the test that every string has a German translation).
- [ ] **Step 5: Commit** `Answer 410 for catalogue IDs that were removed` + `Refs #199`.

### Task 7: Runtime on a sample, docs, full check

**Files:**
- Modify: `docs/operations.md` (section "Build the catalogue")

- [ ] **Step 1: Measure on a sample.** Run two builds in a row of a sample of about 10,000 records in a test database on the local server: `REBUILD_DATABASE_URL=postgresql://eerc:dev-password@db:5432/catalogue_test` in the `catalogue` container, with sample files from `/data/rebuild/samples/`. Ask the owner first: it uses the local db server. Note step `ids`'s seconds and rows from both results, extrapolate to all data, and compare with Task 1.
- [ ] **Step 2: Document** in `docs/operations.md`, "Build the catalogue": the registry (`core.id_*`, per environment and scope), what step `ids` reports and where (result JSON, log), the rollback warning, and that a build schema from before this change must be started with a new number. Spell out the consequence for the first staging build after the merge: it registers today's staging IDs.
- [ ] **Step 3: Run the whole suite** `docker compose run --rm test` (only if no local build runs; ask otherwise). Expected: all green.
- [ ] **Step 4: Comment on #199** with the sample timings, the extrapolation and the carry-over figures of the sample's second build.
- [ ] **Step 5: Commit** `Document the ID registry in the build runbook` + `Refs #199`. Open the pull request with `Closes #199` once the owner has seen the numbers.
