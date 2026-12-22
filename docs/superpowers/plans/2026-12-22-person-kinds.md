# Person kinds (ensembles, placeholders) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every person row gets a kind (`person`, `ensemble`, `placeholder`) in build stage B2. The website labels ensembles. Placeholders get no page, no search hit, no count and no link (#64, #162).

**Architecture:** Migration 027 adds `person.kind`. A pure decision function in `catalogue/person_kinds.py` decides the kind from the row, its credit counts and the placeholder file; B2 applies it at its end. The website reads `kind` in its queries. A read-only report reuses the decision function.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL, Flask/Jinja2, Babel, pytest in Docker.

**Spec:** `docs/superpowers/specs/2026-12-22-person-kinds-design.md`

## Global Constraints

- Commit messages end with `Refs #64` (plus `Refs #162` where placeholders are touched) and the Co-Authored-By trailer.
- Tests: `docker compose -p eerc-dup62 run --rm test pytest <path>` (own project name; another session uses `eerc-works`). Never run two test commands at once on the same project.
- Use `MSYS_NO_PATHCONV=1` for `docker compose exec`/`cp` commands with `/tmp/...` paths.
- Kinds: `("person", "ensemble", "placeholder")`. Ensemble by roles: at least 3 credits, more than half with `role_category = 'ensemble'`. Credits = all `mention_person` rows linked to the person; a null category counts toward the total only.
- Order: placeholder file → life dates make a person → ensemble by `is_pseudo(name)` or by roles → person.
- Placeholder page answers 410. Ensemble glossary text: "An orchestra, choir, band or other group the sources credit on a record."
- Sample: 50 ensembles, seed 64, at least 15 with reason `roles`; `top.csv` the 50 ensembles with most credits.
- No full build and no B2 run on the local `catalogue` database without the owner's OK; the report is read-only.

## Review Focus

- A placeholder that is a work's composer: the work page shows the text without a link, and no link anywhere leads to a 410 page (Task 4 test `test_placeholder_composer_has_no_link`).
- A stale page-cache entry for a placeholder must not be served: the cache lookup ignores placeholders (Task 3 test `test_cache_ignores_placeholder_pages`).
- An ensemble with life dates from Wikidata (a band named after its leader, e.g. "Vi Burnside & Orchestra") stays a person (Task 1 test `test_life_dates_make_a_person`).
- A person row with no credits at all: kind from the name only, never a division by zero (Task 1 test `test_no_credits_uses_the_name_only`).
- The placeholder file with an ID that no row carries: ignored without error (Task 1 test `test_unknown_placeholder_ids_are_ignored`).

---

### Task 1: Migration, decision function, placeholder file

**Files:**
- Create: `catalogue/db/migrations/027_person_kind.sql`
- Create: `catalogue/person_kinds.py`
- Create: `catalogue/data/placeholder_persons.csv`
- Test: `tests/unit/catalogue/test_person_kinds.py`, `tests/integration/catalogue/test_migrations.py` (new `test_migration_027_person_kind`)

**Interfaces:**
- Produces:
  - `KINDS = ("person", "ensemble", "placeholder")`, `MIN_ROLE_CREDITS = 3`, `ID_KINDS = ("gnd", "wikidata", "bnf", "discogs", "sbn", "viaf", "musicbrainz")`
  - `PLACEHOLDERS_CSV = Path(__file__).parent / "data" / "placeholder_persons.csv"`
  - `load_placeholders(path: Path = PLACEHOLDERS_CSV) -> set[str]` — IDs like `"wikidata:Q56678558"`.
  - `decide_kind(person: dict, credits: int, ensemble_credits: int, placeholders: set[str]) -> tuple[str, str]` — `(kind, reason)`; reasons: `placeholder`, `life_dates` (a person kept despite an ensemble match), `name`, `roles`, `name+roles`, `person`. `person` has keys `name, birth_text, death_text` and the `ID_KINDS`.
  - `KIND_COLUMNS = ("id", "name", "birth_text", "death_text") + ID_KINDS`
  - `ROLE_COUNTS_SQL` — `select person_id, count(*) n, count(*) filter (where role_category = 'ensemble') e from mention_person where person_id is not null group by 1`

- [ ] **Step 1: Write the failing tests**

Unit (helper `row(name, **kw)` with all `KIND_COLUMNS` but id `None`):

```python
def test_a_listed_id_makes_a_placeholder():
    assert decide_kind(row("unbekannter Urheber", wikidata="Q56678558"), 40000, 0, {"wikidata:Q56678558"}) == ("placeholder", "placeholder")

def test_placeholder_wins_over_ensemble_words():   # "Unknown Artist" matches is_pseudo
    assert decide_kind(row("Unknown Artist", discogs="355"), 5, 0, {"discogs:355"})[0] == "placeholder"

def test_ensemble_by_name():
    assert decide_kind(row("The Philadelphia Orchestra"), 10, 0, set()) == ("ensemble", "name")

def test_ensemble_by_roles():
    assert decide_kind(row("Conjunto Bajan"), 4, 4, set()) == ("ensemble", "roles")

def test_ensemble_by_name_and_roles():
    assert decide_kind(row("Peerless Quartet"), 10, 9, set()) == ("ensemble", "name+roles")

def test_roles_need_three_credits_and_a_majority():
    assert decide_kind(row("Conjunto Bajan"), 2, 2, set())[0] == "person"
    assert decide_kind(row("Conjunto Bajan"), 4, 2, set())[0] == "person"

def test_life_dates_make_a_person():
    assert decide_kind(row("Vi Burnside & Orchestra", birth_text="1915"), 5, 5, set()) == ("person", "life_dates")

def test_no_credits_uses_the_name_only():
    assert decide_kind(row("Temple Church Choir"), 0, 0, set()) == ("ensemble", "name")
    assert decide_kind(row("Caruso, Enrico"), 0, 0, set()) == ("person", "person")

def test_unknown_placeholder_ids_are_ignored():
    assert decide_kind(row("Caruso, Enrico", gnd="1"), 9, 0, {"wikidata:Q404"}) == ("person", "person")

def test_load_placeholders_reads_the_file(tmp_path): ...   # header + "wikidata:Q1,x,y" -> {"wikidata:Q1"}

def test_the_shipped_placeholder_file_names_authority_ids():
    ids = load_placeholders()
    assert "wikidata:Q56678558" in ids and "wikidata:Q3108914" in ids and "wikidata:Q56260622" in ids
    assert all(i.partition(":")[0] in ID_KINDS and i.partition(":")[2] for i in ids)
```

Migration test: after migrate, a new person reads `kind = 'person'`; `update ... set kind = 'ensemble'` and `'placeholder'` work; `'band'` raises `psycopg.errors.CheckViolation`.

- [ ] **Step 2: Run them to see them fail**

Run: `docker compose -p eerc-dup62 run --rm test pytest tests/unit/catalogue/test_person_kinds.py tests/integration/catalogue/test_migrations.py::test_migration_027_person_kind -q`
Expected: FAIL (`ModuleNotFoundError: catalogue.person_kinds`; column `kind` missing).

- [ ] **Step 3: Write the migration** — header comment as in 026 ("Schema only. Filled by build stage B2 ..."), `alter table person add column kind text not null default 'person' check (kind in ('person', 'ensemble', 'placeholder'));`

- [ ] **Step 4: Implement `catalogue/person_kinds.py`** — `is_pseudo` from `catalogue.name_linking`; module docstring states the rule order and the report usage line of Task 5.

- [ ] **Step 5: Compile the placeholder file** — read-only query on the local database (check `pg_stat_activity` first): persons whose name matches `^(unbekannter Urheber|verschiedene Interpreten|überliefert|anonym|Anonymous( Artists)?|Unknown Artist|Various|Traditional|N\.N\.)$` (case-insensitive), with their IDs and public credits. Write one line per authority ID (`id,name,reason`; reasons `unknown author`, `various artists`, `traditional`). Rows without any ID cannot be listed; note them in the PR description.

- [ ] **Step 6: Run the tests**

Run: same as Step 2. Expected: all pass.

- [ ] **Step 7: Commit** — `Decide person kinds: ensembles and placeholders` (Refs #64, Refs #162).

### Task 2: Kind step in build stage B2

**Files:**
- Modify: `rebuild/stage_b_persons.py` (`set_kinds`, called last in `run_persons`, after "name links")
- Test: `tests/rebuild/test_stage_b_persons.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: `set_kinds(conn, placeholders: set[str] | None = None) -> dict[str, int]` with keys `kind_person`, `kind_ensemble`, `kind_placeholder`, `kind_changed`; `None` means `load_placeholders()`.

- [ ] **Step 1: Failing tests** (fresh build schema, helpers `_person`/`_credit` exist in the file; `_credit` gets an optional `role_category`):
  - `test_set_kinds_marks_ensembles_and_placeholders`: "The Philadelphia Orchestra" → ensemble; a person with `wikidata='Q56678558'` and `set_kinds(conn, {"wikidata:Q56678558"})` → placeholder; "Caruso, Enrico" → person; counts match.
  - `test_set_kinds_writes_only_changes`: a second call returns `kind_changed == 0`.
  - `test_run_persons_reports_kind_counts`: `build_through(..., "b1")`, `run_persons` → `"kind_ensemble"` in counts.
- [ ] **Step 2: Run** `docker compose -p eerc-dup62 run --rm test pytest tests/rebuild/test_stage_b_persons.py -q` → the new tests FAIL (ImportError).
- [ ] **Step 3: Implement** — one select of `KIND_COLUMNS + ("kind",)`, one `ROLE_COUNTS_SQL`, decide in Python, `executemany` an update for rows whose kind differs, commit, log counts. In `run_persons`: `counts |= _timed("kinds", lambda: set_kinds(conn))` after the name links line.
- [ ] **Step 4: Run** `docker compose -p eerc-dup62 run --rm test pytest tests/rebuild -q` → all pass (the today-comparison test does not compare `kind`; if it does, add the column to its ignore list with a comment naming #64).
- [ ] **Step 5: Commit** — `Set person kinds in build stage B2`.

### Task 3: Placeholders out of figures, search and page cache

**Files:**
- Modify: `catalogue/figures.py` (`PERSON_FIGURES_SQL`), `catalogue/web/queries/search.py` (`_persons`, both count paths), `catalogue/web/page_cache.py` (`_lookup` for kind `person`)
- Test: `tests/integration/catalogue/test_figures*.py` (the file that tests `refresh_figures`; find with grep), `tests/integration/catalogue/web/test_web_search.py`, `tests/integration/catalogue/web/test_page_cache*.py` (find with grep)

**Interfaces:**
- Consumes: column `person.kind` (Task 1).

- [ ] **Step 1: Failing tests**
  - `test_placeholders_get_no_search_figure`: a placeholder with a public credit has no `person_figures` row after `refresh_figures`.
  - `test_placeholders_are_no_search_hit`: search for its name finds no person, with stored figures and with the live count path.
  - `test_cache_ignores_placeholder_pages`: a page_cache row for `/en/person/<id>` of a placeholder → `cached_page(...) is None`.
- [ ] **Step 2: Run** them → FAIL.
- [ ] **Step 3: Implement** — `join person p on p.id = mp.person_id and p.kind <> 'placeholder'` in `PERSON_FIGURES_SQL`; `where c.kind <> 'placeholder'` in the search candidates (the `columns` select); in `_lookup`, for `entity == "person"`, `e.kind <> 'placeholder'` inside the exists.
- [ ] **Step 4: Run** the three test files → pass.
- [ ] **Step 5: Commit** — `Leave placeholders out of search figures, search and page cache` (Refs #162).

### Task 4: Placeholders on pages: 410, credits and composers without a link

**Files:**
- Modify: `catalogue/web/views.py` (`person`, JSON-LD in `recording`), `catalogue/web/queries/common.py` (`credits_by_mention`), `catalogue/web/queries/works.py` (lines with `left join person p on p.id = w.composer_person_id`: 104-105, 121-123, 152-160, 258 area), `catalogue/web/queries/persons.py` (`get_person` reads `kind`), `catalogue/web/model.py` (`PersonPage.kind: str = "person"`)
- Test: `tests/integration/catalogue/web/test_web_person_page.py`, `test_web_recording_page.py`, `test_web_work_page.py`

**Interfaces:**
- Produces:
  - `PersonPage.kind: str = "person"`.
  - `Credit.person_kind: str | None = None` (`catalogue/web/model.py`), filled by `credits_by_mention` from `p.kind`; for a placeholder credit `person_id`, `person_name` and `person_name_source` are None and `person_kind == "placeholder"`, so it renders like an unlinked credit.
  - `credit_entries` copies `person_kind` of the entry's first credit into the entry as `"kind"`.
  - Works queries: the composer join keeps all rows; `composer_person_id` becomes `case when p.kind = 'placeholder' then null else w.composer_person_id end`, and the composer text `coalesce(w.composer_text, p.name)` for placeholders, `coalesce(p.name, w.composer_text)` otherwise.

- [ ] **Step 1: Failing tests**
  - `test_placeholder_page_is_gone`: `GET /en/person/<placeholder id>` → 410.
  - `test_placeholder_credit_shows_text_without_link` (recording page): credit "Unbekannt" linked to a placeholder shows "Unbekannt" and no `href="/en/person/<id>"`; JSON-LD `byArtist` does not name it.
  - `test_placeholder_composer_has_no_link` (work page and work search): a work with `composer_person_id` = placeholder and `composer_text = 'unbekannter Urheber'` shows the text, no link to the person.
- [ ] **Step 2: Run** them → FAIL.
- [ ] **Step 3: Implement** — `views.person`: after `get_person`, `if page.kind == "placeholder": abort(410)`. Queries as in the Interfaces block. JSON-LD `byArtist`: leave out entries with `kind == "placeholder"`; unlinked credits stay as today (listed by name).
- [ ] **Step 4: Run** the three web test files → pass.
- [ ] **Step 5: Commit** — `Show placeholder credits and composers without a person page` (Refs #162).

### Task 5: Ensembles on pages, and the report

**Files:**
- Modify: `catalogue/web/templates/macros.html` (`kicker` words: `"ensemble": _("Ensemble")`), `person.html` (`kicker(page.kind if page.kind == "ensemble" else "person")`), `sources.html` (term `term-ensemble` after `term-person`), `search.html` (ensemble hits: `<span class="who">{{ _("Ensemble") }}</span>`), `catalogue/web/queries/search.py` (`PersonHit.kind`), `catalogue/web/model.py` (`PersonHit.kind: str = "person"`), `catalogue/web/views.py` (JSON-LD `@type`), `catalogue/web/templates/macros.html` `type_icon` (accept `ensemble`, same icon as person), translations (`messages.po`/`.mo` via the README command), `catalogue/person_kinds.py` (`write_report`, `main`), `README.md` (read-only checks line)
- Test: `test_web_person_page.py`, `test_web_search.py`, `test_web_recording_page.py`, `tests/unit/catalogue/web/test_web_translations.py` (runs as is), `tests/integration/catalogue/test_person_kinds_report.py`

**Interfaces:**
- Consumes: Tasks 1, 4 (`Credit.person_kind` and entry `"kind"` give the JSON-LD `@type`: `MusicGroup` for `ensemble`, else `Person`).
- Produces: `write_report(conn, out: Path, sample: int = 50, min_roles: int = 15, seed: int = 64) -> dict[str, int]`; CLI `python -m catalogue.person_kinds report OUT_DIR`. Files `ensembles.csv`, `kept_persons.csv`, `placeholders.csv`, `sample.csv`, `top.csv` with columns `id, name, ids, credits, ensemble_share, reason`.

- [ ] **Step 1: Failing tests**
  - `test_ensemble_page_kicker_says_ensemble` (EN "Ensemble", link `#term-ensemble`; DE "Ensemble").
  - `test_glossary_explains_ensemble` (sources page has `id="term-ensemble"` and the spec's text).
  - `test_ensemble_search_hit_is_marked`.
  - `test_recording_json_ld_types_ensembles_as_music_group`.
  - `test_report_files` (ensemble by name, ensemble by roles, kept person with life dates, placeholder; asserts rows per file, `reason` values, person table unchanged).
- [ ] **Step 2: Run** them → FAIL.
- [ ] **Step 3: Implement** templates, model, JSON-LD, report (report reads persons and `ROLE_COUNTS_SQL`, applies `decide_kind`, writes the CSVs; `sample.csv` takes `min(15, roles-only count)` rows with reason `roles` first, then fills to 50 from the rest, `random.Random(64)`).
- [ ] **Step 4: Update translations** with the README command, add German strings (Ensemble → "Ensemble"; glossary text → "Ein Orchester, Chor, eine Band oder eine andere Gruppe, die die Quellen auf einem Tonträger nennen.").
- [ ] **Step 5: Run** `docker compose -p eerc-dup62 run --rm test pytest tests/unit/catalogue/web tests/integration/catalogue/web tests/integration/catalogue/test_person_kinds_report.py -q` → pass.
- [ ] **Step 6: Commit** — `Label ensembles on the website and report person kinds`.

### Task 6: Report on the local database and hand-over

- [ ] **Step 1:** `pg_stat_activity` on `catalogue` shows no other active query.
- [ ] **Step 2:** The migration is not applied to the local database by the report: run the report on live as is — it reads only `person`, `mention_person` and the file, not `person.kind`. Run `MSYS_NO_PATHCONV=1 docker compose exec -T catalogue python -m catalogue.person_kinds report /tmp/issue-64`, then `MSYS_NO_PATHCONV=1 docker compose cp catalogue:/tmp/issue-64 D:/catalogue-data/reference/issue-64`. Expected: about 20,773 ensembles, 18 kept persons (spec numbers; explain differences over 5 %).
- [ ] **Step 3:** Full suite `docker compose -p eerc-dup62 run --rm test` → all pass.
- [ ] **Step 4:** Push, open PR (`Refs #64`, `Refs #162`; not closing: the sample check and build numbers are open), comment on #64 with the counts and the sample path.
