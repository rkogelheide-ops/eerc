# Page levels, copy pass and English-first language switch Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make record, recording, person and search pages each own one level with no repeated content, use one terminology (record / recording / catalogue entry; Tonträger / Aufnahme / Katalogeintrag), rewrite their copy in English and German, and add a setting that runs the site English-only.

**Architecture:** Templates, views and copy only; no schema or query change. Credit merging moves from `views.py` into `catalogue/web/credits.py` so the new record-side layout (`catalogue/web/sides.py`) can reuse it. The language setting is read in `create_app` and consulted by `language.py` and the view helpers.

**Tech Stack:** Flask, Jinja2, Flask-Babel (`messages.po` / committed `messages.mo`), pytest (unit, integration on `db-test`, Playwright e2e), Terraform (Azure Container Apps).

**Spec:** `docs/superpowers/specs/2026-12-03-page-levels-and-copy-design.md`

## Global Constraints

- Visible terms: **record** (object, label + cat. no., disc or cylinder), **recording** (matrix), **catalogue entry** / **entry** (one source's description). German: **Tonträger**, **Aufnahme**, **Katalogeintrag** / **Eintrag**. "Disc", "Platte", and "record" in the sense of data record never appear in visible copy.
- URLs, endpoint names and code identifiers stay (`/disc/<id>`, `views.disc`, `DiscPage`, `disc.html`).
- English is the lead language; every changed or new string gets a reviewed German translation in `catalogue/web/translations/de/LC_MESSAGES/messages.po`, then `messages.mo` is recompiled (README "Translations" commands). German uses "du", no pathos.
- Read `.agents/product-marketing.md` before writing copy; use the copywriting / copy-editing skills. Every claim must be true today. Titles, names and matrix numbers stay as the source records them.
- No data model change, no migration, no backfill, no query change.
- Tests: `docker compose run --rm test` (in a parallel session: `docker compose -p eerc-<name> run --rm test`). Update copy assertions deliberately; never loosen them to substrings that stop proving anything.
- Accessibility as today: heading order, `aria-labelledby`, `lang` attributes, no inline styles or scripts.
- Terraform: edit only. No `terraform apply`, no workflow start without the owner's OK.

## Level lines (exact copy, decided here)

| Page | English | German |
|---|---|---|
| Record | A record: one disc or cylinder, issued under one label and catalogue number. Each side holds one recording. | Ein Tonträger: eine Platte oder Walze, erschienen unter einem Label und einer Katalognummer. Jede Seite trägt eine Aufnahme. |
| Recording | A recording: one take, identified by its matrix number. It can appear on several records. | Eine Aufnahme: ein Take, erkennbar an seiner Matrixnummer. Sie kann auf mehreren Tonträgern erschienen sein. |
| Person | Records on which the sources credit this person. | Tonträger, auf denen die Quellen diese Person nennen. |

Rendered as `<p class="level">…</p>` directly under the `<h1>` (one small CSS rule in `catalogue/web/static/css/catalogue.css`, muted like `.who`).

## Review Focus

1. A record whose two sides carry **identical** credits (Discogs copies release credits to every side): shared block shows them once, side blocks show no credits. → Task 3 test `test_discogs_release_credits_shown_once`.
2. A record with **one** side, or with sides that share **nothing**: one side → everything in the shared block; nothing shared → shared block absent, each side shows its own. → Task 3 unit tests.
3. Old **`/de/` links** when English-only is on (bookmarks, search engines, citations in German): 302 to the same path under `/en/`, query string kept; `/de/` with an unknown path still ends in 404, not a loop. → Task 1 tests.
4. A recording whose **listen URL** sits on a statement without `disc_id` (record not backfilled): the listen line still shows the listen link itself instead of dropping it. → Task 4 test `test_listen_line_without_disc_keeps_link`.
5. An **internal error** page must render without the database (the database may be the cause). → Task 5 test `test_500_page_needs_no_database`.

---

### Task 1: English-only language setting

**Files:**
- Modify: `catalogue/web/__init__.py` (config key), `catalogue/web/language.py`, `catalogue/web/views.py:41-93,411-433`, `catalogue/web/templates/base.html:27-33`
- Modify: `compose.yaml` (service `catalogue`: `CATALOGUE_LANGUAGES: en`), `infra/environment/variables.tf`, `infra/environment/web.tf`, `README.md` (configuration section)
- Test: `tests/unit/catalogue/web/test_web_language.py`, `tests/unit/catalogue/web/test_web_app.py`

**Interfaces:**
- Produces: config key `LANGUAGES: tuple[str, ...]` from env `CATALOGUE_LANGUAGES` (comma-separated, trimmed, only values in `SUPPORTED` kept, order of `SUPPORTED`; unset or empty → `SUPPORTED`). `choose_language(cookie, accept_language, enabled=SUPPORTED) -> str` (returns `enabled[0]` when only one is enabled, else today's logic restricted to `enabled`, default `DEFAULT` if enabled else `enabled[0]`). Helper `enabled_languages() -> tuple[str, ...]` in `views.py` reading `current_app.config["LANGUAGES"]`.

- [ ] **Step 1: Write failing tests**

```python
# test_web_language.py
def test_single_enabled_language_wins_over_cookie_and_browser():
    assert choose_language("de", "de-DE,de;q=0.9", enabled=("en",)) == "en"

# test_web_app.py  (fixture: create_app({..., "LANGUAGES": ("en",)}) as `client_en`)
def test_languages_default_to_both(monkeypatch):
    monkeypatch.delenv("CATALOGUE_LANGUAGES", raising=False)
    assert create_app({"DATABASE_URL": "postgresql://x/none_test"}).config["LANGUAGES"] == ("de", "en")

def test_languages_from_env(monkeypatch):
    monkeypatch.setenv("CATALOGUE_LANGUAGES", " en , xx")
    assert create_app({"DATABASE_URL": "postgresql://x/none_test"}).config["LANGUAGES"] == ("en",)

def test_english_only_redirects_german_paths(client_en):
    r = client_en.get("/de/search?q=Caruso&page=2")
    assert r.status_code == 302 and r.headers["Location"] == "/en/search?q=Caruso&page=2"

def test_english_only_unknown_german_path_is_404_after_redirect(client_en):
    r = client_en.get("/de/nonexistent", follow_redirects=True)
    assert r.status_code == 404

def test_english_only_root_ignores_browser_language(client_en):
    r = client_en.get("/", headers={"Accept-Language": "de"})
    assert r.headers["Location"].endswith("/en/")

def test_english_only_hides_switch_and_alternates(client_en):
    html = client_en.get("/en/imprint").get_data(as_text=True)
    assert 'class="lang-switch"' not in html and 'hreflang="de"' not in html

def test_english_only_language_route_goes_to_english(client_en):
    r = client_en.get("/language/de?next=/de/imprint")
    assert r.status_code == 302 and r.headers["Location"] == "/en/imprint" and "lang=de" not in r.headers.get("Set-Cookie", "")
```

- [ ] **Step 2: Run them, expect failures** — `docker compose run --rm test pytest tests/unit/catalogue/web/test_web_language.py tests/unit/catalogue/web/test_web_app.py -q` → new tests FAIL.

- [ ] **Step 3: Implement**
  - `create_app`: add `LANGUAGES` parsed from env as above (a small `_languages(value: str | None) -> tuple[str, ...]` in `language.py`); `config` argument may override.
  - `_take_language`: when `values["lang"]` is in `SUPPORTED` but not enabled, abort with a 302 to the same URL with the `/de/` prefix replaced by `/<first enabled>/` (use `werkzeug.routing.RequestRedirect` or `abort(redirect(...))`; keep `request.query_string`). The `/de/nonexistent` case: the 404 handler gets no `lang`, so register a fallback route-free check in `before_app_request` for paths starting `/<disabled>/` that did not match a rule; simplest correct form: in the 404 handler, if `request.path` starts with `/<disabled>/`, return the same redirect; the redirected `/en/nonexistent` then 404s normally.
  - `_visitor_language`, `alternate_urls`, `set_language`, `not_found`: use `enabled_languages()`; `alternate_urls` only lists enabled ones; `set_language` for a disabled language redirects to the safe `next` with its language prefix swapped to the first enabled one and sets no cookie.
  - `base.html`: render the `lang-switch` nav only when `alternate_urls() | length > 1`; the `hreflang` loop already follows `alternate_urls()`.
  - `compose.yaml` service `catalogue` env: `CATALOGUE_LANGUAGES: en` (test service untouched, so existing German tests keep running).
  - Terraform: `variable "languages"` (string, default `"en"`, description "Enabled site languages (CATALOGUE_LANGUAGES), comma-separated.") and an `env { name = "CATALOGUE_LANGUAGES" value = var.languages }` block next to `PLATFORM_NAME`. Do not apply.
  - README configuration table: add `CATALOGUE_LANGUAGES` (unset = German and English; `en` = English only, `/de/` links redirect).

- [ ] **Step 4: Run the unit suite** — same command plus `tests/unit/catalogue/web -q` → all PASS (existing German tests use the default app, both languages).

- [ ] **Step 5: Commit** — `git add -A catalogue/web compose.yaml infra/environment README.md tests/unit/catalogue/web && git commit -m "Add a setting that runs the website in English only"`

### Task 2: Move credit merging into its own module

**Files:**
- Create: `catalogue/web/credits.py`
- Modify: `catalogue/web/views.py:182-240` (remove `_credit_key`, `_credit_entries`, `GENERIC_CATEGORIES`, `_performers`; import from `credits`)
- Test: existing integration tests for recording and disc pages (behaviour unchanged)

**Interfaces:**
- Produces: `credit_key(credit: Credit) -> tuple`, `credit_entries(statements: Iterable[Statement], wanted: Callable[[Credit], bool]) -> list[dict]` (same dict shape as today: `name, person_id, labels, sources, raw`), `performing(c) -> bool`, `authoring(c) -> bool` in `catalogue/web/credits.py`. `credit_entries` takes statements, not a page.

- [ ] **Step 1: Move the code**, changing only the first parameter from `page` to `statements`; callers pass `page.statements`.
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/catalogue/web -q` → PASS, no test changed.
- [ ] **Step 3: Commit** — `git commit -am "Move credit merging out of the views"` (plus `git add catalogue/web/credits.py`).

### Task 3: Record page owns sides, copies and entries

**Files:**
- Create: `catalogue/web/sides.py`
- Modify: `catalogue/web/views.py` (`disc` view), `catalogue/web/templates/disc.html`, `catalogue/web/static/css/catalogue.css` (`.level`, side blocks), `messages.po` / `.mo`
- Test: `tests/unit/catalogue/web/test_web_sides.py` (new), `tests/integration/catalogue/web/test_web_disc_page.py`

**Interfaces:**
- Consumes: `credit_entries`, `credit_key`, `performing`, `authoring` (Task 2).
- Produces in `sides.py`:
  ```python
  @dataclass(frozen=True)
  class SideBlock:
      side: str | None; matrix_raw: str; recording_id: int | None; matrix_uncertain: bool
      title: str | None; performers: list[dict]; composers: list[dict]
  @dataclass(frozen=True)
  class RecordLayout:
      performers: list[dict]; composers: list[dict]; sides: list[SideBlock]
  def record_layout(statements: Sequence[Statement]) -> RecordLayout
  ```
  Grouping key per statement, first match wins: `("r", recording_id)`, else `("m", matrix_raw.strip().casefold())` if `matrix_raw.strip()`, else `("s", side)` if `side`, else `("e", mention_id)`. Block order = first appearance; block fields from its first statement. Entry identity for "shared" = `(credit_key, tuple(labels))` computed on the merged entries per block. With two or more blocks, an entry is shared when its identity occurs in every block; shared entries go to `RecordLayout.performers/composers` with `sources` = union over blocks in first-seen order, and are removed from the blocks. With one block, all its entries are shared and the block lists none.

- [ ] **Step 1: Write failing unit tests** (`test_web_sides.py`, with a small `statement(**overrides) -> Statement` factory filling every field)

```python
def test_identical_credits_go_to_shared_block(): ...   # 2 sides, same Caruso tenor → layout.performers has 1 entry, both sides' performers == []
def test_differing_composers_stay_on_their_side(): ... # Verdi on A, Donizetti on B → layout.composers == [], A.composers names == ["Verdi"], B == ["Donizetti"]
def test_single_side_puts_everything_in_shared(): ...  # 1 side with performer + composer → both shared, side lists empty
def test_nothing_shared(): ...                         # different performers per side → layout.performers == []
def test_entries_of_two_sources_merge_per_side(): ...  # same recording_id from dnb and discogs → 1 block, shared entry sources == ["dnb", "discogs"]
def test_grouping_falls_back_to_matrix_then_side(): ...# recording_id None, same matrix_raw " Be 7123" / "be 7123" → 1 block; no matrix, side "A" twice → 1 block
```

- [ ] **Step 2: Run, expect failure** — `pytest tests/unit/catalogue/web/test_web_sides.py -q` → ImportError.

- [ ] **Step 3: Implement `record_layout`** as specified.

- [ ] **Step 4: Unit tests PASS.**

- [ ] **Step 5: Write failing integration tests** in `test_web_disc_page.py`

```python
def test_discogs_release_credits_shown_once(web, catalogue_db):
    # two sides of one discogs record, both credited "Enrico Caruso" tenor (category vocal, term tenor)
    html = ...
    assert html.count("Enrico Caruso") == 1

def test_side_shows_only_its_own_composer(web, catalogue_db):
    # side A composer Verdi, side B composer Donizetti, shared performer
    sides = html.split('id="h-sides"', 1)[1].split("</section>", 1)[0]
    assert "Verdi" in sides and "Donizetti" in sides

def test_record_page_level_line_and_terms(web, catalogue_db):
    en = web.get(f"/en/disc/{disc}").get_data(as_text=True)
    assert "A record: one disc or cylinder" in en and "Disc" not in _visible_text(en)
    de = web.get(f"/de/disc/{disc}").get_data(as_text=True)
    assert "Ein Tonträger:" in de and "Platte " not in _visible_text(de).replace("eine Platte oder Walze", "")

def test_record_page_has_no_dates_section(web, catalogue_db):
    assert 'id="h-dates"' not in html
```
`_visible_text(html)`: strip tags, `<script>` contents and attribute values (regex `<[^>]+>` → space). Update existing tests: `test_withdrawn_disc_is_410` expects "The source no longer provides this entry."; sources table header "Entry ID" replaces "Record ID".

- [ ] **Step 6: Implement the page.** View passes `layout=record_layout(page.statements)` instead of `performers`/`composers`; `authorities` from all person ids in layout. Template order: header (issue chip, `<h1>`, level line, facts) → "Performers" / "Composer / text" (shared, only if non-empty) → "Sides" (per block: side letter, matrix chip linked to recording or plain or "Matrix not given (no source names it)", title, then its own performers/composers via `credit_list`) → "Preserved in" → "Catalogue entries" (heading id stays `h-sources`; columns Source / Entry ID / Catalogue) → "Cite this record". Remove "Dates". Fallback headings: withdrawn `<h1>` "Entry withdrawn", text "The source no longer provides this entry."; no anchor `<h1>` "Record", text "The source names no side of this record." View `title=` fallback `_("Record")`.

- [ ] **Step 7: Translations** — extract/update, translate new strings (Tonträger terms), compile. `pytest tests/unit/catalogue/web/test_web_translations.py` PASS.

- [ ] **Step 8: Run** `pytest tests/unit/catalogue/web tests/integration/catalogue/web/test_web_disc_page.py -q` → PASS.

- [ ] **Step 9: Commit** — `git commit -m "Show shared credits once and per-side differences on record pages"`

### Task 4: Recording page owns matrix, credits and source comparison

**Files:**
- Modify: `catalogue/web/templates/recording.html`, `catalogue/web/views.py` (`recording` view: no change to citation/JSON-LD), `messages.po` / `.mo`
- Test: `tests/integration/catalogue/web/test_web_recording_page.py`

**Interfaces:**
- Consumes: `credit_entries` (Task 2), `.level` CSS (Task 3).
- Produces: template-only helper in the view: `listen_links: list[tuple[str, str | None, int | None]]` = `(listen_url, access_note, disc_id)` over all statements' copies with a `listen_url`, deduplicated by URL, statement order.

- [ ] **Step 1: Write failing tests**

```python
def test_recording_header_has_no_catalogue_numbers(web, catalogue_db):
    head = html.split('class="card__head"', 1)[1].split("</div>", 1)[0]
    assert "Cat. no." not in head and "Take" in head  # take fixture set

def test_catalogue_numbers_in_issued_on(web, catalogue_db):
    issued = html.split('id="h-issued"', 1)[1].split("</section>", 1)[0]
    assert "O-1234" in issued and f'href="/en/disc/{disc}"' in issued

def test_no_preserved_section_but_listen_line(web, catalogue_db):
    assert 'id="h-preserved"' not in html
    listen = html.split('id="h-listen"', 1)[1].split("</section>", 1)[0]
    assert 'href="https://gallica.example/1"' in listen and f'href="/en/disc/{disc}"' in listen

def test_listen_line_without_disc_keeps_link(web, catalogue_db):
    catalogue_db.execute("update source_record set disc_id = null"); catalogue_db.commit()
    assert 'href="https://gallica.example/1"' in web.get(url).get_data(as_text=True)

def test_recording_level_line(web, catalogue_db):
    assert "A recording: one take" in en and "Eine Aufnahme: ein Take" in de
```
The disc link is `source_record.disc_id` (migration `009_discs.sql`; a trigger fills it when it is null). If that trigger also fires on update and refills it, test the helper that builds `listen_links` directly with a `Statement` whose `disc_id` is `None` instead.

- [ ] **Step 2: Run, expect failures.**

- [ ] **Step 3: Implement.** Header: matrix chip with label, `<h1>`, level line, facts Take / Label / Year (no Cat. no.), "Also written as". Sections: Performers, Composer / text, Dates, "Issued on" (label · cat. no. per record, links to record page, other sides as today), "Listen" (`id="h-listen"`, only when `listen_links`; each: Listen link + access note, "on" + link to record when `disc_id`), "What each source says" (renamed from "Sources", id stays `h-sources`; table unchanged, column "Source" links to the record page), See also, Cite this recording, matrix key. Remove "Preserved in".

- [ ] **Step 4: Translations, run** `pytest tests/integration/catalogue/web/test_web_recording_page.py tests/unit/catalogue/web -q` → PASS.

- [ ] **Step 5: Commit** — `git commit -m "Keep recording pages to the recording and link copies on their records"`

### Task 5: Search, person, row list and error pages

**Files:**
- Modify: `catalogue/web/templates/search.html`, `person.html`, `macros.html` (`row_list`), `error.html`, `base.html` (header placeholder), `catalogue/web/views.py` (error handlers), `messages.po` / `.mo`
- Test: `tests/integration/catalogue/web/test_web_search.py`, `test_web_person_page.py`, `tests/unit/catalogue/web/test_web_app.py`, `test_web_macros.py`

**Interfaces:**
- Produces: `error.html` takes `title`, `message`, and shows links to search and start. Handlers `not_found` (404) and new `internal_error` (500, `@bp.app_errorhandler(500)`, no database access, `g.setdefault("lang", enabled_languages()[0])`).

- [ ] **Step 1: Write failing tests**

```python
def test_search_results_heading_is_records(web, catalogue_db):   # "Records (" in en, "Tonträger (" in de
def test_row_list_header_title_as_on_the_record(...):           # "Title as on the record" / "Titel wie auf dem Tonträger"
def test_person_page_level_line(web, catalogue_db):              # "Records on which the sources credit this person."
def test_404_page_offers_search_and_start(client):               # status 404, 'name="q"' in body, href to start
def test_500_page_needs_no_database(client):
    # register a route that raises, with PROPAGATE_EXCEPTIONS False; client app has an unreachable DB
    r = client.get("/boom"); assert r.status_code == 500 and "Something went wrong" in r.get_data(as_text=True)
```

- [ ] **Step 2: Run, expect failures.**

- [ ] **Step 3: Copy pass and implementation.** Search: heading "Records", label "Title, performer, matrix or catalogue number", empty-state hints and notes rewritten per voice guide (keep the three hint ideas; "sources" wording stays honest). Person: level line, heading "Records", empty text "No published catalogue entry credits this person." Header placeholder: "Title, performer, matrix or cat. no.". Row list: "Title as on the record", fallback "Record". Error copy: 404 "Page not found" + "This address does not exist (any more). Try the search or go to the start page."; 500 "Something went wrong" + "The page could not be loaded. Please try again in a moment." German equivalents with "du".

- [ ] **Step 4: Translations, run** `pytest tests/unit/catalogue/web tests/integration/catalogue/web -q` → PASS.

- [ ] **Step 5: Commit** — `git commit -m "Rewrite search, person and error page copy around records"`

### Task 6: Terminology on start and sources pages, browser tests, full run

**Files:**
- Modify: `catalogue/web/templates/start.html`, `sources.html`, `messages.po` / `.mo`, `tests/e2e/catalogue/test_web_browser.py`, plus any remaining test asserting old copy
- Test: full suite

- [ ] **Step 1: Find leftovers** — `grep -rniE "\bdiscs?\b|platte|record id|this record|statement" catalogue/web/templates catalogue/web/views.py catalogue/web/translations/de/LC_MESSAGES/messages.po` and fix every visible occurrence per Global Constraints. Start page: column "Statements" → "Sides described" / "Beschriebene Seiten" (number unchanged); "Libraries list the discs they preserve…" → records; "shows the records behind every answer" → "the entries behind every answer"; "Every statement links to its source" → "Every entry links to its source". Sources page: "statement" wording checked the same way.
- [ ] **Step 2: Update e2e tests** whose selectors or texts changed (journeys through search → record → recording; language-switch tests keep running because the test app enables both languages).
- [ ] **Step 3: Full run** — `docker compose run --rm test` → all PASS. Record the counts in the PR.
- [ ] **Step 4: Look at it** — `docker compose up -d --build catalogue`, open http://localhost:5001: one record page with two sides (Discogs), one without matrix (BnF), one recording page, search, person, `/de/search` (redirects to English). Fix what reads wrong.
- [ ] **Step 5: Commit** — `git commit -m "Use record and entry terminology across the site"`

### Task 6b: Start page section "What normalization costs" (added by the owner, 2026-12-03)

**Files:** `catalogue/web/templates/start.html`, `catalogue/web/static/css/catalogue.css`, `messages.po` / `.mo`, `tests/integration/catalogue/web/test_web_sources_pages.py`

- [x] Short version of the normalisation article (draft: `docs/articles/normalisation-draft.md`) as a section between the showcase and "What is in the catalogue": intro plus four blocks (What is lost / What is gained / How it works / What AI does), two columns from 48rem. The loss is shown with the showcase's own example (the take "II" in SLUB's `2 EA 5256 II`). Hero and showcase layout unchanged; their two remaining "statement" strings become "entry" (Global Constraints).
- [x] Test `test_start_page_explains_what_normalization_costs` (headings, order after the showcase, German).
- [x] German translations, `messages.mo` recompiled.

### Task 7: Fresh review and hand-over

- [ ] **Step 1:** superpowers:requesting-code-review on the whole branch (owner's standing rule for UI work), including a read of all changed English and German copy against `.agents/product-marketing.md`.
- [ ] **Step 2:** Fix confirmed findings, re-run the full suite.
- [ ] **Step 3:** Report to the owner: what changed per page, test counts, and that the staging Terraform change (`languages = "en"`) waits for their OK to apply.
