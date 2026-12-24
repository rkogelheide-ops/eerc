# CCE MVP: parse 1906–1946 and measure the gain — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Parse the CCE music volumes July 1906 – 1946 into a snapshot file with automated quality figures, and measure read-only how many US sides and composers in the local database would gain from it.

**Architecture:** A new package `catalogue/cce/` with pure parsing modules (segment → fields → index → snapshot), a pure matcher over grouped CCE pieces, and one read-only measurement module that reads sides from the database the way the work build does. A CLI `python -m catalogue.cce` runs `parse`, `sample` and `measure`. Nothing writes to the database.

**Tech Stack:** Python 3 (stdlib `re`, `gzip`, `json`, `dataclasses`), psycopg (existing `catalogue.db.connect`), pytest in Docker.

**Spec:** `docs/superpowers/specs/2026-12-24-cce-measure-design.md`

## Global Constraints

- Measure only: no writes to the `catalogue` database, no migration, no change to `catalogue/works/` behaviour, the website or Azure.
- Volumes: New Series Part 3 "Musical Compositions"/"Music", July 1906 – 1946, selected from `D:\catalogue-data\cce\volumes.tsv`.
- All quality checks automated; no hand-checked samples (agent review allowed).
- Snapshot: `<cce_dir>/cce-music-1906-1946.jsonl.gz`, one line per entry, id `<volume identifier>#<entry number>` (first number of a range).
- A side counts as gain only when title **and** a music/words surname agree; title-only hits are reported separately.
- Title match: equal normalised title, or trigram similarity ≥ 0.8 (`catalogue.works.text.trigram_similarity`).
- US label regex (case-insensitive, on `mention.label`): `^(victor|bluebird|brunswick|okeh|edison|decca|vocalion|gennett|paramount|perfect|banner|melotone|harmony|cameo|emerson|black swan|romeo|oriole|domino|conqueror|champion|superior|columbia|montgomery ward|sears|silvertone|grey gull|plaza|regal|pathe actuelle|aeolian)`.
- Every entry number between the first and last of a volume is accounted for: parsed, or listed as failed with raw text.
- Paths from CLI arguments; database from `CATALOGUE_DATABASE_URL`. Project language English. Commits name `Refs #71`.
- Long steps log with `catalogue.progress.Progress`. Measurement queries set `statement_timeout`; check `pg_stat_activity` before the full run.
- Tests run in Docker: `docker compose run --rm test pytest <path>`. Targeted tests per task; no full suite during a local data run.

## Review Focus

1. **Page furniture inside an entry** (running head "CATALOGUE OF COPYRIGHT ENTRIES", page number, "pt. 11, n. s., V2" between two lines of one entry): the entry still parses whole, furniture dropped. Test in Task 1.
2. **Entry number glued to the next entry or on its own line** (`14103` alone after "New York."; `[5034` mid-line): the number closes the right entry. Test in Task 1.
3. **Persons with initials only and "jr."** ("George Graff, jr.", "M. J. Tampa", "A. W. Hinchcliffe, jr."): surname key is `graff`/`tampa`/`hinchcliffe`, not `jr`. Test in Task 2.
4. **Same title, different composers** (two "Once upon a time" entries): two pieces, not one; a side with composer A matches only A. Test in Task 5.
5. **A side with no authoring credit**: never counted as gain, only as title-only. Test in Task 5.

---

### Task 1: Volume selection and entry segmentation

**Files:**
- Create: `catalogue/cce/__init__.py` (docstring only), `catalogue/cce/volumes.py`, `catalogue/cce/segment.py`
- Create: `tests/fixtures/catalogue/cce/` excerpt files (see Step 1)
- Test: `tests/unit/catalogue/cce/test_cce_segment.py`, `tests/unit/catalogue/cce/test_cce_volumes.py`

**Interfaces:**
- Produces:
  - `volumes.Volume(identifier: str, title: str, year: int, kind: str, file: str)` frozen dataclass; `kind` in `'entries' | 'renewals' | 'title_index'`.
  - `volumes.select(tsv: Path) -> list[Volume]`: rows of `volumes.tsv` whose title has `Musical Compositions` or `Music`, year 1906–1946, not `Supplemental Index`, not `Third Series`. Year = first 4-digit year in the title. `kind='renewals'` when the title has `Renewals`, `'title_index'` when it has `Title Index`.
  - `segment.RawEntry(volume: str, numbers: tuple[int, ...], text: str, heading: str | None, repeat_title: bool)` frozen dataclass. `heading`: the composer heading (1906–1909) or the first-word group heading (1940s) in force; `repeat_title`: the entry starts with `——`.
  - `segment.split_volume(text: str, volume: str) -> tuple[list[RawEntry], list[str], list[str]]`: (entries, index lines, unassigned text chunks). Index lines are the lines after the start of the volume's name index (the first `INDEX` running head after the last entry).
  - `segment.clean_line(line: str) -> str`: fixes OCR noise: `2 ce.`/`2 @`/`2 ¢.`/`2 «.`/`2 ec.` → `2 c.`, `Dee.` → `Dec.`, `EH`/`EK`/`BE`/`KH` before ` pub.`/` unp.`/` for.`/a digit → `E`, `musie` → `music`, `ine.` → `inc.`, `U. 8.`/`U.. 8S.` → `U. S.`.

- [ ] **Step 1: Create the fixture excerpts** — copy verbatim from the OCR files into `tests/fixtures/catalogue/cce/`:
  - `1910_caps.txt`: from `catalogofcopyrig53libr_djvu.txt` the passage "RAFEN VON LUXEMBURG …" through "LIFE’S HOPE …" (entries 5034–5041, includes `——` at 5035 and page number `5049`).
  - `1929_end_number.txt`: from `catalogofcopyrig243libr_djvu.txt` "Old Los Angeles …" (14093) through "Onward hero comrades …" (14112), including the running head "CATALOGUE OF COPYRIGHT ENTRIES", page number `137` and `pt. 11, n. s., V2 ~`.
  - `1940_first_word.txt`: from `catalogofcopyrig353libr_djvu.txt` "carry my torch in the daytime" (16396) through "I don’t mind being in love" (16404+).
  - `1929_index.txt`: the last 3,000 bytes of `catalogofcopyrig243libr_djvu.txt` (index "Zitter … Zukowsky").
  - `1909_number_first.txt` and `1907_composer_heading.txt`: one page each from the 1909 (`catalogofcopyrig43libr`) and 1907 volumes showing the number-first layout and the "Surname (Given)—Continued" headings.
  - `README.md` line in `tests/fixtures/catalogue/README.md`: source files and that the CCE is public domain.

- [ ] **Step 2: Write the failing tests**

```python
def test_select_volumes_1906_1946(tmp_path):  # tsv with a 1929 Part 3, a 1957 Third Series, a 1923 supplemental index, 1946 renewals
    vols = select(tsv)
    assert [(v.identifier, v.year, v.kind) for v in vols] == [("catalogofcopyrig243libr", 1929, "entries"),
                                                              ("catalogofcopyr413libr", 1946, "renewals")]

def test_end_numbers_close_entries():
    entries, _, _ = split_volume(fixture("1929_end_number.txt"), "v")
    by_no = {e.numbers[0]: e for e in entries}
    assert set(range(14093, 14113)) <= set(by_no)
    assert by_no[14103].text.startswith("On the road again; words and music by J. B. Jones and Will Shade.")
    assert by_no[14113].numbers == (14113, 14114, 14115)

def test_furniture_dropped_inside_entry():
    entries, _, _ = split_volume(fixture("1929_end_number.txt"), "v")
    text = {e.numbers[0]: e.text for e in entries}[14098]
    assert "CATALOGUE OF COPYRIGHT" not in text and "137" not in text
    assert text.startswith("Old (The) rugged road; words and music by J. Albert McColm")

def test_hyphenated_line_break_joined():
    assert "music by" in by_no(fixture("1929_end_number.txt"))[14094].text   # "mu- sic" joined

def test_bracket_numbers_and_repeat():
    entries, _, _ = split_volume(fixture("1910_caps.txt"), "v")
    by = {e.numbers[0]: e for e in entries}
    assert by[5035].repeat_title is True and by[5034].repeat_title is False
    assert by[5041].text.startswith("LIFE’S HOPE; words and music by")

def test_first_word_heading_1940s():
    by = by_no(fixture("1940_first_word.txt"))
    assert by[16399].heading == "I" and by[16399].text.startswith("could use a dream")

def test_number_first_1909(): ...      # entry number before claimant: numbers parsed, text = whole entry
def test_composer_heading_1907(): ...  # heading "Brackett (Frank H.)" carried by following entries

def test_index_lines_split_off():
    _, index, _ = split_volume(fixture("1929_end_number.txt") + "\n\n2213\n\nINDEX\n\n" + fixture("1929_index.txt"), "v")
    assert any(l.startswith("Zoltai (Matthew)") for l in index)

def test_clean_line_noise():
    assert clean_line("Wright. © May 14, 1929; 2 ce. June 4; EH unp. 7407") == "Wright. © May 14, 1929; 2 c. June 4; E unp. 7407"
```

(`fixture`/`by_no` are small helpers in the test file; the two `...` tests assert numbers and heading/text start from the excerpts chosen in Step 1.)

- [ ] **Step 3: Run tests to verify they fail**

Run: `docker compose run --rm test pytest tests/unit/catalogue/cce -v`
Expected: FAIL (module `catalogue.cce` missing)

- [ ] **Step 4: Implement `volumes.select` and `segment.split_volume` / `segment.clean_line`**

A line-based state machine: clean each line, drop furniture (running heads, lines that are only a page number, `pt. …, n. s.` lines, monthly section heads), join hyphenated breaks, accumulate lines into the open entry, close it on an entry-number token (`[1234`, trailing `1234` or `1234-1236`, or a number-first line in 1909 layout). Numbers must be increasing within a volume; a number that is not the expected next one (±50) is text, not a number. A one-word capitalised line followed by lower-case entries sets the first-word heading; "Surname (Given)" / "—Continued" lines set the composer heading.

- [ ] **Step 5: Run tests to verify they pass**

Run: `docker compose run --rm test pytest tests/unit/catalogue/cce -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add catalogue/cce tests/unit/catalogue/cce tests/fixtures/catalogue
git commit -m "Split CCE music volumes into raw entries" -m "Refs #71"
```

---

### Task 2: Entry fields and renewals

**Files:**
- Create: `catalogue/cce/model.py`, `catalogue/cce/fields.py`
- Test: `tests/unit/catalogue/cce/test_cce_fields.py`

**Interfaces:**
- Consumes: `segment.RawEntry`, `segment.clean_line`.
- Produces:
  - `model.Person(name: str, role: str, country: str | None, full_name: str | None = None)`; `role` in `'music' | 'words' | 'words_and_music' | 'arranger' | 'translator'`.
  - `model.Entry(id: str, volume: str, year: int, numbers: tuple[int, ...], title: str, parent: str | None, persons: list[Person], reg_class: str | None, reg_number: str | None, reg_date: str | None, claimant: str | None, pseudonyms: list[tuple[str, str]], raw: str, renewal: bool = False)`; `reg_date` ISO `YYYY-MM-DD`; `pseudonyms` as `(pseudonym, real name)`. `Entry.to_json() -> dict` and `Entry.from_json(d) -> Entry`.
  - `model.surname_key(name: str) -> str | None`: `catalogue.works.text.composer_key` after dropping `jr.`/`sr.`/`Mrs.`/`Mr.` and bracketed `[i. e. …]`.
  - `fields.parse_entry(raw: RawEntry, year: int, previous_title: str | None) -> Entry | None` (None = failed).
  - `fields.parse_renewals(text: str, volume: str, year: int) -> list[Entry]` for the 1946 renewals volume; id `<volume>#<renewal registration number>`.

- [ ] **Step 1: Write the failing tests** (raw entries built from the Task 1 fixtures)

```python
def test_words_and_music_1929():
    e = parse(14110)   # "One sweet kiss; words and music by Al Jolson and Dave Dreyer. © June 4, 1929; 2 c. June 5; E pub. 6530; Irving Berlin, inc., New York."
    assert e.title == "One sweet kiss"
    assert [(p.name, p.role) for p in e.persons] == [("Al Jolson", "words_and_music"), ("Dave Dreyer", "words_and_music")]
    assert (e.reg_class, e.reg_number, e.reg_date) == ("E pub.", "6530", "1929-06-04")
    assert e.claimant == "Irving Berlin, inc., New York"

def test_words_music_arranger_and_parent():
    e = parse(14096)   # "Old (An) music box; from the suite The antique shop, by Jean Beghon; orch. pts. …"
    assert e.title == "An old music box" and e.parent == "The antique shop"
    e = parse(14095)   # "… words and music by G. C. Joslyn, arr. by C. F. Kelsey."
    assert ("C. F. Kelsey", "arranger") in [(p.name, p.role) for p in e.persons]

def test_country_and_abbreviations_1925():
    e = parse_text("Oh, oh, Marie: w M. Tellis, m George Graff, jr., of U. S. San Francisco, Fisk music pub. co. © May 1. 1925; 2 c. Apr. 27; E 618241; Manuel Telles, Oakland, Calif. 11543", 1925)
    assert [(p.name, p.role, p.country) for p in e.persons] == [("M. Tellis", "words", "U. S."), ("George Graff, jr.", "music", "U. S.")]

def test_german_roles_1910():
    e = parse_caps(5038)   # "LIESELOTT; lied aus der gesangburlesque So muss man’s machen, von Anton and Donat Herrnfeld, musik von Louis Ital."
    assert e.title == "Lieselott" and ("Louis Ital", "music") in roles(e)

def test_repeat_title_takes_previous():
    assert parse_caps(5035).title == parse_caps(5034).title

def test_first_word_heading_restored():
    assert parse_1940(16399).title == "I could use a dream"

def test_pseudonym_bracket():
    e = parse_1940(16404)  # "w Anne [i. e. A. P.] Jones"
    assert ("Anne Jones", "A. P. Jones") in e.pseudonyms

def test_surname_key():
    assert surname_key("George Graff, jr.") == "graff"
    assert surname_key("M. J. Tampa") == "tampa"
    assert surname_key("Mrs. L. B. Pennington") == "pennington"

def test_unparseable_returns_none():
    assert parse_entry(RawEntry("v", (1,), "lin, inec., New York.", None, False), 1940, None) is None

def test_renewals_1946(): ...  # 3 renewal records from a fixture excerpt of catalogofcopyr413libr: title, person, original date, renewal number
```

(Add `tests/fixtures/catalogue/cce/1946_renewals.txt`, one page from `catalogofcopyr413libr_djvu.txt`, in this task.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `docker compose run --rm test pytest tests/unit/catalogue/cce/test_cce_fields.py -v`
Expected: FAIL (`catalogue.cce.fields` missing)

- [ ] **Step 3: Implement `model.py` and `fields.py`**

Title = text up to the first `;` or `:` that is followed by a role or description word; inverted articles "Old (The) love" → "The old love"; capitals (1906–1915) → sentence case (first letter upper). Role phrases: `words and music by`, `words by`, `music by`, `w and m`, `w & m`, `w and melody`, `w & melody`, `w`, `m`, `melody`, `arr. by`/`arr.`, `tr.`, `text von`, `musik von`, `von` (= words_and_music when alone), `of <Country>` and `both of <Country>`. Names end at the next role phrase, `;`, `©`, or a format word (`pf.`, `4to.`, `orch.`). `©` date + `E pub./unp./for.` or `C` + number + claimant (text after the number up to the entry end).

- [ ] **Step 4: Run tests to verify they pass**

Run: `docker compose run --rm test pytest tests/unit/catalogue/cce -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add catalogue/cce tests/unit/catalogue/cce tests/fixtures/catalogue/cce
git commit -m "Parse CCE entry fields and 1946 renewals" -m "Refs #71"
```

---

### Task 3: Name index and full names

**Files:**
- Create: `catalogue/cce/index.py`
- Test: `tests/unit/catalogue/cce/test_cce_index.py`

**Interfaces:**
- Consumes: `model.Entry`, `model.Person`, `model.surname_key`, index lines from `segment.split_volume`.
- Produces:
  - `index.IndexLine(year: int, surname: str, given: str | None, title: str | None, numbers: tuple[int, ...], see: str | None)` frozen dataclass; `see` holds the target of `pseud. See …`.
  - `index.parse_index(lines: list[str], year: int) -> list[IndexLine]` — handles `Surname (Given) Title. 1234.`, `Surname (Given):` followed by title lines, `—Continued`, numbers on the next line, several numbers `6463, 6464`.
  - `index.attach(entries: list[Entry], lines: list[IndexLine]) -> IndexStats` — sets `Person.full_name` (`"Given Surname"`) on agreeing persons and adds `(index name, see target)` to the entry's `pseudonyms`; join key `(year, number)` across all files of that year (an index in the second-half file covers the first half).
  - `index.IndexStats(lines: int, pointing_to_entry: int, agreeing: int)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_parse_index_forms():
    lines = parse_index(fixture_lines("1929_index.txt"), 1929)
    assert IndexLine(1929, "Zoltai", "Matthew", "Bells of St. Mary’s", (9892,), None) in lines
    assert IndexLine(1929, "Zoltai", "Stephen", "River, river", (6463, 6464), None) in lines
    assert any(l.surname == "Zucca" and l.see == "Castle (A. Z.)" for l in lines)

def test_attach_full_name_when_surname_and_initials_agree():
    e = entry(1929, 14093, persons=[Person("L. W. Wright", "words_and_music", None)])
    stats = attach([e], [IndexLine(1929, "Wright", "Leo W.", "Old Los Angeles", (14093,), None)])
    assert e.persons[0].full_name == "Leo W. Wright" and stats.agreeing == 1

def test_no_attach_when_initial_disagrees():
    e = entry(1929, 14093, persons=[Person("L. W. Wright", "words_and_music", None)])
    attach([e], [IndexLine(1929, "Wright", "Mary", None, (14093,), None)])
    assert e.persons[0].full_name is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `docker compose run --rm test pytest tests/unit/catalogue/cce/test_cce_index.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `parse_index` and `attach`** (initials compatible as in `catalogue.persons` name keys: an initial agrees with any given name starting with it).

- [ ] **Step 4: Run tests to verify they pass** — same command, Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add catalogue/cce/index.py tests/unit/catalogue/cce/test_cce_index.py
git commit -m "Attach full names from the CCE name index" -m "Refs #71"
```

---

### Task 4: Snapshot, quality figures and `parse`/`sample` commands

**Files:**
- Create: `catalogue/cce/snapshot.py`, `catalogue/cce/quality.py`, `catalogue/cce/__main__.py`
- Test: `tests/unit/catalogue/cce/test_cce_snapshot.py`, `tests/unit/catalogue/cce/test_cce_quality.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces:
  - `snapshot.SNAPSHOT_FILE = "cce-music-1906-1946.jsonl.gz"`, `snapshot.QUALITY_FILE = "cce-quality-1906-1946.json"`, `snapshot.FAILED_FILE = "cce-failed-1906-1946.jsonl.gz"`.
  - `snapshot.parse_all(cce_dir: Path) -> ParseResult` — selects volumes, reads `djvu_txt/<file>`, segments, parses, attaches index per year; logs `Progress` per volume.
  - `snapshot.ParseResult(entries: list[Entry], failed: list[RawEntry], quality: list[VolumeQuality])`.
  - `snapshot.write(result: ParseResult, cce_dir: Path) -> None`; `snapshot.read(path: Path) -> Iterator[Entry]`.
  - `quality.VolumeQuality(volume: str, year: int, first: int, last: int, parsed: int, failed: int, missing: list[int], duplicates: list[int], complete: dict[str, float], index_used: bool, index_lines: int, index_agreeing: int)`; `complete` keys `title`, `person`, `reg_date`, `reg_number`.
  - `quality.for_volume(volume, entries, failed, stats: IndexStats | None) -> VolumeQuality`.
  - `quality.two_scan_agreement(a: list[Entry], b: list[Entry]) -> float` — share of entry numbers present in both with equal `(title, persons names, reg_number)`.
  - `quality.render(quality: list[VolumeQuality], two_scan: float) -> str` (Markdown table per volume + totals).
  - CLI: `python -m catalogue.cce parse <cce_dir>` writes snapshot, failed and quality files and prints the Markdown; `python -m catalogue.cce sample <cce_dir> --n 200 --seed 1` writes `cce-agent-sample.jsonl` (entry JSON + raw text) for the agent review.

- [ ] **Step 1: Write the failing tests**

```python
def test_snapshot_round_trip(tmp_path):
    result = ParseResult([entry(1929, 14110)], [], [])
    write(result, tmp_path)
    assert list(read(tmp_path / SNAPSHOT_FILE)) == result.entries

def test_volume_quality_counts_missing_and_duplicates():
    q = for_volume(vol, entries_with_numbers([1, 2, 2, 4]), failed=[raw(5)], stats=None)
    assert (q.first, q.last, q.missing, q.duplicates, q.failed) == (1, 5, [3], [2], 1)
    assert q.index_used is False

def test_two_scan_agreement():
    assert two_scan_agreement([entry(1923, 1, title="A"), entry(1923, 2, title="B")],
                              [entry(1923, 1, title="A"), entry(1923, 2, title="C")]) == 0.5

def test_parse_all_on_fixture_dir(tmp_path):  # volumes.tsv with one row pointing to a fixture copied as djvu_txt/<file>
    result = parse_all(tmp_path)
    assert result.quality[0].parsed >= 18 and result.quality[0].missing == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `docker compose run --rm test pytest tests/unit/catalogue/cce -v`
Expected: FAIL

- [ ] **Step 3: Implement `snapshot.py`, `quality.py`, `__main__.py`** (CLI in the style of `catalogue/works/__main__.py`; the two 1923 scans `catalogofcopy183libr`/`catalogofcopyr183libr` both parse, only the first goes into the snapshot, both feed `two_scan_agreement`).

- [ ] **Step 4: Run tests to verify they pass** — Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add catalogue/cce tests/unit/catalogue/cce
git commit -m "Write the CCE snapshot with quality figures" -m "Refs #71"
```

---

### Task 5: CCE pieces and the matcher

**Files:**
- Create: `catalogue/cce/pieces.py`, `catalogue/cce/match.py`
- Test: `tests/unit/catalogue/cce/test_cce_match.py`

**Interfaces:**
- Consumes: `model.Entry`, `model.surname_key`, `catalogue.works.text.normalize`, `trigram_similarity`, `catalogue.works.model.TitleSegment`.
- Produces:
  - `pieces.Piece(key: str, title: str, surnames: frozenset[str], entry_ids: tuple[str, ...], full_names: dict[str, str])` — `key = normalize(title) + "|" + ",".join(sorted(surnames))`; `surnames` from persons with role music, words or words_and_music; arranger entries (`repeat_title` or only an arranger besides the original persons) join the piece of their original; `full_names` maps surname key → longest full name seen.
  - `pieces.group(entries: Iterable[Entry]) -> list[Piece]`.
  - `match.CceIndex.from_pieces(pieces: list[Piece]) -> CceIndex`.
  - `match.CceIndex.match(segments: list[TitleSegment], composer_keys: set[str]) -> MatchResult`.
  - `match.MatchResult(pieces: list[Piece], title_only: list[Piece])` — `pieces`: title (segment title, translation or parent) equal after `normalize` or similarity ≥ 0.8 **and** surname overlap; `title_only`: title agrees, no surname overlap (or no composer keys).

- [ ] **Step 1: Write the failing tests**

```python
def test_same_title_different_composers_are_two_pieces():
    ps = group([entry(title="Once upon a time", persons=[("Anna Priscilla Risher", "music")]),
                entry(title="Once upon a time, sad rag doll", persons=[("K. Malone", "words_and_music")]),
                entry(title="Once upon a time", persons=[("Jerome Kern", "music")])])
    assert len(ps) == 3

def test_arrangement_joins_original():
    ps = group([entry(1, title="Old Milaca trail", persons=[("G. C. Joslyn", "words_and_music")]),
                entry(2, title="Old Milaca trail", persons=[("G. C. Joslyn", "words_and_music"), ("C. F. Kelsey", "arranger")])])
    assert len(ps) == 1 and len(ps[0].entry_ids) == 2

def test_match_needs_title_and_surname():
    idx = CceIndex.from_pieces(group([entry(title="One sweet kiss", persons=[("Al Jolson", "words_and_music"), ("Dave Dreyer", "words_and_music")])]))
    assert len(idx.match([seg("One Sweet Kiss")], {"dreyer"}).pieces) == 1
    r = idx.match([seg("One Sweet Kiss")], {"berlin"})
    assert r.pieces == [] and len(r.title_only) == 1

def test_side_without_credits_is_title_only():
    r = idx.match([seg("One sweet kiss")], set())
    assert r.pieces == [] and len(r.title_only) == 1

def test_fuzzy_title_threshold():
    assert idx.match([seg("One sweet kis")], {"jolson"}).pieces          # similarity >= 0.8
    assert not idx.match([seg("One sweet day")], {"jolson"}).pieces

def test_parent_title_matches():
    assert idx_show.match([seg("Selection", parent="The antique shop")], {"beghon"}).pieces
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `docker compose run --rm test pytest tests/unit/catalogue/cce/test_cce_match.py -v`
Expected: FAIL

- [ ] **Step 3: Implement** — exact titles via a dict `normalized title → pieces`; fuzzy via a surname-keyed list of pieces (only pieces sharing a surname with the side are compared by trigram, so the fuzzy step stays small); title-only lookups use the exact dict only.

- [ ] **Step 4: Run tests to verify they pass** — Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add catalogue/cce/pieces.py catalogue/cce/match.py tests/unit/catalogue/cce/test_cce_match.py
git commit -m "Group CCE entries into pieces and match sides" -m "Refs #71"
```

---

### Task 6: Read-only measurement and report

**Files:**
- Create: `catalogue/cce/measure.py`
- Modify: `catalogue/cce/__main__.py` (add `measure`)
- Modify: `tests/works_helpers.py` (optional `label` per side in `Sides.derive`/`record`, default `"Odeon"`)
- Test: `tests/integration/catalogue/cce/test_cce_measure.py`

**Interfaces:**
- Consumes: `snapshot.read`, `pieces.group`, `match.CceIndex`, `catalogue.works.titles.parse_title`, `catalogue.works.build._credits` (composer keys per mention), `catalogue.db.connect`.
- Produces:
  - `measure.US_LABELS` (the regex from Global Constraints).
  - `measure.run(conn, snapshot_path: Path, *, sample: int | None = None, seed: int = 1, batch: int = 5000) -> Report`.
  - `measure.Report(group_counts: dict[str, dict[str, int]], examples: dict[str, list[dict]], local_works_anchored: int, gnd_agreement: tuple[int, int], full_names: tuple[int, int], pseudonyms: tuple[int, int], seconds: float, sides: int)`:
    - `group_counts[scope][state]` with scope `us`/`other`, state `gnd`/`local`/`none`, plus keys `matched`, `ambiguous`, `title_only` per scope and state (e.g. `group_counts["us"]["local_matched"]`).
    - `local_works_anchored`: distinct local `work.id` whose linked sides have at least one match.
    - `gnd_agreement = (agreeing, matched)` for sides linked to a GND work: composer key of the GND work in the matched piece's surnames and title similarity ≥ 0.8 to the GND work title.
    - `full_names = (local composers with surname/initials only that get a CCE full name, local composers with surname/initials only)`, counted on distinct `work.composer_text` of local works linked to matched sides.
    - `pseudonyms = (pairs found, pairs with a name in mention_person.name_as_credited)`.
  - `measure.render(report: Report, quality_md: str) -> str` — Markdown: scope, runtime, the count table, the figures above, 10 examples per figure (side title, label, credits, piece title, entry ids), then the quality section.
  - CLI: `python -m catalogue.cce measure <cce_dir> [--sample N] [--seed 1]` writes `<cce_dir>/cce-report-<date>.md` and prints it.
  - Each batch opens a read-only transaction (`set transaction read only`) with `set local statement_timeout = '120s'`; the work state per side comes from `mention_work` (status ≠ rejected) joined to `work.origin`, `mention_no_work` excluded.

- [ ] **Step 1: Write the failing test** (integration, `catalogue_test`)

```python
def test_measure_counts_us_side_with_local_work(conn, tmp_path):
    import_sides(conn, record("a", "One Sweet Kiss", [("Dave Dreyer", "Composed By")], label="Victor"),
                       record("b", "One Sweet Kiss", [("Irving Berlin", "Composed By")], label="Victor"),
                       record("c", "One Sweet Kiss", [("Dave Dreyer", "Composed By")], label="Odeon"))
    build_works(conn)                        # existing work build: all three get local works
    path = write_snapshot_entries(tmp_path, [entry(1929, 14110, title="One sweet kiss",
                                  persons=[("Al Jolson", "words_and_music"), ("Dave Dreyer", "words_and_music")])])
    r = run(conn, path)
    assert r.group_counts["us"]["local_matched"] == 1
    assert r.group_counts["us"]["local_title_only"] == 1
    assert r.group_counts["other"]["local_matched"] == 1

def test_measure_writes_nothing(conn, tmp_path):
    before = table_row_counts(conn)
    run(conn, path)
    assert table_row_counts(conn) == before

def test_render_lists_examples(conn, tmp_path):
    md = render(run(conn, path), "quality")
    assert "One Sweet Kiss" in md and "catalogofcopyrig243libr#14110" in md
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `docker compose run --rm test pytest tests/integration/catalogue/cce -v`
Expected: FAIL

- [ ] **Step 3: Implement `measure.py` and the `measure` command** (sides read in id batches with `Progress`; `--sample N` picks N side ids with `setseed(seed/…)` + `order by random()` once, then batches).

- [ ] **Step 4: Run tests to verify they pass**

Run: `docker compose run --rm test pytest tests/integration/catalogue/cce tests/unit/catalogue/cce tests/integration/catalogue/works/test_work_build.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add catalogue/cce tests/works_helpers.py tests/integration/catalogue/cce
git commit -m "Measure the CCE gain read-only against the catalogue" -m "Refs #71"
```

---

### Task 7: Runs, agent review and report in #71

No new code unless a run shows a parser bug (fix it test-first in the owning task's module, commit with `Refs #71`).

- [ ] **Step 1: Parse all volumes** on the host:
  `.venv\Scripts\python -m catalogue.cce parse D:/catalogue-data/cce`
  Expected: snapshot, failed and quality files in `D:\catalogue-data\cce\`; quality table printed. If total number coverage < 90 % or any volume < 70 %, look at that volume's failed entries, fix the parser, rerun.

- [ ] **Step 2: Agent review** — `python -m catalogue.cce sample D:/catalogue-data/cce --n 200 --seed 1`; dispatch one fresh agent with `cce-agent-sample.jsonl`: for each entry mark `title`, `persons`, `roles`, `reg_date`, `claimant` right/wrong against the raw text; write `cce-agent-verdicts.jsonl`. Put the error rate per field into the quality section of the report.

- [ ] **Step 3: Runtime estimate** — check `pg_stat_activity` (no other long query), then
  `CATALOGUE_DATABASE_URL=postgresql://eerc:dev-password@localhost:5432/catalogue .venv\Scripts\python -m catalogue.cce measure D:/catalogue-data/cce --sample 10000`
  Extrapolate to all ~1.56 M sides from `Report.seconds`; post the estimate in #71 and ask the owner before the full run if it exceeds 30 minutes.

- [ ] **Step 4: Full measurement** — same command without `--sample` (after OK if needed).

- [ ] **Step 5: Report** — post the generated Markdown as a comment in #71 (`gh issue comment 71 --body-file …`).

- [ ] **Step 6: Branch done** — commit spec and plan if not yet, push `feature/cce-measure-71`, open a PR with `Refs #71` (the decision about the build stays open in #71).
