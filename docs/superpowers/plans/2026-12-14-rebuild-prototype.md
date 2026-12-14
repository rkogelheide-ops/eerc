# Rebuild Prototype Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the EERC catalogue from samples of the raw harvests through all three stages, rebuilt from scratch, and measure speed and data quality against today's catalogue.

**Architecture:** A new package `rebuild/` builds into schema `build_<n>` of its own database `eerc_rebuild`:
- stage A: derivation per record with today's parsers, written with `COPY`;
- stage B: global stages, one pass each with no diff and no undo, implementing today's rules through today's pure functions;
- stage C: figures, prerender, ID carry-over, schema swap.

Every stage is checked against today's pipeline on the test fixtures with one comparison tool. The same tool later compares the sample builds with a frozen snapshot of today's `catalogue`.

**Tech Stack:** Python 3.15, psycopg 3 (`cursor.copy`), PostgreSQL 17, multiprocessing, pytest. Docker Compose as in the repository.

**Spec:** `docs/superpowers/specs/2026-12-14-rebuild-prototype-design.md` (approved 2026-12-14, issue #195).

## Global Constraints

- **Today's code stays unchanged.** Nothing under `catalogue/`, `tests/` (outside `tests/rebuild/`), `infra/`, `.github/` or the migrations is modified. `rebuild/` only imports and calls today's functions.
- Branch `feature/rebuild-prototype`, started from `main` at `75cf898`. Do not merge `main` into it during the prototype: the baseline is frozen.
- **Databases:**
  - `rebuild/` writes only to the database named by `REBUILD_DATABASE_URL`. That database must be named `eerc_rebuild` locally, or end in `_test` in tests.
  - `CATALOGUE_DATABASE_URL` is used **read-only**, with `statement_timeout = '120s'` per session.
- The owner is asked before the first creation of `eerc_rebuild` and before every sample run (Task 12). Before each run, check `pg_stat_activity` for other long queries, and check free disk with `df -h /c /d`.
- **Inputs:**
  - raw harvests mounted at `/data` from `D:\catalogue-data`, with SBN from `/data/sbn/2026-12-13` and only `discogs_shellac_v2.jsonl`;
  - the authority store `.cache/authorities`;
  - the GND works snapshot `/data/works/gnd-musical-works.jsonl.gz`;
  - `catalogue/data/labels.csv`.
- **Run command:**
  ```
  docker compose run --rm -v D:/catalogue-data:/data -e REBUILD_DATABASE_URL=postgresql://eerc:dev-password@db:5432/eerc_rebuild catalogue python -m rebuild <command>
  ```
- **Tests:** `docker compose -p eerc-rebuild run --rm test pytest tests/rebuild -v` (own project name, AGENTS.md). Remove the image `eerc-rebuild-test` when the prototype ends (C: is nearly full).
- Hand decisions are out of scope: the decision tables are not read or written.
- Long steps report progress with `catalogue.progress.Progress`.
- Project language is English. Commits name the issue: `Refs #195`.

## Review Focus

1. **A record that derives zero mentions** (DNB records without a matrix, Discogs releases without tracks) must still produce its source record and disc, as today. Test in Task 4.
2. **Mentions with equal keys within one record** are merged by `_merge_equal_keys`. The rebuild must call `derive_pending` (which merges them), or mention counts and natural keys drift from today. Test in Task 4.
3. **Persons whose authority IDs join two existing persons with different GND or Wikidata IDs:** today nothing is merged and a conflict is logged. The rebuild must not merge them either. Test in Task 6.
4. **Recordings that a cross-label merge joins and that another rule also touches.** This is the #196 class: the rebuild must never write a self-link or a link chain. Test in Task 8.
5. **Withdrawn records and unpublished sources** (`source.publishable = false`) must stay out of figures, prerender and the comparison, as on the website. Test in Task 10.

---

### Task 1: Package, database guard, build schema, build state

**Files:**
- Create: `rebuild/__init__.py`, `rebuild/__main__.py`, `rebuild/db.py`, `rebuild/state.py`
- Test: `tests/rebuild/__init__.py`, `tests/rebuild/conftest.py`, `tests/rebuild/test_db.py`

**Interfaces:**
- Produces:
  - `rebuild_url() -> str`: reads `REBUILD_DATABASE_URL`. Raises `RuntimeError` unless the database name is `eerc_rebuild` or ends in `_test`.
  - `connect_build(schema: str, url: str | None = None) -> psycopg.Connection`: dict rows, `options="-c search_path=<schema>,public"`.
  - `create_build_schema(url: str, n: int) -> str`: creates `build_<n>` (it must not exist yet), applies today's migrations into it with `catalogue.db.migrate.apply_migrations` on a `connect_build` connection, and returns the schema name.
  - `swap(url: str, schema: str) -> float`: in one transaction renames the current `live` schema to `previous` (dropping an older `previous`) and `schema` to `live`. Returns the seconds taken.
  - `rebuild/state.py`:
    - `start_step(conn, step: str, sample: str) -> int`;
    - `finish_step(conn, step_id: int, rows: int, status: str)`, which records the end time and `pg_database_size`;
    - `done_steps(conn, sample: str) -> set[str]`.
    - The table `core.build_state` (id, sample, step, started_at, finished_at, rows, db_bytes, status) lives in schema `core`, which no build drops.
  - The CLI skeleton `python -m rebuild` with subcommands added by later tasks.
  - The test fixture `rebuild_url` gives the test database URL. It drops all `build_*`, `live`, `previous` and `core` schemas before each test.

- [ ] **Step 1: Write the failing tests** in `tests/rebuild/test_db.py`:

```python
def test_rebuild_url_refuses_the_catalogue_database(monkeypatch):
    monkeypatch.setenv("REBUILD_DATABASE_URL", "postgresql://u:p@db:5432/catalogue")
    with pytest.raises(RuntimeError):
        rebuild_url()

def test_build_schema_has_todays_tables(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        tables = {r["tablename"] for r in conn.execute(
            "select tablename from pg_tables where schemaname = %s", (schema,))}
    assert {"source_record", "mention", "recording", "person", "work", "disc"} <= tables

def test_swap_makes_the_build_live_and_keeps_the_previous(rebuild_url):
    create_build_schema(rebuild_url, 1); swap(rebuild_url, "build_1")
    create_build_schema(rebuild_url, 2); swap(rebuild_url, "build_2")
    assert schemas(rebuild_url) >= {"live", "previous"} and "build_1" not in schemas(rebuild_url)

def test_build_state_records_steps(rebuild_url):
    ...  # start_step + finish_step -> done_steps(conn, "s1") == {"stage-a"}, db_bytes > 0
```

- [ ] **Step 2: Run** `docker compose -p eerc-rebuild run --rm test pytest tests/rebuild/test_db.py -v`. Expected: FAIL (no module `rebuild`).
- [ ] **Step 3: Implement** `rebuild/db.py` and `rebuild/state.py` with the signatures above, and a `rebuild/__main__.py` with argparse subcommands, logging set up as in `catalogue/jobs.py`.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit**: `Add the rebuild package with build schemas and build state` / `Refs #195`.

---

### Task 2: Natural keys, snapshot and comparison, plus today's pipeline on the fixtures

**Files:**
- Create: `rebuild/keys.py`, `rebuild/snapshot.py`, `rebuild/compare.py`
- Test: `tests/rebuild/today.py` (harness), `tests/rebuild/test_compare.py`

**Interfaces:**
- Produces:
  - **Natural keys** in `rebuild/keys.py`, the same in every database:
    - record: `"<source code>:<external_id>"`;
    - mention: `"<record key>#<n>"`, where n is the 0-based position of the mention within its record, by ascending `mention.id`;
    - credit: `"<mention key>/<n>"`, where n is the position by ascending `mention_person` primary key.
  - `snapshot(conn, records: set[str] | None = None) -> Snapshot`, reading the schema on the connection's `search_path`. `Snapshot` is a dataclass of dicts keyed by natural key:
    - `disc: record -> public disc id`;
    - `recording: mention -> recording id or None`, plus link status and method;
    - `works: mention -> frozenset of (work id, method)`;
    - `person: credit -> person id or None`, plus method;
    - for each public entity id, its natural anchor (recording: matrix key; person: sorted authority IDs; work: GND ID or `work_key`; disc: sorted member record keys).
  - `save_snapshot(conn, name: str, snap: Snapshot)` and `load_snapshot(conn, name: str) -> Snapshot`, stored in schema `core` of `eerc_rebuild` (tables `core.snapshot_<kind>`).
  - `compare(today: Snapshot, build: Snapshot, kinds: set[str] | None = None) -> Comparison`:
    - per entity type (`disc`, `recording`, `works`, `person`), as attributes `c.disc`, `c.recording`, `c.works`, `c.person`: `member_agreement` (share of members whose group holds the same members in both), `pairs_both`, `pairs_today_only`, `pairs_build_only`;
    - `links: dict[str, dict[str, Counter]]`: link counts by method, `links[kind]["today"]` and `links[kind]["build"]`;
    - `deviations: list[Deviation]` with fields `kind`, `member_key`, `today_group`, `build_group`;
    - `kinds` limits the comparison to those types.
  - `unexplained(deviations: list[Deviation], known: dict[tuple[str, str], tuple[str, str]]) -> list[Deviation]`: the deviations whose `(kind, member_key)` is not in `known` (value: class, reason).
  - `tests/rebuild/known_deviations.py`: `KNOWN_DEVIATIONS: dict[tuple[str, str], tuple[str, str]] = {}`, filled by later tasks for fixture cases.
  - `tests/rebuild/today.py`: `run_today_on_fixtures(conn)` runs today's sequence on `tests/fixtures/catalogue` in the test database's `public` schema:
    1. `run_import` for each importer;
    2. persons: `create_persons_from_hints` and `resolve_credits`;
    3. `wikidata.apply_from_store`, `refresh_person_names` and `link_by_name`, with the fixture store as `tests/integration/catalogue/test_person_names_refresh.py` builds it;
    4. `anchors.load` from `works/gnd_works.jsonl`;
    5. `build_works`, `merge_recordings`, `disc_candidates.build`, `disc_merge.build`, `refresh_figures`.

    Fixtures in `tests/rebuild/conftest.py`:
    - `today_snapshot` (session scope) returns the `Snapshot` of today's run;
    - `today_conn` is a connection to it;
    - `fixture_sources() -> dict[str, Iterable[SourceRecord]]` gives each importer's `read(FIXTURES)` (SBN from its fixture folder);
    - `fixture_sample() -> Path` is a sample file holding every fixture record key;
    - `fixture_store() -> Path` is the fixture authority store directory.

- [ ] **Step 1: Write failing tests:**

```python
def test_member_agreement_counts_members_whose_group_is_unchanged():
    today = toy_snapshot(disc={"a": 1, "b": 1, "c": 2})
    build = toy_snapshot(disc={"a": 7, "b": 8, "c": 9})
    c = compare(today, build)
    assert c.disc.member_agreement == pytest.approx(1 / 3)          # only "c" keeps its group
    assert (c.disc.pairs_both, c.disc.pairs_today_only, c.disc.pairs_build_only) == (0, 1, 0)

def test_ids_do_not_matter_only_groups():
    assert compare(toy_snapshot(disc={"a": 1, "b": 1}), toy_snapshot(disc={"a": 5, "b": 5})).deviations == []

def test_snapshot_of_today_has_every_kind(today_snapshot):
    assert today_snapshot.disc and today_snapshot.recording and today_snapshot.person and today_snapshot.works

def test_compare_of_today_with_itself_is_clean(today_snapshot):
    assert compare(today_snapshot, today_snapshot).deviations == []
```

- [ ] **Step 2: Run** `pytest tests/rebuild/test_compare.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `keys.py`, `snapshot.py` (set-based reads, `records` filter by `source.code || ':' || external_id`) and `compare.py`. Then `today.py`, using the calls listed above.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `Add natural keys, snapshots and the comparison of builds` / `Refs #195`.

---

### Task 3: Samples

**Files:**
- Create: `rebuild/samples.py`
- Test: `tests/rebuild/test_samples.py`

**Interfaces:**
- Produces:
  - `draw_random(records_by_source: dict[str, list[str]], share: float, seed: int) -> set[str]`: `share` of each source's record keys.
  - `draw_label_blocks(records_by_label: dict[str, set[str]], share: float, seed: int, exclude: set[str]) -> set[str]`: shuffles the labels with `seed` and takes whole labels until the record share reaches `share` of all records. Labels in `exclude` are skipped.
  - `gate_labels(conn) -> set[str]`: the label keys of the matrix families and labels that `catalogue/gate/rows.py` looks rows up in.
  - **Label key:** `"label:<registry id>"` for records with a registry label in `record_issue`; else `"raw:<clean_label(label_raw)>"`, using `catalogue.labels.clean_label`. A record with several issues belongs to the label of its first issue by `record_issue` primary key.
  - `write_sample(path: Path, keys: set[str])` and `read_sample(path: Path) -> set[str]`: one record key per line, sorted.
  - `sampled_records(importer, data_dir: Path, keys: set[str]) -> Iterator[SourceRecord]`: `importer.read(data_dir)` filtered to the sample's keys of that source.
  - CLI `python -m rebuild draw-samples --out /data/rebuild/samples`:
    - reads `catalogue` read-only, leaving out withdrawn records;
    - writes `s1.txt` (`draw_random`, 0.10, seed 195), `s3.txt` (all records of `gate_labels`), `s2-05.txt` and `s2-10.txt` (`draw_label_blocks`, 0.05 and 0.10, seed 195, `exclude=gate_labels`);
    - prints each sample's size per source, and the share of all records for S3.

- [ ] **Step 1: Write failing tests:**

```python
def test_random_sample_takes_the_share_of_every_source():
    keys = draw_random({"dnb": [f"dnb:{i}" for i in range(1000)], "bnf": [f"bnf:{i}" for i in range(100)]}, 0.1, 195)
    assert sum(k.startswith("dnb:") for k in keys) == 100 and sum(k.startswith("bnf:") for k in keys) == 10

def test_label_blocks_take_whole_labels_and_skip_excluded():
    blocks = {"label:1": {"a", "b"}, "label:2": {"c"}, "label:3": {"d", "e", "f"}}
    keys = draw_label_blocks(blocks, 0.3, 195, exclude={"label:3"})
    assert keys in ({"a", "b"}, {"c"}, {"a", "b", "c"}) and not keys & {"d", "e", "f"}

def test_draws_are_repeatable_with_the_same_seed(): ...

def test_sampled_records_filter_the_fixture_harvest():
    keys = {"dnb:" + next(dnb.read(FIXTURES)).external_id}
    assert [r.external_id for r in sampled_records(dnb, FIXTURES, keys)] == [k[4:] for k in keys]
```

- [ ] **Step 2: Run** `pytest tests/rebuild/test_samples.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `rebuild/samples.py` and the `draw-samples` subcommand.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `Draw the rebuild samples` / `Refs #195`.

---

### Task 4: Stage A, per record, with COPY

**Files:**
- Create: `rebuild/stage_a.py`
- Test: `tests/rebuild/test_stage_a.py`

**Interfaces:**
- Consumes:
  - `connect_build`, `start_step` and `finish_step` (Task 1);
  - `sampled_records` (Task 3);
  - from today's code: `catalogue.importers.flow.derive_pending`, `issue_rows`, `person_rows`, `payload_hash`, the importers' `record_title`, and `catalogue.labels.default_registry` and `sync_labels`.
- Produces: `run_stage_a(url: str, schema: str, sources: dict[str, Iterable[SourceRecord]], workers: int = 2) -> dict[str, int]`, which returns the row counts per table. It writes, in today's schema:
  - `source_record` (with `disc_id`: one disc per record, as today's trigger does), `mention`, `mention_person`, the mention details that `insert_details` writes, `record_issue`, `label` (through `sync_labels`), and one `recording` per linkable key;
  - each mention's `recording_id`, plus `normalizer_version`, filled as today's import does.

  It does **not** evaluate links (Task 5).

  Internal IDs come from sequences in source order. Sources run in the order `slub, dnb, bnf, discogs, sbn`, as today's import order. Records keep their order within the harvest file, so natural keys and tie-breaks match today. The workers derive; one writer process sends rows with `cursor.copy`. Indexes and foreign keys of the written tables are dropped before the load and recreated after it, using the definitions read from `pg_indexes` and `pg_constraint` before the drop. The trigger `source_record_disc_insert` is disabled during the load, and the discs are written by the loader.

- [ ] **Step 1: Write failing tests:**

```python
def test_stage_a_writes_the_same_records_mentions_and_credits_as_todays_import(rebuild_url, today_snapshot):
    schema = create_build_schema(rebuild_url, 1)
    run_stage_a(rebuild_url, schema, fixture_sources(), workers=2)
    build = snapshot(connect_build(schema, rebuild_url))
    assert set(build.disc) == set(today_snapshot.disc)                 # every record, also those without mentions
    assert set(build.recording) == set(today_snapshot.recording)       # same mention keys: equal keys merged as today
    assert set(build.person) == set(today_snapshot.person)             # same credit keys

def test_stage_a_gives_every_mention_todays_matrix_key(rebuild_url, today_conn): ...
    # matrix key per mention key equal to today's recording.matrix_key per mention key

def test_a_record_without_mentions_gets_a_record_and_a_disc(rebuild_url): ...   # Review Focus 1
```

- [ ] **Step 2: Run** `pytest tests/rebuild/test_stage_a.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `run_stage_a` and the subcommand `stage-a --sample <file> --build <n>`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `Load stage A of the rebuild with COPY` / `Refs #195`.

---

### Task 5: Stage B1, recordings and their links

**Files:**
- Create: `rebuild/stage_b_recordings.py`
- Test: `tests/rebuild/test_stage_b_recordings.py`

**Interfaces:**
- Consumes: stage A's tables; `catalogue.linking.evaluate_recording` and `LinkInput`; the rule of `catalogue/link_unparsed.py` (a matrix value without a linkable key gets a raw-key recording).
- Produces: `run_recordings(conn) -> dict[str, int]`.
  - Raw-key recordings are created for unparsed values.
  - One ordered read of all mentions by `recording_id` runs `evaluate_recording` per recording. The results are written to `mention.link_status`, `link_method` and `link_confidence` with one `COPY` into a temporary table and one `update … from`.
  - No diff against stored links, no `relink_recordings`.

- [ ] **Step 1: Write the failing test:**

```python
def test_recordings_and_links_match_today(rebuild_url, today_snapshot):
    schema = build_through(rebuild_url, "b1")          # helper in conftest: create schema, stage A, then stages up to the name
    c = compare(today_snapshot, snapshot(connect_build(schema, rebuild_url)), kinds={"recording"})
    assert c.recording.member_agreement == 1.0 and c.links["recording"]["build"] == c.links["recording"]["today_before_merges"]
```

  `today_before_merges` is today's recording assignment before `merge_recordings`, from `own_recording_id` where set; add it to `Snapshot` in this task.

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** `run_recordings` and add `build_through` to `tests/rebuild/conftest.py`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `Group and link recordings in one pass` / `Refs #195`.

---

### Task 6: Stage B2, persons, names, name links

**Files:**
- Create: `rebuild/stage_b_persons.py`
- Test: `tests/rebuild/test_stage_b_persons.py`

**Interfaces:**
- Consumes:
  - `catalogue.persons._parse_hints`, `normalise_isni` and `bnf_check_char`;
  - `catalogue.wikidata.rows_from_items` and `open_store`;
  - `catalogue.person_names.marc_person_name` and `gnd_names_from_fields`;
  - `catalogue.name_linking.name_key`, `compatible`, `linkable`, `is_pseudo` and `_decide`, used through an index the build constructs.
- Produces: `run_persons(conn, store_dir: Path) -> dict[str, int]`, in this order:
  1. One person per connected set of authority IDs. The sets are joined through the credits' hints and the Wikidata store rows. The merge rule is today's: equal GND or Wikidata ID only, and a join of different GND or Wikidata IDs does not merge (logged with both IDs).
  2. Life dates and IDs from the store.
  3. Display names by today's order of sources.
  4. Name links with today's two rules (recording context, then unique name), computed in memory over all credits and written with one `COPY`.

  `person.id` comes in the order of the first credit by natural key, so equal input gives equal IDs.

- [ ] **Step 1: Write failing tests:**

```python
def test_persons_group_credits_as_today(rebuild_url, today_snapshot):
    c = compare(today_snapshot, snapshot(connect_build(build_through(rebuild_url, "b2"), rebuild_url)), kinds={"person"})
    assert c.person.member_agreement == 1.0 and c.links["person"]["build"] == c.links["person"]["today"]

def test_conflicting_authority_ids_do_not_merge(rebuild_url): ...    # Review Focus 3: two GND ids joined by a Wikidata row -> two persons
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** `run_persons`.
- [ ] **Step 4: Run.** Expected: PASS. If a person differs from today because of the order of today's incremental runs, record the case in `tests/rebuild/known_deviations.py`, using its natural key and the class `chain`, and assert on the remaining deviations.
- [ ] **Step 5: Commit**: `Build persons and name links in one pass` / `Refs #195`.

---

### Task 7: Stage B3, works

**Files:**
- Create: `rebuild/stage_b_works.py`
- Test: `tests/rebuild/test_stage_b_works.py`

**Interfaces:**
- Consumes:
  - `catalogue.works.gnd.from_lobid`;
  - `catalogue.works.matching.WorkIndex.from_rows`, `match` and `select_segments`;
  - `catalogue.works.titles.parse_title`;
  - `catalogue.works.text.composer_key`;
  - `catalogue.works.clustering.is_non_musical`, `local_work_key` and `plan_local_works`;
  - from `catalogue.works.build`, the private helpers' logic for credits and composer keys, copied as pure functions only where they are not importable without a connection.
- Produces: `run_works(conn, snapshot_path: Path) -> dict[str, int]`:
  - Anchor works, titles and `part_of` relations are written by `COPY` from the snapshot.
  - The index is built once. All public sides are matched in one ordered pass, and the links are written with `COPY` into `mention_work` and `mention_no_work`.
  - Local works are clustered once over all unmatched sides (`plan_local_works`).
  - No `mention_work_state`, no `work_recheck`, no redirects.

- [ ] **Step 1: Write the failing test:**

```python
def test_works_link_sides_as_today(rebuild_url, today_snapshot):
    c = compare(today_snapshot, snapshot(connect_build(build_through(rebuild_url, "b3"), rebuild_url)), kinds={"works"})
    assert c.works.member_agreement == 1.0
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** `run_works`. Time the index build separately in the step log, since #195 measured it at 35-92 s.
- [ ] **Step 4: Run.** Expected: PASS, or deviations recorded in `known_deviations.py` with the class `chain` or `improvement` and a one-line reason.
- [ ] **Step 5: Commit**: `Build works in one pass` / `Refs #195`.

---

### Task 8: Stage B4, cross-label recording merges

**Files:**
- Create: `rebuild/stage_b_merges.py`
- Test: `tests/rebuild/test_stage_b_merges.py`

**Interfaces:**
- Consumes: `catalogue.recording_evidence.PairEvidence`, `classify`, `plan_groups` and `hold_reason`. Candidate pairs and their evidence are computed with the same rules as `candidate_pairs` and `pair_evidence`, as set-based SQL over the build schema (today's functions may be called directly if they work unchanged on the build schema).
- Produces: `run_recording_merges(conn) -> dict[str, int]`:
  - Strong groups are formed once.
  - Every member except the group's target gets its mentions' `recording_id` set to the target. `own_recording_id` keeps the original, as the website expects.
  - One `recording_link` row per member (origin `evidence`) and one `recording_redirect` row per emptied recording.
  - Never a link whose `from_id` equals `into_id`, and never a chain (a target that is itself a member).

- [ ] **Step 1: Write failing tests:**

```python
def test_merges_match_today(rebuild_url, today_snapshot):
    c = compare(today_snapshot, snapshot(connect_build(build_through(rebuild_url, "b4"), rebuild_url)), kinds={"recording"})
    assert c.recording.member_agreement == 1.0

def test_no_self_link_and_no_chain(rebuild_url):   # Review Focus 4
    conn = connect_build(build_through(rebuild_url, "b4"), rebuild_url)
    assert conn.execute("select count(*) n from recording_link where from_id = into_id").fetchone()["n"] == 0
    assert conn.execute("select count(*) n from recording_link a join recording_link b on a.into_id = b.from_id").fetchone()["n"] == 0
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** `run_recording_merges`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `Merge recordings across labels in one pass` / `Refs #195`.

---

### Task 9: Stage B5, discs

**Files:**
- Create: `rebuild/stage_b_discs.py`
- Test: `tests/rebuild/test_stage_b_discs.py`

**Interfaces:**
- Consumes:
  - `catalogue.disc_merge.Side`, `group_sides`, `assign_discs`, `side_identities` and `combine_groups`;
  - `catalogue.disc_copies.Unit`, `group_copies` and `doubtful_joins`;
  - `catalogue.disc_candidates.PairSide` and `evaluate_pair`;
  - today's loaders (`load_sides`, `load_links`, `load_units`) may be called directly on the build schema if they read only.
- Produces: `run_discs(conn) -> dict[str, int]`:
  - side groups (DNB 777 links, SLUB shelfmarks), then copies across sources;
  - `disc_candidate` rows written once for the report;
  - final `source_record.disc_id` by `assign_discs`;
  - `disc_redirect` rows for discs left without records;
  - no batches with diffs.

- [ ] **Step 1: Write the failing test:**

```python
def test_discs_group_records_as_today(rebuild_url, today_snapshot):
    c = compare(today_snapshot, snapshot(connect_build(build_through(rebuild_url, "b5"), rebuild_url)), kinds={"disc"})
    assert c.disc.member_agreement == 1.0
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** `run_discs`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `Group discs in one pass` / `Refs #195`.

---

### Task 10: Stage C and the build command

**Files:**
- Create: `rebuild/stage_c.py`, `rebuild/build.py`
- Test: `tests/rebuild/test_build.py`

**Interfaces:**
- Consumes: all earlier stages; `catalogue.figures.refresh_figures`; `catalogue.prerender.candidate_paths`; `catalogue.web.create_app`.
- Produces:
  - `run_figures(conn)`: calls `refresh_figures` on the build schema.
  - `run_prerender(url: str, schema: str, limit: int | None) -> dict`: today's `prerender()` loop with the app's `DATABASE_URL` set to the build schema (URL option `options=-csearch_path%3D<schema>,public`). Returns pages, total ms and p50/p90/max ms.
  - `carry_over(today: Snapshot, build: Snapshot) -> dict[str, float]`: per entity type, the share of today's public IDs whose natural anchor (Task 2) is found in the build.
  - `build(url: str, sample: Path, n: int, data_dir: Path, store_dir: Path, works_snapshot: Path, resume: bool = False) -> dict`:
    - runs `create_build_schema`, stage A, B1-B5, figures and prerender;
    - each step is wrapped in `start_step` / `finish_step`;
    - `resume` skips the steps listed in `done_steps`;
    - every step logs wall time, rows per second and `pg_database_size`;
    - `swap` runs at the end.
  - CLI: `python -m rebuild build --sample /data/rebuild/samples/<file> --build <n> [--resume]` and `python -m rebuild swap --build <n>`.

- [ ] **Step 1: Write failing tests:**

```python
def test_full_build_on_fixtures_has_no_unexplained_deviation(rebuild_url, today_snapshot):
    build(rebuild_url, fixture_sample(), 1, FIXTURES, fixture_store(), FIXTURES / "works" / "gnd_works.jsonl")
    c = compare(today_snapshot, snapshot(connect_build("live", rebuild_url)))
    assert unexplained(c.deviations, KNOWN_DEVIATIONS) == []

def test_build_resumes_after_a_failed_step(rebuild_url, monkeypatch): ...
    # works step raises once -> second call with resume=True runs only works and later steps

def test_withdrawn_records_and_unpublished_sources_stay_out_of_figures(rebuild_url): ...   # Review Focus 5

def test_carry_over_finds_every_id_of_an_identical_build(today_snapshot):
    assert set(carry_over(today_snapshot, today_snapshot).values()) == {1.0}
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** `stage_c.py` and `build.py`, and the CLI.
- [ ] **Step 4: Run all rebuild tests:** `docker compose -p eerc-rebuild run --rm test pytest tests/rebuild -v`. Expected: PASS.
- [ ] **Step 5: Commit**: `Run the whole rebuild with build state, figures, prerender and swap` / `Refs #195`.

---

### Task 11: Baseline, gate comparison and report

**Files:**
- Create: `rebuild/baseline.py`, `rebuild/report.py`
- Test: `tests/rebuild/test_report.py`

**Interfaces:**
- Consumes: `snapshot`, `save_snapshot`, `load_snapshot`, `compare` and `carry_over`; `core.build_state`; `catalogue.gate` (CLI).
- Produces:
  - **`python -m rebuild baseline --samples /data/rebuild/samples`:** for every sample file, takes a snapshot of `catalogue` restricted to the sample's records, through a read-only connection with a statement timeout, and saves it as `core.snapshot_*` with the sample's name. It runs once, before the first sample build, and refuses to overwrite an existing baseline.
  - `extrapolate(steps: list[dict], full_counts: dict[str, int]) -> dict`:
    - stage A: linear in records per source (from S1);
    - stage B and C: from the two S2 sizes, fitted as `t = a * n^k`, with `k` reported per step;
    - the staging estimate is the local value times 2 and times 5.
  - `gate_rows(out_dir: Path, records: set[str]) -> list[dict]`: the gate's `rows.csv` filtered to rows whose records are in the sample.
  - `python -m rebuild report --out docs/rebuild-prototype-report.md` writes the report the spec lists:
    - numbers per step and sample;
    - extrapolation;
    - quality per entity type, per member and over pairs;
    - link counts;
    - deviations with up to 20 examples per class, showing record, values and both results;
    - gate rows compared for A, D, F and G (B, C and E reported only);
    - carry-over rates;
    - a sketch of the persistent ID registry (columns, the natural anchor per entity type, the redirect rule), derived from the carry-over results;
    - an open "Recommendation" section for the author.
  - The classification of deviations lives in `/data/rebuild/deviations.csv` (`kind, member_key, class, reason`, with `class` one of `prototype`, `chain`, `improvement`). A deviation not in the file is listed as **unexplained**.

- [ ] **Step 1: Write failing tests:**

```python
def test_extrapolation_is_linear_for_stage_a_and_fits_growth_for_stage_b():
    r = extrapolate([step("stage-a", "s1", rows=100, seconds=10), step("b3", "s2-05", rows=100, seconds=10),
                     step("b3", "s2-10", rows=200, seconds=40)], full_counts={"records": 1000})
    assert r["stage-a"]["local_s"] == pytest.approx(100) and r["b3"]["k"] == pytest.approx(2.0)

def test_unclassified_deviations_are_reported_as_unexplained(tmp_path): ...

def test_gate_rows_keep_only_sample_records(tmp_path): ...
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** `baseline.py` and `report.py`, and the subcommands.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `Freeze the baseline and write the rebuild report` / `Refs #195`.

---

### Task 12: Sample runs and report (with the owner)

Not code. Every run that writes `eerc_rebuild` needs the owner's OK first. Before each run, check `pg_stat_activity` and `df -h /c /d`.

- [ ] **Step 1:** Ask the owner for OK to create `eerc_rebuild` and to read `catalogue` for the samples and the baseline. Then:
  ```
  docker compose run --rm -v D:/catalogue-data:/data catalogue python -m rebuild draw-samples --out /data/rebuild/samples
  ```
  If S3 is above 30 % of all records, note the restriction to S2 for the gate, as the spec says.
- [ ] **Step 2:** `python -m rebuild baseline --samples /data/rebuild/samples`. Expected: one saved snapshot per sample.
- [ ] **Step 3: Runtime estimate.** Build a slice of about 10,000 records of S1 (`head -n 10000 s1.txt`), and extrapolate the S1, S2 and S3 runtimes from it. Tell the owner the estimates and the disk needed, and get OK.
- [ ] **Step 4:** Run the builds in order: S1, S2-05, S2-10, S3. One at a time, each into its own build number. Record the RAM with `docker stats --no-stream` every 30 s in a second shell into `/data/rebuild/stats-<sample>.csv`.
- [ ] **Step 5:** Run the gate against the S3 build (`CATALOGUE_DATABASE_URL` pointing at `eerc_rebuild` with `search_path=live`) and against `catalogue`, into `/data/rebuild/gate-build` and `/data/rebuild/gate-today`.
- [ ] **Step 6: Classify deviations.** Fill `deviations.csv`. Fix prototype bugs, with a test in the owning task's test file, and run the affected sample again. Repeat until no deviation is unexplained.
- [ ] **Step 7:** Run `python -m rebuild report`, write the recommendation, and commit the report (`Add the rebuild prototype report`, `Refs #195`). Post a summary comment on #195. Open follow-up issues for steps that need work.
- [ ] **Step 8:** Ask the owner whether `eerc_rebuild` may be dropped and the image `eerc-rebuild-test` removed.
