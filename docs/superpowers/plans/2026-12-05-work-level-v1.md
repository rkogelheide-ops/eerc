# Work Level v1 (data model: GND + local works) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Works with parts and variant titles, anchored in GND musical works, plus local works for the rest, linked to every side (mention) that carries them. Data model and pipeline jobs only, no website.

**Architecture:** A new package `catalogue/works/` holds pure functions (title parsing, GND mapping, matching, clustering) and three pipeline jobs: `fetch-gnd-works` (the only step that talks to lobid; writes a snapshot file to Blob Storage), `load-works` (snapshot → `work` tables) and `build-works` (idempotent, versioned pass over the stored mentions → `mention_work`, local works). Each job is registered in `catalogue/jobs.py` and the job workflow. The import does not call the build.

**Tech Stack:** Python 3.12, PostgreSQL 17 (psycopg 3, plain SQL migrations), pytest in Docker, standard library HTTP, Azure Blob via `catalogue.harvest_store.container_client`.

**Spec:** `docs/superpowers/specs/2026-12-02-work-level-design.md`. This plan replaces `docs/superpowers/plans/2026-12-02-work-level.md` for v1 and adapts it to main as of 2026-12-05 and to the AGENTS.md rules from the person-normalisation retro.

## Scope (owner decision 2026-12-05)

- **v1 (this plan):** schema for the whole work level, title parsing, GND anchor, composer-gated matching, local works, `build-works`, recall report + precision samples.
- **Later, own PRs:** BnF works (v2), CCE + pseudonym claims (v3), author-role feedback to persons and the persons ↔ works iteration, website (work page, recording/person page, search; separate plan with fresh reviewer).
- The 2026-12-02 plan's import hook (Task 9) and the local full run (Task 10, Step 5) are dropped: full runs happen in the pipeline (AGENTS.md).

## Global Constraints

- Project language English (code, comments, commits, docs). Configuration from environment variables (`CATALOGUE_DATABASE_URL`); no hard-coded environment values.
- No Azure workflows, staging runs or anything that costs money without the owner's OK. Never remove the volume `eerc_db-data`.
- No full-data run on the local `catalogue` DB without the owner's OK. Migrating the local DB (schema only) and loading GND works locally also need the owner's OK; ask once, before Task 7 Step 6.
- Migration `012_works.sql` changes the schema only: no backfill, no `update`.
- External data is an input: only `fetch-gnd-works` makes network requests. `load-works` and `build-works` read the snapshot and the DB only.
- Every job: holds `pipeline_lock` while writing, logs progress with `catalogue.progress.Progress`, writes only rows that changed (a repeat run on unchanged data writes 0 rows), records a maintenance row in `import_run` (`source_id` null) with counts, as `catalogue/renormalize.py` does.
- Runtime: each job measured on a sample of about 10,000 rows, extrapolated to 1.34 M mentions / 350 k GND works; the numbers go into `docs/operations.md`. A job must stay below 3 h (half the 6 h limit); split otherwise.
- Stream and batch: server-side cursors, batches of ≤ 10,000 mentions; fits the 8 GB laptop and the 1-vCore staging server.
- Recall over precision: unsure links are stored as `candidate`, never dropped. Hand decisions (`work_link_decision`) always win. Merged works get a `work_redirect`.
- Tests in Docker: `docker compose run --rm test pytest <path>`; in a worktree or parallel session use `docker compose -p eerc-<name> run --rm test …`. Before a Docker test run check `docker ps` for `eerc-catalogue-run-*` (none may run).
- Commit messages: English, imperative, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Facts the plan relies on (counted 2026-12-05, 1 % sample of `mention`)

| Source | Mentions in sample | With authoring credit (`role_category` composer/author/lyricist/arranger) | With `composer` | Title contains " / " | `side` set |
|---|---:|---:|---:|---:|---:|
| bnf | 1,111 | 131 | 98 | 299 | 0 |
| discogs | 8,408 | 4,360 | 4,221 | 2,150 | 5,820 |
| dnb | 3,957 | 3,387 | 1,628 | 0 | 0 |
| slub | 155 | 147 | 146 | 129 | 0 |

About 1.34 M mentions in all. Credits: `mention_person(mention_id, position, name_as_credited, role, role_category, role_term, person_id)`; `catalogue.roles.AUTHORING = {"composer", "lyricist", "arranger", "author"}`. DNB names the composer often only as `author` (free text "Forzano - Puccini"), so the composer gate uses all `AUTHORING` credits.

## Review Focus

1. **Title covering both sides with no side known** ("Vissi D'arte / O Mio Babbino Caro", Discogs without `side`, BnF): the mention links to both works with `side_uncertain = true`. → Task 5 `test_both_sides_title_links_both_works_uncertain`.
2. **Generic titles without composer** ("Ave Maria", "Serenade", "Potpourri", "Marsch"): never merged across composers; no local work without a composer key and with fewer than 2 sides. → Task 6 `test_generic_title_without_composer_creates_no_work`, `test_same_title_different_composers_stay_apart`.
3. **Re-import recreates mentions** (`catalogue/importers/flow.py` deletes and recreates mentions whose payload changed, so `mention_work` rows vanish by cascade): the next `build-works` restores them and hand decisions still apply, because decisions are keyed by `(source_id, external_id, matrix_raw)`. → Task 6 `test_rebuild_after_reimport_keeps_decision`.
4. **Repeat run writes nothing**: a second `build-works` / `load-works` on unchanged data changes 0 rows and creates no works (cheap repeat runs, AGENTS.md). → Task 4 `test_load_is_idempotent`, Task 6 `test_build_is_idempotent`.
5. **Truncated or failed snapshot download** (lobid stream breaks mid-way): no partial snapshot is uploaded; `load-works` refuses a snapshot without its completion marker. → Task 3 `test_broken_stream_uploads_nothing`, Task 4 `test_load_refuses_incomplete_snapshot`.

---

## File Structure

| File | Responsibility |
|---|---|
| `catalogue/db/migrations/012_works.sql` | All work tables (also those v2/v3 need, so later PRs add no table churn) |
| `catalogue/works/__init__.py` | Package docstring (passes, jobs, order) |
| `catalogue/works/model.py` | Dataclasses shared by all modules |
| `catalogue/works/text.py` | `normalize`, `composer_key`, `trigram_similarity` |
| `catalogue/works/titles.py` | Parse a side title into segments |
| `catalogue/works/gnd.py` | Map a lobid-gnd work record to `AnchorWork` |
| `catalogue/works/snapshot.py` | Fetch the GND snapshot (network), read it back, Blob up/download |
| `catalogue/works/anchors.py` | Load anchor works into the DB |
| `catalogue/works/matching.py` | Match title segments to works (pure, on a `WorkIndex`) |
| `catalogue/works/clustering.py` | Local works for unmatched sides; non-musical detection |
| `catalogue/works/build.py` | The build pass: batches, diff-writes, decisions, redirects, run stats |
| `catalogue/works/evaluate.py` | Recall report against the owner test list; precision samples |
| `catalogue/works/__main__.py` | Local CLI (`fetch`, `load`, `build`, `report`) |
| `catalogue/jobs.py`, `.github/workflows/catalogue-job.yml` | Modify: jobs `fetch-gnd-works`, `load-works`, `build-works` |
| `docs/operations.md`, `README.md` | Modify: runbook (order, runtimes), "Works" section |
| `tests/fixtures/catalogue/works/` | `gnd_works.jsonl` (real lobid records), `README.md` (queries used), `testlist_example.csv` |
| `tests/unit/catalogue/works/`, `tests/integration/catalogue/works/` | Tests per module |

---

### Task 1: Schema

**Files:**
- Create: `catalogue/db/migrations/012_works.sql`
- Test: `tests/integration/catalogue/test_migrations.py` (extend)

**Interfaces — tables later tasks rely on** (header comment names the spec and this plan; schema only):
- `work(id bigserial pk, title text not null, work_type text, composer_person_id bigint references person, composer_text text, composer_key text, language text, catalogue_no text, origin text not null check (origin in ('gnd','bnf','cce','local')), status text not null check (status in ('authority','candidate','confirmed')), gnd text unique, bnf text unique, cce_ids text[] not null default '{}', ids jsonb not null default '{}', work_key text unique, created_at timestamptz default now(), updated_at timestamptz default now())`; index on `composer_key`.
- `work_title(work_id → work on delete cascade, title text not null, normalized text not null, language text, kind text check in ('preferred','variant','translation','as_recorded'), source text not null, unique (work_id, normalized, kind))`; btree on `normalized`, `gin (normalized gin_trgm_ops)`.
- `work_relation(from_work_id → work on delete cascade, to_work_id → work on delete cascade, type check in ('part_of','translation_of','arrangement_of','contained_in','other_version'), position int, status text not null, method text not null, source text, primary key (from_work_id, to_work_id, type))`; index on `to_work_id`.
- `work_person(work_id → work on delete cascade, position smallint, person_id bigint references person null, name_text text null, role text not null, source text not null, primary key (work_id, position))`.
- `mention_work(mention_id → mention on delete cascade, work_id → work, status check in ('candidate','confirmed','rejected'), method text not null, confidence numeric(3,2), segment text, title_kind text check in ('original','translation','arrangement','contained_in'), side_uncertain bool not null default false, build_version text not null, primary key (mention_id, work_id))`; index on `work_id`.
- `work_link_decision(source_id smallint → source, external_id text, matrix_raw text default '', work_id bigint → work, status check in ('confirmed','rejected'), reason text, decided_by text not null, decided_at timestamptz default now(), primary key (source_id, external_id, matrix_raw, work_id))`.
- `work_redirect(old_id bigint pk, new_id → work, merged_at timestamptz default now())`.
- `mention_no_work(mention_id pk → mention on delete cascade, reason text not null, build_version text not null)`.
- `mention_work_state(mention_id pk → mention on delete cascade, digest text not null)` — input digest per mention of the last build (Task 6 skips unchanged mentions).
- Not in v1: `cce_entry`, `pseudonym_claim` (v3 adds them).

- [ ] **Step 1: Write the failing test** `test_work_tables_exist`: after `apply_migrations`, the nine tables exist; inserting `mention_work` with `status='maybe'` raises `psycopg.errors.CheckViolation`; a `work` with `origin='musicbrainz'` raises `CheckViolation`.
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/catalogue/test_migrations.py -v` — Expected: FAIL (`work` missing).
- [ ] **Step 3: Write `012_works.sql`.**
- [ ] **Step 4: Run** the test, then `docker compose run --rm test pytest tests/integration` — Expected: all PASS.
- [ ] **Step 5: Commit** `Add work tables`.

---

### Task 2: Text normalisation and title parsing

**Files:**
- Create: `catalogue/works/__init__.py`, `catalogue/works/model.py`, `catalogue/works/text.py`, `catalogue/works/titles.py`
- Test: `tests/unit/catalogue/works/test_text.py`, `tests/unit/catalogue/works/test_titles.py`

**Interfaces — Produces:**
- `text.normalize(s: str) -> str`: lower case, accents stripped (NFKD), `ß` → `ss`, non-alphanumerics → single space, leading article dropped (`the a an der die das ein eine le la les l il lo i el un une`), trimmed.
- `text.composer_key(name: str) -> str | None`: normalised surname. "Puccini, Giacomo", "Giacomo Puccini", "G. Puccini", "Puccini" → `"puccini"`; "Lehár, Franz" → `"lehar"`; "Strauss, Johann (Sohn)" → `"strauss"`; `""` → `None`.
- `text.trigram_similarity(a: str, b: str) -> float`: like pg_trgm `similarity` on normalised strings (padded word trigrams, Jaccard), in 0..1.
- `model.TitleSegment(side: int | None, title: str, parent: str | None, translations: tuple[str, ...], catalogue_no: str | None, form: str | None, recording_part: str | None)` (frozen dataclass).
- `titles.parse_title(title: str, source: str) -> list[TitleSegment]` (`source` is `source.code`: `dnb`, `discogs`, `bnf`, `slub`).

- [ ] **Step 1: Write the failing tests.** Table-driven, real titles:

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

  Plus `test_normalize` (`"L'Arlésienne"` → `"arlesienne"`, `"Der Graf von Luxemburg"` → `"graf von luxemburg"`, `"Straße"` → `"strasse"`), `test_composer_key` (the forms above), `test_trigram_similarity` (equal → 1.0, `"babbino caro"` vs `"babino caro"` > 0.6, unrelated < 0.2), `test_empty_title_gives_no_segment` (`parse_title("", "dnb") == []`, `parse_title(None or "  ", …) == []`).
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/catalogue/works -v` — Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `text.py` and `titles.py`. Rules: SLUB " / " starts the statement of responsibility (drop the rest); BnF and Discogs " / " separate sides (side index 0, 1 …; `None` when there is one segment); DNB titles are one side; bracket or `=` text → translations; `aus "X"`, `from "X"`, `de "X"`, `X : Y` with X quoted or Y the part → parent; form words (`fantasie`, `potpourri`, `selection`, `fox trot`, `foxtrot`, `marsch`, `march`, `walzer`, `waltz`, `tango`, `one-step`, `lied`, `duett`, `arie`, `aria`, `romanze`) → `form`; recording-part markers (`\b([IVX]+|\d+)\.\s*Teil\b`, `Part \d+`, `\d+\. Fortsetzung`, `parte \d+`) → `recording_part`; catalogue numbers (`op\.?\s*\d+`, `KV\s*\d+`, `K\.\s*\d+`, `BWV\s*\d+`, `D\s*\d+`, `Hob\.\s*[IVX]+:\d+`) → `catalogue_no`. When the title is only form + parent ("Fantasie aus Traviata"), `title` is the parent and `parent` is `None`.
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Sample check (read-only, local DB).** Run `parse_title` over 10,000 random titles (`tablesample system`, `set statement_timeout = '60s'`) and count segments per source, empty results and titles with > 3 segments; show the owner 20 real rows of the odd cases. Fix rules only for gross errors; the rest is v2.
- [ ] **Step 6: Commit** `Parse side titles into work segments`.

---

### Task 3: GND mapping and the snapshot fetch

**Files:**
- Create: `catalogue/works/gnd.py`, `catalogue/works/snapshot.py`; fixtures `tests/fixtures/catalogue/works/gnd_works.jsonl`, `tests/fixtures/catalogue/works/README.md`
- Modify: `catalogue/harvest/README.md` (section "Works sources": what, where, licence, command)
- Test: `tests/unit/catalogue/works/test_gnd.py`, `tests/unit/catalogue/works/test_snapshot.py`

**Interfaces — Produces:**
- `model.AnchorWork(origin: str, external_id: str, title: str, titles: list[tuple[str, str | None, str]]` (title, language, kind)`, composer_name: str | None, composer_ids: dict[str, str], work_type: str | None, catalogue_no: str | None, parent_external_id: str | None, other_ids: dict[str, str], persons: list[tuple[str, str, dict[str, str]]]` (name, role, ids)`)`.
- `gnd.from_lobid(record: dict) -> AnchorWork | None` (None when the record is not a `MusicalWork`).
- `snapshot.SNAPSHOT_NAME = "works/gnd-musical-works.jsonl.gz"`, `snapshot.MARKER_NAME = "works/gnd-musical-works.done.json"` (JSON: `{"records": n, "fetched": "YYYY-MM-DD"}`).
- `snapshot.fetch_gnd(dest: Path, opener=urllib.request.urlopen) -> int` — streams `https://lobid.org/gnd/search?q=*&filter=type:MusicalWork&format=jsonl` into `dest/<name>.part` (gzip), renames to the final name and writes the marker only when the stream ended cleanly; returns the record count. User-Agent `eerc/0.1`; retry the whole stream up to 3 times with back-off on 429/5xx or a broken connection.
- `snapshot.upload(client, folder: Path) -> None` / `snapshot.download(client, folder: Path) -> Path` — Blob container from `WIKIDATA_CACHE_CONTAINER` (default `wikidata-cache`, where the authority store lives), the marker uploaded last; `download` raises `SnapshotMissing` if the marker is absent.
- `snapshot.read_gnd(path: Path) -> Iterator[AnchorWork]` — streams the file through `from_lobid`, skipping `None`.

- [ ] **Step 1: Licence check.** Read DNB's own licence page for GND data; quote the sentence and the URL in `catalogue/harvest/README.md` under "Works sources". If GND is not CC0, stop and tell the owner.
- [ ] **Step 2: Build the fixture from real data:** ≤ 20 lobid records incl. "Il trittico. Gianni Schicchi. O mio babbino caro" (`https://d-nb.info/gnd/300122241`) with its parents, "Pagliacci. Vesti la giubba", "Winterreise. Die Post", one non-music work. Record the query URLs in the fixture README.
- [ ] **Step 3: Write the failing tests:**

```python
def test_gnd_aria_maps_titles_parent_and_composer():
    w = gnd.from_lobid(pick_jsonl("gnd_works.jsonl", "300122241"))
    assert w.origin == "gnd" and w.external_id == "300122241" and w.title == "O mio babbino caro"
    assert w.composer_name == "Puccini, Giacomo" and w.composer_ids["gnd"]
    assert w.parent_external_id is not None                 # Gianni Schicchi
    assert ("O mein teures Väterchen", None, "variant") in w.titles
    assert ("Il trittico. Gianni Schicchi. O mio babbino caro", None, "preferred") in w.titles
def test_gnd_non_music_record_is_skipped(): ...             # → None
def test_fetch_writes_snapshot_and_marker(tmp_path): ...    # fake opener, 3 lines → count 3, marker present
def test_broken_stream_uploads_nothing(tmp_path): ...       # opener raises mid-stream 4× → exception, no final file, no marker
def test_download_without_marker_raises(): ...              # tests/fake_blob.py
```

- [ ] **Step 4: Run** `docker compose run --rm test pytest tests/unit/catalogue/works -v` — Expected: FAIL.
- [ ] **Step 5: Implement.** GND: `title` = last ". " segment of `preferredName`; parent from `broaderTermPartitive[0].id`, else none; composer from `firstComposer`; variants from `variantName`; `other_ids` from `sameAs` (Wikidata, VIAF, BnF); `work_type` from `form` / `formOfWork` labels where present.
- [ ] **Step 6: Run tests** — Expected: PASS.
- [ ] **Step 7: Runtime estimate (network, read-only, small):** fetch the first 10,000 lines of the lobid stream locally into the scratchpad, time it, extrapolate to the total from `https://lobid.org/gnd/search?q=*&filter=type:MusicalWork&size=0` (`totalItems`). Note time and file size in the README. If the estimate exceeds 3 h, stop and tell the owner (fallback: DNB's GND work dump).
- [ ] **Step 8: Commit** `Map GND work records and fetch the GND works snapshot`.

---

### Task 4: Load anchors

**Files:**
- Create: `catalogue/works/anchors.py`
- Test: `tests/integration/catalogue/works/test_anchors.py`

**Interfaces:**
- Consumes: `AnchorWork`, `snapshot.read_gnd`, `text.normalize`, `text.composer_key`.
- Produces:
  - `anchors.load(conn, works: Iterable[AnchorWork], batch: int = 5000, total: int | None = None) -> LoadStats` — upsert by `work.gnd`; `work_title` rows (kind from `AnchorWork.titles`, `source='gnd'`); `work_person`; `part_of` relations in a second sweep after all works exist (`method='authority'`, `status='confirmed'`); `composer_person_id` when a `person` with the composer's GND exists, else `composer_text`; `composer_key` always; status `authority`, origin `gnd`. Writes a row only if its values differ (`... on conflict do update ... where (cols) is distinct from (excluded cols)`); commits per batch; `Progress("load-works", total)`.
  - `LoadStats(works_written: int, titles_written: int, relations_written: int, persons_linked: int)`.
  - `anchors.main(argv)`: downloads the snapshot (`snapshot.download`), counts lines for `total`, loads under `pipeline_lock`, records an `import_run` maintenance row with the stats.

- [ ] **Step 1: Write the failing tests:** `test_load_gnd_fixture_builds_tree` (babbino exists, `part_of` → Gianni Schicchi → Il trittico; "O mein teures Väterchen" in `work_title`); `test_load_is_idempotent` (second load: `LoadStats` all 0); `test_composer_linked_when_person_exists` (person with Puccini's GND → `composer_person_id` set); `test_changed_record_updates_only_that_work` (one title changed → `works_written == 1`); `test_load_refuses_incomplete_snapshot` (`anchors.main` with a fake Blob lacking the marker → `SnapshotMissing`, no rows).
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/catalogue/works/test_anchors.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Commit** `Load GND works into the work tables`.

---

### Task 5: Matching

**Files:**
- Create: `catalogue/works/matching.py`
- Test: `tests/unit/catalogue/works/test_matching.py`

**Interfaces — Produces:**
- `model.WorkMatch(work_id: int, segment: str, title_kind: str, method: str, confidence: float, side_uncertain: bool)`; methods `composer_exact`, `composer_fuzzy`, `title_only`, `parent_only`.
- `matching.WorkIndex.from_rows(titles: Iterable[tuple[int, str, str, str | None]], parents: dict[int, int]) -> WorkIndex` (rows: work_id, normalized title, kind, composer_key).
- `matching.match(segments: list[TitleSegment], composer_keys: set[str], index: WorkIndex, side: str | None) -> list[WorkMatch]`.
- Constants at the top: `FUZZY_THRESHOLD = 0.6`, `TITLE_ONLY_MIN_WORDS = 3`, `TITLE_ONLY_MIN_CHARS = 15`.
- Rules: with composer keys, candidates are those composers' works; exact normalised title (segment title or a translation) → `composer_exact` 0.9; `trigram_similarity ≥ FUZZY_THRESHOLD` → `composer_fuzzy` with the similarity as confidence; only the parent matches → link the parent, `parent_only` 0.5. Without composer keys: exact title only, title with ≥ 3 words or ≥ 15 characters, exactly one work → `title_only` 0.4. `title_kind`: `translation` when the matched `work_title.kind` is `translation` or the match came from the segment's translation part; else `original`; segment `form` in (`fantasie`, `potpourri`, `selection`) → `contained_in`. Several segments with side indexes and `side is None` → every match `side_uncertain=True`; known side (`'A'`, `'1'`, `'Side 1'` → 0; `'B'`, `'2'`, `'Side 2'` → 1) → only that segment; an unknown side value → treated as `None`.

- [ ] **Step 1: Write the failing tests** with a hand-made index (babbino 1 under Gianni Schicchi 2 under Il trittico 3; Vissi d'arte 4 under Tosca 5; "Sonny boy" 6 / henderson; "Ave Maria" 7 / schubert, "Ave Maria" 8 / gounod; "Mother o mine my dear" 9, no composer): `test_translation_title_links_aria` ("O mein teures Väterchen" + {"puccini"} → 1, `translation`); `test_fuzzy_spelling` ("O mio babino caro" + {"puccini"} → 1, `composer_fuzzy`); `test_parent_only_when_aria_unknown` ("Gianni Schicchi : Lauretta-Arie" → 2, `parent_only`); `test_both_sides_title_links_both_works_uncertain` (side None → 4 and 1, both uncertain); `test_known_side_picks_one_segment` (side "B" → only 1); `test_potpourri_links_contained_in` ("Fantasie : aus \"Tosca\", II. Teil" + {"puccini"} → 5, `contained_in`); `test_composer_selects_among_same_titles` ("Ave Maria" + {"gounod"} → 8 only); `test_short_title_without_composer_not_matched` ("Ave Maria", no composer → `[]`); `test_title_only_unique_long_title` ("Mother o mine my dear" → 9, `title_only`).
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** (no DB access; fuzzy only over the composer's candidate titles).
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Commit** `Match title segments to works`.

---

### Task 6: Clustering and the build pass

**Files:**
- Create: `catalogue/works/clustering.py`, `catalogue/works/build.py`
- Test: `tests/unit/catalogue/works/test_clustering.py`, `tests/integration/catalogue/works/test_build.py`

**Interfaces:**
- Consumes: `parse_title`, `WorkIndex`, `match`, `composer_key`, `AUTHORING`.
- Produces:
  - `clustering.is_non_musical(title: str, role_categories: set[str]) -> bool` — title or form words (`rezitation`, `recitation`, `vortrag`, `rede`, `speech`, `ansprache`, `gedicht`, `sketch`, `geräusch`, `sound effects`, `vogelstimmen`) and no `AUTHORING` credit with role `composer`.
  - `clustering.local_work_key(composer_key: str | None, title: str) -> str` = `f"{composer_key or '-'}|{normalize(title)}"`.
  - `clustering.UnmatchedSide(mention_id: int, segment: TitleSegment, composer_key: str | None, parent_work_id: int | None)`; `clustering.LocalWorkPlan(work_key: str, title: str, composer_key: str | None, parent_work_id: int | None, mention_ids: list[int], variants: list[str])`.
  - `clustering.plan_local_works(unmatched: Iterable[UnmatchedSide]) -> list[LocalWorkPlan]` — a plan only with a composer key or ≥ 2 mentions; same title, different composer keys → separate plans; translations of the segments → `variants`.
  - `build.BUILD_VERSION = "works-1"`; `build.build_works(conn, *, mention_ids: Sequence[int] | None = None, dry_run: bool = False) -> BuildStats`:
    1. load the `WorkIndex` from `work_title` + `work` + `work_relation (part_of)`;
    2. stream public mentions (server-side cursor, batches of 10,000) with title, side, source code and their `AUTHORING` credits (composer keys from `name_as_credited` and, if linked, the person's name);
    3. per mention compute the input digest (sha1 over title, side, source, sorted composer keys, `BUILD_VERSION`, the index's version = max `work.updated_at` + count) and skip mentions whose `mention_work_state.digest` is equal;
    4. parse, match; collect unmatched sides; after the stream, plan local works over all unmatched (in-memory, only key + mention id per side) and insert them by `work_key` (origin `local`, status `candidate`, `as_recorded` titles);
    5. write `mention_work` as a diff against the existing rows of each processed mention (insert new, update changed, delete gone; never write over a `method='decision'` row); `mention_no_work` likewise; update `mention_work_state`;
    6. apply `work_link_decision`: `confirmed` → row with `status='confirmed', method='decision'`; `rejected` → no row;
    7. with `dry_run`, roll back at the end and only return the stats; else commit per batch, `Progress("build-works", total)`, record an `import_run` maintenance row.
  - `build.merge_works(conn, keep: int, drop: int) -> None` — moves links, titles, relations to `keep`, writes `work_redirect(drop, keep)`, deletes `drop`.
  - `build.record_work_decision(conn, mention_id: int, work_id: int, status: str, decided_by: str, reason: str | None = None) -> None` — stores by the mention's `(source_id, external_id, matrix_raw)` and applies it at once; commits.
  - `BuildStats(mentions: int, skipped_unchanged: int, linked: int, candidates: int, local_works_created: int, no_work: int, unmatched: int, rows_written: int)`.
  - `build.main(argv)`: `--sample N` (random N mention IDs), `--dry-run`; holds `pipeline_lock` unless `--dry-run`.

- [ ] **Step 1: Write the failing unit tests:** `test_generic_title_without_composer_creates_no_work` (one "Potpourri" side, no composer → no plan); `test_two_sides_without_composer_create_local_work`; `test_same_title_different_composers_stay_apart` ("Ave Maria"/schubert vs gounod → two plans); `test_non_musical_detected` ("Rezitation: Der Erlkönig", no composer → True; with composer credit → False).
- [ ] **Step 2: Write the failing integration tests** (import DNB/Discogs fixtures with the existing helpers, load `gnd_works.jsonl` with `anchors.load`): `test_build_links_fixture_side_to_gnd_work`; `test_build_is_idempotent` (second run: `rows_written == 0`, `skipped_unchanged == mentions`, no new works); `test_changed_credit_rebuilds_only_that_mention`; `test_decision_rejected_suppresses_link`; `test_decision_confirmed_is_kept_and_marked`; `test_rebuild_after_reimport_keeps_decision` (decide, re-import the record with a changed payload so `flow.py` recreates the mention, rebuild → link present as `confirmed`); `test_local_work_key_stable_across_rebuilds`; `test_merge_writes_redirect`; `test_dry_run_writes_nothing`; `test_build_records_maintenance_run`.
- [ ] **Step 3: Run** unit + integration tests — Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run tests** — Expected: PASS.
- [ ] **Step 6: Commit** `Build work links and local works`.

---

### Task 7: Jobs, CLI and runtime estimate

**Files:**
- Create: `catalogue/works/__main__.py`
- Modify: `catalogue/jobs.py` (commands `fetch-gnd-works`, `load-works`, `build-works`; module docstring), `.github/workflows/catalogue-job.yml` (options and comment lines), `docs/operations.md` (runbook: order `migrate` (012) → `fetch-gnd-works` → `load-works` → `build-works`; when to repeat: `build-works` after every import and after `rederive-credits` / `person-names`; `fetch-gnd-works` + `load-works` quarterly), `README.md` (section "Works")
- Test: `tests/integration/catalogue/test_jobs.py` (extend), `tests/integration/catalogue/works/test_cli.py`

**Interfaces:**
- Local CLI: `python -m catalogue.works fetch <dir>` · `load <dir>` (reads a local snapshot) · `build [--sample N] [--dry-run]` · `report recall <testlist.csv>` · `report sample <method> [--n 30]` (Task 8).
- Jobs: `fetch-gnd-works` (temp folder → `snapshot.fetch_gnd` → `snapshot.upload`; no DB), `load-works` (`snapshot.download` → `anchors.main`), `build-works` (`build.main([])`).

- [ ] **Step 1: Write the failing tests:** `test_jobs_parser_knows_work_commands` (the three commands parse); `test_load_works_job_with_fake_blob` (fixture snapshot + marker in `tests/fake_blob.py` → works in the DB, lock released); `test_cli_load_and_build_on_fixtures`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** with `argparse`, like the existing commands.
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Owner checkpoint.** Ask the owner for OK to (a) apply migration 012 to the local `catalogue` DB (schema only, seconds) and (b) run `load-works` locally from the snapshot fetched in Task 3 or a full local fetch (≈ the Task 3 estimate). Check `pg_stat_activity` first.
- [ ] **Step 6: Runtime estimate on a sample:** `python -m catalogue.works build --sample 10000 --dry-run` against the local DB; time it, extrapolate to 1.34 M mentions; note memory (`docker stats`) and `BuildStats`. Put load and build numbers into `docs/operations.md`. If `build-works` would exceed 3 h, stop and propose a split (e.g. per source) to the owner.
- [ ] **Step 7: Commit** `Add work jobs and document their order and runtime`.

---

### Task 8: Measuring: recall report and precision samples

**Files:**
- Create: `catalogue/works/evaluate.py`; fixture `tests/fixtures/catalogue/works/testlist_example.csv`; `docs/works-testlist.md` (format, how the owner fills the list)
- Test: `tests/integration/catalogue/works/test_evaluate.py`

**Interfaces — Produces:**
- Test list CSV: `piece`, `work_hint`, `source`, `external_id`, `matrix_raw` (one row per expected side). Kept by the owner outside Git (`D:\catalogue-data\works\testlist.csv`).
- `evaluate.recall(conn, testlist: Path) -> RecallReport` — per piece: the work most of its expected sides link to, expected, found (confirmed + candidate on that work or one related by `part_of`), missed sides with title and credits; overall percentage against **≥ 90 %**.
- `evaluate.sample(conn, method: str, n: int = 30, seed: int = 1) -> list[ReviewCase]` — per link: side title, credits, source, matched work with parent chain and variant titles, method, confidence (real rows, owner rule for reviews).
- `evaluate.render(report) -> str`.

- [ ] **Step 1: Write the failing tests:** `test_recall_counts_found_and_missed`; `test_recall_counts_part_of_links_as_found`; `test_sample_shows_context_rows`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement**; wire `report recall` / `report sample` into the CLI.
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Commit** `Add recall report and precision samples for works`.
- [ ] **Step 6: Owner checkpoint (does not block the PR).** Ask for the test list (20–30 pieces) and judgements on 30 samples per method, built from the sample run of Task 7. Tuning `FUZZY_THRESHOLD` and the `title_only` rule follows on staging data after the first pipeline run.

---

### Task 9: Final review

- [ ] **Step 1:** `docker compose run --rm test` — Expected: all PASS.
- [ ] **Step 2:** Fresh reviewer on the whole branch against the spec and this plan, with the Review Focus list (thorough on linking and the diff-writes; light on docs).
- [ ] **Step 3:** Update `docs/HANDOFF_catalogue.md` (works v1: jobs, order, runtime estimates, what v2/v3 add).
- [ ] **Step 4:** Commit `Document the work level v1`; open the PR to `main` only with the owner's OK. Staging rollout (`migrate`, `fetch-gnd-works`, `load-works`, `build-works`) only with the owner's OK.
