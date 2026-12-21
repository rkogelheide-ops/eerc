# Package 5: works on the piece itself – Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** More sides land on the part work and on the authority work: parts named in a quoted tail (#247), learned title variants (#238, work titles only), merged GND duplicates (#172).

**Architecture:** Matcher changes stay pure in `catalogue/works/matching.py`. Learned variants and duplicate merges are mined read-only from the last build into two reviewed CSV files under `catalogue/data/`; one function (`catalogue.works.reviewed.apply_reviewed`) loads both right after the GND anchors, in B3 (`rebuild/stage_b_works.py`) and in `anchors.run`. A read-only rematch report measures every step against the stored links before a build.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL, pytest; Docker Compose for integration tests.

**Spec:** `docs/superpowers/specs/2026-12-21-works-on-piece-design.md`

## Global Constraints

- Bar per step (owner, 2026-12-21): the owner checks 30 moved sides (learned variants: 50 pairs; merges: the merge sample); ≥ 90 % right (27 of 30). Below that, tighten the rule before a build.
- Learned titles match only with a composer, or as a part title when the side names the parent; never in `title_only`, `_large_work` or `_person_match` without a parent.
- Links made only by a learned title carry method `learned_variant` (confidence 0.8) or `learned_part` (0.8); never fuzzy-matched; never used as evidence by the mining scripts.
- Mining groups by matrix recording: `coalesce(m.own_recording_id, m.recording_id)`.
- Strong evidence methods for mining: `composer_exact`, `parent_part`, `composer_person`, `composer_variant`.
- Different parents never merge (#172).
- Migrations change the schema only; no backfill. Local full builds only with the owner's OK (~3 h, next build 17; check disk ≥ 11 GB free and `pg_stat_activity` first).
- Exploratory/mining queries set `statement_timeout`; every long step logs with `catalogue.progress.Progress`.
- Commits name the issue (`Refs #247` etc.); PR descriptions `Closes`/`Refs`.
- Unit tests: `.venv\Scripts\python.exe -m pytest tests/unit`. Full suite `docker compose run --rm test` only when no build runs.

## Review Focus

1. `Aria : "Opera"` (`È il sol dell'anima : "Rigoletto"`) must still land on the aria after Task 2: the parent text is searched for parts only when the *title* matched a work with parts. Test in Task 2.
2. A learned title equal to another composer's GND title must not link sides of that other composer. Test in Task 5.
3. A CSV row whose GND id is not in the snapshot (record withdrawn) must be skipped with a count, not crash B3. Test in Task 7.
4. A merge row whose two works are already one (redirect exists) or form a chain (A→B, B→C) must resolve to one keeper, no cycle. Test in Task 10.
5. Repeat runs: `apply_reviewed` twice on the same schema writes nothing the second time. Test in Task 7.

---

## Phase A: parts named in the quoted tail (#247), PR 1

### Task 1: rematch report

**Files:**
- Modify: `catalogue/works/evaluate.py`, `catalogue/works/__main__.py`, `catalogue/works/build.py` (`load_index`)
- Test: `tests/integration/catalogue/works/test_work_evaluate.py`

**Interfaces:**
- Produces: `load_index(conn, learned: Sequence[tuple[int, str, str]] = ()) -> tuple[WorkIndex, str]` – `learned` rows are `(work_id, normalized, composer_key)` added with kind `learned` in memory only.
- Produces: `evaluate.rematch(conn, *, scope: str, n: int = 30, seed: int = 1, learned=()) -> RematchReport` with `RematchReport(sides: int, moved: Counter[tuple[str, str]], cases: list[ReviewCase])`; `moved` key is `(old method set joined by "+", new method set)`, counted only when the work set changed; `cases` are n moved sides drawn by `md5(mention_id || seed)`.
- Scopes: `parts` = sides whose only link is a work that has parts; `local` = sides linked only to a local work; `all` = every public side.
- CLI: `python -m catalogue.works report rematch <scope> [--n 30] [--variants CSV]`; renders counts table + cases with `render_samples`.

- [ ] **Step 1:** Write `test_rematch_counts_a_side_moved_from_opera_to_aria`: with `gnd_loaded`, import a side whose stored link is set by hand to the opera with method `composer_exact`, title `Rigoletto : La donna è mobile`, composer Verdi; `rematch(conn, scope="parts").moved` has one entry `("composer_exact", "parent_part")` and `cases[0].side_title` is that title. Use the fixture works in `tests/fixtures/works/gnd_works.jsonl`; add Rigoletto/La donna è mobile there if missing.
- [ ] **Step 2:** Run `docker compose run --rm test pytest tests/integration/catalogue/works/test_work_evaluate.py -k rematch` → FAIL.
- [ ] **Step 3:** Implement. Rematch uses the same inputs as B3 (`_credits`, `_persons`, `parse_title`, `match`) in batches of `build.BATCH`; read-only, `statement_timeout` 600 s; `Progress("rematch", total)`.
- [ ] **Step 4:** Run the test → PASS.
- [ ] **Step 5:** Commit `Add a read-only rematch report for work links` + `Refs #247`.

### Task 2: search parts in the quoted tail

**Files:**
- Modify: `catalogue/works/matching.py` (`_match_segment`, `_match_without_composer`, module docstring)
- Test: `tests/unit/catalogue/works/test_work_matching.py` (OPERA fixture; add `(40, "La bohème", "preferred", "puccini")`, `(41, "Che gelida manina", "preferred", "puccini")`, parents `41: 40`)

**Interfaces:** none new; `match()` unchanged.

- [ ] **Step 1:** Write tests:
  - `test_quoted_part_after_opera_lands_on_the_part`: `run(opera, 'La bohème : "Che gelida manina"', keys={"puccini"})` → `(41, "parent_part")`; also `'Rigoletto : "Ach, wie so trügerisch"'` with `{"verdi"}` → `(21, "parent_part")`.
  - `test_quoted_opera_after_aria_still_lands_on_the_aria`: `'La donna è mobile : "Rigoletto"'` with `{"verdi"}` → `(21, "composer_exact")`.
  - `test_quoted_part_after_opera_without_composer`: `'Rigoletto : "La donna è mobile"'`, no keys → `(21, "parent_part")`.
  - `test_quoted_unknown_part_keeps_the_opera`: `'Rigoletto : "Arie der Maddalena"'` with `{"verdi"}` → `(20, "composer_exact")`.
- [ ] **Step 2:** `.venv\Scripts\python.exe -m pytest tests/unit/catalogue/works/test_work_matching.py -k quoted` → first and third FAIL.
- [ ] **Step 3:** Composer path: pass `texts + [(seg.parent, False)]` to `_with_parts` when `seg.parent` is set. Composer-less path: when `seg.parent` names no large work, try `_large_work(seg.title, index, preferred_only=False)` and search its parts in `[(seg.parent, False)] + texts[1:]`; fall back to today's behaviour.
- [ ] **Step 4:** Run the whole file → PASS (no old test changes).
- [ ] **Step 5:** Commit `Search the parts of a work in the quoted tail` + `Refs #247`.

### Task 3: measure, review, PR

- [ ] **Step 1:** Check `pg_stat_activity`; run `MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps catalogue python -m catalogue.works report rematch parts --n 30 > <scratchpad>/rematch-247.md`. Note runtime.
- [ ] **Step 2:** Give the owner the 30 cases (side title, credits, old → new work). Bar: ≥ 27 right. Below: tighten Task 2 and repeat.
- [ ] **Step 3:** Comment on #247: counts before/after per method, the sample verdict, runtime.
- [ ] **Step 4:** Full suite; push branch; open the PR with `Refs #247` (not `Closes`: #247 is done only after the gate numbers of Task 13).

## Phase B: spelling variants of part titles (spec step 2)

### Task 4: recount and decide

- [ ] **Step 1:** With Task 2 merged locally, `report rematch parts --n 30`; list remaining sides on a work with parts whose title carries more than the work title, grouped by normalised tail (top 30 with counts).
- [ ] **Step 2:** Comment the table on #140 and ask the owner whether a `_find_part` change is worth it. If yes, it becomes its own task with tests from those rows (strip a leading form word such as `canzone`, try each ` - `/`:` piece) and the same bar; if no, note "not needed" on #140.

## Phase C: learned work title variants (#238), PR 2

### Task 5: `learned` titles in the index

**Files:**
- Create: `catalogue/db/migrations/027_work_title_learned.sql` (drop and re-add the `work_title.kind` check with `'learned'`; schema only)
- Modify: `catalogue/works/matching.py`, `catalogue/works/build.py` (`load_index` reads `learned` rows like the others; version string gets `md5(string_agg(work_id || ':' || normalized, ',' order by work_id, normalized))` of the learned rows)
- Test: `tests/unit/catalogue/works/test_work_matching.py`

**Interfaces:**
- Constants: `LEARNED = 0.8`; methods `learned_variant`, `learned_part`.
- `WorkIndex.from_rows` accepts kind `learned`; learned titles go to `by_title`, `by_composer` and `part_titles`, but not into trigram sets (`_ComposerGrams`, part trigrams) – exact and contained only.

- [ ] **Step 1:** Tests with an index where work 21 also has `("comme la plume au vent", "learned", "verdi")` and work 8 (Gounod "Ave Maria") stays as is:
  - `test_learned_part_title_with_composer`: `'Rigoletto : "Comme la plume au vent"'`, `{"verdi"}` → `(21, "learned_part")`, confidence 0.8.
  - `test_learned_part_title_with_named_parent_without_composer`: `'Comme la plume au vent : "Rigoletto"'`, no keys → `(21, "learned_part")`.
  - `test_learned_title_without_composer_or_parent_links_nothing`: `'Comme la plume au vent'`, `discogs`, no keys → `[]`.
  - `test_learned_title_of_one_composer_does_not_link_another`: learned `("ave maria", "learned", "schubert")` on work 7; side `Ave Maria`, `{"gounod"}` → `(8, "composer_exact")` only.
  - `test_learned_title_is_not_fuzzy_matched`: `'Rigoletto : "Comme la plume au vant"'`, `{"verdi"}` → `(20, "composer_exact")`.
- [ ] **Step 2:** Run `-k learned` → FAIL.
- [ ] **Step 3:** Implement: a hit on a `learned` title gets the learned method/confidence instead of `composer_exact`/`parent_part`; `_title_only`, `_large_work`, `_person_match` skip `learned`; migration file.
- [ ] **Step 4:** Unit tests PASS; `docker compose run --rm test pytest tests/integration/catalogue/works` PASS (migration applies).
- [ ] **Step 5:** Commit `Match learned work titles only with a composer or a named parent` + `Refs #238`.

### Task 6: mining script

**Files:**
- Create: `catalogue/works/variants.py`, `tests/unit/catalogue/works/test_work_variants.py`, `tests/integration/catalogue/works/test_work_variants_mine.py`
- Modify: `catalogue/works/__main__.py`

**Interfaces:**
- `VARIANTS_CSV = Path(catalogue/data/work_title_variants.csv)`; columns `title, normalized, composer_key, gnd, kind, support, share` (`kind` = `part` | `work`).
- `@dataclass(frozen=True) Observation(group: int, normalized: str, title: str, composer_key: str, gnd: str, kind: str)`
- `aggregate(obs: Iterable[Observation], min_support: int = 2, min_share: float = 0.75) -> list[VariantRow]` – pure. Support = distinct groups per (normalized, composer_key, gnd); share = support / distinct groups of (normalized, composer_key) over all gnds. Drops: normalized already a GND title of that work, in `GENERIC_TITLES`, only `TEMPO_WORDS`, matches `_DESIGNATION`, shorter than 4 characters.
- `observations(conn) -> Iterator[Observation]` – SQL: a *weak* side (no link, only `local`, or only a work with parts) with a composer key; its group's other sides' links with a strong method to a GND work whose `composer_key` equals the weak side's key. Text pieces of the weak side = segment title, translations and `seg.parent` from `parse_title` (pieces equal to the parent's titles skipped).
- `mine(conn, out: Path, review: Path, n: int = 50) -> dict[str, int]` writes the CSV and a review Markdown: n random rows, each with up to 3 supporting side titles, credits and source ids.
- `read(path: Path) -> list[VariantRow]`.
- CLI `python -m catalogue.works mine-variants <out.csv> <review.md> [--min-support 2] [--min-share 0.75] [--sample N]` (`--sample`: only N groups, for the runtime estimate).

- [ ] **Step 1:** Unit tests for `aggregate`: 3 groups "ach wie so trugerisch"→La donna (part) and 1 group →Questa o quella gives one row, support 3, share 0.75; 1 group only → no row; share 0.6 → no row; normalized equal to the work's own title → no row; "andante" → no row.
- [ ] **Step 2:** Integration test `test_mine_learns_a_translation_from_a_shared_matrix`: two records with the same matrix, one titled `Rigoletto : La donna è mobile` (Verdi, links to the aria), one `Rigoletto : Comme la plume au vent` (Verdi); a second matrix pair the same; `mine(..., min_support=2)` writes one row `comme la plume au vent, verdi, <aria gnd>, part, 2, 1.0`.
- [ ] **Step 3:** Run → FAIL; implement; run → PASS.
- [ ] **Step 4:** Commit `Mine work title variants from sides of one matrix` + `Refs #238`.

### Task 7: load reviewed rows (`apply_reviewed`)

**Files:**
- Create: `catalogue/works/reviewed.py`, `tests/integration/catalogue/works/test_work_reviewed.py`
- Modify: `rebuild/stage_b_works.py` (after `anchors.load`, before `load_index`), `catalogue/works/anchors.py` (`run`, after `load`)

**Interfaces:**
- `apply_reviewed(conn, variants: Path = VARIANTS_CSV, merges: Path = MERGES_CSV) -> dict[str, int]` – inserts `work_title(kind='learned', source='mined')` for each variant row (work by GND id), `on conflict do nothing`; deletes `mined` rows no longer in the file; merges come in Task 11 (missing file = no rows). Returns `learned_added`, `learned_removed`, `learned_unknown_gnd`. No commit (caller's transaction).

- [ ] **Step 1:** Tests: a row loads as `learned`; unknown GND id counted, not raised; second call returns 0 added / 0 removed; a row removed from the file is deleted.
- [ ] **Step 2:** FAIL → implement → PASS; `tests/rebuild/test_build.py` still PASS (rebuild and today path load the same file).
- [ ] **Step 3:** Commit `Load reviewed work title variants with the anchors` + `Refs #238`.

### Task 8: mine, review, measure, PR

- [ ] **Step 1:** `pg_stat_activity`; `mine-variants --sample 10000`; extrapolate runtime; then the full run into the scratchpad.
- [ ] **Step 2:** Comment on #238: counts (groups, observations, rows kept per kind), top 30 variants, runtime.
- [ ] **Step 3:** Owner reviews 50 rows of the review Markdown; bar ≥ 45 right. Below: raise thresholds, mine again.
- [ ] **Step 4:** Commit the CSV to `catalogue/data/work_title_variants.csv` (`Add reviewed work title variants` + `Refs #238`).
- [ ] **Step 5:** `report rematch parts --variants catalogue/data/work_title_variants.csv` and `report rematch local --variants ...`; owner checks 30 moved sides (bar 27); counts on #238 and #140.
- [ ] **Step 6:** Full suite; PR `Refs #238, #140`.

## Phase D: GND duplicates (#172), PR 3

### Task 9: duplicate rule (pure)

**Files:**
- Create: `catalogue/works/duplicates.py`, `tests/unit/catalogue/works/test_work_duplicates.py`

**Interfaces:**
- `@dataclass(frozen=True) WorkInfo(id: int, gnd: str, composer: str, preferred: frozenset[str], catalogue_no: str | None, parent: int | None)` – `composer` is the person id as text, else the composer key.
- `@dataclass(frozen=True) Pair(a: int, b: int, reason: str)`; reasons `same_parent`, `no_parent`, `one_parent`.
- `pairs(works: Iterable[WorkInfo]) -> list[Pair]`: same composer, a shared preferred title that is not generic (`GENERIC_TITLES`, only `TEMPO_WORDS`, bare number), catalogue numbers equal or one missing; parents equal (`same_parent`), both none (`no_parent`), one none (`one_parent`); different parents → no pair.
- `groups(pairs: list[Pair], sides: dict[int, int]) -> list[tuple[int, list[int], str]]` – union-find; keeper = most sides, tie → lowest GND id string; reason = the weakest reason in the group (`one_parent` < `no_parent` < `same_parent`).

- [ ] **Step 1:** Tests for each reason, different parents, conflicting catalogue numbers (`BWV 696` vs `BC A 13`), generic title (`Adagio`), group of three with keeper by sides.
- [ ] **Step 2:** FAIL → implement → PASS.
- [ ] **Step 3:** Commit `Find GND duplicate works by composer, title and parent` + `Refs #172`.

### Task 10: mine merges

**Files:**
- Modify: `catalogue/works/duplicates.py`, `catalogue/works/__main__.py`
- Test: `tests/integration/catalogue/works/test_work_duplicates_mine.py`

**Interfaces:**
- `MERGES_CSV = Path(catalogue/data/work_merges.csv)`; columns `keep_gnd, drop_gnd, reason, sides_keep, sides_drop, sides_both`.
- `mine(conn, out: Path, review: Path, n_per_reason: int = 30) -> dict[str, int]`; works resolved through `work_redirect` first (existing merges count as one work).
- CLI `python -m catalogue.works mine-merges <out.csv> <review.md>`.

- [ ] **Step 1:** Integration test with two fixture GND works of one composer and title (Vesti la giubba shape) and sides on both: one row, keeper = more sides, `sides_both` right; an existing redirect between them → no row.
- [ ] **Step 2:** FAIL → implement → PASS; commit `Mine GND duplicate merges for review` + `Refs #172`.

### Task 11: apply merges in B3

**Files:** Modify `catalogue/works/reviewed.py`; test in `tests/integration/catalogue/works/test_work_reviewed.py`.

- `apply_reviewed` also writes `work_redirect(drop → keep)` for each merge row (works by GND id; links do not exist yet in B3; in `anchors.run` on a live schema it calls `merge_works` instead when the drop work has links); skips rows whose redirect exists; resolves chains so no redirect points to a redirected work. Adds counts `merged`, `merge_unknown_gnd`.

- [ ] **Step 1:** Tests: redirect written and `load_index` folds the drop work's titles into the keeper; second call writes nothing; chain A→B, B→C ends as A→C, B→C.
- [ ] **Step 2:** FAIL → implement → PASS; `tests/rebuild/test_build.py` PASS. Commit `Apply reviewed GND duplicate merges with the anchors` + `Refs #172`.

### Task 12: review, measure, PR

- [ ] **Step 1:** `mine-merges` on the live schema (runtime noted); comment counts per reason on #172.
- [ ] **Step 2:** Owner reviews 30 per reason; bar ≥ 27 each. `one_parent` rows only if the owner says so (#172 point 3); add `vorspiel` and other confirmed section names to `GENERIC_TITLES` if the sample shows them.
- [ ] **Step 3:** Commit the CSV; PR `Refs #172`. The effect of merges is measured in build 17 (the rematch report does not apply redirects).

## Phase E: build, gate, #171

### Task 13: build 17 and gate

- [ ] **Step 1:** Ask the owner for OK; check disk and `pg_stat_activity`; build 17 per README "Build the catalogue".
- [ ] **Step 2:** Gate into `run-<date>-build17`, `works report recall`; comment on #100 (A on piece, F3, #67) and on #247, #238, #172; close issues whose "Done when" is fully met (staging items stay open).

### Task 14: recount #171

- [ ] **Step 1:** Run the counting script from #171 on build 17; comment the table; ask the owner whether the start-of-title rule is still needed.
