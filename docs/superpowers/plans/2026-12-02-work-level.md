# Work Level Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Works with parts, variant titles and typed relations, anchored in GND, BnF and the Catalog of Copyright Entries (CCE), linked to every side that carries them, shown on a work page, so that all recordings of one piece can be found.

**Architecture:** A new package `catalogue/works/` holds pure functions (title parsing, CCE parsing, anchor mapping, matching, clustering) and DB passes (load anchors, build links, feedback to persons, iterate). The build is an idempotent, versioned pass over stored mentions; the import command runs it at the end, like `resolve_credits`. The website reads the stored links (`/work/<id>`, recording page, person page, search).

**Tech Stack:** Python 3.12, PostgreSQL 17 (psycopg 3, plain SQL migrations), Flask/Jinja + Babel (de/en), pytest in Docker (`docker compose run --rm test …`), standard library HTTP (as `catalogue/wikidata.py`).

**Spec:** `docs/superpowers/specs/2026-12-02-work-level-design.md`

## Global Constraints

- **Start condition:** do not start Task 1 before `feature/eerc-person-normalization` is merged into `main`; then rebase `feature/eerc-works` onto `main`. The plan relies on its migration `007_credit_normalization.sql` (`mention_person.role_category`, `role_term`, `source_text`, `link_method`) and on `catalogue/roles.py` (`AUTHORING = {"composer", "lyricist", "arranger", "author"}`).
- Project language English (code, comments, commits, docs). Configuration from environment variables (`CATALOGUE_DATABASE_URL`); no hard-coded environment values.
- Local only: no Azure workflows, staging runs or anything that costs money without the owner's OK. Never remove the volume `eerc_db-data` (no `docker compose down -v`).
- The work build runs on the existing full import without a re-import and fits 8 GB RAM: stream and batch (server-side cursors, batches of ≤ 10,000 mentions), no all-in-memory joins over all mentions.
- Downloads (GND, BnF, CCE) go to the data folder outside Git (`<data_dir>/works/…`, locally `D:\catalogue-data\works\`); download commands are resumable (skip files already complete).
- Not used as data: MusicBrainz, IMSLP, DAHR.
- Recall over precision: unsure links are stored as `candidate`, never dropped; candidates and local works are always marked in UI.
- Hand decisions (`work_link_decision`) always win over the build.
- Public work IDs never break: merged works get a `work_redirect`, the route answers 301.
- New UI strings in both `de` and `en` (Babel catalogues under `catalogue/web/translations/`).
- Commit messages: English, imperative, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Re-import recreates mentions** (`flow.py` deletes and recreates mentions whose payload changed): after the import, `mention_work` is rebuilt and hand decisions still apply. → Task 9 test `test_import_rebuilds_work_links_and_keeps_decisions`.
2. **Title covering both sides with no side known** ("Vissi D'arte / O Mio Babbino Caro"): the mention links to both works with `side_uncertain = true`; the work page shows it once, marked. → Task 7 test `test_both_sides_title_links_both_works_uncertain`, Task 11 test `test_work_page_marks_side_uncertain`.
3. **Generic titles without composer** ("Ave Maria", "Serenade", "Potpourri", "Marsch"): never merged into one local work across different composers; without a composer and with fewer than 2 sides no local work is created. → Task 8 tests `test_generic_title_without_composer_creates_no_work`, `test_same_title_different_composers_stay_apart`.
4. **OCR noise in the CCE** (ü read as "ii", hyphenated line breaks, run-on paragraphs from two columns, page headers): entries still parse, page headers and index pages yield no entries. → Task 4 tests `test_ocr_umlaut_and_hyphen_repair`, `test_page_header_is_not_an_entry`.
5. **Merged work between rebuilds**: the old `/work/<id>` URL answers 301 to the surviving work, never 404. → Task 8 test `test_merge_writes_redirect`, Task 11 test `test_merged_work_redirects`.

---

## File Structure

| File | Responsibility |
|---|---|
| `catalogue/db/migrations/008_works.sql` | All work tables (use the next free number if 008 is taken after the rebase) |
| `catalogue/works/__init__.py` | Package docstring only |
| `catalogue/works/model.py` | Dataclasses shared by all passes |
| `catalogue/works/text.py` | `normalize`, `composer_key`, OCR repair |
| `catalogue/works/titles.py` | Parse a side title into segments |
| `catalogue/works/gnd.py` | Map lobid-gnd work records to `AnchorWork` |
| `catalogue/works/bnf.py` | Map data.bnf.fr work records to `AnchorWork` |
| `catalogue/works/cce.py` | Parse CCE OCR volumes into `CceEntry`; group entries into `AnchorWork` |
| `catalogue/works/download.py` | Resumable downloads of GND, BnF, CCE into `<data_dir>/works/` |
| `catalogue/works/anchors.py` | Load anchor works into the DB; cross-anchor merge |
| `catalogue/works/matching.py` | Match title segments to works (pure, on an in-memory `WorkIndex`) |
| `catalogue/works/clustering.py` | Local works for unmatched sides; non-musical detection |
| `catalogue/works/build.py` | The build pass: batches, decisions, writes, redirects, run stats |
| `catalogue/works/feedback.py` | Author role resolution and pseudonym claims |
| `catalogue/works/evaluate.py` | Recall report against the owner test list; precision samples |
| `catalogue/works/__main__.py` | CLI |
| `catalogue/importers/__main__.py` | Modify: call the build after `resolve_credits` |
| `catalogue/web/queries/works.py`, `catalogue/web/templates/work.html` | Work page |
| `catalogue/web/views.py`, `queries/recordings.py`, `queries/persons.py`, `queries/search.py`, `templates/recording.html`, `templates/person.html` | Modify: work links, works by person, search over work titles |
| `tests/fixtures/catalogue/works/` | Real excerpts: `gnd_works.jsonl`, `bnf_works.json`, `cce_1929_excerpt.txt`, `testlist_example.csv` |
| `tests/unit/catalogue/works/`, `tests/integration/catalogue/works/` | Tests per module |

---

### Task 1: Schema

**Files:**
- Create: `catalogue/db/migrations/008_works.sql`
- Test: `tests/integration/catalogue/test_migrations.py` (extend)

**Interfaces:**
- Produces tables (spec "Data model"): `work`, `work_title`, `work_relation`, `work_person`, `mention_work`, `work_link_decision`, `work_redirect`, `cce_entry`, `pseudonym_claim`, `mention_no_work`.

Column decisions the later tasks rely on:
- `work(id bigserial pk, title text not null, work_type text, composer_person_id bigint references person, composer_text text, composer_key text, language text, catalogue_no text, origin text not null check (origin in ('gnd','bnf','cce','local')), status text not null check (status in ('authority','candidate','confirmed')), gnd text unique, bnf text unique, cce_ids text[] not null default '{}', ids jsonb not null default '{}'` (further IDs and cross-anchor links: wikidata, viaf, the other anchor's ID)`, work_key text unique, created_at, updated_at)`.
- `work_title(work_id → work on delete cascade, title, normalized, language, kind check in ('preferred','variant','translation','as_recorded'), source, unique (work_id, normalized, kind))`; index `gin (normalized gin_trgm_ops)` and btree on `normalized`.
- `work_relation(from_work_id, to_work_id, type check in ('part_of','translation_of','arrangement_of','contained_in','other_version'), position int, status, method, source, primary key (from_work_id, to_work_id, type))`.
- `work_person(work_id, position, person_id null, name_text null, role, source, primary key (work_id, position))`.
- `mention_work(mention_id → mention on delete cascade, work_id → work, status check in ('candidate','confirmed','rejected'), method text not null, confidence numeric(3,2), segment text, title_kind text check (title_kind in ('original','translation','arrangement','contained_in')), side_uncertain bool not null default false, build_version text not null, primary key (mention_id, work_id))`; index on `work_id`.
- `work_link_decision(source_id, external_id, matrix_raw default '', work_id, status check in ('confirmed','rejected'), reason, decided_by not null, decided_at, primary key (source_id, external_id, matrix_raw, work_id))`.
- `work_redirect(old_id pk, new_id → work, merged_at)`.
- `cce_entry(id bigserial, volume text, year smallint, entry_no text, reg_no text, title text not null, normalized text not null, music_by text[], words_by text[], arranged_by text[], country text, publisher text, from_show text, pseudonym_note text, raw text not null, unique (volume, entry_no, normalized))`.
- `pseudonym_claim(id, pseudonym text, real_name text, source text, evidence text, unique (pseudonym, real_name, source))`.
- `mention_no_work(mention_id pk → mention on delete cascade, reason text, build_version text)` for non-musical sides.

- [ ] **Step 1: Write the failing test** `test_work_tables_exist` in `test_migrations.py`: after `apply_migrations`, each of the ten tables exists, and inserting `mention_work` with `status='maybe'` raises `psycopg.errors.CheckViolation`.
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/catalogue/test_migrations.py -v` — Expected: FAIL (`work` missing).
- [ ] **Step 3: Write `008_works.sql`** with the columns above and a header comment naming the spec.
- [ ] **Step 4: Run the test again** — Expected: PASS. Also run `docker compose run --rm test pytest tests/integration` — Expected: all PASS.
- [ ] **Step 5: Commit** `Add work tables`.

---

### Task 2: Text normalisation and title parsing

**Files:**
- Create: `catalogue/works/__init__.py`, `catalogue/works/model.py`, `catalogue/works/text.py`, `catalogue/works/titles.py`
- Test: `tests/unit/catalogue/works/test_text.py`, `tests/unit/catalogue/works/test_titles.py`

**Interfaces:**
- Produces:
  - `text.normalize(s: str) -> str`: lower case, accents stripped (NFKD), non-alphanumerics → single space, leading articles (`the a an der die das ein eine le la les l il lo i el un une`) dropped.
  - `text.composer_key(name: str) -> str`: surname, normalised; accepts "Puccini, Giacomo", "Giacomo Puccini", "G. Puccini", "Puccini" → `"puccini"`; "Lehár, Franz" → `"lehar"`; "Strauss, Johann (Sohn)" → `"strauss"`.
  - `text.repair_ocr(s: str) -> str`: joins `-\n` breaks; maps `ii` → `ü` only inside words that `de`-look (followed by a consonant cluster as in "kiisse", "Miinchen", "fiir"); keeps "ii" in Roman numerals ("II. Teil").
  - `model.TitleSegment(side: int | None, title: str, parent: str | None, translations: tuple[str, ...], catalogue_no: str | None, form: str | None, recording_part: str | None)`.
  - `titles.parse_title(title: str, source: str) -> list[TitleSegment]`.

- [ ] **Step 1: Write the failing tests.** Table-driven, real titles from the DB:

```python
CASES = [
  ("O mio babbino caro (Oh! My beloved daddy!)", "dnb",
   [TitleSegment(None, "O mio babbino caro", None, ("Oh! My beloved daddy!",), None, None, None)]),
  ("O mio babbino caro : aus \"Gianni Schicchi\"", "dnb",
   [TitleSegment(None, "O mio babbino caro", "Gianni Schicchi", (), None, None, None)]),
  ("Gianni Schicchi : O my beloved daddy (O mio babbino caro)", "discogs",
   [TitleSegment(None, "O my beloved daddy", "Gianni Schicchi", ("O mio babbino caro",), None, None, None)]),
  ("Vissi D'arte (Love And Music) / O Mio Babbino Caro (O My Beloved Daddy)", "discogs",
   [TitleSegment(0, "Vissi D'arte", None, ("Love And Music",), None, None, None),
    TitleSegment(1, "O Mio Babbino Caro", None, ("O My Beloved Daddy",), None, None, None)]),
  ("Ständchen = Serenade", "dnb", [TitleSegment(None, "Ständchen", None, ("Serenade",), None, None, None)]),
  ("Fantasie : aus \"Traviata\", II. Teil", "dnb",
   [TitleSegment(None, "Traviata", None, (), None, "fantasie", "II. Teil")]),
  ("Yours is my heart alone : fox trot", "dnb",
   [TitleSegment(None, "Yours is my heart alone", None, (), None, "fox trot", None)]),
  ("Impromptu Nr. 4, As-Dur, op. 90 : 1. Teil", "dnb",
   [TitleSegment(None, "Impromptu Nr. 4, As-Dur", None, (), "op. 90", None, "1. Teil")]),
  ("Eine nach der andern : aus der Neubearbeitung der Operette: \"Der Graf von Luxemburg\" / ([Musik:] Franz Lehár; [Text: Günther Schwenn])", "slub",
   [TitleSegment(None, "Eine nach der andern", "Der Graf von Luxemburg", (), None, None, None)]),
]
```

  Plus `test_normalize`, `test_composer_key` (the forms listed above), `test_ocr_umlaut_and_hyphen_repair` ("Ich kiisse ihre hand" → "Ich küsse ihre hand"; "II. Teil" unchanged; "Cleve-\nland" → "Cleveland").
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/catalogue/works -v` — Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `text.py` and `titles.py`. Rules: SLUB " / " starts the statement of responsibility (drop the rest), BnF and Discogs " / " separate sides (side index 0, 1 …; `None` when there is one segment); bracket or `=` text → translations; `aus "X"`, `from "X"`, `de "X"`, `X : Y` (X a known form word or quoted) → parent; form words list (`fantasie`, `potpourri`, `selection`, `fox trot`, `foxtrot`, `marsch`, `march`, `walzer`, `waltz`, `tango`, `one-step`, `lied`, `duett`, `arie`, `aria`, `romanze`) → `form`; recording-part markers (`\b([IVX]+|\d+)\.\s*Teil\b`, `Part \d+`, `\d+\. Fortsetzung`, `parte \d+`) → `recording_part`; catalogue numbers (`op\.?\s*\d+`, `KV\s*\d+`, `K\.\s*\d+`, `BWV\s*\d+`, `D\s*\d+`, `Hob\.\s*[IVX]+:\d+`) → `catalogue_no`. When the title is only a form + parent ("Fantasie aus Traviata"), the segment's `title` is the parent and `parent` is `None`.
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Commit** `Parse side titles into work segments`.

---

### Task 3: Anchor mapping for GND and BnF

**Files:**
- Create: `catalogue/works/gnd.py`, `catalogue/works/bnf.py`; fixtures `tests/fixtures/catalogue/works/gnd_works.jsonl`, `tests/fixtures/catalogue/works/bnf_works.json`
- Test: `tests/unit/catalogue/works/test_anchor_mapping.py`

**Interfaces:**
- Produces in `model.py`: `AnchorWork(origin: str, external_id: str, title: str, titles: list[tuple[str, str | None, str]]` (title, language, kind)`, composer_name: str | None, composer_ids: dict[str, str]` (e.g. `{"gnd": "118596756"}`)`, work_type: str | None, catalogue_no: str | None, parent_external_id: str | None, position: int | None, other_ids: dict[str, str]` (cross-anchor links, e.g. `{"bnf": "…", "wikidata": "…"}`)`, persons: list[tuple[str, str, dict]]` (name, role, ids)`)`.
- `gnd.from_lobid(record: dict) -> AnchorWork | None` (None for non-musical works).
- `bnf.from_databnf(record: dict) -> AnchorWork | None`.

- [ ] **Step 1: Build the fixtures from real data.** GND: `curl "https://lobid.org/gnd/search?q=Gianni+Schicchi+OR+Pagliacci+OR+Winterreise&filter=type:MusicalWork&format=jsonl"` → keep ≤ 20 records incl. "Il trittico. Gianni Schicchi. O mio babbino caro" (`https://d-nb.info/gnd/300122241`), its parents, "Pagliacci. Vesti la giubba", "Winterreise. Die Post". BnF: query the data.bnf.fr SPARQL endpoint for the work "Gianni Schicchi" and "O mio babbino caro" with titles, composer and part-of; store the JSON results. Record the queries in `tests/fixtures/catalogue/works/README.md`.
- [ ] **Step 2: Licence check.** Read the providers' own licence pages for GND data (DNB) and data.bnf.fr; quote the licence sentence and URL in `catalogue/harvest/README.md` under "Works sources". If GND is not CC0 or BnF not Licence Ouverte, stop and tell the owner.
- [ ] **Step 3: Write the failing tests:**

```python
def test_gnd_aria_maps_titles_parent_and_composer():
    w = gnd.from_lobid(pick_jsonl("gnd_works.jsonl", "300122241"))
    assert w.origin == "gnd" and w.title == "O mio babbino caro"
    assert w.composer_name == "Puccini, Giacomo"
    assert w.parent_external_id is not None           # Gianni Schicchi
    assert ("O mein teures Väterchen", None, "variant") in w.titles
    assert ("Il trittico. Gianni Schicchi. O mio babbino caro", None, "preferred") in w.titles
def test_gnd_non_music_record_is_skipped(): ...    # a record without type MusicalWork → None
def test_bnf_work_maps_titles_and_gnd_link(): ...  # titles, composer, other_ids may carry 'gnd'/'wikidata'
```

- [ ] **Step 4: Run** `docker compose run --rm test pytest tests/unit/catalogue/works/test_anchor_mapping.py -v` — Expected: FAIL.
- [ ] **Step 5: Implement.** GND: `title` = last ". " segment of `preferredName`; parent from `broaderTermPartitive[0].id`, else from the name's leading segments; `composer_name`/`composer_ids` from `firstComposer`; variants from `variantName`; `other_ids` from `sameAs` (Wikidata, BnF, VIAF).
- [ ] **Step 6: Run tests** — Expected: PASS.
- [ ] **Step 7: Commit** `Map GND and BnF work records to anchor works`.

---

### Task 4: CCE parsing and grouping

**Files:**
- Create: `catalogue/works/cce.py`; fixture `tests/fixtures/catalogue/works/cce_1929_excerpt.txt` (≈ 300 real OCR lines from `catalogofcopyrig243libr` and `catalogofcopyrig23123libr`, including "Sonny boy" entries, "Creola … Ripp [pseud. of H. Boero], of Italy", "Carnival prelude; from Sunny side up", "Ich kiisse ihre hand madame", a page header "CATALOGUE OF COPYRIGHT ENTRIES", an index page fragment)
- Test: `tests/unit/catalogue/works/test_cce.py`

**Interfaces:**
- Produces: `model.CceEntry(volume: str, year: int, entry_no: str | None, reg_no: str | None, title: str, music_by: list[str], words_by: list[str], arranged_by: list[str], country: str | None, publisher: str | None, from_show: str | None, pseudonym_note: str | None, raw: str)`.
- `cce.parse_volume(text: str, volume: str, year: int) -> Iterator[CceEntry]`.
- `cce.group_entries(entries: Iterable[CceEntry]) -> list[AnchorWork]` — one `AnchorWork(origin="cce", external_id=<first reg_no or volume:entry_no>)` per (normalised title, composer_key of first `music_by`); `from_show` → `parent_external_id` of a show work `("cce-show:" + normalize(show))`; arrangements (`arranged_by` non-empty) → separate work with relation `arrangement_of` in `persons`/`other_ids["arrangement_of"]`.

- [ ] **Step 1: Write the failing tests:** `test_entry_fields` (Sonny boy: title "Sonny boy", music_by contains "Ray Henderson" or the names in the excerpt; `reg_no` starts with "E"); `test_pseudonym_note` ("Creola" → `pseudonym_note == "Ripp [pseud. of H. Boero]"`, `country == "Italy"`); `test_from_show` ("Carnival prelude" → `from_show == "Sunny side up"`); `test_ocr_umlaut_and_hyphen_repair` (title "Ich küsse ihre hand madame"); `test_page_header_is_not_an_entry`; `test_group_same_title_same_composer_once` (three "Sonny boy" entries by the same composers → one work, three `cce_ids`); `test_group_same_title_other_composer_apart` (a "Sonny boy" by Pearl … → second work).
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.** Repair OCR with `text.repair_ocr`; split into paragraphs at blank lines; an entry paragraph has a title head ending at the first `;` or `,` followed by `w `, `m `, `words`, `music`, `by`, `von`, `de`, `di`, `paroles`, `worte`, and contains `©` or ` E ` + digits or `R ` + digits; names after `w and m`, `words and music by`, `words by`, `music by`, `w`, `m`, `worte von`, `musik von`, `paroles de`, `musique de`, `versi e musica di`, `arr. by`, `arr. von`; `of <Country>`; `from <Show>`; `[pseud. of …]`; publisher = text after the last `;` before the entry number.
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Commit** `Parse Catalog of Copyright Entries music volumes`.

---

### Task 5: Downloads

**Files:**
- Create: `catalogue/works/download.py`
- Modify: `catalogue/harvest/README.md` (section "Works sources": what, where, licence, command)
- Test: `tests/unit/catalogue/works/test_download.py`

**Interfaces:**
- `download.gnd(data_dir: Path) -> Path` — streams `https://lobid.org/gnd/search?q=*&filter=type:MusicalWork&format=jsonl` (gzip) to `<data_dir>/works/gnd_musical_works.jsonl.gz`; writes to `*.part` and renames when complete; skips when the final file exists.
- `download.bnf(data_dir: Path) -> Path` — data.bnf.fr works with titles, composer and links, paged SPARQL into `<data_dir>/works/bnf_works.jsonl`, resumable by page file.
- `download.cce(data_dir: Path, years: range = range(1909, 1961)) -> list[Path]` — finds Part 3 (musical compositions) volumes via `https://archive.org/advancedsearch.php` (title contains "catalog of copyright entries" and "musical compositions", year in range), downloads `<id>_djvu.txt` to `<data_dir>/works/cce/<id>.txt`, writes `<data_dir>/works/cce/volumes.json` (`id`, `year`); skips complete files.
- User-Agent `eerc/0.1` (as `catalogue/wikidata.py`), retry with back-off on 429/5xx.

- [ ] **Step 1: Write the failing tests** with a fake opener (monkeypatch `urllib.request.urlopen`): `test_gnd_download_is_atomic_and_skips_existing`, `test_cce_lists_part3_volumes_only` (advancedsearch response with a Part 1 book volume and two Part 3 music volumes → two files), `test_cce_resumes` (one file present → only the other is fetched).
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** with the standard library.
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Real run (local, free):** `python -m catalogue.works download all D:/catalogue-data` (CLI from Task 10; until then call the functions from a Python shell). Expected: GND file ≈ 347k lines; CCE ≈ 50 volumes. Note the counts in the README.
- [ ] **Step 6: Commit** `Download GND, BnF and CCE work sources`.

---

### Task 6: Load anchors into the database

**Files:**
- Create: `catalogue/works/anchors.py`
- Test: `tests/integration/catalogue/works/test_anchors.py`

**Interfaces:**
- Consumes: `AnchorWork` (Task 3, 4), `CceEntry`.
- Produces:
  - `anchors.load(conn, works: Iterable[AnchorWork], batch: int = 5000) -> LoadStats` — upsert by (`origin`, external ID column): GND → `work.gnd`, BnF → `work.bnf`, CCE → `cce_ids` contains; writes `work_title` (kind from `AnchorWork.titles`), `work_person`, `part_of` relations once all parents are loaded (second sweep), sets `composer_person_id` when a `person` with the composer's GND/BnF ID exists, else `composer_text` + `composer_key`. Status `authority` for GND/BnF, `candidate` for CCE.
  - `anchors.load_cce_entries(conn, entries: Iterable[CceEntry]) -> int` — fills `cce_entry` and `pseudonym_claim` (pseudonym from the credited name, real name from the note, source `cce`).
  - `anchors.merge_across(conn) -> int` — merges rows describing the same work: first by explicit IDs (`AnchorWork.other_ids`, stored in `work.ids` on load), then by `composer_key` + equal normalised preferred title. Loser rows: titles, persons, relations and links move to the winner; `work_redirect(old, new)`. Winner by precedence GND > BnF > CCE.
  - `LoadStats(works: int, titles: int, relations: int, persons_linked: int)`.

- [ ] **Step 1: Write the failing tests:** `test_load_gnd_fixture_builds_tree` (babbino work exists, `part_of` → Gianni Schicchi → Il trittico; variant "O mein teures Väterchen" in `work_title`); `test_load_is_idempotent` (second load: same counts); `test_composer_linked_when_person_exists` (insert person with Puccini's GND first → `composer_person_id` set); `test_merge_across_by_ids` (GND and BnF fixture for babbino with a BnF↔GND link → one row, `work_redirect` for the BnF row, both IDs on the winner); `test_merge_across_by_composer_and_title` (CCE "O mio babbino caro" by Puccini + GND → one row); `test_cce_pseudonym_claim_stored`.
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/catalogue/works/test_anchors.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Commit** `Load anchor works and merge them across sources`.

---

### Task 7: Matching

**Files:**
- Create: `catalogue/works/matching.py`
- Test: `tests/unit/catalogue/works/test_matching.py`

**Interfaces:**
- Produces:
  - `model.WorkMatch(work_id: int, segment: str, title_kind: str, method: str, confidence: float, side_uncertain: bool)`; methods: `composer_exact`, `composer_fuzzy`, `title_only`, `parent_only`.
  - `matching.WorkIndex` with `WorkIndex.from_rows(titles: Iterable[tuple[int, str, str, str | None]])` (work_id, normalized title, kind, composer_key) and `parents: dict[int, int]`.
  - `matching.match(segments: list[TitleSegment], composer_keys: set[str], index: WorkIndex, side: str | None) -> list[WorkMatch]`.
- Rules: with composer keys, candidates are that composer's works; exact normalised title (segment title or a translation) → `composer_exact` 0.9 (`title_kind` from the matched `work_title.kind`); trigram similarity ≥ `FUZZY_THRESHOLD = 0.6` → `composer_fuzzy` with the similarity as confidence; when only the parent matches, link the parent with `parent_only` 0.5. Without composer keys: exact title only, and only when the title has ≥ 3 words or ≥ 15 characters and matches exactly one work → `title_only` 0.4. Link kind (`title_kind`): `original` or `translation` from the matched `work_title.kind` (`preferred`/`variant`/`as_recorded` → `original`); a segment whose `form` is `fantasie`, `potpourri` or `selection` links to its work as `contained_in`; a match on a CCE arrangement work (relation `arrangement_of`) also links the original work as `arrangement`. Several segments with side indexes and `side is None` → every match gets `side_uncertain=True`; with a known side (`'A'`→0, `'B'`→1, `'1'`/`'Side 1'`→0, `'2'`→1) only that segment is used.
- Thresholds are constants at the top of the module, tuned later (Task 12).

- [ ] **Step 1: Write the failing tests** with a small hand-made `WorkIndex` (babbino 1 under Gianni Schicchi 2 under Il trittico 3; Vissi d'arte 4 under Tosca 5; "Sonny boy" 6 by henderson; "Ave Maria" 7 by schubert, "Ave Maria" 8 by gounod): `test_translation_title_links_aria` ("O mein teures Väterchen" + {"puccini"} → work 1, `title_kind == "translation"`); `test_parent_only_when_aria_unknown` ("Gianni Schicchi : Lauretta-Arie (unknown)" → work 2, `parent_only`); `test_both_sides_title_links_both_works_uncertain` (Vissi/babbino, `side=None` → works 4 and 1, both `side_uncertain`); `test_known_side_picks_one_segment` (`side="B"` → only work 1); `test_potpourri_links_contained_in` ("Fantasie : aus \"Tosca\", II. Teil" + {"puccini"} → work 5, `title_kind == "contained_in"`); `test_short_title_without_composer_not_matched` ("Ave Maria", no composer → `[]`); `test_title_only_unique_long_title` ("Sonny boy" is 2 words/9 chars → `[]`; add "Mother o mine my dear" as a unique long title → `title_only`).
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** (trigram similarity in Python on the composer's small candidate set; no DB access).
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Commit** `Match title segments to works`.

---

### Task 8: Clustering and the build pass

**Files:**
- Create: `catalogue/works/clustering.py`, `catalogue/works/build.py`
- Test: `tests/unit/catalogue/works/test_clustering.py`, `tests/integration/catalogue/works/test_build.py`

**Interfaces:**
- Consumes: `parse_title`, `WorkIndex`, `match`, `anchors.merge_across` (for redirects pattern).
- Produces:
  - `clustering.is_non_musical(title: str, role_categories: set[str]) -> bool` — speech/recitation/sound effects: title or form words (`rezitation`, `recitation`, `vortrag`, `rede`, `speech`, `ansprache`, `gedicht`, `sketch`, `geräusch`, `sound effects`, `vogelstimmen`) and no composer credit.
  - `clustering.local_work_key(composer_key: str | None, title: str) -> str` = `f"{composer_key or '-'}|{normalize(title)}"`.
  - `clustering.plan_local_works(unmatched: Iterable[UnmatchedSide]) -> list[LocalWorkPlan]` where `UnmatchedSide(mention_id, segment: TitleSegment, composer_key: str | None, parent_work_id: int | None)` and `LocalWorkPlan(work_key, title, composer_key, parent_work_id, mention_ids)`; owner rule: a plan exists only with `composer_key` or ≥ 2 mentions; same title with different composer keys stays apart; translations within one segment become variant titles of the plan.
  - `build.BUILD_VERSION = "works-1"`; `build.build_works(conn, *, mention_ids: Iterable[int] | None = None) -> BuildStats` — loads the `WorkIndex` from the DB, streams mentions with their credits (`role_category in AUTHORING` → composer keys via `composer_key(name_as_credited)` and the person's name), parses, matches, plans local works (inserts by `work_key`, status `candidate`, origin `local`), writes `mention_work` (replaces rows of this build version for the processed mentions, never rows whose (source, external_id, matrix_raw, work) has a `work_link_decision`; `confirmed` decisions are written as `status='confirmed', method='decision'`, `rejected` ones suppress the link), writes `mention_no_work` for non-musical sides, records an `import_run` maintenance row (source null) with counts.
  - `build.merge_local(conn, keep: int, drop: int) -> None` — moves links/titles, writes `work_redirect`.
  - `BuildStats(mentions: int, linked: int, candidates: int, local_works_created: int, no_work: int, unmatched: int)`.

- [ ] **Step 1: Write the failing unit tests:** `test_generic_title_without_composer_creates_no_work` (one "Potpourri" side, no composer → no plan); `test_two_sides_without_composer_create_local_work`; `test_same_title_different_composers_stay_apart` ("Ave Maria"/schubert and "Ave Maria"/gounod → two plans); `test_non_musical_detected` ("Rezitation: Der Erlkönig", no composer credit → True; with composer credit → False).
- [ ] **Step 2: Write the failing integration tests** (import the DNB/Discogs fixtures with `run_import`, load the GND fixture with `anchors.load`): `test_build_links_fixture_side_to_gnd_work`; `test_build_is_idempotent` (second run: same `mention_work` rows, no new works); `test_decision_rejected_suppresses_link`; `test_decision_confirmed_is_kept_and_marked`; `test_local_work_key_stable_across_rebuilds` (same `work.id` after rebuild); `test_merge_writes_redirect`; `test_build_records_maintenance_run`.
- [ ] **Step 3: Run** unit + integration tests — Expected: FAIL.
- [ ] **Step 4: Implement** with a named server-side cursor and batches of 10,000 mentions.
- [ ] **Step 5: Run tests** — Expected: PASS.
- [ ] **Step 6: Commit** `Build work links and local works`.

---

### Task 9: Import hook, feedback to persons, iteration

**Files:**
- Create: `catalogue/works/feedback.py`
- Modify: `catalogue/importers/__main__.py` (after `resolve_credits`: `build_works(conn)` and `resolve_author_roles(conn)`; update the module docstring)
- Test: `tests/integration/catalogue/works/test_feedback.py`, extend `tests/integration/catalogue/test_pipeline.py`

**Interfaces:**
- Produces:
  - `feedback.resolve_author_roles(conn) -> int` — for credits with `role_category = 'author'` on mentions linked to a work: if the credit's name key equals the work's `composer_key` → `role_category='composer'`, `role_term='composer'`; if it equals a `work_person` with role lyricist/librettist → `lyricist`; returns the number changed. Never touches credits whose category is not `author`.
  - `feedback.iterate(conn, max_rounds: int = 5) -> list[RoundStats]` — rounds of `resolve_credits` → `build_works` → `resolve_author_roles` until a round changes nothing (`RoundStats(round, credits_linked, links_changed, roles_resolved)`).

- [ ] **Step 1: Write the failing tests:** `test_author_resolved_to_composer_and_lyricist` (DNB fixture "Forzano - Puccini" credits, work with composer key puccini and work_person Forzano librettist → Puccini `composer`, Forzano `lyricist`); `test_non_author_untouched`; `test_iterate_stops_when_stable` (second round changes 0, `len(rounds) <= 2`); `test_import_rebuilds_work_links_and_keeps_decisions` (import, decide `confirmed` on a link, change the payload of that record in the fixture copy and import again → mention recreated, link present as `confirmed`).
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** and wire the import hook.
- [ ] **Step 4: Run** `docker compose run --rm test pytest tests/integration -v` — Expected: all PASS.
- [ ] **Step 5: Commit** `Feed work results back to person roles and iterate`.

---

### Task 10: CLI and the real local run

**Files:**
- Create: `catalogue/works/__main__.py`
- Modify: `README.md` (section "Works": commands, order, run times)
- Test: `tests/integration/catalogue/works/test_cli.py`

**Interfaces:**
- `python -m catalogue.works download {gnd,bnf,cce,all} <data_dir>`
- `python -m catalogue.works load {gnd,bnf,cce,all} <data_dir>` (holds `pipeline_lock`; CCE: `parse_volume` per volume → `load_cce_entries` → `group_entries` → `load`; ends with `merge_across`)
- `python -m catalogue.works build` · `python -m catalogue.works iterate [--max-rounds N]`
- `python -m catalogue.works report recall <testlist.csv>` · `python -m catalogue.works report sample <method> [--n 30]` (Task 12)

- [ ] **Step 1: Write the failing test** `test_cli_load_and_build_on_fixtures` (runs `main(["load", "gnd", <fixture dir>])` and `main(["build"])` against the test DB; asserts works and links exist and the lock is released).
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** with `argparse`, like `catalogue/importers/__main__.py`.
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Real local run** against the full import (`CATALOGUE_DATABASE_URL` of the local `catalogue` DB; no volume changes): `load all D:/catalogue-data`, then `iterate`. Note run time, peak memory (Docker stats) and the `BuildStats` per round in the README. Expected: build finishes, memory stays below ~2 GB for the Python process.
- [ ] **Step 6: Commit** `Add works CLI and document the local run`.

---

### Task 11: Website: work page, recording page, person page, search

**Files:**
- Create: `catalogue/web/queries/works.py`, `catalogue/web/templates/work.html`
- Modify: `catalogue/web/views.py`, `catalogue/web/queries/recordings.py`, `catalogue/web/queries/persons.py`, `catalogue/web/queries/search.py`, `catalogue/web/model.py`, `templates/recording.html`, `templates/person.html`, translations (de, en)
- Test: `tests/integration/catalogue/web/test_work_page.py` (and extend the recording/person/search tests); `tests/e2e` smoke for `/de/work/<id>`

**Interfaces:**
- `queries.works.get_work(conn, id: int) -> WorkPage | None` — work, anchor (`gnd`/`bnf`/`cce`/`local`), status, composer, variant titles by language, parent chain (`part_of` up to the root), children, and recordings grouped: `original`, `translation` (by `mention_work.title_kind`), `arrangement`, `contained_in`; each row: recording or mention, year, performers, label/matrix, `status`, `side_uncertain`. Public filter as the other pages (`PUBLIC_SQL`).
- Routes `/<lang>/work/<int:id>` and language-neutral `/work/<int:id>`; redirects via `resolve_id(conn, "work_redirect", id)` with 301.
- Recording page: per side "Work: <link>" with candidate mark. Person page: "Works" list (works with `composer_person_id` = person, count of recordings). Search: titles also match `work_title.normalized` (trigram index), so "babbino" finds a side titled "O du mein lieber Vater".

- [ ] **Step 1: Write the failing tests:** `test_work_page_groups_recordings` (fixture: one original, one translation, one arrangement → three groups with counts); `test_work_page_shows_parent_chain` ("Il trittico > Gianni Schicchi"); `test_work_page_marks_candidates` and `test_work_page_marks_side_uncertain`; `test_merged_work_redirects` (301 to the winner); `test_unknown_work_404`; `test_recording_page_links_work`; `test_person_page_lists_works`; `test_search_finds_side_via_work_title`.
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/catalogue/web -v` — Expected: FAIL.
- [ ] **Step 3: Implement** following the existing page pattern (`views.recording`, `queries/persons.py`); markup in the style of the sketch in the spec, Goal 5; strings in both languages.
- [ ] **Step 4: Run tests and** `docker compose run --rm test pytest tests/e2e` — Expected: PASS. Run `python -m catalogue.web.perfcheck` against the local full DB and add `/work/<babbino id>`; Expected: under the existing budget.
- [ ] **Step 5: Commit** `Show works on their own page, on recordings, persons and in search`.

---

### Task 12: Measuring: recall report and precision samples

**Files:**
- Create: `catalogue/works/evaluate.py`; fixture `tests/fixtures/catalogue/works/testlist_example.csv`
- Modify: `docs/` — add `docs/works-testlist.md` (format and how the owner fills the list)
- Test: `tests/integration/catalogue/works/test_evaluate.py`

**Interfaces:**
- Test list CSV columns: `piece` (free label), `work_hint` (title + composer, for humans), `source`, `external_id`, `matrix_raw` (one row per expected side). Kept by the owner in `D:\catalogue-data\works\testlist.csv` (not in Git).
- `evaluate.recall(conn, testlist: Path) -> RecallReport` — per piece: the work the majority of its expected sides link to, expected sides, found (confirmed + candidate on that work or a work related to it by `part_of`/`translation_of`), missed sides with their titles and credits; overall percentage against the done criterion **≥ 90 %**.
- `evaluate.sample(conn, method: str, n: int = 30, seed: int = 1) -> list[ReviewCase]` — per link: side title, credits, source, the matched work with parent chain and variant titles, method and confidence (real rows, as the owner wants for reviews).
- `evaluate.render(report) -> str` plain-text output used by the CLI.

- [ ] **Step 1: Write the failing tests:** `test_recall_counts_found_and_missed`; `test_recall_counts_translation_links_as_found`; `test_sample_shows_context_rows`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement**, wire `report recall` / `report sample` in the CLI.
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Owner checkpoint (blocks tuning).** Ask the owner for the test list (20–30 pieces: opera arias, Lieder, a march, a Schlager, a pseudonym case) and a judgement of 30 samples per method (`composer_fuzzy`, `title_only`, `parent_only`, local works). Tune `FUZZY_THRESHOLD` and the `title_only` length rule from the judgements; rebuild; run `report recall`. Done when recall ≥ 90 % and the samples show no gross errors (spec "Decisions by the owner").
- [ ] **Step 6: Commit** `Add recall report and precision samples for works`.

---

### Task 13: Final review

- [ ] **Step 1:** `docker compose run --rm test` — Expected: all tests PASS.
- [ ] **Step 2:** Fresh reviewer on the whole branch against the spec (owner rule for UI work: plan first, fresh reviewer at the end), with the Review Focus list above.
- [ ] **Step 3:** Update `docs/HANDOFF_catalogue.md` (works: commands, numbers of the local run, recall result) and the sources page text (GND, BnF, CCE with licences).
- [ ] **Step 4:** Commit `Document the work level`; PR to `main` only with the owner's OK.
