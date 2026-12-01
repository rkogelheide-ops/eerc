# Link status: separating matrix reading from grouping — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Uncertain matrix keys no longer block a confirmed link when another source agrees by title, and the website shows question 1 (reading) as a mark on the matrix chip and question 2 (grouping) only on the recording page's source table.

**Architecture:** `catalogue/linking.py` gets one new result (`matrix_uncertain+title`) and needs each mention's source id. The web model replaces the row/page status with `matrix_uncertain` (chip mark) and a per-statement grouping verdict computed from titles. The search filter `confirmed` and the person page toggle are removed. Afterwards all recordings are relinked and the import report gets before/after counts.

**Tech Stack:** Python 3, Flask + Jinja2, Babel, PostgreSQL (psycopg), pytest (in Docker).

**Spec:** `docs/superpowers/specs/2026-11-30-catalogue-link-status-design.md`

## Global Constraints

- New method value `matrix_uncertain+title`, status `confirmed`, confidence `Decimal("0.80")`.
- Unchanged: `TITLE_THRESHOLD = 0.15`, `manual` 1.00, `matrix_exact+title` 0.95, `matrix_exact` 0.70, `matrix_uncertain` 0.40.
- "Different source" means different `source.id` (not different source record).
- Tooltip copy: EN "Reading not based on a researched label scheme", DE "Lesart nicht nach recherchiertem Labelschema".
- Source table verdicts: EN "matches the title" / "different title", DE "passt zum Titel" / "abweichender Titel".
- Person summary: EN "%(recordings)s recordings, plus %(entries)s single entries".
- `ANCHOR_ORDER` stays as is (it only reads `link_method = 'manual'`); the anchor test in `tests/integration/catalogue/test_pipeline.py` must keep passing.
- Every new UI string has a German translation in `messages.po`; `messages.mo` recompiled and committed.
- Local DB: `CATALOGUE_DATABASE_URL=postgresql://favorites_user:dev-password@localhost:5432/catalogue`.

## Decisions for the spec's open points

- **Search filter `confirmed`:** removed (checkbox, `SearchFilters.confirmed_only`, `confirmed` in `QUERY_ARGS`). With no status shown anywhere in lists, a filter on it would be invisible to the reader. Old URLs with `confirmed=1` are simply ignored.
- **Person counts:** `counts = {"recordings", "entries"}`; no `confirmed_only` parameter.
- **Entry page** (`statement_block`): the status pill goes too; the chip carries the mark. The `status_pill` macro is deleted.
- **Hand decisions** in the source table: a non-anchor row with `link_method == "manual"` shows "linked by hand" (DE "von Hand zugeordnet") instead of a title verdict.
- **Missing title** on the row or the anchor: no verdict (empty cell), since there is nothing to compare.

## Review Focus

1. Uncertain anchor with a title-matching mention from the *same* source only → anchor and that mention stay `candidate`/`matrix_uncertain`.
2. Uncertain mention whose only supporter is a withdrawn mention → stays candidate (withdrawn mentions do not support the anchor).
3. Search-result chip mark reflects the *anchor's* `matrix_uncertain`, not any statement's.
4. Recording page where the public anchor differs from the linking anchor (closed source holds the real anchor) → verdicts are computed against the shown first statement; no crash.
5. Old bookmarked `?confirmed=1` URLs on search and person pages → 200, no filter applied.

---

### Task 1: Linking rule for uncertain keys

**Files:**
- Modify: `catalogue/linking.py`
- Modify: `catalogue/importers/flow.py` (`relink_recordings`), `catalogue/renormalize.py` (`_plan` and its member query), `tests/integration/catalogue/test_pipeline.py` (LinkInput construction)
- Test: `tests/unit/catalogue/test_linking.py`

**Interfaces:**
- Produces: `LinkInput(mention_id, source_record_id, source_id, holding, title, uncertain, withdrawn, hand_confirmed)` — `source_id: int` inserted as third field. `UNCERTAIN_TITLE = LinkResult("confirmed", "matrix_uncertain+title", Decimal("0.80"))`.

- [ ] **Step 1: Update `mk` and write the failing tests**

`mk(mention_id, src=None, source=None, holding=True, ...)`: `source` defaults to `mention_id` (each mention its own source unless told otherwise).

```python
UNC_TITLE = LinkResult("confirmed", "matrix_uncertain+title", Decimal("0.80"))
UNC = LinkResult("candidate", "matrix_uncertain", Decimal("0.40"))

def test_uncertain_key_confirmed_by_other_source_with_matching_title():
    r = evaluate_recording([mk(1, source=1, uncertain=True), mk(2, source=2, holding=False, uncertain=True)])
    assert r == {1: UNC_TITLE, 2: UNC_TITLE}

def test_uncertain_key_from_same_source_stays_candidate():          # Review Focus 1
    r = evaluate_recording([mk(1, source=7, uncertain=True), mk(2, source=7, uncertain=True)])
    assert r == {1: UNC, 2: UNC}

def test_lone_uncertain_mention_stays_candidate():
    assert evaluate_recording([mk(1, uncertain=True)]) == {1: UNC}

def test_uncertain_key_with_different_title_stays_candidate():
    r = evaluate_recording([mk(1, uncertain=True, title="La mer m'a chanté"),
                            mk(2, holding=False, uncertain=True, title="Le Temps D'aimer")])
    assert r == {1: UNC, 2: UNC}

def test_uncertain_mention_against_certain_anchor():
    r = evaluate_recording([mk(1), mk(2, holding=False, uncertain=True), mk(3, holding=False, uncertain=True, title="Ave Maria")])
    assert r[1].method == "matrix_exact+title" and r[2] == UNC_TITLE and r[3] == UNC

def test_withdrawn_mention_does_not_support_uncertain_anchor():     # Review Focus 2
    r = evaluate_recording([mk(1, uncertain=True), mk(2, holding=False, uncertain=True, withdrawn=True)])
    assert r[1] == UNC

def test_hand_decision_beats_uncertain_rule():
    r = evaluate_recording([mk(1, uncertain=True), mk(2, holding=False, uncertain=True, hand_confirmed=True)])
    assert r[2].method == "manual"
```

Replace `test_uncertain_key_is_always_candidate` with the same-source test above (it encoded the old rule).

- [ ] **Step 2: Run and see them fail**

Run: `docker compose run --rm test pytest tests/unit/catalogue/test_linking.py -q`
Expected: FAIL (TypeError on the extra LinkInput field / wrong results).

- [ ] **Step 3: Implement in `catalogue/linking.py`**

Add `source_id: int` to `LinkInput`, `UNCERTAIN_TITLE`, and in `evaluate_recording`, for a non-hand mention with `uncertain`:
- if it is the anchor: `UNCERTAIN_TITLE` iff some other non-withdrawn mention has `source_id != anchor.source_id` and `title_similarity(other.title, anchor.title) >= threshold`, else `UNCERTAIN`;
- otherwise: `UNCERTAIN_TITLE` iff `anchor is not None`, `m.source_id != anchor.source_id` and `title_similarity(m.title, anchor.title) >= threshold`, else `UNCERTAIN`.
Certain keys keep today's rules. Update the module docstring.

- [ ] **Step 4: Pass `source_id` at every construction site**

`relink_recordings` and the renormalize member query select `r.source_id`; `tests/integration/catalogue/test_pipeline.py` likewise.

- [ ] **Step 5: Run unit and integration linking tests**

Run: `docker compose run --rm test pytest tests/unit/catalogue/test_linking.py tests/integration/catalogue -q -k "not web"`
Expected: all pass (adjust any integration assertion that encoded "uncertain is always candidate", keeping its intent).

- [ ] **Step 6: Commit** — `Confirm uncertain matrix keys supported by another source's title`

### Task 2: Web model and queries

**Files:**
- Modify: `catalogue/web/model.py`, `catalogue/web/queries/recordings.py`, `catalogue/web/queries/persons.py`, `catalogue/web/queries/search.py`, `catalogue/web/views.py`
- Modify: `tests/catalogue_web_data.py` (`add_statement(..., matrix_uncertain: bool = False)`)
- Test: `tests/integration/catalogue/web/test_web_recording_query.py`, `test_web_person_page.py`, `test_web_search.py`

**Interfaces:**
- Produces: `Statement.matrix_uncertain: bool`; `ListRow.matrix_uncertain: bool` (replaces `ListRow.status`); `RecordingPage.grouping(s: Statement) -> str | None` returning `None` (anchor or a missing title), `"manual"`, `"same_title"`, `"different_title"` (replaces `RecordingPage.status`); `PersonPage.counts = {"recordings": int, "entries": int}`; `get_person(conn, person_id, page=1, per_page=50)`; `SearchFilters` without `confirmed_only`.

- [ ] **Step 1: Failing tests**

```python
# test_web_recording_query.py
def test_grouping_verdicts(catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a", title="Vier Worte", matrix_uncertain=True)
    add_statement(catalogue_db, source="discogs", external_id="b", title="Vier Worte")
    add_statement(catalogue_db, source="discogs", external_id="c", title="Ave Maria")
    add_statement(catalogue_db, source="discogs", external_id="d", title="Ave Maria", link_method="manual")
    add_statement(catalogue_db, source="discogs", external_id="e", title=None)
    page = get_recording(catalogue_db, rid)
    verdicts = {s.external_id: page.grouping(s) for s in page.statements}
    # "d" is manual, so ANCHOR_ORDER makes it the anchor.
    assert page.anchor.external_id == "d"
    assert verdicts == {"d": None, "a": "different_title", "b": "different_title", "c": "same_title", "e": None}
    assert next(s for s in page.statements if s.external_id == "a").matrix_uncertain is True

def test_grouping_marks_hand_links(catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a", title="Vier Worte")
    add_statement(catalogue_db, source="discogs", external_id="m", title="Ave Maria", link_method="manual")
    add_statement(catalogue_db, source="discogs", external_id="n", title="Ave Maria", link_method="manual")
    page = get_recording(catalogue_db, rid)
    # ANCHOR_ORDER: manual first, then by record id -> m (anchor), n, a.
    assert [(s.external_id, page.grouping(s)) for s in page.statements] == [
        ("m", None), ("n", "manual"), ("a", "different_title")]
```

```python
# test_web_search.py
def test_row_carries_anchor_matrix_reading(catalogue_db):             # Review Focus 3
    rid, _ = add_statement(catalogue_db, external_id="s1", title="Lied", matrix_uncertain=True)
    add_statement(catalogue_db, source="discogs", external_id="s2", title="Lied")
    row = _search(catalogue_db, "Lied").recordings.items[0]
    assert row.recording_id == rid and row.matrix_uncertain is True and row.source_code == "dnb"

# test_web_person_page.py
# counts: {"recordings": n, "entries": m}; candidates are always listed; row.matrix_uncertain set from the anchor.
```
Remove/replace tests about `confirmed_only`, `row.status`, `page.status`, `counts["confirmed"]`, the confirmed-only empty state, and the search confirmed filter. In the person redirect test use `?page=2` instead of `confirmed=1`. Add: `web.get("/en/search?q=Lied&confirmed=1").status_code == 200` and the same for a person page (Review Focus 5).

- [ ] **Step 2: Run, see failures**

Run: `docker compose run --rm test pytest tests/integration/catalogue/web -q`

- [ ] **Step 3: Implement**

- `load_statements` selects `m.matrix_uncertain`.
- `RecordingPage.grouping`: anchor (`s is self.anchor` by `mention_id`) → None; `s.link_method == "manual"` → "manual"; either title empty → None; else `title_similarity(s.title, anchor.title) >= TITLE_THRESHOLD` → "same_title"/"different_title".
- Person SQL: drop the `confirmed` count/flag/`shown` filter, count `recordings`; `page_rows` select `m.matrix_uncertain`.
- Search: drop `confirmed` aggregation and filter; details query selects `m.matrix_uncertain`.
- Views: drop `confirmed_only` in `search()` and `person()`, `"confirmed"` from `QUERY_ARGS`.

- [ ] **Step 4: Run tests** — same command, expected PASS except template-text assertions handled in Task 3.

- [ ] **Step 5: Commit** — `Replace link status in web model with matrix reading and title verdict`

### Task 3: Templates, CSS, translations

**Files:**
- Modify: `catalogue/web/templates/macros.html`, `recording.html`, `person.html`, `search.html`, `catalogue/web/static/css/catalogue.css`, `catalogue/web/translations/de/LC_MESSAGES/messages.po` (+ `.mo`)
- Test: `tests/unit/catalogue/web/test_web_macros.py`, `tests/integration/catalogue/web/test_web_recording_page.py`, `test_web_person_page.py`

**Interfaces:**
- Consumes: Task 2's `matrix_uncertain`, `grouping`, `counts`.
- Produces: `matrix_chip(matrix_raw, label=None, size="normal", uncertain=False)` adding class `mx--uncertain`, a `title` attribute with the tooltip copy and a visually hidden copy of it.

- [ ] **Step 1: Failing tests**

```python
def test_uncertain_matrix_chip(client):
    html = _render(client, '{{ matrix_chip("XXB 8238", uncertain=True) }}{{ matrix_chip("Be 1") }}')
    assert html.count("mx--uncertain") == 1 and "Reading not based on a researched label scheme" in html
    assert "Lesart nicht nach recherchiertem Labelschema" in _render(client, '{{ matrix_chip("X 1", uncertain=True) }}', lang="de")

# recording page (de): "passt zum Titel" / "abweichender Titel" in the source table; no "Zuordnung ungeprüft"/"bestätigt".
# person page (en): "2 recordings, plus 1 single entries"; no "unconfirmed links" text; no c-status column.
```
Delete `test_matrix_chip_and_status_pill`'s pill half and `test_candidate_is_labelled`; `_row()` helper drops `status`, gains `matrix_uncertain=False`.

- [ ] **Step 2: Run, see failures** — `docker compose run --rm test pytest tests/unit/catalogue/web tests/integration/catalogue/web -q`

- [ ] **Step 3: Implement**

- `macros.html`: delete `status_pill`; `row_list` drops the Status column and passes `uncertain=row.matrix_uncertain`; `statement_block` drops the pill, chip gets `uncertain=s.matrix_uncertain`.
- `recording.html`: header pill goes, large chip gets `uncertain=anchor.matrix_uncertain`; source-table header "Status" → "Title check" (DE "Titelabgleich"); matrix cell uses `matrix_chip(s.matrix_raw, uncertain=s.matrix_uncertain)`; verdict cell from `page.grouping(s)` with the copy from Global Constraints and "linked by hand".
- `person.html`: new summary, toggle and confirmed-only empty state removed.
- `search.html`: confirmed checkbox removed.
- CSS: `.mx--uncertain { outline: 1px dashed currentColor; outline-offset: 1px; }`; remove `.pill*` rules if no longer used.
- Translations: run the extract/update, translate new entries, compile (README "Translations"); obsolete entries may stay as `#~`.

- [ ] **Step 4: Full test run** — `docker compose run --rm test` → all pass.

- [ ] **Step 5: Commit** — `Show matrix reading on the chip and title check per source`

### Task 4: Relink, figures, report

**Files:**
- Modify: `docs/catalogue-import-report.md`

- [ ] **Step 1:** Before counts are already recorded (status/method per mention: confirmed matrix_exact+title 385,230; candidate matrix_uncertain 475,168; candidate matrix_exact 13,334; none 465,310; recordings with a confirmed mention 268,167 of 684,824).
- [ ] **Step 2:** Relink all recordings: a scratchpad script calling `relink_recordings(conn, all ids)` then `commit`, run in the background (~27 min), timed.
- [ ] **Step 3:** `python -m catalogue.figures` with `CATALOGUE_DATABASE_URL` set.
- [ ] **Step 4:** Query the after counts (same queries) and add a section "Separating matrix reading from grouping" to the report: rule, before/after table per status and method, recordings with a confirmed mention, relink time.
- [ ] **Step 5:** `docker compose up -d --build catalogue` and check a recording page, a person page and a search on port 5001.
- [ ] **Step 6:** Commit `Report link counts after the uncertain-key rule`, push `feature/catalogue-review`. No PR.
