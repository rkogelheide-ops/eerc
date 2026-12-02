# Person normalisation — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** DNB (and Discogs free-text author) credit lines become one credit per name with a normalised role, linked to existing persons by a precision-first name rule, and the recording page shows each person once.

**Architecture:** Role mapping moves from `catalogue/web/roles.py` into the data layer (`catalogue/roles.py`) and fills new `mention_person` columns at insert time. A text parser (`catalogue/importers/credit_text.py`) splits DNB 245 $c / 500 $a lines and Discogs free-text authors. A name-linking step (`catalogue/name_linking.py`) runs after `resolve_credits` in every pipeline path. A re-derive command rewrites credits of existing records from stored payloads without touching mention IDs. The web reads the stored columns.

**Tech Stack:** Python 3, PostgreSQL 17 (psycopg 3), Flask + Jinja2 + Babel, pytest in Docker.

**Spec:** `docs/superpowers/specs/2026-12-01-person-normalization-design.md`

## Global Constraints

- Tests run in Docker only: `docker compose run --rm test pytest <path>`. Never run `docker compose down -v` or anything that removes volume `eerc_db-data`.
- Local full DB for measurements: `docker compose exec catalogue python -m <module>` (uses the container's `CATALOGUE_DATABASE_URL`). Take the pipeline lock like every writing command.
- Precision over recall: ambiguous → unlinked. A wrong link is a failed task.
- Nothing vanishes: every DNB 245 $c / 500 $a line not removed by the per-segment `NOT_PERFORMER`/`YEAR` filters or classified as attribute produces at least one credit; every parsed credit keeps its line in `source_text`.
- Mention, recording and source-record IDs never change through this work.
- `link_method` values exactly: `authority`, `recording_context`, `unique_name`.
- `role_category` values: the existing ten (`vocal`, `instrumental`, `conductor`, `ensemble`, `accompanist`, `performer`, `composer`, `lyricist`, `arranger`, `other`) plus `author`.
- Context counts mentions with `link_status` `confirmed` or `candidate`; `rejected` never.
- Pseudo-persons are never name-match candidates: name equals "Unknown Artist" (case-insensitive) or contains an ensemble word (`orchestra`, `orchester`, `orchestre`, `band`, `chor`, `choir`, `chorus`, `coro`, `ensemble`, `quartet`, `quartett`, `trio`, `kapelle`).
- New UI strings only after PR #18 is merged into `main` (both touch `messages.po`); Task 7 starts with a rebase.
- No Azure run of the re-derive without the owner's OK.
- English for code, comments, commits, docs.

## Review Focus

1. **Initials that contradict:** "R. Goehr" on a recording where Walter Goehr is linked must stay unlinked; "W. Goehr" must link. Test in Task 5.
2. **Two candidates with one surname:** a recording linked to Beniamino *and* Rina Gigli, DNB text "Gigli" alone → unlinked. Test in Task 5.
3. **Year or "Aufnahme" in the same note as a name:** "Gré Brouwenstijn (sopr.). Aufgenommen 1951" keeps Brouwenstijn as soprano. Test in Task 3.
4. **Re-derive twice / import after re-derive:** a second re-derive changes nothing; a normal import of unchanged payloads afterwards keeps all links. Test in Task 6.
5. **Unreadable lines don't disappear:** "Conférence: Paul Nikolaus" and an unclassifiable segment still produce a credit. Test in Task 3.

---

### Task 1: Role mapping in the data layer

**Files:**
- Create: `catalogue/roles.py` (mapping moved from `catalogue/web/roles.py`, plus terms)
- Modify: `catalogue/web/roles.py` (labels only; imports `CATEGORIES`, `PERFORMING` from `catalogue.roles`)
- Move test: `tests/unit/catalogue/web/test_web_roles.py` → `tests/unit/catalogue/test_roles.py` (mapping cases), keep label tests in the web test file

**Interfaces:**
- Produces: `catalogue.roles.CATEGORIES: tuple[str, ...]` (existing ten + `"author"`, inserted after `"lyricist"`), `PERFORMING: frozenset[str]` (unchanged members), `AUTHORING = frozenset({"composer", "lyricist", "arranger", "author"})`, `role_category(raw: str | None) -> str` (unchanged behaviour), `role_term(raw: str | None) -> str | None`, `TERMS: tuple[str, ...]`.
- `TERMS` (controlled vocabulary, English keys): `soprano, mezzo-soprano, contralto, countertenor, tenor, baritone, bass-baritone, bass, voice, piano, violin, viola, cello, double-bass, flute, clarinet, oboe, trumpet, trombone, horn, saxophone, guitar, banjo, harp, organ, accordion, bandoneon, percussion, drums, xylophone, conductor, composer, lyricist, arranger`.

- [ ] **Step 1: Move the existing `role_category` cases to `tests/unit/catalogue/test_roles.py` and add `test_role_term`:**

```python
@pytest.mark.parametrize("raw,expected", [
    ("Interpret, Tenor", "tenor"), ("Tenor Vocals", "tenor"), ("Interpretin, Sopran", "soprano"),
    ("Interpret, Bassbariton", "bass-baritone"), ("721", None), ("Vocals", "voice"),
    ("Interpret, Klavier", "piano"), ("Piano", "piano"), ("Pianist", "piano"),
    ("Conductor", "conductor"), ("Interpret, Dirigent", "conductor"), ("250", "conductor"),
    ("Composed By", "composer"), ("Komponist", "composer"), ("230", "composer"),
    ("Lyrics By", "lyricist"), ("Librettist", "lyricist"), ("Arranged By", "arranger"),
    ("tenore", "tenor"), ("ténor", "tenor"), ("sopr.", "soprano"), ("Bariton", "baritone"),
    ("Bass", None), ("Producer", None), (None, None),
])
def test_role_term(raw, expected):
    assert role_term(raw) == expected
```

("Bass" alone is ambiguous between voice and instrument → `None`; "Interpret, Bass" → `"bass"`.)
Also `test_author_category_exists`: `"author" in CATEGORIES and "author" not in PERFORMING`.

- [ ] **Step 2:** `docker compose run --rm test pytest tests/unit/catalogue/test_roles.py -v` → FAIL (module missing).
- [ ] **Step 3:** Create `catalogue/roles.py` with the mapping code from `catalogue/web/roles.py` and `role_term`. `catalogue/web/roles.py` keeps `category_label` and `_LABELS` (add `"author": _("Composer / text")` — reuses an existing msgid, no new translation) and re-exports nothing else; update `catalogue/web/queries/common.py`, `persons.py`, `recordings.py`, `views.py` imports to `catalogue.roles`.
- [ ] **Step 4:** `docker compose run --rm test pytest tests/unit` → PASS.
- [ ] **Step 5:** Commit `Move role mapping into the data layer and add role terms`.

### Task 2: Credit columns, filled at insert and backfilled

**Files:**
- Create: `catalogue/db/migrations/007_credit_normalization.sql`
- Modify: `catalogue/importers/model.py` (`PersonCredit`), `catalogue/importers/flow.py` (`_insert_details`, `RunStats`), `catalogue/persons.py` (`resolve_credits`, new `backfill_roles`)
- Test: `tests/integration/catalogue/test_migrations.py`, `tests/integration/catalogue/test_import_flow.py`, `tests/integration/catalogue/test_persons.py`

**Interfaces:**
- Produces: columns `mention_person.role_category text`, `role_term text`, `source_text text`, `link_method text` (check constraint on the three values or null); migration sets `link_method = 'authority'` where `person_id is not null`.
- `PersonCredit` gains `role_category: str | None = None`, `role_term: str | None = None`, `source_text: str | None = None` (after `authority_hints`).
- `_insert_details` writes `role_category = pc.role_category or role_category(pc.role)` and `role_term = pc.role_term or role_term(pc.role)`, plus `source_text`.
- `RunStats.recordings: set[int]` — every recording id `run_import` relinked (union of the batch sets and `affected`).
- `resolve_credits` also sets `link_method = 'authority'`.
- `backfill_roles(conn) -> int`: fills `role_category`/`role_term` where `role_category is null`, one `update ... where role is not distinct from %s` per distinct raw role; returns rows updated.

- [ ] **Step 1: Tests:** `test_migration_007_columns` (columns exist, pre-linked row gets `authority`); `test_import_fills_role_columns` (SLUB fixture: "Interpret, Tenor" row has `vocal`/`tenor`); `test_run_stats_recordings` (non-empty, equals recordings of the imported mentions); `test_resolve_sets_link_method`; `test_backfill_roles` (null the columns, backfill, values back, second call returns 0).
- [ ] **Step 2:** Run `docker compose run --rm test pytest tests/integration/catalogue -k "migration_007 or role_columns or run_stats_recordings or link_method or backfill_roles" -v` → FAIL.
- [ ] **Step 3:** Implement migration and code.
- [ ] **Step 4:** Same command → PASS; then `docker compose run --rm test pytest tests/unit tests/integration` → PASS.
- [ ] **Step 5:** Commit `Store normalised roles, source text and link method per credit`.

### Task 3: Labelled sample and the credit text parser

**Files:**
- Create: `tests/fixtures/catalogue/dnb_credit_sample.jsonl`, `catalogue/importers/credit_text.py`, `tests/unit/catalogue/test_credit_text.py`
- Modify: `catalogue/importers/dnb.py` (`_persons`), `tests/unit/catalogue/test_dnb_importer.py` (`test_odeon_parade_side_two` expectation)

**Interfaces:**
- Produces: `parse_responsibility(text: str) -> list[PersonCredit]` (245 $c), `parse_note(text: str) -> list[PersonCredit]` (one 500 $a), `split_authors(text: str) -> list[str]` (shared with Task 4). Every returned credit has `source_text = text`.
- Sample line format (one JSON object per DNB line):
  `{"idn": "…", "field": "245c"|"500a", "text": "…", "credits": [{"name": "…", "category": "…", "term": "…"|null, "gnd": "…"|null}], "hard": true|false}`. `gnd` is the expected link (null = must stay unlinked); `hard` marks the cases for the owner's review.

- [ ] **Step 1: Build the sample.** About 200 lines from the local DB: all DNB lines of recording 3094, 170 random DNB lines (`tablesample`), plus the Review Focus lines and "Walter Goehr mit Orchester", "Orchestra conducted by Walter Goehr". Label names/categories/terms by hand. For each expected link, confirm the GND ID against the person row (GND / Wikidata ID of the person in the local DB matches the named human; check Wikidata label and dates when the name is short or common). Mark ~30 `hard` cases.
- [ ] **Step 2: Owner review.** Show the owner the `hard` cases as a table (text → expected credits and links) and correct the sample by their answers. Do not continue until done.
- [ ] **Step 3: Tests** in `test_credit_text.py`:
  - `test_sample_parses_as_labelled` — parametrised over the sample: names, categories, terms equal (`gnd` ignored here).
  - `test_responsibility_authors`: `"Puccini - Giacosa - Illica"` → three credits, category `author`; `"musique de P. Mascagni - paroles de Paul Milliet"` → `P. Mascagni`/`composer`, `Paul Milliet`/`lyricist`.
  - `test_note_attribute_only`: `"In Italian w. orch."`, `"Sung in original key"`, `"Sopr. u.Ten. in ital. m. Orch."` → `[]`.
  - `test_note_conductor_with_unnamed_orchestra`: `"Orchestra conducted by Walter Goehr"` → one credit `Walter Goehr`/`conductor`.
  - `test_note_name_with_accompaniment`: `"Walter Goehr mit Orchester"` → one credit `Walter Goehr`/`performer`, term `None`.
  - `test_note_named_ensemble`: `"Gré Brouwenstijn (sopr.). The Radio Philharmonic Orchestra (Hilversum). Cond.: Paul van Kempen"` → soprano, ensemble, conductor.
  - `test_year_filter_per_segment` (Review Focus 3).
  - `test_unreadable_segment_kept` (Review Focus 5): `"Conférence: Paul Nikolaus"` yields a credit containing "Paul Nikolaus".
- [ ] **Step 4:** `docker compose run --rm test pytest tests/unit/catalogue/test_credit_text.py -v` → FAIL.
- [ ] **Step 5:** Implement. Segmenting must keep abbreviations ("Sopr.", "M.o", "Dir.", "Proff.", "Lieut.", initials "W.") intact. Role words per language (de/en/it/fr/nl) map via `catalogue.roles.role_term`/`role_category`; the parser sets `role` to the role word as written. `dnb._persons` calls `parse_responsibility` per 245 $c and `parse_note` per 500 $a; `NOT_PERFORMER`/`YEAR` move inside `parse_note` and apply per segment.
- [ ] **Step 6:** `docker compose run --rm test pytest tests/unit` → PASS (update the Odeon expectation to the parsed credits).
- [ ] **Step 7:** Commit `Parse DNB credit lines into names and roles`.

### Task 4: Discogs free-text authors

**Files:**
- Modify: `catalogue/importers/discogs.py` (`_credits`)
- Test: `tests/unit/catalogue/test_discogs_importer.py`

**Interfaces:**
- Consumes: `split_authors` (Task 3).
- Rule: an entry without `id` whose `role_category(role)` is in `AUTHORING` and whose name `split_authors` splits into ≥2 parts becomes one credit per part, same `role`, `source_text` = original name. Entries with an id are unchanged.

- [ ] **Step 1: Test** `test_free_text_authors_split`: entry `{"name": "Glazer - Alstone", "role": "Written By", "id": 0}` → `["Glazer", "Alstone"]`, both `source_text == "Glazer - Alstone"`, hints `[]`; `{"name": "Fowler-Freeman-Stone", ...}` → three parts; an entry with an id and a hyphenated name (`"Jean-Pierre Rampal"`, id 5) stays one credit.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** `pytest tests/unit` → PASS.
- [ ] **Step 5:** Commit `Split Discogs free-text author credits`.

### Task 5: Name linking

**Files:**
- Create: `catalogue/name_linking.py`, `tests/unit/catalogue/test_name_linking.py`, `tests/integration/catalogue/test_name_linking.py`
- Modify: `catalogue/importers/__main__.py` (`run`), `catalogue/persons.py` (`main`)

**Interfaces:**
- Produces: `name_key(name: str) -> NameKey` with `NameKey(surname: str, given: tuple[str, ...])` — casefolded, accents stripped, accepts "Surname, Given" and "Given Surname", drops particles (`van, von, de, di, da, dal, del, della, dei, du, des, la, le`) from the surname comparison, drops titles (`Dr., Prof., comm., M.o, Lieut.`). `compatible(a: NameKey, b: NameKey) -> bool`: surnames equal and, where both have given names, first given names agree (an initial agrees with any name starting with it). `link_by_name(conn, recording_ids: set[int] | None = None) -> dict[str, int]` returning counts per `link_method` and `"cleared"`; `None` means the whole catalogue.
- Algorithm of `link_by_name` (per spec "Linking rule"):
  1. Clear `person_id`/`link_method` of `recording_context`/`unique_name` rows in scope.
  2. Variants per person: `person.name` + distinct `name_as_credited` of its `authority` credits; categories per person = categories of its `authority` credits. Exclude pseudo-persons (Global Constraints).
  3. For each unlinked credit in scope with no authority hints and category ≠ `ensemble`: context candidates = persons with `authority` credits on non-`rejected` mentions of the same recording (the credit's own mention must be non-`rejected` too), whose variants are `compatible` and whose categories on that recording are not only `{"ensemble"}`; for `author` credits the candidate must have an `AUTHORING` category there. Exactly one → `recording_context`.
  4. Still unlinked: global. Credit has a given name or initial → exactly one person in the catalogue with a compatible variant → `unique_name`; owner's V1: persons whose variants carry no given name at all do not compete when exactly one person's given name positively agrees. Surname only → only for `author` credits, exactly one compatible person with an `AUTHORING` category, and (owner's V2) that person has a GND or Wikidata ID; persons without an ID still count as competitors → `unique_name`.
  5. Linked `author` credits get `composer` or `lyricist` from the person's majority between those two among its authority credits; tie or none → stays `author`.
  Write back in batches; run as one transaction, commit at the end.
- `run()` calls `link_by_name(conn, stats.recordings)` after `resolve_credits`; `persons.main()` calls `link_by_name(conn)` (after a Wikidata merge any link can change).

- [ ] **Step 1: Unit tests** `test_name_key` ("Gigli, Beniamino" == "Beniamino Gigli" keys; "Paul van Kempen" vs "Kempen, Paul van"; "Tenore comm. Aureliano Pertile" handled by the parser, here "comm. Aureliano Pertile"), `test_compatible` ("W. Goehr"/"Goehr, Walter" True; "R. Goehr"/"Goehr, Walter" False; "Goehr"/"Goehr, Walter" True; "Benjamino Gigli" vs variant "Benjamino Gigli" True).
- [ ] **Step 2: Integration tests** on a small hand-built DB state (helper inserting recording, mentions with link status, persons with GND, credits) in `tests/integration/catalogue/test_name_linking.py`:
  - `test_recording_3094_shape`: Gigli/Caniglia/Puccini/Goehr linked by context, Giacosa/Illica by `unique_name` and set to `lyricist`, Puccini's author credit → `composer`; pseudo-person "Orchestra Conducted By Walter Goehr" linked there as ensemble does not block Goehr.
  - `test_contradicting_initial_unlinked` (Review Focus 1), `test_two_same_surname_unlinked` (Review Focus 2).
  - `test_candidate_counts_rejected_not`: same setup with the other mention `candidate` → linked; `rejected` → not.
  - `test_global_full_name_needs_unique`: two persons "Müller, Hans" → unlinked.
  - `test_link_cleared_when_ambiguous`: link, add a second compatible person on the recording, rerun → unlinked, `cleared == 1`.
  - `test_authority_links_untouched`.
- [ ] **Step 3:** Run both test files → FAIL. **Step 4:** Implement. **Step 5:** → PASS, then `pytest tests/unit tests/integration` → PASS.
- [ ] **Step 6:** Commit `Link parsed credits to existing persons by name`.

### Task 6: Re-derive command

**Files:**
- Create: `catalogue/rederive_credits.py`, `tests/integration/catalogue/test_rederive_credits.py`
- Modify: `catalogue/jobs.py` (subcommand `rederive-credits <source>`)

**Interfaces:**
- Produces: `rederive_credits(conn, source_code: str) -> int` (records processed). For `dnb`: every non-withdrawn record. For `discogs`: only records with a credit that has no hints and an `AUTHORING` category. Per record: `importer.derive(payload)`, match each derived mention to the existing mention by `(source_record_id, matrix_raw)`, delete and re-insert that mention's `mention_person` rows (reuse `flow._insert_details`; make it public as `insert_details` if needed). Batches of 1000 records, commit per batch. `main()`: CLI `python -m catalogue.rederive_credits {dnb,discogs}`, holds `pipeline_lock`, then `create_persons_from_hints`, `resolve_credits`, `backfill_roles`, `link_by_name(conn)`, `refresh_figures`, prints counts and elapsed time.

- [ ] **Step 1: Tests:** `test_rederive_replaces_credits_keeps_ids` (import DNB fixtures, overwrite credits with one junk row per mention, rederive → rows equal a fresh derive, mention ids unchanged); `test_rederive_idempotent` and `test_import_after_rederive_keeps_links` (Review Focus 4); `test_rederive_discogs_only_touches_free_text_records`; `test_jobs_rederive_command_parses` in the jobs test.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** → PASS; full `docker compose run --rm test` → PASS.
- [ ] **Step 5:** Commit `Add a command to re-derive credits from stored payloads`.

### Task 7: Website reads stored roles

**Precondition:** PR #18 merged. `git fetch && git rebase origin/main`; if #18 is still open, stop and tell the owner.

**Files:**
- Modify: `catalogue/web/queries/common.py` (`credits_by_mention` selects `role_category`, `role_term`, `source_text`; `performer_names` uses `role_category`), `catalogue/web/model.py` (`Credit` gains `role_term: str | None`, `source_text: str | None`; `category` comes from the column), `catalogue/web/queries/recordings.py`, `catalogue/web/queries/persons.py` (categories from the column), `catalogue/web/views.py` (`_credit_entries`, composers filter uses `AUTHORING`), `catalogue/web/roles.py` (`term_label(term: str) -> str`), `catalogue/web/templates/recording.html` (tooltip), `catalogue/web/translations/de/LC_MESSAGES/messages.po` + `.mo`
- Test: `tests/integration/catalogue/web/test_web_recording_page.py`, `tests/unit/catalogue/web/test_web_roles.py`, `tests/e2e/catalogue/test_web_browser.py`

**Interfaces:**
- `_credit_entries` returns per entry `{"name", "person_id", "labels": list[str], "sources": list[str], "raw": list[str]}`. `labels`: distinct `term_label(role_term)` in first-seen order; if none, the category labels; a generic label (`Performer`, `Vocal`) is dropped when the entry has any term label. `raw`: distinct raw roles and source lines, joined by " · " into the `title` attribute of the label span. Unlinked entries merge on `name_key` (Task 5) instead of the raw name.
- Term labels EN = capitalised key with words ("Tenor", "Mezzo-soprano", "Double bass"); DE: Sopran, Mezzosopran, Alt, Countertenor, Tenor, Bariton, Bassbariton, Bass, Gesang, Klavier, Violine, Viola, Violoncello, Kontrabass, Flöte, Klarinette, Oboe, Trompete, Posaune, Horn, Saxophon, Gitarre, Banjo, Harfe, Orgel, Akkordeon, Bandoneon, Schlagwerk (percussion), Schlagzeug (drums), Xylophon, Dirigent, Komposition, Text, Bearbeitung.

- [ ] **Step 1: Tests:** `test_recording_person_once_with_term` (fixture DB with Gigli credited by SLUB "Interpret, Tenor", BnF "721", DNB parsed tenor → one entry, labels `["Tenor"]`, sources `slub, bnf, dnb`); `test_conflicting_terms_both_shown` (tenor + baritone → `["Tenor", "Baritone"]`); `test_author_in_composer_section`; `test_raw_roles_in_title_attribute`; `test_term_label_translated` (unit, DE "Tenor"→"Tenor", "soprano"→"Sopran"); update the e2e recording assertions if they check role text.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement; `pybabel extract/update/compile` as in README; commit `.po` and `.mo`. **Step 4:** full `docker compose run --rm test` → PASS.
- [ ] **Step 5:** Commit `Show one normalised role per person on recording pages`.

### Task 8: Run on the local import, check the sample, report

**Files:**
- Create: `catalogue/check_credit_sample.py`
- Modify: `docs/catalogue-import-report.md` (new section), `README.md` (re-derive command, import step order), spec status line

**Interfaces:**
- `python -m catalogue.check_credit_sample tests/fixtures/catalogue/dnb_credit_sample.jsonl`: for each sample credit with `gnd` or `discogs` (optional key added in the sample review: expected link to a person without GND), find the credit row by DNB idn + `source_text` + parsed name and compare the linked person's GND; prints wrong links, missed links, and exits 1 on any wrong link.

- [ ] **Step 1:** `docker compose up -d --build`, then `docker compose exec catalogue python -m catalogue.db.migrate`.
- [ ] **Step 2:** `docker compose exec catalogue python -m catalogue.person_names /app/.cache/person-names` (Task 9), then `docker compose exec catalogue python -m catalogue.rederive_credits dnb`, then `... discogs`; note runtimes. Check that person 19574 now reads "Breuer, Franz Josef".
- [ ] **Step 3:** `docker compose exec catalogue python -m catalogue.check_credit_sample tests/fixtures/catalogue/dnb_credit_sample.jsonl` → 0 wrong links. Any wrong link: fix the rule (back to Task 3/5 with a new test), re-run.
- [ ] **Step 4:** Measure and write to the report: DNB credits per `link_method`, share unlinked, share of unreadable segments (category `performer`, no term, no person), share of DNB-only recordings with ≥1 linked person, re-derive runtimes, `link_by_name(None)` runtime (relevant for the 2 vCPU staging job).
- [ ] **Step 5:** Open http://localhost:5001/en/recording/3094 and compare with the spec's target; screenshot for the owner.
- [ ] **Step 6:** Update README and the spec status; commit `Report person normalisation on the full import`.

### Task 9: Display names from the authority files (run before Task 8)

Added 2026-12-01 by the owner. Execution order: Tasks 1–7, then 9, then 8.

**Files:**
- Create: `catalogue/person_names.py`, `tests/unit/catalogue/test_person_names.py`, `tests/integration/catalogue/test_person_names.py`
- Modify: `catalogue/jobs.py` (subcommand `person-names`), `README.md` (pipeline step)

**Interfaces:**
- `gnd_preferred_name(record: dict) -> str | None` reads `preferredName` from a lobid-gnd JSON record (`https://lobid.org/gnd/<id>.json`).
- `wikidata_label(entity: dict, qid: str) -> str | None` reads the `de` label, else `en`, from `Special:EntityData/<qid>.json`.
- `fetch_names(ids: list[tuple[str, str]], cache_dir: Path, fetch=None) -> dict[tuple[str, str], str]` — `("gnd", id)` / `("wikidata", qid)` → name; each answer cached as a file in `cache_dir` (same pattern as `catalogue.wikidata.lookup`), injectable `fetch` for tests, polite pacing and retry on HTTP 429/5xx.
- `refresh_person_names(conn, cache_dir: Path, fetch=None) -> int`: for every person with a GND (preferred) or else a Wikidata ID, set `person.name` to the fetched name when it differs; persons without an ID untouched. Returns rows changed. CLI `python -m catalogue.person_names <cache_dir>` with the pipeline lock; jobs subcommand uses the Blob cache like `wikidata`.

- [ ] **Step 1: Tests:** unit — `gnd_preferred_name({"preferredName": "Breuer, Franz Josef"}) == "Breuer, Franz Josef"`, missing field → `None`; `wikidata_label` prefers `de`, falls back to `en`, `None` without labels. Integration — person "Breuer" with GND 120553686 and fake fetch → renamed to "Breuer, Franz Josef"; person with only Wikidata → label; person with no ID unchanged; second run returns 0; a cached answer is not fetched again (fetch counter).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** `docker compose run --rm test pytest tests/unit tests/integration` → PASS.
- [ ] **Step 5:** Commit `Take person display names from GND and Wikidata`.

**Rework (changed 2026-12-02 after the per-ID run proved too slow, ~36 names a minute):** the sources are now (1) GND names from our own DNB records (`dnb_gnd_names(conn)`: MARC 100/600/700 with `$0 (DE-588)…`, `marc_person_name(subfields)` = `$a` + ` $b` + `, $c`…, NFC, non-sorting marks removed; `gnd_names_from_fields(rows)` takes the most frequent spelling), (2) the remaining GND IDs via `lobid_names(gnds, cache_dir, search=None, fetch=None)`: lobid search with 100 IDs per request, the per-ID fetch only for IDs the search misses, each answer cached as `gnd-<id>.json`, (3) Wikidata labels via `wikidata_labels(qids, cache_dir, fetch=None)`: SPARQL batches of 200 through `catalogue.wikidata.cached_batches` (`labels-<sha1>.json`; old `wikidata-<qid>.json` answers reused), only for persons without a GND name. `refresh_person_names(conn, cache_dir, fetch=None, pause=None, search=None, sparql=None, stats=None)` commits its reads before any request and writes all names in one short transaction; `main` prints names from DNB / lobid / Wikidata, changed and unchanged. `wikidata_label` and the per-ID Wikidata fetch are gone. Commit `Read person names from DNB records and batch the lobid and Wikidata lookups`.
