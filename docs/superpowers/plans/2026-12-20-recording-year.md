# Recording Year Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every recording gets one year from its confirmed public mentions (earliest precise year). Work, person and search lists show it, marked as derived, for discs without an own year, and gate B counts recordings by it.

**Architecture:** Three new columns on `recording` (schema-only migration). A new build step `B7` after B6 fills them with one set-based update (after B6, year estimates, #227). The website's disc rows and gate B read the columns. `mention.year_from` stays untouched, so merges (B4) and disc candidates (B5) never see a derived year.

**Tech Stack:** Python 3, PostgreSQL (psycopg 3), Flask/Jinja2, Babel, pytest.

**Spec:** `docs/superpowers/specs/2026-12-20-recording-year-design.md` (with its addendum of 2026-12-21: own year, then recording year, then estimate)

## Global Constraints

- Issue #129; every commit names it (`Refs #129`). Project language English.
- Precise year = `catalogue.clean.precise_years(year_from, year_to)` (span <= `MAX_YEAR_SPAN` = 2); in SQL `catalogue.web.queries.search.dated_sql(alias)`.
- Only mentions with `link_status = 'confirmed'` give or receive the recording year.
- Only public mentions count: `catalogue.web.queries.common.PUBLIC_SQL` (`s.publishable and r.withdrawn_at is null`).
- Earliest `year_from` wins; ties by `catalogue.web.queries.recordings.ANCHOR_ORDER`.
- Never write `mention.year_from` / `year_to` from this step.
- Migration is schema only and numbered `026`. The branch stacks on `feature/year-estimates-227` (PR #231: migration 025, step B6, estimates in gate B and the lists).
- Order of years (spec addendum): own year, then recording year (#129), then estimate (#227). Gate B counts one-year dates only at each level.
- Marker copy: EN "Year from another entry for this recording (%(source)s)", DE "Jahr aus einem anderen Eintrag dieser Aufnahme (%(source)s)".
- Tests in a worktree: `docker compose -p eerc-<worktree> run --rm test`; no Docker test run while a local build runs.
- No full local build without the owner's OK.

## Review Focus

- A recording whose only dated mention is a `candidate` (title differs from the anchor) gets no year. Test in Task 1.
- A recording whose dated mention belongs to a withdrawn record or an unpublishable source gets no year. Test in Task 1.
- Running B7 twice (a resumed build) gives the same result. Test in Task 1.
- A disc with an own precise year on any of its public mentions shows that year without a marker, even if a recording year is earlier. Test in Task 3.
- A recording year that is a range (1907-1909) shows as a range and does not count in gate B's one-year curve. Tests in Task 2 and Task 3.

---

### Task 0: Measure the gain on build 15 (no code)

- [ ] **Step 1:** After build 15 is done, check `pg_stat_activity` on the local `catalogue` database. If another long query runs, ask the owner.
- [ ] **Step 2:** For the four B works (GND 300166273, 300122284, 300187750, 300108508), use `set statement_timeout = '60s'` and read-only queries. Count:
  - the recordings that `ck.year_counts` counts today;
  - the extra recordings that would get a one-year date: work-linked confirmed mention without an own one-year date, and another confirmed public mention of the same recording with a one-year date (earliest wins);
  - the resulting curve per year in the check's window.
- [ ] **Step 3:** Post the numbers as a comment on #129, with 5 real example rows: recording id, years per source, derived year. If the gain on B1/B3 is near zero, stop and report to the owner before Task 1.

### Task 1: Schema and build step B7

**Files:**
- Create: `catalogue/db/migrations/026_recording_year.sql`
- Create: `rebuild/stage_b_years.py`
- Modify: `rebuild/build.py` (`STEPS`, `steps` dict, import)
- Modify: `tests/rebuild_helpers.py:63-65` (add `("b7", run_recording_years)`)
- Modify: `docs/pipeline.md` (step table: row `B7` after `B6`)
- Test: `tests/integration/catalogue/test_recording_years.py`

**Interfaces:**
- Produces: columns `recording.year_from int`, `recording.year_to int`, `recording.year_mention_id bigint references mention(id) on delete set null`. A filled recording always has `year_to` set (`= year_from` for one year).
- Produces: `rebuild.stage_b_years.run_recording_years(conn) -> dict[str, int]` returning `{"recording_years": n_recordings_with_year, "derived_only": n}`. `derived_only` counts recordings with at least one confirmed public mention that has no precise year of its own.

- [ ] **Step 1: Write the failing tests** (`catalogue_db` fixture; `add_statement` from `tests/catalogue_web_data.py`, default `link_status="confirmed"`)

```python
def test_earliest_precise_year_of_confirmed_mentions(catalogue_db):
    rid, _ = add_statement(catalogue_db, source="bnf", external_id="a", year_from=1943, year_to=1943)
    _, early = add_statement(catalogue_db, source="dnb", external_id="b", year_from=1938, year_to=1938)
    add_statement(catalogue_db, source="discogs", external_id="c")                         # no year
    add_statement(catalogue_db, source="slub", external_id="d", year_from=1900, year_to=1999)  # vague
    run_recording_years(catalogue_db)
    assert _year(catalogue_db, rid) == (1938, 1938, early)

def test_candidate_gives_no_year(catalogue_db):
    rid, _ = add_statement(catalogue_db, source="dnb", external_id="a")
    add_statement(catalogue_db, source="bnf", external_id="b", year_from=1907, link_status="candidate")
    run_recording_years(catalogue_db)
    assert _year(catalogue_db, rid) == (None, None, None)

def test_withdrawn_record_gives_no_year(catalogue_db):
    rid, _ = add_statement(catalogue_db, source="dnb", external_id="a")
    add_statement(catalogue_db, source="bnf", external_id="b", year_from=1907, withdrawn=True)
    run_recording_years(catalogue_db)
    assert _year(catalogue_db, rid) == (None, None, None)

def test_range_is_kept_as_range_and_rerun_is_stable(catalogue_db):
    rid, m = add_statement(catalogue_db, source="dnb", external_id="a", year_from=1907, year_to=1909)
    first = run_recording_years(catalogue_db)
    assert run_recording_years(catalogue_db) == first
    assert _year(catalogue_db, rid) == (1907, 1909, m)

def test_mention_years_are_not_written(catalogue_db):
    add_statement(catalogue_db, source="dnb", external_id="a", year_from=1907)
    _, bare = add_statement(catalogue_db, source="bnf", external_id="b")
    run_recording_years(catalogue_db)
    assert catalogue_db.execute("select year_from from mention where id = %s", (bare,)).fetchone()["year_from"] is None
```

`_year(conn, rid)` is a test helper: `select year_from, year_to, year_mention_id from recording where id = %s`.

- [ ] **Step 2:** Run `docker compose -p eerc-<worktree> run --rm test pytest tests/integration/catalogue/test_recording_years.py`. Expected: FAIL (no module / no column).
- [ ] **Step 3:** Write migration 026 (header comment in the style of 021/023: what it is for, "Schema only", "filled by build step B7").
- [ ] **Step 4:** Implement `run_recording_years`. First reset all three columns to null. Then one `update recording ... from (select distinct on (m.recording_id) ...)` over confirmed public mentions with `dated_sql()`, `order by m.recording_id, m.year_from, <ANCHOR_ORDER>`, setting `year_to = coalesce(m.year_to, m.year_from)`. Log both counts at INFO as `B7 recording years: <n> recordings, <k> with a derived year`.
- [ ] **Step 5:** Register the step: `STEPS = (..., "B6", "B7", "ids", ...)`, `"B7": in_schema(run_recording_years)`, `("b7", run_recording_years)` in `build_through`. Add a `B7` row to `docs/pipeline.md` ("recording years from confirmed mentions, earliest precise year (#129)", runtime "–" until measured).
- [ ] **Step 6:** Run the new tests plus `tests/rebuild/test_build.py`. Expected: PASS.
- [ ] **Step 7: Runtime.** On the local `catalogue` database (build 15 data; check `pg_stat_activity` first): in one transaction, add the three columns as migration 026 does, run `run_recording_years`, time it, then `rollback`. Put the seconds in the `docs/pipeline.md` row, the PR and a comment on #129.
- [ ] **Step 8:** Commit `Add build step B7: recording year from confirmed mentions` + `Refs #129`.

### Task 2: Gate B counts by recording year

**Files:**
- Modify: `catalogue/gate/checks.py` (`year_counts`, `undated_count`, `b_checks`)
- Test: `tests/integration/catalogue/test_gate.py`

**Interfaces:**
- Consumes: `recording.year_from/year_to` (Task 1), `run_recording_years` for test setup.
- Produces: `year_counts(conn, gnd, first, last) -> dict[int, int]` (unchanged signature), `derived_count(conn, gnd, first, last) -> int`; `estimated_count` and `undated_count` (from #231) follow the new order.

- [ ] **Step 1: Write the failing tests**

```python
def test_year_counts_use_the_recording_year(catalogue_db):
    work = add_work(catalogue_db, "Eine kleine Nachtmusik", gnd="300108508")
    _, linked = add_statement(catalogue_db, source="dnb", external_id="w1", title="Nachtmusik")   # no own year
    link_work(catalogue_db, linked, work)
    add_statement(catalogue_db, source="bnf", external_id="w2", title="Nachtmusik", year_from=1928)  # not linked
    run_recording_years(catalogue_db)
    assert ck.year_counts(catalogue_db, "300108508", 1900, 1930)[1928] == 1
    assert ck.derived_count(catalogue_db, "300108508", 1900, 1930) == 1
    assert ck.undated_count(catalogue_db, "300108508") == 0

def test_recording_year_range_does_not_count(catalogue_db):
    work = add_work(catalogue_db, "Eine kleine Nachtmusik", gnd="300108508")
    _, linked = add_statement(catalogue_db, source="dnb", external_id="w3", title="Nachtmusik")
    link_work(catalogue_db, linked, work)
    add_statement(catalogue_db, source="bnf", external_id="w4", title="Nachtmusik", year_from=1927, year_to=1929)
    run_recording_years(catalogue_db)
    assert sum(ck.year_counts(catalogue_db, "300108508", 1900, 1930).values()) == 0
```

Add two order tests: a side with an own one-year date counts in it even if the recording year is earlier (own 1910, other mention 1907 → counted in 1910, not 1907); and a one-year recording year beats the side's estimate (`add_numbered_disc` neighbours for 1912, recording year 1907 → counted in 1907, `estimated_count` 0, `derived_count` 1).

The existing year and estimate tests must still pass. Their recordings have no recording year until B7 runs, so the mention's own year or the estimate counts.

- [ ] **Step 2:** Run the gate tests. Expected: the new ones FAIL.
- [ ] **Step 3:** In `_SIDE_YEARS` (#231), add per side the recording year `ry` when the side is confirmed and the recording's year is one year (`left join recording rec on rec.id = m.recording_id`). A key `k` without an own one-year date on any side takes `ry` (min over its sides) before the estimate; a side counts `estimated` only when `k` has neither. `derived_count` counts the keys dated in the window through `ry` only (no own one-year date in the window). In `b_checks`, change the detail text to `"{n} dated recordings in the period ({d} through another entry of the recording, {e} estimated from catalogue numbers); {u} linked recordings without an exact year"`.
- [ ] **Step 4:** Run the gate tests. Expected: PASS.
- [ ] **Step 5:** Commit `Count gate B by recording year` + `Refs #129`.

### Task 3: Derived year in disc lists

**Files:**
- Modify: `catalogue/web/model.py` (`DiscRow`: add `year_source: str | None = None`, docstring)
- Modify: `catalogue/web/queries/search.py` (`disc_rows`)
- Modify: `catalogue/web/queries/works.py` (`_LINKS_SQL`, `WORK_PAGE_SQL` sort year)
- Modify: `catalogue/web/queries/persons.py` (`PERSON_MENTIONS_SQL`, `PERSON_PAGE_SQL` sort year)
- Modify: `catalogue/web/templates/macros.html:141` (marker after `year_span`)
- Modify: `catalogue/web/static/css/catalogue.css` (`.derived` marker: muted, no underline)
- Modify: `catalogue/web/translations/de/LC_MESSAGES/messages.po` / `.mo` (marker string; compile as README "Translations")
- Test: `tests/integration/catalogue/web/test_web_work_page.py`, `tests/integration/catalogue/web/test_web_person_page.py` (or the existing person page test file)

**Interfaces:**
- Consumes: `recording.year_from/year_to/year_mention_id` (Task 1).
- Produces: `DiscRow.year_source`: the source name (`source.name`) of the recording year's mention when the row's year is derived, else None.

- [ ] **Step 1: Write the failing tests** (work page; the person page gets one analogous test)

```python
def test_work_list_shows_derived_year_with_marker(web, catalogue_db):
    work = add_work(catalogue_db, "Vier Worte", gnd="w-derived")
    _, m = add_statement(catalogue_db, source="dnb", external_id="d1")                    # no own year
    link_work(catalogue_db, m, work)
    add_statement(catalogue_db, source="discogs", external_id="d2", year_from=1907)       # other disc, same recording
    run_recording_years(catalogue_db)
    row = _row_of(web, work, "d1")          # the <tr> of disc d1 on the work page
    assert "1907" in row and "Year from another entry for this recording (Discogs)" in row

def test_own_year_wins_over_earlier_recording_year(web, catalogue_db):
    work = add_work(catalogue_db, "Vier Worte", gnd="w-own")
    _, m = add_statement(catalogue_db, source="dnb", external_id="o1", year_from=1910)
    link_work(catalogue_db, m, work)
    add_statement(catalogue_db, source="discogs", external_id="o2", year_from=1907)
    run_recording_years(catalogue_db)
    row = _row_of(web, work, "o1")
    assert "1910" in row and "another entry" not in row
```

Write `_row_of` in the test file. It cuts the `<tr>` whose disc link points to the disc of that external id, the same way the existing tests in that file cut page parts.

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** In `disc_rows`, for the discs without an own year (not in `years`), read the earliest recording year (before #231's estimates, which then go only to discs without either) over the disc's confirmed public mentions. Use `distinct on (r.disc_id)`, order by `rec.year_from`, then `ANCHOR_ORDER`. Join `recording rec`, the year mention's record and its source for `source.name`. Pass `year_from`, `year_to` (None when equal to year_from, as `DiscRow` expects) and `year_source`.
- [ ] **Step 4:** Sort by the same year. In `_LINKS_SQL` and `PERSON_MENTIONS_SQL`, add `rec.year_from rec_year` (`left join recording rec on rec.id = m.recording_id and m.link_status = 'confirmed'`). In `per_disc`, compute `coalesce(min(year_from) filter (where dated), min(rec_year), min(est_year)) year_from` (#231 already has own and estimate).
- [ ] **Step 5:** In `macros.html` (the year cell from #231 shows the estimate when `row.year_from` is none), after `year_span(...)`, when `row.year_source` is set: `<span class="derived" title="{{ text }}" aria-hidden="true">*</span><span class="visually-hidden">{{ text }}</span>`, with `text = _("Year from another entry for this recording (%(source)s)", source=row.year_source)`. Add the German string and compile `.mo`.
- [ ] **Step 6:** Run the web unit tests (`tests/unit/catalogue/web`) and the integration tests for the work, person and search pages. Expected: PASS (translations test included).
- [ ] **Step 7:** Commit `Show the recording year in disc lists, marked as derived` + `Refs #129`.

### Task 4: Wrap up

- [ ] **Step 1:** Run the full suite: `docker compose -p eerc-<worktree> run --rm test`. Expected: only the failures known on `main`.
- [ ] **Step 2:** Push, then open a PR with `Refs #129`, the spec link, the B7 runtime and Task 0's numbers. Mention that the effect reaches the data with the next build (owner's OK needed).
- [ ] **Step 3:** After the next build, take a sample of 20 derived years for the owner's check (recording id, years per source, derived year, source of the year) and post it on #129. Ask the owner whether the issue's "Done when" is met.
