# Year Estimates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Records without a year get an estimated year from dated catalogue-number neighbours. Gate B counts these estimates; the website shows them as "ca. 1908" together with their basis.

**Architecture:** A new table `record_year_estimate` (schema-only migration 025) is filled by build step `B6` after B5, using set-based SQL over `record_issue` and the dated mentions. The gate's year queries and the website's disc rows and disc page read the table wherever a record has no year of its own.

**Tech Stack:** Python 3, PostgreSQL (psycopg 3), Flask/Jinja2, Babel, pytest.

**Spec:** `docs/superpowers/specs/2026-12-20-year-estimates-design.md`

## Global Constraints

- Issue #227; every commit names it (`Refs #227`). Project language English.
- Neighbours: public records (`PUBLIC_SQL` = `s.publishable and r.withdrawn_at is null`) with a mention whose year is one year (`year_from is not null and coalesce(year_to, year_from) = year_from`), with a `record_issue` of `kind = 'disc'` whose `catalog_key` has the same parts 1 (scope) and 2 (prefix) and a numeric part 3 (`^\d{1,12}$`) within ±100 of the record's number. Estimates never act as neighbours. A record is never its own neighbour.
- An estimate needs at least 3 neighbours with `max(year) - min(year) <= 1`. The estimate is `percentile_disc(0.5)` of the neighbour years.
- Only records that are public and have no public mention with a precise year (`dated_sql()`, span <= 2) get an estimate. If a record has several disc keys, the key with the most neighbours wins (then the lowest `record_issue.position`).
- Constants live in `rebuild/stage_b_estimates.py`: `MAX_NUMBER_DISTANCE = 100`, `MIN_NEIGHBOURS = 3`, `MAX_NEIGHBOUR_SPREAD = 1`.
- Never write `mention.year_from` / `year_to`.
- Copy: EN "ca. %(year)s"; EN "Estimated from %(n)s dated records with catalogue numbers %(lo)s–%(hi)s (%(years)s)"; DE "ca. %(year)s"; DE "Geschätzt aus %(n)s datierten Einträgen mit Katalognummern %(lo)s–%(hi)s (%(years)s)". `years` is "1907–1908", or "1908" when `year_lo = year_hi`.
- Gate detail text: `"{n} dated recordings in the period ({e} of them estimated from catalogue numbers); {u} linked recordings without an exact year"`.
- Migration 025 needs 024 (PR #226). This branch is stacked on `feature/dating-65-193`.
- Tests in a worktree: `docker compose -p eerc-dating run --rm test …`. No Docker tests while a local build runs. No full local build without the owner's OK.

## Review Focus

- A record that has an own precise year on one side and none on the other gets no estimate. Test in Task 1.
- A neighbour from a withdrawn record or an unpublishable source does not count. Test in Task 1.
- The same number under another label scope or prefix (Odeon `2830` vs Imperial `2830`) is no neighbour. Test in Task 1.
- On a disc with an own year, the list row and the disc page show that year and no "ca.". Test in Task 3.
- A work-linked mention with an own year keeps that year in the gate, even if its record also has an estimate (it cannot have one by rule; the test guards the rule). Test in Task 2.

---

### Task 1: Table and build step B6

**Files:**
- Create: `catalogue/db/migrations/025_record_year_estimate.sql`
- Create: `rebuild/stage_b_estimates.py`
- Modify: `rebuild/build.py` (`STEPS`, `steps`, import), `tests/rebuild_helpers.py` (`("b6", run_year_estimates)`), `docs/pipeline.md` (row B6)
- Test: `tests/integration/catalogue/test_year_estimates.py`

**Interfaces:**
- Produces: table `record_year_estimate(source_record_id bigint primary key references source_record(id) on delete cascade, year int not null, neighbours int not null, year_lo int not null, year_hi int not null, number_lo bigint not null, number_hi bigint not null, catalog_key text not null)`.
- Produces: `rebuild.stage_b_estimates.run_year_estimates(conn) -> dict[str, int]` returning `{"estimates": n}`.

- [ ] **Step 1: Write the failing tests.** Use the `catalogue_db` fixture. First add the helper `add_numbered_disc(conn, external_id, number, year=None, *, label="Zonophone", prefix="X", title="Vier Worte", source="discogs", withdrawn=False) -> tuple[int, int]` (record id, mention id) to `tests/catalogue_web_data.py`. It calls `add_statement(..., label=label, catalog_no=f"{prefix}-{number}", year_from=year, year_to=year, ...)` with its own `recording_key` per external id, then inserts the `record_issue` row (`kind = 'disc'`, `catalog_key = f"label:10|{prefix}|{number}|"`). In the tests below, `_disc(...)` stands for `add_numbered_disc(...)[0]`.

```python
def test_estimate_from_three_neighbours(catalogue_db):
    for i, (n, y) in enumerate([(24392, 1907), (24450, 1908), (24512, 1908)]):
        _disc(catalogue_db, f"n{i}", n, y)
    rid = _disc(catalogue_db, "t", 24428)
    assert run_year_estimates(catalogue_db) == {"estimates": 1}
    assert _estimate(catalogue_db, rid) == (1908, 3, 1907, 1908, 24392, 24512)

def test_no_estimate_with_two_neighbours_or_wide_spread(catalogue_db):
    _disc(catalogue_db, "a", 100, 1907); _disc(catalogue_db, "b", 150, 1907)
    _disc(catalogue_db, "c", 5000, 1907); _disc(catalogue_db, "d", 5050, 1909); _disc(catalogue_db, "e", 5060, 1907)
    t1, t2 = _disc(catalogue_db, "t1", 120), _disc(catalogue_db, "t2", 5040)
    run_year_estimates(catalogue_db)
    assert _estimate(catalogue_db, t1) is None and _estimate(catalogue_db, t2) is None

def test_other_prefix_and_withdrawn_records_are_no_neighbours(catalogue_db):
    _disc(catalogue_db, "a", 200, 1908, prefix="Y")
    _disc(catalogue_db, "b", 210, 1908); _disc(catalogue_db, "c", 220, 1908)
    _disc(catalogue_db, "d", 230, 1908, withdrawn=True)
    t = _disc(catalogue_db, "t", 205)
    run_year_estimates(catalogue_db)
    assert _estimate(catalogue_db, t) is None

def test_record_with_an_own_year_gets_none_and_rerun_is_stable(catalogue_db):
    for i, n in enumerate((300, 310, 320)):
        _disc(catalogue_db, f"n{i}", n, 1908)
    dated = _disc(catalogue_db, "own", 305, 1910)
    first = run_year_estimates(catalogue_db)
    assert run_year_estimates(catalogue_db) == first
    assert _estimate(catalogue_db, dated) is None
```

`_estimate(conn, record_id)` returns `(year, neighbours, year_lo, year_hi, number_lo, number_hi)` or None.

- [ ] **Step 2:** Run `docker compose -p eerc-dating run --rm test pytest tests/integration/catalogue/test_year_estimates.py`. Expected: FAIL (module or table missing).
- [ ] **Step 3:** Write migration 025. Its header follows 021/023: purpose (#227), "Schema only", "filled by build step B6".
- [ ] **Step 4:** Implement `run_year_estimates`.
  - `delete from record_year_estimate`, then one `insert … select`. CTEs:
    - `keys`: per public record, its disc keys with a numeric number;
    - `anchors`: dated keys (one-year mention, public);
    - `targets`: keys of records with no public mention passing `dated_sql()`;
    - `est`: targets joined with anchors on scope, prefix and `abs(number diff) <= MAX_NUMBER_DISTANCE` and a different record, grouped per target key, with `having count(*) >= MIN_NEIGHBOURS and max - min <= MAX_NEIGHBOUR_SPREAD`;
    - per record, `distinct on (source_record_id)` ordered by neighbours desc, then position.
  - Count neighbours as distinct anchor records.
  - Log at INFO: `B6 year estimates: <n> records`.
- [ ] **Step 5:** Register the step: `STEPS = (…, "B5", "B6", "ids", …)`, `"B6": in_schema(run_year_estimates)`, `("b6", run_year_estimates)` in `build_through`. Add a `docs/pipeline.md` row: `B6` | "year estimates from catalogue-number neighbours (#227)" | "–".
- [ ] **Step 6:** Run the new tests and `tests/rebuild/test_build.py`. Expected: PASS.
- [ ] **Step 7: Runtime.**
  - Time the step's SQL on the local `catalogue` database. Check `pg_stat_activity` first, and run it inside a transaction that is rolled back, after `set statement_timeout = '10min'`. The live schema lacks the table, so create it as a temp table with the migration's columns in the same transaction.
  - Put the seconds and the estimate count in `docs/pipeline.md` (local figure) and the PR. If it takes longer than 15 minutes, stop and report.
- [ ] **Step 8:** Commit `Add build step B6: year estimates from catalogue-number neighbours` + `Refs #227`.

### Task 2: Gate B counts estimates

**Files:**
- Modify: `catalogue/gate/checks.py` (`year_counts`, `undated_count`, new `estimated_count`, `b_checks`)
- Test: `tests/integration/catalogue/test_gate.py`

**Interfaces:**
- Consumes: `record_year_estimate`, `run_year_estimates` (Task 1).
- Produces: `estimated_count(conn, gnd: str, first: int, last: int) -> int`; `year_counts` and `undated_count` keep their signatures.

- [ ] **Step 1: Write the failing tests** (`add_numbered_disc` from Task 1 as `_disc` / `_disc_mention`; link the target with `link_work`)

```python
def test_year_counts_include_estimates(catalogue_db):
    work = add_work(catalogue_db, "Eine kleine Nachtmusik", gnd="300108508")
    for i, n in enumerate((700, 710, 720)):
        _disc(catalogue_db, f"e{i}", n, 1928, title="Other")
    rid, mid = _disc_mention(catalogue_db, "t", 705, title="Nachtmusik")   # no own year
    link_work(catalogue_db, mid, work)
    run_year_estimates(catalogue_db)
    assert ck.year_counts(catalogue_db, "300108508", 1900, 1930)[1928] == 1
    assert ck.estimated_count(catalogue_db, "300108508", 1900, 1930) == 1
    assert ck.undated_count(catalogue_db, "300108508") == 0

def test_own_year_wins_over_estimate(catalogue_db):
    # an estimate row written by hand for a record whose mention has its own year
    ...  # insert record_year_estimate(year=1925) for a record whose linked mention has year 1928
    assert ck.year_counts(catalogue_db, "300108508", 1900, 1930)[1928] == 1
    assert ck.year_counts(catalogue_db, "300108508", 1900, 1930)[1925] == 0
```

`_disc_mention(...)` is `add_numbered_disc(...)`, i.e. the (record id, mention id) pair. Write out the second test fully: a linked mention with `year=1928` and a hand-inserted `record_year_estimate` row with `year = 1925` for its record.

- [ ] **Step 2:** Run the gate tests. Expected: the new ones FAIL.
- [ ] **Step 3:** In both queries, the year per work-linked mention becomes `case when <own one year> then m.year_from else e.year end` (`left join record_year_estimate e on e.source_record_id = m.source_record_id`). `undated_count` counts mentions with neither. `estimated_count` counts recording keys counted in the window only through an estimate (no own one-year mention of that key in the window). Use the detail text from Global Constraints.
- [ ] **Step 4:** Run the gate tests. Expected: PASS, the existing year tests included.
- [ ] **Step 5:** Commit `Count estimated years in gate B` + `Refs #227`.

### Task 3: "ca." years on the website

**Files:**
- Modify: `catalogue/web/model.py`: new `@dataclass(frozen=True) class YearEstimate: year: int; neighbours: int; year_lo: int; year_hi: int; number_lo: int; number_hi: int`; `DiscRow.estimate: YearEstimate | None = None`; `DiscPage.estimate: YearEstimate | None = None`
- Modify: `catalogue/web/queries/discs.py`: new `estimates_by_disc(conn, disc_ids: list[int]) -> dict[int, YearEstimate]` (per disc, the estimate of its public records with the most neighbours, then the lowest record id); `get_disc` fills `estimate` when no statement has a year
- Modify: `catalogue/web/queries/search.py` (`disc_rows`: `estimate` for discs not in `years`)
- Modify: `catalogue/web/queries/works.py` and `persons.py` (sort year: `coalesce(min own dated year, min estimate year)` via `left join record_year_estimate e on e.source_record_id = r.id` in `_LINKS_SQL` / `PERSON_MENTIONS_SQL`)
- Modify: `catalogue/web/templates/macros.html` (new macro `year_estimate(e)`, used in the list cell when `row.year_from is none and row.estimate`), `disc.html` (year line), `static/css/catalogue.css`, `translations/de/LC_MESSAGES/messages.po/.mo`
- Test: `tests/unit/catalogue/web/` (macro rendering, if a unit test renders macros there; else integration), `tests/integration/catalogue/web/test_web_work_page.py`, `tests/integration/catalogue/web/test_web_disc_page.py` (or the existing disc page test file)

**Interfaces:**
- Consumes: `record_year_estimate` and `add_numbered_disc` (Task 1).
- Produces: `YearEstimate`, `estimates_by_disc`, macro `year_estimate(e)`, which renders `<span class="estimate" title="{{ basis }}">ca. {{ e.year }}</span><span class="visually-hidden"> ({{ basis }})</span>` with the basis text from Global Constraints.

- [ ] **Step 1: Write the failing tests**

```python
def test_work_list_shows_estimate(web, catalogue_db):
    work = add_work(catalogue_db, "Vier Worte", gnd="w-est")
    for i, n in enumerate((24392, 24450, 24512)):
        add_numbered_disc(catalogue_db, f"n{i}", n, 1908 if i else 1907, title="Other")
    _, mid = add_numbered_disc(catalogue_db, "t", 24428)
    link_work(catalogue_db, mid, work)
    run_year_estimates(catalogue_db)
    html = web.get(f"/en/work/{work}").get_data(as_text=True)
    assert "ca. 1908" in html
    assert "Estimated from 3 dated records with catalogue numbers 24392–24512 (1907–1908)" in html

def test_disc_page_shows_estimate_and_own_year_wins(web, catalogue_db):
    for i, n in enumerate((800, 810, 820)):
        add_numbered_disc(catalogue_db, f"n{i}", n, 1908, title="Other")
    est_record, _ = add_numbered_disc(catalogue_db, "t", 805)
    own_record, _ = add_numbered_disc(catalogue_db, "o", 815, 1911)
    run_year_estimates(catalogue_db)
    assert "Year ca. 1908" in _year_line(web, disc_of(catalogue_db, est_record))
    line = _year_line(web, disc_of(catalogue_db, own_record))
    assert "1911" in line and "ca." not in line
```

`disc_of(conn, record_id)` reads `source_record.disc_id`. These tests need records with discs, so check how the existing disc page tests give records a `disc_id` and use the same helper. `_year_line` cuts `class="years"` … `</p>`.

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement the model, `estimates_by_disc`, `disc_rows`, `get_disc`, the sort year, the macro, `disc.html` (`{{ _("Year") }} {{ year_estimate(page.estimate) }}` when there is no own year), the CSS (`.estimate` muted, `cursor: help`), the German strings and the compiled `.mo`.
- [ ] **Step 4:** Run `tests/unit/catalogue/web` and the integration tests for the work, person, search and disc pages. Expected: PASS (translations test included).
- [ ] **Step 5:** Commit `Show estimated years as "ca." on lists and the disc page` + `Refs #227`.

### Task 4: Wrap up

- [ ] **Step 1:** Run the full suite: `docker compose -p eerc-dating run --rm test > <workspace>/suite.log`. Expected: only the failures known on `main`.
- [ ] **Step 2:** Run the final whole-branch review (fresh reviewer), fix the Critical and Important findings, then push and open a PR (`Refs #227`). The PR names the spec, the B6 runtime, the measured gate effect, and that it is stacked on #226.
- [ ] **Step 3:** Comment on #227 with what was built and that the data comes with the next build (owner's OK). Post the gate B numbers on #227 and #100 after that build.
