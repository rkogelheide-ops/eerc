# Works for the launch Implementation Plan

> Outcome: only Tasks 0-3 (signals #180, duplicates #172) shipped; the later tasks stay on the local branch `feature/works-launch`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One correct work page per piece: drop contradicting composer_fuzzy links (#180), merge duplicate GND works (#172), use the entries of one recording as evidence (#140), add title rules (#171, #140), then recount #259.

**Architecture:** A pure signals module (catalogue numbers, member numbers, key, genre) feeds the matcher. Matching becomes recording-aware: one function matches all confirmed entries of a recording together and is called by both the rebuild stage B3 and the incremental `build-works`. Duplicate anchor works are merged by redirects before the index is built. Every rule has its own switch; one rule version `works-6`; one full build after the owner's OK.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL, pytest in Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-23-works-launch-design.md`

## Global Constraints

- Work in the worktree `../mein-projekt-works`, branch `feature/works-launch` (one PR per issue group, see "PRs").
- Tests only under the own project name: `docker compose -p eerc-works run --rm test pytest <path> -q`, run from the worktree. Never while a local build or data run is going.
- No full run (local or staging) and no write to the local `catalogue` database without the owner's OK. Reports against `catalogue` are read-only, with `statement_timeout`, after checking `pg_stat_activity`.
- `BUILD_VERSION = "works-6"` (set in Task 2). No full run happens between the PRs; if one does, the next PR bumps the version.
- A recording = its confirmed public entries (`mention.link_status = 'confirmed'`); candidate matrix links neither give nor receive.
- Ties are decided by fixed orders (#208): the same input gives the same links and IDs, independent of batch size and snapshot order.
- New methods and confidences: `recording_composer` = min(found, 0.80); `composer_prefix` = 0.65; `recording_majority` = 0.60. Order: composer_exact > recording_composer > composer_prefix > recording_majority > title_only.
- `WEAK_METHODS` gains `recording_majority` only.
- Commits name the issue (`Refs #180` etc.), English, imperative.
- No migration (`mention_work.method` has no check constraint).

## Review Focus

1. **Sides without a confirmed recording** (most entries): must match exactly as with today's rules plus the per-side rules; recording rules must not touch them. Test in Task 5.
2. **Huge recordings** (many confirmed entries, e.g. a standard Discogs matrix shared by reissues): the fitting check is pairwise; it must stay linear enough. Cap: recordings with more than 200 confirmed entries compare each side only with the first 200 in mention order. Test in Task 6.
3. **Titles with times or ratios** ("3:15", "1:0 für dich") must not split at the colon. Test in Task 7.
4. **A merge group whose keeper is itself a part of a larger work** (same parent rule) must keep `part_of` intact for `_find_part`. Test in Task 3.
5. **Hand decisions** (`work_link_decision`): a rejected link must stay rejected even when a recording rule proposes the same work. Test in Task 6.

## Runtime

Build 17, B3: 1,902 s in total (anchors 573 s, index 15 s, matching 913 s, local works 62 s); B8: 106 s; full build about 3 h. Expected for works-6: signals per work at index time (+ about 30 s for 348k works), recording grouping and fitting (the read-only count over all confirmed entries took about 4 min in Python), borrowed re-match for about 26,000 sides (about 15 s at today's rate). Estimate B3 about 40 min. Task 8 measures it on a 10,000-side recording sample and extrapolates before the owner decides on the full build.

## PRs

- PR 1 (#180): Tasks 1, 2. Task 0 runs before it.
- PR 2 (#172): Task 3.
- PR 3 (#140 evidence): Tasks 4, 5, 6.
- PR 4 (#171, #140 titles): Task 7.
- PR 5 (review tooling): Task 8. Then Task 9 (owner review), Task 10 (gated build).

---

### Task 0: Baseline on build 17

**Files:** none (results go to issue comments).

- [ ] **Step 1: Check the database is free**

Run: `docker compose exec -T db psql -U eerc -d catalogue -c "select pid, now()-query_start, left(query,60) from pg_stat_activity where state <> 'idle' and pid <> pg_backend_pid();"`
Expected: no long-running query. Otherwise ask the owner.

- [ ] **Step 2: Recall test list**

Run: `docker compose cp D:/catalogue-data/works/testlist.csv catalogue:/tmp/testlist.csv` (Git Bash: prefix `MSYS_NO_PATHCONV=1`), then `docker compose exec -T catalogue python -m catalogue.works report recall /tmp/testlist.csv`
Expected: a table with the overall rate; post it on #67 as "baseline build 17".

- [ ] **Step 3: composer_fuzzy sample of 100**

Run: `docker compose exec -T catalogue python -m catalogue.works report sample composer_fuzzy --n 100`
Expected: 100 cases; save as `D:/catalogue-data/works/fuzzy-sample-build17.md`, ask the owner to mark wrong ones later together with Task 9 (one review session).

### Task 1: Signals module

**Files:**
- Create: `catalogue/works/signals.py`
- Test: `tests/unit/catalogue/works/test_work_signals.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Signals: catalogue: frozenset[tuple[str, str]]; members: frozenset[str]; keys: frozenset[tuple[str, bool]]; genres: frozenset[str]` with `def merged(self, other: "Signals") -> "Signals"` and `EMPTY: Signals`.
  - `def text_signals(text: str | None) -> Signals`
  - `def work_signals(titles: Iterable[str], catalogue_no: str | None, work_type: str | None) -> Signals`
  - `def contradicts(side: Signals, work: Signals) -> bool`
  - `def catalogue_conflict(a: Signals, b: Signals) -> bool`

Rules (from the spec): catalogue systems `op`, `kv` (also `K.`), `bwv`, `d`, `hob`, `b`, `rv`, `hwv`, `wwv`, `woo`, `s`, `j`; opus sub-numbers ("op. 101, no. 7", "op. 64, Nr. 6") are member numbers. Members: a number after `Nr.`/`No.`/`N°`/`Nummer`/`number`, or after a genre word ("Concerto No. 20", "Sinfonie Nr. 5", "VII. [Sinfonie]" → "7"). Series numbers ("series, no. 45") are not members: a member number needs a genre word, an opus or "Nr./No." directly after a work title, not after "series"/"serie"/"vol". Keys as (pitch class, major): "Es-Dur" = "E flat major" = ("es", True); "a-Moll" = "A minor" = ("a", False); German "h" = English "b"; English "B flat" = German "b". Genres via a fixed map: symphony (sinfonie, symphonie, symphony, sinfonia), sonata (sonate, sonata, sonatine), concerto (konzert, concerto, concert), quartet, quintet, trio, suite, mass (messe, mass, missa); `work_type` maps through the same table ("sonate" → sonata). `contradicts`: catalogue conflict (same system, disjoint numbers), or keys both present and disjoint, or genres both present and disjoint, or members both present and disjoint.

- [ ] **Step 1: Write the failing tests**

```python
from catalogue.works.signals import Signals, catalogue_conflict, contradicts, text_signals, work_signals

def test_reads_catalogue_member_key_genre():
    s = text_signals("Klaviersonate Nr. 9 E-Dur, op. 14, Nr. 1 : 3. Satz: Rondo")
    assert ("op", "14") in s.catalogue and {"9", "1"} <= s.members
    assert s.keys == {("e", True)} and s.genres == {"sonata"}

def test_english_and_german_keys_are_equal():
    assert text_signals("Concerto in E flat major").keys == text_signals("Konzert Es-Dur").keys

def test_series_number_is_no_member():
    assert text_signals("Concert for trumpet : The 1942 super rhythm-style series, no. 45").members == frozenset()

def test_symphony_movement_contradicts_piano_sonata_scherzo():
    side = text_signals("VII. [Sinfonie], C-Dur : III. Satz: Scherzo")
    work = work_signals(["Scherzo", "Sonaten, Klavier, D 845"], "D 845", "sonate")
    assert contradicts(side, work)

def test_beethoven_op14_contradicts_op22():
    side = text_signals("Klaviersonate Nr. 9 E-Dur, op. 14, Nr. 1 : 3. Satz: Rondo")
    work = work_signals(["Sonaten, Klavier, op. 22 (B-Dur)"], None, "sonate")
    assert contradicts(side, work)

def test_bach_g_major_contradicts_f_minor_fugue():
    assert contradicts(text_signals("Praeludium G-Dur / Fuge a-Moll"),
                       work_signals(["Fuga", "Präludium und Fuge, Orgel, BWV 534 (f-Moll)"], "BWV 534/2", "fuge"))

def test_no_signals_no_contradiction():
    assert not contradicts(text_signals("Ständchen"), work_signals(["Ständchen"], None, None))

def test_catalogue_conflict_only_within_one_system():
    assert catalogue_conflict(text_signals("BWV 696"), text_signals("BWV 697"))
    assert not catalogue_conflict(text_signals("BWV 696"), text_signals("op. 3"))
```

- [ ] **Step 2: Run to see them fail**

Run: `docker compose -p eerc-works run --rm test pytest tests/unit/catalogue/works/test_work_signals.py -q`
Expected: FAIL, `ModuleNotFoundError: catalogue.works.signals`

- [ ] **Step 3: Implement `catalogue/works/signals.py`** (pure, regexes compiled once, no database).

- [ ] **Step 4: Run the tests**

Same command. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "Read catalogue numbers, keys and genres from titles" -m "Refs #180"`

### Task 2: Contradiction filter in matching, rule switches, works-6

**Files:**
- Create: `catalogue/works/rules.py`
- Modify: `catalogue/works/matching.py` (`WorkIndex`, `from_rows`, `_composer_match`, `match`)
- Modify: `catalogue/works/build.py` (`BUILD_VERSION`, `load_index`, `_digest`)
- Test: `tests/unit/catalogue/works/test_work_matching.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `rules.py`: `RULES = ("signals", "duplicates", "borrowed_numbers", "recording_composer", "recording_majority", "whole_disc", "title_tails", "colon_split", "composer_prefix")`, `ALL: frozenset[str]`, `ENABLED: frozenset[str] = ALL` (the switch: remove a name here to leave a rule out of the build), `def parse_without(names: list[str]) -> frozenset[str]` (validates names; for `--without`).
  - `WorkIndex.from_rows(titles, parents, composer_persons=None, work_info: dict[int, tuple[str | None, str | None]] | None = None)` with `work_info[work] = (catalogue_no, work_type)`.
  - `WorkIndex.signals(work_id) -> Signals` (own titles + catalogue_no + work_type, merged with the ancestors', cached).
  - `WorkIndex.numbered_set(work_id) -> int | None`: the parent when the work has a member number and its parent has at least 2 parts with member numbers.
  - `match(segments, composer_keys, index, side, person_ids=frozenset(), accompanist_ids=frozenset(), *, extra: Signals = EMPTY, rules: frozenset[str] = ENABLED) -> list[WorkMatch]`; `extra` = borrowed signals (Task 6).
  - `build.load_index` passes `work_info` from `work.catalogue_no, work.work_type` (resolved ids).
  - `_digest` includes `sorted(rules)`.

Behaviour (rule `signals`): in `_composer_match`, composer_fuzzy candidates whose `index.signals(w)` contradict the side signals (all segment texts of the side + `TitleSegment.catalogue_no` + `extra`) are dropped before the top score is taken. If every dropped candidate has the same `numbered_set` and the side names no member number, return that set as `("parent_only", 0.5)`. composer_exact: only when several hits, keep those that do not contradict; if none is left, keep all.

- [ ] **Step 1: Write the failing tests** in `test_work_matching.py`, with a second fixture index `classical` holding: Beethoven op. 22 sonata (work 20, title "Sonaten, Klavier, op. 22 (B-Dur)", work_type sonate) and a Rondo part of it (21, "Rondo"); Schubert "Scherzo" (30) part of "Sonaten, Klavier, D 845" (31, catalogue_no "D 845", sonate); Bach "Fuga" (40, catalogue_no "BWV 534/2") part of "Präludium und Fuge, Orgel, BWV 534 (f-Moll)" (41); Dvořák "Humoresken, Klavier, B 187" (50) with parts "Humoresken, Klavier, B 187. Nr. 7" (57) and "... Nr. 8" (58), each with a variant title chosen so that "Humoresque" reaches them by composer_fuzzy today (check with the switch-off test in Step 2 before implementing); Beethoven "Pastorale" as variant of "Sonaten, Klavier, op. 28 (D-Dur)" (60, sonate) and of "Sinfonien, Nr. 6, op. 68 (F-Dur)" (61, symphonie).

```python
def test_fuzzy_skips_work_with_other_opus(classical):
    found = run(classical, "Klaviersonate Nr. 9 E-Dur, op. 14, Nr. 1 : 3. Satz: Rondo", keys={"beethoven"})
    assert 20 not in {m.work_id for m in found} and 21 not in {m.work_id for m in found}

def test_fuzzy_skips_piano_sonata_for_symphony_scherzo(classical):
    assert 30 not in {m.work_id for m in run(classical, "VII. [Sinfonie], C-Dur : III. Satz: Scherzo", keys={"schubert"})}

def test_fuzzy_skips_fugue_in_other_key(classical):
    assert 40 not in {m.work_id for m in run(classical, "Praeludium G-Dur / Fuge a-Moll", "discogs", keys={"bach"})}

def test_unnumbered_humoresque_links_the_set_weakly(classical):
    [m] = run(classical, "Humoresque", "discogs", keys={"dvorak"})
    assert (m.work_id, m.method) == (50, "parent_only")

def test_numbered_humoresque_links_its_number(classical):
    assert {m.work_id for m in run(classical, "Humoreske, op. 101, no. 7", "discogs", keys={"dvorak"})} == {57}

def test_exact_title_of_two_works_is_narrowed_by_genre(classical):
    assert {m.work_id for m in run(classical, "Sinfonie Nr. 6 F-Dur : Pastorale", keys={"beethoven"})} == {61}

def test_switch_off_keeps_todays_links(classical):
    from catalogue.works.rules import ALL
    found = match(parse_title("Humoresque", "discogs"), {"dvorak"}, classical, None, rules=ALL - {"signals"})
    assert 58 in {m.work_id for m in found} or 57 in {m.work_id for m in found}
```

Note: whether "Sinfonie Nr. 6 F-Dur : Pastorale" reaches the exact path depends on `parse_title`; if it parses "Pastorale" with parent "Sinfonie Nr. 6 F-Dur", assert on the resulting links the same way (61 kept, 60 dropped).

- [ ] **Step 2: Run to see them fail**

Run: `docker compose -p eerc-works run --rm test pytest tests/unit/catalogue/works/test_work_matching.py -q`
Expected: the new tests fail (TypeError on `from_rows(..., work_info=...)` or wrong links); the 48 existing tests pass.

- [ ] **Step 3: Implement** `rules.py`, the index additions and the filter as described; set `BUILD_VERSION = "works-6"` with a comment line `# works-6: signals, duplicates, recording evidence, title rules (#180 #172 #140 #171)`.

- [ ] **Step 4: Run the unit tests, then the works integration and B3 tests**

Run: `docker compose -p eerc-works run --rm test pytest tests/unit/catalogue/works tests/integration/catalogue/works tests/rebuild/test_stage_b_works.py -q`
Expected: all pass. If `test_works_link_sides_as_today` reports deviations, they must be explained by the new rule (both paths call the same `match`), not by a difference between the paths.

- [ ] **Step 5: Commit**

`git commit -m "Drop composer_fuzzy links that contradict the side's opus, key or genre" -m "Refs #180"`

### Task 3: Merge duplicate anchor works

**Files:**
- Create: `catalogue/works/duplicates.py`
- Modify: `rebuild/stage_b_works.py` (after `anchors.load`, before `load_index`)
- Modify: `catalogue/works/__main__.py` (command `merge-duplicates [--dry-run]`)
- Modify: `tests/rebuild/test_stage_b_works.py::test_works_write_no_incremental_state` (work_redirect may hold the planned merges only)
- Test: `tests/unit/catalogue/works/test_work_duplicates.py`, `tests/integration/catalogue/works/test_work_duplicates.py`

**Interfaces:**
- Consumes: `Signals`, `work_signals`, `catalogue_conflict` (Task 1); `GENERIC_TITLES`, `TEMPO_WORDS`.
- Produces:
  - `@dataclass(frozen=True) class Anchor: id: int; gnd: str | None; composer_key: str | None; preferred: frozenset[str]; titles: int; parent: int | None; signals: Signals`
  - `def plan_merges(anchors: list[Anchor]) -> list[tuple[int, int]]` → (keep, drop), sorted by drop.
  - `def load_anchors(conn) -> list[Anchor]` (anchor works without a redirect).
  - `def write_redirects(conn, pairs) -> int` (insert into `work_redirect ... on conflict (old_id) do nothing`; B3).
  - `def merge_all(conn, pairs) -> int` (calls `build.merge_works` per pair not merged yet; incremental path).

Rule (spec, step 2): same composer key; a shared normalised preferred title that is not generic (in `GENERIC_TITLES`, only `TEMPO_WORDS`, or digits only); no `catalogue_conflict`; same parent, or neither has a parent. Different parents and "only one has a parent" never merge (v1). Groups by union-find over pairs; a group merges only the pairs that meet the rule with every other member it would join (check each candidate against the group's members; a member failing against one is left out). Keeper: most titles, then the lowest `gnd` (string order), then lowest id.

- [ ] **Step 1: Write the failing unit tests**

```python
def a(id, title, key="leoncavallo", parent=None, titles=1, gnd=None, cat=None):
    from catalogue.works.signals import work_signals
    from catalogue.works.text import normalize
    return Anchor(id, gnd or str(id), key, frozenset({normalize(title)}), titles, parent, work_signals([title], cat, None))

def test_same_parent_merges_into_work_with_more_titles():
    assert plan_merges([a(1, "Vesti la giubba", parent=9), a(2, "Vesti la giubba", parent=9, titles=4)]) == [(2, 1)]

def test_neither_parent_merges():
    assert plan_merges([a(1, "Star dust", "carmichael"), a(2, "Star dust", "carmichael")]) == [(1, 2)]

def test_one_parent_does_not_merge_in_v1():
    assert plan_merges([a(1, "Vesti la giubba", parent=9), a(2, "Vesti la giubba")]) == []

def test_different_parents_never_merge():
    assert plan_merges([a(1, "Vorspiel", "wagner", parent=8), a(2, "Vorspiel", "wagner", parent=9)]) == []

def test_conflicting_catalogue_numbers_do_not_merge():
    assert plan_merges([a(1, "Christum wir sollen loben schon", "bach", cat="BWV 696"),
                        a(2, "Christum wir sollen loben schon", "bach", cat="BWV 611")]) == []

def test_generic_title_does_not_merge():
    assert plan_merges([a(1, "Adagio", "mozart"), a(2, "Adagio", "mozart")]) == []

def test_group_of_three_merges_into_one_keeper():
    pairs = plan_merges([a(1, "Liebesleid", "kreisler"), a(2, "Liebesleid", "kreisler", titles=3), a(3, "Liebesleid", "kreisler")])
    assert sorted(pairs) == [(2, 1), (2, 3)]
```

- [ ] **Step 2: Run to see them fail**

Run: `docker compose -p eerc-works run --rm test pytest tests/unit/catalogue/works/test_work_duplicates.py -q`
Expected: FAIL, module missing.

- [ ] **Step 3: Implement `duplicates.py`.**

- [ ] **Step 4: Integration test (incremental path and keeper with parts)**

In `tests/integration/catalogue/works/test_work_duplicates.py`, using `tests/works_helpers.py` (`write_snapshot`, `import_sides`): two GND lines for "Vesti la giubba" (same composer, same parent "Pagliacci"), one side linked to each after `load` + `build`. Then `merge-duplicates`, `build` again:
```python
assert resolved(conn, dropped_id) == kept_id
assert {w for (w,) in conn.execute("select work_id from mention_work where mention_id = any(%s)", (sides,))} == {kept_id}
assert parent_of(conn, kept_id) == pagliacci_id     # Review Focus 4
```

- [ ] **Step 5: Wire into B3 and the CLI**, behind rule `duplicates` (skip when not in `ENABLED`). B3 logs `counts["duplicates_merged"]`. Update `test_works_write_no_incremental_state` to allow `work_redirect` rows equal to `plan_merges(load_anchors(conn))`.

- [ ] **Step 6: Run**

Run: `docker compose -p eerc-works run --rm test pytest tests/unit/catalogue/works tests/integration/catalogue/works tests/rebuild/test_stage_b_works.py -q`
Expected: all pass.

- [ ] **Step 7: Commit**

`git commit -m "Merge duplicate GND works with the same composer and title" -m "Refs #172"`

### Task 4: Recording-ordered batches and the recording matcher (pass 1 only)

**Files:**
- Create: `catalogue/works/recording.py`
- Modify: `catalogue/works/build.py` (batch loop, `_digest`, `main`: `--sample-recordings N`, `--without RULE`), `rebuild/stage_b_works.py` (batch loop)
- Modify: `catalogue/works/__main__.py` (`build --sample-recordings N`, `--without RULE ...`)
- Test: `tests/unit/catalogue/works/test_work_recording.py`, `tests/integration/catalogue/works/test_work_build.py`

**Interfaces:**
- Consumes: `match` (Task 2), `rules`.
- Produces:
  - `@dataclass(frozen=True) class Side: mention_id: int; recording_id: int | None; title: str | None; side: str | None; code: str; keys: frozenset[str]; primary: str | None; persons: frozenset[int]; accompanists: frozenset[int]; categories: frozenset[str]`
  - `def match_recording(sides: list[Side], index: WorkIndex, rules: frozenset[str] = ENABLED) -> dict[int, list[WorkMatch]]` (every side id present; `[]` = no match; non-musical sides are the caller's job as today).
  - `def recording_batches(conn, scope_sql: str, params: list, size: int) -> Iterator[list[dict]]` in `build.py`: rows `id, title, side, code, recording_id` (recording_id null unless `link_status = 'confirmed'`), ordered by `(coalesce(confirmed recording_id, 0), id)` with keyset paging, never splitting a recording; sides without a confirmed recording each form their own group.
  - `def sibling_digest(sides: list[Side]) -> str` used in `_digest` (sorted titles, keys and primary of the side's confirmed recording).

In this task `match_recording` only runs pass 1 (each side alone), so links must not change. It is the refactor that Tasks 5 and 6 fill.

- [ ] **Step 1: Write the failing tests**

The test module defines the helper the later tasks use:
`def side(id, rec=None, title=None, keys=(), code="dnb", side_=None) -> Side` (primary = `min(keys)` or None; no persons; no categories), and imports the `index` and `classical` fixtures (move them from `test_work_matching.py` into `tests/unit/catalogue/works/conftest.py`).

```python
def test_single_sides_match_as_before(index):       # Review Focus 1
    s = Side(1, None, "O mio babino caro", None, "dnb", frozenset({"puccini"}), "puccini", frozenset(), frozenset(), frozenset())
    assert match_recording([s], index) == {1: match(parse_title(s.title, "dnb"), {"puccini"}, index, None)}
```
In `test_work_build.py`: `test_batches_never_split_a_recording` (three confirmed sides of one recording, `BATCH` patched to 2: one batch holds all three) and `test_build_result_does_not_depend_on_batch_size` (links equal for `BATCH` 2 and 10,000).

- [ ] **Step 2: Run to see them fail**

Run: `docker compose -p eerc-works run --rm test pytest tests/unit/catalogue/works/test_work_recording.py tests/integration/catalogue/works/test_work_build.py -q`
Expected: FAIL (module missing).

- [ ] **Step 3: Implement** `recording.py` (pass 1) and switch both batch loops to `recording_batches` + `match_recording`. `--sample-recordings N` draws N random confirmed recordings (`order by random()` over recording ids, then all their public sides) plus nothing else; `--without` maps through `rules.parse_without` and is passed down.

- [ ] **Step 4: Run all works and B3 tests**

Run: `docker compose -p eerc-works run --rm test pytest tests/unit/catalogue/works tests/integration/catalogue/works tests/rebuild/test_stage_b_works.py -q`
Expected: all pass, no change in links compared with Task 3.

- [ ] **Step 5: Commit**

`git commit -m "Match the sides of one recording together" -m "Refs #140"`

### Task 5: Borrowed numbers and borrowed composer

**Files:**
- Modify: `catalogue/works/recording.py`
- Test: `tests/unit/catalogue/works/test_work_recording.py`, `tests/integration/catalogue/works/test_work_build.py`

**Interfaces:**
- Consumes: Task 4, `text_signals`, `contradicts`.
- Produces: `def fitting(a: Side, b: Side) -> bool` (a normalised segment title or translation, tails cut as in Task 7's `cut_tail` when that rule is on, equal or trigram similarity >= 0.5); `def mixed(results: dict[int, list[WorkMatch]], index) -> bool` (strong pass-1 links with different `part_of` roots; strong = composer_exact, parent_part, composer_person, composer_variant); `MAX_COMPARED = 200`.

Behaviour, per recording, in this order:
1. Borrowed numbers (rule `borrowed_numbers`): for a side whose own `text_signals` has no catalogue and no members, `extra` = merged catalogue+members of its fitting siblings when they agree (no `catalogue_conflict` among them, equal member sets); passed to pass 1's `match(..., extra=...)`.
2. Pass 1.
3. Guard: if `mixed(...)` the recording rules 4-6 stop here.
4. Borrowed composer (rule `recording_composer`): a side with no keys whose fitting siblings with keys have exactly one `primary`; re-match with `{primary} ∪ keys of those siblings with that primary`; if found, replace pass 1 with the found links, method `recording_composer`, confidence min(found, 0.80), same `title_kind`/`segment`/`side_uncertain`. If nothing is found, pass 1 stands.
5. Siblings beyond `MAX_COMPARED` (in mention order) are not compared.

Donors use only their own credits (`Side.keys`, built from `name_as_credited` and person links as today); see the #299 comment.

- [ ] **Step 1: Write the failing tests**

```python
def test_composer_is_borrowed_from_fitting_sibling(index):
    a = side(1, rec=7, title="O mio babino caro", keys={"puccini"})
    b = side(2, rec=7, title="O mio babbino caro")              # no credits
    [m] = match_recording([a, b], index)[2]
    assert (m.work_id, m.method) == (1, "recording_composer") and m.confidence <= 0.8

def test_no_borrowing_when_titles_do_not_fit(index):
    a = side(1, rec=7, title="Vissi d'arte", keys={"puccini"})
    b = side(2, rec=7, title="Sonny boy")
    assert all(m.method != "recording_composer" for m in match_recording([a, b], index)[2])

def test_no_borrowing_when_siblings_disagree(index):
    a = side(1, rec=7, title="Ave Maria", keys={"schubert"}); b = side(2, rec=7, title="Ave Maria", keys={"gounod"})
    c = side(3, rec=7, title="Ave Maria")
    assert all(m.method != "recording_composer" for m in match_recording([a, b, c], index)[3])

def test_no_borrowing_on_mixed_recording(index):
    # strong links to Tosca's aria and to Schubert's Ave Maria: different roots
    a = side(1, rec=7, title="Vissi d'arte", keys={"puccini"}); b = side(2, rec=7, title="Ave Maria", keys={"schubert"})
    c = side(3, rec=7, title="Ave Maria")
    assert all(m.method != "recording_composer" for m in match_recording([a, b, c], index)[3])

def test_borrowed_number_picks_humoresque_no_7(classical):
    a = side(1, rec=7, title="Humoreske, op. 101, no. 7", keys={"dvorak"}); b = side(2, rec=7, title="Humoreske", keys={"dvorak"})
    assert {m.work_id for m in match_recording([a, b], classical)[2]} == {57}

def test_side_without_recording_borrows_nothing(index):
    assert match_recording([side(2, rec=None, title="O mio babbino caro")], index)[2] == []

def test_huge_recording_stays_fast(index):                       # Review Focus 2
    sides = [side(i, rec=7, title=f"Title {i}") for i in range(2000)]
    t = time.monotonic(); match_recording(sides, index); assert time.monotonic() - t < 5
```
Integration (`test_work_build.py`), Review Focus 5: a rejected `work_link_decision` for (side, work) stays rejected when `recording_composer` proposes the same work.

- [ ] **Step 2: Run to see them fail.** Same command as Task 4, Step 2. Expected: new tests FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run all works and B3 tests** (Task 4, Step 4). Expected: pass.

- [ ] **Step 5: Commit**

`git commit -m "Borrow composer and catalogue numbers from fitting entries of a recording" -m "Refs #140"`

### Task 6: Majority work, whole-disc titles, B8 and the website

**Files:**
- Modify: `catalogue/works/recording.py`
- Modify: `catalogue/recording_facts.py` (`DERIVED_WORK_SQL`: givers exclude `l.method = 'recording_majority'`)
- Modify: `catalogue/web/queries/works.py` (`WEAK_METHODS = ("title_only", "parent_only", "recording_majority")`)
- Modify: `catalogue/quality_sample/rows.py` (method descriptions for `recording_composer`, `recording_majority`, `composer_prefix`)
- Test: `tests/unit/catalogue/works/test_work_recording.py`, `tests/integration/catalogue/test_recording_facts.py`

**Interfaces:**
- Consumes: Task 5 (`fitting`, `mixed`).
- Produces: nothing new for later tasks.

Behaviour (after step 4 of Task 5, same guard):
- Majority (rule `recording_majority`): W = the work that at least two other sides link to strongly (strong methods + `recording_composer`), unique; a side with no link to an anchor work whose title is similar to a title of W (trigram >= 0.5, tails cut) gets `[WorkMatch(W, segment, "original", "recording_majority", 0.6, side_uncertain)]`. "No link to an anchor work" = pass 1 returned `[]`.
- Whole-disc (rule `whole_disc`): a side with `side_uncertain` links to several works of which exactly one is W keeps only W.

Quality-sample descriptions (exact copy): `recording_composer`: "Composer taken from another entry of the same recording with a fitting title." `recording_majority`: "Title similar to the work most entries of this recording link to." `composer_prefix`: "Title starts with the title of an authority work of this composer."

- [ ] **Step 1: Write the failing tests**

```python
def test_typo_joins_majority_work(index):
    sides = [side(1, rec=7, title="O mio babbino caro", keys={"puccini"}), side(2, rec=7, title="O mio babbino caro", keys={"puccini"}),
             side(3, rec=7, title="O mio bambino karo", keys={"zz unknown"})]
    [m] = match_recording(sides, index)[3]
    assert (m.work_id, m.method, m.confidence) == (1, "recording_majority", 0.6)

def test_majority_needs_two_other_sides(index):
    sides = [side(1, rec=7, title="O mio babbino caro", keys={"puccini"}), side(3, rec=7, title="O mio bambino karo", keys={"zz unknown"})]
    assert match_recording(sides, index)[3] == []

def test_whole_disc_title_keeps_the_majority_work(index):
    sides = [side(1, rec=7, title="Vissi d'arte", keys={"puccini"}), side(2, rec=7, title="Vissi d'arte", keys={"puccini"}),
             side(3, rec=7, title="Vissi D'arte / O Mio Babbino Caro", code="discogs", keys={"puccini"})]
    assert {m.work_id for m in match_recording(sides, index)[3]} == {4}
```
In `test_recording_facts.py`: `test_recording_majority_link_is_not_given` (a confirmed sibling's only link has method `recording_majority`; the receiver gets no derived row).

- [ ] **Step 2: Run to see them fail.**

Run: `docker compose -p eerc-works run --rm test pytest tests/unit/catalogue/works/test_work_recording.py tests/integration/catalogue/test_recording_facts.py -q`
Expected: new tests FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run works, B3, B8, web and quality-sample tests**

Run: `docker compose -p eerc-works run --rm test pytest tests/unit/catalogue/works tests/integration/catalogue/works tests/rebuild/test_stage_b_works.py tests/integration/catalogue/test_recording_facts.py tests/integration/catalogue/web tests/integration/catalogue/test_quality_sample_db.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "Link look-alike titles to the main work of their recording" -m "Refs #140"`

### Task 7: Title rules and composer_prefix

**Files:**
- Modify: `catalogue/works/titles.py` (`parse_title(title, source, *, rules=ENABLED)`, `cut_tail`)
- Modify: `catalogue/works/matching.py` (`_prefix_match`, called in `_match_segment` after `_composer_match` found nothing)
- Modify: callers of `parse_title` in `build.py`, `rebuild/stage_b_works.py`, `recording.py` pass `rules`
- Test: `tests/unit/catalogue/works/test_work_titles.py`, `tests/unit/catalogue/works/test_work_matching.py`

**Interfaces:**
- Consumes: `rules`, `Signals`/`contradicts`, `_find_part`, `GENERIC_TITLES`, `TEMPO_WORDS`, `FORMS`.
- Produces: `def cut_tail(text: str) -> tuple[str, str | None]` (head, tail as translation) in `titles.py`, used by `fitting` (Task 5) when `title_tails` is on.

Behaviour:
- `colon_split`: `"X: Y"` (a letter before the colon, a space after, no space before) splits like `" : "` unless X is a form word. Times and scores (digit before the colon) never split.
- `title_tails`: a tail starting with `(`, `[` or ` /` (slash with a space before it, not " / " between sides, which BnF/Discogs/SBN split earlier), also without a closing bracket, is cut and kept as a translation.
- `composer_prefix` (method, 0.65): among the side's composer keys' anchor works, the longest title (>= 4 characters, not generic, not only tempo words) that is the start of the side title (normalised, whole words) followed in the raw text by `:` `,` `-` `(` `.` or a form word from `FORMS`; exactly one work, else nothing. A work with parts: `_find_part(work, rest of the title)`; no part → no link. Signals filter of Task 2 applies.

- [ ] **Step 1: Write the failing tests**

```python
# test_work_titles.py
def test_colon_without_leading_space_splits():
    [s] = parse_title("Aida: Gran Marcia Trionfale", "discogs")
    assert (s.parent, s.title) == ("Aida", "Gran Marcia Trionfale")

def test_time_does_not_split():                                    # Review Focus 3
    assert parse_title("Um 3:15 Uhr nachts", "dnb")[0].title == "Um 3:15 Uhr nachts"

def test_unbalanced_translation_tail_is_cut():
    [s] = parse_title("O soave fanciulla /Oh, lovely maiden)", "dnb")
    assert (s.title, s.translations) == ("O soave fanciulla", ("Oh, lovely maiden",))

# test_work_matching.py (fixture adds Leoncavallo "Mattinata" 70, Verdi "Aida" 80 with part "Gloria all'Egitto" 81,
# Tchaikovsky "Suite" 90)
def test_mattinata_aubade_links_by_prefix(prefix_index):
    [m] = run(prefix_index, "Mattinata: Aubade", "discogs", keys={"leoncavallo"})
    assert (m.work_id, m.method, m.confidence) in {(70, "composer_prefix", 0.65), (70, "composer_exact", 0.9)}

def test_prefix_never_links_the_opera_itself(prefix_index):
    assert 80 not in {m.work_id for m in run(prefix_index, "Aida: Gran Marcia Trionfale", "discogs", keys={"verdi"})}

def test_prefix_skips_generic_suite(prefix_index):
    assert 90 not in {m.work_id for m in run(prefix_index, "Nußknacker-Suite: Marsch", "discogs", keys={"tschaikowsky"})}
```

- [ ] **Step 2: Run to see them fail.**

Run: `docker compose -p eerc-works run --rm test pytest tests/unit/catalogue/works/test_work_titles.py tests/unit/catalogue/works/test_work_matching.py -q`
Expected: new tests FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run all works, B3 and recording tests** (as Task 6, Step 4). Expected: pass.

- [ ] **Step 5: Commit**

`git commit -m "Link titles that start with an authority title of the same composer" -m "Refs #171" -m "Refs #140"`

### Task 8: Changes report, review set and runtime

**Files:**
- Modify: `catalogue/works/evaluate.py` (`changes`, `render_changes`), `catalogue/works/__main__.py` (`report changes N`)
- Test: `tests/integration/catalogue/works/test_work_evaluate.py`

**Interfaces:**
- Consumes: Tasks 2-7 (`match_recording`, `rules`, `plan_merges`).
- Produces: `def changes(conn, *, recordings: int, per_rule: int = 25, seed: int = 1) -> ChangesReport` (read-only; draws N confirmed recordings plus N random sides without one; runs `match_recording` with `ENABLED` and with `ENABLED - {rule}` for each rule; a side counts for a rule when its works differ; `per_rule` cases per rule with source/id, side title, credits, old work(s), new work(s), method). `render_changes` gives per-rule counts, extrapolated to all public sides, and the case tables. The `duplicates` rule is reported from `plan_merges(load_anchors(conn))`: counts per group as in the spec table and 25 kept/dropped pairs, plus 25 "only one has a parent" pairs (not merged) for the owner.

- [ ] **Step 1: Write the failing test** `test_changes_reports_each_rule` (fixture data with one side changed by `recording_composer` and one by `composer_prefix`): `report.moved["recording_composer"] == 1`, `report.moved["composer_prefix"] == 1`, cases carry the side title.

- [ ] **Step 2: Run to see it fail.** `docker compose -p eerc-works run --rm test pytest tests/integration/catalogue/works/test_work_evaluate.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the test.** Expected: PASS.

- [ ] **Step 5: Commit** `git commit -m "Report what each works rule changes on a recording sample" -m "Refs #140"`

- [ ] **Step 6: Run on the local database (read-only), after checking `pg_stat_activity`**

Run: `docker compose exec -T catalogue python -m catalogue.works report changes 3000 > D:/catalogue-data/works/review-works6.md` (about 10,000 sides) and `time docker compose exec -T catalogue python -m catalogue.works build --sample-recordings 3000 --dry-run`
Expected: per-rule counts close to the spec's counts (after extrapolation), the review tables, and a runtime; extrapolate B3 to 1,559,110 sides and note it in the review file.

- [ ] **Step 7: #261 work cases.** For each rank in the spec (6, 9, 16, 21, 27, 37, 52, 55, 79, 82, 90, 96, 99, 112), look up its mentions in `D:/catalogue-data/reference/sample/sample-build17.json`, run `match_recording` on their recordings (a small script in the scratchpad using `report changes`' code with a fixed list of recording ids), and add one line per rank to the review file: old work, new work, expected (from the verdict file), fixed yes/no.

### Task 9: Owner review and counts on the issues

- [ ] **Step 1:** Push the branch, open the PRs (PR 1-5 as above, each with `Refs`/`Closes` lines; none closes an issue before the build).
- [ ] **Step 2:** Give the owner `D:/catalogue-data/works/review-works6.md` and the fuzzy sample of Task 0 in one session. Thresholds per rule (owner, 2026-12-24): 0 wrong of 25 → in; 1 wrong → look together, fix or accept; >= 2 wrong → remove the rule from `rules.ENABLED` for this build.
- [ ] **Step 2b:** If the reviewed merge pairs show section names ("Vorspiel", "Ouvertüre zum 1. Akt") merging wrongly, add them to `GENERIC_TITLES` in `catalogue/works/clustering.py` with a unit test in `test_work_duplicates.py`, and commit with `Refs #172`.
- [ ] **Step 3:** Post the per-rule counts on #180, #172, #140, #171 (comment per issue, real rows linked to the review file).
- [ ] **Step 4:** Ask the owner for the full local build with the runtime from Task 8. Stop here without an OK.

### Task 10: Full build and measurements (only after the owner's OK)

- [ ] **Step 1:** Check disk space (C: and D:) and `pg_stat_activity`; run the local full build as for build 17 (`docs/operations.md`).
- [ ] **Step 2:** Rerun: recall test list (#67), composer_fuzzy sample of 100 (#180), `python -m catalogue.quality_sample score D:/catalogue-data/reference/sample/sample-build17.json D:/catalogue-data/reference/sample/verdicts-agents-final-build17.json` (#261), the gate (#100).
- [ ] **Step 3:** #259: recount (all links and confirmed only), classify a random sample of 100 by cause, comment on #259 with shares and the issue per cause.
- [ ] **Step 4:** Post before/after on each issue; close the ones whose "Done when" is met; staging only after the owner's OK.
