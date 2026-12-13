# Discogs sides Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every Discogs release yields one mention per disc side with that side's title and track credits, and the stored data is converted by a resumable job.

**Architecture:** `catalogue/importers/discogs.py` learns more side descriptions and splits releases by track positions. A migration makes a mention unique per (record, matrix value, side) and adds `side_uncertain` plus a `work_recheck` table. A new job `rederive-sides` rewrites the mentions of changed Discogs records with the import's own code and leaves notes in `work_recheck`, which `build-works` uses to re-cluster and redirect local works.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL 17, pytest in Docker.

**Spec:** `docs/superpowers/specs/2026-12-13-discogs-sides-design.md` (issue #77)

## Global Constraints

- Every commit message names the issue: a line `Refs #77`, and ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Code, comments and docs in English.
- Migrations change the schema only, no data backfill; add first, remove later, so code from before the migration keeps working.
- Tests run in this worktree under their own Compose project: `docker compose -p eerc-discogs-sides-77 run --rm test pytest <path> -q` (never `down -v`, never touch the volume `eerc_db-data`). No Docker test suite while a job `eerc-catalogue-run-*` is running.
- Never start a full run on the local `catalogue` database without the owner's OK; check `pg_stat_activity` before any run on it.
- Order rule (owner decision, 2026-12-13): side-less matrix values go to the track sides in order only when their number equals the number of track sides; such mentions get `side_uncertain = true`.
- Guard: no split when the number of track sides exceeds `2 * max(1, sum(formats[].qty))`.
- A mention without a matrix value has `matrix_raw = ''`, never an invented value.

## Review Focus

- A release whose identifiers name sides A and B but whose tracks also have side C (album side missing a value): C gets an empty-matrix mention, A and B keep their values. Test in Task 2.
- Two empty-matrix side mentions of one record must not be folded by `_merge_equal_keys` (both have `matrix_raw = ''`, neither key is linkable). Test in Task 2.
- A record re-derived twice: the second run of `rederive-sides` writes nothing, also for records whose credits were linked by name in between (stored rows compare through `_stored_rows`). Test in Task 5.
- Digit positions that number tracks ("1", "2", "3", "4" on a single disc): the guard keeps the release unsplit. Test in Task 2.
- A local work that kept its key after the rewrite keeps its ID and is not redirected. Test in Task 6.

---

### Task 1: Side descriptions

**Files:**
- Modify: `catalogue/importers/discogs.py` (`SIDE_PATTERNS`, `side_of`)
- Test: `tests/unit/catalogue/test_discogs_importer.py`

**Interfaces:**
- Produces: `side_of(desc: str | None) -> tuple[str | None, str]` (unchanged signature) and `side_token(position: str) -> str | None` (leading side token of a track position, upper case: `"A1" -> "A"`, `"AA" -> "AA"`, `"2" -> "2"`, `"10" -> "10"`, `"" -> None`).

- [ ] **Step 1: Write the failing tests**

```python
def test_side_of_more_forms():
    assert side_of("Runout side-A")[0] == "A"
    assert side_of("A label")[0] == "A"
    assert side_of("Etching A")[0] == "A"
    assert side_of("A stamped")[0] == "A"
    assert side_of("Stamped Runout B")[0] == "B"
    assert side_of("Runout A")[0] == "A"
    assert side_of("Stamped Runout A (under label)")[0] == "A"
    assert side_of("Α-side label")[0] == "A"            # Greek Alpha
    assert side_of("В")[0] == "B"                       # Cyrillic Ve looks like B
    assert side_of("Side В runout - stamped")[0] == "B"
    assert side_of("F label")[0] == "F"
    assert side_of("Stamped Runout E")[0] == "E"

def test_side_of_words_without_side():
    for desc in ("Etched", "Runout", "Stamped", "Label", "Matrix", "Runout (variant 2)"):
        assert side_of(desc)[0] is None, desc

def test_side_of_kind_unchanged():
    assert side_of("Runout A") == ("A", "runout")
    assert side_of("A label") == ("A", "label")

def test_side_token():
    assert [side_token(p) for p in ("A1", "AA", "b2", "2", "10", "", "1-2")] == ["A", "AA", "B", "2", "10", None, "1"]
```

Keep `test_side_of` as it is: every existing assertion must still hold.

- [ ] **Step 2: Run and see them fail**

Run: `docker compose -p eerc-discogs-sides-77 run --rm test pytest tests/unit/catalogue/test_discogs_importer.py -q`
Expected: FAIL (`side_token` not defined; new forms return `None`).

- [ ] **Step 3: Implement**

In `side_of`, first translate look-alike letters (Cyrillic А В С Е Н and Greek Α Β Ε Η → Latin A B C E H) with `str.translate`, then try the existing patterns, then a standalone token: a 1-2 letter or 1-2 digit token that is the whole description, or stands at the start or end next to a descriptive word (`runout|run-out|stamped|etched|etching|label|side|matrix`, hyphen allowed: `side-A`). "Runout (variant 2)": a digit inside brackets is not a side. `side_token` uses the same token rule as `_on_side`; make `_on_side` use `side_token(position) == side`.

- [ ] **Step 4: Run the tests, all pass**

Same command. Expected: PASS, including the old `test_side_of` and the king release test.

- [ ] **Step 5: Commit** — `Read more Discogs side descriptions` + `Refs #77`.

### Task 2: One mention per track side

**Files:**
- Modify: `catalogue/importers/model.py` (`MentionData`), `catalogue/importers/discogs.py` (`derive`), `catalogue/importers/flow.py` (`_merge_equal_keys`)
- Test: `tests/unit/catalogue/test_discogs_importer.py`, `tests/unit/catalogue/test_import_flow_unit.py` (create if no unit test of `_merge_equal_keys` exists; otherwise add to it)

**Interfaces:**
- Consumes: `side_token` (Task 1).
- Produces: `MentionData.side_uncertain: bool = False`; `discogs.track_sides(payload: dict) -> list[str]` (side tokens of the track positions in order of first appearance, positions without a token ignored); `derive()` output as below.

Rules in `derive(payload)` (spec, "Side parsing"):
1. Identifiers with a side: grouped by side as today.
2. No identifier with a side, side-less values, `len(values) == len(track_sides)` and `len(track_sides) >= 2`: value n goes to side n, `side_uncertain=True`, title and credits of that side's tracks.
3. No matrix identifier at all and `len(track_sides) >= 2`: one mention per side, `matrix_raw=""`.
4. After 1: every track side without a mention gets one with `matrix_raw=""`; side-less values of such a release stay one mention each as today.
5. Guard: `len(track_sides) > 2 * max(1, sum of int(formats[].qty))` → rules 2-4 do not apply (today's behaviour).
6. Otherwise today's behaviour (one mention, release title, release credits).

The dedup `used` set in `derive()` and the `raws` set in `_merge_equal_keys` key on `(matrix_raw, side)`, not on `matrix_raw`.

- [ ] **Step 1: Write the failing tests** (build payloads inline with a helper `release(identifiers, tracks, qty=1)` that fills `id`, `title="A / B"`, `labels`, `artists=[]`, `extraartists=[]`, `formats=[{"qty": str(qty)}]`)

```python
def track(pos, title, writer=None):
    extra = [{"name": writer, "role": "Written-By", "id": 9}] if writer else []
    return {"position": pos, "title": title, "extraartists": extra}

def test_no_matrix_splits_by_tracks():
    a, b = discogs.derive(release([], [track("A", "Divoké Husy", "Josef Tichý"), track("B", "Snubní Prstýnek", "Jaromír Vejvoda")]))
    assert (a.side, a.matrix_raw, a.title, a.side_uncertain) == ("A", "", "Divoké Husy", False)
    assert (b.side, b.title) == ("B", "Snubní Prstýnek")
    assert [p.name_as_credited for p in a.persons] == ["Josef Tichý"]
    assert [p.name_as_credited for p in b.persons] == ["Jaromír Vejvoda"]

def test_sideless_values_assigned_in_order():
    ids = [{"type": "Matrix / Runout", "desc": "", "value": "CL 8231"}, {"type": "Matrix / Runout", "value": "CL 8233"}]
    a, b = discogs.derive(release(ids, [track("A", "One"), track("B", "Two")]))
    assert (a.side, a.matrix_raw, a.title, a.side_uncertain) == ("A", "CL 8231", "One", True)
    assert (b.side, b.matrix_raw, b.title, b.side_uncertain) == ("B", "CL 8233", "Two", True)

def test_sideless_values_count_mismatch_stays_as_today():
    ids = [{"type": "Matrix / Runout", "value": v} for v in ("X 1", "X 2", "X 3")]
    ms = discogs.derive(release(ids, [track("A", "One"), track("B", "Two")]))
    assert [(m.side, m.title) for m in ms] == [(None, "A / B")] * 3

def test_missing_side_gets_empty_matrix_mention():
    ids = [{"type": "Matrix / Runout", "desc": "Runout A", "value": "M 1"}]
    a, b = discogs.derive(release(ids, [track("A", "One"), track("B", "Two", "W")]))
    assert (a.side, a.matrix_raw) == ("A", "M 1")
    assert (b.side, b.matrix_raw, b.title, b.side_uncertain) == ("B", "", "Two", False)

def test_album_sides_from_tracks():
    ms = discogs.derive(release([], [track(p, p) for p in "ABCD"], qty=2))
    assert [m.side for m in ms] == ["A", "B", "C", "D"]

def test_guard_keeps_numbered_tracks_unsplit():
    ms = discogs.derive(release([], [track(p, p) for p in "1234"], qty=1))
    assert [(m.side, m.title) for m in ms] == [(None, "A / B")]

def test_single_side_and_no_positions_stay_one_mention():
    assert len(discogs.derive(release([], [track("A1", "x"), track("A2", "y")]))) == 1
    assert len(discogs.derive(release([], [track("", "x"), track("", "y")]))) == 1
```

In the flow unit test: two `_Pending` with `matrix_raw=""`, sides `"A"` and `"B"`, unlinkable keys → `_merge_equal_keys` returns both.

- [ ] **Step 2: Run, see them fail** — `docker compose -p eerc-discogs-sides-77 run --rm test pytest tests/unit/catalogue -q -k "discogs or merge_equal"`; expected FAIL.

- [ ] **Step 3: Implement** the rules above in `derive()`; add `track_sides`; add the field to `MentionData`; change both dedup keys.

- [ ] **Step 4: Run the unit tests** — `docker compose -p eerc-discogs-sides-77 run --rm test pytest tests/unit -q`; expected PASS (all unit tests, including the fixture-based Discogs tests).

- [ ] **Step 5: Commit** — `Split Discogs releases into sides by track positions` + `Refs #77`.

### Task 3: Migration and storing `side_uncertain`

**Files:**
- Create: `catalogue/db/migrations/021_mention_sides.sql`
- Modify: `catalogue/importers/flow.py` (`_insert_mentions`)
- Test: `tests/integration/catalogue/test_import_flow.py`

**Interfaces:**
- Produces: column `mention.side_uncertain boolean not null default false`; constraint `mention_source_record_matrix_side_key unique nulls not distinct (source_record_id, matrix_raw, side)`; old `mention_source_record_id_matrix_raw_key` dropped; table `work_recheck (source_record_id bigint primary key references source_record(id) on delete cascade, work_ids bigint[] not null default '{}', keys text[] not null default '{}', created_at timestamptz not null default now())`.

Header comment of the migration: issue, spec path, that `mention.side_uncertain` means "side assigned by the order rule" and differs from `mention_work.side_uncertain` ("title covers both sides"), and that `work_recheck` is written by `rederive-sides` and consumed by `build-works`. Schema only.

- [ ] **Step 1: Write the failing integration test**

```python
def test_discogs_release_without_matrix_imports_two_side_mentions(catalogue_db):
    payload = {...}   # release without identifiers, tracks A "One" (Written-By X, id 9) and B "Two", formats qty 1
    run_import(catalogue_db, discogs, [SourceRecord("900001", payload)], complete=False)
    rows = catalogue_db.execute("select side, matrix_raw, title, side_uncertain from mention m join source_record r"
                                " on r.id = m.source_record_id where r.external_id = '900001' order by side").fetchall()
    assert [(r["side"], r["matrix_raw"], r["title"], r["side_uncertain"]) for r in rows] == [("A", "", "One", False), ("B", "", "Two", False)]

def test_side_uncertain_is_stored(catalogue_db):
    ...   # two side-less values, tracks A and B -> both rows side_uncertain true
```

- [ ] **Step 2: Run, see it fail** — `docker compose -p eerc-discogs-sides-77 run --rm test pytest tests/integration/catalogue/test_import_flow.py -q`; expected FAIL on the unique constraint.

- [ ] **Step 3: Write the migration and add `side_uncertain` to the insert in `_insert_mentions`.**

- [ ] **Step 4: Run the integration tests of the import, rederive, renormalize and works** — `docker compose -p eerc-discogs-sides-77 run --rm test pytest tests/integration/catalogue -q`; expected PASS.

- [ ] **Step 5: Measure the migration lock locally (read-only estimate, no apply):** on the local `catalogue` database, after checking `pg_stat_activity`, run inside a transaction that is rolled back: `begin; set statement_timeout='300s'; \timing on; alter table mention add constraint t_key unique nulls not distinct (source_record_id, matrix_raw, side); rollback;`. Note the time for `docs/operations.md` (Task 7).

- [ ] **Step 6: Commit** — `Make a mention unique per record, matrix value and side` + `Refs #77`.

### Task 4: Match stored mentions by side, and the decision limit

**Files:**
- Modify: `catalogue/rederive_credits.py` (counterpart map keyed by `(matrix_raw, side)`), `catalogue/works/build.py` (comments at `record_work_decision`, `apply_decisions`, `_rejected`), `catalogue/importers/flow.py` (comment at `apply_decisions`, `relink_recordings`)
- Test: `tests/integration/catalogue/test_rederive_credits.py`

**Interfaces:**
- Produces: `rederive_credits` matches `(p.data.matrix_raw, p.data.side)` against stored `(matrix_raw, side)`.

The comment text, at each of the decision joins: "Decisions are keyed by matrix_raw: on a record with several mentions with matrix_raw = '' (Discogs sides without a matrix, #77) a decision applies to all of them."

- [ ] **Step 1: Failing test** — `test_rederive_matches_empty_matrix_sides`: import the two-side release of Task 3 with side B's writer as free text (no `id`: `rederive_credits` only touches Discogs records with a free-text author), change that writer's name in the stored payload, run `rederive_credits(conn, "discogs")`, assert side A's credits are unchanged (same `mention_person` ids) and side B has the new writer; report `unmatched == 0`.
- [ ] **Step 2: Run, see it fail** — `... pytest tests/integration/catalogue/test_rederive_credits.py -q`.
- [ ] **Step 3: Implement** the keyed map; add the comments.
- [ ] **Step 4: Run** the same file; expected PASS.
- [ ] **Step 5: Commit** — `Match re-derived Discogs mentions by side` + `Refs #77`.

### Task 5: Job `rederive-sides`

**Files:**
- Create: `catalogue/rederive_sides.py`
- Modify: `catalogue/jobs.py` (command `rederive-sides` with `--batch-size`, `--limit`, `--dry-run`), `.github/workflows/catalogue-job.yml` (option `rederive-sides`; `dry_run` passed as `--dry-run` as for `merge-discs`, `fetch_limit` as `--limit` as for `prerender`, and its description extended)
- Test: `tests/integration/catalogue/test_rederive_sides.py`, `tests/unit/test_workflows.py` (if it lists the commands)

**Interfaces:**
- Consumes: `derive_pending`, `_get_recordings`, `_insert_mentions`, `insert_details`, `relink_recordings` (flow.py), `linked_target` (merge_recordings), `person_rows`, `_stored_rows` (rederive_credits), `matrix_normalizer_version`, `Progress`, `pipeline_lock`.
- Produces: `rederive_sides(conn, *, batch_size: int = 1000, limit: int | None = None, dry_run: bool = False) -> SidesReport` and `run(batch_size, limit, dry_run) -> None` (lock, then persons/links/roles/name links/figures as `rederive_credits.run` does, skipped on a dry run). `SidesReport` dataclass: `records_read, records_rewritten, mentions_before, mentions_after, recordings_emptied, work_recheck_rows, seconds`.

Behaviour:
- Before the first batch: `select count(*) from work_link_decision d where d.source_id = <discogs> and d.matrix_raw = ''`; if > 0 raise `RuntimeError("work decisions on Discogs records without matrix: ask the owner (#77)")`.
- Per batch (records by id, non-withdrawn, Discogs only): derive; a record is changed when the sorted list of `(matrix_raw, side, side_uncertain, title, variants, person rows without mention_id)` differs from the stored one (stored person rows through `_stored_rows`). For changed records: upsert `work_recheck` (union of the local work ids linked with `method = 'local'` to the old mentions and their `mention_work_state.unmatched_keys`), note old recording ids, delete the mentions, insert the derived ones like `_import_batch` does, relink touched recordings, count recordings that now have no mention. One commit per batch; on `dry_run` roll back each batch.
- Progress line per batch; prints the report at the end; warns when `recordings_emptied > 500` ("stop and ask the owner before a real run").

- [ ] **Step 1: Failing tests**
  - `test_rewrites_whole_release_mention`: store a record the old way (insert a single mention with `side = null`, release title, release credits, as the old code wrote it), run `rederive_sides`, assert two side mentions with track titles and credits, `records_rewritten == 1`.
  - `test_second_run_writes_nothing`: run twice; second report `records_rewritten == 0`; mention ids unchanged.
  - `test_unchanged_record_keeps_ids`: a record already split (identifiers with sides) keeps its mention ids.
  - `test_work_recheck_rows`: the old mention linked to a local work (insert `work` with `status='candidate'`, `work_key`, and a `mention_work` row with `method='local'`, plus `mention_work_state` with `unmatched_keys`) → after the run, `work_recheck` has the record with that work id and keys.
  - `test_dry_run_writes_nothing`: counts of `mention` and `work_recheck` equal before and after.
  - `test_stops_on_ambiguous_work_decision`: a `work_link_decision` row with `matrix_raw = ''` → `RuntimeError`.
- [ ] **Step 2: Run, see them fail** — `... pytest tests/integration/catalogue/test_rederive_sides.py -q`.
- [ ] **Step 3: Implement** `catalogue/rederive_sides.py`, the job command and the workflow option.
- [ ] **Step 4: Run** the file and `tests/unit/test_workflows.py`; expected PASS.
- [ ] **Step 5: Commit** — `Add job rederive-sides for Discogs side split` + `Refs #77`.

### Task 6: `build-works` uses `work_recheck`

**Files:**
- Modify: `catalogue/works/build.py` (`build_works`)
- Test: `tests/integration/catalogue/works/test_work_build.py`

**Interfaces:**
- Consumes: table `work_recheck` (Task 3), rows written by Task 5.
- Produces: `BuildStats` gains `emptied_without_successor: int` (local works with no `mention_work` row and no redirect among the rechecked ones after the run).

Behaviour: only on a full build (`mention_ids is None`). After the batch loop and before `redirect_emptied_local_works`: read all `work_recheck` rows; re-cluster the union of their `keys` with `_cluster`; for each row add the record's current mention ids to `left_local[w]` for every `w` in `work_ids`; after the redirects, delete the rows read (not on `dry_run`). The CLI output of `python -m catalogue.works build` prints `emptied_without_successor`.

- [ ] **Step 1: Failing tests**
  - `test_recheck_redirects_work_to_single_successor`: local work L had the record's old side; after `rederive_sides` the new side links to authority work G; `build_works` → `work_redirect (L -> G)`, `work_recheck` empty.
  - `test_recheck_keeps_work_with_same_key`: the new side carries the same title (no composer) and another record keeps the key alive → L keeps its id, gets the new side, no redirect.
  - `test_recheck_counts_empty_work_without_successor`: new sides link to two different works → no redirect, `emptied_without_successor == 1`.
- [ ] **Step 2: Run, see them fail** — `... pytest tests/integration/catalogue/works/test_work_build.py -q`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests/integration/catalogue/works -q`; expected PASS.
- [ ] **Step 5: Commit** — `Re-cluster and redirect works after a side rewrite` + `Refs #77`.

### Task 7: Full suite, docs, local dry run

**Files:**
- Modify: `docs/operations.md` (new section "One-time rollout: Discogs sides (#77)"), `README.md` (one line on `rederive_sides` beside `rederive_credits`)

- [ ] **Step 1: Full test suite** — check that no `eerc-catalogue-run-*` container runs (`docker ps`), then `docker compose -p eerc-discogs-sides-77 run --rm test`; expected: all pass.
- [ ] **Step 2: Docs.** The operations section lists the order (spec, "Order on an environment"): `migrate` (021; lock time from Task 3 Step 5) → `rederive-sides --dry-run --limit 10000` → `rederive-sides` → `merge-recordings` → `disc-candidates` → `merge-discs` (dry run and report first) → `build-works` → `prerender`; the counts to compare (below); and that the job stops on ambiguous work decisions and warns on emptied recordings.
- [ ] **Step 3: Local dry run (sample).** Check disk (`df -h /c`, at least 5 GB free) and `pg_stat_activity`. Apply migration 021 to the local `catalogue` database only after the owner's OK (it is a schema change on the shared local database). Then `docker compose run --rm catalogue python -m catalogue.jobs rederive-sides --dry-run --limit 10000`. Record seconds, records rewritten, recordings emptied. Extrapolate to all 481k records; the staging run must stay below 3 hours, otherwise add `--from-id/--to-id` ranges to the job before going on.
- [ ] **Step 4: Report and stop.** Post on #77: the dry-run numbers, the extrapolation, and the "before" counts (query from the spec's "Done when": Discogs mentions without side on multi-track releases, mentions with a composer credit, local works without composer). Ask the owner for the full local run. Do not start it without the OK.
- [ ] **Step 5: Commit** — `Document the Discogs side rollout` + `Refs #77`.

After the owner's OK, the full local run, the "after" counts on #77, the pull request (`Closes #77` only once staging is done, otherwise `Refs #77`) and the staging rollout follow the operations section.
