# Authority Store Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One shared store of lobid/Wikidata answers per ID, filled only by a new `fetch-authorities` step; `wikidata` and `person-names` read it without network access.

**Architecture:** New package `catalogue/authorities/`: `clients.py` (all code that talks to lobid and the Wikidata query service, moved out of `wikidata.py` and `person_names.py`), `store.py` (six JSON map files in a local folder), `remote.py` (download/conditional upload to the Blob container `wikidata-cache` under `authorities/`), `fetch.py` (the only writer), `takeover.py` (one-time import of the old caches), `__main__.py` (CLI `fetch`, `pull`, `takeover`). `wikidata.py` and `person_names.py` become store readers. `jobs.py` gets `fetch-authorities`.

**Tech Stack:** Python 3 standard library, psycopg 3, `azure-storage-blob` / `azure-core` (already in `requirements.txt`), pytest.

**Spec:** `docs/superpowers/specs/2026-12-03-authority-store-design.md`

## Global Constraints

- Project language English (code, comments, docs, commit messages). No new dependencies.
- Store files: `wikidata-by-gnd.json`, `wikidata-by-bnf.json`, `wikidata-by-isni.json`, `wikidata-by-discogs.json`, `gnd-names.json`, `wikidata-labels.json`; entry `{"v": <value>, "at": "YYYY-MM-DD"}`; one JSON object per file.
- Blob prefix `authorities/` in the container named by `WIKIDATA_CACHE_CONTAINER` (default `wikidata-cache`).
- Maximum age 180 days; at most 20,000 old entries refreshed per run (missing IDs not capped); both parameters.
- Checkpoint upload every 600 s and at the end; conditional upload (ETag); on conflict merge (newer `at` per ID wins, tie: ours) and retry, give up after 3 conflicts in a row.
- Batch sizes as today: SPARQL 200 IDs, lobid search 100 IDs; pauses as today (lobid 0.25 s, SPARQL 1.0 s).
- `fetch-authorities` never writes to the database, holds no pipeline lock, ends its read transaction before the first request.
- `wikidata` and `person-names` never open a network connection to lobid/Wikidata.
- Long loops log through `catalogue.progress.Progress`.
- Run tests with `docker compose -p eerc-retro run --rm test pytest <paths>` (own Compose project, see AGENTS.md).

## Review Focus

1. A fetch killed mid-run (job timeout, crash) loses at most one checkpoint interval; started again it asks only what is still missing. → Task 4 test `test_restart_continues_after_checkpoint`.
2. Two writers upload the same file: the second merges instead of overwriting. → Task 3 test `test_conflict_merges_and_retries`.
3. A store file that is present but not valid JSON must stop the run, never be replaced by a near-empty file. → Task 2 test `test_broken_file_raises`.
4. ISNI keys spaced vs. unspaced must hit the same entry on write and read. → Task 4 test `test_isni_keys_are_normalised`, Task 5 test `test_wikidata_reads_spaced_isni`.
5. A consumer run with an empty or missing store must stop with a clear message instead of reporting "nothing found" for everybody. → Task 5 test `test_consumers_refuse_an_empty_store`.

---

### Task 1: Move the service clients into `catalogue/authorities/clients.py`

**Files:**
- Create: `catalogue/authorities/__init__.py` (docstring only), `catalogue/authorities/clients.py`
- Modify: `catalogue/wikidata.py`, `catalogue/person_names.py`
- Test: `tests/unit/catalogue/test_authority_clients.py` (moved tests), `tests/unit/catalogue/test_wikidata.py`, `tests/unit/catalogue/test_person_names.py`

**Interfaces:**
- Produces in `clients.py` (moved unchanged unless noted): `PROPERTIES`, `LOOKUP_TYPES`, `SCALAR`, `SPARQL_BATCH = 200`, `LOBID_BATCH = 100`, `PAUSE = 0.25`, `SPARQL_PAUSE = 1.0`, `NETWORK_ERRORS`; `build_query(id_type, ids) -> str`; `sparql(query: str) -> dict` (was `wikidata._fetch`); `get_json(url, what) -> dict | None` (was `person_names._get_json`); `lobid_search(ids: list[str]) -> dict` (was `_search_lobid`); `lobid_record(gnd: str) -> dict | None` (was `_fetch_json("gnd", …)`); `parse_lobid_search`, `gnd_preferred_name`, `build_label_query`, `parse_label_bindings`.
- Produces (new): `parse_items(json_result: dict) -> list[dict]`: one dict per item `{"wikidata": qid, "gnd": [...], "bnf": [...], "viaf": [...], "musicbrainz": [...], "discogs": [...], "isni": [...], "birth": [...], "death": [...]}`, every list sorted, ISNI normalised, dates via today's `_date`.
- Produces in `wikidata.py`: `rows_from_items(items: list[dict]) -> tuple[list[dict], list[tuple[str, str]]]`: merges items with the same QID, drops every (property, value) that occurs on two different QIDs, returns today's row format and the sorted ambiguous list. `parse_bindings(json_result)` stays as `rows_from_items(parse_items(json_result))`.

- [ ] **Step 1:** Move the tests of the moved functions into `test_authority_clients.py` (bodies unchanged, imports from `catalogue.authorities.clients`); add `test_parse_items_keeps_raw_values` (two bindings of one item with GND `1` and `2`, spaced ISNI `0000 0001 2345 6789` → `{"gnd": ["1", "2"], "isni": ["0000000123456789"], …}`) and to `test_wikidata.py` `test_rows_from_items_drops_values_shared_across_items` (items Q1 and Q2 both with VIAF `9` → both rows `viaf is None`, ambiguous `[("viaf", "9")]`; the same QID twice is not ambiguous).
- [ ] **Step 2:** Run `docker compose -p eerc-retro run --rm test pytest tests/unit/catalogue -q`. Expected: FAIL (import errors).
- [ ] **Step 3:** Move the code; leave no network code in `wikidata.py`/`person_names.py` except what Task 5 removes (they may import from `clients` until then).
- [ ] **Step 4:** Run the unit tests and `tests/integration/catalogue/test_person_names_refresh.py`. Expected: PASS.
- [ ] **Step 5:** Commit `Move lobid and Wikidata clients into catalogue.authorities`.

### Task 2: Local store `catalogue/authorities/store.py`

**Files:**
- Create: `catalogue/authorities/store.py`
- Test: `tests/unit/catalogue/test_authority_store.py`

**Interfaces:**
- Produces: `KINDS` (the six names without `.json`), `StoreError(Exception)`, `merge_entries(ours: dict, theirs: dict) -> dict` (per ID the entry with the later `at`; tie keeps ours), `class AuthorityStore(folder: Path)` with `get(kind, ident) -> tuple[object, bool]` (value, present), `put(kind, ident, value, at: date) -> None`, `due(kind, ids: Iterable[str], today: date, max_age_days: int = 180, refresh_cap: int = 20000) -> list[str]` (missing IDs in the given order, then entries with `at` older than `max_age_days`, oldest first, at most `refresh_cap`; duplicates removed), `entries(kind) -> dict[str, dict]`, `save() -> set[str]` (writes changed files atomically via temp file + `os.replace`, returns their file names), `is_empty() -> bool`, `file_name(kind) -> str` (static).

- [ ] **Step 1:** Tests: `test_put_get_save_reload`, `test_due_lists_missing_then_oldest_capped` (today 2027-06-01, entries at 2026-01-01, 2026-06-01, 2027-05-01; max age 180, cap 1 → `["new", "<2026-01-01 id>"]`), `test_merge_keeps_newer_entry`, `test_broken_file_raises` (file `gnd-names.json` with `{` → `StoreError` on load), `test_missing_folder_is_an_empty_store`, `test_save_writes_only_changed_files`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run them. Expected: PASS.
- [ ] **Step 5:** Commit `Add the local authority store`.

### Task 3: Blob sync with conditional upload `catalogue/authorities/remote.py`

**Files:**
- Create: `catalogue/authorities/remote.py`
- Modify: `tests/fake_blob.py`
- Test: `tests/unit/catalogue/test_authority_remote.py`, existing `tests/unit/catalogue/test_harvest_store.py` must stay green

**Interfaces:**
- Consumes: `store.merge_entries`, `store.KINDS`, `AuthorityStore.file_name`.
- Produces: `PREFIX = "authorities/"`, `StoreConflict(Exception)`, `download(client, folder: Path) -> dict[str, str | None]` (file name → ETag, None when the blob does not exist; existing local files are replaced), `upload(client, folder: Path, etags: dict[str, str | None], names: Iterable[str], max_conflicts: int = 3) -> dict[str, str | None]` (returns updated ETags).
- Upload rule: known ETag → `upload_blob(PREFIX + name, data, overwrite=True, etag=e, match_condition=MatchConditions.IfNotModified)`; ETag None → `overwrite=False`. On `ResourceModifiedError` / `ResourceExistsError`: download that blob, merge into the local file with `merge_entries`, write it, retry with the new ETag; after `max_conflicts` conflicts in a row raise `StoreConflict`.
- `FakeClient` gains: an ETag per blob (changes on every write), `download_blob(name).properties.etag`, `list_blobs` items with `etag` and `last_modified`, `upload_blob(name, data, overwrite=False, etag=None, match_condition=None)` that raises `ResourceModifiedError` on a stale ETag and an exception that is both `ResourceExistsError` and `FileExistsError` when the blob exists and `overwrite` is false; returns `{"etag": …}`. A helper `touch(name, data)` simulates another writer.

- [ ] **Step 1:** Tests: `test_download_returns_etags_and_none_for_missing`, `test_upload_creates_then_updates`, `test_conflict_merges_and_retries` (other writer adds ID `b` between download and upload → after upload the blob holds `a` and `b`), `test_gives_up_after_three_conflicts`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement `remote.py` and extend `FakeClient`.
- [ ] **Step 4:** Run them and `tests/unit/catalogue/test_harvest_store.py tests/integration/catalogue/test_jobs.py`. Expected: PASS.
- [ ] **Step 5:** Commit `Sync the authority store with conditional uploads`.

### Task 4: The fetch step `catalogue/authorities/fetch.py`

**Files:**
- Create: `catalogue/authorities/fetch.py`
- Test: `tests/integration/catalogue/test_authority_fetch.py`

**Interfaces:**
- Consumes: `clients.*`, `AuthorityStore`, `wikidata.person_ids(conn)`, `person_names.dnb_gnd_names(conn)`, `catalogue.persons.normalise_isni`, `Progress`.
- Produces: `STEPS = ("gnd", "bnf", "isni", "discogs", "names", "labels")`, `fetch_authorities(conn, store: AuthorityStore, *, today: date, steps: Sequence[str] = STEPS, max_age_days: int = 180, refresh_cap: int = 20000, limit: int | None = None, sparql=None, search=None, record=None, pause: float | None = None, checkpoint: Callable[[], None] | None = None, checkpoint_every: float = 600.0, clock=time.monotonic) -> dict[str, dict[str, int]]` (per step `asked`, `stored`, `failed`). `sparql`, `search`, `record` default to `clients.sparql`, `clients.lobid_search`, `clients.lobid_record`; `pause=None` means the default pauses, 0 none. `limit` caps the IDs asked per step (for runtime measurement).
- Behaviour:
  1. Read person IDs (`person_ids`), person GND/QID pairs and `dnb_gnd_names`; `conn.commit()`; no further database access.
  2. Steps `gnd`…`discogs`: IDs from `store.due("wikidata-by-<type>", …)` (ISNI normalised); per SPARQL batch, for each asked ID store the items from `parse_items` that carry it in that property (`[]` if none).
  3. `names`: GND IDs of persons plus every GND value in all `wikidata-by-*` entries, minus `dnb_gnd_names`; due ones via `lobid_search` batches (failure of a search → its IDs go one by one, as today), then `lobid_record` for IDs the search missed: record → `gnd_preferred_name`, None (404/410) → store `null`; `NETWORK_ERRORS` → count `failed`, store nothing.
  4. `labels`: QIDs of persons and of all stored items whose GND values have no name (neither DNB nor store); due ones via `build_label_query` batches; QIDs in the batch without a label → `null`.
  5. After every batch `store.save()`; when `clock() - last >= checkpoint_every` call `checkpoint()`; at the end `store.save()` and `checkpoint()`.

- [ ] **Step 1:** Tests (fake `sparql`/`search`/`record` like `Authorities` in `test_person_names_refresh.py`, `pause=0`): `test_asks_only_missing_and_old_ids`, `test_stores_empty_list_for_ids_without_item`, `test_isni_keys_are_normalised`, `test_names_include_gnd_ids_from_wikidata_answers_but_not_dnb_names`, `test_failed_lobid_id_is_not_stored`, `test_not_found_is_stored_as_null`, `test_labels_only_for_qids_without_gnd_name`, `test_limit_caps_each_step`, `test_checkpoint_called_by_clock_and_at_end`, `test_restart_continues_after_checkpoint` (fake `sparql` raises on the 3rd batch; a second call asks only the IDs after the 2nd batch), `test_no_transaction_open_while_asking` (as the existing person-names test), `test_database_unchanged`.
- [ ] **Step 2:** Run `docker compose -p eerc-retro run --rm test pytest tests/integration/catalogue/test_authority_fetch.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run it. Expected: PASS.
- [ ] **Step 5:** Commit `Add the fetch step for authority answers`.

### Task 5: `wikidata` and `person-names` read the store

**Files:**
- Modify: `catalogue/wikidata.py`, `catalogue/person_names.py`
- Test: `tests/integration/catalogue/test_person_names_refresh.py` (rewritten to fill a store), new `tests/integration/catalogue/test_wikidata_apply.py`, `tests/unit/catalogue/test_wikidata.py`, `tests/unit/catalogue/test_person_names.py`

**Interfaces:**
- Consumes: `AuthorityStore`, `rows_from_items`, `apply_authority_rows`.
- Produces: `wikidata.apply_from_store(conn, store) -> dict` (`rows`, `missing` per ID type, `ambiguous`, plus `apply_authority_rows` result); `wikidata.main(store_dir: Path)`; `person_names.refresh_person_names(conn, store: AuthorityStore, stats: dict | None = None) -> int` (stats keys as today: `dnb`, `lobid`, `wikidata`, `none`, `changed`, `unchanged`, plus `not_in_store`); `person_names.main(store_dir: Path)`. Both `main`s raise `SystemExit` with "authority store <dir> is empty: run `python -m catalogue.authorities pull` or the fetch-authorities job" when `store.is_empty()`.
- Removed: `wikidata.lookup`, `wikidata.cached_batches`, `person_names.lobid_names`, `fetch_names`, `wikidata_labels`, `NameMap`, `_from_cache`, `_read_cache`, `_cache_path` and their tests (their behaviour now lives in Tasks 4 and 6).
- Ambiguity: `rows_from_items` over all items read in one `apply_from_store` call (spec "Ambiguity").

- [ ] **Step 1:** Tests: port the outcome tests of `test_person_names_refresh.py` (names order DNB → lobid → Wikidata, `name_source`, withdrawn records, most frequent DNB spelling, unknown keeps the name) to a filled store; add `test_ids_missing_from_store_are_counted`, `test_wikidata_reads_spaced_isni`, `test_wikidata_result_equals_todays_rows_for_one_batch` (same SPARQL answer through `parse_bindings` vs. through store + `apply_from_store` → same `person` rows), `test_consumers_refuse_an_empty_store`, `test_consumers_open_no_connection` (monkeypatch `urllib.request.urlopen` to raise; both `main`s run green).
- [ ] **Step 2:** Run the two integration files and the unit tests. Expected: FAIL.
- [ ] **Step 3:** Implement and remove the old code.
- [ ] **Step 4:** Run `docker compose -p eerc-retro run --rm test pytest tests/unit tests/integration -q`. Expected: PASS.
- [ ] **Step 5:** Commit `Read authority answers from the store in wikidata and person-names`.

### Task 6: Takeover of the old caches `catalogue/authorities/takeover.py`

**Files:**
- Create: `catalogue/authorities/takeover.py`
- Test: `tests/unit/catalogue/test_authority_takeover.py`

**Interfaces:**
- Consumes: `AuthorityStore`, `clients.parse_items`, `clients.parse_label_bindings`, `normalise_isni`.
- Produces: `take_over(store: AuthorityStore, folders: list[Path]) -> dict[str, int]` (entries taken over per kind). Puts an entry only where the store has none or an older one.
- Reads, recursively in each folder: `<type>-<40 hex>.json` for type in gnd/bnf/isni/discogs (SPARQL results; each item filed under every value of that property it carries, ISNI normalised; items of the same ID merged by QID); `gnd-names.json` (id → name or null); `gnd-<id>.json` and `wikidata-<qid>.json` (`{"name": …}`, ID URL-unquoted); `labels-<40 hex>.json` (labels found only). `at` = the file's modification date. Unreadable files are counted as `skipped` and logged, not fatal. No `[]` entries are created.

- [ ] **Step 1:** Tests: `test_found_items_filed_under_every_value`, `test_isni_values_normalised`, `test_name_files_and_map_taken_over_with_null`, `test_labels_taken_over_without_null`, `test_no_empty_answers_invented`, `test_newer_store_entry_wins`, `test_broken_file_is_skipped`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run them. Expected: PASS.
- [ ] **Step 5:** Commit `Take over the old Wikidata and person-names caches`.

### Task 7: CLI, job command, workflow, docs

**Files:**
- Create: `catalogue/authorities/__main__.py`
- Modify: `catalogue/jobs.py`, `.github/workflows/catalogue-job.yml`, `docs/operations.md`, `README.md`, `docs/superpowers/specs/2026-12-03-authority-store-design.md`
- Test: `tests/integration/catalogue/test_jobs.py`, new `tests/unit/catalogue/test_authority_cli.py`

**Interfaces:**
- CLI `python -m catalogue.authorities`:
  - `fetch [--dir D] [--kinds K ...] [--limit N]`: download from Blob, `fetch_authorities` with `checkpoint` = `remote.upload` of the changed files, upload at the end. Default `--dir .cache/authorities`.
  - `pull [--dir D]`: `remote.download` only.
  - `takeover [--dir D] [--container] FOLDER ...`: download the store, with `--container` also sync the container's old blobs (`gnd/`, `bnf/`, `isni/`, `discogs/`, `person-names/`) into a temp folder (file mtime = blob `last_modified`) and add it to the folders, `take_over`, upload, print counts per kind. Runs on the laptop (the owner has Blob Data Contributor); this replaces the spec's `takeover/` upload folder.
- `jobs.py`: command `fetch-authorities [--kinds …] [--limit N]` (temp folder, same flow as CLI `fetch`); `wikidata` and `person-names` download only `authorities/` into a temp folder, call `main(folder)`, upload nothing. Update the module docstring.
- Workflow: option `fetch-authorities`; inputs `fetch_kinds` (empty = all, validated against `^(gnd|bnf|isni|discogs|names|labels)( (gnd|bnf|isni|discogs|names|labels))*$`) and `fetch_limit` (empty or digits); args `fetch-authorities --kinds <…> --limit <n>` only when given. Header comment lists the command.
- Docs: `operations.md` gets "Pipeline order after an import" (`persons` → `fetch-authorities` → `wikidata` → `person-names`) and "One-time rollout: authority store" (1. merge; 2. laptop: `takeover --container D:\catalogue-data\wikidata_cache .cache\person-names`, owner's OK; 3. staging `fetch-authorities` with `fetch_kinds=gnd`, `fetch_limit=2000`, read the runtime, extrapolate per kind; 4. one execution per kind, again if it ends before done; 5. `wikidata`, `person-names`; 6. later delete the old blobs `gnd/ bnf/ isni/ discogs/ person-names/`). README: local `pull` before local `wikidata`/`person-names` runs. Spec: replace the `takeover/` folder sentence with the laptop takeover.

- [ ] **Step 1:** Tests: `test_fetch_job_uploads_checkpoints_and_result` (fake fetch that calls `checkpoint`), `test_wikidata_job_downloads_store_and_uploads_nothing`, `test_person_names_job_downloads_store_and_uploads_nothing` (replace the old cache-sync tests), `test_cli_parses_kinds_and_limit`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement code, workflow and docs.
- [ ] **Step 4:** Run `docker compose -p eerc-retro run --rm test` (all tests incl. browser). Expected: PASS. Check the workflow with `actionlint` if available, else `python -c "import yaml,sys; yaml.safe_load(open('.github/workflows/catalogue-job.yml'))"`.
- [ ] **Step 5:** Commit `Add fetch-authorities job, CLI and rollout docs`.

### Final step: whole-branch review

- [ ] A fresh reviewer (most capable model) reviews the branch against the spec and this plan, with the Review Focus list. Fix findings, re-run all tests, push to `fix/retro-person-normalisation` (PR #26) and update the PR description.
