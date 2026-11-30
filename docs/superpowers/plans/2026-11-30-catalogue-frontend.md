# EERC Frontend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the first public version of the EERC catalogue website (search, recording page, person page, source entry page, legal pages, German and English) on the delivered catalogue database.

**Architecture:** An own Flask app in `catalogue/web/` with its own compose service, server-rendered Jinja templates and a little JavaScript as enhancement. All SQL lives in a small query layer (`catalogue/web/queries/`) that returns frozen dataclasses and applies the public filter (publishable source, record not withdrawn) in every query. Pure modules (role categories, citation, search input, language choice) carry the rules that tests pin without a database.

**Tech Stack:** Python 3.12, Flask 3.1, Jinja2, Flask-Babel 4.0.0 (new dependency), psycopg 3 (no ORM), PostgreSQL 17 (`pg_trgm`, `unaccent`), pytest, Playwright (Chromium), Docker Compose.

**Spec:** `docs/superpowers/specs/2026-11-29-catalogue-frontend-design.md`, **section 9 (reconciliation with the delivered schema) overrides sections 5 and 6 where they differ.** Schema: `catalogue/db/migrations/001–003`. Data: `docs/catalogue-import-report.md`. Section numbers (§) below refer to the frontend spec.

## Global Constraints

- Work in the worktree `C:\Users\Ralph\Projekte\mein-projekt-catalogue-frontend` on branch `feature/catalogue-frontend`. A parallel session works on `feature/catalogue`. Merge it in with `git merge feature/catalogue` (local branch) at the start of Task 1, Task 8 and Task 10; on conflicts stop and report, do not resolve silently. Never push with `--force`.
- **No schema changes on this branch**: no new files in `catalogue/db/migrations/`, no edits to `catalogue/importers/`, `catalogue/linking.py`, `catalogue/persons.py`, `catalogue/matrix.py` or the committed fixtures in `tests/fixtures/catalogue/`. Needed indexes go into the report of Task 11.
- The favourites app (`app.py`, `database.py`, `static/`) stays untouched.
- Comments in `catalogue/` are normal professional comments, not teaching style. Code, comments, commits, docs in English.
- Configuration only from the environment: `CATALOGUE_DATABASE_URL`, `APP_ENV`, `PLATFORM_NAME`, `IMPRINT_NAME`, `IMPRINT_ADDRESS`, `IMPRINT_EMAIL`, `HOST`, `PORT` (catalogue default `5001`). Local DB: `postgresql://favorites_user:dev-password@localhost:5432/catalogue`; tests: `catalogue_test` (already set in the `test` compose service).
- Every public query filters `source.publishable` and `source_record.withdrawn_at is null`. A statement is linked only if `mention.recording_id is not null` (rejected mentions have null and are never shown as linked).
- No third-party requests from pages: fonts self-hosted, no CDN, no analytics, audio only linked. Response header `Content-Security-Policy: default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; frame-ancestors 'none'`.
- Candidate links are always labelled: en `unconfirmed link` / de `Zuordnung ungeprüft`; confirmed: en `confirmed link` / de `Zuordnung bestätigt`. Counts state their basis (coverage note, Task 7).
- UI source strings are English in `_()`/`{% trans %}`; German comes from `catalogue/web/translations/de/LC_MESSAGES/messages.po` (+ compiled `.mo`, committed). Titles and names as on the disc are never translated. The translation test from Task 2 must stay green in every later task: after adding strings run `pybabel extract`/`update`, translate, `pybabel compile`.
- Test file basenames must be unique across `tests/` (no `__init__.py` files): prefix new files `test_web_…`. Unit tests in `tests/unit/catalogue/web/`, DB tests in `tests/integration/catalogue/web/`, browser tests in `tests/e2e/catalogue/`.
- Numbers and dates the app computes (counts, import dates) are formatted per language with Flask-Babel's `format_decimal`/`format_date`; dates as written by a source are shown verbatim.
- Tests: `docker compose run --rm test pytest <path> -v`; all tests: `docker compose run --rm test`. Commit after each task.

## Review Focus

1. **Search input with SQL wildcard or junk characters** (`%`, `_`, `\`, only punctuation, 1–2 characters, 5,000 characters): no error, no "match everything", input cut to 200 characters. → Task 8, `test_wildcards_match_literally` and `test_parse_query_limits_length`.
2. **A cited ID that was merged twice or whose target has no public statements** (redirect chain A→B→C, or a cycle by bad data): one 301 to the final ID, at most 10 hops, then 404 instead of looping. → Task 4, `test_redirect_chain_resolves_to_last` and `test_redirect_cycle_gives_none`.
3. **Data from an unpublishable source or a withdrawn record reaching any page** (recording, person, entry, search, counts). → Task 4 `test_unpublished_and_withdrawn_statements_hidden`, Task 7 `test_person_page_hides_unpublished`, Task 8 `test_search_hides_unpublished`.
4. **Page parameter out of range** (`?page=0`, `-3`, `abc`, beyond the last page) on person and search lists: treated as page 1 resp. an empty page with a link back, HTTP 200, never 500. → Task 7, `test_bad_page_parameter`.
5. **Titles or names containing markup** (`</script><script>alert(1)</script>`, `"`, `&`): escaped in HTML and in the JSON-LD block. → Task 5, `test_markup_in_title_is_escaped`.

---

## File Structure

| File | Responsibility |
|---|---|
| `catalogue/web/__init__.py` | `create_app(config=None)`: config from env, Babel, DB connection per request, blueprints, security headers |
| `catalogue/web/__main__.py` | dev server `python -m catalogue.web` |
| `catalogue/web/language.py` | `SUPPORTED`, `choose_language()` (pure) |
| `catalogue/web/roles.py` | raw role text → role category (pure) |
| `catalogue/web/citation.py` | citation suggestion text (pure) |
| `catalogue/web/search_input.py` | `parse_query()`: number detection, label prefix, candidate matrix keys (pure) |
| `catalogue/web/model.py` | frozen dataclasses returned by the query layer |
| `catalogue/web/queries/common.py` | public filter fragment, `like_pattern()`, `Page` helpers, redirect resolution |
| `catalogue/web/queries/recordings.py` | recording page, matrix lookup |
| `catalogue/web/queries/entries.py` | source entry page |
| `catalogue/web/queries/persons.py` | person page with paginated rows |
| `catalogue/web/queries/search.py` | search |
| `catalogue/web/queries/sources.py` | sources with licence and last import, start page counts |
| `catalogue/web/views.py` | blueprint: language-prefixed pages, neutral redirects, matrix shortcut, language switch |
| `catalogue/web/templates/` | `base.html`, `macros.html`, `start.html`, `search.html`, `recording.html`, `entry.html`, `person.html`, `sources.html`, `legal/{imprint,privacy,accessibility}.html`, `error.html` |
| `catalogue/web/static/` | `css/catalogue.css`, `js/enhance.js`, `fonts/` (woff2 + `OFL-*.txt`) |
| `catalogue/web/babel.cfg`, `catalogue/web/translations/de/LC_MESSAGES/messages.{po,mo}` | translations |
| `catalogue/web/perfcheck.py` | timing of the query layer on the full data |
| `tests/catalogue_web_data.py` | test data: fixture import and synthetic statements |
| `compose.yaml`, `requirements.txt`, `README.md` | service `catalogue`, Flask-Babel, docs |

---

### Task 1: App skeleton, configuration, languages, compose service

**Files:**
- Create: `catalogue/web/__init__.py`, `catalogue/web/__main__.py`, `catalogue/web/language.py`, `catalogue/web/views.py`, `catalogue/web/templates/base.html` (minimal), `catalogue/web/templates/start.html` (placeholder heading), `catalogue/web/templates/error.html`
- Modify: `compose.yaml` (service `catalogue`), `requirements.txt` (`flask-babel==4.0.0` with a one-line comment)
- Test: `tests/unit/catalogue/web/test_web_language.py`, `tests/unit/catalogue/web/test_web_app.py`

**Interfaces:**
- Produces: `create_app(config: dict | None = None) -> Flask`. Config keys: `DATABASE_URL` (from `CATALOGUE_DATABASE_URL`), `APP_ENV`, `PLATFORM_NAME` (development default `"EERC"`), `IMPRINT_NAME`, `IMPRINT_ADDRESS`, `IMPRINT_EMAIL`. `config` overrides env (tests).
- Produces: `catalogue.web.get_db() -> psycopg.Connection` — one connection per request in `flask.g`, opened lazily with `catalogue.db.connect(app.config["DATABASE_URL"])`, `read_only = True`, closed in `teardown_appcontext`.
- Produces: `language.SUPPORTED = ("de", "en")`, `language.DEFAULT = "de"`, `choose_language(cookie: str | None, accept_language: str | None) -> str`.
- Produces: blueprint `views.bp`; every language-prefixed route has `<lang>` as first path segment, validated against `SUPPORTED` (else 404) and stored in `g.lang`; Babel's `locale_selector` returns `g.lang` (fallback `DEFAULT`). Endpoint names used by later tasks: `views.start`, `views.recording`, `views.entry`, `views.person`, `views.search`, `views.sources`, `views.imprint`, `views.privacy`, `views.accessibility`, `views.set_language`, and the neutral redirects `views.recording_neutral`, `views.person_neutral`, `views.entry_neutral` (added with their pages in Tasks 5–7).
- Produces: template global `alternate_urls()` → `{lang: url}` of the current page in both languages (for `hreflang` and the switch).

- [ ] **Step 1: Merge** `git merge feature/catalogue`.
- [ ] **Step 2: Write failing tests**

```python
# test_web_language.py
@pytest.mark.parametrize("cookie,header,expected", [
    ("en", "de-DE,de;q=0.9", "en"),
    (None, "en-GB,en;q=0.9", "en"),
    (None, "fr-FR,fr;q=0.9", "de"),
    (None, None, "de"),
    ("xx", "en", "en"),
])
def test_choose_language(cookie, header, expected):
    assert choose_language(cookie, header) == expected

# test_web_app.py  (no database: these routes must not open a connection)
def test_root_redirects_to_language(client):   # client = create_app({"DATABASE_URL": "postgresql://x/none_test"}).test_client()
    r = client.get("/", headers={"Accept-Language": "en"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/en/")
def test_unknown_language_is_404(client): assert client.get("/fr/").status_code == 404
def test_language_switch_sets_cookie(client):
    r = client.get("/language/en?next=/de/")
    assert r.status_code == 302 and "lang=en" in r.headers["Set-Cookie"] and "SameSite=Lax" in r.headers["Set-Cookie"]
def test_switch_rejects_foreign_next(client):
    assert client.get("/language/en?next=https://evil.example/").headers["Location"].endswith("/en/")
def test_security_headers(client):
    h = client.get("/en/").headers
    assert "default-src 'self'" in h["Content-Security-Policy"] and h["X-Content-Type-Options"] == "nosniff"
def test_production_requires_identity(monkeypatch):
    with pytest.raises(RuntimeError, match="PLATFORM_NAME.*IMPRINT_NAME"):
        create_app({"APP_ENV": "production", "DATABASE_URL": "postgresql://x/y"})
```

- [ ] **Step 3: Run** `docker compose run --rm test pytest tests/unit/catalogue/web -v` → FAIL (module missing).
- [ ] **Step 4: Implement.** `choose_language` uses `werkzeug.datastructures.LanguageAccept` / `parse_accept_header` with `best_match(SUPPORTED)`; a cookie counts only if in `SUPPORTED`. Neutral `/` redirects (302) via `choose_language(request.cookies.get("lang"), request.headers.get("Accept-Language"))`. `/language/<lang>` sets cookie `lang` (1 year, `SameSite=Lax`, `HttpOnly`), redirects to `next` only if it starts with `/` and not `//`, else to `/<lang>/`. Production guard lists every missing variable of `PLATFORM_NAME, IMPRINT_NAME, IMPRINT_ADDRESS, IMPRINT_EMAIL` in one message. `__main__` runs `app.run(host=env HOST or "127.0.0.1", port=int(env PORT or 5001), debug=APP_ENV == "development")`.
- [ ] **Step 5: Compose service** `catalogue`: build target `runtime`, env `APP_ENV=development`, `HOST=0.0.0.0`, `PORT=5001`, `CATALOGUE_DATABASE_URL=postgresql://favorites_user:dev-password@db:5432/catalogue`, command `["python", "-m", "catalogue.web"]`, ports `127.0.0.1:5001:5001`, volume `.:/app`, `depends_on: db: condition: service_healthy`. Short comment above it.
- [ ] **Step 6: Run** the unit tests → PASS; `docker compose up -d --build catalogue` and `curl -sI http://localhost:5001/` → `302`, `Location: /de/`.
- [ ] **Step 7: Commit** `Add catalogue web app skeleton with language routing`.

### Task 2: Design system, layout, fonts, translation pipeline

**Files:**
- Create: `catalogue/web/static/css/catalogue.css`, `catalogue/web/static/js/enhance.js` (empty module with a comment for now), `catalogue/web/static/fonts/*`, `catalogue/web/templates/macros.html`, `catalogue/web/babel.cfg`, `catalogue/web/translations/de/LC_MESSAGES/messages.po`, `.mo`
- Modify: `catalogue/web/templates/base.html`, `start.html`
- Test: `tests/unit/catalogue/web/test_web_translations.py`, `tests/unit/catalogue/web/test_web_layout.py`

**Interfaces:**
- Produces macros in `macros.html` (all later templates use them):
  - `matrix_chip(matrix_raw, label=None, size="normal"|"large")` → `<span class="mx">` with `lang="zxx"`, font IBM Plex Mono, text "Mx. {matrix}" (+ " · {label}").
  - `status_pill(status)` → for `"confirmed"`/`"candidate"` the pinned labels (Global Constraints), class `pill pill--confirmed|pill--candidate`; renders nothing for `None`.
  - `listen_link(url, access_note=None)` → emphasised `<a class="listen" rel="noopener">` "Listen"; with `access_note` plain link plus the note.
  - `catalogue_link(url)` → plain "Catalogue" link.
  - `source_note(text)` → explanatory note under a card.
  - `pager(page)` → previous/next links keeping the query string; for `model.Page` (Task 4).
  - `row_list(rows, show="performer"|"title")` → the list/table layout of §5.3 (columns: year, title as on the disc, performer(s), Mx., cat. no., label, listen, status); on screens `< 40rem` each row becomes a block (matrix and year, then title and performer, then label, cat. no., listen) via CSS only.
- `base.html`: skip link, header with platform name and the search form (`GET /<lang>/search`, `name="q"`, always visible), language switch with `hreflang` alternates, `<main id="main">`, footer with links to sources/licence, imprint, privacy, accessibility. Blocks: `title`, `head_extra`, `content`.

- [ ] **Step 1: Fonts.** Download woff2 files from the official repositories (no Google Fonts): Archivo (Omnibus-Type/Archivo, weights 600/700), Source Serif 4 (adobe-fonts/source-serif, 400/400 italic/600), IBM Plex Mono (IBM/plex, 400/500). Commit with their `OFL.txt` as `OFL-Archivo.txt`, `OFL-SourceSerif4.txt`, `OFL-IBMPlexMono.txt`. Latin + Latin-1 + Latin Extended-A subsets suffice; keep the total under 600 KB.
- [ ] **Step 2: CSS.** Port the colour variables (light and dark via `prefers-color-scheme`), matrix chip, status pills, sources table, fact-with-source, listen/catalogue link styles and card notes from `docs/catalogue-preview.html`; replace its Google Fonts link with `@font-face` rules (`font-display: swap`). Mobile first; touch targets `min-height: 44px`; visible focus outline; contrast AA in both themes.
- [ ] **Step 3: Write failing tests**

```python
# test_web_translations.py
def test_every_ui_string_has_german_translation():
    # extract with babel.messages.extract.extract_from_dir("catalogue/web", method_map from babel.cfg)
    # read de messages.po with babel.messages.pofile.read_po
    missing = [m for m in extracted_ids if not po[m] or not po[m].string or po[m].fuzzy]
    assert missing == []
def test_compiled_catalogue_matches_po():
    # read_mo(messages.mo) has exactly the same {id: string} as read_po(messages.po) without fuzzy entries

# test_web_layout.py
def test_page_has_no_third_party_resources(client):
    html = client.get("/en/").get_data(as_text=True)
    assert "googleapis" not in html and "gstatic" not in html
    assert re.findall(r'(?:src|href)="(https?://[^"]+)"', html) == []
def test_skip_link_and_search_field(client):
    html = client.get("/de/").get_data(as_text=True)
    assert 'href="#main"' in html and 'name="q"' in html and 'lang="de"' in html
def test_hreflang_alternates(client):
    html = client.get("/de/").get_data(as_text=True)
    assert 'hreflang="en" href="/en/"' in html and 'hreflang="de" href="/de/"' in html
```

- [ ] **Step 4: Run** → FAIL.
- [ ] **Step 5: Implement** templates, macros, `babel.cfg` (`[python: **.py]`, `[jinja2: **/templates/**.html]`), then `pybabel extract -F catalogue/web/babel.cfg -o %TEMP%/messages.pot catalogue/web`, `pybabel init -i … -d catalogue/web/translations -l de` (later tasks: `update`), translate, `pybabel compile -d catalogue/web/translations`. Initial pinned German strings: "Search" → "Suche", "Listen" → "Anhören", "Catalogue" → "Katalog", "Skip to content" → "Zum Inhalt springen", "Sources and licence" → "Quellen und Lizenz", "Imprint" → "Impressum", "Privacy" → "Datenschutz", "Accessibility" → "Barrierefreiheit", plus the two status labels.
- [ ] **Step 6: Run** → PASS. Check `http://localhost:5001/de/` by eye at 375 px and 1280 px width, light and dark.
- [ ] **Step 7: Commit** `Add catalogue layout, design system and translations`.

### Task 3: Role categories and citation (pure)

**Files:**
- Create: `catalogue/web/roles.py`, `catalogue/web/citation.py`
- Test: `tests/unit/catalogue/web/test_web_roles.py`, `tests/unit/catalogue/web/test_web_citation.py`

**Interfaces:**
- Produces: `roles.CATEGORIES = ("vocal", "instrumental", "conductor", "ensemble", "accompanist", "performer", "composer", "lyricist", "arranger", "other")`, `roles.PERFORMING = {"vocal", "instrumental", "conductor", "ensemble", "accompanist", "performer"}`, `role_category(raw: str | None) -> str`, `category_label(category: str) -> str` (translated via `lazy_gettext`).
- Produces: `citation.composer_short(name: str) -> str`; `citation.format_citation(lang: str, *, performer: str | None, title: str | None, composer: str | None, label: str | None, catalog_no: str | None, matrix: str | None, platform: str, url: str, accessed: date) -> str`.

Rules for `role_category` (input stripped of `[…]` parts, casefolded; first match wins, in this order):
1. `None`/empty → `performer` (Discogs main artists, DNB free text).
2. Three digits (BnF UNIMARC relator): `721` vocal, `545` instrumental, `590` performer, `250` and `195` conductor, `230` composer, `070`, `480`, `520` lyricist, `030` arranger, anything else (incl. `570`) other.
3. Contains `dirigent` or `conductor` → conductor.
4. Contains `interpret` (SLUB): with a voice word (`sopran`, `alt`, `tenor`, `bariton`, `bass`, `gesang`, `mezzosopran`) → vocal; with any other text after the comma → instrumental; alone → performer.
5. `vocal` or `voice` → vocal; `accompanied by` → accompanist; `orchestra`, `band`, `ensemble`, `choir`, `chorus`, `chor` → ensemble.
6. `komponist`, `composed by`, `music by`, `written-by`, `written by`, `songwriter` → composer; `librettist`, `texter`, `autor`, `lyrics by`, `words by`, `libretto by` → lyricist; `arranged by`, `orchestrated by`, `bearbeiter` → arranger.
7. `instrumentalist` or an instrument word (`piano`, `klavier`, `violin`, `violine`, `cello`, `viola`, `trumpet`, `trombone`, `saxophone`, `sax`, `clarinet`, `flute`, `oboe`, `horn`, `tuba`, `guitar`, `banjo`, `bass`, `drums`, `percussion`, `organ`, `orgel`, `accordion`, `harp`, `vibraphone`, `xylophone`) → instrumental.
8. Otherwise → other.

- [ ] **Step 1: Write failing tests**

```python
@pytest.mark.parametrize("raw,expected", [
    (None, "performer"), ("", "performer"),
    ("721", "vocal"), ("545", "instrumental"), ("250", "conductor"), ("230", "composer"), ("570", "other"),
    ("Interpret, Tenor", "vocal"), ("Interpretin, Sopran", "vocal"), ("Interpret, Bass", "vocal"),
    ("Interpret, Klavier", "instrumental"), ("Interpret, Dirigent", "conductor"), ("Ensemble", "ensemble"),
    ("Komponist", "composer"), ("KomponistIn", "composer"), ("Librettist", "lyricist"), ("Texter", "lyricist"),
    ("Vocals", "vocal"), ("Tenor Vocals", "vocal"), ("Orchestra", "ensemble"), ("Conductor", "conductor"),
    ("Written-By", "composer"), ("Lyrics By", "lyricist"), ("Arranged By", "arranger"),
    ("Accompanied By", "accompanist"), ("Trumpet [Uncredited]", "instrumental"), ("Bass", "instrumental"),
    ("Producer", "other"),
])
def test_role_category(raw, expected): assert role_category(raw) == expected

def test_citation_german():
    assert format_citation("de", performer="Caruso, Enrico", title="Mattinata", composer="Leoncavallo",
        label="G&T", catalog_no="52034", matrix="2181h", platform="EERC",
        url="https://example.org/recording/12", accessed=date(2026, 11, 29)) == (
        "Caruso, Enrico, Mattinata (Leoncavallo), G&T 52034, Mx. Nr. 2181h. "
        "In: EERC, https://example.org/recording/12 (abgerufen am 29.11.2026).")
def test_citation_english():
    # same input with "en"
    ... == ("Caruso, Enrico, Mattinata (Leoncavallo), G&T 52034, Mx. no. 2181h. "
            "In: EERC, https://example.org/recording/12 (accessed 29 November 2026).")
def test_citation_drops_missing_parts():
    assert format_citation("en", performer=None, title="Vier Worte", composer=None, label=None,
        catalog_no=None, matrix="Be 7123", platform="EERC", url="https://e.org/recording/3",
        accessed=date(2026, 1, 2)) == "Vier Worte, Mx. no. Be 7123. In: EERC, https://e.org/recording/3 (accessed 2 January 2026)."
def test_composer_short():
    assert composer_short("Leoncavallo, Ruggero") == "Leoncavallo"
    assert composer_short("Ralph Erwin") == "Ralph Erwin"
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** (English month names fixed in code, not via locale, so output does not depend on the server locale). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Add role categories and citation format for the catalogue`.

### Task 4: Test data helpers and the recording query

**Files:**
- Create: `catalogue/web/model.py`, `catalogue/web/queries/__init__.py`, `catalogue/web/queries/common.py`, `catalogue/web/queries/recordings.py`, `tests/catalogue_web_data.py`, `tests/integration/catalogue/web/conftest.py`
- Test: `tests/integration/catalogue/web/test_web_recording_query.py`

**Interfaces:**
- Consumes: `catalogue_db` fixture (`tests/integration/catalogue/conftest.py`, applies to subfolders), `run_import`, `create_persons_from_hints`, `resolve_credits`, `roles.role_category`.
- Produces in `model.py` (all `@dataclass(frozen=True)`):
  - `Credit(name: str, role_raw: str | None, category: str, person_id: int | None, person_name: str | None)`
  - `CopyInfo(institution: str, rism_siglum: str | None, shelfmark: str | None, digitised: bool, listen_url: str | None, access_note: str | None)`
  - `Statement(mention_id: int, source_code: str, source_name: str, source_kind: str, external_id: str, label: str | None, matrix_raw: str, matrix_variants: tuple[str, ...], side: str | None, catalog_no: str | None, take: int | None, title: str | None, date_text: str | None, year_from: int | None, year_to: int | None, catalog_url: str | None, recording_id: int | None, link_status: str | None, link_method: str | None, credits: tuple[Credit, ...], copies: tuple[CopyInfo, ...])`
  - `RecordingRef(id: int, matrix_raw: str, label: str | None, title: str | None)`
  - `RecordingPage(id: int, matrix_key: str, statements: tuple[Statement, ...], see_also: tuple[int, ...], couplings: tuple[RecordingRef, ...])` with properties `anchor -> Statement | None` (= `statements[0]`), `status -> "confirmed" | "candidate" | None` (confirmed if any statement confirmed), `year_from -> int | None` (min over statements), `spellings -> tuple[str, ...]` (distinct `matrix_raw` other than the anchor's), `preserved -> tuple[Statement, ...]` (holding sources), `documented -> tuple[Statement, ...]` (discography sources).
  - `Page(items: tuple, page: int, per_page: int, total: int)` with `has_next`, `has_previous`, `last_page`.
- Produces in `queries/common.py`: `PUBLIC_SQL = "s.publishable and r.withdrawn_at is null"` (aliases: `m` mention, `r` source_record, `s` source), `like_pattern(text: str) -> str` (escapes `\`, `%`, `_`, wraps in `%…%`), `resolve_id(conn, table: str, id: int) -> int | None` (`table` in `"recording_redirect"`, `"person_redirect"`; follows `old_id → new_id` up to 10 hops; `None` on a cycle or more hops), `page_number(value: str | None) -> int` (int ≥ 1, else 1).
- Produces in `queries/recordings.py`: `get_recording(conn, recording_id: int) -> RecordingPage | None` (`None` only if no `recording` row; redirects are resolved by the view), `load_statements(conn, where_sql: str, params: tuple) -> list[Statement]` (shared with Task 6: loads public mentions with credits and copies in three queries, ordered by anchor rule), `recording_by_matrix(conn, label: str, matrix: str) -> int | None`.
- Anchor order (SQL `order by`): `link_method = 'manual'` first, then `s.kind = 'holding'`, then `r.id`, then `m.id`.
- Couplings: recordings linked from other public mentions of the same `source_record` as any statement, excluding this recording; distinct, ordered by id.
- Produces in `tests/catalogue_web_data.py`:
  - `load_fixtures(conn) -> None`: `run_import(..., complete=False)` for `slub`, `dnb`, `bnf`, `discogs` from `FIXTURES`, then `create_persons_from_hints`, `resolve_credits`.
  - `add_person(conn, name: str, **ids) -> int`
  - `add_statement(conn, *, source: str = "dnb", external_id: str, matrix_raw: str = "Be 7123", recording_key: str | None = "lindstrom|BE|7123|", title: str | None = "Vier Worte", label: str | None = "Odeon", catalog_no: str | None = None, date_text: str | None = None, year_from: int | None = None, year_to: int | None = None, link_status: str | None = "confirmed", link_method: str | None = "matrix_exact+title", credits: tuple[tuple[str, str | None, int | None], ...] = (), copy: dict | None = None, withdrawn: bool = False) -> tuple[int | None, int]` → `(recording_id, mention_id)`; reuses the `source_record` if `(source, external_id)` exists and the `recording` if the key exists; commits.
  - `closed_source(conn) -> str`: inserts (if missing) source `code='closed'`, `publishable=false`, `kind='holding'`, licence `'unknown'`; returns `'closed'`. (The `source` table survives truncation; the helper is idempotent.)

- [ ] **Step 1: Write failing tests**

```python
def test_fixture_recording_joins_slub_and_dnb(catalogue_db):
    load_fixtures(catalogue_db)
    rid = recording_of_dnb(catalogue_db, "380749696")          # local helper: recording_id of that DNB mention
    page = get_recording(catalogue_db, rid)
    assert {s.source_code for s in page.statements} >= {"slub", "dnb"}
    assert page.anchor.source_kind == "holding"
    slub = next(s for s in page.statements if s.source_code == "slub")
    assert slub.copies[0].rism_siglum == "D-Dl"
    assert slub.copies[0].listen_url.startswith("https://www.deutsche-digitale-bibliothek.de/item/")
    tauber = [c for s in page.statements for c in s.credits if c.person_name == "Tauber, Richard"]
    assert tauber and tauber[0].category == "vocal"

def test_anchor_prefers_manual_then_holding(catalogue_db):
    add_statement(catalogue_db, source="discogs", external_id="1", link_status="candidate")
    rid, _ = add_statement(catalogue_db, source="dnb", external_id="2")
    assert get_recording(catalogue_db, rid).anchor.source_code == "dnb"

def test_unpublished_and_withdrawn_statements_hidden(catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a")
    add_statement(catalogue_db, source=closed_source(catalogue_db), external_id="b")
    add_statement(catalogue_db, external_id="c", withdrawn=True)
    assert [s.external_id for s in get_recording(catalogue_db, rid).statements] == ["a"]

def test_orphan_recording_has_no_statements(catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="w", withdrawn=True)
    page = get_recording(catalogue_db, rid)
    assert page is not None and page.statements == () and page.status is None

def test_split_gives_see_also(catalogue_db): ...   # insert recording_split(from, to) → page.see_also == (to,)
def test_coupling_from_same_record(catalogue_db):
    a, _ = add_statement(catalogue_db, external_id="x", matrix_raw="Be 1", recording_key="lindstrom|BE|1|")
    b, _ = add_statement(catalogue_db, external_id="x", matrix_raw="Be 2", recording_key="lindstrom|BE|2|")
    assert [c.id for c in get_recording(catalogue_db, a).couplings] == [b]
def test_redirect_chain_resolves_to_last(catalogue_db): ...   # rows 1→2, 2→3 (3 exists) → resolve_id(...,1) == 3
def test_redirect_cycle_gives_none(catalogue_db): ...         # rows 1→2, 2→1 → None
def test_recording_by_matrix(catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="m", recording_key=normalize_matrix("Odeon", "xxB 8238").key)
    assert recording_by_matrix(catalogue_db, "Odeon", "xxB 8238") == rid
    assert recording_by_matrix(catalogue_db, "Odeon", "xxB 9999") is None
def test_like_pattern_escapes():
    assert like_pattern("50%_\\") == "%50\\%\\_\\\\%"
```

(`recording_redirect.new_id` references `recording`, so cycle tests insert both recordings first; use `set session_replication_role = replica` only if the FK blocks a deliberately broken row.)

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/catalogue/web -v` → FAIL.
- [ ] **Step 3: Implement** the model, common helpers, `load_statements`, `get_recording`, `recording_by_matrix` (`normalize_matrix(label, matrix).key` exact lookup, then `resolve_id`), and the test data helpers. Credits are loaded for all mention ids of the page in one query (`mention_person` left join `person`, ordered by `position`), copies in one query; `category` via `role_category`.
- [ ] **Step 4: Run** → PASS. **Step 5: Commit** `Add catalogue query layer for recordings`.

### Task 5: Recording detail page

**Files:**
- Create: `catalogue/web/templates/recording.html`
- Modify: `catalogue/web/views.py`, `catalogue/web/static/js/enhance.js`, `messages.po/.mo`
- Test: `tests/integration/catalogue/web/test_web_recording_page.py`

**Interfaces:**
- Consumes: `get_recording`, `resolve_id`, `format_citation`, `composer_short`, macros.
- Routes: `/<lang>/recording/<int:id>` (`views.recording`); neutral `/recording/<int:id>` → 302 to the chosen language; merged ID → **301** to `/<lang>/recording/<final id>`; unknown ID → 404 (`error.html`).
- Citation inputs: performer = first credit with a category in `PERFORMING` of the anchor (person name if resolved, else name as credited); composer = `composer_short` of the anchor's first `composer` credit; title, label, catalogue no., matrix = anchor's; url = neutral form `url_for("views.recording_neutral", id=…, _external=True)`; accessed = today.

Page content (§5.3 recording detail, as reduced by §9): header with `matrix_chip(anchor.matrix_raw, anchor.label, "large")`, take, label, catalogue number(s), title as on the disc, status pill, other spellings; "Performers" (credits of all statements in `PERFORMING`, de-duplicated by person id or credited name, each with its source code); "Composer / text" credits; dates per source as written; couplings ("Other side"); "Preserved in" (copies: institution, siglum, shelfmark, listen link) or the note "known, no copy in a public collection found" / "bekannt, kein Exemplar in einer öffentlichen Sammlung gefunden"; sources table (source · label · matrix as recorded + variants · contributes · catalogue link · status pill), where "contributes" lists which of title, catalogue no., date, performers, copy the statement has; authority IDs of resolved persons as links (GND `https://d-nb.info/gnd/…`, Wikidata `https://www.wikidata.org/wiki/…`, VIAF `https://viaf.org/viaf/…`, MusicBrainz `https://musicbrainz.org/artist/…`, Discogs `https://www.discogs.com/artist/…`, ISNI `https://isni.org/isni/…`); citation box with copy button; "see also" for splits; technical detail `matrix_key` small at the end; orphan → notice "This recording currently has no published source statements." (200). JSON-LD `MusicRecording` (`name`, `byArtist` as `Person` list, `identifier` = matrix, `url` = neutral URL) rendered with `|tojson` inside `<script type="application/ld+json">`.

`enhance.js`: clicking `[data-copy-target]` copies the target's text via `navigator.clipboard.writeText` and announces "Copied" in an `aria-live="polite"` region; without JS the citation stays selectable text.

- [ ] **Step 1: Write failing tests** (client = `create_app({"DATABASE_URL": catalogue test URL}).test_client()`, fixture in `tests/integration/catalogue/web/conftest.py`)

```python
def test_recording_page_shows_sources_and_copy(web, catalogue_db):
    load_fixtures(catalogue_db); rid = recording_of_dnb(catalogue_db, "380749696")
    html = web.get(f"/de/recording/{rid}").get_data(as_text=True)
    assert "Tauber, Richard" in html and "D-Dl" in html and "Zuordnung" in html
    assert 'class="listen"' in html and '"@type": "MusicRecording"' in html
def test_candidate_is_labelled(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="c", link_status="candidate", link_method="matrix_uncertain")
    assert "unconfirmed link" in web.get(f"/en/recording/{rid}").get_data(as_text=True)
def test_merged_id_redirects_permanently(web, catalogue_db):   # redirect row old→rid
    r = web.get(f"/en/recording/{old}"); assert r.status_code == 301 and r.headers["Location"].endswith(f"/en/recording/{rid}")
def test_neutral_url_redirects_by_language(web, catalogue_db):
    assert web.get(f"/recording/{rid}", headers={"Accept-Language": "en"}).headers["Location"].endswith(f"/en/recording/{rid}")
def test_unknown_recording_404(web, catalogue_db): assert web.get("/en/recording/999999").status_code == 404
def test_orphan_recording_200_with_notice(web, catalogue_db): ...
def test_citation_uses_neutral_url(web, catalogue_db):
    assert f"http://localhost/recording/{rid} (accessed " in web.get(f"/en/recording/{rid}").get_data(as_text=True)
def test_markup_in_title_is_escaped(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="x", title='</script><script>alert(1)</script> & "q"')
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert "<script>alert(1)" not in html and "</script><script>" not in html
def test_no_copy_note_for_discogs_only(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="discogs", external_id="d", link_status="candidate")
    assert "no copy in a public collection found" in web.get(f"/en/recording/{rid}").get_data(as_text=True)
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** view, template, JS; extract/translate/compile. **Step 4: Run** → PASS; view a fixture recording at 375 px.
- [ ] **Step 5: Commit** `Add catalogue recording page`.

### Task 6: Source entry page

**Files:**
- Create: `catalogue/web/queries/entries.py`, `catalogue/web/templates/entry.html`
- Modify: `views.py`, `messages.po/.mo`
- Test: `tests/integration/catalogue/web/test_web_entry_page.py`

**Interfaces:**
- Consumes: `load_statements` (Task 4).
- Produces: `model.EntryPage(source_code: str, source_name: str, source_kind: str, external_id: str, catalog_url: str | None, withdrawn: bool, statements: tuple[Statement, ...])`; `get_entry(conn, source_code: str, external_id: str) -> EntryPage | None` (`None` if the source is unknown or not publishable, or the record does not exist; `withdrawn=True` with empty statements for a withdrawn record).
- Routes: `/<lang>/entry/<source>/<path:external_id>` (`views.entry`), neutral `/entry/<source>/<path:external_id>` → 302. Withdrawn → **410** with notice "The source no longer provides this record." and no data.

Page: source name and kind, external ID, catalogue link, then per statement the same blocks as the recording page (matrix chip, title, label, catalogue no., date, credits, copies), and for linked statements a link "Recording page" plus status pill; unlinked ones show "not linked to a recording".

- [ ] **Step 1: Failing tests**: entry of fixture DNB `380749696` shows a link to its recording; an unlinked statement (`recording_key=None, link_status=None`) shows "not linked to a recording" with 200; withdrawn → 410 and the title is absent; source `closed` → 404; external ID with a slash (`ark:/12148/cb99000001q`-style, from the BnF fixture) resolves.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Add catalogue source entry page`.

### Task 7: Person page

**Files:**
- Create: `catalogue/web/queries/persons.py`, `catalogue/web/templates/person.html`
- Modify: `views.py`, `macros.html` (`row_list` final), `messages.po/.mo`
- Test: `tests/integration/catalogue/web/test_web_person_page.py`

**Interfaces:**
- Produces: `model.ListRow(recording_id: int | None, source_code: str, external_id: str, year_from: int | None, date_text: str | None, title: str | None, performers: tuple[str, ...], matrix_raw: str, catalog_no: str | None, label: str | None, listen_url: str | None, access_note: str | None, status: str | None, categories: tuple[str, ...])` — one row per linked recording (values from its anchor statement among the person's public statements; `status` as `RecordingPage.status`) or per unlinked public statement (`recording_id None`, links to its entry page).
- Produces: `model.PersonPage(id: int, name: str, birth_text: str | None, death_text: str | None, ids: dict[str, str | list[str]], credited_as: tuple[str, ...], categories: tuple[str, ...], counts: dict[str, int], rows: Page)`; `counts` keys: `confirmed` (recordings with status confirmed), `with_candidates` (all recordings), `entries` (unlinked statements).
- Produces: `get_person(conn, person_id: int, page: int = 1, per_page: int = 50, confirmed_only: bool = False) -> PersonPage | None`.
- Order: `year_from` nulls last, then `matrix_key` (unlinked rows: `matrix_raw`), then `external_id`.
- Routes: `/<lang>/person/<int:id>?page=&confirmed=1`, neutral `/person/<int:id>`, merged → 301 via `resolve_id(conn, "person_redirect", id)`.

Page: name, life dates, role categories, authority ID links (as Task 5), "credited as" list, counts line "confirmed {confirmed} / incl. candidates {with_candidates} recordings, plus {entries} single entries" / German "bestätigt {confirmed} / einschl. ungeprüfter {with_candidates} Aufnahmen, dazu {entries} Einzeleinträge", coverage note under it (en: "Based on what the sources record (library holdings and discographies), not on everything that was recorded." de: "Beruht auf dem, was die Quellen verzeichnen (Bibliotheksbestände und Diskografien), nicht auf allem, was aufgenommen wurde."), filter link "hide unconfirmed links", `row_list(rows, show="title")` with the person's categories per row, pager.

- [ ] **Step 1: Failing tests**

```python
def test_tauber_page_lists_fixture_recordings(web, catalogue_db):
    load_fixtures(catalogue_db); pid = person_id(catalogue_db, gnd="118620967")
    html = web.get(f"/de/person/{pid}").get_data(as_text=True)
    assert "Tauber, Richard" in html and "https://d-nb.info/gnd/118620967" in html and "Mx." in html
def test_pagination_and_counts(catalogue_db):
    pid = add_person(catalogue_db, "Test, Person")
    for i in range(60): add_statement(catalogue_db, external_id=f"p{i}", matrix_raw=f"Be {i+1}",
        recording_key=f"lindstrom|BE|{i+1}|", year_from=1900 + i % 30, credits=(("Test", "Tenor", pid),))
    add_statement(catalogue_db, external_id="u", recording_key=None, link_status=None, link_method=None,
        credits=(("Test", None, pid),))
    p1 = get_person(catalogue_db, pid); p2 = get_person(catalogue_db, pid, page=2)
    assert p1.rows.total == 61 and len(p1.rows.items) == 50 and len(p2.rows.items) == 11
    assert p1.counts == {"confirmed": 60, "with_candidates": 60, "entries": 1}
    assert p1.rows.items[0].year_from == 1900 and p2.rows.items[-1].recording_id is None
def test_confirmed_only_hides_candidates(catalogue_db): ...
def test_person_page_hides_unpublished(catalogue_db): ...   # statement from closed_source not in rows or counts
@pytest.mark.parametrize("value", ["0", "-3", "abc", "999"])
def test_bad_page_parameter(web, catalogue_db, value):
    r = web.get(f"/en/person/{pid}?page={value}"); assert r.status_code == 200
def test_merged_person_redirects(web, catalogue_db): ...    # 301
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** with one `count` query per counter and one page query; performers of the visible rows are loaded in one extra query and filtered to `PERFORMING` categories. **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Add catalogue person page`.

### Task 8: Search and matrix shortcut

**Files:**
- Create: `catalogue/web/search_input.py`, `catalogue/web/queries/search.py`, `catalogue/web/templates/search.html`
- Modify: `views.py`, `messages.po/.mo`
- Test: `tests/unit/catalogue/web/test_web_search_input.py`, `tests/integration/catalogue/web/test_web_search.py`

**Interfaces:**
- Produces: `search_input.MAX_LENGTH = 200`, `LABEL_ALIASES = {"gt": "G&T"}`, `REPRESENTATIVE_LABELS` (first word of each entry in `catalogue.matrix.FAMILIES`, plus `"Polydor"`), `ParsedQuery(text: str, label: str | None, family: str | None, rest: str, number_like: bool, matrix_keys: frozenset[str], catalog_norm: str | None)`, `parse_query(text: str | None) -> ParsedQuery`, `normalise_catalog(text: str) -> str` (`re.sub(r"[^0-9a-z]", "", text.casefold())`).
- Rules: collapse whitespace, cut to 200; `number_like` = some token contains a digit and there are at most 5 tokens; label = longest prefix of 1–3 digit-free tokens whose `matrix_family(LABEL_ALIASES.get(prefix.casefold(), prefix))` is not `generic`; if label: `matrix_keys = {normalize_matrix(label, rest).key}`, else `{normalize_matrix(l, text).key for l in REPRESENTATIVE_LABELS}`; keys only from results with a `number`; `catalog_norm = normalise_catalog(rest)` if `number_like` and length ≥ 3.
- Produces: `model.SearchFilters(family: str | None = None, year_from: int | None = None, year_to: int | None = None, listenable: bool = False, confirmed_only: bool = False)`, `model.PersonHit(id: int, name: str, birth_text: str | None, death_text: str | None, n_credits: int)`, `model.SearchResults(query: ParsedQuery, redirect_to: int | None, persons: tuple[PersonHit, ...], recordings: Page, entries: Page)`.
- Produces: `search(conn, q: ParsedQuery, filters: SearchFilters, page: int = 1, per_page: int = 50) -> SearchResults`.
  - Exact: recordings with `matrix_key = any(matrix_keys)` (and `family` if a label was given) plus recordings of public mentions whose normalised `catalog_no` equals `catalog_norm` (pre-filtered with trigram `catalog_no ilike like_pattern(rest)`). `redirect_to` = the recording if exactly one recording matched exactly and no filter is set.
  - Fuzzy, ranked after exact: `matrix_raw`, `catalogue_join(matrix_variants)` and `catalog_no` `ilike like_pattern(rest)` (only if `number_like`); title full text `to_tsvector('simple', catalogue_unaccent(coalesce(m.title,''))) @@ plainto_tsquery('simple', catalogue_unaccent(%s))` (expression must equal the index); `mention_person.name_as_credited ilike like_pattern(text)`.
  - Persons: `person.name % text or person.name ilike like_pattern(text)`, public credits only, ordered by similarity then `n_credits`, max 20.
  - Rows as `ListRow` (Task 7), split into `recordings` (linked) and `entries` (unlinked); filters on `recording.family`, year overlap (`year_from <= filters.year_to and coalesce(year_to, year_from) >= filters.year_from`), listenable (`exists copy with listen_url and access_note is null`), confirmed status.
  - Empty `text` → empty results, no query.
- Routes: `/<lang>/search?q=&label=&from=&to=&listen=1&confirmed=1&page=` (`views.search`): `redirect_to` → 302 to the recording page. `/matrix/<label>/<path:matrix>`: slug `-` → space, `LABEL_ALIASES`; `recording_by_matrix` → 302 to `/<lang>/recording/<id>`, else 302 to the search for `"<label> <matrix>"`.

Search page: the field pre-filled, filters (label = family select from `FAMILIES` names, period from/to, listenable, hide unconfirmed), then groups "Persons", "Recordings", "Single entries" with counts and pagers, coverage note, "No results" with hints (try the matrix without label, without take).

- [ ] **Step 1: Merge** `git merge feature/catalogue` (new indexes or threshold changes may have landed).
- [ ] **Step 2: Failing unit tests**

```python
def test_label_and_catalogue_number():
    q = parse_query("G&T 52034")
    assert q.family == "gramophone" and q.rest == "52034" and q.number_like
    assert normalize_matrix("G&T", "52034").key in q.matrix_keys and q.catalog_norm == "52034"
def test_alias_gt(): assert parse_query("gt 2181h").family == "gramophone"
def test_matrix_without_label_tries_all_families():
    assert normalize_matrix("Fonotipia", "xPh 1855").key in parse_query("xPh 1855").matrix_keys
def test_multiword_label(): assert parse_query("His Master's Voice 30-4557").family == "gramophone"
def test_text_query(): q = parse_query("Vier Worte"); assert not q.number_like and q.matrix_keys == frozenset()
def test_parse_query_limits_length(): assert len(parse_query("a" * 5000).text) == 200
def test_blank(): assert parse_query("   ").text == "" and parse_query(None).text == ""
```

- [ ] **Step 3: Failing integration tests**: exact matrix of one recording → `redirect_to` set and the view answers 302; two recordings with the same catalogue number → no redirect, both listed; title words "vier worte" find the synthetic statement titled "Vier Worte"; the query "Madchen" finds the title "Mädchen" (via `catalogue_unaccent`); person "Tauber" (fixtures) in `persons`; an unlinked statement lands in `entries`; `test_wildcards_match_literally` (`%`, `_`, `\` return no rows when no title contains them); `test_search_hides_unpublished`; filters `listen=1` and `from/to`; `/matrix/odeon/xxB%208238` → recording; unknown matrix → search redirect.
- [ ] **Step 4: Run** both → FAIL. **Step 5: Implement.** **Step 6: Run** → PASS.
- [ ] **Step 7: Commit** `Add catalogue search and matrix shortcut`.

### Task 9: Start page, sources and licence, legal pages

**Files:**
- Create: `catalogue/web/queries/sources.py`, `templates/sources.html`, `templates/legal/imprint.html`, `templates/legal/privacy.html`, `templates/legal/accessibility.html`
- Modify: `templates/start.html`, `views.py`, `messages.po/.mo`
- Test: `tests/integration/catalogue/web/test_web_sources_pages.py`

**Interfaces:**
- Produces: `model.SourceInfo(code: str, name: str, kind: str, licence: str, attribution: str | None, last_import: date | None, n_statements: int, n_digitised: int)`; `list_sources(conn) -> list[SourceInfo]` (publishable only; `last_import` = `finished_at` of the latest `done` run of that source); `catalogue_counts(conn) -> dict[str, int]` with keys `recordings` (recordings with ≥1 public statement), `statements`, `copies`, `listenable`. Both cached in-process for 1 hour (`time.monotonic`), cache cleared by `create_app` (tests).
- Routes: `/<lang>/` (`views.start`), `/<lang>/sources` (`views.sources`), `/<lang>/imprint`, `/<lang>/privacy`, `/<lang>/accessibility`.

Start page: the search field large, then the source strip from the preview page with each source's counts and kind ("preserved" vs "documented"), total recordings, coverage note. No marketing text.
Sources page: per source name, licence, attribution, data as of `last_import`; BnF line rendered as "{attribution}, {last_import as date}" (Licence Ouverte requires source and date); the platform's own data under CC BY 4.0 with attribution to `PLATFORM_NAME`; how to cite (neutral URL form).
Legal pages: imprint from `IMPRINT_NAME`, `IMPRINT_ADDRESS` (line breaks kept), `IMPRINT_EMAIL`; if unset (development) a visible placeholder "[to be filled before going live]". Privacy page states: no analytics, no third-party resources, one strictly necessary language cookie, server logs with short retention, Azure EU region as processor; marked "draft, legal review pending" until the owner removes the marker. Accessibility statement: target WCAG 2.2 AA, known gaps, contact = imprint email.

- [ ] **Step 1: Failing tests**: start page shows the four fixture sources after `load_fixtures` and not `closed`; sources page contains "Source : Bibliothèque nationale de France" followed by today's import date and "CC BY 4.0"; imprint shows the configured `IMPRINT_NAME`; without config the placeholder; counts exclude a withdrawn statement.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Add catalogue start, sources and legal pages`.

### Task 10: Browser tests, documentation

**Files:**
- Create: `tests/e2e/catalogue/conftest.py`, `tests/e2e/catalogue/test_web_browser.py`
- Modify: `README.md` (section "Catalogue website": start, URL scheme, env vars, tests), `tests/fixtures/catalogue/README.md` untouched

**Interfaces:**
- `conftest.py` imports `_catalogue_schema` and `catalogue_db` from `tests.integration.catalogue.conftest` and provides `catalogue_url` (live server of `create_app({"DATABASE_URL": …})` on port 0 in a thread, as `tests/e2e/conftest.py` does) after `load_fixtures`.

- [ ] **Step 1: Merge** `git merge feature/catalogue`.
- [ ] **Step 2: Write tests** (they should pass if Tasks 1–9 are right; any failure is a bug to fix in the owning code):
  - search "Tauber" → click the person hit → person page lists rows → click the first "Mx." → recording page shows "Mx." chip and the sources table.
  - copy button on the recording page puts the citation into the clipboard (`context.grant_permissions(["clipboard-read", "clipboard-write"])`) and announces "Copied".
  - mobile viewport 375×740: `document.documentElement.scrollWidth <= 375` on search, person and recording pages; the search field is visible without scrolling; listen links are at least 44 px high.
  - keyboard: first `Tab` focuses the skip link, `Enter` moves focus to `main`.
  - language switch on a recording page keeps the recording and shows German labels.
  - no request leaves `127.0.0.1` (`page.on("request")` collects hosts).
- [ ] **Step 3: Run** `docker compose run --rm test pytest tests/e2e/catalogue -v` → PASS; then the whole suite `docker compose run --rm test` → PASS.
- [ ] **Step 4: README**: how to start (`docker compose up -d --build catalogue`, http://localhost:5001), env vars, URL scheme (§5.4 as reduced in §9), where translations live and the `pybabel` commands, test folders.
- [ ] **Step 5: Commit** `Add browser tests and docs for the catalogue website`.

### Task 11: Performance check on the full data

**Files:**
- Create: `catalogue/web/perfcheck.py`, `docs/catalogue-frontend-perf.md`

**Interfaces:**
- Produces: `python -m catalogue.web.perfcheck` (uses `CATALOGUE_DATABASE_URL`, local `catalogue` DB): calls the query layer functions 5 times warm and prints the median ms per case.

Cases and targets (median, warm, local): `get_recording` for the recording with the most statements `< 50 ms`; `get_person` for Caruso (`person.gnd = '118667335'`), page 1 and last page `< 100 ms`; `search` for `"G&T 52034"`, `"xPh 1855"`, `"La donna è mobile"`, `"Caruso"`, `"Tauber"` `< 300 ms` each; `get_entry` for a DNB record `< 50 ms`; `list_sources` and `catalogue_counts` uncached `< 2 s` (they are cached).

- [ ] **Step 1: Write and run** against the local `catalogue` DB.
- [ ] **Step 2: Misses**: first fix the query (e.g. paginate before joining credits, use the indexed expressions exactly). For indexes, do **not** add a migration: write the `create index` statements with `EXPLAIN (ANALYZE, BUFFERS)` before/after (tested by creating them temporarily on the local DB and dropping them again) into the report as a request to the database session.
- [ ] **Step 3: Report** timings and requests in `docs/catalogue-frontend-perf.md`.
- [ ] **Step 4: Run** all tests → PASS. **Commit** `Add catalogue frontend performance check`.

---

## Not in this plan

- Work view, timeline, arrangements, recording set page, set context (no schema yet, §9.2).
- Review view (waits for Keycloak, §5.3).
- Deployment to Azure (needs its own container app, database and `ProxyFix` for the external URL in citations), own repository, observability.
- Final platform name, legal review of imprint and privacy texts (owner).
- Chatbot, bulk export.
