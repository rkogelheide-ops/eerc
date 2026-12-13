# SBN (ICBSA) import: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Harvest the 78 rpm and cylinder records of the Italian union catalogue SBN into a raw snapshot, and import it as the fifth source `sbn`, with SBN authority IDs as person IDs.

**Architecture:** A harvest script (`catalogue/harvest/sbn.py`) drives `yaz-client` in a small container, queries label × year, filters by the measured rule and writes `sbn_records.jsonl` in the BnF raw form. An importer (`catalogue/importers/sbn.py`) follows the existing importer contract. Migration 018 adds the source row and `person.sbn`. Persons, the Wikidata lookup (P396) and the person page learn the new ID kind.

**Tech Stack:** Python 3.15, PostgreSQL, YAZ (`yaz-client`, Debian package `yaz`), pytest, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-13-sbn-import-design.md` (issue #151). Sample findings: comments on #151.

## Global Constraints

- Source code `sbn`. Source row: `('sbn', 'OPAC SBN (ICCU)', 'holding', 'CC BY 3.0 IT', 'Fonte: OPAC SBN (ICCU)', true)`.
- Z39.50 target `opac.sbn.it:2100`, database `nopac`, `format unimarc`, at most 50 records per `show`.
- Search attributes: publisher `@attr 1=1018`, single year `@attr 1=31 <year>`, record ID `@attr 1=1032 <BID>` (BID = `001` without `IT\ICCU\` and without backslashes, e.g. `DDS1855683`).
- Undated rest of a label: `@not <label query> <@or over @attr 1=31 for every year 1800-2030>` (verified 2026-12-13: Columbia gives 106 = 31,345 total − 31,239 over the years).
- Default year range 1890-1970; default pause 1 s between requests; request timeout 60 s.
- Selection rule (spec, "Selection rule"): `126 $a[0:2]` in (`ad`, `fu`), or 215 speed 60-100 rpm/giri (space optional, decimal comma allowed), or 215 contains "Cilindro" (case-insensitive).
- Person hint format `sbn:<value of $3>`, e.g. `sbn:IT\ICCU\DDSV\025927`; Wikidata property P396.
- `person.sbn`: plain index, not unique, not in `UNIQUE_IDS`.
- Project language English; commits name the issue (`Refs #151`) and end with the Co-Authored-By line.
- AGENTS.md: no full harvest, no full local import and no staging job without the owner's OK; check `pg_stat_activity` before a long local write; tests in this worktree run as `docker compose -p eerc-sbn-import run --rm test ...`.
- Check free disk space on C: (`df -h /c`) before building images (memory: the disk is nearly full).

## Review Focus

1. **An empty page while hits remain** (the server timeout at deep offsets) must stop the harvest with an error naming label, year and offset. It must never be logged and skipped. Test in Task 3.
2. **A disc found under two labels** (e.g. "La Voce del Padrone" and "Grammofono") must appear once in `sbn_records.jsonl`, also across a resumed run. Test in Task 3.
3. **A resumed run after a crash in the middle of a query** must not duplicate or lose pages. Test in Task 3.
4. **A record without `464`, without `071`, without `922` and without `210 $d`** must still import: one mention with an empty matrix and a year taken from `100`. Test in Task 4.
5. **SBN IDs on Wikidata items with several P396 values** must not break `rows_from_items` or `merge_persons`: the first value is stored, and no merge happens on SBN alone. Test in Task 6.

---

## File structure

| File | Responsibility |
|---|---|
| `catalogue/harvest/sbn_marc.py` (new) | ISO 2709 → raw dict; selection rule; small record accessors. No network. |
| `catalogue/harvest/sbn.py` (new) | Harvest CLI: queries, paging, state, de-duplication, done marker, label report. Talks to Z39.50 only through a `Runner`. |
| `catalogue/harvest/Dockerfile.sbn` (new) | Python + Debian `yaz`, for the harvest only. |
| `catalogue/harvest/sbn_labels.txt` (new) | Search terms, one per line. |
| `catalogue/importers/sbn.py` (new) | Importer contract (`read`, `derive`, `record_title`, `issues`). |
| `catalogue/data/sbn_libraries.csv` (new) | `code,name` for the holding libraries. |
| `catalogue/db/migrations/018_sbn.sql` (new) | Source row, `person.sbn` with index. |
| `tests/fixtures/catalogue/sbn/records.mrc` (new) | Real SBN records in ISO 2709 (parser tests). |
| `tests/fixtures/catalogue/sbn_records.jsonl`, `sbn_done.json` (new) | The same records in raw form (importer tests, under the real file names). |
| `compose.yaml` | Service `harvest-sbn` with profile `harvest`. |
| `catalogue/importers/__main__.py`, `catalogue/harvest_store.py`, `.github/workflows/catalogue-job.yml`, `catalogue/disc_merge.py`, `catalogue/works/titles.py` | Register the source. |
| `catalogue/persons.py`, `catalogue/authorities/{clients,fetch,takeover,__main__}.py`, `catalogue/wikidata.py` | The `sbn` ID kind. |
| `catalogue/web/queries/recordings.py`, `catalogue/web/queries/persons.py` | SBN link on person and recording pages. |
| `README.md`, `catalogue/harvest/README.md`, `docs/operations.md` | Commands, harvest table, staging order. |

---

### Task 1: ISO 2709 parser, selection rule and fixtures

**Files:**
- Create: `catalogue/harvest/sbn_marc.py`, `catalogue/harvest/Dockerfile.sbn`, `tests/fixtures/catalogue/sbn/records.mrc`, `tests/unit/catalogue/test_sbn_marc.py`
- Modify: `compose.yaml` (service `harvest-sbn`), `tests/fixtures/catalogue/README.md` (fixture origin)

**Interfaces:**
- Produces:
  - `parse_iso2709(data: bytes) -> list[dict]`: each dict `{"leader": str, "cf": {tag: value}, "df": [[tag, ind1, ind2, [[code, value], ...]], ...]}` (the BnF raw form used by `catalogue.importers.common.marc_fields/subfields`). Decoding is UTF-8 (`errors="replace"`). The non-sorting markers `\x88`/`\x89` are kept here and stripped in the importer.
  - `in_scope(record: dict) -> bool`: the selection rule.
  - `level(record: dict) -> str`: leader position 8 (`"0"`, `"1"`, `"2"`).
  - `bid(record: dict) -> str`: `001` without `IT\ICCU\` and backslashes.
  - `side_ids(record: dict) -> list[str]`: the `001` values embedded in the `464 $1` fields, as BIDs.
  - `labels_of(record: dict) -> list[str]`: the `210 $c` and `071 $c` values, stripped of surrounding brackets and whitespace.

- [ ] **Step 1: Container.** `Dockerfile.sbn`: `FROM python:3.15-slim`, `apt-get install -y --no-install-recommends yaz`, `WORKDIR /app`. In `compose.yaml`, add service `harvest-sbn` (profile `harvest`, build `catalogue/harvest/Dockerfile.sbn`, volumes `.:/app:ro` and `${CATALOGUE_DATA_DIR:-D:/catalogue-data}/sbn:/data`, `entrypoint: ["python", "-m", "catalogue.harvest.sbn"]`). Check: `docker compose -p eerc-sbn-import --profile harvest run --rm --entrypoint yaz-client harvest-sbn -V` prints a version.

- [ ] **Step 2: Fixture.** Fetch these real records into `tests/fixtures/catalogue/sbn/records.mrc`. Use one `yaz-client -m /data/records.mrc` session in the container with `find @attr 1=1032 <BID>` and `show 1` per ID, then copy the file into the fixtures folder. In the fixture README, document the IDs and that the file is OPAC SBN data (CC BY 3.0 IT).

| Case | BID |
|---|---|
| disc, 2 sides, 2 matrices, `922`, ICBSA | `DDS1855683` (Brunswick 58268, matrices `E 362..`/`E 36253`, 1931 16/03 New York) |
| disc, 2 sides, no matrix, non-sorting title | `DDS0554632` |
| disc, matrix count ≠ side count | `DDS0515474` |
| disc without side records (level 0) | `DDS0574564` |
| side record (level 2) | `DDS2072129` |
| cylinder (`126` `fu`) | `DDS0832434` |
| LP (`126` `ab`) | `SBT0083692` |
| CD (`126` `ag`) | `LIG0496253` |
| 78 rpm in 215, no `126` | `LO10917548` |
| 80 rpm | `DDS1878063` |
| "78,26 rpm" | `DDS0223378` |
| cardboard disc | `DDS0557501` |

- [ ] **Step 3: Write the failing tests** in `tests/unit/catalogue/test_sbn_marc.py`, reading the fixture once:
  - `test_parse_reads_all_fixture_records`: 12 records; the `001` of the first is `IT\ICCU\DDS\1855683`.
  - `test_parse_keeps_subfields_in_order`: in `DDS1855683`, the `071` fields are `[["071","0","1",[["a","58268"],["c","Brunswick"]]], ...]` and the `922` is `[["p","1931"],["q","16/03"],["s","New York"]]`.
  - `test_in_scope_by_code_text_and_cylinder`: true for `DDS1855683`, `DDS0832434`, `LO10917548`, `DDS1878063`, `DDS0223378`, `DDS0557501`, `DDS2072129`; false for `SBT0083692` and `LIG0496253`.
  - `test_in_scope_text_rule` (parametrised on synthetic records with only a 215): "78 rpm", "78rpm", "78 giri", "80 rpm", "78,26 rpm", "1 Cilindro" → True; "33 1/3 rpm", "45 rpm", "160 rpm", "1 disco sonoro 30 cm" → False.
  - `test_level_bid_side_ids_labels`: `level` of `DDS2072129` is "2"; `side_ids(DDS1855683) == ["DDS1855684", "DDS1855685"]`; `labels_of(DDS1855683)` contains "Brunswick".

- [ ] **Step 4: Run, expect FAIL** (module missing): `docker compose -p eerc-sbn-import run --rm test pytest tests/unit/catalogue/test_sbn_marc.py -v`

- [ ] **Step 5: Implement `catalogue/harvest/sbn_marc.py`.** The parser follows ISO 2709: record length in leader[0:5], base address in leader[12:17], directory entries of 12 bytes, field terminator `\x1e`, subfield delimiter `\x1f`, record terminator `\x1d`. Tags below `010` are control fields. Speed regex: `(\d+)(?:[.,]\d+)?\s*(?:rpm|giri)`; in scope if the integer part is between 60 and 100.

- [ ] **Step 6: Run, expect PASS.** Same command.

- [ ] **Step 7: Commit** `Parse SBN UNIMARC records and select 78 rpm and cylinders` (`Refs #151`).

### Task 2: Raw fixture for the importer

**Files:**
- Create: `tests/fixtures/catalogue/sbn_records.jsonl`, `tests/fixtures/catalogue/sbn_done.json`
- Modify: `catalogue/harvest/extract_fixtures.py` (docstring: the SBN fixtures come from `sbn/records.mrc`, see below)

**Interfaces:**
- Consumes: `parse_iso2709`, `in_scope` (Task 1).
- Produces: the importer fixtures under the real file names: in-scope records only, one JSON line each in the raw form. Also `sbn_done.json` = `{"records": <n>, "date": "2026-12-13", "labels": ["Brunswick", "Pathe", "Gramophone", "Durium"], "years": [1890, 1970], "report": {}}`.

- [ ] **Step 1:** Write the JSONL from the `.mrc` with a one-off command: `python -c` with `parse_iso2709` and `in_scope`, one record per line, `ensure_ascii=False`. Note the command in the fixture README. Expected: 10 lines (the LP and the CD drop out).
- [ ] **Step 2: Commit** `Add SBN importer fixtures` (`Refs #151`).

### Task 3: Harvest script

**Files:**
- Create: `catalogue/harvest/sbn.py`, `catalogue/harvest/sbn_labels.txt`, `tests/unit/catalogue/test_sbn_harvest.py`
- Modify: `catalogue/harvest/README.md` (table row and section "SBN": selection rule, queries, licence, measured runtime)

**Interfaces:**
- Consumes: Task 1 (`parse_iso2709`, `in_scope`, `level`, `bid`, `side_ids`, `labels_of`), `catalogue.progress.Progress`.
- Produces:
  - `class Runner(Protocol)`: `hits(query: str) -> int`; `fetch(query: str, start: int, count: int) -> list[dict]` (parsed records; `start` is 1-based).
  - `class YazRunner(Runner)`: one `yaz-client` subprocess per call (`base nopac`, `format unimarc`, `find <query>`, `show <start>+<count>`, `quit` on stdin; `-m <tmpfile>`; timeout 60 s). The hit count is parsed from "Number of hits: N"; records are parsed from the temp file.
  - `label_query(label: str) -> str`: `@attr 1=1018 "<label>"` (quotes inside the label escaped).
  - `year_query(label, year) -> str`: `@and <label_query> @attr 1=31 <year>`.
  - `rest_query(label) -> str`: `@not <label_query> <@or chain over years 1800-2030>`.
  - `harvest(runner: Runner, out: Path, labels: list[str], years: range, pause: float = 1.0, limit: int | None = None, sleep=time.sleep) -> dict`: returns the report `{label: {"total", "years_sum", "rest", "kept"}}`.
  - Files in `out`: `sbn_records.jsonl`, `sbn_state.json` (`{"done": [<query>, ...], "current": {"query": str, "next": int} | null}`), `sbn_done.json` (as in Task 2, with the real report), `sbn_labels_found.tsv` (`label<TAB>count`, written by `--report-labels`).
  - CLI: `python -m catalogue.harvest.sbn <outdir> [--labels FILE] [--years 1890-1970] [--pause 1.0] [--limit N] [--report-labels]`.

- [ ] **Step 1: Write the failing tests** with a `FakeRunner(records_by_query: dict[str, list[dict]], fail_at: dict[str, int] = {})` built from the Task 1 fixture, and `sleep=lambda s: None`:
  - `test_pages_each_year_and_the_rest`: with 120 records under one year query, `fetch` is called with starts 1, 51, 101; the report gives `total`, `years_sum` and `rest` from `hits`.
  - `test_keeps_only_in_scope_records`: the LP and the CD from the fixture are not written.
  - `test_same_disc_under_two_labels_written_once`: the record appears under two labels; one line in `sbn_records.jsonl`.
  - `test_empty_page_while_hits_remain_stops`: `fetch` returns `[]` at start 51 of 120 twice in a row. `harvest` raises `HarvestGap` whose message contains the label, the year and "51". The state file points at that page.
  - `test_empty_page_retried_once`: `[]` once, then records: no error.
  - `test_resume_continues_at_saved_page`: a state with `current = {"query": q, "next": 51}` plus 50 lines already written. The next run starts at 51 and writes no duplicates (IDs already in the JSONL are skipped).
  - `test_side_record_without_its_disc_fetches_the_disc`: a level-2 in-scope record whose disc is not harvested. After the pass, `fetch(@attr 1=1032 <disc BID>)` is called; the disc is written if `in_scope`, and the side record itself is not written.
  - `test_done_marker_written_last_with_report`: `sbn_done.json` exists only after a complete run and holds `records`, `labels`, `years` and `report`.
  - `test_limit_stops_after_n_records_without_done_marker`.
  - `test_report_labels_counts_unsearched_labels`: `--report-labels` writes labels from `labels_of` of the kept records that are not in the label list, with their counts, sorted by count descending.

- [ ] **Step 2: Run, expect FAIL.** `docker compose -p eerc-sbn-import run --rm test pytest tests/unit/catalogue/test_sbn_harvest.py -v`

- [ ] **Step 3: Implement `catalogue/harvest/sbn.py`.** Per label: `hits(label_query)`, then each year in the range (skip a year with 0 hits), then the rest query. Page with 50; save the state after every page; append kept records at once (`flush`). Retry connection errors 5 times with backoff 10·attempt s. Progress over queries (`Progress("sbn queries", total)`). `HarvestGap(RuntimeError)`. After all labels comes the pass for side records whose discs are missing. Then the done marker (write to a temp file, then rename).

- [ ] **Step 4: Run, expect PASS.**

- [ ] **Step 5: Label list.** `sbn_labels.txt`: the canonical names and aliases of `catalogue/data/labels.csv` plus `La Voce del Padrone`, `Grammofono`, `Fonotipia`, `Durium`, `Cetra`, `Fonit`, `Parlophon`, `Pathe`, `Odeon`, `Columbia`, `Polydor`, `Brunswick`, `Gramophone`. Remove duplicates, case-insensitively.

- [ ] **Step 6: Commit** `Harvest SBN records by label and year over Z39.50` (`Refs #151`).

### Task 4: Importer

**Files:**
- Create: `catalogue/importers/sbn.py`, `catalogue/data/sbn_libraries.csv`, `tests/unit/catalogue/test_sbn_importer.py`
- Modify: `catalogue/importers/__main__.py` (`IMPORTERS`; refuse `--complete` for `sbn` without `sbn_done.json`), `catalogue/harvest_store.py` (`REQUIRED_FILES["sbn"] = ("sbn_records.jsonl", "sbn_done.json")`), `.github/workflows/catalogue-job.yml` (source option `sbn`), `catalogue/disc_merge.py` (`SOURCE_ORDER` with `"sbn"` after `"bnf"`), `catalogue/works/titles.py` (`sbn` treated like `dnb`: one segment), `tests/unit/catalogue/test_harvest_store.py`, `tests/unit/test_workflows.py` if it lists the options

**Interfaces:**
- Consumes: `catalogue.importers.common.marc_fields/subfields/parse_year_range/read_jsonl`, `catalogue.importers.model.*`, `catalogue.harvest.sbn_marc.level/bid`.
- Produces: `SOURCE_CODE = "sbn"`; `read(data_dir) -> Iterator[SourceRecord]` (external ID = `001`, level 0/1 only); `derive(payload) -> list[MentionData]`; `record_title(payload) -> str | None`; `issues(payload) -> list[IssueData]`; `strip_nonsort(text: str) -> str`.

- [ ] **Step 1: Write the failing tests** (`pick(sbn, "IT\\ICCU\\DDS\\1855683")`, etc.):
  - `test_read_yields_discs_only`: the side record `DDS2072129` is not yielded; the external IDs are `001` values.
  - `test_equal_counts_pair_sides_and_matrices`: `DDS1855683` gives 2 mentions: `("E 362..", side "1", title "Oh, Donna Clara!")` and `("E 36253", "2", "Esule")`, label "Brunswick", catalog_no "58268".
  - `test_side_persons_with_sbn_hints_and_roles`: side 1 has `PersonCredit("Formisano, Ciro", "590", ["sbn:IT\\ICCU\\DDSV\\025927"], source_text="T=Tenore")` and "Caeser, Irving" with role "230". Side 2 has "Nicolò, Mario" but not "Caeser, Irving".
  - `test_recording_date_from_922`: `date_text == "1931-03-16, New York"` (my call: ISO date when `$q` parses as dd/mm, then the place), `year_from == year_to == 1931`.
  - `test_no_matrix_gives_one_mention_with_all_side_persons`: `DDS0554632` gives one mention, `matrix_raw == ""`, the title is the two side titles joined with " / ", without `\x88`/`\x89`, and the persons of both sides, de-duplicated.
  - `test_counts_differ_one_mention_per_matrix_with_all_persons`: `DDS0515474`, one mention per `071 1_`, each with the joined titles.
  - `test_level0_disc_uses_disc_persons`: `DDS0574564`.
  - `test_cylinder_imports`: `DDS0832434` gives one mention, label "Pathe'" or as stated in `210 $c`, year from `100`.
  - `test_bare_record_falls_back_to_100` (synthetic payload: leader, `001`, `100`, `200`, `899` only): one mention, empty matrix, year from `100`.
  - `test_copies_per_holding_library`: `DDS1855683` gives one copy `("Istituto Centrale per i Beni Sonori ed Audiovisivi", None, None)`. An unknown code `XX0000` gives `"SBN library XX0000"`.
  - `test_issues_and_record_title`: `issues(DDS1855683) == [IssueData("Brunswick", "58268")]`; `record_title` joins the `200 $a` values.
  - `test_catalog_url_https`: `https://id.sbn.it/bid/DDS1855683`.
  - In `test_harvest_store.py`: `REQUIRED_FILES["sbn"]`.

- [ ] **Step 2: Run, expect FAIL.** `docker compose -p eerc-sbn-import run --rm test pytest tests/unit/catalogue/test_sbn_importer.py tests/unit/catalogue/test_harvest_store.py -v`

- [ ] **Step 3: Implement.** Embedded `464 $1` parsing: a `$1` value starts a new embedded field; the first 3 characters are the tag; for tags ≥ `010`, the next 2 characters are the indicators. The following non-`$1` subfields belong to it. Person name: `$a` + `$b` with the leading ", " stripped, joined as "a, b". Role: the first `$4` that is 3 digits; `source_text`: the other `$4` values joined with "; ". Date: `922` → else `210 $d` (skip `[s.d.]`) → else `100 $a[9:13]` (as `bnf._date`). `sbn_libraries.csv`: `RM0200,Istituto Centrale per i Beni Sonori ed Audiovisivi` plus the codes of the fixture and the sample (`MI1342`, `PR0091`, `FI0098`, `PG0369`, `VA0059`, `BS0310`, `TV0132`), with names from the ICCU library register (anagrafe.iccu.sbn.it).

- [ ] **Step 4: Run, expect PASS**, then `docker compose -p eerc-sbn-import run --rm test pytest tests/unit -q` (registration did not break other tests).

- [ ] **Step 5: Commit** `Import SBN discs, sides, matrices and holdings` (`Refs #151`).

### Task 5: Migration and integration import

**Files:**
- Create: `catalogue/db/migrations/018_sbn.sql`, `tests/integration/catalogue/test_sbn_import.py`
- Modify: `tests/integration/catalogue/test_migrations.py` (`test_sources_seeded` expects `sbn`; `test_person_ids_are_indexed` includes `sbn`)

**Interfaces:**
- Produces: table `source` row `sbn`; column `person.sbn text` with index `person_sbn`.

- [ ] **Step 1: Write the failing tests:**
  - `test_sources_seeded`: the codes include `sbn`, licence "CC BY 3.0 IT", attribution "Fonte: OPAC SBN (ICCU)".
  - `test_person_ids_are_indexed`: `(sbn)` is indexed.
  - `test_sbn_import_runs` (`catalogue_db`): `run_import(conn, sbn, sbn.read(FIXTURES), complete=True)`. Expect 9 source records (10 in-scope lines minus the side record), mentions with matrix `E 36253`, and one copy row per mention of `DDS1855683` with institution ICBSA. A second run with the same data changes nothing (stats show no new mentions).

- [ ] **Step 2: Run, expect FAIL.** `docker compose -p eerc-sbn-import run --rm test pytest tests/integration/catalogue/test_migrations.py tests/integration/catalogue/test_sbn_import.py -v`

- [ ] **Step 3: Implement `018_sbn.sql`:** the insert and `alter table person add column sbn text; create index person_sbn on person (sbn);`. Header comment in the style of 002/004. Renumber if `018` is taken on `main` at merge time.

- [ ] **Step 4: Run, expect PASS.**

- [ ] **Step 5: Commit** `Add the SBN source and person.sbn` (`Refs #151`).

### Task 6: SBN as person ID: persons, Wikidata, website

**Files:**
- Modify: `catalogue/persons.py`, `catalogue/authorities/clients.py`, `catalogue/authorities/fetch.py`, `catalogue/authorities/takeover.py` (batch regex), `catalogue/authorities/__main__.py` (docstring and prefixes only if they list the ID types), `catalogue/wikidata.py`, `catalogue/web/queries/recordings.py`, `catalogue/web/queries/persons.py`
- Test: `tests/integration/catalogue/test_persons.py`, `tests/unit/catalogue/test_authority_clients.py`, `tests/unit/catalogue/test_wikidata.py`, `tests/integration/catalogue/test_authority_fetch.py`, `tests/integration/catalogue/web/` (person page test file that covers authority links)

**Interfaces:**
- Consumes: `person.sbn` (Task 5), the `sbn:` hints (Task 4).
- Produces: `PRIMARY = ("gnd", "bnf", "discogs", "sbn")`; `"sbn"` in `SCALAR_IDS`, `clients.PROPERTIES` (`"P396"`), `LOOKUP_TYPES`, `SCALAR`, `fetch.ID_STEPS`, `wikidata.ITEM_KINDS` (`"wikidata-by-sbn"`); `AUTHORITY_URLS` entry `("SBN", "sbn", <url>)`.

- [ ] **Step 1: Write the failing tests:**
  - `test_sbn_person_created_and_linked` (integration): after importing the SBN fixture, `create_persons_from_hints` creates a person with `sbn = 'IT\ICCU\DDSV\025927'` named "Formisano, Ciro", and `resolve_credits` links both of his credits.
  - `test_wikidata_row_with_sbn_fills_and_merges_by_wikidata_only`: a row `{"wikidata": "Q1", "gnd": "X", "sbn": "IT\\ICCU\\DDSV\\025927"}` gives the SBN person the GND ID. A second person with the same `sbn` and no common GND/Wikidata ID is not merged.
  - `test_build_query_uses_p396`: `clients.build_query("sbn", ["IT\\ICCU\\DDSV\\025927"])` contains `wdt:P396` and the value as a JSON string literal, so the backslashes are escaped.
  - `test_rows_from_items_takes_first_of_several_sbn`: an item with two P396 values gives the sorted first one, with no error.
  - `test_fetch_steps_include_sbn`: `fetch_authorities` with a fake `sparql` asks for the persons' SBN IDs under `wikidata-by-sbn`.
  - `test_person_page_links_sbn`: a person with `sbn` shows a link "SBN" to the URL from Step 3.

- [ ] **Step 2: Run, expect FAIL.**

- [ ] **Step 3: Implement.** Hint key `"select id, 'sbn:' || sbn hint from person where sbn is not null"` in `resolve_credits`; `person_ids` in `wikidata.py` with `sbn`; the `select` column lists in `person_authorities` and the person page. SBN link: open one ICCU author page in a browser fetch (e.g. for `IT\ICCU\DDSV\025927`). Take the URL pattern opac.sbn.it uses for author records. If none takes the ID directly, use `https://opac.sbn.it/risultati-autori/-/opac-autori/detail/{}` only after checking that it resolves, else show no link. Record the choice in a code comment.

- [ ] **Step 4: Run, expect PASS**, then the full suite: `docker compose -p eerc-sbn-import run --rm test` (not while an `eerc-catalogue-run-*` container is running, memory "Catalogue run has priority").

- [ ] **Step 5: Commit** `Make SBN authority IDs person IDs, look them up on Wikidata` (`Refs #151`).

### Task 7: Documentation

**Files:**
- Modify: `README.md` (importer list, import command, harvest command via Compose), `catalogue/harvest/README.md` (if not done in Task 3), `docs/operations.md` (staging order for SBN: `migrate`, `import sbn <date> --complete`, `fetch-authorities`, `wikidata`, `person-names`, `catalog-keys`, `disc-candidates`; the 1% withdrawal check), the German strings in `catalogue/web/translations/de/LC_MESSAGES/messages.po` if any new UI string appeared (compile `.mo` as the README says).

- [ ] **Step 1:** Write the sections, then run `docker compose -p eerc-sbn-import run --rm test pytest tests/unit/test_workflows.py -q` (the workflow test still passes).
- [ ] **Step 2: Commit** `Document the SBN harvest and import` (`Refs #151`).

### Task 8: Sample run, runtime estimate, label snowball (with the owner)

No code unless the run finds a bug (then a test plus a fix, in the task that owns the code).

- [ ] **Step 1:** `df -h /c`; build `harvest-sbn`. Run `docker compose -p eerc-sbn-import --profile harvest run --rm harvest-sbn /data --limit 10000 --report-labels`.
- [ ] **Step 2:** From the output, measure records per second, the in-scope share, the field coverage (matrix, `922`, persons with `$3`, holdings), how often each derive case occurs, and the label snowball candidates. Extrapolate the full runtime from the label totals. Post all of it on #151.
- [ ] **Step 3:** Add the label candidates with at least 5 records to `sbn_labels.txt`. Commit `Extend the SBN label list from the sample` (`Refs #151`).
- [ ] **Step 4: Stop.** Ask the owner for the full harvest, then for the local import and the staging jobs. Rollout steps 2-5 of the spec. The pull request is opened by the owner's `/ship` or on request.
