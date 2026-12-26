# Discogs Credits per Side (#109) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A person whom Discogs places on one side of a record is credited only on that side.

**Architecture:** `derive` in the Discogs importer chooses the release-level credits for each side with three rules instead of adding all of them. The extractor additionally keeps the `<tracks>` value of release-level extra artists, which one of the rules reads. No schema change.

**Tech Stack:** Python, pytest; standard library only.

**Spec:** `docs/superpowers/specs/2026-12-26-discogs-side-credits-109.md`

## Global Constraints

- No migration, no new dependency.
- Without evidence in the record, a release-level credit stays on every side.
- Persons are compared by Discogs ID; entries without an ID by casefolded `name`.
- The code must also work with extracts that have no `tracks` key.
- Rules 1 and 3 never leave a side without a performer.
- Unit tests: `.venv/Scripts/pytest tests/unit/catalogue/test_discogs_importer.py`. Never the full suite locally.
- Every commit message has the line `Refs #109`.
- No extraction from the full dump, build or upload without the steps under "Rollout".

## Review Focus

1. A mention without a side (`side is None`) or without tracks of its own: all release credits stay. (Task 2 and 3)
2. The same person listed twice as extra artist, once per side: each side keeps exactly its own entry. (Task 3)
3. A band leader who only wrote or arranged the other side stays on both. (Task 2)
4. A `tracks` value that names a position the track list lacks: ignored as a whole, the credit stays. (Task 3)
5. Entries without an ID whose names differ only in case: treated as the same person. (Task 2)

---

### Task 1: Look-alike side letters in track positions

**Files:**
- Modify: `catalogue/importers/discogs.py` (`side_token`)
- Test: `tests/unit/catalogue/test_discogs_importer.py`

**Interfaces:**
- Produces: `side_token(position: str) -> str | None`, unchanged signature; Cyrillic and Greek look-alikes now give the Latin token.

- [ ] **Step 1: Write the failing test**

```python
def test_side_token_reads_look_alike_letters():
    assert [side_token(p) for p in ("А", "В", "А1", "Β2")] == ["A", "B", "A", "B"]   # Cyrillic, Greek


def test_cyrillic_positions_give_each_side_its_track():    # as in release 13618738
    ids = [{"type": "Matrix / Runout", "desc": "A-side Run-out", "value": "20318"},
           {"type": "Matrix / Runout", "desc": "B-side Run-out", "value": "20319"}]
    a, b = discogs.derive(release(ids, [track("А", "One", "X"), track("В", "Two", "Y")]))
    assert [(m.side, m.title, [p.name_as_credited for p in m.persons]) for m in (a, b)] == [
        ("A", "One", ["X"]), ("B", "Two", ["Y"])]
```

- [ ] **Step 2:** Run the test file. Expected: these two tests FAIL.
- [ ] **Step 3:** Apply `LOOKALIKES` to the position in `side_token`, as `side_of` does.
- [ ] **Step 4:** Run the test file. Expected: PASS.
- [ ] **Step 5:** Commit: `Read look-alike letters in Discogs track positions`.

### Task 2: Release artists per side (rules 1 and 3)

**Files:**
- Modify: `catalogue/importers/discogs.py`
- Test: `tests/unit/catalogue/test_discogs_importer.py`

**Interfaces:**
- Consumes: `side_token` from Task 1.
- Produces:
  - `_person_key(entry: dict) -> str`: the Discogs ID, else `"name:"` plus the casefolded name.
  - `_release_artists(payload: dict, tracks: list[dict]) -> list[dict]`: the entries of `payload["artists"]` that belong on the side with these tracks.

Rules, for the side's `tracks`:
- No tracks: return all.
- Rule 1, when any of the tracks has `artists`: drop an entry that is named on any track of the release (`artists` or `extraartists`), or has ID `194` ("Various").
- Rule 3, when none of the tracks has `artists`: drop an entry that has a `vocal` credit (`role_category`) on a track with a side token outside `tracks`, is not named on `tracks`, while `tracks` have a `vocal` credit of a different release artist.

- [ ] **Step 1: Write the failing tests**

```python
def person(id_, name, role=None):
    return {"id": id_, "name": name, "role": role}


def names_by_side(payload):
    return {m.side: [p.name_as_credited for p in m.persons] for m in discogs.derive(payload)}


def two_sides(artists, a, b, extra=()):
    """a and b: (track artists, track extra artists)"""
    p = release([], [{"position": pos, "title": pos, "artists": t[0], "extraartists": t[1]}
                     for pos, t in (("A", a), ("B", b))])
    return {**p, "artists": list(artists), "extraartists": list(extra)}


MATEI, HODOVANSCHI = person("1425652", "Roxana Matei"), person("2460486", "Rodion Hodovanschi")


def test_track_artists_replace_release_artists():
    x, y = person("1", "X"), person("2", "Y")
    assert names_by_side(two_sides([x, y], ([x], []), ([y], []))) == {"A": ["X"], "B": ["Y"]}


def test_various_is_no_performer_when_tracks_have_artists():     # 6226901
    p = two_sides([person("194", "Various")], ([person("1", "X")], []), ([person("2", "Y")], []))
    assert names_by_side(p) == {"A": ["X"], "B": ["Y"]}


def test_release_artist_named_on_no_track_stays():      # 15670954
    jo, quartet = person("269596", "Jo Stafford"), person("959655", "The Ravenscroft Quartet")
    p = two_sides([jo, quartet], ([jo], []), ([jo], []))
    assert names_by_side(p) == {s: ["The Ravenscroft Quartet", "Jo Stafford"] for s in "AB"}


def test_singers_credited_per_side():       # 5564455
    p = two_sides([MATEI, HODOVANSCHI], ([], [person("1425652", "Roxana Matei", "Vocals")]),
                  ([], [person("2460486", "Rodion Hodovanschi", "Vocals")]))
    got = names_by_side(p)
    assert set(got["A"]) == {"Roxana Matei"} and set(got["B"]) == {"Rodion Hodovanschi"}


def test_singer_of_one_side_stays_when_the_other_names_no_singer():
    p = two_sides([MATEI], ([], [person("1425652", "Roxana Matei", "Vocals")]), ([], []))
    assert names_by_side(p)["B"] == ["Roxana Matei"]


def test_performer_who_arranged_one_side_stays_on_both():        # 13367455
    p = two_sides([person("97399", "Liberace")], ([], [person("97399", "Liberace", "Arranged By")]),
                  ([], [person("508131", "Irving Berlin", "Written-By")]))
    assert names_by_side(p) == {"A": ["Liberace", "Liberace"], "B": ["Liberace", "Irving Berlin"]}


def test_artists_without_id_are_compared_by_name_ignoring_case():
    p = two_sides([person(None, "X Band"), person(None, "Y")], ([person(None, "X BAND")], []),
                  ([person(None, "Y")], []))
    assert names_by_side(p) == {"A": ["X BAND"], "B": ["Y"]}


def test_mention_without_side_keeps_all_release_artists():
    p = two_sides([MATEI, HODOVANSCHI], ([MATEI], []), ([HODOVANSCHI], []))
    p["identifiers"] = [{"type": "Matrix / Runout", "value": v} for v in ("X 1", "X 2", "X 3")]
    assert all(len(m.persons) == 2 and m.side is None for m in discogs.derive(p))
```

- [ ] **Step 2:** Run the test file. Expected: the replace, Various, per-side singer, named-on-no-track and without-ID tests FAIL (extra names); the others already PASS and guard against going too far.
- [ ] **Step 3:** Implement `_person_key` and `_release_artists`. In `derive`, build `persons` per mention: `_credits` of the release artists kept, then of the release extra artists, then the track credits as today.
- [ ] **Step 4:** Run the test file. Expected: PASS, including `test_king_release_one_mention_per_side`.
- [ ] **Step 5:** Commit: `Keep Discogs release artists off sides that name their own`.

### Task 3: The `tracks` value of extra artists (rule 2)

**Files:**
- Modify: `catalogue/importers/discogs.py`
- Test: `tests/unit/catalogue/test_discogs_importer.py`

**Interfaces:**
- Consumes: `two_sides`, `person`, `names_by_side` (test helpers) and the `persons` assembly from Task 2.
- Produces:
  - `credited_tracks(value: str | None, positions: list[str]) -> set[int] | None`: indexes into `positions`; `None` when the value is empty or any part cannot be read.
  - `_release_extra_artists(payload: dict, tracks: list[dict]) -> list[dict]`: drops an entry only when its value is readable, `tracks` is not empty, and none of `tracks` is among the credited ones.

- [ ] **Step 1: Write the failing tests**

```python
def test_credited_tracks():
    lp = ["A1", "A2", "B1", "B2"]
    cases = [("A", ["A", "B"], {0}), ("A, B", ["A", "B"], {0, 1}), ("A2 to B1", lp, {1, 2}),
             ("B", lp, {2, 3}), ("A1, B1 to B2", lp, {0, 2, 3}), ("В", ["А", "В"], {1}),
             ("Side A", ["A", "B"], {0}), ("A-side", ["A", "B"], {0}), ("B Side", ["A", "B"], {1}),
             ("A & B", ["A", "B"], {0, 1}), ("A+B", ["A", "B"], {0, 1}), ("A / B", ["A", "B"], {0, 1}),
             ("C", ["A", "B"], None), ("A, C", ["A", "B"], None), ("B", [], None),
             ("", ["A"], None), (None, ["A"], None)]
    for value, positions, expected in cases:
        assert discogs.credited_tracks(value, positions) == expected, value


def test_extra_artist_only_on_the_sides_discogs_names():     # Eddie Lang on 12549868: one entry per side
    extra = [{**person("301357", "Eddie Lang", "Guitar"), "tracks": "A"},
             {**person("301357", "Eddie Lang", "Guitar [Uncredited]"), "tracks": "B"},
             person("740183", "Ted Shapiro", "Piano")]
    ms = discogs.derive(two_sides([], ([], []), ([], []), extra))
    assert {m.side: [p.role for p in m.persons] for m in ms} == {
        "A": ["Guitar", "Piano"], "B": ["Guitar [Uncredited]", "Piano"]}


def test_unreadable_tracks_value_keeps_the_credit_on_every_side():
    extra = [{**person("1", "X", "Piano"), "tracks": "C"}]
    assert names_by_side(two_sides([], ([], []), ([], []), extra)) == {"A": ["X"], "B": ["X"]}


def test_mention_without_side_keeps_extra_artists():
    p = two_sides([], ([], []), ([], []), [{**person("1", "X", "Piano"), "tracks": "A"}])
    p["identifiers"] = [{"type": "Matrix / Runout", "value": v} for v in ("X 1", "X 2", "X 3")]
    assert all([c.name_as_credited for c in m.persons] == ["X"] for m in discogs.derive(p))
```

- [ ] **Step 2:** Run the test file. Expected: `test_credited_tracks` and the Eddie Lang test FAIL.
- [ ] **Step 3:** Implement. Order of reading: map look-alikes; remove the word "side" with the hyphen or space next to it; split on `,` `;` `&` `+` `/`; split a part on ` to ` into a range. A name matches a position exactly (ignoring case), otherwise every position whose `side_token` equals it. A range runs from the first match of its start to the last match of its end.
- [ ] **Step 4:** Run the test file. Expected: PASS.
- [ ] **Step 5:** Commit: `Credit Discogs extra artists only on the sides Discogs names`.

### Task 4: Keep the `tracks` value in the extract

**Files:**
- Modify: `catalogue/harvest/discogs_extract.py` (`release_json`), `catalogue/harvest/README.md` (one sentence in the Discogs row)
- Test: create `tests/unit/catalogue/test_discogs_extract.py`

**Interfaces:**
- Produces: in the output, each entry of the release-level `extraartists` has `"tracks": str | None`. Release artists and track-level entries stay unchanged.

- [ ] **Step 1: Write the failing test**

```python
import xml.etree.ElementTree as ET

from catalogue.harvest.discogs_extract import release_json


def test_release_extra_artists_keep_their_tracks():
    el = ET.fromstring(
        '<release id="1"><artists><artist><id>1</id><name>X</name></artist></artists><extraartists>'
        "<artist><id>2</id><name>Y</name><role>Guitar</role><tracks>A2 to B1</tracks></artist>"
        "<artist><id>3</id><name>Z</name><role>Piano</role><tracks></tracks></artist></extraartists>"
        "<tracklist><track><position>A</position><extraartists><artist><id>4</id><name>W</name></artist>"
        "</extraartists></track></tracklist></release>")
    r = release_json(el, [])
    assert [e["tracks"] for e in r["extraartists"]] == ["A2 to B1", None]
    assert "tracks" not in r["artists"][0] and "tracks" not in r["tracks"][0]["extraartists"][0]
```

- [ ] **Step 2:** Run `.venv/Scripts/pytest tests/unit/catalogue/test_discogs_extract.py`. Expected: FAIL with `KeyError: 'tracks'`.
- [ ] **Step 3:** Implement in `release_json`.
- [ ] **Step 4:** Run it again. Expected: PASS.
- [ ] **Step 5:** Commit: `Keep the tracks value of Discogs release credits`.

### Task 5: Check against the data, review, pull request

**Files:**
- Modify if the fixtures' results change on purpose: `tests/rebuild/data/today.json.gz` (as in commit 2f4e9ce)

- [ ] **Step 1:** Run the affected DB tests, after checking `docker ps` for another session's `db-test`: `docker compose run --rm test pytest tests/rebuild/test_stage_a.py tests/integration/catalogue/test_pipeline.py`. A changed count is accepted only if it follows from one of the rules; name the release in the commit message.
- [ ] **Step 2:** Measure with the real code on every third release, joining `issue-109/tracks.json` of the rule lab into `extraartists`. Compare `derive` on `main` and on the branch. Expected, within 5 %: about 32,200 (rule 1), 22,900 (rule 2) and 740 (rule 3) credits gone from a side; no side without a performer that had one; 20 of the 40 foreign sample credits left. Investigate any larger difference before going on.
- [ ] **Step 3:** Time `derive` on 10,000 releases, `main` and branch. Post both results on #109.
- [ ] **Step 4:** Fresh reviewer agent (`superpowers:requesting-code-review`), then fixes with targeted tests.
- [ ] **Step 5:** Push, open the pull request with `Refs #109` (the issue stays open until the build is checked), wait for green CI.

## Rollout (after the merge; not part of the pull request)

1. Ask whether #157 (cylinders) should share the new extract.
2. Time the extractor on the first part of the dump, then run it into a new file `D:\catalogue-data\discogs_shellac_v2.new.jsonl` (about 0.6 GB; 7.4 GB were free on 2026-12-26).
3. Compare old and new: 481,014 releases with the same IDs, no difference except `tracks`, and 67,364 filled values. Then replace the old file.
4. Next full local build, only with the owner's OK and at least 12 GB free on C:.
5. After the build: #261 score before and after ("person missed" must not rise), credits per role, recording merges (B4), carried performers (B8), name links, and stable IDs of the mentions whose split changed. Post on #109.
6. Upload under a new harvest date and staging build, each only with the owner's OK. Close #109 when "Done when" is met.
