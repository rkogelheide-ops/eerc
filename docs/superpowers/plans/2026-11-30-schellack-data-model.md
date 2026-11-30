# Shellac Catalogue Data Model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the catalogue database (schema, migrations, four importers, linking, persons) and load all harvested data into it, so the frontend session works on real data.

**Architecture:** Numbered SQL migrations applied by a small runner into an own database `schellack`. One importer module per source turns raw records into plain dataclasses (`MentionData` with copies and person credits); one shared import flow writes them, tracks runs, withdraws missing records and links mentions to recordings by normalised matrix key. Linking decisions are pure functions over in-memory inputs; the database side only loads and stores. Persons are created from authority IDs and enriched and merged through a Wikidata batch lookup.

**Tech Stack:** Python 3.12, PostgreSQL 17 (`pg_trgm`, `unaccent`), psycopg 3 (no ORM), pytest, Docker Compose. No new packages.

**Spec:** `docs/superpowers/specs/2026-11-30-schellack-data-model-design.md` (approved 2026-11-30, commit d06a868). Section numbers below (§) refer to it.

## Global Constraints

- All code lives under `schellack/` (`schellack/db/`, `schellack/importers/`, `schellack/harvest/`); the favourites app (`app.py`, `database.py`, `static/`) stays untouched.
- Comments in `schellack/` are normal professional comments, not teaching style. English everywhere.
- Configuration only from the environment: `SCHELLACK_DATABASE_URL` (no default; fail with a clear message). Local: `postgresql://favorites_user:dev-password@localhost:5432/schellack`. Tests: `postgresql://favorites_user:dev-password@db-test:5432/schellack_test`.
- Tests touching a database call `tests.helpers.assert_test_database()` on `SCHELLACK_DATABASE_URL` first (name must end in `_test`).
- Raw data stays in `D:\schellack-daten\` and outside Git. Committed fixtures contain real records from CC0 sources only (SLUB, DNB, Discogs); BnF fixtures are synthetic.
- Do not start harvests again. The Wikidata lookup (client Task 12, run in Task 15) is the only network access.
- Never delete `source_record`, and never let a recording or person ID stop resolving: merged rows are removed only together with a redirect row; orphaned recordings stay.
- A re-import never overwrites `link_decision`; decisions are re-applied after every derive.
- `source.publishable`: `true` for `slub`, `dnb`, `discogs` (CC0); `true` for `bnf` too (Licence Ouverte 2.0, confirmed by the owner 2026-11-30, see §10); BnF records not catalogued by the BnF itself are checked in Task 14 before going public.
- Tests run with `docker compose run --rm test` (CI runs the same). Single files: `docker compose run --rm test pytest <path> -v`.
- Commit after each task on `feature/schellack-katalog`; never push with `--force`.

## Review Focus

1. **A record changes and one of its matrix values disappears** while a hand decision exists for that value: the decision row stays untouched, the mention is gone, nothing crashes; if the value comes back, the decision applies again. → Task 9, `test_decision_for_vanished_matrix_is_kept_and_reapplied`.
2. **The same external ID appears twice in one input** (DNB label partitions): imported once, counted once, the run does not fail on the unique constraint. → Task 4 (`read` de-duplicates) and Task 9, `test_duplicate_external_id_in_one_run_counts_once`.
3. **A withdrawn record is delivered again**: `withdrawn_at` is cleared and its mentions take part in linking again; a partial run never withdraws. → Task 9, `test_reappearing_record_is_unwithdrawn`.
4. **Matrix fields with junk** (`''`, `'-'`, whitespace, a value that does not parse): no recording is created with a `raw:` key; the mention stays unlinked and findable. → Task 8, `test_unparseable_matrix_stays_unlinked`.
5. **The anchor or a compared mention has no title** (`None`, `''`): similarity is 0, the mention becomes a candidate, no exception. → Task 8, `test_missing_titles_give_candidates`.

---

## File Structure

| File | Responsibility |
|---|---|
| `schellack/db/__init__.py` | `connect()` from `SCHELLACK_DATABASE_URL` |
| `schellack/db/migrate.py` | create database if missing, apply numbered SQL files, CLI |
| `schellack/db/migrations/001_initial.sql` | schema (§6 plus the refinements in Task 1) |
| `schellack/db/migrations/002_sources.sql` | the four `source` rows |
| `schellack/importers/model.py` | `SourceRecord`, `MentionData`, `CopyData`, `PersonCredit` |
| `schellack/importers/common.py` | `parse_year_range`, `read_jsonl`, MARC field helpers |
| `schellack/importers/slub.py`, `dnb.py`, `bnf.py`, `discogs.py` | one importer per source: `read(data_dir)`, `derive(payload)` |
| `schellack/linking.py` | pure linking rules: title similarity, anchor, status per recording |
| `schellack/importers/flow.py` | shared import flow: runs, upsert, derive, withdraw, link |
| `schellack/importers/__main__.py` | CLI `python -m schellack.importers <source> <data_dir> [--complete]` |
| `schellack/decisions.py` | `record_decision()` for hand-made link decisions |
| `schellack/renormalize.py` | re-normalise after a `normalize_matrix` change: merges, splits |
| `schellack/persons.py` | create persons from IDs, resolve credits, merge by GND/Wikidata |
| `schellack/wikidata.py` | batched SPARQL lookup with on-disk cache, BnF check character |
| `schellack/db/perfcheck.py` | timed representative search and page queries |
| `schellack/harvest/` | harvest and extract scripts moved from `D:\schellack-daten\scripts\` |
| `tests/fixtures/schellack/` | subsets under the real file names: `slub_index.json`, `slub_persons.jsonl`, `dnb_records_full.jsonl`, `discogs_shellac_v2.jsonl` (real, CC0), `bnf_records.jsonl` (synthetic) |
| `tests/unit/schellack/` | unit tests per importer, linking, wikidata helpers |
| `tests/integration/schellack/` | `conftest.py` (database fixture) and DB tests |

---

# Stage 1: schema, importers, linking, tests

### Task 1: Database, migration runner and schema

**Files:**
- Create: `schellack/db/__init__.py`, `schellack/db/migrate.py`, `schellack/db/migrations/001_initial.sql`, `schellack/db/migrations/002_sources.sql`
- Create: `tests/integration/schellack/conftest.py`, `tests/integration/schellack/test_migrations.py`
- Modify: `compose.yaml` (service `test`: add `SCHELLACK_DATABASE_URL`, with a short comment)

**Interfaces:**
- Produces: `schellack.db.connect(url: str | None = None) -> psycopg.Connection` (dict rows, `connect_timeout=5`, url defaults to `SCHELLACK_DATABASE_URL`, `RuntimeError` if unset).
- Produces: `schellack.db.migrate.ensure_database(url: str) -> bool` (connects to the `postgres` database on the same server with autocommit, `CREATE DATABASE` if missing; returns True if created).
- Produces: `schellack.db.migrate.apply_migrations(conn) -> list[str]` (creates `schema_migrations(filename text primary key, applied_at timestamptz default now())`, applies every `NNN_*.sql` not yet recorded, in name order, each in its own transaction; returns applied filenames).
- Produces: CLI `python -m schellack.db.migrate` (ensure database, apply, print applied files).
- Produces: fixture `schellack_db` in `tests/integration/schellack/conftest.py`: once per session drops and recreates schema `public` in the test database and applies migrations; per test truncates every table except `source` and `schema_migrations` (`RESTART IDENTITY CASCADE`); yields an open connection.

Schema = §6 verbatim, with these refinements (allowed by §6 "types and names may be refined"):
- `mention_person.authority_hint text` → `authority_hints text[] not null default '{}'` (BnF gives a BnF ID and an ISNI for the same credit), GIN index on it.
- `copy.mention_id` and `mention_person.mention_id`: `on delete cascade` (re-deriving replaces mentions).
- `create index mention_source_record on mention (source_record_id)`.
- Immutable wrappers: `schellack_unaccent(text) returns text language sql immutable parallel safe as $$ select public.unaccent('public.unaccent'::regdictionary, $1) $$` and `schellack_join(text[]) returns text ... immutable as $$ select array_to_string($1, ' ') $$`. Full-text index uses `to_tsvector('simple', schellack_unaccent(coalesce(title,'')))`; add `mention_variants_trgm` GIN trigram on `schellack_join(matrix_variants)`.
- `create table recording_split (from_id bigint not null references recording(id), to_id bigint not null references recording(id), split_at timestamptz not null default now(), run_note text, primary key (from_id, to_id))` for the "see also" note (§8 splits).
- `create table person_conflict (id bigserial primary key, person_ids bigint[] not null, ids jsonb not null, reason text not null, detected_at timestamptz not null default now())` for §9 "conflict is logged".

`002_sources.sql` rows (`code`, `name`, `kind`, `licence`, `attribution`, `publishable`):
- `slub`, `SLUB Dresden (via Deutsche Digitale Bibliothek)`, `holding`, `CC0`, null, true
- `dnb`, `Deutsche Nationalbibliothek`, `holding`, `CC0`, null, true
- `bnf`, `Bibliothèque nationale de France`, `holding`, `Licence Ouverte 2.0`, `Source : Bibliothèque nationale de France`, true (the frontend adds the retrieval date from the latest `import_run`, as the licence requires)
- `discogs`, `Discogs`, `discography`, `CC0`, null, true

- [ ] **Step 1: Write the failing tests** in `tests/integration/schellack/test_migrations.py`

```python
def test_all_tables_exist(schellack_db):
    names = {r["tablename"] for r in schellack_db.execute(
        "select tablename from pg_tables where schemaname = 'public'")}
    assert {"source", "import_run", "source_record", "recording", "recording_redirect",
            "recording_split", "mention", "link_decision", "copy", "person",
            "person_redirect", "mention_person", "person_conflict",
            "schema_migrations"} <= names

def test_second_apply_does_nothing(schellack_db):
    assert apply_migrations(schellack_db) == []

def test_sources_seeded(schellack_db):
    rows = {r["code"]: r for r in schellack_db.execute("select * from source")}
    assert set(rows) == {"slub", "dnb", "bnf", "discogs"}
    assert rows["discogs"]["kind"] == "discography"
    assert all(r["publishable"] for r in rows.values())
    assert rows["bnf"]["licence"] == "Licence Ouverte 2.0"

def test_unaccent_wrapper_is_usable_in_index(schellack_db):
    assert schellack_db.execute("select schellack_unaccent('Pathé Frères') as v").fetchone()["v"] == "Pathe Freres"

def test_connect_without_url_fails_clearly(monkeypatch):
    monkeypatch.delenv("SCHELLACK_DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="SCHELLACK_DATABASE_URL"):
        connect()
```

- [ ] **Step 2: Run and see them fail**

Run: `docker compose run --rm test pytest tests/integration/schellack/test_migrations.py -v`
Expected: errors (`ModuleNotFoundError: schellack.db`).

- [ ] **Step 3: Implement** `schellack/db/__init__.py`, `migrate.py`, both SQL files, the fixture and the compose change. The fixture calls `assert_test_database(os.environ.get("SCHELLACK_DATABASE_URL"))` before anything else, then `ensure_database`.

- [ ] **Step 4: Run the tests and the whole suite**

Run: `docker compose run --rm test pytest tests/integration/schellack -v` → all PASS. Then `docker compose run --rm test` → everything green (favourites tests unaffected).

- [ ] **Step 5: Apply locally** — `$env:SCHELLACK_DATABASE_URL = "postgresql://favorites_user:dev-password@localhost:5432/schellack"; .venv\Scripts\python -m schellack.db.migrate` prints `001_initial.sql`, `002_sources.sql`; a second call prints nothing.

- [ ] **Step 6: Commit** — `git add schellack/db compose.yaml tests/integration/schellack` and commit `Add shellac catalogue schema and migration runner`.

---

### Task 2: Import model, shared helpers and fixtures

**Files:**
- Create: `schellack/importers/__init__.py`, `schellack/importers/model.py`, `schellack/importers/common.py`
- Create: `schellack/harvest/extract_fixtures.py`, `tests/fixtures/schellack/` (`slub_index.json`, `slub_persons.jsonl`, `dnb_records_full.jsonl`, `discogs_shellac_v2.jsonl`, `bnf_records.jsonl`) — same names and formats as in `D:\schellack-daten\`, so every importer's `read(data_dir)` works on both. Unit tests get a payload with a helper `fixture(external_id)` that runs the importer's `read(FIXTURES)` and picks the record.
- Test: `tests/unit/schellack/test_common.py`

**Interfaces:**
- Produces (in `model.py`, all `@dataclass`):
  - `SourceRecord(external_id: str, payload: dict)`
  - `PersonCredit(name_as_credited: str, role: str | None = None, authority_hints: list[str] = [])` — hints are `"gnd:<id>"`, `"bnf:<8 digits>"`, `"isni:<16 chars, no spaces>"`, `"discogs:<id>"`.
  - `CopyData(institution: str, rism_siglum: str | None, shelfmark: str | None = None, digitised: bool = False, listen_url: str | None = None, access_note: str | None = None)`
  - `MentionData(matrix_raw: str, label: str | None, catalog_no: str | None, title: str | None, date_text: str | None, year_from: int | None, year_to: int | None, catalog_url: str | None, side: str | None = None, matrix_variants: list[str] = [], persons: list[PersonCredit] = [], copies: list[CopyData] = [])` (use `field(default_factory=list)`).
  - Importer module contract (every `slub.py`, `dnb.py`, …): `SOURCE_CODE: str`, `read(data_dir: Path) -> Iterator[SourceRecord]`, `derive(payload: dict) -> list[MentionData]`. `take`, `matrix_uncertain`, `normalizer_version` are filled by the flow, not by importers.
- Produces (in `common.py`): `parse_year_range(text: str | None) -> tuple[int | None, int | None]`, `read_jsonl(path: Path) -> Iterator[dict]`, `subfields(field: list, code: str) -> list[str]` and `marc_fields(record: dict, tag: str, ind1: str | None = None) -> list[list]` for the `[tag, ind1, ind2, [[code, value], …]]` layout of DNB and BnF records.

Fixture selection (`extract_fixtures.py <data_dir> <out_dir>`, run once, output committed):
- DNB: IDNs `382109805`, `382109791` (Odeon-Parade, two matrix values each), `380620553` and its reproduction `1123240140`, plus 3 records whose matrix key also occurs in the SLUB fixture (for cross-source linking tests).
- SLUB (index entries and the matching persons lines): items `222OD35DLQ2OWKMV3XY3V7IATFPCHAVU`, `225WO6TWPGVT27NXTCIKIHGLJIOSABW4`, the 3 overlap partners above, and one item with two `(Matrizennummer)` values.
- Discogs: release `372679` (King/Vogue, sides A/B with label and runout values) and 2 releases with identifiers without side description.
- BnF: 2 synthetic records written by hand in the BnF layout (fields `001`, `003`, `071` ind1 0 and 1, `100`, `200`, `210`, `700`, `702`, `856` Gallica, `930` incl. one `Document numérisé` item), invented values only.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("text, expected", [
    ("1907", (1907, 1907)), ("[1907]", (1907, 1907)), ("1902-09?", (1902, 1902)),
    ("28.11.1928", (1928, 1928)), ("ca. Januar 1905", (1905, 1905)),
    ("19xx", (1900, 1999)), ("19uu", (1900, 1999)), ("192-", (1920, 1929)),
    ("1928-1930", (1928, 1930)), ("[s.d.]", (None, None)), ("", (None, None)), (None, (None, None)),
])
def test_parse_year_range(text, expected):
    assert parse_year_range(text) == expected

def test_years_outside_shellac_era_are_ignored():
    assert parse_year_range("Fon-SNP-B 6250") == (None, None)   # only 1880-1979 count

def test_marc_helpers():
    rec = {"df": [["028", "3", "2", [["b", "Odeon (LC 0015)"], ["a", "O-11756"]]],
                  ["028", "1", "2", [["a", "Be 10110-0"]]]]}
    assert [subfields(f, "a") for f in marc_fields(rec, "028", ind1="1")] == [["Be 10110-0"]]
```

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/schellack/test_common.py -v` → FAIL (import error).
- [ ] **Step 3: Implement** `model.py` and `common.py`. Years: four-digit groups 1880–1979, `xx`/`uu`/`..` and trailing `-` widen to the decade or century; a range `A-B` gives `(A, B)`.
- [ ] **Step 4: Run** the test again → PASS.
- [ ] **Step 5: Write `extract_fixtures.py`, run it on the host** (`.venv\Scripts\python -m schellack.harvest.extract_fixtures D:\schellack-daten tests\fixtures\schellack`), write `bnf_records.jsonl` by hand, check every file is a few KB and contains only the listed records.
- [ ] **Step 6: Commit** `Add import model, shared helpers and fixtures`.

---

### Task 3: SLUB importer

**Files:**
- Create: `schellack/importers/slub.py`
- Test: `tests/unit/schellack/test_slub_importer.py`

**Interfaces:**
- Consumes: Task 2 model and `read_jsonl`, `parse_year_range`.
- Produces: `SOURCE_CODE = "slub"`; `read(data_dir)` joins `slub_index.json` with `slub_persons.jsonl` by `id` (payload `{"id", "label", "view", "persons", "file"}`; items without a persons line get `persons: []`); `derive(payload) -> list[MentionData]`.

Rules (§7 table): one mention per `view` entry ending in ` (Matrizennummer)` (suffix stripped); none → one mention with `matrix_raw=''`. `label` = entry ending ` (Label)`; `catalog_no` = entry ending ` (Katalognummer)`; `title` = `label[0]`; `date_text` = the `[Aufnahme: …]` part of the `Interpretation:` entry if present, else the value after `Vorlageform (Art der Zeitangabe): `; years via `parse_year_range`. `catalog_url` = `https://www.deutsche-digitale-bibliothek.de/item/<id>`. Copy: `SLUB Dresden`, `D-Dl`, shelfmark = entry starting `Fon-SNP-`, `digitised=True`, `listen_url` = the DDB item URL. Persons from `persons`: `"Kienzl, Wilhelm (Komponist)"` → `name_as_credited="Kienzl, Wilhelm"`, `role="Komponist"`, hints `["gnd:118777149"]`; plus every `view` entry ending ` (Ensemble)` as credit with `role="Ensemble"` and no hints. Persons and copy are attached to every mention of the item.

- [ ] **Step 1: Write the failing tests** (payload loaded from the fixture by id)

```python
def test_zonophone_item():
    [m] = slub.derive(fixture("222OD35DLQ2OWKMV3XY3V7IATFPCHAVU"))
    assert (m.matrix_raw, m.label, m.catalog_no) == ("12088 h", "Zonophone Record", "X-22685")
    assert m.title.startswith("Spottlied des Hans")
    assert (m.date_text, m.year_from, m.year_to) == ("Berlin, Februar 1907", 1907, 1907)
    assert m.catalog_url == "https://www.deutsche-digitale-bibliothek.de/item/222OD35DLQ2OWKMV3XY3V7IATFPCHAVU"
    [c] = m.copies
    assert (c.institution, c.rism_siglum, c.shelfmark, c.digitised) == ("SLUB Dresden", "D-Dl", "Fon-SNP-B 6250", True)
    assert m.persons[0] == PersonCredit("Kienzl, Wilhelm", "Komponist", ["gnd:118777149"])
    assert PersonCredit("Königliches Opernhaus <Berlin> / Chor", "Ensemble", []) in m.persons

def test_role_with_voice():
    m = slub.derive(fixture("225WO6TWPGVT27NXTCIKIHGLJIOSABW4"))[0]
    assert PersonCredit("Jörn, Karl", "Interpret, Tenor", ["gnd:117150185"]) in m.persons

def test_two_matrix_values_give_two_mentions(): ...   # the fixture item with two values
def test_read_joins_index_and_persons(tmp_path): ...  # tiny index + persons file, one item without persons line
```

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/schellack/test_slub_importer.py -v` → FAIL.
- [ ] **Step 3: Implement** `schellack/importers/slub.py`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Add SLUB importer`.

---

### Task 4: DNB importer

**Files:**
- Create: `schellack/importers/dnb.py`
- Test: `tests/unit/schellack/test_dnb_importer.py`

**Interfaces:**
- Produces: `SOURCE_CODE = "dnb"`; `read(data_dir)` reads `dnb_records_full.jsonl` (never `dnb_records.jsonl`), de-duplicates by IDN (`cf["001"]`, first occurrence wins), and attaches reproductions: payload of an original = the record plus key `"_reproductions": [{"idn": …, "url": …}]` collected from all reproduction records whose `776 $w` is `(DE-101)<original IDN>` (two passes over the file; the attached list changes the payload hash when a reproduction appears). `derive(payload) -> list[MentionData]`.
- Produces: `is_reproduction(record: dict) -> bool` — `leader[6] == "a"` and a `776` field present.

Rules (§7): reproductions derive to `[]`. One mention per `028` ind1=1 `$a`; none → one mention with `''`. `label` = `028` ind1=3 `$b`, `catalog_no` = its `$a`. `title` = `245 $a`, then `$n`/`$p` joined with `". "`, then `$b` with `" : "`. `date_text`: the first `dd.mm.yyyy` in a `500`/`518` note containing `aufgenommen` or `Aufnahme`; else `008[7:11]` unless it contains no digit; years via `parse_year_range`. `catalog_url` = `https://d-nb.info/<IDN>`. Copy: `Deutsche Nationalbibliothek, Deutsches Musikarchiv`, `D-LEdm`, no shelfmark; if `_reproductions` is non-empty: `digitised=True`, `listen_url` = the reproduction's first `856 $u` starting `https://nbn-resolving.org/`, `access_note` = module constant `DNB_ACCESS_NOTE` (None until Task 14 checks it). Persons (§7 "DNB performers"): `245 $c` and each `500 $a` that is a performer statement become one `PersonCredit(name_as_credited=<text>)`, no role, no hints. A `500` note is not a performer statement if it contains a four-digit year or matches `(?i)\b(aufgenommen|aufnahme|laut|vgl|siehe|matrize|etikett|reproduktion|digitalisat|katalog)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_odeon_parade_side_two():
    ms = dnb.derive(fixture("382109805"))
    assert [m.matrix_raw for m in ms] == ["Be 10110-0", "L Be 10110-5-0"]
    m = ms[0]
    assert (m.label, m.catalog_no, m.title) == ("Odeon (LC 0015)", "O-11756", "Odeon-Parade : II. Teil")
    assert (m.date_text, m.year_from) == ("24.11.1932", 1932)
    assert m.catalog_url == "https://d-nb.info/382109805"
    assert [p.name_as_credited for p in m.persons] == [
        "Berl. Philharm. Orchester, Dirigent Dr. Weißmann. Elisabeth Rethberg, Gregor Piatigorsky, "
        "Karol Szreter, Lotte Lehmenn. Conférence: Paul Nikolaus"]
    assert m.copies[0].rism_siglum == "D-LEdm" and m.copies[0].digitised is False

def test_reproduction_creates_no_mention():
    assert dnb.derive(fixture("1123240140")) == []

def test_read_attaches_reproduction_to_original(fixture_dir):
    original = next(r for r in dnb.read(fixture_dir) if r.external_id == "380620553")
    [copy] = dnb.derive(original.payload)[0].copies
    assert copy.digitised and copy.listen_url == "https://nbn-resolving.org/urn:nbn:de:101:1-201701132581"

def test_read_deduplicates_idn(tmp_path): ...   # same record written twice → yielded once
```

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/schellack/test_dnb_importer.py -v` → FAIL.
- [ ] **Step 3: Implement** `schellack/importers/dnb.py`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Add DNB importer`.

---

### Task 5: BnF importer

**Files:**
- Create: `schellack/importers/bnf.py`
- Test: `tests/unit/schellack/test_bnf_importer.py`

**Interfaces:**
- Produces: `SOURCE_CODE = "bnf"`; `read(data_dir)` reads `bnf_records.jsonl`, `external_id` = the ARK path from `cf["003"]` (`ark:/12148/cb37850073z`); `derive(payload) -> list[MentionData]`.

Rules (§7): one mention per `071` ind1=1 `$a`; `label` = that field's `$b`, else the `071` ind1=0 `$b`; `catalog_no` = `071` ind1=0 `$a`; none → one mention with `''`. `title` = all `200 $a` joined with `" / "`. `date_text` = `210 $d` unless it is `[s.d.]`; else the year from `100 $a[9:13]` (`19..` → `19xx` → (1900, 1999)). `catalog_url` = `cf["003"]` with `http://` replaced by `https://`. Copy (one per distinct `930 $a`, skipping items whose `$c` is `Document numérisé`): `Bibliothèque nationale de France`, `F-Pn`, shelfmark `$a`; if an `856 $u` contains `gallica.bnf.fr`: `digitised=True`, `listen_url` = that URL. Persons from `700`–`702` and `710`–`712`, in field order: name = `"$a, $b"` (or `$a`), `role` = `$4` relator code as given, hints `["bnf:<$3>"]` plus `"isni:<$o without the ISNI prefix>"` if `$o` starts with `ISNI`.

- [ ] **Step 1: Write the failing tests** against the synthetic fixture: two `071` ind1=1 values give two mentions with the expected label fallback; title joining; `[s.d.]` falls back to `100`; copies deduplicated and the `Document numérisé` item skipped; Gallica listen URL; a `702` credit equals `PersonCredit("<surname>, <forename>", "250", ["bnf:<id>", "isni:<16 chars>"])`; a record without `071` ind1=1 gives one mention with `matrix_raw == ""`.
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/schellack/test_bnf_importer.py -v` → FAIL.
- [ ] **Step 3: Implement** `schellack/importers/bnf.py`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Add BnF importer`.

---

### Task 6: Discogs importer

**Files:**
- Create: `schellack/importers/discogs.py`
- Test: `tests/unit/schellack/test_discogs_importer.py`

**Interfaces:**
- Consumes: `schellack.matrix.normalize_matrix`.
- Produces: `SOURCE_CODE = "discogs"`; `read(data_dir)` reads `discogs_shellac_v2.jsonl` (never the v1 file); `derive(payload) -> list[MentionData]`; `side_of(desc: str | None) -> tuple[str | None, str]` returning `(side, kind)` with `kind` in `{"runout", "label", "other"}`.

Rules (§7 "Discogs sides"): only identifiers of type `Matrix / Runout`. `side_of`: side letter/number from `side A`, `A side`, `Side A`, `Label A`, `A` alone (case-insensitive); kind `runout` if the description contains `runout`, `run-out`, `etched`, `stamped` or `matrix`, `label` if it contains `label`, else `other`. Values are grouped by side; per side, `matrix_raw` is chosen in this order: first value whose key is researched (`number` set and not `uncertain`) preferring runout, then label, then other; else the first value with a `number`, same preference; else the first value. The rest go to `matrix_variants` in input order. Values without a side are one mention each. No identifiers → one mention with `''`. `label`, `catalog_no` = `labels[0]` `name`/`catno`. `title` = title of the track whose `position` starts with the side, else the release title. `date_text` = `released`. `catalog_url` = `https://www.discogs.com/release/<id>`. No copies, ever. Persons: release `artists`, release `extraartists`, then the side's track `artists`/`extraartists`; name = `anv` or `name`, role = `role`, hints `["discogs:<id>"]`.

- [ ] **Step 1: Write the failing tests**

```python
def test_side_of():
    assert side_of("Label side A") == ("A", "label")
    assert side_of("B side runout") == ("B", "runout")
    assert side_of("Side A") == ("A", "other")
    assert side_of("") == (None, "other") and side_of(None) == (None, "other")

def test_king_release_one_mention_per_side():
    a, b = discogs.derive(fixture("372679"))
    assert (a.side, a.matrix_raw, a.matrix_variants) == ("A", "King.9007", ["K 9007-1-MA"])
    assert (b.side, b.title) == ("B", "Sleep = Sommeil")
    assert a.title == "Flamingo" and a.catalog_no == "V. 3137" and a.date_text == "1952"
    assert a.copies == []
    assert PersonCredit("Earl Bostic His Alto Sax And His Orchestra", None, ["discogs:446642"]) == a.persons[0]
    assert any(p.authority_hints == ["discogs:706619"] for p in a.persons)       # side A writer
    assert not any(p.authority_hints == ["discogs:799078"] for p in a.persons)   # side B writer

def test_values_without_side_are_separate_mentions(): ...
```

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/schellack/test_discogs_importer.py -v` → FAIL.
- [ ] **Step 3: Implement** `schellack/importers/discogs.py`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Add Discogs importer`.

---

### Task 7: Linking rules (pure)

**Files:**
- Create: `schellack/linking.py`
- Test: `tests/unit/schellack/test_linking.py`

**Interfaces:**
- Produces:
  - `TITLE_THRESHOLD: float = 0.5` (starting value, tuned in Task 15)
  - `normalise_title(text: str | None) -> str` — NFKD, drop combining marks, casefold, non-alphanumerics → space, collapse spaces.
  - `title_similarity(a: str | None, b: str | None) -> float` — trigram Jaccard on normalised titles (pg_trgm style: words padded with two leading and one trailing space); each side split on `" / "`, result = max over all part pairs; 0.0 if either is empty.
  - `@dataclass(frozen=True) LinkInput(mention_id: int, source_record_id: int, holding: bool, title: str | None, uncertain: bool, withdrawn: bool, hand_confirmed: bool)`
  - `@dataclass(frozen=True) LinkResult(status: str, method: str, confidence: Decimal)`
  - `choose_anchor(mentions: list[LinkInput]) -> LinkInput | None`
  - `evaluate_recording(mentions: list[LinkInput], threshold: float = TITLE_THRESHOLD) -> dict[int, LinkResult]`

Rules (§8): anchor = hand-confirmed first, then holding, then any; ties by lowest `source_record_id`; withdrawn never. (Rejected mentions are not passed in; the flow removes them.) Per mention: `hand_confirmed` → `("confirmed", "manual", 1.00)`; `uncertain` → `("candidate", "matrix_uncertain", 0.40)`; anchor or `title_similarity(m, anchor) >= threshold` → `("confirmed", "matrix_exact+title", 0.95)`; else `("candidate", "matrix_exact", 0.70)`. Result must not depend on the order of the input list.

- [ ] **Step 1: Write the failing tests**

```python
def test_similarity_splits_release_titles():
    assert title_similarity("Flamingo / Sleep", "Flamingo") == 1.0
    assert title_similarity("Pathé", "PATHE") == 1.0
    assert title_similarity("Flamingo", "Ave Maria") < 0.2

def test_anchor_prefers_holding_then_lowest_record():
    d = mk(1, src=5, holding=False); h1 = mk(2, src=9); h2 = mk(3, src=7)
    assert choose_anchor([d, h1, h2]).mention_id == 3

def test_hand_confirmed_beats_holding(): ...
def test_withdrawn_is_never_anchor(): ...

def test_status_independent_of_order():
    ms = [mk(1, title="Vier Worte"), mk(2, holding=False, title="Vier Worte"), mk(3, title="Ave Maria")]
    assert evaluate_recording(ms) == evaluate_recording(list(reversed(ms)))
    r = evaluate_recording(ms)
    assert r[1].status == r[2].status == "confirmed" and r[3] == LinkResult("candidate", "matrix_exact", Decimal("0.70"))

def test_uncertain_key_is_always_candidate(): ...

def test_missing_titles_give_candidates():           # Review Focus 5
    r = evaluate_recording([mk(1, title=None), mk(2, title="")])
    assert r[2].status == "candidate"
```
(`mk` is a small helper in the test file building a `LinkInput` with defaults `holding=True`, `uncertain=False`, `withdrawn=False`, `hand_confirmed=False`, `src=mention_id`.)

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/schellack/test_linking.py -v` → FAIL.
- [ ] **Step 3: Implement** `schellack/linking.py`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Add linking rules`.

---

### Task 8: Import flow: write, derive, link

**Files:**
- Create: `schellack/importers/flow.py`, `schellack/decisions.py`, `schellack/importers/__main__.py`
- Test: `tests/integration/schellack/test_import_flow.py`

**Interfaces:**
- Consumes: importer modules (Tasks 3–6), `schellack.linking`, `schellack.matrix.normalize_matrix`, `NORMALIZER_VERSION`.
- Produces:
  - `@dataclass RunStats(run_id: int, n_new: int, n_changed: int, n_unchanged: int, n_withdrawn: int)`
  - `run_import(conn, importer, records: Iterable[SourceRecord], complete: bool, batch_size: int = 1000) -> RunStats`
  - `relink_recordings(conn, recording_ids: set[int]) -> None` — loads all mentions of these recordings, applies `link_decision`, calls `evaluate_recording`, writes `link_status`, `link_method`, `link_confidence`.
  - `schellack.decisions.record_decision(conn, mention_id: int, recording_id: int, status: str, decided_by: str, reason: str | None = None) -> None` — upserts into `link_decision` with the mention's `(source_id, external_id, matrix_raw)` and relinks the affected recordings.
  - CLI: `python -m schellack.importers {slub,dnb,bnf,discogs} <data_dir> [--complete]`, prints the `RunStats`.

Flow (§7, §8):
1. Insert `import_run`. Load `external_id → (id, payload_hash, withdrawn_at)` for the source into memory.
2. Per batch: `payload_hash` = sha256 of `json.dumps(payload, sort_keys=True, ensure_ascii=False)`. New → insert; same hash → update `last_seen_at`, `last_run_id` (and clear `withdrawn_at`); different hash → update payload/hash, delete the record's mentions (cascade), re-derive. An external ID already seen in this run is skipped.
3. Writing mentions: normalise each `MentionData.matrix_raw` with its `label`; set `take`, `matrix_uncertain = key.uncertain`, `normalizer_version`. Mentions of one record whose keys are equal and parsed are merged into the first one (later `matrix_raw` values appended to its `matrix_variants`). Insert copies and `mention_person` (`position` = list index).
4. Linking each new mention: key without `number` → `recording_id` null, `link_status` null. Else get-or-create `recording` (`insert … on conflict (matrix_key) do nothing`) and link. Then apply `link_decision` rows for `(source_id, external_id, matrix_raw)`: `confirmed` → `recording_id` = decision's recording; `rejected` for that recording → `recording_id` null, `link_status = 'rejected'`. Collect affected recordings (also the old recordings of deleted mentions).
5. If `complete`: set `withdrawn_at = now()` on this source's records not seen in this run and not already withdrawn; add their recordings to the affected set. Partial runs withdraw nothing.
6. `relink_recordings(affected)`; finish the run with counts and `status = 'done'` (on exception: `status = 'failed'`, re-raise). Commit per batch; linking of a batch happens in the batch's transaction.

- [ ] **Step 1: Write the failing tests** (fixture records through the real importers into `schellack_db`)

```python
def test_first_run_creates_records_mentions_copies(schellack_db):
    stats = run_import(schellack_db, dnb, dnb.read(FIXTURES), complete=True)
    assert stats.n_new == len(DNB_FIXTURE_IDS) and stats.n_withdrawn == 0
    rec = recording_by_key(schellack_db, "lindstrom|BE|10110|")
    assert rec is not None

def test_same_matrix_twice_in_one_record_is_one_mention(schellack_db): ...  # synthetic MentionData pair, equal keys → one mention, variant kept

def test_slub_and_dnb_share_a_recording(schellack_db):
    run_import(schellack_db, slub, slub.read(FIXTURES), complete=True)
    run_import(schellack_db, dnb, dnb.read(FIXTURES), complete=True)
    # each of the 3 overlap pairs: both mentions on one recording, both confirmed if titles similar

def test_discogs_mention_creates_no_copy(schellack_db): ...

def test_unparseable_matrix_stays_unlinked(schellack_db):      # Review Focus 4
    # synthetic importer yielding matrix_raw '', '-', '   ', 'L Be 10110-5-0'
    assert schellack_db.execute("select count(*) n from recording where matrix_key like '%|raw:%'").fetchone()["n"] == 0
    assert all(r["recording_id"] is None for r in mentions_of(schellack_db, "synthetic-1"))

def test_second_identical_run_changes_nothing(schellack_db):
    run_import(...); stats = run_import(...)
    assert (stats.n_new, stats.n_changed, stats.n_unchanged) == (0, 0, len(DNB_FIXTURE_IDS))

def test_confirmed_decision_survives_change(schellack_db):
    # record_decision(... 'confirmed' to another recording); change payload; re-run → still linked there, method 'manual'

def test_rejected_decision_survives_rerun(schellack_db):
    # status 'rejected', recording_id null after a changed-payload run
```

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/schellack/test_import_flow.py -v` → FAIL.
- [ ] **Step 3: Implement** `flow.py`, `decisions.py`, `__main__.py`. A test-only importer (module-like object with `SOURCE_CODE = "dnb"`, `derive` returning given `MentionData`) lives in the test file.
- [ ] **Step 4: Run** → PASS; then `docker compose run --rm test` → all green.
- [ ] **Step 5: Commit** `Add shared import flow and linking store`.

---

### Task 9: Import flow: change, withdrawal, re-run edge cases

**Files:**
- Test: `tests/integration/schellack/test_import_runs.py`
- Modify: `schellack/importers/flow.py` (only where a test fails)

**Interfaces:**
- Consumes: `run_import`, `record_decision` (Task 8).

- [ ] **Step 1: Write the failing tests**

```python
def test_partial_run_withdraws_nothing(schellack_db):
    run_import(db, imp, all_records, complete=True)
    stats = run_import(db, imp, all_records[:1], complete=False)
    assert stats.n_withdrawn == 0

def test_complete_run_withdraws_missing_but_keeps_rows(schellack_db):
    stats = run_import(db, imp, all_records[:1], complete=True)
    assert stats.n_withdrawn == len(all_records) - 1
    assert count(db, "source_record") == len(all_records)      # nothing deleted

def test_withdrawn_mention_is_not_anchor(schellack_db): ...    # holding anchor withdrawn → discography mention becomes anchor

def test_reappearing_record_is_unwithdrawn(schellack_db):       # Review Focus 3
    # complete run without record X, then complete run with X → withdrawn_at null, mentions linked again

def test_duplicate_external_id_in_one_run_counts_once(schellack_db):   # Review Focus 2
    stats = run_import(db, imp, [rec_a, rec_a], complete=True)
    assert stats.n_new == 1

def test_decision_for_vanished_matrix_is_kept_and_reapplied(schellack_db):   # Review Focus 1
    # decide on matrix value V; change payload so V disappears; re-run → link_decision row still there
    # change payload back; re-run → mention for V carries the decision again

def test_failed_run_is_marked_failed(schellack_db): ...         # importer.derive raises → import_run.status 'failed'
```

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/schellack/test_import_runs.py -v` → note which fail.
- [ ] **Step 3: Fix** `flow.py` until they pass.
- [ ] **Step 4: Run** the file and the whole suite → PASS.
- [ ] **Step 5: Commit** `Cover import re-runs, withdrawal and decisions`.

---

### Task 10: Re-normalisation, merges and splits

**Files:**
- Create: `schellack/renormalize.py`
- Test: `tests/integration/schellack/test_renormalize.py`

**Interfaces:**
- Consumes: `normalize_matrix`, `NORMALIZER_VERSION`, `relink_recordings`, `choose_anchor`.
- Produces: `renormalize(conn, normalize=normalize_matrix, version: str = NORMALIZER_VERSION) -> dict` returning `{"renormalised": int, "merged": int, "split": int, "notes": list[str]}`; CLI `python -m schellack.renormalize`.

Rules (§8): for every mention with `normalizer_version != version`, compute the new key. Group the mentions of each old recording by new key. The group holding the old recording's anchor keeps the recording ID (its `matrix_key`, `family`, `prefix`, `number`, `suffix` updated); other groups go to the recording with their key (existing or new) and a `recording_split(from_id, to_id)` row is written. If two recordings end up with the same key: survivor = lowest ID; mentions and `link_decision` rows are repointed, a `recording_redirect(old_id → survivor)` is written, then the loser row is deleted. Recordings left without mentions are kept. Mentions whose new key has no number are unlinked. Every merge and split is appended to `notes`, written to a new `import_run` note. Finally `relink_recordings` over all touched recordings.

- [ ] **Step 1: Write the failing tests** — use a fake `normalize` function passed in (no change to `matrix.py`):
  - `test_up_to_date_mentions_are_untouched` (same version → `renormalised == 0`).
  - `test_two_keys_merge_into_lowest_id`: two recordings, fake normaliser maps both raw values to one key → one recording left, redirect row from the higher ID, a `link_decision` on the loser now points to the survivor.
  - `test_split_keeps_id_with_anchor_group`: one recording with a holding mention (anchor) and a Discogs mention; fake normaliser gives them different keys → old ID keeps the holding mention, new recording for the other, `recording_split` row present, note mentions both IDs.
  - `test_orphaned_recording_is_kept`.
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/schellack/test_renormalize.py -v` → FAIL.
- [ ] **Step 3: Implement** `schellack/renormalize.py`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Add re-normalisation with merges and splits`.

---

### Task 11: Persons from authority IDs

**Files:**
- Create: `schellack/persons.py`
- Test: `tests/unit/schellack/test_person_ids.py`, `tests/integration/schellack/test_persons.py`

**Interfaces:**
- Produces:
  - `bnf_check_char(digits: str) -> str` — NOID check character over `"cb" + digits` with alphabet `0123456789bcdfghjkmnpqrstvwxz` (sum of position × value, positions from 1, mod 29). Needed because Wikidata P268 includes it (§9).
  - `normalise_isni(text: str) -> str` — strip spaces and an `ISNI` prefix.
  - `create_persons_from_hints(conn) -> int` — one `person` per distinct primary hint not yet known: `gnd:` → `person.gnd`, `bnf:` → `person.bnf` (8 digits plus `bnf_check_char`), `discogs:` → `person.discogs`; `isni:` hints of the same credit go into `person.isni`. `name` = first `name_as_credited` seen. Credits without hints are not resolved (§9). Returns the number created.
  - `resolve_credits(conn) -> int` — sets `mention_person.person_id` where it is null and a hint matches a person (follow `person_redirect`).
  - `apply_authority_rows(conn, rows: list[dict]) -> dict` — each row `{"wikidata", "gnd", "bnf", "isni": [...], "viaf", "musicbrainz", "discogs", "birth", "death"}` from Task 12; fills empty ID fields and life dates of the persons it matches by any ID, then merges. Returns `{"updated": int, "merged": int, "conflicts": int}`.
  - `merge_persons(conn, keep_id: int, drop_id: int) -> None` — repoints `mention_person`, unions IDs into the survivor, writes `person_redirect`, deletes the dropped row.

Merge rule (§9): persons are merged automatically only through an equal GND or an equal Wikidata ID (union-find over those two). A group containing two different non-null GND or two different Wikidata values is not merged; one `person_conflict` row is written with the person IDs, all their IDs and the reason. A Wikidata row that matches persons only through ISNI, VIAF, BnF or Discogs fills IDs on each but merges nothing unless the filled GND/Wikidata makes them equal and conflict-free. Survivor = lowest ID.

- [ ] **Step 1: Write the failing tests** — unit tests in `tests/unit/schellack/test_person_ids.py`:

```python
def test_bnf_check_char_matches_real_arks():
    assert bnf_check_char("37898358") == "n"     # ark:/12148/cb37898358n
    assert bnf_check_char("37850073") == "z"     # ark:/12148/cb37850073z

def test_normalise_isni():
    assert normalise_isni("ISNI0000000513352029") == normalise_isni("0000 0005 1335 2029") == "0000000513352029"
```

  and integration tests in `test_persons.py`:
  - `test_persons_created_once_per_id`: SLUB fixture imported → persons with the fixture's GNDs; re-calling creates 0.
  - `test_credits_resolved`: `Kienzl, Wilhelm` credit has `person_id` of the person with `gnd = '118777149'`.
  - `test_shared_wikidata_merges_slub_and_discogs_person`: GND person and Discogs person, row `{"wikidata": "Q1", "gnd": <gnd>, "discogs": <id>}` → one person left with both IDs, redirect from the other ID, credits repointed.
  - `test_conflicting_gnd_is_not_merged`: two persons with different GNDs, one row linking both by Discogs ID → both remain, one `person_conflict` row.
  - `test_dnb_free_text_credits_stay_unresolved`.
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/schellack/test_persons.py -v` → FAIL.
- [ ] **Step 3: Implement** `schellack/persons.py`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Add persons from authority IDs with conflict-safe merging`.

---

### Task 12: Wikidata lookup client

**Files:**
- Create: `schellack/wikidata.py`
- Test: `tests/unit/schellack/test_wikidata.py`

**Interfaces:**
- Consumes: `persons.bnf_check_char`, `persons.normalise_isni`, `persons.apply_authority_rows` (Task 11).
- Produces:
  - `build_query(id_type: str, ids: list[str]) -> str` — `id_type` in `{"gnd", "bnf", "isni", "discogs"}` (properties P227, P268, P213, P1953); a `VALUES` block, OPTIONAL P227, P268, P213, P214, P434, P1953, P569, P570.
  - `parse_bindings(json_result: dict) -> list[dict]` — one row per Wikidata item in the Task 11 row shape (several ISNIs collected into a list, dates reduced to `YYYY-MM-DD` or year); an ID that occurs on two items is dropped from both rows and returned via `ambiguous` (signature: `-> tuple[list[dict], list[tuple[str, str]]]`).
  - `lookup(id_type: str, ids: list[str], cache_dir: Path, batch_size: int = 200, fetch=None) -> list[dict]` — POST to `https://query.wikidata.org/sparql`, `Accept: application/sparql-results+json`, generic `User-Agent: schellack-catalogue/0.1`, 1 s pause between batches, retry with back-off on 429/5xx; each batch result cached as `<cache_dir>/<id_type>-<sha1 of ids>.json` and reused. `fetch` is injectable for tests.
  - CLI `python -m schellack.wikidata <cache_dir>`: collects IDs from `person`, runs `lookup` per type, calls `persons.apply_authority_rows`, prints counts and ambiguous IDs.

- [ ] **Step 1: Write the failing tests**

```python
def test_build_query_uses_property():
    q = build_query("gnd", ["118777149", "11861911X"])
    assert "wdt:P227" in q and '"11861911X"' in q

def test_parse_bindings_groups_isnis_and_flags_ambiguous(): ...   # hand-written SPARQL JSON
def test_lookup_uses_cache(tmp_path): ...                         # fetch called once for two identical lookups
```

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/schellack/test_wikidata.py -v` → FAIL.
- [ ] **Step 3: Implement** `schellack/wikidata.py` (standard library `urllib` only).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Add Wikidata authority lookup`.

---

### Task 13: Move harvest scripts into the repo

**Files:**
- Create: `schellack/harvest/__init__.py`, `schellack/harvest/harvest.py` (from `D:\schellack-daten\scripts\harvest.py`), `schellack/harvest/discogs_extract.py` (from `discogs_stream_v2.py`), `schellack/harvest/README.md`

The analysis scripts (`overlap.py`, `matrix_patterns.py`, …) were one-off phase-0 measurements and stay outside. Remove the `wikidata` mode from `harvest.py` (replaced by Task 12). Keep behaviour otherwise; add a module docstring per script with usage and output file. README: one table "script → output file → when to run again", and the note that `dnb_parts_state.json` with `{"part": 24, …}` means the DNB harvest is complete.

- [ ] **Step 1: Copy, clean up and check** — `.venv\Scripts\python -m py_compile schellack\harvest\harvest.py schellack\harvest\discogs_extract.py` exits 0; `python -m schellack.harvest.harvest` without arguments prints the usage line.
- [ ] **Step 2: Commit** `Move shellac harvest scripts into the repo`.

---

# Stage 2: full import, authority lookup, performance

All stage-2 steps run on the host against the local database (`SCHELLACK_DATABASE_URL=postgresql://favorites_user:dev-password@localhost:5432/schellack`, `docker compose up -d db`). Results go into `docs/schellack-import-report.md` (created in Task 14, extended by 15–16).

### Task 14: Full import of all sources

**Files:**
- Create: `docs/schellack-import-report.md`
- Modify: `schellack/importers/dnb.py` (`DNB_ACCESS_NOTE`) after Step 2

- [ ] **Step 1: Preconditions** — `dnb_parts_state.json` is `{"part": 24, "start": 1}`; the Discogs v2 extract has finished (`discogs_shellac_v2.jsonl` has about 481,014 lines and no Python process still writes it). If Discogs is not finished, import the other three first and Discogs last.
- [ ] **Step 2: DNB access check (§10)** — open the listen URL of three digitised DNB copies (e.g. `https://d-nb.info/1123240140/34`) without login. Set `DNB_ACCESS_NOTE` to `None` if freely playable, else to the observed condition (e.g. `"Only in the DNB reading rooms"`). Commit `Set DNB access note`.
- [ ] **Step 3: Import** each source with `--complete`, in this order, timing each: `slub`, `dnb`, `bnf`, `discogs` (`.venv\Scripts\python -m schellack.importers dnb D:\schellack-daten --complete`). Expected `n_new`: SLUB 14,118; DNB 327,766 (after IDN de-duplication; reproductions included); BnF 86,876; Discogs 481,014. A difference over 0.1 % is investigated before continuing.
- [ ] **Step 3a: BnF partner records** — count BnF `source_record` rows whose UNIMARC `801 $b` is not `FR-751131015` (the BnF itself). The BnF terms exclude substantial commercial reuse of digital sound-recording data supplied by Sony Music, Universal Music, Warner Music and IDOL. Expected for 78 rpm discs: 0. If not 0, list the agencies and 5 examples in the report and ask the owner before the frontend shows them.
- [ ] **Step 4: Idempotence** — re-run `dnb --complete`: `n_new = n_changed = n_withdrawn = 0`.
- [ ] **Step 5: Counts** — record in the report: recordings; recordings with mentions from ≥2 sources; mentions linked / unlinked / by status and method; copies digitised per source; run durations. Compare the cross-source overlap with phase 0 (§ phase-0 report: SLUB 9.6 %, DNB sample 23.9 %).
- [ ] **Step 6: Commit** `Add report on the full shellac import`.

### Task 15: Authority lookup and title threshold on full data

- [ ] **Step 1: Persons** — `create_persons_from_hints`, `resolve_credits`, then `python -m schellack.wikidata D:\schellack-daten\wikidata_cache`. Record persons per ID type, share with Wikidata, merges, conflicts, ambiguous IDs. Expected order of magnitude (§9): GND persons 92.5 % in Wikidata, BnF ISNI persons 74.1 %; a deviation over 5 points is investigated.
- [ ] **Step 2: Threshold** — write 40 cross-source mention pairs with similarity between 0.3 and 0.7 (with titles and similarity) to `D:\schellack-daten\title_pairs.md`, ask the owner to mark each "same / different", set `TITLE_THRESHOLD` to the value that separates them best, then `relink_recordings` over all recordings. Record the value and the confusion counts in the report.
- [ ] **Step 3: Commit** `Tune title similarity threshold on full data`.

### Task 16: Performance check

**Files:**
- Create: `schellack/db/perfcheck.py`
- Maybe create: `schellack/db/migrations/003_indexes.sql`

**Interfaces:**
- Produces: `python -m schellack.db.perfcheck` — runs each query 5 times warm, prints median ms and the `EXPLAIN (ANALYZE, BUFFERS)` plan of the slowest. Every query filters `source.publishable` and `source_record.withdrawn_at is null` and excludes `link_status = 'rejected'`.

Queries and targets (median, warm, local): search by matrix fragment (trigram on `matrix_raw`, variants, `recording.matrix_key`) `< 200 ms`; by catalogue number `< 200 ms`; by title words (full text) `< 200 ms`; by person name (trigram on `person.name` and `name_as_credited`) `< 300 ms`; recording page (recording + mentions + copies + credits + sources, with redirect lookup) `< 50 ms`; person page (person + first 50 recordings by year) `< 100 ms`.

- [ ] **Step 1: Write and run** `perfcheck.py` on the full data.
- [ ] **Step 2: Fix misses** — add indexes in `003_indexes.sql` (applied by the runner), re-run until all targets are met or the report explains why not.
- [ ] **Step 3: Report** — timings and the final query texts into `docs/schellack-import-report.md`; these queries are the starting point of the frontend's query layer.
- [ ] **Step 4: Handoff** — update `docs/HANDOFF_schellack-katalog.md`: data model done, database state, how to rebuild it (`migrate`, four imports, persons, wikidata), result of the BnF 801 $b check, next step = frontend implementation plan.
- [ ] **Step 5: Run all tests** `docker compose run --rm test` → green. Commit `Add performance check and update shellac handoff`.

---

## Not in this plan

- Improving `normalize_matrix` (`docs/schellack-matrix-backlog.md`); `renormalize` (Task 10) is the tool for applying such changes later.
- GND `sameAs` lookups via lobid for persons missing in Wikidata (§9 "supplement").
- Works, recording sets, pseudonyms, corporate-body type, review view (§2 non-goals).
- The frontend's own compose service and query layer (frontend plan).
