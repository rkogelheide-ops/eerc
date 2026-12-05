# Subpage Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Record and recording pages lead with sides / issues and Listen, in one calm visual system close to the start page; person and search pages adopt its headings and Listen button.

**Architecture:** New presentation helpers in Python (credit visibility, issue grouping, year summary), new Jinja macros (kicker, people list, meta line, listen button), rewritten `disc.html` and `recording.html`, CSS additions in `catalogue.css`. One small query change: the recording query loads a grouping key per disc.

**Tech Stack:** Flask + Jinja2, PostgreSQL (psycopg), Babel, pytest (unit, integration with `web`/`catalogue_db` fixtures, Playwright e2e).

**Spec:** `docs/superpowers/specs/2026-12-05-subpage-redesign-design.md`

## Global Constraints

- Project language English; every new UI string also in German in `catalogue/web/translations/de/LC_MESSAGES/messages.po`, compiled `.mo` committed (`test_every_ui_string_has_german_translation`, `test_compiled_catalogue_matches_po`). Update command: `docker compose run --rm test sh -c "pybabel extract -F catalogue/web/babel.cfg -o /tmp/messages.pot catalogue/web && pybabel update -i /tmp/messages.pot -d catalogue/web/translations && pybabel compile -d catalogue/web/translations"`.
- Visible copy says record / Tonträger, never disc / Platte (`test_record_page_terms`).
- Copy follows `.agents/product-marketing.md`.
- Mobile first, 44px touch targets, WCAG AA contrast (≥ 4.5:1 text) in light and dark themes.
- No JavaScript for new behaviour; disclosures are native `<details>`.
- Public URLs unchanged. No schema migration, no data run.
- Type symbols stay on the kicker and in list headings whose rows link to one type (page-type markers spec).
- Provenance stays reachable: the per-source table on the recording page stays open.
- Tests: `docker compose run --rm test pytest <path> -q`. Do not run Docker test suites while an `eerc-catalogue-run-*` container is running (`docker ps`).

## Review Focus

1. Recording whose only sources are discographies: the visibility rule must show every credit, not collapse all. → test in Task 2.
2. Record whose copies hold several different listen URLs: each side row shows the first; the "Where to find it" list still shows every one. → test in Task 6.
3. Record with no side at all (DNB reproduction record, `layout.sides` empty): no track list rendering error and no "no other side" note. → test in Task 6.
4. Issue group where no record has `catalog_key` (fixture without label registry match, or label `None`): falls back to label + number text, `None` values must not group unrelated records together. → test in Task 3.
5. Restricted-access listen links (`access_note` set) keep the text-link variant with its note, in side rows and issue rows. → test in Task 1 (macro) and Task 5.

---

### Task 1: Shared macros and styles

**Files:**
- Modify: `catalogue/web/templates/macros.html`
- Modify: `catalogue/web/static/css/catalogue.css`
- Test: `tests/unit/catalogue/web/test_web_macros.py`

**Interfaces:**
- Produces (macros, all in `macros.html`):
  - `kicker(kind, facts=None)`: `<p class="kicker">` with `<a class="type type--{kind}" href="…/sources#term-{kind}">{type_icon} {word}</a>` then, if `facts`, ` · {facts}` (escaped). Replaces `type_label` everywhere (keep `type_label` until Task 7 removes its last use).
  - `people_list(entries)`: `<dl class="people">`, per entry `<dt><span title="{raw joined ' · '}">{labels joined ', '}</span></dt><dd>{name, linked to person page if person_id}</dd>`. No source codes.
  - `meta_line(entries, limit=3)`: `<p class="meta">` with up to `limit` entries as "Name, label · Name, label"; first name in `<b>`; renders nothing for an empty list.
  - `listen_link(url, access_note=None)`: unchanged signature. Without note: `<a class="listen" href rel="noopener"><svg class="listen__icon" aria-hidden="true" …play triangle…</svg>Listen</a>`. With note: text link + `<span class="access-note">` as today.
- CSS produces classes: `.kicker`, `.meta`, `.people`, `.tracks`, `.track`, `.track__mark`, `.track__title`, `.track__sub`, `.track__credits`, `.copies`, `.tech-details`, `.gap-note`, `.mono`; restyled `h1`, `h2`, `.listen`.

- [ ] **Step 1: Write failing tests** in `test_web_macros.py` (extend `IMPORT` with the new macro names):
  - `test_kicker_names_type_and_facts`: `kicker("record", "Electrola 32-4827")` contains `class="kicker"`, `icon--record`, `>Record</a>` (whitespace-tolerant regex), `· Electrola 32-4827`; `kicker("recording")` has no `·`; facts `"<b>"` are escaped.
  - `test_people_list_has_roles_and_no_sources`: entries `[{"name": "Beniamino Gigli", "person_id": 7, "labels": ["Tenor"], "sources": ["slub"], "raw": ["Interpret, Tenor"]}]` → `<dt>`, `<dd>`, `href="/en/person/7"`, `title="Interpret, Tenor"`, `>Tenor</span>`, and `"slub" not in html`.
  - `test_meta_line_limits_entries`: four entries → exactly three names, separated by ` · `, first in `<b>`; `meta_line([])` renders an empty string (strip).
  - `test_listen_link_button_and_note_variant`: no note → `class="listen"` and `<svg` with `aria-hidden="true"`; with note → no `class="listen"`, contains `class="access-note"`.
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/catalogue/web/test_web_macros.py -q` → new tests FAIL.
- [ ] **Step 3: Implement the macros** as specified above.
- [ ] **Step 4: Add CSS.** Values (from the approved mockup): `h1` `font-size: clamp(2rem, 5.5vw, 3.25rem); line-height: 1.05; letter-spacing: -.025em; max-width: 22ch`; `h2` `font-size: 1.25rem; letter-spacing: -.01em; text-transform: none; color: var(--fg); margin: 3rem 0 1rem` (the search form's `legend` keeps its own small-caps rule); `.kicker` display font 600, `.9375rem`, `--muted`, flex with `gap: .5rem`; `.listen` solid `background: var(--listen); color: var(--surface)`, radius 6px, `min-height: 44px`, `padding: 0 1rem`, display font 700 `.9375rem`; `.tracks` surface box, 1px `--line` border, radius 12px, rows divided by `--line`; `.track` grid `2.25rem minmax(0,1fr) auto`, gap `.25rem 1rem`, padding `1rem 1.25rem`, stacking to `2.25rem minmax(0,1fr)` with the Listen cell on its own row below 40rem; `.people` grid `9rem minmax(0,1fr)` (one column below 30rem). Check contrast of `.listen` in both themes (light `#fff` on `#8a5a00`, dark `#1d1d24` on `#e8b85a`).
- [ ] **Step 5: Run** the macro tests → PASS; run `tests/unit/catalogue/web -q` → PASS.
- [ ] **Step 6: Commit** `Add kicker, people list and listen button for subpages`.

### Task 2: Credit visibility rule

**Files:**
- Modify: `catalogue/web/credits.py`
- Test: `tests/unit/catalogue/web/test_web_credits_visibility.py` (create)

**Interfaces:**
- Consumes: `credit_entries` output (dicts with `"sources"`: list of source codes).
- Produces: `visible_credits(entries: list[dict], statements: Iterable[Statement]) -> tuple[list[dict], list[dict]]` returning `(shown, folded)`, order preserved. An entry is shown if any of its sources has `source_kind != "discography"` (kinds looked up via `statements`) or it has ≥ 2 sources. If no entry would be shown, all are shown and `folded` is empty.

- [ ] **Step 1: Write failing tests** (build `Statement`s with a small helper, `source_kind` "holding" for `slub`/`dnb`, "discography" for `discogs`):
  - `test_library_credit_shown_discogs_only_folded`: Gigli `["slub","discogs"]`, Pacetti `["discogs"]` → shown `[Gigli]`, folded `[Pacetti]`.
  - `test_two_sources_without_library_are_shown`: entry with `["discogs","other_disco"]` (both discography) → shown.
  - `test_discography_only_recording_shows_everything` (Review Focus 1): all entries `["discogs"]` → all shown, folded empty.
  - `test_order_preserved`.
- [ ] **Step 2: Run** `pytest tests/unit/catalogue/web/test_web_credits_visibility.py -q` → FAIL (import error).
- [ ] **Step 3: Implement** `visible_credits` in `credits.py`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Fold credits only one discography names`.

### Task 3: Issue groups for the recording page

**Files:**
- Modify: `catalogue/web/model.py` (`DiscRef`)
- Modify: `catalogue/web/queries/recordings.py` (`get_recording`)
- Create: `catalogue/web/issues.py`
- Test: `tests/unit/catalogue/web/test_web_issues.py` (create), `tests/integration/catalogue/web/test_web_recording_query.py`

**Interfaces:**
- Produces:
  - `DiscRef` gains `group_key: str` (default `""`). `get_recording` fills it per disc with the `record_issue.catalog_key` of the lowest `position` (non-null) over the disc's source records — one extra query `select r.disc_id, ri.catalog_key from source_record r join record_issue ri on ri.source_record_id = r.id where r.disc_id = any(%s) and ri.catalog_key is not null order by r.disc_id, ri.position, ri.id` (first per disc wins); without one: `"raw:" + casefold(label) + "|" + compact(catalog_no)` where compact removes spaces and dots; if both label and catalog_no are `None`: `"disc:" + str(id)` (never groups).
  - `catalogue/web/issues.py`:
    ```python
    @dataclass(frozen=True)
    class IssueGroup:
        first: DiscRef
        others: tuple[DiscRef, ...]
        sources: tuple[str, ...]                 # distinct source names, first-seen order
        other_sides: tuple[RecordingRef, ...]    # union by recording id, first-seen order
        listen: tuple[str, str | None] | None    # (url, access_note) of the first listen link on any disc of the group
    def issue_groups(discs: Sequence[DiscRef], statements: Sequence[Statement]) -> list[IssueGroup]
    ```
    Groups by `group_key` in `discs` order; listen links come from `statements` copies whose `disc_id` is in the group.

- [ ] **Step 1: Write failing unit tests** in `test_web_issues.py`:
  - `test_same_key_groups_and_lists_others`: two `DiscRef`s with key `k` → one group, `others` has the second.
  - `test_other_sides_unioned_by_id`.
  - `test_listen_from_any_disc_of_group`: listen copy only on the second disc → `group.listen == (url, None)`.
  - `test_distinct_keys_stay_apart`.
- [ ] **Step 2: Write failing integration test** in `test_web_recording_query.py`:
  - `test_discs_carry_group_key_with_raw_fallback` (Review Focus 4): statement on label "Odeon", `catalog_no="O-1"` (registry match → key from `record_issue`) and one with `label=None, catalog_no=None` → first `group_key` equals the `record_issue.catalog_key` of its record, second is `f"disc:{id}"`; a record with `label=None, catalog_no="X 1."` (no label scope, so no `catalog_key`) gets `"raw:|x1"`. Note: unknown label spellings still get a generic scope and thus a `catalog_key` (`catalogue/labels.py`), so `raw:` is only the no-key fallback.
- [ ] **Step 3: Run** both test files → FAIL.
- [ ] **Step 4: Implement** `group_key` in the query and `issue_groups`.
- [ ] **Step 5: Run** → PASS.
- [ ] **Step 6: Commit** `Group a recording's issues by catalogue key`.

### Task 4: Year summary

**Files:**
- Modify: `catalogue/web/model.py` (`RecordingPage`)
- Test: `tests/unit/catalogue/web/test_web_layout.py` (or a new `test_web_years.py`)

**Interfaces:**
- Produces: `RecordingPage.years -> tuple[tuple[str, tuple[str, ...]], ...]`: distinct values (`date_text` if set, else `str(year_from)`; statements with neither skipped) in statement order, each with its distinct source names in first-seen order.

- [ ] **Step 1: Failing tests:** `test_years_dedupe_values_and_sources` (`[19xx]` from SLUB twice, `1937` from Discogs twice, `1940` Discogs → `(("[19xx]", ("SLUB…",)), ("1937", ("Discogs",)), ("1940", ("Discogs",)))`); `test_years_empty_without_dates`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Summarise a recording's years by value`.

### Task 5: Recording page

**Files:**
- Modify: `catalogue/web/templates/recording.html`, `catalogue/web/views.py` (`recording`)
- Modify: `messages.po` / `.mo`
- Test: `tests/integration/catalogue/web/test_web_recording_page.py`, `tests/integration/catalogue/web/test_web_page_types.py`

**Interfaces:**
- Consumes: `kicker`, `meta_line`, `people_list`, `listen_link` (Task 1); `visible_credits` (Task 2); `issue_groups`, `IssueGroup` (Task 3); `RecordingPage.years` (Task 4).
- View passes: `people_shown`, `people_folded` (from `visible_credits(performers + composers, page.statements)`), `issues = issue_groups(page.discs, page.statements)`, `listen_orphans` = listen links (`_listen_links`) whose `disc_id` is `None` (kept so a copy without disc still shows). Drop `listen_links` otherwise.

Page order and markup (ids are test anchors):
1. `kicker("recording", "Matrix {matrix_raw}[, take {take}][ · {label}]")` — translatable pattern; uncertain matrix keeps the `title` note + visually hidden text.
2. `<h1>` title (or matrix).
3. `meta_line(people_shown)`.
4. Year line `<p class="years">`: one value → "Year {value}"; several → "Year: sources disagree." followed by "value (Source, Source)" items joined by `; `.
5. `<section aria-labelledby="h-issued">` "Issued on" with record icon in the heading: `<ol class="tracks">`, one `<li class="track">` per group: record icon mark, title link to `first` ("Label Cat. no." or "Record"), sub-line: "{n} entries" + links to `others` when any, other sides (recording icon, linked matrix + title), source names; Listen cell `listen_link(*group.listen)` when set. `listen_orphans` render as an extra row "Listen" without record.
6. `<section aria-labelledby="h-people">` "People" with person icon: `people_list(people_shown)`; if `people_folded`: `<details class="tech-details"><summary>` "%(num)s more names from one discography only" (ngettext) `</summary>{{ people_list(people_folded) }}</details>`. No performers at all → "No performers recorded." as today.
7. `<section aria-labelledby="h-sources">` "What each source says": sentence "Also written as: …" (spellings, plain mono) above the existing table (unchanged columns).
8. See also, Cite (unchanged content), matrix key line inside `<details class="tech-details">` "Technical details".
- Removed: `h-performers`, `h-composer`, `h-dates`, `h-listen`, the card head, the large chip.

- [ ] **Step 1: Update tests first.** Replace `_lists` with a helper reading `h-people`; rewrite tests that read `h-listen` to read `h-issued` (`test_no_preserved_section_but_listen_line`, `test_listen_line_without_disc_keeps_link` → orphan row, `test_listen_lines_name_their_record` → each record row has its own Listen link, de: "Anhören"); `test_recording_page_marks_links_and_headings` → `icon--person` in `h-people` heading. Add:
  - `test_issued_on_groups_same_catalogue_number`: two `slub` records, same label "Electrola" and `catalog_no="32-4827"`, same recording → one `class="track"` row in `h-issued`, text "2 entries".
  - `test_discogs_only_names_are_folded`: slub credit Gigli + discogs-only Pacetti → Gigli in `h-people` before `<details`, Pacetti inside `<details`.
  - `test_year_line_names_disagreeing_sources`: slub `date_text="[19xx]"`, discogs `year_from=1937` → "sources disagree" and "1937 (Discogs".
  - `test_restricted_listen_keeps_note` (Review Focus 5): copy with `access_note="on site only"` → note text in the issue row, no `class="listen"`.
  - `test_no_source_codes_next_to_names`: `"· slub"` not in the page.
- [ ] **Step 2: Run** `pytest tests/integration/catalogue/web/test_web_recording_page.py tests/integration/catalogue/web/test_web_page_types.py -q` → new/changed tests FAIL.
- [ ] **Step 3: Implement** view and template; add strings, run the pybabel command, translate the new German entries (Year → Jahr, "sources disagree" → "Quellen uneinig", Issued on stays as translated today, People → Personen, "more names from one discography only" → "weitere Namen nur aus einer Diskografie", Technical details → Technische Angaben).
- [ ] **Step 4: Run** the two files plus `tests/unit/catalogue/web/test_web_translations.py` → PASS.
- [ ] **Step 5: Commit** `Lead the recording page with its issues`.

### Task 6: Record page

**Files:**
- Modify: `catalogue/web/templates/disc.html`, `catalogue/web/views.py` (`disc`), `catalogue/web/model.py` (`DiscPage`)
- Modify: `messages.po` / `.mo`
- Test: `tests/integration/catalogue/web/test_web_disc_page.py`, `test_web_page_types.py`

**Interfaces:**
- Consumes: Task 1 macros; `record_layout` (unchanged, `catalogue/web/sides.py`).
- Produces: `DiscPage.listen -> tuple[str, str | None] | None`: first copy with a `listen_url` over `sources` order.

Page order and markup:
1. `kicker("record", "Label · Cat. no.")` (parts that exist), `<h1>` title, `meta_line(layout.performers + layout.composers)`, year as `<p class="years">Year …</p>` when known.
2. `<section aria-labelledby="h-sides">` heading "On this record" with recording icon: `<ol class="tracks">` per side: mark = `side` label if given, else recording icon; title linked to the recording (text without one); sub-line: matrix (`.mono`, uncertain note kept), date; side-only credits as a `.track__credits` line (same format as `meta_line`, no limit); Listen cell `listen_link(*page.listen)` on every side row when set. Side without matrix: "Matrix not given (no source names it)" as today.
3. When `layout.sides | length == 1`: `<p class="gap-note">` "The sources name no other side." Not when 0 sides (Review Focus 3).
4. `<section aria-labelledby="h-people">` "People": `people_list(layout.performers + layout.composers)`, only when non-empty.
5. `<section aria-labelledby="h-copies">` "Where to find it": `<ul class="copies">`, per (statement, copies) of `page.sources` and per copy: institution (bold), shelfmark, links `listen_link` (text variant: plain link "Listen") and "Catalogue entry" (`s.catalog_url`); no copies: today's "None known (discography, not a collection)" / "None named". Then `<details class="tech-details"><summary>Sources and IDs</summary>` with source name, entry ID (`<code>`), siglum per record.
6. Cite unchanged.
- Withdrawn and anchorless states: `kicker("record")` + h1 + note, as today.

- [ ] **Step 1: Update tests first.** `_section(html, "h-performers")` → `h-people`; `test_side_shows_only_its_own_composer` reads the side's `.track__credits`; drop `h-composer` assertions (one People section). Add:
  - `test_side_rows_have_listen_from_the_copy`: two sides, copy with listen URL on the record → two `class="listen"` links inside `h-sides`.
  - `test_several_listen_urls_first_in_rows_all_in_copies` (Review Focus 2): two copies with different URLs → rows show only the first URL; `h-copies` contains both.
  - `test_single_side_names_the_gap`: one side → "The sources name no other side."; two sides → absent.
  - `test_record_without_sides_has_no_gap_note` (Review Focus 3): statement with `matrix_raw=""`, `recording_key=None` and no side → page 200, no gap note.
  - `test_entry_id_inside_details`: external id appears after `<details` in `h-copies`.
  - `test_no_source_codes_next_to_names` for the record page.
- [ ] **Step 2: Run** `pytest tests/integration/catalogue/web/test_web_disc_page.py tests/integration/catalogue/web/test_web_page_types.py -q` → FAIL.
- [ ] **Step 3: Implement** `DiscPage.listen`, view, template; strings + pybabel (On this record → Auf diesem Tonträger, "The sources name no other side." → "Die Quellen nennen keine weitere Seite.", Where to find it → Wo zu finden, Sources and IDs → Quellen und IDs, Catalogue entry → Katalogeintrag).
- [ ] **Step 4: Run** the files plus `test_web_translations.py` → PASS; `test_record_page_terms` must pass in en and de.
- [ ] **Step 5: Commit** `Lead the record page with its sides and listen links`.

### Task 7: Person and search pages, cleanup

**Files:**
- Modify: `catalogue/web/templates/person.html`, `search.html`, `macros.html` (remove `type_label`, `credit_list` if unused), `catalogue.css` (remove rules no template uses any more: `.card__head`, `.facts`, `.fact__label` if unused, `.mx--large` only if the start page no longer uses it — it does, keep; `.side__head`, `.sides`, `.credits` if unused)
- Test: `tests/integration/catalogue/web/test_web_person_page.py`, `test_web_page_types.py`

- [ ] **Step 1: Update tests:** person page uses `class="kicker"` (no `class="card"` around the head); type label tests (`test_record_page_shows_type_label_instead_of_level_line`, `test_recording_and_person_labels_in_german`, `test_label_on_pages_without_public_statements`, `test_label_icon_is_hidden_from_screen_readers`) assert on the kicker's `type type--{kind}` link instead of `type-line`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement**: person head = `kicker("person")`, h1, life dates, categories, authorities, credited-as as plain paragraphs; search unchanged except headings inherit the new `h2`. Remove dead macros and CSS (grep templates before deleting each rule).
- [ ] **Step 4: Run** `pytest tests/unit/catalogue/web tests/integration/catalogue/web -q` → PASS.
- [ ] **Step 5: Commit** `Use the kicker on the person page and drop unused styles`.

### Task 8: Browser checks and full suite

**Files:**
- Modify: `tests/e2e/catalogue/test_web_browser.py`

- [ ] **Step 1: Update e2e tests** that relied on old markup: `test_mobile_recording_header_stays_inside_its_card` → header (kicker + h1) stays inside the viewport width at 375px; `test_mobile_listen_links_are_tall_enough` → `.listen` in track rows ≥ 44px; journeys still reach disc → recording via the side title link.
- [ ] **Step 2: Add** `test_record_page_listen_is_visible_without_scrolling_on_desktop`: 1280×800, disc fixture with listen copy → first `.track .listen` bounding box top < 800.
- [ ] **Step 3: Run** `docker compose run --rm test` (check `docker ps` for `eerc-catalogue-run-*` first) → all green; report counts.
- [ ] **Step 4: Visual check** with `docker compose up -d --build` on /en/disc/12366, /en/disc/13216, /en/recording/11275, a person page and a search, light and dark (`data-theme`), 375px and 1280px; compare with the approved mockup A.
- [ ] **Step 5: Commit** `Update browser tests for the new subpages`.
