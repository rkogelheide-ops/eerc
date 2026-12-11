# Works on the Website Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show the work level on the website: work page, works on recording and person pages, search by work title.

**Architecture:** Server-rendered Flask + Jinja like the other pages. A new query module `catalogue/web/queries/works.py` holds every work query; data objects go into `catalogue/web/model.py`; the disc list reuses `disc_rows` / `row_list` with two optional per-disc marks (group, weak). Search gets a works block (like persons) and a work-title hit branch in the existing union.

**Tech Stack:** Python 3, Flask, Jinja2, Flask-Babel, psycopg (dict rows), PostgreSQL with pg_trgm, pytest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-11-works-website-design.md` (issue #69). Read it before any task.

## Global Constraints

- Public data only: every query that reaches mentions filters with `PUBLIC_SQL` (`catalogue/web/queries/common.py`); `mention_work.status = 'rejected'` is never shown or counted.
- A link's work id is resolved through `work_redirect` wherever links are read (`RESOLVED` in `catalogue/works/build.py:45` shows the pattern); in practice build rewrites links, so a plain join is acceptable but the work page itself must 301 from a redirected id.
- Weak methods: `WEAK_METHODS = ("title_only", "parent_only")`, defined once in `catalogue/web/queries/works.py`.
- Group order of the work page: `original`, `translation`, `contained_in` (`title_kind`; null counts as `original`).
- Counts shown are public **discs** (distinct `source_record.disc_id`), never mentions.
- All new UI strings in English in code/templates, German in `catalogue/web/translations/de/LC_MESSAGES/messages.po`, `.mo` compiled and committed (README "Translations"). Titles and names from data are never translated.
- No migration unless a timing target in Task 6 is missed; then a schema-only migration `015_*.sql` with the index only.
- Timing targets on the local full DB (Task 6): `get_work` Carmen (GND work `342903` locally, look up by title) < 1000 ms; person page works for Verdi < 1000 ms; `search` "liebe" at most 500 ms slower than on `main`.
- Commits name the issue: last line before the co-author line `Refs #69`.
- Tests: `docker compose run --rm test pytest <path> -q`. In a worktree use `docker compose -p eerc-<worktree> run --rm test ...`. Do not run test suites while a container `eerc-catalogue-run-*` is running.

## Review Focus

1. A work whose only links are `rejected` or on closed/withdrawn sources: page renders with "No published record is linked to this work yet", parts still listed. Test in Task 1.
2. A disc whose sides link to the same work twice (both sides, `side_uncertain`): counted once, group = best kind, weak only if all links weak. Test in Task 1.
3. Work redirect chains and cycles: 301 to the final work; a cycle gives 404 (as `resolve_id` does). Test in Task 2.
4. Recording with a work linked both certain and side-uncertain on different statements: shown only in the "Work" line. Test in Task 3.
5. Search input with only punctuation or one-letter words: works block empty, no SQL error, no work branch. Test in Task 5.

---

## File Structure

- Create `catalogue/web/queries/works.py`: `get_work`, `recording_works`, `person_works`, `search_works`, `work_hit_branch`, constants.
- Modify `catalogue/web/model.py`: `WorkRef`, `WorkPart`, `WorkCount`, `WorkHit`, `WorkPage`; `DiscRow` gains `group`, `weak`; `PersonPage` gains `works`; `SearchResults` gains `works`; `RecordingPage` unchanged (works passed separately).
- Modify `catalogue/web/queries/search.py`: `disc_rows` gains `marks`; work branch + works block; `RANK_WORK`.
- Modify `catalogue/web/queries/common.py`: `work_redirect` in `REDIRECT_TABLES`.
- Modify `catalogue/web/queries/persons.py`: fill `PersonPage.works`.
- Modify `catalogue/web/views.py`: routes `work_neutral`, `work`; recording and search views pass works.
- Create `catalogue/web/templates/work.html`; modify `macros.html` (`type_icon`/`kicker` kind `work`, `row_list` group headings + weak mark, `work_line` macro), `recording.html`, `person.html`, `search.html`, `sources.html` (glossary `term-work`), CSS in `catalogue/web/static/css/` for the weak mark if needed.
- Tests: `tests/catalogue_web_data.py` (helpers `add_work`, `link_work`, `add_part`), `tests/integration/catalogue/web/test_web_work_page.py`, additions to `test_web_recording_page.py`, `test_web_person_page.py`, `test_web_search.py`, `tests/e2e/catalogue/test_web_browser.py`, `catalogue/web/perfcheck.py`.

---

### Task 1: Work page query

**Files:**
- Create: `catalogue/web/queries/works.py`
- Modify: `catalogue/web/model.py`, `catalogue/web/queries/search.py` (`disc_rows`), `catalogue/web/queries/common.py`
- Modify: `tests/catalogue_web_data.py`
- Test: `tests/integration/catalogue/web/test_web_work_page.py`

**Interfaces:**
- Produces (test helpers, `tests/catalogue_web_data.py`):
  - `add_work(conn, title, *, origin="gnd", gnd=None, composer_person_id=None, composer_text=None, work_type=None, catalogue_no=None, titles=()) -> int` — `status` 'authority' for gnd else 'candidate'; `work_key` set for local works (`f"x|{title}"`); writes a `preferred` `work_title` row plus `titles` as `(title, kind)` pairs (`normalized` = `catalogue.works.text.normalize(title)`, `source` 'test').
  - `link_work(conn, mention_id, work_id, *, method="composer_exact", title_kind="original", status="candidate", side_uncertain=False) -> None` (`build_version` 'test').
  - `add_part(conn, child_id, parent_id) -> None` (`part_of`, status 'confirmed', method 'test').
- Produces (`model.py`):
  - `WorkRef(id: int, title: str, composer: str | None, composer_person_id: int | None, parent_id: int | None = None, parent_title: str | None = None, weak: bool = False)`
  - `WorkPart(id: int, title: str, discs: int)` — `discs` 0 means "parts only".
  - `WorkPage(id, title, work_type, catalogue_no, origin, gnd, composer: str | None, composer_person_id: int | None, composer_name_source: str | None, also_known_as: tuple[str, ...], part_of: tuple[WorkRef, ...], parts: tuple[WorkPart, ...], rows: Page, groups: tuple[str, ...])` — `part_of` from the direct parent upwards; `groups` the kinds present over the whole list (template shows sub-headings only if more than one).
  - `DiscRow` gains `group: str | None = None`, `weak: bool = False` (defaults keep other callers unchanged).
- Produces (`search.py`): `disc_rows(conn, rows, categories=None, marks: dict[int, tuple[str, bool]] | None = None)` — `marks[disc_id] = (group, weak)`.
- Produces (`works.py`): `WEAK_METHODS`, `GROUP_ORDER = ("original", "translation", "contained_in")`, `get_work(conn, work_id: int, page: int = 1, per_page: int = 50) -> WorkPage | None` (None when no such work row; redirects handled by the view).
- Produces (`common.py`): `"work_redirect"` added to `REDIRECT_TABLES`.

- [ ] **Step 1: Write the failing tests** in `test_web_work_page.py` (statements via `add_statement`, which returns `(recording_id, mention_id)`):

```python
def test_work_lists_public_discs_grouped_by_kind(catalogue_db):
    w = add_work(catalogue_db, "O mio babbino caro", titles=(("O mein teures Väterchen", "variant"),))
    _, m1 = add_statement(catalogue_db, external_id="a", matrix_raw="Be 1", recording_key="lindstrom|BE|1|", year_from=1920)
    _, m2 = add_statement(catalogue_db, external_id="b", matrix_raw="Be 2", recording_key="lindstrom|BE|2|", year_from=1910)
    link_work(catalogue_db, m1, w)
    link_work(catalogue_db, m2, w, title_kind="translation")
    page = get_work(catalogue_db, w)
    assert [(r.disc_id, r.group) for r in page.rows.items] == [
        (disc_of(catalogue_db, "dnb", "a"), "original"), (disc_of(catalogue_db, "dnb", "b"), "translation")]
    assert page.groups == ("original", "translation") and page.rows.total == 2
    assert page.also_known_as == ("O mein teures Väterchen",)

def test_disc_counted_once_best_kind_weak_only_if_all_weak(catalogue_db):
    # one record, two sides (same external_id) both linked: one translation/title_only, one original/composer_exact
    ...
    assert page.rows.total == 1 and page.rows.items[0].group == "original" and page.rows.items[0].weak is False

def test_weak_disc_marked(catalogue_db):   # only a title_only link -> weak True

def test_rejected_closed_and_withdrawn_not_shown(catalogue_db):
    # rejected link, closed_source statement, withdrawn statement -> rows.total == 0, page not None

def test_parts_with_counts_and_parts_only_child(catalogue_db):
    # opera <- act (no own link) <- aria (1 linked disc); opera <- overture (1 disc); opera <- empty child
    assert [(p.title, p.discs) for p in get_work(conn, opera).parts] == [("Overture", 1), ("Act 1", 0)]
    # aria page: part_of chain
    assert [r.title for r in get_work(conn, aria).part_of] == ["Act 1", "Opera"]

def test_paging_runs_over_groups(catalogue_db):
    # 3 original + 2 translation discs, per_page=2 -> page 2 items groups == ["original", "translation"]

def test_unknown_work_is_none(catalogue_db):
    assert get_work(catalogue_db, 999999) is None
```

Fill the `...` bodies with the same helpers; each test asserts exactly what its name says.

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/catalogue/web/test_web_work_page.py -q` — Expected: FAIL (import error `get_work` / helpers missing).

- [ ] **Step 3: Implement** helpers, model fields, `disc_rows(marks=...)`, `REDIRECT_TABLES`, and `get_work` in `works.py`.
  - One SQL statement for the list, modelled on `PERSON_PAGE_SQL` (`queries/persons.py`): public mentions linked to the work (not rejected) → per disc: best kind (`min(array_position(GROUP_ORDER, coalesce(title_kind,'original')))`), `bool_and(method = any(WEAK_METHODS))` weak, anchor by `ANCHOR_ORDER`, dated year; order by group rank, year nulls last, matrix, record id, disc id; page clamped like the person page. Then `disc_rows(conn, rows, marks=...)`.
  - Parts: recursive CTE over `work_relation` (`type = 'part_of'`, depth ≤ 5) below each child; keep a child if it or a descendant has a public, non-rejected link; `discs` = direct public disc count. Order `discs desc, title`.
  - `part_of`: walk parents upwards, depth ≤ 5, cycle-safe.
  - `also_known_as`: distinct `work_title.title` of the work (all kinds), without the shown title, in `kind, title` order.
  - Composer: `person.name`/`name_source` when `composer_person_id`, else `composer_text`.

- [ ] **Step 4: Run** the test file again — Expected: PASS. Then `docker compose run --rm test pytest tests/integration/catalogue/web -q` — Expected: PASS (disc_rows callers unchanged).

- [ ] **Step 5: Commit** `git add catalogue/web tests && git commit -m "Add work page query" -m "Refs #69"` (with co-author line).

---

### Task 2: Work page route and template

**Files:**
- Modify: `catalogue/web/views.py`, `catalogue/web/templates/macros.html`, `catalogue/web/templates/sources.html`, CSS under `catalogue/web/static/css/`, `messages.po`/`.mo`
- Create: `catalogue/web/templates/work.html`
- Test: `tests/integration/catalogue/web/test_web_work_page.py`, `tests/unit/catalogue/web/test_web_translations.py` (existing, must stay green)

**Interfaces:**
- Consumes: `get_work`, `WorkPage`, `resolve_id(conn, "work_redirect", id)`.
- Produces: endpoints `views.work_neutral` (`/work/<int:id>`, 302 to visitor language) and `views.work` (`/<lang>/work/<int:id>`); macro kind `"work"` for `type_icon` and `kicker` (word "Work"); glossary `<dt id="term-work">` on the sources page; `row_list` renders a group sub-heading row when `row.group` changes and more than one group is on the page's list (passed as parameter `groups`), and a weak mark on rows with `row.weak`.

- [ ] **Step 1: Write the failing tests** (Flask client `web`):

```python
def test_work_page_renders(web, catalogue_db):
    # GND work with composer person "Puccini, Giacomo", one linked disc, one translation disc
    html = web.get(f"/en/work/{w}").get_data(as_text=True)
    assert "O mio babbino caro" in html and "https://d-nb.info/gnd/300122241" in html
    assert f'href="/en/person/{pid}"' in html and "Translated title" in html
    assert "made automatically" in html            # the page note

def test_local_work_labelled_without_gnd_link(web, catalogue_db):
    assert "Found locally" in html and "d-nb.info" not in html

def test_weak_row_marked(web, catalogue_db):
    assert "Matched by title only" in html

def test_work_without_public_records(web, catalogue_db):
    assert "No published record is linked to this work yet." in html  # status 200

def test_redirected_work_301_and_cycle_404(web, catalogue_db):
    # work_redirect old -> new: 301 to /en/work/<new>; a -> b -> a: 404

def test_neutral_work_url_redirects_to_language(web, catalogue_db):
    assert web.get(f"/work/{w}").status_code == 302

def test_unknown_work_404(web, catalogue_db):
```

- [ ] **Step 2: Run** the tests — Expected: FAIL (404 on `/en/work/...`).
- [ ] **Step 3: Implement** routes after the person routes in `views.py` (same shape as `person`/`person_neutral`, page from `page_number(request.args.get("page"))`); template `work.html` extending `base.html`: kicker `work` with facts "GND" or "Found locally, no authority record"; `h1` title; `p.who` composer · work type · catalogue no.; GND link in `p.ids`; "Also known as" folded after 8 like credited-as (`<details>`); "Part of" chain `›`-separated, linked; section "Parts" (`h-parts`) list with counts or "parts only"; section "Records" (`h-discs`) with count, `row_list(..., show="title", groups=page.groups)` and `pager`; `source_note` "Links between records and works are made automatically and may contain errors." English copy is the spec's; German: the builder's translation, plain.
- [ ] **Step 4: Extract/update/translate/compile** the catalogue as in README "Translations"; run the test file and `tests/unit/catalogue/web` — Expected: PASS (translation completeness test included).
- [ ] **Step 5: Commit** "Add work page" + `Refs #69`.

---

### Task 3: Works on the recording page

**Files:**
- Modify: `catalogue/web/queries/works.py`, `catalogue/web/views.py` (`recording`), `catalogue/web/templates/recording.html`, `macros.html` (`work_line`), `messages.po`/`.mo`
- Test: `tests/integration/catalogue/web/test_web_recording_page.py`

**Interfaces:**
- Consumes: `WorkRef`, `WEAK_METHODS`.
- Produces: `recording_works(conn, recording_id: int) -> tuple[tuple[WorkRef, ...], tuple[WorkRef, ...]]` — (certain, side-unknown); over public, non-rejected links of the recording's mentions; a work with any certain link is only in the first tuple; `weak` = all its links weak; `parent_*` = direct `part_of` parent; order by title.

- [ ] **Step 1: Write the failing tests:**

```python
def test_recording_shows_work_and_parent(web, catalogue_db):
    assert "Work:" in html and f'href="/en/work/{aria}"' in html and "from" in html and f'href="/en/work/{opera}"' in html

def test_side_unknown_works_in_second_line(web, catalogue_db):
    # links side_uncertain=True to two works
    assert "On this record (side unknown):" in html and "Work:" not in html

def test_certain_wins_over_uncertain(catalogue_db):
    # same work: statement A certain, statement B side_uncertain -> recording_works == ((w,), ())

def test_rejected_and_closed_links_not_shown(catalogue_db):
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** `recording_works`; in `views.recording` pass `works, works_uncertain`; render under `meta_line` with a `work_line(refs, label)` macro: titles linked, composer short in parentheses (`composer_short` from `catalogue/web/citation.py`), " · from <parent>" for one work, weak mark text "matched by title only"; second line in class `who`. Translate the new strings.
- [ ] **Step 4: Run** the recording tests + `tests/unit/catalogue/web` — Expected: PASS.
- [ ] **Step 5: Commit** "Show works on the recording page" + `Refs #69`.

---

### Task 4: Works on the person page

**Files:**
- Modify: `catalogue/web/queries/works.py`, `catalogue/web/queries/persons.py`, `catalogue/web/model.py` (`PersonPage.works: tuple = ()`), `catalogue/web/templates/person.html`, `messages.po`/`.mo`
- Test: `tests/integration/catalogue/web/test_web_person_page.py`

**Interfaces:**
- Produces: `WorkCount(id: int, title: str, discs: int)`; `person_works(conn, person_id: int) -> tuple[WorkCount, ...]` — works with `composer_person_id = person_id` that have ≥ 1 public non-rejected linked disc, ordered `discs desc, title, id`; `PERSON_WORKS_SHOWN = 20`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_person_works_ordered_by_disc_count(catalogue_db):
    assert [(w.title, w.discs) for w in person_works(conn, pid)] == [("Tosca", 2), ("La bohème", 1)]

def test_person_works_skip_unlinked_and_text_only_composers(catalogue_db):
    # work with composer_text only, work with no public link -> not listed

def test_person_page_folds_works_after_20(web, catalogue_db):
    # 21 works each with one disc: 20 before <details>, 1 inside
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement**; `get_person` fills `works`; section `h-works` ("Works", count) after the identity block and before "Records", items `title (n records)` linked to `views.work`, rest in `<details>` "Show %(num)s more works". Translate.
- [ ] **Step 4: Run** person tests + `tests/unit/catalogue/web` — Expected: PASS.
- [ ] **Step 5: Commit** "List a composer's works on the person page" + `Refs #69`.

---

### Task 5: Search by work

**Files:**
- Modify: `catalogue/web/queries/works.py`, `catalogue/web/queries/search.py`, `catalogue/web/model.py` (`SearchResults.works: tuple = ()`), `catalogue/web/views.py` (pass `max_works`), `catalogue/web/templates/search.html`, `messages.po`/`.mo`
- Test: `tests/integration/catalogue/web/test_web_search.py`

**Interfaces:**
- Produces: `WorkHit(id: int, title: str, composer: str | None, origin: str, discs: int)`; `MAX_WORKS = 20`; `search_works(conn, q: ParsedQuery) -> tuple[WorkHit, ...]`; `work_hit_branch(q: ParsedQuery) -> tuple[str, tuple] | None` returning a branch in the format of `_hit_branches` (`rank=RANK_WORK, kind='fuzzy', limited=true`, `limit MAX_HITS`); `RANK_WORK = 3`, `RANK_NAME` becomes 4.
- Matching: input folded with `catalogue.works.text.fold`; words = its space-separated parts of length ≥ 2; none → no block, no branch.
  - Block: candidates `work_title.normalized % folded` union `normalized ilike like_pattern(longest word)` (only if `_like_source` passes), limit 100 candidate works by similarity; keep works with ≥ 1 public non-rejected linked disc; order: whole-word match of all words first, `origin = 'gnd'` first, `discs desc`, similarity desc, title; limit `MAX_WORKS`. Shown title = the work's own `work.title`.
  - Branch: mentions linked (non-rejected) to works having a `work_title` whose `normalized` matches every word as a whole word (`normalized ~ ('\m' || w || '\M')` for all words; served by `work_title_trgm`).

- [ ] **Step 1: Write the failing tests:**

```python
def test_translation_title_found_via_work(web, catalogue_db):
    # side title "O du mein lieber Vater" linked (title_kind translation) to work with variant "O mio babbino caro"
    results = run_search(conn, parse_query("babbino"), SearchFilters())
    assert disc_of(conn, "dnb", "a") in [r.disc_id for r in results.discs.items]

def test_work_hits_rank_after_title_hits(catalogue_db):
    # disc A title "Babbino" (title branch), disc B via work only -> order [A, B]

def test_works_block_fuzzy_and_ordered(catalogue_db):
    # "habaner" finds work "Habanera"; GND before local at equal match; works without public link absent
    assert [w.title for w in search_works(conn, parse_query("habaner"))] == ["Habanera", "Habanera"]  # gnd first
    assert [w.origin for w in ...] == ["gnd", "local"]

def test_partial_word_does_not_hit_branch(catalogue_db):
    # "habaner": block finds the work, record list via work branch finds nothing

def test_punctuation_only_input_has_no_works(catalogue_db):
    assert run_search(conn, parse_query("--"), SearchFilters()).works == ()

def test_search_page_shows_works_block(web, catalogue_db):
    assert 'id="h-works"' in html and f'href="/en/work/{w}"' in html
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement**; append the branch in `_hit_branches` after the title branch; `search()` fills `works=search_works(conn, q)`; template block `h-works` between persons and records, i.e. above the record list as the spec says ("Works (n)", items: title linked, composer, "%(num)s records"); "No results" also requires no works. Translate.
- [ ] **Step 4: Run** `tests/integration/catalogue/web/test_web_search.py` + `tests/unit/catalogue/web` — Expected: PASS.
- [ ] **Step 5: Commit** "Search by work title" + `Refs #69`.

---

### Task 6: Browser test, performance, full suite

**Files:**
- Modify: `tests/e2e/catalogue/test_web_browser.py`, `catalogue/web/perfcheck.py`
- Possibly create: `catalogue/db/migrations/015_*.sql` (index only, only if a target is missed)

- [ ] **Step 1: Browser test** `test_search_work_recording_journey`: add a work + link on the fixture recording (`catalogue_data["recording"]`'s mention), search its title word, click the works block link, see `#h-discs` with a row, click the row, then from the disc to the recording, see "Work:". Also run the existing mobile no-horizontal-scroll test on `/en/work/<id>` (extend its page list).
- [ ] **Step 2: perfcheck cases:** `get_work` for the work with most linked mentions (look up by query, like `busiest`), page 1 and last page, target 1000 ms; `person_works` for the person who composes the most works, 1000 ms; search "liebe" and "babbino", 700 ms.
- [ ] **Step 3: Run perfcheck on the local DB** (read-only): first check `select pid, now()-query_start, left(query,60) from pg_stat_activity where state='active'` for long queries (ask the user if any), then `docker compose exec catalogue python -m catalogue.web.perfcheck work search person` — Expected: all `ok`; also run "liebe" on `main` for the 500 ms comparison. Record the numbers for the PR. If a miss: add the index migration (schema only), re-measure.
- [ ] **Step 4: Full suite** `docker compose run --rm test` — Expected: all green.
- [ ] **Step 5: Look at the pages** in the running local site (`http://localhost:5001/en/work/<Carmen id>`, a recording with side-unknown works, Verdi, search "babbino") in en and de; fix layout issues.
- [ ] **Step 6: Commit** "Add browser test and performance cases for works" + `Refs #69`.

After Task 6: fresh reviewer over the whole branch (owner rule), then PR with `Closes #69`.
