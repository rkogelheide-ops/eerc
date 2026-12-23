# Quality sample review page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local, read-only review app for the #261 quality sample: one page per sampled recording with the raw source records, the real EERC page, and click verdicts per entry, title and name; plus the sample draw and the rates.

**Architecture:** New package `catalogue/quality_sample/` with pure parts (raw record rendering, verdict file, scoring) and database parts (draw, review rows with candidates). A small Flask app serves the review pages on 127.0.0.1 and mounts the real EERC app under `/eerc` so the page can show it in an iframe. Verdicts live in one JSON file outside Git.

**Tech Stack:** Python 3, Flask (as `catalogue.web`), psycopg via `catalogue.db.connect`, pytest.

**Spec:** `docs/superpowers/specs/2026-12-23-quality-sample-review-design.md`

## Global Constraints

- Read-only: no writes to the catalogue database, no migration, no pipeline job.
- Project language English (UI, code, comments). Commits name `Refs #261`.
- No internal codes on the page: no `link_method`, `role_category`, `origin` values; role labels via `catalogue.web.roles` (`term_label`, `category_label`), names via `catalogue.web.names.display_name`.
- Sample: proportional stratified (time × label family × source), seed `eerc-261`, 120 recordings, 3 batches of 40.
- Criterion `0.05` per measure; point estimate decides; 95 % Wilson interval beside it.
- Files outside Git: `D:\catalogue-data\reference\sample\` (sample + verdicts).
- The review app binds to `127.0.0.1` only; port 5002 by default.
- Exploratory/long queries against the local `catalogue` DB set `statement_timeout`.

## Review Focus

1. A source record with names in fields the parser never read: the raw panel shows the whole record, and the per-recording note field takes the finding (test in Task 5: note saved and returned).
2. A name or title that does not occur verbatim in the rendered record (normalised quotes, "Fritz Weber" vs "Weber, Fritz"): the row still renders, without a mark (test in Task 1).
3. A sampled recording merged away in a later build: the app follows `recording_redirect` and shows the surviving recording (test in Task 3).
4. A rerun after a build where a person link changed: the row with the old key loses its verdict and shows as "to check"; a wrong verdict whose key is gone counts as fixed (test in Task 4).
5. Double clicks / changing a verdict: the last click wins, the file stays valid JSON even if the app is stopped mid-write (write to temp file + replace; test in Task 4).

---

## File structure

- `catalogue/quality_sample/__init__.py`: module docstring (what the sample is, commands).
- `catalogue/quality_sample/__main__.py`: CLI `draw | review | score`.
- `catalogue/quality_sample/draw.py`: stratified draw (logic from reverted commit `57ff9c2`).
- `catalogue/quality_sample/raw.py`: render a stored payload as lines; mark needles in lines.
- `catalogue/quality_sample/rows.py`: the review rows of one recording, candidates, "why linked" sentences.
- `catalogue/quality_sample/verdicts.py`: verdict file, carry-over, scoring with Wilson intervals.
- `catalogue/quality_sample/app.py`: Flask review app + mounted EERC app.
- `catalogue/quality_sample/templates/review.html`, `index.html`; `catalogue/quality_sample/static/review.css`, `review.js`.
- Tests: `tests/unit/catalogue/test_quality_sample_raw.py`, `tests/unit/catalogue/test_quality_sample_verdicts.py`, `tests/integration/catalogue/test_quality_sample_db.py`, `tests/integration/catalogue/test_quality_sample_app.py`.
- `README.md`: one bullet under read-only checks.

Run tests: `docker compose run --rm test pytest <path> -v` (in a parallel session: `docker compose -p eerc-<name> run --rm test ...`).

---

### Task 1: Raw record lines and marks

**Files:**
- Create: `catalogue/quality_sample/__init__.py`, `catalogue/quality_sample/raw.py`
- Test: `tests/unit/catalogue/test_quality_sample_raw.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) RawLine: label: str; text: str` (MARC: label = tag, e.g. `"245"`; JSON: label = path, e.g. `"tracks[1].extraartists[0].name"`).
  - `raw_lines(payload: dict) -> list[RawLine]`: MARC when the payload has `df` (all sources `dnb`, `bnf`, `sbn`), else JSON.
  - `@dataclass(frozen=True) Segment: text: str; mark: str | None` (mark = row label like `"P2"`).
  - `mark_lines(lines: list[RawLine], needles: list[tuple[str, str, str | None]]) -> tuple[list[list[Segment]], set[str]]`: needles are `(label, text, prefer)`; returns the segmented text of each line and the set of labels that were found. `prefer`: a source line (e.g. `mention_person.source_text`); when given, the first line containing it is searched first.

- [ ] **Step 1: Write the failing tests**

```python
DNB = {"leader": "x", "cf": {"001": "1132217148"},
       "df": [["245", "1", "0", [["a", "Willst du das süße Mädel sein"], ["b", "Tango"],
                                  ["c", "Musik: Fritz Weber, Text: Bruno Balz"]]],
              ["500", " ", " ", [["a", "Fritz Weber Tanz-Orchester mit Refraingesang: Fritz Weber"]]]]}

def test_marc_lines_keep_every_field_and_subfield():
    lines = raw_lines(DNB)
    assert RawLine("001", "1132217148") in lines
    assert RawLine("245", "$a Willst du das süße Mädel sein $b Tango $c Musik: Fritz Weber, Text: Bruno Balz") in lines

def test_json_lines_are_paths_to_non_empty_leaves():
    lines = raw_lines({"title": "X", "tracks": [{"title": "A", "artists": []},
                                                  {"extraartists": [{"name": "Axel Marberg", "anv": "Axel Mahrberg", "id": None}]}]})
    assert lines == [RawLine("title", "X"), RawLine("tracks[0].title", "A"),
                     RawLine("tracks[1].extraartists[0].name", "Axel Marberg"),
                     RawLine("tracks[1].extraartists[0].anv", "Axel Mahrberg")]

def test_mark_prefers_the_credit_line_and_reports_found_labels():
    segs, found = mark_lines(raw_lines(DNB), [
        ("P3", "Fritz Weber Tanz-Orchester", None),
        ("P4", "Fritz Weber", "Fritz Weber Tanz-Orchester mit Refraingesang: Fritz Weber"),
        ("P9", "Nobody Here", None)])
    line500 = segs[[l.label for l in raw_lines(DNB)].index("500")]
    assert [s.mark for s in line500 if s.mark] == ["P3", "P4"]   # P4 = the second "Fritz Weber", after P3's span
    assert found == {"P3", "P4"}

def test_mark_is_case_insensitive_and_never_overlaps():
    segs, found = mark_lines([RawLine("245", "$a kleines herz")], [("W1", "Kleines Herz", None), ("W2", "Herz", None)])
    assert found == {"W1"}
```

- [ ] **Step 2: Run and see them fail**

Run: `docker compose run --rm test pytest tests/unit/catalogue/test_quality_sample_raw.py -v`
Expected: FAIL, `ModuleNotFoundError: catalogue.quality_sample`

- [ ] **Step 3: Implement `raw_lines` and `mark_lines` in `catalogue/quality_sample/raw.py`**

MARC: `cf` items first in their order (dict order, label = tag), then each `df` entry as `"$code value"` joined by spaces; indicators are left out. JSON: depth-first, keys in stored order, skip `None`, `""`, `[]`, `{}`. Marking: casefold search; each needle takes the first match not overlapping an earlier mark, starting in its `prefer` line, then all lines in order. Package docstring in `__init__.py` names #261, the three commands and the spec.

- [ ] **Step 4: Run and see them pass** (same command; Expected: 4 passed)

- [ ] **Step 5: Commit** `Render raw source records for the quality sample review` + `Refs #261`.

---

### Task 2: Stratified draw and CLI skeleton

**Files:**
- Create: `catalogue/quality_sample/draw.py`, `catalogue/quality_sample/__main__.py`
- Test: `tests/integration/catalogue/test_quality_sample_db.py`

**Interfaces:**
- Produces: `draw(conn, size: int = 120, batches: int = 3, seed: str = "eerc-261") -> list[dict]` with keys `rank, batch, recording_id, era, family, source`; `write_sample(path: Path, rows: list[dict]) -> None` / `read_sample(path: Path) -> list[dict]` (JSON, ints stay ints).
- CLI: `python -m catalogue.quality_sample draw SAMPLE_JSON [--size 120] [--batches 3] [--seed eerc-261]`.

- [ ] **Step 1: Write the failing test**

Take `STRATA_SQL`, `order_key`, `allocate`, `draw` and the test `test_draw_takes_every_recording_once_and_is_reproducible` from `git show 57ff9c2:catalogue/quality_sample.py` and `git show 57ff9c2:tests/integration/catalogue/test_quality_sample_db.py` (fixture helpers from `tests/integration/catalogue/test_recording_evidence_db.py`). Add:

```python
def test_sample_file_round_trips(tmp_path, catalogue_db):
    fixture(catalogue_db)
    rows = draw(catalogue_db, size=10, batches=2, seed="s")
    write_sample(tmp_path / "s.json", rows)
    assert read_sample(tmp_path / "s.json") == rows
```

- [ ] **Step 2: Run and see it fail** — `docker compose run --rm test pytest tests/integration/catalogue/test_quality_sample_db.py -v`, Expected: ImportError.
- [ ] **Step 3: Move the draw code into `draw.py`, add `write_sample`/`read_sample` and the `draw` subcommand** (argparse with subparsers; database via `CATALOGUE_DATABASE_URL`, `set statement_timeout = '120s'` on the connection).
- [ ] **Step 4: Run and see it pass.**
- [ ] **Step 5: Commit** `Draw the stratified quality sample` + `Refs #261`.

---

### Task 3: Review rows of one recording

**Files:**
- Create: `catalogue/quality_sample/rows.py`
- Test: `tests/integration/catalogue/test_quality_sample_db.py` (extend)

**Interfaces:**
- Consumes: `raw_lines`, `mark_lines`, `RawLine`, `Segment` (Task 1).
- Produces:
  - `@dataclass(frozen=True) Record: source_code: str; source_name: str; external_id: str; url: str | None; lines: list[list[Segment]]; labels: list[str]` (labels: the line labels, parallel to `lines`).
  - `@dataclass(frozen=True) Candidate: id: int; name: str; detail: str; credits: int` (detail: `"1902–1988 · GND 128968214 · Discogs 570822"`, parts only when present; for works: composer and GND).
  - `@dataclass(frozen=True) Row: key: str; kind: str; label: str; where: str; text: str; linked_id: int | None; linked_name: str | None; linked_detail: str; shown_as: str; why: str; candidates: tuple[Candidate, ...]` — kind ∈ `entry | work | person`; `where`: source + field, e.g. `"DNB 1132217148 · 245 $c"`; `shown_as`: the role label and name as the page shows them (persons), else `""`.
  - `@dataclass(frozen=True) RecordingReview: recording_id: int; title: str; matrix: str; label: str; records: list[Record]; rows: list[Row]`.
  - `review(conn, recording_id: int) -> RecordingReview | None` (follows `recording_redirect` via `catalogue.web.queries.common.resolve_id`; None if gone).
  - `WHY: dict[str, str]` — plain sentence per `mention_work.method`.

Row rules:
- Only public statements (`PUBLIC_SQL`), only own credits (no `derived_from`).
- Entries: one row per mention on the recording; key `entry|{source}|{external_id}|{matrix_raw}`.
- Works: per mention, one row per linked non-rejected work, else one unlinked row for the mention's title; key `work|{source}|{external_id}|{title}|{work_id or '-'}`. Unlinked: candidates = works with `work_title.normalized = catalogue.works.text.normalize(<title before " : ">)`, at most 5, by number of recordings.
- Persons: one row per own credit; key `person|{source}|{external_id}|{source_text}|{name_as_credited}|{person_id or '-'}`; placeholders count as unlinked. Unlinked candidates: persons with `name_linking.compatible(name_key(p.name), name_key(credit))` (prefilter `person.name ilike <surname>%` or `% <surname>`), plus persons linked on this recording whose surname has `difflib.SequenceMatcher` ratio ≥ 0.8 with the credit's surname; no placeholders; at most 5, most credits first.
- Labels: `E1…`, `W1…`, `P1…` in row order; `where` uses the MARC tag / JSON path of the line where the mark was found (the stored `source_text` line when not found).

`WHY` (exact copy):

```python
WHY = {
    "local": "No authority work found; EERC made this work from the title and composer.",
    "composer_exact": "Same title as an authority work of this composer.",
    "composer_fuzzy": "Similar title to an authority work of this composer.",
    "composer_variant": "Same title as an authority work of a composer with a slightly different name spelling.",
    "composer_person": "Same title as a work of a person credited on this record.",
    "title_only": "No composer on the record; the title names exactly one authority work.",
    "parent_part": "The title names a part of a larger work (e.g. an aria of an opera).",
    "parent_only": "Only the larger work matches (e.g. the opera, not the aria).",
}
```

- [ ] **Step 1: Write the failing tests**

```python
def test_review_rows_cover_entries_titles_and_every_credit(catalogue_db):
    p, w = fixture(catalogue_db)                      # Task 2 fixture: Caruso linked on "a", work "Ave Maria"
    credit(catalogue_db, "a", None, None, name="Bruno Balz", role="Text")   # unlinked credit
    q = catalogue_db.execute("insert into person (name) values ('Balz, Bruno') returning id").fetchone()["id"]
    catalogue_db.commit()
    r = review(catalogue_db, recording_of(catalogue_db, "a"))
    kinds = [row.kind for row in r.rows]
    assert kinds.count("entry") == 1 and kinds.count("work") == 1 and kinds.count("person") == 2
    work = next(x for x in r.rows if x.kind == "work")
    assert work.linked_id == w and work.why == WHY["local"]
    balz = next(x for x in r.rows if x.text == "Bruno Balz")
    assert balz.linked_id is None and [c.id for c in balz.candidates] == [q]
    caruso = next(x for x in r.rows if x.linked_id == p)
    assert caruso.shown_as.startswith("Vocal")      # site label, not "vocal"
    assert all("$" in x.where or "·" in x.where for x in r.rows)

def test_review_follows_a_merge(catalogue_db):
    fixture(catalogue_db)
    a, b = recording_of(catalogue_db, "a"), recording_of(catalogue_db, "b")
    catalogue_db.execute("insert into recording_redirect (old_id, new_id) values (%s, %s)", (a + 1000, a))
    assert review(catalogue_db, a + 1000).recording_id == a
```

Adapt helper calls to the signatures in `test_recording_evidence_db.py` (`credit(conn, external_id, person_id, method, role=…)`; add a `name=` there if it lacks one).

- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement `review` and the helpers in `rows.py`.** Reuse `load_statements` / `credits_by_mention` from `catalogue.web.queries` for statements and credits; read payloads with one `select payload from source_record where id = any(%s)`; role label = `term_label(role_term)` if `role_term` else `category_label(role_category)` (inside `flask_babel.force_locale("en")` or an app context, as the labels are lazy).
- [ ] **Step 4: Run and see them pass.**
- [ ] **Step 5: Commit** `Build the review rows of a sampled recording` + `Refs #261`.

---

### Task 4: Verdict file, carry-over and rates

**Files:**
- Create: `catalogue/quality_sample/verdicts.py`
- Test: `tests/unit/catalogue/test_quality_sample_verdicts.py`

**Interfaces:**
- Produces:
  - `VERDICTS = {"entry": ("right", "wrong", "unsure"), "work": ("right", "wrong", "should", "missing", "unsure"), "person": ("right", "wrong", "mixed", "should", "missing", "unsure")}` (`should` carries `target: int`).
  - `class VerdictFile(path: Path)`: `get(recording_id: int) -> dict` (`{"note": str, "items": {key: {...}}}`), `set_item(recording_id: int, key: str, **fields) -> None` (fields among `verdict, target, reason, role_ok, name_ok, duplicate`; last write wins), `set_note(recording_id: int, note: str) -> None`. Saves on every call via temp file + `os.replace`.
  - `open_rows(rows: list[Row], saved: dict) -> list[str]`: keys of rows without a verdict ("to check").
  - `rest_right(rows: list[Row], saved: dict) -> dict[str, dict]`: verdict `right` for every open row.
  - `wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]` (from `57ff9c2`).
  - `score(reviews: list[tuple[int, list[Row]]], vfile: VerdictFile) -> dict` with per measure `{"wrong": (k, n, lo, hi), "missed": (k, n, lo, hi) | None, "unsure": int}` plus `"fixed": [keys]`, `"duplicates": [(recording_id, key)]`, `"to_check": int`.
  - `format_rates(result: dict) -> str`: one line per measure, `wrong 2/118 = 1.7 % (0.5–6.0 %) ≤ 5 % pass`.

Measures (spec table): `entry` (wrong), `work` (wrong; missed = `should` or `missing` on an unlinked row), `person` (wrong; missed likewise), `mixed_page` (`mixed` on a linked person row), `role_info` / `name_info` (`role_ok` / `name_ok` false). A recording counts once per measure; unsure rows leave the denominator and are counted. `fixed`: saved keys whose verdict was `wrong`/`mixed` and that no current row has.

- [ ] **Step 1: Write the failing tests**

```python
def row(key, kind="person", linked=1):
    return Row(key=key, kind=kind, label="P1", where="", text="", linked_id=linked, linked_name=None,
               linked_detail="", shown_as="", why="", candidates=())

def test_last_click_wins_and_file_stays_json(tmp_path):
    f = VerdictFile(tmp_path / "v.json")
    f.set_item(1, "k", verdict="right"); f.set_item(1, "k", verdict="wrong", reason="other singer")
    f.set_note(1, "name in 511 not read")
    again = VerdictFile(tmp_path / "v.json").get(1)
    assert again["items"]["k"] == {"verdict": "wrong", "reason": "other singer"} and again["note"] == "name in 511 not read"
    assert not list(tmp_path.glob("*.tmp"))

def test_changed_link_is_to_check_and_gone_wrong_is_fixed(tmp_path):
    f = VerdictFile(tmp_path / "v.json")
    f.set_item(1, "person|dnb|1|x|Weber|35", verdict="wrong")
    rows = [row("person|dnb|1|x|Weber|36")]
    assert open_rows(rows, f.get(1)) == ["person|dnb|1|x|Weber|36"]
    assert score([(1, rows)], f)["fixed"] == ["person|dnb|1|x|Weber|35"]

def test_rates_split_wrong_and_missed_and_drop_unsure(tmp_path):
    f = VerdictFile(tmp_path / "v.json")
    f.set_item(1, "a", verdict="right"); f.set_item(1, "b", verdict="should", target=7)
    f.set_item(2, "c", verdict="unsure")
    f.set_item(3, "d", verdict="mixed")
    r = score([(1, [row("a"), row("b", linked=None)]), (2, [row("c")]), (3, [row("d")])], f)
    assert r["person"]["wrong"][:2] == (0, 2) and r["person"]["missed"][:2] == (1, 1)
    assert r["person"]["unsure"] == 1 and r["mixed_page"]["wrong"][:2] == (1, 2)

def test_wilson_matches_known_values():
    lo, hi = wilson(0, 120)
    assert lo == 0 and round(hi, 3) == 0.031
```

- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement `verdicts.py`.**
- [ ] **Step 4: Run and see them pass.**
- [ ] **Step 5: Commit** `Store verdicts and compute the quality sample rates` + `Refs #261`.

---

### Task 5: Review app

**Files:**
- Create: `catalogue/quality_sample/app.py`, `catalogue/quality_sample/templates/index.html`, `catalogue/quality_sample/templates/review.html`, `catalogue/quality_sample/static/review.css`, `catalogue/quality_sample/static/review.js`
- Modify: `catalogue/quality_sample/__main__.py` (subcommands `review`, `score`), `README.md`
- Test: `tests/integration/catalogue/test_quality_sample_app.py`

**Interfaces:**
- Consumes: `read_sample` (Task 2), `review` + `Row` (Task 3), `VerdictFile`, `open_rows`, `rest_right`, `score`, `format_rates` (Task 4).
- Produces: `create_review_app(db_url: str, sample_path: Path, verdicts_path: Path) -> Flask`, routes:
  - `GET /` — batches with done/total per recording and the count to check.
  - `GET /r/<int:rank>` — the review page (layout below).
  - `POST /r/<int:rank>/item` — JSON `{key, verdict?, target?, reason?, role_ok?, name_ok?, duplicate?}` → `{"open": n}`; 400 for a key not on the page or a verdict not in `VERDICTS[kind]`.
  - `POST /r/<int:rank>/note` — `{note}`; `POST /r/<int:rank>/rest` — rest right → `{"open": 0}`.
  - `/eerc/...` — the EERC app (`catalogue.web.create_app` with the same DB URL) via `werkzeug.middleware.dispatcher.DispatcherMiddleware`, wrapped in a WSGI middleware that replaces `frame-ancestors 'none'` with `frame-ancestors 'self'` in its CSP header.
- CLI: `python -m catalogue.quality_sample review SAMPLE_JSON VERDICTS_JSON [--port 5002]` (host `127.0.0.1`), `python -m catalogue.quality_sample score SAMPLE_JSON VERDICTS_JSON` (prints `format_rates`).

Page layout = accepted mockup case 1 (`docs/superpowers/specs/2026-12-23-quality-sample-review-mockup.html`), with the spec's amendments:
- Header: `Recording <id> · <title> · Matrix <matrix> · <label>`, `Batch b · i / 40`, prev/next.
- Two columns: left one panel per `Record` (`<mark>` with `<sup>label</sup>`), link to the source; right an iframe of `/eerc/en/recording/<id>` and an "open page ↗" link.
- Blocks "1 · Entries", "2 · Works", "3 · People" with the questions from the spec; buttons per row kind (spec "Accepted layout"); `should` buttons one per candidate ("Should be <name> (<id>)"); reason field on wrong/should/missing/mixed; info ticks for linked persons; duplicate tick when a row has ≥ 2 candidates.
- Note field "Something else is missing or wrong" per recording; footer "Rest right", "Next recording →"; rows with a saved verdict show it selected; rows "to check" are marked.

- [ ] **Step 1: Write the failing tests** (Flask test client; DB fixture from Task 2)

```python
def test_page_shows_record_rows_and_site(app_client, sampled):
    html = app_client.get("/r/1").get_data(as_text=True)
    assert "1 · Entries" in html and "3 · People" in html
    assert 'src="/eerc/en/recording/' in html and "<mark" in html

def test_click_saves_and_rejects_unknown(app_client, sampled, verdicts_path):
    key = sampled.person_key
    assert app_client.post("/r/1/item", json={"key": key, "verdict": "wrong", "reason": "x"}).status_code == 200
    assert json.loads(verdicts_path.read_text())["recordings"][str(sampled.rid)]["items"][key]["verdict"] == "wrong"
    assert app_client.post("/r/1/item", json={"key": "nope", "verdict": "right"}).status_code == 400
    assert app_client.post("/r/1/item", json={"key": key, "verdict": "mixed-up"}).status_code == 400

def test_rest_right_and_note(app_client, sampled, verdicts_path):
    app_client.post("/r/1/note", json={"note": "511 not read"})
    assert app_client.post("/r/1/rest").get_json() == {"open": 0}

def test_eerc_page_can_be_framed(app_client, sampled):
    r = app_client.get(f"/eerc/en/recording/{sampled.rid}")
    assert r.status_code == 200 and "frame-ancestors 'self'" in r.headers["Content-Security-Policy"]
```

Fixtures `sampled` (draws the Task 2 fixture into a sample file and returns `rid` and one person key) and `app_client` live in the test file.

- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement the app, templates, CSS/JS** (JS: `fetch` POST per click, toggles the selected button, opens the reason field, updates the open count; no external libraries).
- [ ] **Step 4: Run and see them pass.**
- [ ] **Step 5: Try it on the local build**: `draw` into `D:\catalogue-data\reference\sample\sample-build17.json` (read-only, ~15 s; check `pg_stat_activity` first), start `review`, open recording pages for 75256-like cases; compare with the mockup. Screenshot for the owner.
- [ ] **Step 6: README** bullet under read-only checks: the three commands, files outside Git, port.
- [ ] **Step 7: Commit** `Add the quality sample review app` + `Refs #261`.

---

### Task 6: Owner check and PR

- [ ] Show the owner one real page (screenshot or running app); adjust wording only, no new blocks without OK.
- [ ] Run `docker compose run --rm test pytest tests/unit/catalogue/test_quality_sample_raw.py tests/unit/catalogue/test_quality_sample_verdicts.py tests/integration/catalogue/test_quality_sample_db.py tests/integration/catalogue/test_quality_sample_app.py -v` — all pass.
- [ ] Open the PR (`Refs #261`; it does not close #261, the review itself does), post the sample counts as a comment on #261.
