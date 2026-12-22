# Persons matched to the GND by name (#136) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fetch a snapshot of the GND's music persons, and let every build give persons without GND or Wikidata a GND ID when exactly one candidate fits their name and years, merging with an existing holder of that GND ID; plus a read-only report for the owner's sample.

**Architecture:** The streaming code of the GND works snapshot is generalised and reused for a second snapshot (`persons/gnd-music-persons.jsonl.gz`, reduced records). The name keys and the fit rule are pure functions in a new module `catalogue/gnd_by_name.py`. Stage B2 gets a step "gnd by name" between "kinds" and "profiles", which reuses the in-memory merge (`_Persons`, `_write`) and the Wikidata apply (`apply_rows`). The report runs the same functions on live.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL 17, lobid JSON lines, pytest in Docker.

**Spec:** `docs/superpowers/specs/2026-12-22-gnd-by-name-design.md`

## Global Constraints

- Commit messages end with `Refs #136` and the Co-Authored-By line.
- Tests run only under the project name `eerc-gnd136`: `docker compose -p eerc-gnd136 run --rm test pytest <paths>`. Check `docker ps` for a running build first; if one runs, ask.
- No network calls in tests or during work, no fetch job, no build, no Azure workflow.
- The build asks no service. Without a persons snapshot the step is skipped and the build goes on.
- Only rows with `kind = 'person'`, `gnd is null` and `wikidata is null` are matched.
- When in doubt, no link.
- The owner decided to merge even when Discogs, BnF or SBN IDs differ. The kept row keeps its own IDs.
- No migration is needed.
- Code, comments and docs are in English.

## Review Focus

1. Two unlinked rows ("Frank Luther", "Frank Luther (2)") that match the same GND, with no existing holder: the result is one row with the GND, and the credits of both rows. Test in Task 3.
2. A matched row whose GND is held by a row with a different Discogs ID: they are merged, the holder keeps its Discogs ID, and `gnd_by_name_merged_id_differs` counts 1. Test in Task 3.
3. A `--resume` after B2 ran with the step: the step runs again over rows that already carry the GND. It must find nothing more to do, and it must not crash on the unique key. Test in Task 3.
4. Names with characters that break naive splitting: a trailing ", Jr.", Cyrillic names, and a name with two commas. They give a key or a clear skip reason, never an exception. Test in Task 2.
5. A snapshot stream cut in the middle: no file and no marker are left. The existing works behaviour must hold for persons too. Test in Task 1.

---

### Task 1: Persons snapshot and job `fetch-gnd-persons`

**Files:**
- Modify: `catalogue/works/snapshot.py`: move the streaming, marker, upload, download and completeness code behind a `Spec`. The works module keeps its public names (`fetch_gnd`, `upload`, `download`, `require_complete`, `count_records`, `read_gnd`, `SnapshotMissing`, `StreamBroken`, `PREFIX`, `SNAPSHOT_FILE`, `MARKER_FILE`) working as today.
- Create: `catalogue/gnd_snapshots.py`: `Spec`, the generic functions, and `PERSONS: Spec`.
- Modify: `catalogue/jobs.py`: command `fetch-gnd-persons`.
- Modify: `.github/workflows/catalogue-job.yml`: add the option `fetch-gnd-persons` and a line in the header comment.
- Modify: `README.md` and `docs/operations.md` (next to the `fetch-gnd-works` lines); in `docs/pipeline.md`, the Inputs table and the Jobs table.
- Test: `tests/unit/catalogue/test_gnd_snapshots.py`; `tests/integration/catalogue/test_jobs.py` (job list and upload).

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Spec: label: str; url: str; count_url: str; prefix: str; file: str; marker: str; reduce: Callable[[dict], dict] | None = None`
  - `fetch(spec: Spec, dest: Path, opener=urllib.request.urlopen, sleep=time.sleep) -> int`, `upload(spec, client, folder) -> None`, `download(spec, client, folder) -> Path`, `require_complete(spec, path) -> None` and `read(spec, path) -> Iterator[dict]`, all in `catalogue/gnd_snapshots.py`. `SnapshotMissing` and `StreamBroken` move there too, and `works.snapshot` re-exports them.
  - `PERSONS = Spec(label="fetch-gnd-persons", url=<lobid search, q=POOL, filter=type:Person, format=jsonl>, count_url=<same, format=json, size=0>, prefix="persons/", file="gnd-music-persons.jsonl.gz", marker="gnd-music-persons.done.json", reduce=reduce_person)`. `POOL` and `MUSIC_OCCUPATIONS` are copied verbatim from the spec section "Snapshot". The URL is built with `urllib.parse.urlencode`.
  - `reduce_person(record: dict) -> dict` returns `{"gnd", "name", "variants", "birth", "death", "types", "occupations"}`. Dates and types are handled as in `catalogue.authorities.clients.gnd_profile` (reuse its helpers). `occupations` is a list of labels.

- [ ] **Step 1: Write the failing tests**

Use a fake opener as in `tests/unit/catalogue/works/test_work_snapshot.py` (read it first and copy its fake):
- `test_persons_snapshot_keeps_reduced_records`: two lobid records in the stream. The file then holds two lines equal to `reduce_person(record)`. The marker says `records: 2`.
- `test_persons_snapshot_cut_stream_leaves_nothing`: the count says 3, the stream delivers 1. With `RETRIES` exhausted (pass `sleep=lambda s: None`), there is no `.jsonl.gz` and no marker.
- `test_reduce_person`: the Edvard Moritz record (`gndIdentifier` 1024128849, `preferredName` "Moritz, Edvard", `dateOfBirth` ["1891-02-23"], `dateOfDeath` ["1974-09-30"], occupations Komponist/Geiger/Dirigent) gives exactly the 7 keys.
- In `test_jobs.py`:
  - add `"fetch-gnd-persons"` to the command loop at line 51;
  - add `test_fetch_gnd_persons_job_uploads_snapshot`, modelled on `test_fetch_gnd_works_job_uploads_snapshot`.

- [ ] **Step 2: Run them to see them fail**

Run: `docker compose -p eerc-gnd136 run --rm test pytest tests/unit/catalogue/test_gnd_snapshots.py tests/integration/catalogue/test_jobs.py -q`
Expected: FAIL (`ModuleNotFoundError: catalogue.gnd_snapshots`, unknown command)

- [ ] **Step 3: Implement** the generic module, `PERSONS`, the works wrappers and the job. Log lines use `spec.label`. Update the workflow and the docs.

- [ ] **Step 4: Run these tests and the existing works snapshot tests**

Run: `docker compose -p eerc-gnd136 run --rm test pytest tests/unit/catalogue/test_gnd_snapshots.py tests/unit/catalogue/works/test_work_snapshot.py tests/integration/catalogue/test_jobs.py -q`
Expected: PASS

- [ ] **Step 5: Commit** with message `Fetch a snapshot of the GND's music persons` and `Refs #136`.

---

### Task 2: Rule functions `catalogue/gnd_by_name.py`

**Files:**
- Create: `catalogue/gnd_by_name.py`
- Create: `catalogue/data/gnd_by_name_exceptions.csv` (header only: `person,gnd,reason`)
- Test: `tests/unit/catalogue/test_gnd_by_name.py`

**Interfaces:**
- Consumes: `catalogue.roles.PERFORMING`; reduced records from Task 1.
- Produces:
  - `our_key(name: str) -> tuple[str | None, str | None]` returns (key, skip reason), with the reason one of `"one_word"`, `"initials"`, `"composite"`.
  - `gnd_key(name: str) -> str | None`
  - `index_candidates(records: Iterable[dict]) -> dict[str, list[dict]]`: key -> records, over the preferred name and the variants. A record appears once per key.
  - `fit(candidate: dict, y0: int, performing: bool) -> str` returns `"fits"`, `"no_dates"`, `"too_young"` or `"dead"`.
  - `@dataclass class Decision: outcome: str; gnd: str | None; candidate: dict | None; candidates: list[tuple[dict, str]]`
  - `decide(name: str, y0: int | None, performing: bool, index: dict, exceptions: set[tuple[str, str]] = frozenset(), person_ids: Iterable[str] = ()) -> Decision`
  - `load_exceptions(path=...) -> set[tuple[str, str]]`

`decide` returns one of these outcomes, in this order:
- `one_word`, `initials` or `composite`: from `our_key`;
- `no_years`: `y0` is None;
- `no_candidate`: nothing under the key;
- otherwise each candidate gets its verdict from `fit`:
  - `linked` (with `gnd` and `candidate`) when exactly one verdict is `fits` and every other one is `too_young`, unless one of `person_ids` (e.g. `"discogs:409830"`) is listed with that GND in `exceptions`, which gives `exception`;
  - `several` when more than one is `fits`;
  - `blocked` when one is `fits` but another is `no_dates` or `dead`;
  - `no_dates` when none fits and at least one is `no_dates`;
  - `dates_misfit` otherwise.
- `Ruling (plan):` the spec has no outcome for "blocked". It gets its own name, so the owner can see it in the counts.

The rules, from the spec section "The rule":
- `our_key`:
  - Drop `\s*\(\d+\)$`.
  - `composite` if the name holds ` and `, ` & `, ` und `, ` - `, ` / ` (case-insensitive) or more than one comma.
  - With one comma: "Surname, Given". Otherwise the last word is the surname and the rest the given names.
  - `one_word` if there are no given names. `initials` if the given names are only initials such as `J.` or `J. R.`.
  - The key is `normalise(f"{surname}, {given}")`.
- `gnd_key`: the first two comma parts of the GND name, normalised. `None` if there is no comma.
- `normalise`: NFKD, drop combining marks, casefold, periods to spaces, whitespace collapsed, spaces around the comma removed (`"moritz,edvard"`).
- `fit`:
  - `no_dates` without a birth year;
  - `too_young` if `birth + 15 > y0`;
  - `dead` if `performing` and the death year is known and `< y0 - 1`;
  - else `fits`. Years are the first 4 digits of the date.

- [ ] **Step 1: Write the failing tests**

```python
def test_our_key():
    assert our_key("Edvard Moritz") == ("moritz,edvard", None)
    assert our_key("Frank Luther (2)") == ("luther,frank", None)
    assert our_key("Ludwig van Beethoven") == ("beethoven,ludwig van", None)
    assert our_key("Moritz, Edvard") == ("moritz,edvard", None)
    assert our_key("Kahn") == (None, "one_word")
    assert our_key("J. Young") == (None, "initials")
    assert our_key("Collins And Harlan") == (None, "composite")
    assert our_key("Hammerstein - Kern") == (None, "composite")
    assert our_key("Styne, Kahn, Cahn") == (None, "composite")

def test_our_key_odd_names_never_raise():
    for name in ("Sammy Davis, Jr.", "Фёдор Шаляпин", "  ", "(2)", "Müller,  Hans"):
        our_key(name)
    assert our_key("Müller,  Hans") == ("muller,hans", None)

def test_gnd_key():
    assert gnd_key("Kreuder, Peter, Sr.") == "kreuder,peter"
    assert gnd_key("Rachmaninov, Sergej Vasilʹevič") == "rachmaninov,sergej vasilʹevic"
    assert gnd_key("Platon") is None
```

Fit and decide tests, using small candidate dicts in the reduced shape:
- `test_edvard_moritz_links`: one candidate 1891–1974, `y0=1941`, performing, gives `linked` with gnd `1024128849`.
- `test_rachmaninoff_links_through_a_variant`: index built from a record whose variant is "Rachmaninoff, Sergei".
- `test_father_and_son_are_several`: Kreuder 1905 and 1870, y0 1931, not performing.
- `test_an_undated_namesake_blocks`.
- `test_hugo_wolf_is_blocked`: composer 1860–1903 and violinist 1871–, y0 1927, performing, gives `blocked`.
- `test_too_young_namesake_does_not_block`: a candidate born 1950 next to one born 1900, y0 1940.
- `test_no_years`, `test_no_candidate`, and `test_exception_listed_pair` (`{("discogs:7337203", "1024128849")}`, `person_ids=["discogs:7337203"]`, gives `exception`).

- [ ] **Step 2: Run them to see them fail**

Run: `docker compose -p eerc-gnd136 run --rm test pytest tests/unit/catalogue/test_gnd_by_name.py -q`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement the module.** Its docstring states the rule and the usage line of the report (Task 4).

- [ ] **Step 4: Run the tests**

Same command. Expected: PASS.

- [ ] **Step 5: Commit** with message `Match names and years against GND candidates` and `Refs #136`.

---

### Task 3: B2 step "gnd by name" and build wiring

**Files:**
- Modify: `rebuild/stage_b_persons.py`:
  - new `link_gnd_by_name(conn, store, snapshot: Path | None) -> dict[str, int]`;
  - `run_persons(conn, store_dir, gnd_persons: Path | None = None)` calls it after "kinds" and before "profiles".
- Modify: `rebuild/build.py`: `build(..., gnd_persons: Path | None = None)`, passed to B2. CLI option `--gnd-persons` (optional, path to the snapshot file).
- Modify: `rebuild/job.py`: `download_references` also downloads the persons snapshot with `gnd_snapshots.download(PERSONS, ...)`. If it is missing (`SnapshotMissing`), it logs a warning and uses `None`. It returns `(store, works, persons)`, and the job passes `persons` to `build`.
- Modify: `docs/pipeline.md`: the B2 row and the local build command (`--gnd-persons /data/persons/gnd-music-persons.jsonl.gz`).
- Test: `tests/rebuild/test_stage_b_persons.py`, `tests/rebuild/test_job.py` (adapt to the 3-tuple)

**Interfaces:**
- Consumes: `our_key`, `index_candidates`, `decide`, `load_exceptions` (Task 2); `gnd_snapshots.read(PERSONS, path)` and `require_complete` (Task 1); `_Persons`, `_write`, `apply_rows`, `rows_from_items`, `PERFORMING`.
- Produces: the counts are `gnd_by_name_<outcome>` for every outcome of Task 2 (`linked`, `several`, `blocked`, `no_dates`, `dates_misfit`, `no_candidate`, `no_years`, `one_word`, `initials`, `composite`, `exception`), plus `gnd_by_name_merged` and `gnd_by_name_merged_id_differs`. All keys are always present, `0` when the step is skipped.

`link_gnd_by_name` does this:
1. If `snapshot` is `None`: log and return all-zero counts.
2. Otherwise `require_complete`, then index the candidates and load the exceptions.
3. Read the rows to match: `id, name, discogs, bnf, sbn` of `person where kind = 'person' and gnd is null and wikidata is null`.
4. Read, with one query over `mention_person` join `mention`, per person: `min(year_from)` and whether any `role_category = any(PERFORMING)`.
5. Get a `decide` for each row.
6. Load `_Persons` with the columns `apply_rows` uses, plus `name` and `name_source` held aside by id.
7. Process the linked rows **in order of their credit count, descending** (ties by id):
   - If `index[("gnd", g)]` names a row: `merge(holder, row)`. Count `merged`, and `merged_id_differs` if any of `discogs`, `bnf` or `sbn` is set on both and differs.
   - Otherwise set `row["gnd"] = g` (`_remove`/`_add`, `changed.add`), and fill `birth_text`/`death_text` from the candidate where empty. Remember `(id, candidate name)` for the name update.
   - A second linked row with the same GND then finds the first one as holder.
8. `_write(conn, persons, [])`. Then for the remembered rows that still exist: `update person set name = %s, name_source = 'gnd'`.
9. Apply the stored `wikidata-by-gnd` items of the new GND IDs: `rows_from_items` over `store.get("wikidata-by-gnd", g)` values, then `apply_rows(conn, rows)`.
10. `commit`, then log and return the counts.

Rows that already carry a GND are not selected (step 3), so a resumed B2 links nothing twice.

- [ ] **Step 1: Write the failing tests**

Each test writes a small snapshot with `gnd_snapshots` helpers (or writes the gz lines plus marker by hand) into `tmp_path`, and uses `_person` and `_credit` (role and year) from the file:
- `test_edvard_moritz_gets_his_gnd`:
  - `_person(conn, "Edvard Moritz", discogs="7337203")` with one performer credit in 1941;
  - afterwards the row has gnd `1024128849`, name `"Moritz, Edvard"`, name_source `gnd` and birth_text `1891-02-23`;
  - `gnd_by_name_linked == 1`.
- `test_link_merges_with_the_holder_of_the_gnd`:
  - the holder is `_person(conn, "Burr, Henry", gnd="1217250875", discogs="3068291", name_source="gnd")`, the other row `"Henry Burr"` with discogs 409830 and a vocal credit in 1902;
  - afterwards there is one row with discogs 3068291, and both credits point at it;
  - `merged == 1` and `merged_id_differs == 1`.
- `test_two_unlinked_rows_with_one_gnd_become_one`: "Frank Luther" and "Frank Luther (2)".
- `test_ensemble_and_wikidata_rows_are_left_alone`: a row with kind `ensemble`, and a row with a wikidata ID, both with a matching name. Neither changes.
- `test_without_snapshot_the_step_is_skipped`: `snapshot=None` gives all counts 0 and no change.
- `test_running_twice_links_nothing_more`.
- `test_run_persons_reports_gnd_by_name_counts`: `run_persons(conn, fixture_store)` gives `"gnd_by_name_linked" in counts`.

- [ ] **Step 2: Run them to see them fail**

Run: `docker compose -p eerc-gnd136 run --rm test pytest tests/rebuild/test_stage_b_persons.py -q -k "gnd or moritz or luther or holder or ensemble_and"`
Expected: FAIL (`ImportError: link_gnd_by_name`)

- [ ] **Step 3: Implement the step and the wiring**

- [ ] **Step 4: Run the B2, build and job tests**

Run: `docker compose -p eerc-gnd136 run --rm test pytest tests/rebuild/test_stage_b_persons.py tests/rebuild/test_job.py tests/rebuild/test_build.py -q`
Expected: PASS

- [ ] **Step 5: Commit** with message `Link persons to the GND by name in build stage B2` and `Refs #136`.

---

### Task 4: Report `python -m catalogue.gnd_by_name report`

**Files:**
- Modify: `catalogue/gnd_by_name.py`: `write_report`, `main`
- Modify: `README.md`: the list of read-only checks
- Test: `tests/integration/catalogue/test_gnd_by_name_report.py`

**Interfaces:**
- Consumes: Task 2 functions; `decide_kind`, `ROLE_COUNTS_SQL`, `KIND_COLUMNS`, `load_placeholders` (from `catalogue.person_kinds`); `gnd_snapshots.read/require_complete` (Task 1); `person_figures` for credits.
- Produces: `write_report(conn, snapshot: Path, out: Path, sample: int = 50, seed: int = 136) -> dict[str, int]`. It writes:
  - `links.csv`, columns `person_id, name, discogs, credits, first_year, last_year, roles, gnd, gnd_name, birth, death, occupations, merge_with_id, merge_with_name, merge_with_discogs`. `merge_with_*` is the live row that holds the GND now, or a second linked row with the same GND.
  - `several.csv`, columns `person_id, name, discogs, credits, first_year, outcome, candidates`. It covers `several` and `blocked`. `candidates` is `gnd name birth–death verdict` joined by `" | "`.
  - `sample.csv`: the `links.csv` columns, holding the `sample` links with the most credits plus `sample` random others (`random.Random(seed)`).

  It returns the rows per file plus the counts per outcome. CLI: `report OUT_DIR --snapshot PATH`, with `statement_timeout = '300s'`. It prints the counts. It is read-only, and the kind comes from `decide_kind`, not from `person.kind`.

- [ ] **Step 1: Write the failing test** `test_report_files`:
  - live rows: "Edvard Moritz" (Discogs, performer credit in 1941), the "Henry Burr" pair as in Task 3, "Odeon-Orchester" (gets kind ensemble from `decide_kind` and must not appear), and the two Kreuder candidates for "Peter Kreuder";
  - person rows are unchanged afterwards;
  - `links.csv` has Moritz and Burr, and Burr's `merge_with_discogs` is `3068291`;
  - `several.csv` has Kreuder;
  - `sample.csv` holds both links.

- [ ] **Step 2: Run it to see it fail**

Run: `docker compose -p eerc-gnd136 run --rm test pytest tests/integration/catalogue/test_gnd_by_name_report.py -q`
Expected: FAIL (`ImportError: write_report`)

- [ ] **Step 3: Implement** `write_report` and `main`. Add the README line.

- [ ] **Step 4: Run the tests of all tasks**

Run: `docker compose -p eerc-gnd136 run --rm test pytest tests/unit/catalogue/test_gnd_snapshots.py tests/unit/catalogue/works/test_work_snapshot.py tests/unit/catalogue/test_gnd_by_name.py tests/integration/catalogue/test_gnd_by_name_report.py tests/integration/catalogue/test_jobs.py tests/rebuild/test_stage_b_persons.py tests/rebuild/test_job.py tests/rebuild/test_build.py -q`
Expected: PASS

- [ ] **Step 5: Commit** with message `Report the GND links by name for the owner's sample` and `Refs #136`.

---

## After the tasks (not for the implementer)

- Whole-branch review, then the full suite under `-p eerc-gnd136`.
- Push and open a PR with `Refs #136`. The PR is based on #270; its base changes to `main` once #270 is merged.
- Comment in #136 with the measured numbers and decisions.
- Rollout as in the spec. `fetch-gnd-persons` on staging, the owner's check of the sample and the build each need the owner's OK.
