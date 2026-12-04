# Page Type Markers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the level lines with a type label (symbol + word) and repeat the type symbol on links and list headings.

**Architecture:** Two Jinja macros in `macros.html` (`type_icon`, `type_label`), CSS in `catalogue.css`, a glossary section on the sources page, German strings in `messages.po`.

**Tech Stack:** Flask/Jinja2, Flask-Babel, plain CSS, inline SVG.

**Spec:** `docs/superpowers/specs/2026-12-04-page-type-markers-design.md`

## Global Constraints

- Kinds and words: `person` Person/Person, `record` Record/Tonträger, `recording` Recording/Aufnahme (never "disc"/"Platte" in visible copy).
- Icons: inline SVG, `aria-hidden="true"`, `fill`/`stroke` `currentColor`, 1em square.
- Colours: person teal, record = existing `--accent`, recording plum; light and dark values; text contrast at least 4.5:1 on `--surface` and `--bg`.
- German copy kept in step (du, voice guide `.agents/product-marketing.md`); compile with the README "Translations" command.
- Tests: `docker compose run --rm test python -m pytest tests/integration/catalogue/web -q`.

## Review Focus

- Pages without an anchor (withdrawn record, recording without public statements) still show the label.
- Dark mode: type colours readable (contrast check of the chosen values).
- Screen readers: the label reads as the word only, the icon is hidden.
- German pages show Tonträger/Aufnahme/Person and the glossary in German.
- The label link lands on the glossary entry (`/<lang>/sources#term-<kind>`).

---

### Task 1: Type label replaces the level line; glossary

**Files:**
- Modify: `catalogue/web/templates/macros.html`, `disc.html`, `recording.html`, `person.html`, `sources.html`
- Modify: `catalogue/web/static/css/catalogue.css` (`.level` goes, `.type*` and `--t-*` vars come)
- Modify: `catalogue/web/translations/de/LC_MESSAGES/messages.po` (+ compiled `.mo`)
- Test: `tests/integration/catalogue/web/test_web_page_types.py` (new); remove the level-line asserts in `test_web_disc_page.py::test_record_page_level_line_and_terms` and `test_web_recording_page.py::test_recording_level_line` (keep the "no disc/Platte" check)

**Interfaces:**
- Produces: `type_icon(kind)` → `<svg class="icon icon--{kind}" aria-hidden="true">…</svg>`; `type_label(kind)` → `<a class="type type--{kind}" href="{sources}#term-{kind}">{icon} {word}</a>`; CSS class `type-icon--{kind}` colours an icon in other contexts.

- [ ] **Step 1: Failing tests** in `test_web_page_types.py`:
  - record page (en): contains `class="type type--record"`, the word "Record" inside it, `href="/en/sources#term-record"`, no `class="level"`, no "Each side holds".
  - recording page (de): `type--recording` with "Aufnahme"; person page (de): `type--person` with "Person".
  - withdrawn record page and recording without public statements still contain `type--record` / `type--recording`.
  - sources page (en and de) has `id="term-record"`, `id="term-recording"`, `id="term-person"`; the record entry names discs and cylinders and does not mention sides.
  - every `<svg` in the label has `aria-hidden="true"`.
- [ ] **Step 2:** Run, expect FAIL.
- [ ] **Step 3:** Implement macros, put `type_label(...)` above each `<h1>` (all branches), delete the three `.level` lines and the `.level` CSS rule, add the glossary `<h2>` section with three `<dl>` entries (ids `term-*`) to `sources.html`, add colour vars (light + dark blocks) and `.type` style (display font, small caps/uppercase, letter-spacing as the `h2` style, colour per kind). Update German strings and compile.
- [ ] **Step 4:** Run the web tests, expect PASS.
- [ ] **Step 5:** Commit `Show the page type as a label instead of a level line`.

### Task 2: Type symbols on links and list headings

**Files:**
- Modify: `disc.html` (headings Performers, Composer / text with person icon; Sides with recording icon), `recording.html` (headings Performers, Composer / text, See also; inline record icon before the record link and recording icon before other sides in "Issued on"; record icon before the record links in "Listen" and the sources table), `person.html` (Records heading: record icon), `search.html` (Persons heading: person icon; record table heading: record icon)
- Test: `tests/integration/catalogue/web/test_web_page_types.py`

**Interfaces:**
- Consumes: `type_icon(kind)` from Task 1.

- [ ] **Step 1: Failing tests:** recording page: the `h-issued` section has an `icon--record` before the record link; `h-performers` heading contains `icon--person`; record page `h-sides` heading contains `icon--recording`; search page persons heading contains `icon--person`; person page `h-discs` heading contains `icon--record`. Credit list items (`ul.credits li`) contain no `<svg` (heading only).
- [ ] **Step 2:** Run, expect FAIL.
- [ ] **Step 3:** Add the icons as listed in Files.
- [ ] **Step 4:** Run the web tests, expect PASS; check one record, recording, person and search page on http://localhost:5001 in light and dark mode.
- [ ] **Step 5:** Commit `Mark links and lists with the page type symbol`.

### After both tasks

One fresh reviewer on the whole branch (owner preference for UI work), then PR on top of #38.
